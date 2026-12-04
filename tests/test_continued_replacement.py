"""Continuation never resets the original two-replacement allowance."""
import json
import pytest
from freya.task_tools import TaskError, TaskHandle, encoded
from test_child_replacement import runner, env, wire, failed, files
from test_task_sequences import child, bind, run, folder, rewrite, settings
from test_replacement_continuation import prepare as continue_task, stop, history, anchor


def prepare(runner, source, candidate):
    return runner.prepare_replacement(source['task_id'],source['plan_hash'],runner.inspect(source['task_id'])['journal_hash'],bind(candidate),continued=True)


def failed_continuation(runner,env,monkeypatch,*,legacy=False,index=1,stops=0,selected=False,modeled=False,cancellable=False):
    root,tasks,old=failed(runner,env,index,fix=False,selected=selected,modeled=modeled,cancellable=cancellable)
    replacement=runner.prepare_replacement(root['task_id'],root['plan_hash'],runner.inspect(root['task_id'])['journal_hash'],bind(old),repeatable=not legacy)
    source=replacement
    ancestors=[root,replacement,tasks[index]]
    for n in range(stops+1):
        stop(runner,source,monkeypatch)
        source=continue_task(runner,source)
        if n<stops:ancestors.append(source)
    assert run(runner,source)['status']=='FAILED'
    (env[0]/'Projects/UsageOS/repair.json').write_text('{}')
    if selected:
        candidate=runner.prepare_goal('UsageOS','Check these exact inputs.',['brief','json-check'],**settings(paths=['Projects/UsageOS/repair.json']),select='json-check')
    else:candidate=runner.prepare_check('UsageOS',['Projects/UsageOS/repair.json'])
    return source,candidate,tasks,old,ancestors


def stable(runner,tasks):
    return [{p.name:p.read_bytes() for p in folder(runner,t).iterdir() if p.name not in ('.lock','.control.lock','replacement.json')}
            for t in tasks]


@pytest.mark.parametrize('legacy',[False,True])
@pytest.mark.parametrize('index',range(3))
@pytest.mark.parametrize('stops',range(4))
def test_remaining_replacement_keeps_all_flat_history_and_exact_suffix(runner,env,monkeypatch,legacy,index,stops):
    source,candidate,tasks,old,ancestors=failed_continuation(runner,env,monkeypatch,legacy=legacy,index=index,stops=stops)
    historical=[source,old,*ancestors,*tasks[:index+1]]
    before=stable(runner,historical)
    result=prepare(runner,source,candidate)
    receipt=result['plan']['replacement']
    assert result['plan']['schema']=='freya.sequence-task.v10'
    assert len(receipt['replacement_sources'])==1 and len(receipt['continuation_sources'])==stops+1
    assert len(receipt['prefix'])==index
    assert result['plan']['goal']==source['plan']['goal']
    assert [c['task_id'] for c in result['plan']['children']]==[candidate['task_id'],*[t['task_id'] for t in tasks[index+1:]]]
    assert prepare(runner,source,candidate)['task_id']==result['task_id']
    assert runner.inspect(source['task_id'])['replacement_successor']['task_id']==result['task_id']
    assert run(runner,result)['status']=='SUCCEEDED'
    assert len(runner.verify(result['task_id'])['verification'])==3
    assert run(runner,result)['replayed']
    assert prepare(runner,source,candidate)['status']=='SUCCEEDED'
    assert stable(runner,historical)==before


@pytest.mark.parametrize('modeled,cancellable',[(False,False),(True,False),(False,True),(True,True)])
def test_selected_intent_and_all_original_schemas_keep_the_same_budget(runner,env,monkeypatch,modeled,cancellable):
    source,candidate,tasks,old,ancestors=failed_continuation(runner,env,monkeypatch,selected=True,modeled=modeled,cancellable=cancellable)
    result=prepare(runner,source,candidate)
    assert run(runner,result)['status']=='SUCCEEDED'
    assert len(runner.verify(result['task_id'])['verification'])==3


