"""Inspected prefix reuse never retries an uncertain or completed child action."""
import json
import pytest
from freya import task_cli
from freya.task_tools import TaskError, TaskHandle, encoded
from test_task_sequences import runner,env,wire,child,bind,run,folder,rewrite
from test_sequence_ordering import model


def stopped(runner,monkeypatch,count=1,*,modeled=False,kinds=None):
    tasks=[child(runner,k) for k in (kinds or ['brief','json-check','github-check'])]
    source=runner.prepare_sequence('UsageOS','Complete these fixed project tasks.',[bind(t) for t in tasks],cancellable=True,
        **({'client':model(['step1','step2','step3'])} if modeled else {}))
    with monkeypatch.context() as patch:
        if count:
            backend=runner._backend(tasks[count-1]['task_id']);original=backend._run_locked
            def action(handle,task_id,digest):
                result=original(handle,task_id,digest)
                if task_id==tasks[count-1]['task_id']:runner.cancel(source['task_id'],source['plan_hash'])
                return result
            patch.setattr(backend,'_run_locked',action)
        else:runner.cancel(source['task_id'],source['plan_hash'])
        assert run(runner,source)['status']=='CANCELLED'
    return source,tasks


def prepare(runner,source):
    snapshot=runner.inspect(source['task_id'])
    return runner.prepare_continuation(source['task_id'],source['plan_hash'],snapshot['journal_hash'])


@pytest.mark.parametrize('count',range(3))
@pytest.mark.parametrize('modeled',[False,True])
def test_stopped_prefix_to_new_plan_preserves_history_and_runs_only_suffix(runner,monkeypatch,wire,count,modeled):
    source,tasks=stopped(runner,monkeypatch,count,modeled=modeled)
    original={p.name:p.read_bytes() for p in folder(runner,source).iterdir() if p.name in ['plan.json','events.jsonl','cancel.json']}
    prefix=[runner.inspect(t['task_id'])['events'] for t in tasks[:count]]
    resumed=prepare(runner,source)
    assert resumed['plan']['schema']=='freya.sequence-task.v5' and len(resumed['plan']['children'])==3-count
    assert resumed['plan']['goal']==source['plan']['goal']
    assert run(runner,resumed)['status']=='SUCCEEDED'
    assert len(runner.verify(resumed['task_id'])['verification'])==3
    calls=len(wire[0]);assert run(runner,resumed)['replayed'] and len(wire[0])==calls
    assert prefix==[runner.inspect(t['task_id'])['events'] for t in tasks[:count]]
    assert original=={name:(folder(runner,source)/name).read_bytes() for name in original}


@pytest.mark.parametrize("modeled",[False,True])
def test_unflushed_parent_receipt_adopts_only_exact_admitted_success(runner,monkeypatch,wire,modeled):
    tasks=[child(runner,k) for k in ['brief','json-check']]
    source=runner.prepare_sequence('UsageOS','Goal.',[bind(t) for t in tasks],**({'client':model(['step1','step2'])} if modeled else {}))
    original=TaskHandle.append_event
    def append(handle,event):
        if event['plan_hash']==source['plan_hash'] and event['state']=='STEP_SUCCEEDED':raise KeyboardInterrupt()
        return original(handle,event)
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle,'append_event',append)
        with pytest.raises(KeyboardInterrupt):run(runner,source)
    assert run(runner,source)['status']=='RECOVERY_REQUIRED'
    resumed=prepare(runner,source)
    assert len(resumed['plan']['continuation']['prefix'])==1
    assert run(runner,resumed)['status']=='SUCCEEDED'


