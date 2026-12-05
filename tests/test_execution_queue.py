"""Fixed inspected successor execution, independent verification and no action resume."""
import itertools
import json
import pytest

from freya.task_tools import TaskError, TaskHandle, encoded
from test_task_sequences import runner, env, wire, child, bind, run, folder, rewrite
from test_claimed_continuation import chain, prepare as claimed
from test_restart_coordination import source, binding
from test_replacement_continuation import prepare as old_continue
from test_post_replacement_continuation import prepare as new_continue


def successor(runner,env,monkeypatch,kind='v12',count=0,**options):
    if kind=='v12':
        task,tasks,ancestors=chain(runner,monkeypatch,count=count,**options)
        target=claimed(runner,task);history=[task,*tasks,*ancestors]
    else:
        task,tasks,candidate,ancestors=source(runner,env,monkeypatch,'v8' if kind=='v9' else 'v10',count=count,**options)
        target=(old_continue if kind=='v9' else new_continue)(runner,task)
        history=[task,*tasks,candidate,*ancestors]
    return target,[t for t in history if runner.inspect(t['task_id'])['status']!='PREPARED']


def prepare(runner,*targets):
    return runner.prepare_execution([binding(runner,t) for t in targets])


def frozen(runner,tasks):
    return [{p.name:p.read_bytes() for p in folder(runner,t).iterdir() if p.name not in ('.lock','.control.lock')} for t in tasks]


@pytest.mark.parametrize('kind',['v9','v11','v12'])
@pytest.mark.parametrize('count',range(3))
def test_each_claimed_successor_executes_only_its_suffix_and_is_independently_verified(runner,env,monkeypatch,kind,count):
    target,history=successor(runner,env,monkeypatch,kind,count);before=frozen(runner,history)
    queue=prepare(runner,target)
    assert queue['plan']['entries'][0]['plan']==target['plan']
    assert runner.inspect(target['task_id'])['status']=='PREPARED'
    result=run(runner,queue)
    assert result['status']=='SUCCEEDED' and len(result['completed'])==1
    assert result['authority']=='EXECUTE_EXPLICIT_SUCCESSOR_HASHES'
    assert len(runner.verify(queue['task_id'])['verification'][0]['verification'])==3
    assert run(runner,queue)['replayed']
    assert before==frozen(runner,history)


@pytest.mark.parametrize('order',list(itertools.permutations(['v9','v11','v12'])))
def test_three_mixed_targets_execute_in_fixed_order(runner,env,monkeypatch,order):
    targets=[successor(runner,env,monkeypatch,k,count=1)[0] for k in order]
    queue=prepare(runner,*targets);seen=[];action=runner.sequence._run_locked
    def run_locked(handle,task_id,digest):
        seen.append(task_id);return action(handle,task_id,digest)
    monkeypatch.setattr(runner.sequence,'_run_locked',run_locked)
    result=run(runner,queue)
    assert result['status']=='SUCCEEDED' and seen==[t['task_id'] for t in targets]
    assert [t['task_id'] for t in result['completed']]==seen
    assert len(runner.verify(queue['task_id'])['verification'])==3


@pytest.mark.parametrize('size',[1,2,3])
def test_target_and_action_caps_are_fixed_and_preparation_performs_no_action(runner,env,monkeypatch,size):
    targets=[successor(runner,env,monkeypatch)[0] for _ in range(size)]
    def forbidden(*args):raise AssertionError('preparation action forbidden')
    with monkeypatch.context() as patch:
        patch.setattr(runner.sequence,'_run_locked',forbidden);queue=prepare(runner,*targets)
    assert queue['plan']['profile']['max_child_actions']==9
    actions=[]
    for backend in (runner.brief,runner.check):
        original=backend._run_locked
        def track(handle,task_id,digest,original=original):
            actions.append(task_id);return original(handle,task_id,digest)
        monkeypatch.setattr(backend,'_run_locked',track)
    assert run(runner,queue)['status']=='SUCCEEDED' and len(actions)==size*3


