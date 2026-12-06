"""Queue-only historical observations never acquire target execution authority."""
from contextlib import contextmanager
import json
import shutil
import pytest

from freya.task_tools import TaskError, TaskHandle, encoded, sha256
from freya.queue_reporting import RECEIPTS
from test_execution_queue import runner, env, wire, successor, frozen
from test_task_sequences import run, folder, rewrite, child, bind
from test_restart_coordination import binding
from test_queue_scheduling import clock


def queue(runner, *targets, scheduled=False, **options):
    return runner.prepare_execution([binding(runner, t) for t in targets],
        **({'max_seconds': 1, **options} if scheduled else options))


def report(runner, *queues):
    return runner.report_queues([q['task_id'] for q in queues])


def check_hash(result):
    assert result['report_hash'] == sha256(encoded({k:v for k,v in result.items() if k != 'report_hash'}))


def journal(runner, q, state):
    backend = runner._backend(q['task_id'])
    with runner.brief.workspace.task(q['task_id']) as handle:
        plan, digest, events = backend._load(handle, q['task_id'])
        def record(state, **detail):backend._record(handle, events, digest, state, **detail)
        if state == 'PREPARED':return
        if state == 'CANCELLED':record('CANCELLED');return
        record('STARTED')
        if state == 'STARTED':return
        if state == 'FAILED_BEFORE':record('FAILED', **backend._step(plan, 0), code='TARGET_NOT_ADMITTED');return
        if state == 'BUDGET_EXHAUSTED':
            record(state, _elapsed_ns=1_000_000_000, **backend._step(plan, 0));return
        record('STEP_STARTED', **backend._step(plan, 0))
        if state == 'STEP_STARTED':return
        if state == 'FAILED_AFTER':record('FAILED', **backend._step(plan, 0), code='TARGET_NOT_SUCCEEDED');return
        if state == 'UNCERTAIN':record('RECOVERY_REQUIRED', **backend._step(plan, 0), code='TARGET_OUTCOME_UNCERTAIN');return
        if state == 'RECOVERY_REQUIRED':record(state, code='EXECUTION_INTERRUPTED_NO_AUTOMATIC_RESUME');return
        record('STEP_SUCCEEDED', **backend._step(plan, 0), target_journal_hash='a'*64, verification_sha256='b'*64)
        if state == 'STEP_SUCCEEDED':return
        if state == 'CANCELLED_AFTER':record('CANCELLED');return
        assert state == 'SUCCEEDED'
        for index in range(1, len(plan['entries'])):
            record('STEP_STARTED', **backend._step(plan, index))
            record('STEP_SUCCEEDED', **backend._step(plan, index), target_journal_hash='c'*64, verification_sha256='d'*64)
        record('SUCCEEDED')


@pytest.mark.parametrize('scheduled', [False, True])
@pytest.mark.parametrize('kind', ['v9','v11','v12'])
@pytest.mark.parametrize('prefix', range(3))
def test_exact_queue_receipts_and_intent_without_target_freshness(runner, env, monkeypatch, clock, scheduled, kind, prefix):
    target, history = successor(runner, env, monkeypatch, kind, prefix)
    q = queue(runner, target, scheduled=scheduled)
    assert run(runner, q)['status'] == 'SUCCEEDED'
    snapshot = runner.inspect(q['task_id']); before = frozen(runner, [q, target, *history])
    result = report(runner, q); row = result['queues'][0]; entry = row['targets'][0]
    assert row['plan_hash'] == q['plan_hash'] and row['journal_hash'] == snapshot['journal_hash']
    assert row['recorded_state'] == 'SUCCEEDED' and row['last_event'] == snapshot['events'][-1]
    assert entry['project'] == target['plan']['project'] and entry['goal'] == target['plan']['goal']
    assert entry['prepared_target'] == q['plan']['entries'][0]['target']
    receipt = next(e['detail'] for e in snapshot['events'] if e['state'] == 'STEP_SUCCEEDED')
    assert entry['completion_receipt'] == receipt and entry['receipt_state'] == RECEIPTS[0]
    assert row['recorded_elapsed_ns'] == (0 if scheduled else None)
    assert all(result[key] == 'NOT_CHECKED' for key in ('target_freshness','result_freshness','source_freshness','lineage_freshness'))
    assert before == frozen(runner, [q, target, *history]); check_hash(result)