@pytest.mark.parametrize('child_state',['STARTED','CREATED','FAILED','ROLLED_BACK'])
def test_uncertain_failed_or_recovered_children_are_not_retried(runner,monkeypatch,child_state):
    source,tasks=stopped(runner,monkeypatch,0,kinds=['brief','brief','brief'])
    path=folder(runner,tasks[0])/'events.jsonl'
    event=json.loads(path.read_bytes())
    # Use real backend event helpers to make a valid journal of the given state.
    from freya.tasks import _record
    with runner.brief.workspace.task(tasks[0]['task_id']) as handle:
        events=[event];_record(handle,events,tasks[0]['plan_hash'],'STARTED')
        if child_state=='CREATED':_record(handle,events,tasks[0]['plan_hash'],'CREATED',ownership={'device':1,'inode':1})
        elif child_state=='FAILED':_record(handle,events,tasks[0]['plan_hash'],'FAILED',code='fixture')
        elif child_state=='ROLLED_BACK':_record(handle,events,tasks[0]['plan_hash'],'ROLLED_BACK')
    with pytest.raises(TaskError):prepare(runner,source)
    assert len(list(runner.brief.workspace.root.iterdir()))==4


@pytest.mark.parametrize('change',['source_journal','cancel','prefix_artifact','prefix_source','suffix_state','suffix_output'])
def test_changed_snapshots_or_outputs_block_run_before_suffix_action(runner,env,monkeypatch,wire,change):
    source,tasks=stopped(runner,monkeypatch,1)
    resumed=prepare(runner,source)
    if change=='source_journal':
        path=folder(runner,source)/'events.jsonl';events=[json.loads(l) for l in path.read_bytes().splitlines()];events[-1]['time']='changed'
        path.write_bytes(b''.join(encoded(e)+b'\n' for e in events))
    elif change=='cancel':(folder(runner,source)/'cancel.json').unlink()
    elif change=='prefix_artifact':(folder(runner,tasks[0])/'brief.md').write_text('changed')
    elif change=='prefix_source':env[1].write_text(env[1].read_text()+' changed')
    elif change=='suffix_state':run(runner,tasks[1])
    else:
        path=folder(runner,tasks[1])/'check.json';path.write_text('unknown');path.chmod(0o600)
    before=len(wire[0])
    with pytest.raises((TaskError,OSError)):run(runner,resumed)
    assert runner.inspect(resumed['task_id'])['status']=='PREPARED'
    assert runner.inspect(tasks[2]['task_id'])['status']=='PREPARED' and len(wire[0])==before


@pytest.mark.parametrize('mutate',[
 lambda p:p.update(goal='Different goal'),lambda p:p.update(schema='freya.sequence-task.v3'),
 lambda p:p['continuation'].update(source_journal_hash='f'*64),lambda p:p['continuation'].update(source_plan_hash='f'*64),
 lambda p:p['continuation'].update(source_cancel_sha256=None),lambda p:p['continuation']['prefix'][0].update(verification_sha256='f'*64),
 lambda p:p['continuation'].update(prefix=[]),lambda p:p['children'].reverse(),
 lambda p:p['profile'].update(continuation='RETRY'),lambda p:p['continuation'].update(extra='scope'),
])
def test_rehashed_continuation_cannot_expand_or_change_work(runner,monkeypatch,wire,mutate):
    source,tasks=stopped(runner,monkeypatch,1);resumed=prepare(runner,source)
    digest=rewrite(runner,resumed,mutate)
    with pytest.raises(TaskError):runner.sequence.run(resumed['task_id'],digest)
    assert runner.inspect(tasks[1]['task_id'])['status']=='PREPARED' and wire[0]==[]


@pytest.mark.parametrize('expected',[None,'',True,[], 'f'*64])
def test_expected_source_journal_hash_required(runner,monkeypatch,expected):
    source,_=stopped(runner,monkeypatch,0)
    with pytest.raises(TaskError):runner.prepare_continuation(source['task_id'],source['plan_hash'],expected)


def test_source_and_all_child_leases_held_before_verifying_prefix(runner,monkeypatch):
    source,tasks=stopped(runner,monkeypatch,1);original=runner.brief._verify_locked
    def verify(*args):
        for t in [source,*tasks]:
            with pytest.raises(TaskError,match='TASK_BUSY'):run(runner,t)
        return original(*args)
    monkeypatch.setattr(runner.brief,'_verify_locked',verify)
    assert prepare(runner,source)['status']=='PREPARED'