@pytest.mark.parametrize('with_prefix',[False,True])
def test_later_failed_slot_preserves_completed_replacement_and_grows_prefix(runner,env,monkeypatch,with_prefix):
    a=env[0]/'Projects/UsageOS/a.json';b=env[0]/'Projects/UsageOS/b.json';a.write_text('{bad:}');b.write_text('{bad:}')
    tasks=([child(runner,'json-check')] if with_prefix else [])+[runner.prepare_check('UsageOS',[f'Projects/UsageOS/{n}.json']) for n in ['a','b']]
    if not with_prefix:tasks.append(child(runner,'brief'))
    root=runner.prepare_sequence('UsageOS','Finish the same fixed inputs.',[bind(t) for t in tasks]);assert run(runner,root)['status']=='FAILED'
    a.write_text('{}');old=runner.prepare_check('UsageOS',['Projects/UsageOS/a.json'])
    replacement=runner.prepare_replacement(root['task_id'],root['plan_hash'],runner.inspect(root['task_id'])['journal_hash'],bind(old),repeatable=True)
    stop(runner,replacement,monkeypatch,1);source=continue_task(runner,replacement);assert run(runner,source)['status']=='FAILED'
    b.write_text('{}');candidate=runner.prepare_check('UsageOS',['Projects/UsageOS/b.json']);before=files(runner,old)
    result=prepare(runner,source,candidate)
    assert len(result['plan']['replacement']['prefix'])==1+int(with_prefix)
    assert run(runner,result)['status']=='SUCCEEDED' and len(runner.verify(result['task_id'])['verification'])==3
    assert files(runner,old)==before


def test_two_prior_replacements_exhaust_budget_after_continuation(runner,env,monkeypatch):
    replacement,tasks,old,ancestors=anchor(runner,env,'v8-two',index=1)
    stop(runner,replacement,monkeypatch);source=continue_task(runner,replacement)
    def fail(*args):raise TaskError('FIXTURE_PREWRITE_FAILURE')
    with monkeypatch.context() as patch:
        patch.setattr('freya.terminal.execute',fail);assert run(runner,source)['status']=='FAILED'
    candidate=runner.prepare_check('UsageOS',['Projects/UsageOS/repair.json']);before=set(runner.brief.workspace.root.iterdir())
    with pytest.raises(TaskError,match='LIMIT_REACHED'):prepare(runner,source,candidate)
    assert before==set(runner.brief.workspace.root.iterdir()) and not (folder(runner,source)/'replacement.json').exists()


@pytest.mark.parametrize('kind',['brief','json-check'])
@pytest.mark.parametrize('recovered',[False,True])
def test_failed_or_confirmed_recovered_local_child_can_use_remaining_allowance(runner,env,monkeypatch,kind,recovered):
    tasks=[child(runner,kind),child(runner,'json-check')]
    root=runner.prepare_sequence('UsageOS','Complete original fixed work.',[bind(t) for t in tasks])
    def fail(*args):raise TaskError('FIXTURE_PREWRITE_FAILURE')
    target='freya.tasks.verify_evidence' if kind=='brief' else 'freya.terminal.execute'
    with monkeypatch.context() as patch:
        patch.setattr(target,fail);assert run(runner,root)['status']=='FAILED'
    old=child(runner,kind);replacement=runner.prepare_replacement(root['task_id'],root['plan_hash'],runner.inspect(root['task_id'])['journal_hash'],bind(old),repeatable=True)
    stop(runner,replacement,monkeypatch);source=continue_task(runner,replacement)
    if recovered:
        original=TaskHandle.append_event
        def append(handle,event):
            if event['plan_hash']==old['plan_hash'] and event['state']=='SUCCEEDED':raise KeyboardInterrupt()
            return original(handle,event)
        with monkeypatch.context() as patch:
            patch.setattr(TaskHandle,'append_event',append)
            with pytest.raises(KeyboardInterrupt):run(runner,source)
        assert run(runner,source)['status']=='RECOVERY_REQUIRED'
        with pytest.raises(TaskError,match='FAILED_OR_RECOVERED'):prepare(runner,source,child(runner,kind))
        assert runner.recover(old['task_id'],old['plan_hash'])['status']=='ROLLED_BACK'
    else:
        with monkeypatch.context() as patch:
            patch.setattr(target,fail);assert run(runner,source)['status']=='FAILED'
    result=prepare(runner,source,child(runner,kind))
    assert run(runner,result)['status']=='SUCCEEDED'
    assert len(runner.verify(result['task_id'])['verification'])==2