@pytest.mark.parametrize('scheduled', [False, True])
@pytest.mark.parametrize('state', ['PREPARED','STARTED','STEP_STARTED','STEP_SUCCEEDED','SUCCEEDED','FAILED_BEFORE','FAILED_AFTER','UNCERTAIN','RECOVERY_REQUIRED','CANCELLED','CANCELLED_AFTER'])
def test_all_recorded_boundaries_are_observed_without_recovery_or_action(runner, env, monkeypatch, scheduled, state):
    ts = [successor(runner, env, monkeypatch)[0] for _ in range(2)]
    q = queue(runner, *ts, scheduled=scheduled); journal(runner, q, state)
    before = frozen(runner, [q,*ts]); result = report(runner, q); row = result['queues'][0]
    expected = ([RECEIPTS[0]]*2 if state == 'SUCCEEDED' else [RECEIPTS[0],RECEIPTS[2]] if state in ('STEP_SUCCEEDED','CANCELLED_AFTER') else
        [RECEIPTS[1],RECEIPTS[2]] if state in ('STEP_STARTED','FAILED_AFTER','UNCERTAIN','RECOVERY_REQUIRED') else [RECEIPTS[2]]*2)
    assert [t['receipt_state'] for t in row['targets']] == expected
    assert row['recorded_state'] == ('FAILED' if state.startswith('FAILED_') else 'RECOVERY_REQUIRED' if state == 'UNCERTAIN' else 'CANCELLED' if state == 'CANCELLED_AFTER' else state)
    assert result['status'] == 'REPORTED' and result['target_occurrences'] == 2
    assert result['projects'][0]['receipt_counts'] == {s:expected.count(s) for s in RECEIPTS}
    assert before == frozen(runner, [q,*ts])


def test_budget_stop_and_cancel_request_are_historical_not_new_admission_authority(runner, env, monkeypatch):
    t = successor(runner, env, monkeypatch)[0]; q = queue(runner, t, scheduled=True)
    journal(runner, q, 'BUDGET_EXHAUSTED'); runner.cancel(q['task_id'], q['plan_hash'])
    result = report(runner, q); row = result['queues'][0]
    assert row['recorded_state'] == 'BUDGET_EXHAUSTED' and row['cancellation_requested']
    assert row['budget'] == {'max_seconds':1} and row['recorded_elapsed_ns'] == 1_000_000_000
    assert row['next_step'] == 'INSPECT_UNTOUCHED_TARGETS_PREPARE_NEW_QUEUE'
    assert row['targets'][0]['receipt_state'] == RECEIPTS[2]
    assert runner.inspect(t['task_id'])['status'] == 'PREPARED'


@pytest.mark.parametrize('scheduled', [False, True])
def test_pending_cancellation_is_reported_without_appending_cancelled_event(runner, env, monkeypatch, scheduled):
    t = successor(runner, env, monkeypatch)[0]; q = queue(runner, t, scheduled=scheduled)
    runner.cancel(q['task_id'], q['plan_hash']); before = frozen(runner, [q,t])
    row = report(runner, q)['queues'][0]
    assert row['recorded_state'] == 'PREPARED' and row['cancellation_requested'] and row['next_step'] == 'CANCEL_REQUEST_PENDING'
    assert before == frozen(runner, [q,t])


def test_three_project_priority_report_and_occurrence_totals(runner, env, monkeypatch, clock):
    from freya.projects import ProjectService
    from test_replacement_continuation import stop
    from test_claimed_continuation import prepare as claimed
    for name in ('Lumen','Prism'):
        repo=env[0]/'Projects'/name; repo.mkdir(); (repo/'config.json').write_text('{}')
        projects=ProjectService(env[2],env[0]); packet=projects.prepare({'name':name,'canonical_path':f'Notion/{name}/{name}.md','aliases':[],
            'sources':[{'kind':'repository','path':f'Projects/{name}','scope':'tree'}]})
        projects.decide(packet['request_id'],'ACCEPT',reviewer='fixture',reason='Synthetic report project')
    ts=[successor(runner,env,monkeypatch,kinds=['json-check']*3)[0]]
    for name in ('Lumen','Prism'):
        leaves=[runner.prepare_check(name,[f'Projects/{name}/config.json']) for _ in range(2)]
        parent=runner.prepare_sequence(name,'Check this project.',[bind(t) for t in leaves],cancellable=True)
        stop(runner,parent,monkeypatch); ts.append(claimed(runner,parent))
    q=queue(runner,*ts,scheduled=True,priorities=[4,9,0]); before=report(runner,q)
    assert [t['project'] for t in before['queues'][0]['targets']]==['Lumen','UsageOS','Prism']
    assert [t['priority'] for t in before['queues'][0]['targets']]==[9,4,0]
    assert [t['input_index'] for t in before['queues'][0]['targets']]==[1,0,2]
    assert run(runner,q)['status']=='SUCCEEDED'
    result=report(runner,q)
    assert [p['project'] for p in result['projects']]==['Lumen','UsageOS','Prism']
    assert all(p['receipt_counts'][RECEIPTS[0]]==1 and p['target_occurrences']==1 for p in result['projects'])
    assert result['target_occurrences']==result['unique_target_plan_bindings']==3