@pytest.mark.parametrize('change',['empty','too_many','tuple','duplicate','missing','extra','bad_id','plan_hash','journal_hash'])
def test_closed_explicit_target_bindings_precede_creation(runner,env,monkeypatch,change):
    target,_=successor(runner,env,monkeypatch);b=binding(runner,target);targets=[dict(b)]
    if change=='empty':targets=[]
    elif change=='too_many':targets=[b]*4
    elif change=='tuple':targets=(b,)
    elif change=='duplicate':targets=[b,b]
    elif change=='missing':targets[0].pop('journal_hash')
    elif change=='extra':targets[0]['run']=True
    elif change=='bad_id':targets[0]['task_id']='../escape'
    else:targets[0][change]='0'*64
    before=set(runner.brief.workspace.root.iterdir())
    with pytest.raises(TaskError):runner.prepare_execution(targets)
    assert before==set(runner.brief.workspace.root.iterdir())


@pytest.mark.parametrize('kind',['brief','check','original','v5','v6','restart','queue'])
def test_unclaimed_standalone_and_controller_tasks_are_not_executable_targets(runner,env,monkeypatch,kind):
    if kind in ('brief','check'):target=child(runner,'brief' if kind=='brief' else 'json-check')
    else:
        task,_,_=chain(runner,monkeypatch)
        if kind=='restart':target=runner.prepare_restart([binding(runner,task)])
        elif kind=='queue':target=prepare(runner,claimed(runner,task))
        elif kind in ('v5','v6'):
            from test_sequence_continuation import prepare as v5
            from test_repeated_continuation import prepare as v6
            target=(v5 if kind=='v5' else v6)(runner,task)
        elif kind=='original':
            tasks=[child(runner,'json-check') for _ in range(2)]
            target=runner.prepare_sequence('UsageOS','Keep original fixed tasks.',[bind(t) for t in tasks])
        else:target=task
    from freya.task_tools import sha256
    journal=[json.loads(l) for l in (folder(runner,target)/'events.jsonl').read_bytes().splitlines()]
    exact={'task_id':target['task_id'],'plan_hash':target['plan_hash'],'journal_hash':sha256(encoded(journal))}
    with pytest.raises(TaskError,match='EXECUTION_REQUIRES_CLAIMED' if kind in ('original','v5','v6') else None):
        runner.prepare_execution([exact])


@pytest.mark.parametrize('phase',['prepare','run'])
@pytest.mark.parametrize('change',['cancel','completed','claim','source_journal','prefix','suffix_output','suffix_completed'])
def test_changed_or_unsafe_work_refuses_without_later_actions(runner,env,monkeypatch,phase,change):
    target,history=successor(runner,env,monkeypatch,count=1);queue=prepare(runner,target) if phase=='run' else None
    children=target['plan']['children'];last=target['plan']['continuation']['sources'][-1]
    if change=='cancel':runner.cancel(target['task_id'],target['plan_hash'])
    elif change=='completed':assert run(runner,target)['status']=='SUCCEEDED'
    elif change=='claim':(runner.brief.workspace.root/last['task_id']/'continuation.json').unlink()
    elif change=='source_journal':
        path=runner.brief.workspace.root/last['task_id']/'events.jsonl';events=[json.loads(l) for l in path.read_bytes().splitlines()];events[-1]['time']='changed';path.write_bytes(b''.join(encoded(e)+b'\n' for e in events))
    elif change=='prefix':(folder(runner,history[1])/'brief.md').write_text('changed')
    elif change=='suffix_output':
        path=runner.brief.workspace.root/children[0]['task_id']/'check.json';path.write_text('{}');path.chmod(0o600)
    else:assert runner.run(children[0]['task_id'],children[0]['plan_hash'])['status']=='SUCCEEDED'
    before=frozen(runner,[{'task_id':c['task_id']} for c in children[1:]])
    if phase=='prepare':
        with pytest.raises(TaskError):prepare(runner,target)
    else:assert run(runner,queue)['status'] in ('FAILED','RECOVERY_REQUIRED')
    assert before==frozen(runner,[{'task_id':c['task_id']} for c in children[1:]])