@pytest.mark.parametrize('change',['root_report','latest_report','root_journal','latest_journal','root_claim','continuation_claim','replacement_claim','cancel','prefix_artifact','prefix_source','candidate_source','suffix_state','suffix_output'])
def test_pinned_history_and_inputs_are_checked_before_new_actions(runner,env,monkeypatch,change):
    source,candidate,tasks,old,ancestors=failed_continuation(runner,env,monkeypatch)
    result=prepare(runner,source,candidate)
    if change in ('root_report','latest_report','prefix_artifact'):
        task={'root_report':tasks[1],'latest_report':old,'prefix_artifact':tasks[0]}[change]
        (folder(runner,task)/'check.json').write_text('{}')
    elif change in ('root_journal','latest_journal'):
        path=folder(runner,ancestors[0] if change=='root_journal' else source)/'events.jsonl'
        events=[json.loads(line) for line in path.read_bytes().splitlines()];events[-1]['time']='changed';path.write_bytes(b''.join(encoded(e)+b'\n' for e in events))
    elif change in ('root_claim','continuation_claim','replacement_claim'):
        task,name={'root_claim':(ancestors[0],'replacement.json'),'continuation_claim':(ancestors[1],'continuation.json'),'replacement_claim':(source,'replacement.json')}[change]
        path=folder(runner,task)/name;claim=json.loads(path.read_bytes());claim['plan_hash']='0'*64;path.write_bytes(encoded(claim))
    elif change=='cancel':runner.cancel(source['task_id'],source['plan_hash'])
    elif change=='prefix_source':(env[0]/settings()['paths'][0]).write_text('{"new":true}')
    elif change=='candidate_source':(env[0]/'Projects/UsageOS/repair.json').write_text('{"new":true}')
    elif change=='suffix_state':run(runner,tasks[2])
    else:
        path=folder(runner,tasks[2])/'check.json';path.write_text('{}');path.chmod(0o600)
    before=stable(runner,[result,candidate,tasks[2]])
    with pytest.raises(TaskError):run(runner,result)
    assert before==stable(runner,[result,candidate,tasks[2]])


@pytest.mark.parametrize('lease',['root','root_control','root_failed','anchor','anchor_control','source','source_control','failed','prefix','candidate','suffix'])
def test_all_unique_source_control_and_child_leases_are_required(runner,env,monkeypatch,lease):
    source,candidate,tasks,old,ancestors=failed_continuation(runner,env,monkeypatch)
    task={'root':ancestors[0],'root_control':ancestors[0],'root_failed':tasks[1],'anchor':ancestors[1],'anchor_control':ancestors[1],
          'source':source,'source_control':source,'failed':old,'prefix':tasks[0],'candidate':candidate,'suffix':tasks[2]}[lease]
    with runner.brief.workspace.task(task['task_id'],control=lease.endswith('_control')):
        with pytest.raises(TaskError,match='TASK_BUSY'):prepare(runner,source,candidate)
    result=prepare(runner,source,candidate)
    with runner.brief.workspace.task(task['task_id'],control=lease.endswith('_control')):
        with pytest.raises(TaskError,match='TASK_BUSY'):run(runner,result)
    assert runner.inspect(result['task_id'])['status']=='PREPARED'