def test_overlapping_queue_histories_are_flagged_and_never_merged(runner, env, monkeypatch, clock):
    t=successor(runner,env,monkeypatch)[0]; first=queue(runner,t); second=queue(runner,t,scheduled=True)
    assert run(runner,first)['status']=='SUCCEEDED'
    result=report(runner,second,first)
    assert result['target_occurrences']==2 and result['unique_target_plan_bindings']==1
    assert result['receipt_counts']=={RECEIPTS[0]:1,RECEIPTS[1]:0,RECEIPTS[2]:1}
    overlap=result['overlapping_targets'][0]
    assert overlap['task_id']==t['task_id']
    assert [o['queue_id'] for o in overlap['occurrences']]==[second['task_id'],first['task_id']]
    assert result['queues'][0]['recorded_state']=='PREPARED' and result['target_freshness']=='NOT_CHECKED'


@pytest.mark.parametrize('bad', [None,[],(),{},'task-'+'a'*32,[None],[True],['../escape'],['task-'+'a'*32,'bad'],['task-'+'a'*32]*2,['task-'+'a'*32]*11])
def test_all_input_validation_precedes_any_queue_access(runner, monkeypatch, bad):
    def forbidden(*args):raise AssertionError('invalid list must be rejected before access')
    monkeypatch.setattr(runner,'_backend',forbidden)
    with pytest.raises(TaskError):runner.report_queues(bad)


def test_maximum_explicit_queue_count_and_bound_report(runner, env, monkeypatch):
    t=successor(runner,env,monkeypatch)[0]; qs=[queue(runner,t) for _ in range(10)]
    result=report(runner,*qs)
    assert result['queues_observed']==10 and result['target_occurrences']==10 and len(result['overlapping_targets'])==1
    assert len(encoded(result))<=256000; check_hash(result)


@pytest.mark.parametrize('fault', ['missing','busy','control_busy','unsupported','unknown_schema','bad_plan','bad_journal','bad_cancel','unsafe_mode','plan_symlink','events_symlink','oversize','permission','unexpected'])
def test_unavailable_queue_does_not_hide_available_observations_or_leak_untrusted_content(runner, env, monkeypatch, fault):
    t=successor(runner,env,monkeypatch)[0]; good=queue(runner,t); bad=queue(runner,t,scheduled=True)
    path=folder(runner,bad); stack=None; unknown='UNVALIDATED_PRIVATE_CONTENT'
    if fault=='missing':shutil.rmtree(path)
    elif fault in ('busy','control_busy'):
        stack=runner.brief.workspace.task(bad['task_id'],control=fault=='control_busy'); stack.__enter__()
    elif fault=='unsupported':bad=child(runner,'json-check')
    elif fault=='unknown_schema':rewrite(runner,bad,lambda p:p.update(schema='freya.unknown.v1'))
    elif fault=='bad_plan':(path/'plan.json').write_text(json.dumps({'private':unknown}))
    elif fault=='bad_journal':(path/'events.jsonl').write_text(unknown)
    elif fault=='bad_cancel':(path/'cancel.json').write_bytes(encoded({'private':unknown})); (path/'cancel.json').chmod(0o600)
    elif fault=='unsafe_mode':path.chmod(0o755)
    elif fault in ('plan_symlink','events_symlink'):
        name='plan.json' if fault=='plan_symlink' else 'events.jsonl'
        private=env[0]/'private'; private.write_text(unknown); (path/name).unlink(); (path/name).symlink_to(private)
    elif fault=='oversize':(path/'events.jsonl').write_bytes(b'x'*64001)
    else:
        original=runner._backend
        def unavailable(task_id):
            if task_id==bad['task_id']:raise (PermissionError if fault=='permission' else RuntimeError)(unknown)
            return original(task_id)
        monkeypatch.setattr(runner,'_backend',unavailable)
    try:result=report(runner,bad,good)
    finally:
        if stack:stack.__exit__(None,None,None)
    assert result['status']=='PARTIAL' and result['queues_unavailable']==result['queues_observed']==1
    assert result['queues'][0]['availability']=='UNAVAILABLE' and 'targets' not in result['queues'][0]
    assert result['queues'][1]['task_id']==good['task_id'] and len(result['projects'])==1
    assert unknown not in json.dumps(result); check_hash(result)
    expected='QUEUE_NOT_FOUND' if fault=='missing' else 'QUEUE_BUSY' if fault in ('busy','control_busy') else 'NOT_AN_EXECUTION_QUEUE' if fault in ('unsupported','unknown_schema') else 'QUEUE_RECORD_UNAVAILABLE'
    assert result['queues'][0]['code']==expected