@pytest.mark.parametrize('lease',['queue','queue_control','target','target_control','source','source_control','prefix','suffix'])
def test_busy_leases_gate_preparation_and_execution(runner,env,monkeypatch,lease):
    target,history=successor(runner,env,monkeypatch,count=1);queue=prepare(runner,target)
    source_id=target['plan']['continuation']['sources'][-1]['task_id']
    task_id={'queue':queue['task_id'],'queue_control':queue['task_id'],'target':target['task_id'],
        'target_control':target['task_id'],'source':source_id,'source_control':source_id,
        'prefix':target['plan']['continuation']['prefix'][0]['child']['task_id'],'suffix':target['plan']['children'][0]['task_id']}[lease]
    before=frozen(runner,[target])
    with runner.brief.workspace.task(task_id,control=lease.endswith('_control')):
        if not lease.startswith('queue'):
            with pytest.raises(TaskError,match='TASK_BUSY'):prepare(runner,target)
        try:result=run(runner,queue)
        except TaskError as exc:assert str(exc)=='TASK_BUSY'
        else:assert result['status'] in ('FAILED','RECOVERY_REQUIRED')
    assert before==frozen(runner,[target])


@pytest.mark.parametrize('state',['STARTED','STEP_STARTED','STEP_SUCCEEDED','SUCCEEDED'])
@pytest.mark.parametrize('after',[False,True])
def test_every_queue_journal_crash_requires_inspection_without_target_access(runner,env,monkeypatch,state,after):
    targets=[successor(runner,env,monkeypatch)[0] for _ in range(2)];queue=prepare(runner,*targets)
    append=TaskHandle.append_event
    def interrupt(handle,event):
        if event['plan_hash']==queue['plan_hash'] and event['state']==state:
            if after:append(handle,event)
            raise KeyboardInterrupt()
        return append(handle,event)
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle,'append_event',interrupt)
        with pytest.raises(KeyboardInterrupt):run(runner,queue)
    if state=='STARTED' and not after:
        assert run(runner,queue)['status']=='SUCCEEDED';return
    snapshots=frozen(runner,targets)
    def forbidden(*args):raise AssertionError('target access after interruption forbidden')
    with monkeypatch.context() as patch:
        patch.setattr(runner.sequence,'_load',forbidden);patch.setattr(runner.sequence,'_run_locked',forbidden)
        result=run(runner,queue)
        assert result['status']==('SUCCEEDED' if state=='SUCCEEDED' and after else 'RECOVERY_REQUIRED')
        assert run(runner,queue)['replayed']
    assert snapshots==frozen(runner,targets)


@pytest.mark.parametrize('state',['STARTED','STEP_STARTED','STEP_SUCCEEDED','SUCCEEDED'])
@pytest.mark.parametrize('after',[False,True])
def test_target_crash_does_not_adopt_or_resume_unrecorded_success(runner,env,monkeypatch,state,after):
    targets=[successor(runner,env,monkeypatch)[0] for _ in range(2)];queue=prepare(runner,*targets);append=TaskHandle.append_event
    def interrupt(handle,event):
        if event['plan_hash']==targets[0]['plan_hash'] and event['state']==state:
            if after:append(handle,event)
            raise KeyboardInterrupt()
        return append(handle,event)
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle,'append_event',interrupt)
        with pytest.raises(KeyboardInterrupt):run(runner,queue)
    before=frozen(runner,targets);assert run(runner,queue)['status']=='RECOVERY_REQUIRED'
    assert before==frozen(runner,targets) and runner.inspect(targets[1]['task_id'])['status']=='PREPARED'