def test_continuation_cancellation_and_nested_continuation_rejection(runner,monkeypatch):
    source,_=stopped(runner,monkeypatch,2)
    resumed=prepare(runner,source)
    runner.cancel(resumed['task_id'],resumed['plan_hash'])
    assert run(runner,resumed)['status']=='CANCELLED'
    with pytest.raises(TaskError,match='NESTED'):prepare(runner,resumed)


def test_prefix_service_freshness_and_no_network_completed_replay(runner,monkeypatch,wire):
    source,tasks=stopped(runner,monkeypatch,1,kinds=['github-check','brief','json-check'])
    assert len(wire[0])==2
    resumed=prepare(runner,source);assert len(wire[0])==3
    assert run(runner,resumed)['status']=='SUCCEEDED' and len(wire[0])==4
    assert len(runner.verify(resumed['task_id'])['verification'])==3 and len(wire[0])==5
    assert run(runner,resumed)['replayed'] and len(wire[0])==5


def test_completed_prefix_change_causes_replay_recovery_without_network(runner,monkeypatch,wire):
    source,tasks=stopped(runner,monkeypatch,1)
    resumed=prepare(runner,source);run(runner,resumed);calls=len(wire[0])
    (folder(runner,tasks[0])/'brief.md').write_text('changed')
    assert run(runner,resumed)['status']=='RECOVERY_REQUIRED' and len(wire[0])==calls


def test_prepared_successful_or_unexpectedly_completed_source_is_refused(runner,monkeypatch):
    tasks=[child(runner,'brief'),child(runner,'json-check')]
    source=runner.prepare_sequence('UsageOS','Goal.',[bind(t) for t in tasks])
    with pytest.raises(TaskError):prepare(runner,source)
    run(runner,source)
    with pytest.raises(TaskError):prepare(runner,source)
    stopped_source,stopped_tasks=stopped(runner,monkeypatch,0)
    run(runner,stopped_tasks[0])
    with pytest.raises(TaskError):prepare(runner,stopped_source)


def test_cli_continuation_uses_inspected_source_hashes(runner,env,monkeypatch,capsys):
    source,_=stopped(runner,monkeypatch,2);snapshot=runner.inspect(source['task_id'])
    args=['--db-path',str(env[2].db_path),'--vault-root',str(env[0]),'--task-dir',str(runner.brief.workspace.root),
          'prepare-continuation',source['task_id'],'--expected-plan',source['plan_hash'],'--expected-journal',snapshot['journal_hash']]
    assert task_cli.main(args)==0
    assert len(json.loads(capsys.readouterr().out)['plan']['children'])==1


def test_interruption_before_first_admission_can_continue_all_untouched_tasks(runner,monkeypatch):
    tasks=[child(runner,'brief'),child(runner,'json-check')]
    source=runner.prepare_sequence('UsageOS','Goal.',[bind(t) for t in tasks])
    original=TaskHandle.append_event
    def append(handle,event):
        if event['plan_hash']==source['plan_hash'] and event['state']=='STEP_STARTED':raise KeyboardInterrupt()
        return original(handle,event)
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle,'append_event',append)
        with pytest.raises(KeyboardInterrupt):run(runner,source)
    assert run(runner,source)['status']=='RECOVERY_REQUIRED'
    resumed=prepare(runner,source)
    assert resumed['plan']['continuation']['prefix']==[]
    assert run(runner,resumed)['status']=='SUCCEEDED'


def test_no_new_plan_when_all_children_completed_before_final_receipt(runner,monkeypatch):
    tasks=[child(runner,'brief'),child(runner,'json-check')]
    source=runner.prepare_sequence('UsageOS','Goal.',[bind(t) for t in tasks])
    original=TaskHandle.append_event
    def append(handle,event):
        if event['plan_hash']==source['plan_hash'] and event['state']=='SUCCEEDED':raise KeyboardInterrupt()
        return original(handle,event)
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle,'append_event',append)
        with pytest.raises(KeyboardInterrupt):run(runner,source)
    run(runner,source)
    with pytest.raises(TaskError,match='NO_REMAINING'):prepare(runner,source)