@pytest.mark.parametrize('change',['paths','capability','selection','ran','output','stale','historical_candidate'])
def test_new_candidate_keeps_intent_scope_and_fresh_prepared_state(runner,env,monkeypatch,change):
    source,candidate,tasks,old,ancestors=failed_continuation(runner,env,monkeypatch)
    if change=='paths':candidate=child(runner,'json-check')
    elif change=='capability':candidate=child(runner,'brief')
    elif change=='selection':candidate=runner.prepare_goal('UsageOS','Changed goal.',['json-check'],paths=['Projects/UsageOS/repair.json'],select='json-check')
    elif change=='ran':run(runner,candidate)
    elif change=='output':
        path=folder(runner,candidate)/'check.json';path.write_text('{}');path.chmod(0o600)
    elif change=='stale':(env[0]/'Projects/UsageOS/repair.json').write_text('{"new":true}')
    else:candidate=tasks[1]
    with pytest.raises(TaskError):prepare(runner,source,candidate)
    assert not (folder(runner,source)/'replacement.json').exists()


@pytest.mark.parametrize('change',['source','prefix','failed','prior','continuation','goal','suffix','profile','source_cycle'])
def test_forged_v10_cannot_drop_lineage_or_reset_bounds(runner,env,monkeypatch,change):
    source,candidate,tasks,old,ancestors=failed_continuation(runner,env,monkeypatch)
    result=prepare(runner,source,candidate)
    def mutate(p):
        r=p['replacement']
        if change=='source':r['source']['journal_hash']='0'*64
        elif change=='prefix':r['prefix'][0]['verification_sha256']='0'*64
        elif change=='failed':r['failed']['journal_hash']='0'*64
        elif change=='prior':r['replacement_sources']=[]
        elif change=='continuation':r['continuation_sources']=[]
        elif change=='goal':p['goal']='Changed goal'
        elif change=='suffix':p['children'].pop()
        elif change=='profile':p['profile']['max_replacements']=3
        else:r['source']['task_id']=r['continuation_sources'][0]['task_id']
    result['plan_hash']=rewrite(runner,result,mutate);before=files(runner,candidate)
    with pytest.raises(TaskError):run(runner,result)
    assert before==files(runner,candidate)


@pytest.mark.parametrize('after_claim',[False,True])
def test_publication_crash_is_inert_or_same_successor(runner,env,monkeypatch,after_claim):
    source,candidate,tasks,old,ancestors=failed_continuation(runner,env,monkeypatch)
    known=set(runner.brief.workspace.root.iterdir());original=TaskHandle.create
    def create(handle,name,data):
        if name=='replacement.json' and not after_claim:raise OSError('before publication')
        result=original(handle,name,data)
        if name=='replacement.json':raise OSError('after publication')
        return result
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle,'create',create)
        with pytest.raises(OSError):prepare(runner,source,candidate)
    orphan=runner.inspect(next(iter(set(runner.brief.workspace.root.iterdir())-known)).name)
    if not after_claim:
        with pytest.raises(TaskError,match='CLAIM_CHANGED'):run(runner,orphan)
    result=prepare(runner,source,candidate)
    assert (result['task_id']==orphan['task_id'])==after_claim
    if not after_claim:
        with pytest.raises(TaskError,match='CLAIM_CHANGED'):run(runner,orphan)
    assert run(runner,result)['status']=='SUCCEEDED'


@pytest.mark.parametrize('when',['before','after_candidate'])
def test_cancellation_only_stops_new_admissions(runner,env,monkeypatch,when):
    source,candidate,tasks,old,ancestors=failed_continuation(runner,env,monkeypatch)
    result=prepare(runner,source,candidate);before=stable(runner,[source,old,*ancestors])
    if when=='before':runner.cancel(result['task_id'],result['plan_hash'])
    original=runner.check._run_locked
    def action(handle,task_id,digest):
        outcome=original(handle,task_id,digest)
        if task_id==candidate['task_id']:runner.cancel(result['task_id'],result['plan_hash'])
        return outcome
    with monkeypatch.context() as patch:
        patch.setattr(runner.check,'_run_locked',action);assert run(runner,result)['status']=='CANCELLED'
    assert runner.inspect(tasks[2]['task_id'])['status']=='PREPARED'
    assert runner.reconcile(result['task_id'])['next_step']=='POST_REPLACEMENT_CONTINUATION_PREVIEW_AVAILABLE'
    assert runner.reconcile(result['task_id'])['replacement_continuation'] is None
    assert stable(runner,[source,old,*ancestors])==before