@pytest.mark.parametrize('when',['before','during_target','after_verified_target'])
def test_queue_cancel_uses_control_lease_and_stops_later_targets(runner,env,monkeypatch,when):
    targets=[successor(runner,env,monkeypatch)[0] for _ in range(2)];queue=prepare(runner,*targets)
    if when=='before':runner.cancel(queue['task_id'],queue['plan_hash'])
    elif when=='during_target':
        original=runner.brief._run_locked
        def cancel(*args):
            result=original(*args);runner.cancel(queue['task_id'],queue['plan_hash']);return result
        monkeypatch.setattr(runner.brief,'_run_locked',cancel)
    else:
        original=runner.sequence._verify_locked
        def cancel(*args):
            result=original(*args);runner.cancel(queue['task_id'],queue['plan_hash']);return result
        monkeypatch.setattr(runner.sequence,'_verify_locked',cancel)
    result=run(runner,queue);assert result['status']=='CANCELLED'
    assert runner.inspect(targets[0]['task_id'])['status']==('PREPARED' if when=='before' else 'SUCCEEDED')
    assert runner.inspect(targets[1]['task_id'])['status']=='PREPARED'
    assert run(runner,queue)['replayed']


@pytest.mark.parametrize('change',['failure','uncertain','verification','wrong_verification_binding','io'])
def test_failure_and_unverified_success_fail_stop_without_retries(runner,env,monkeypatch,change):
    targets=[successor(runner,env,monkeypatch)[0] for _ in range(2)];queue=prepare(runner,*targets)
    def fail(*args):raise TaskError('FIXTURE_FAILURE')
    if change=='failure':monkeypatch.setattr('freya.terminal.execute',fail)
    elif change=='uncertain':monkeypatch.setattr(runner.sequence,'_run_locked',lambda *args:{'status':'RECOVERY_REQUIRED'})
    elif change=='verification':monkeypatch.setattr(runner.sequence,'_verify_locked',fail)
    elif change=='wrong_verification_binding':
        original=runner.sequence._verify_locked
        def changed(*args):return {**original(*args),'task_id':'task-'+'0'*32}
        monkeypatch.setattr(runner.sequence,'_verify_locked',changed)
    else:
        def fail_io(*args):raise OSError('fixture I/O interruption')
        monkeypatch.setattr(runner.sequence,'_run_locked',fail_io)
    result=run(runner,queue);assert result['status']==('FAILED' if change=='failure' else 'RECOVERY_REQUIRED')
    assert not result['completed'] and runner.inspect(targets[1]['task_id'])['status']=='PREPARED'
    before=frozen(runner,targets);assert run(runner,queue)['replayed'];assert before==frozen(runner,targets)


def test_two_queues_cannot_duplicate_target_actions(runner,env,monkeypatch):
    target,_=successor(runner,env,monkeypatch);first=prepare(runner,target);second=prepare(runner,target)
    assert run(runner,first)['status']=='SUCCEEDED';before=frozen(runner,[target])
    assert run(runner,second)['status']=='FAILED' and before==frozen(runner,[target])


def test_queue_replay_is_local_but_explicit_verification_requires_fresh_history(runner,env,monkeypatch):
    target,history=successor(runner,env,monkeypatch);queue=prepare(runner,target);assert run(runner,queue)['status']=='SUCCEEDED'
    for task in [target,*history]:
        directory=folder(runner,task)
        if directory.exists():directory.rename(directory.with_name('hidden-'+directory.name))
    assert run(runner,queue)['replayed']
    with pytest.raises((OSError,TaskError)):runner.verify(queue['task_id'])