def test_all_missing_queues_report_no_successful_work(runner):
    result=runner.report_queues(['task-'+'a'*32,'task-'+'b'*32])
    assert result['status']=='PARTIAL' and result['queues_observed']==result['target_occurrences']==0
    assert not result['projects'] and not result['overlapping_targets']


@pytest.mark.parametrize('scheduled', [False,True])
def test_no_target_ancestor_source_registry_clock_model_or_network_access(runner,env,monkeypatch,wire,scheduled):
    t,history=successor(runner,env,monkeypatch,count=1,kinds=['github-check']*3)
    q=queue(runner,t,scheduled=scheduled); calls=len(wire[0]); before=frozen(runner,[q,t,*history])
    workspace=runner.brief.workspace; original=workspace.task; seen=[]
    @contextmanager
    def only_queue(task_id,**kwargs):
        assert task_id==q['task_id'],'report may only acquire explicit queue leases'
        seen.append((task_id,kwargs.get('control',False)))
        with original(task_id,**kwargs) as handle:yield handle
    def forbidden(*args,**kwargs):raise AssertionError('report cannot act, verify, start a clock or read targets')
    with monkeypatch.context() as patch:
        patch.setattr(workspace,'task',only_queue)
        patch.setattr('freya.queue_scheduling._clock_ns',forbidden)
        patch.setattr(TaskHandle,'append_event',forbidden)
        patch.setattr(TaskHandle,'create',forbidden)
        patch.setattr(runner.sequence,'_run_locked',forbidden)
        patch.setattr(runner.sequence,'_verify_locked',forbidden)
        patch.setattr(runner.sequence,'_load',forbidden)
        result=report(runner,q)
    assert result['status']=='REPORTED' and calls==len(wire[0]) and before==frozen(runner,[q,t,*history])
    assert any(control for _,control in seen)
    # Even missing targets/ancestors and changed source evidence cannot be read as freshness.
    for task in [t,*history]:shutil.rmtree(folder(runner,task))
    env[1].write_text('changed fixture source')
    assert report(runner,q)==result


def test_report_hash_tracks_observed_history_and_is_deterministic(runner,env,monkeypatch):
    t=successor(runner,env,monkeypatch)[0]; q=queue(runner,t)
    before=report(runner,q); assert before==report(runner,q)
    runner.cancel(q['task_id'],q['plan_hash']); after=report(runner,q)
    assert after['report_hash']!=before['report_hash']
    assert after['queues'][0]['journal_hash']==before['queues'][0]['journal_hash']; check_hash(after)


def test_report_redacts_before_hashing_and_cli_redaction_is_idempotent(runner,env,monkeypatch):
    from freya.review import _redact
    t=successor(runner,env,monkeypatch)[0]; q=queue(runner,t)
    original=runner.execution.reconcile
    secret='sk-proj-'+'x'*100
    def snapshot(task_id):
        result=original(task_id); result['plan']['entries'][0]['plan']['goal']=secret; return result
    monkeypatch.setattr(runner.execution,'reconcile',snapshot)
    result=report(runner,q)
    assert secret not in json.dumps(result) and 'REDACTED' in json.dumps(result)
    assert result==_redact(result); check_hash(result)


def test_encoded_report_byte_limit_refuses_oversized_output(runner,env,monkeypatch):
    t=successor(runner,env,monkeypatch)[0]; q=queue(runner,t)
    monkeypatch.setattr('freya.queue_reporting.MAX_REPORT_BYTES',100)
    with pytest.raises(TaskError,match='REPORT_BYTE_BUDGET'):report(runner,q)