def test_completed_replay_needs_no_ancestors_or_failed_tasks(runner,env,monkeypatch):
    source,candidate,tasks,old,ancestors=failed_continuation(runner,env,monkeypatch)
    result=prepare(runner,source,candidate);assert run(runner,result)['status']=='SUCCEEDED'
    for task in [source,old,*ancestors]:
        directory=folder(runner,task);directory.rename(directory.with_name('hidden-'+directory.name))
    assert run(runner,result)['status']=='SUCCEEDED'
    with pytest.raises((TaskError,OSError)):runner.verify(result['task_id'])


def test_one_claim_no_sibling_and_budget_before_task_creation(runner,env,monkeypatch):
    source,candidate,tasks,old,ancestors=failed_continuation(runner,env,monkeypatch)
    before=set(runner.brief.workspace.root.iterdir())
    with monkeypatch.context() as patch:
        patch.setattr('freya.continued_replacement.MAX_PLAN_BYTES',1)
        with pytest.raises(TaskError,match='BYTE_BUDGET'):prepare(runner,source,candidate)
    assert before==set(runner.brief.workspace.root.iterdir())
    result=prepare(runner,source,candidate)
    with pytest.raises(TaskError,match='ALREADY_CLAIMED'):prepare(runner,source,runner.prepare_check('UsageOS',['Projects/UsageOS/repair.json']))
    assert run(runner,result)['status']=='SUCCEEDED'


@pytest.mark.parametrize('policy',['v5','v6','v7','v8','v9','v10'])
def test_v10_cannot_be_used_to_reset_any_existing_policy(runner,env,monkeypatch,policy):
    source,candidate,tasks,old,ancestors=failed_continuation(runner,env,monkeypatch)
    result=prepare(runner,source,candidate);runner.cancel(result['task_id'],result['plan_hash']);assert run(runner,result)['status']=='CANCELLED'
    snapshot=runner.inspect(result['task_id'])
    with pytest.raises(TaskError):
        if policy in ('v5','v6','v9'):
            runner.prepare_continuation(result['task_id'],result['plan_hash'],snapshot['journal_hash'],repeatable=policy=='v6',replacement_aware=policy=='v9')
        else:
            runner.prepare_replacement(result['task_id'],result['plan_hash'],snapshot['journal_hash'],bind(child(runner,'json-check')),repeatable=policy=='v8',continued=policy=='v10')


@pytest.mark.parametrize('repeatable,continued',[(True,True),(False,1),(0,True),(False,None)])
def test_policy_flags_require_real_booleans_and_one_policy(runner,repeatable,continued):
    with pytest.raises(TaskError,match='INVALID_REPLACEMENT_POLICY'):
        runner.prepare_replacement('invalid','0'*64,'0'*64,{},repeatable=repeatable,continued=continued)


def test_historical_success_after_recovery_is_never_replaced(runner,env,monkeypatch):
    source,candidate,tasks,old,ancestors=failed_continuation(runner,env,monkeypatch)
    from freya.terminal_tasks import _record_check
    path=folder(runner,old)/'events.jsonl';events=[json.loads(line) for line in path.read_bytes().splitlines()]
    events[-1]['state']='SUCCEEDED';path.write_bytes(b''.join(encoded(e)+b'\n' for e in events))
    with runner.brief.workspace.task(old['task_id']) as handle:_record_check(handle,events,old['plan_hash'],'RECOVERY_REQUIRED',code='fixture')
    runner.recover(old['task_id'],old['plan_hash'])
    with pytest.raises(TaskError,match='FAILED_OR_RECOVERED'):prepare(runner,source,candidate)