@pytest.mark.parametrize('change',['target_journal','output','source'])
def test_explicit_verification_detects_changed_results_without_rewriting_history(runner,env,monkeypatch,change):
    target,_=successor(runner,env,monkeypatch);queue=prepare(runner,target);assert run(runner,queue)['status']=='SUCCEEDED'
    if change=='target_journal':
        path=folder(runner,target)/'events.jsonl';events=[json.loads(l) for l in path.read_bytes().splitlines()];events[-1]['time']='changed';path.write_bytes(b''.join(encoded(e)+b'\n' for e in events))
    elif change=='source':env[1].write_text('Changed source')
    else:(runner.brief.workspace.root/target['plan']['children'][0]['task_id']/'brief.md').write_text('Changed output')
    before=frozen(runner,[queue,target]);assert run(runner,queue)['replayed']
    with pytest.raises(TaskError):runner.verify(queue['task_id'])
    assert before==frozen(runner,[queue,target])


def test_byte_limit_precedes_queue_creation(runner,env,monkeypatch):
    target,_=successor(runner,env,monkeypatch);before=set(runner.brief.workspace.root.iterdir())
    monkeypatch.setattr('freya.execution_queue.MAX_PLAN_BYTES',1)
    with pytest.raises(TaskError,match='BYTE_BUDGET'):prepare(runner,target)
    assert before==set(runner.brief.workspace.root.iterdir())


def test_target_journal_lease_is_held_during_actions_verification_and_completion(runner,env,monkeypatch):
    target,_=successor(runner,env,monkeypatch);queue=prepare(runner,target)
    def held():
        for task in (queue,target):
            with pytest.raises(TaskError,match='TASK_BUSY'):
                with runner.brief.workspace.task(task['task_id']):pass
    action=runner.brief._run_locked;verify=runner.sequence._verify_locked;sequence_run=runner.sequence._run_locked;append=TaskHandle.append_event
    def run_locked(*args):held();return action(*args)
    def verify_locked(*args):held();return verify(*args)
    def run_sequence(*args):held();return sequence_run(*args)
    def recorded(handle,event):
        if event['plan_hash']==queue['plan_hash'] and event['state']=='STEP_SUCCEEDED':held()
        return append(handle,event)
    monkeypatch.setattr(runner.brief,'_run_locked',run_locked);monkeypatch.setattr(runner.sequence,'_verify_locked',verify_locked);monkeypatch.setattr(runner.sequence,'_run_locked',run_sequence);monkeypatch.setattr(TaskHandle,'append_event',recorded)
    assert run(runner,queue)['status']=='SUCCEEDED'
    assert runner.verify(queue['task_id'])['result_freshness']=='VERIFIED'


@pytest.mark.parametrize('prefix',[False,True])
def test_service_reads_are_bounded_and_completed_replay_uses_none(runner,env,monkeypatch,wire,prefix):
    target,_=successor(runner,env,monkeypatch,count=int(prefix),kinds=['github-check']*3)
    calls=len(wire[0]);queue=prepare(runner,target);assert len(wire[0])==calls+int(prefix)
    calls=len(wire[0]);assert run(runner,queue)['status']=='SUCCEEDED'
    assert len(wire[0])==calls+(8 if prefix else 9)
    calls=len(wire[0]);assert run(runner,queue)['replayed'] and len(wire[0])==calls
    runner.verify(queue['task_id']);assert len(wire[0])==calls+3


def test_read_only_reconcile_and_recovery_never_grant_action_resume(runner,env,monkeypatch):
    target,_=successor(runner,env,monkeypatch);queue=prepare(runner,target);before=frozen(runner,[queue,target])
    result=runner.reconcile(queue['task_id']);assert result['next_step']=='PREPARED_NOT_STARTED'
    assert result['lineage_validation']=='NOT_CHECKED' and result['result_freshness']=='NOT_CHECKED'
    assert before==frozen(runner,[queue,target])
    with pytest.raises(TaskError,match='INSPECT_TARGETS'):runner.recover(queue['task_id'],queue['plan_hash'])