@pytest.mark.parametrize('scheduled',[False,True])
@pytest.mark.parametrize('state',['STARTED','STEP_STARTED','STEP_SUCCEEDED','SUCCEEDED'])
@pytest.mark.parametrize('after',[False,True])
def test_real_interruption_report_never_records_recovery_or_adopts_unreceipted_success(runner,env,monkeypatch,clock,scheduled,state,after):
    ts=[successor(runner,env,monkeypatch)[0] for _ in range(1 if state=='SUCCEEDED' else 2)]
    q=queue(runner,*ts,scheduled=scheduled); append=TaskHandle.append_event
    def interrupt(handle,event):
        if event['plan_hash']==q['plan_hash'] and event['state']==state:
            if after:append(handle,event)
            raise KeyboardInterrupt()
        return append(handle,event)
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle,'append_event',interrupt)
        with pytest.raises(KeyboardInterrupt):run(runner,q)
    before=frozen(runner,[q,*ts]); snapshot=runner.inspect(q['task_id'])
    result=report(runner,q); row=result['queues'][0]
    assert row['recorded_state']==snapshot['status'] and row['journal_hash']==snapshot['journal_hash']
    assert result['receipt_counts'][RECEIPTS[0]]==sum(e['state']=='STEP_SUCCEEDED' for e in snapshot['events'])
    if state=='STEP_SUCCEEDED' and not after:
        assert runner.inspect(ts[0]['task_id'])['status']=='SUCCEEDED'
        assert row['targets'][0]['receipt_state']==RECEIPTS[1]
    assert before==frozen(runner,[q,*ts])


def test_report_takes_both_queue_leases_while_validating_snapshot(runner,env,monkeypatch):
    t=successor(runner,env,monkeypatch)[0]; q=queue(runner,t); original=runner.execution._load
    def load(handle,task_id,*args):
        for control in (False,True):
            with pytest.raises(TaskError,match='TASK_BUSY'):
                with runner.brief.workspace.task(task_id,control=control):pass
        return original(handle,task_id,*args)
    monkeypatch.setattr(runner.execution,'_load',load)
    assert report(runner,q)['status']=='REPORTED'


def test_snapshot_is_per_queue_not_a_claim_of_atomic_cross_queue_state(runner,env,monkeypatch):
    t=successor(runner,env,monkeypatch)[0]; first=queue(runner,t); second=queue(runner,t)
    original=runner.execution.reconcile
    def snapshot(task_id):
        result=original(task_id)
        if task_id==first['task_id']:runner.cancel(second['task_id'],second['plan_hash'])
        return result
    monkeypatch.setattr(runner.execution,'reconcile',snapshot)
    result=report(runner,first,second)
    assert result['consistency']=='PER_QUEUE_LEASED_NOT_ATOMIC_ACROSS_QUEUES'
    assert [q['cancellation_requested'] for q in result['queues']]==[False,True]


@pytest.mark.parametrize('change',['priority','elapsed','terminal_receipt','extra_detail','forged_binding'])
def test_forged_schedule_and_receipts_never_contribute_to_project_totals(runner,env,monkeypatch,change):
    t=successor(runner,env,monkeypatch)[0]; q=queue(runner,t,scheduled=True)
    if change=='priority':rewrite(runner,q,lambda p:p['entries'][0].update(priority=True))
    elif change=='forged_binding':rewrite(runner,q,lambda p:p['entries'][0]['target'].update(plan_hash='a'*64))
    else:
        journal(runner,q,'SUCCEEDED'); path=folder(runner,q)/'events.jsonl'
        events=[json.loads(l) for l in path.read_bytes().splitlines()]
        if change=='elapsed':events[2]['detail']['elapsed_ns']=1_000_000_000
        elif change=='terminal_receipt':events[3]['detail']['target_journal_hash']='bad'
        else:events[3]['detail']['unverified']='private'
        path.write_bytes(b''.join(encoded(e)+b'\n' for e in events))
    result=report(runner,q)
    assert result['status']=='PARTIAL' and result['target_occurrences']==0 and not result['projects']
    assert result['queues'][0]['code']=='QUEUE_RECORD_UNAVAILABLE'


def test_cli_missing_workspace_is_not_created(env,tmp_path,capsys):
    from freya.task_cli import main
    missing=tmp_path/'missing-tasks'
    code=main(['--db-path',str(env[2].db_path),'--vault-root',str(env[0]),'--task-dir',str(missing),
        'report-queues','--queue','task-'+'a'*32])
    assert code==2 and not missing.exists()
    assert 'error' in json.loads(capsys.readouterr().out)