def test_owned_failure_with_uncertain_parent_delivery_can_be_inspected_explicitly(runner,env,monkeypatch):
    root,tasks,old=failed(runner,env,1,fix=False)
    replacement=runner.prepare_replacement(root['task_id'],root['plan_hash'],runner.inspect(root['task_id'])['journal_hash'],bind(old),repeatable=True)
    stop(runner,replacement,monkeypatch);source=continue_task(runner,replacement)
    original=runner.check._run_locked
    def action(handle,task_id,digest):
        original(handle,task_id,digest);raise RuntimeError('lost delivery')
    with monkeypatch.context() as patch:
        patch.setattr(runner.check,'_run_locked',action);assert run(runner,source)['status']=='RECOVERY_REQUIRED'
    assert runner.inspect(source['task_id'])['events'][-1]['detail']['code']=='CHILD_ACTION_UNCERTAIN'
    (env[0]/'Projects/UsageOS/repair.json').write_text('{}')
    result=prepare(runner,source,runner.prepare_check('UsageOS',['Projects/UsageOS/repair.json']))
    assert run(runner,result)['status']=='SUCCEEDED'


def test_all_leases_remain_held_during_claim_publication_and_action(runner,env,monkeypatch):
    source,candidate,tasks,old,ancestors=failed_continuation(runner,env,monkeypatch)
    def held():
        for task in [source,old,*ancestors,*tasks,candidate]:
            with pytest.raises(TaskError,match='TASK_BUSY'):
                with runner.brief.workspace.task(task['task_id']):pass
        for task in [source,ancestors[0],ancestors[1]]:
            with pytest.raises(TaskError,match='TASK_BUSY'):
                with runner.brief.workspace.task(task['task_id'],control=True):pass
    original=TaskHandle.create
    def create(handle,name,data):
        if name=='replacement.json':held()
        return original(handle,name,data)
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle,'create',create);result=prepare(runner,source,candidate)
    original_run=runner.check._run_locked
    def action(handle,task_id,digest):
        if task_id==candidate['task_id']:held()
        return original_run(handle,task_id,digest)
    monkeypatch.setattr(runner.check,'_run_locked',action);assert run(runner,result)['status']=='SUCCEEDED'


def test_service_prefix_verified_once_and_completed_replay_has_no_gets(runner,env,monkeypatch,wire):
    path=env[0]/'Projects/UsageOS/repair.json';path.write_text('{bad:}')
    tasks=[child(runner,'github-check'),runner.prepare_check('UsageOS',['Projects/UsageOS/repair.json']),child(runner,'brief')]
    root=runner.prepare_sequence('UsageOS','Finish exact mixed work.',[bind(t) for t in tasks]);assert run(runner,root)['status']=='FAILED'
    old=runner.prepare_check('UsageOS',['Projects/UsageOS/repair.json']);replacement=runner.prepare_replacement(root['task_id'],root['plan_hash'],runner.inspect(root['task_id'])['journal_hash'],bind(old),repeatable=True)
    stop(runner,replacement,monkeypatch);source=continue_task(runner,replacement);assert run(runner,source)['status']=='FAILED'
    path.write_text('{}');candidate=runner.prepare_check('UsageOS',['Projects/UsageOS/repair.json'])
    calls=len(wire[0]);result=prepare(runner,source,candidate);assert len(wire[0])==calls+1
    calls=len(wire[0]);assert run(runner,result)['status']=='SUCCEEDED' and len(wire[0])==calls+1
    calls=len(wire[0]);assert run(runner,result)['replayed'] and len(wire[0])==calls
    assert len(runner.verify(result['task_id'])['verification'])==3 and len(wire[0])==calls+1


def test_failed_v10_stops_suffix_and_has_no_third_replacement(runner,env,monkeypatch):
    source,candidate,tasks,old,ancestors=failed_continuation(runner,env,monkeypatch)
    (env[0]/'Projects/UsageOS/repair.json').write_text('{still_bad:}')
    candidate=runner.prepare_check('UsageOS',['Projects/UsageOS/repair.json']);result=prepare(runner,source,candidate)
    assert run(runner,result)['status']=='FAILED' and runner.inspect(tasks[2]['task_id'])['status']=='PREPARED'
    assert prepare(runner,source,candidate)['status']=='FAILED'
    with pytest.raises(TaskError):prepare(runner,result,runner.prepare_check('UsageOS',['Projects/UsageOS/repair.json']))