@pytest.mark.parametrize('change',['schema','profile','extra','entries','target_hash','nested_profile','nested_goal','nested_children','nested_claim','nested_schema','self_cycle'])
def test_forged_queue_plans_never_authorize_actions(runner,env,monkeypatch,change):
    target,_=successor(runner,env,monkeypatch);queue=prepare(runner,target)
    def mutate(p):
        if change=='schema':p['schema']='freya.execution-queue.v2'
        elif change=='profile':p['profile']['max_child_actions']=10
        elif change=='extra':p['auto_resume']=True
        elif change=='entries':p['entries']*=4
        elif change=='target_hash':p['entries'][0]['target']['plan_hash']='0'*64
        elif change=='self_cycle':p['entries'][0]['target']['task_id']=p['task_id']
        else:
            from freya.task_tools import sha256
            entry=p['entries'][0];nested=entry['plan']
            if change=='nested_profile':nested['profile']['successor_claim']='OPTIONAL'
            elif change=='nested_goal':nested['goal']=''
            elif change=='nested_children':nested['children']*=2
            elif change=='nested_claim':nested['continuation']['sources'][0]['plan_hash']='0'*64
            else:nested['schema']='freya.sequence-task.v6'
            entry['target']['plan_hash']=sha256(encoded(nested))
    queue['plan_hash']=rewrite(runner,queue,mutate);before=frozen(runner,[target])
    try:result=run(runner,queue)
    except TaskError:pass
    else:assert result['status']=='FAILED'
    assert before==frozen(runner,[target])


@pytest.mark.parametrize('change',['seq_bool','time','extra_admission','wrong_admission','extra_completion','bad_completion_hash','completion_order','false_success','failure_code','recovery_code','cancellation_during_admission'])
def test_closed_queue_journal_rejects_forged_receipts(runner,env,monkeypatch,change):
    target,_=successor(runner,env,monkeypatch);queue=prepare(runner,target);assert run(runner,queue)['status']=='SUCCEEDED'
    path=folder(runner,queue)/'events.jsonl';events=[json.loads(l) for l in path.read_bytes().splitlines()]
    if change=='seq_bool':events[0]['seq']=False
    elif change=='time':events[0]['time']=None
    elif change=='extra_admission':events[2]['detail']['authority']=True
    elif change=='wrong_admission':events[2]['detail']['index']=1
    elif change=='extra_completion':events[3]['detail']['retry']=True
    elif change=='bad_completion_hash':events[3]['detail']['verification_sha256']='bad'
    elif change=='completion_order':events[3]['detail']['index']=1
    elif change=='false_success':events.pop(3);events[-1]['seq']=3
    elif change=='failure_code':events=events[:3]+[{**events[3],'state':'FAILED','detail':{**events[2]['detail'],'code':'TARGET_NOT_ADMITTED'}}]
    elif change=='recovery_code':events=events[:3]+[{**events[3],'state':'RECOVERY_REQUIRED','detail':{'code':'RETRY_ALLOWED'}}]
    else:events=events[:3]+[{**events[3],'state':'CANCELLED','detail':{}}]
    path.write_bytes(b''.join(encoded(e)+b'\n' for e in events));before=frozen(runner,[target])
    with pytest.raises(TaskError):run(runner,queue)
    assert before==frozen(runner,[target])


def test_different_target_plans_with_shared_children_are_refused(runner,env,monkeypatch):
    first,_=successor(runner,env,monkeypatch)
    original=runner.prepare_sequence('UsageOS','Bind the same children explicitly.',[bind(t) for t in first['plan']['children']],cancellable=True)
    from test_replacement_continuation import stop
    stop(runner,original,monkeypatch);second=claimed(runner,original)
    with pytest.raises(TaskError,match='OVERLAPPING'):prepare(runner,first,second)


@pytest.mark.parametrize('expected',[None,'0'*64])
def test_queue_requires_its_own_exact_execution_hash(runner,env,monkeypatch,expected):
    target,_=successor(runner,env,monkeypatch);queue=prepare(runner,target);before=frozen(runner,[queue,target])
    with pytest.raises(TaskError):runner.run(queue['task_id'],expected)
    assert before==frozen(runner,[queue,target])


@pytest.mark.parametrize('kind',['v9','v11','v12'])
def test_target_cancellation_stops_its_children_and_later_queue_targets(runner,env,monkeypatch,kind):
    first,_=successor(runner,env,monkeypatch,kind);last,_=successor(runner,env,monkeypatch);queue=prepare(runner,first,last)
    child_id=first['plan']['children'][0]['task_id'];backend=runner._backend(child_id);original=backend._run_locked
    def cancel(*args):
        result=original(*args);runner.cancel(first['task_id'],first['plan_hash']);return result
    monkeypatch.setattr(backend,'_run_locked',cancel)
    assert run(runner,queue)['status']=='FAILED'
    assert runner.inspect(first['task_id'])['status']=='CANCELLED'
    assert all(runner.inspect(c['task_id'])['status']=='PREPARED' for c in first['plan']['children'][1:])
    assert runner.inspect(last['task_id'])['status']=='PREPARED'


@pytest.mark.parametrize('change',['schema','task_id','plan_hash','extra'])
def test_malformed_queue_cancellation_cannot_authorize_actions(runner,env,monkeypatch,change):
    target,_=successor(runner,env,monkeypatch);queue=prepare(runner,target)
    request={'schema':'freya.sequence-cancel.v1','task_id':queue['task_id'],'plan_hash':queue['plan_hash']}
    request[change]='wrong'
    with runner.brief.workspace.task(queue['task_id'],control=True) as control:control.create('cancel.json',encoded(request))
    before=frozen(runner,[queue,target])
    with pytest.raises(TaskError):run(runner,queue)
    assert before==frozen(runner,[queue,target])


@pytest.mark.parametrize('change',['code_list','code_dict','infinite_index','state_list','extra_nonfinite','completion_index_bool','bad_entry_hash'])
def test_malformed_journal_value_types_raise_task_error_without_target_access(runner,env,monkeypatch,change):
    target,_=successor(runner,env,monkeypatch);queue=prepare(runner,target);assert run(runner,queue)['status']=='SUCCEEDED'
    path=folder(runner,queue)/'events.jsonl';events=[json.loads(l) for l in path.read_bytes().splitlines()]
    if change.startswith('code_'):
        events=events[:3]+[{**events[3],'state':'FAILED','detail':{**events[2]['detail'],'code':[] if change=='code_list' else {}}}]
    elif change=='state_list':events[2]['state']=[]
    elif change=='infinite_index':events[2]['detail']['index']=float('inf')
    elif change=='extra_nonfinite':events[2]['detail']['extra']=float('inf')
    elif change=='completion_index_bool':events[3]['detail']['index']=False
    else:events[2]['detail']['entry_sha256']=[]
    # JSON's finite-looking exponent is accepted as infinity by json.loads;
    # produce it directly rather than using the strict production encoder.
    path.write_bytes(b''.join(json.dumps(e).replace('Infinity','1e999').encode()+b'\n' for e in events))
    before=frozen(runner,[target])
    with pytest.raises(TaskError,match='INVALID_EXECUTION_'):run(runner,queue)
    assert before==frozen(runner,[target])


def test_cancelled_after_all_completion_receipts_is_not_a_valid_runner_journal(runner,env,monkeypatch):
    target,_=successor(runner,env,monkeypatch);queue=prepare(runner,target);assert run(runner,queue)['status']=='SUCCEEDED'
    path=folder(runner,queue)/'events.jsonl';events=[json.loads(l) for l in path.read_bytes().splitlines()]
    events[-1]['state']='CANCELLED';path.write_bytes(b''.join(encoded(e)+b'\n' for e in events))
    with pytest.raises(TaskError,match='INVALID_EXECUTION_JOURNAL'):run(runner,queue)
    with pytest.raises(TaskError,match='INVALID_EXECUTION_JOURNAL'):runner.inspect(queue['task_id'])
