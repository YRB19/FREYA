"""Untouched suffix continuation retains all failed replacement evidence."""
import json
import pytest
from freya.task_tools import TaskError, TaskHandle, encoded
from test_child_replacement import runner, env, wire, failed, files
from test_repeated_replacement import chain
from test_task_sequences import bind, child, folder, rewrite, run, settings


def prepare(runner, source):
    return runner.prepare_continuation(source['task_id'], source['plan_hash'],
        runner.inspect(source['task_id'])['journal_hash'], replacement_aware=True)


def anchor(runner, env, kind='v8-two', index=0, **options):
    if kind=='v8-two':
        root,tasks,old,first,candidate=chain(runner,env,index=index,**options)
        result=runner.prepare_replacement(first['task_id'],first['plan_hash'],runner.inspect(first['task_id'])['journal_hash'],bind(candidate),repeatable=True)
        history=[root,first,old,tasks[index]]
    else:
        root,tasks,candidate=failed(runner,env,index,**options)
        result=runner.prepare_replacement(root['task_id'],root['plan_hash'],runner.inspect(root['task_id'])['journal_hash'],bind(candidate),repeatable=kind=='v8-one')
        history=[root,tasks[index]]
    return result,tasks,candidate,history


def stop(runner, source, monkeypatch, count=0):
    children=runner.inspect(source['task_id'])['plan']['children']
    if not count:runner.cancel(source['task_id'],source['plan_hash'])
    else:
        backend=runner._backend(children[count-1]['task_id']);original=backend._run_locked
        def action(handle,task_id,digest):
            result=original(handle,task_id,digest)
            if task_id==children[count-1]['task_id']:runner.cancel(source['task_id'],source['plan_hash'])
            return result
        with monkeypatch.context() as patch:
            patch.setattr(backend,'_run_locked',action)
            assert run(runner,source)['status']=='CANCELLED'
        return
    assert run(runner,source)['status']=='CANCELLED'


def history(runner,tasks):
    return [{p.name:p.read_bytes() for p in folder(runner,t).iterdir()
        if p.name not in ('.lock','.control.lock','continuation.json')} for t in tasks]


@pytest.mark.parametrize('kind',['v7','v8-one','v8-two'])
@pytest.mark.parametrize('count',range(3))
def test_cancelled_replacement_prefix_to_exact_suffix_preserves_all_history(runner,env,monkeypatch,kind,count):
    source,tasks,candidate,ancestors=anchor(runner,env,kind)
    stop(runner,source,monkeypatch,count)
    prior=history(runner,[*ancestors,source,*tasks[:count]])
    resumed=prepare(runner,source)
    assert resumed['plan']['schema']=='freya.sequence-task.v9'
    assert len(resumed['plan']['continuation']['prefix'])==count
    assert resumed['plan']['children']==source['plan']['children'][count:]
    assert resumed['plan']['goal']==source['plan']['goal']
    assert runner.inspect(source['task_id'])['continuation_successor']['task_id']==resumed['task_id']
    assert prepare(runner,source)['task_id']==resumed['task_id']
    assert run(runner,resumed)['status']=='SUCCEEDED'
    assert len(runner.verify(resumed['task_id'])['verification'])==3
    assert run(runner,resumed)['replayed']
    assert prepare(runner,source)['status']=='SUCCEEDED'
    assert prior==history(runner,[*ancestors,source,*tasks[:count]])


@pytest.mark.parametrize('modeled,cancellable',[(False,False),(True,False),(False,True),(True,True)])
@pytest.mark.parametrize('selected',[False,True])
def test_root_contract_and_existing_prefix_survive_new_policy(runner,env,monkeypatch,modeled,cancellable,selected):
    source,tasks,candidate,ancestors=anchor(runner,env,'v8-one',index=1,modeled=modeled,cancellable=cancellable,selected=selected)
    stop(runner,source,monkeypatch,1)
    resumed=prepare(runner,source)
    assert len(resumed['plan']['continuation']['prefix'])==2
    assert len(resumed['plan']['children'])==1
    assert run(runner,resumed)['status']=='SUCCEEDED'
    assert len(runner.verify(resumed['task_id'])['verification'])==3


@pytest.mark.parametrize('point',['before_child','after_child'])
@pytest.mark.parametrize('kind',['v7','v8-two'])
def test_interruption_uses_only_exact_admitted_success_or_untouched_child(runner,env,monkeypatch,point,kind):
    source,tasks,candidate,ancestors=anchor(runner,env,kind,index=1)
    original=TaskHandle.append_event
    def append(handle,event):
        if event['plan_hash']==source['plan_hash'] and event['state']==('STEP_STARTED' if point=='before_child' else 'STEP_SUCCEEDED'):
            if point=='before_child':original(handle,event)
            raise KeyboardInterrupt()
        return original(handle,event)
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle,'append_event',append)
        with pytest.raises(KeyboardInterrupt):run(runner,source)
    assert run(runner,source)['status']=='RECOVERY_REQUIRED'
    resumed=prepare(runner,source)
    assert len(resumed['plan']['continuation']['prefix'])==(1 if point=='before_child' else 2)
    assert run(runner,resumed)['status']=='SUCCEEDED'
    assert len(runner.verify(resumed['task_id'])['verification'])==3


def test_repeated_stops_bind_flat_sources_without_rerunning_prefix(runner,env,monkeypatch):
    source,tasks,candidate,ancestors=anchor(runner,env,index=0)
    stop(runner,source,monkeypatch,1)
    first=prepare(runner,source)
    stop(runner,first,monkeypatch,1)
    prefix_files=files(runner,candidate),files(runner,tasks[1])
    second=prepare(runner,first)
    assert len(second['plan']['continuation']['sources'])==2
    assert len(second['plan']['continuation']['prefix'])==2
    assert len(second['plan']['children'])==1
    assert prepare(runner,source)['task_id']==first['task_id']
    assert run(runner,second)['status']=='SUCCEEDED'
    assert len(runner.verify(second['task_id'])['verification'])==3
    assert prefix_files==(files(runner,candidate),files(runner,tasks[1]))


def test_four_continuation_sources_is_a_total_bound(runner,env,monkeypatch):
    source,tasks,candidate,ancestors=anchor(runner,env,index=1)
    for depth in range(1,5):
        stop(runner,source,monkeypatch)
        source=prepare(runner,source)
        assert len(source['plan']['continuation']['sources'])==depth
    stop(runner,source,monkeypatch)
    before=set(runner.brief.workspace.root.iterdir())
    assert runner.reconcile(source['task_id'])['replacement_continuation']=='DEPTH_LIMIT_REACHED'
    assert runner.reconcile(source['task_id'])['next_step']=='CONTINUATION_DEPTH_LIMIT_REACHED'
    with pytest.raises(TaskError,match='DEPTH_LIMIT'):prepare(runner,source)
    assert before==set(runner.brief.workspace.root.iterdir())


@pytest.mark.parametrize('state',['STARTED','CREATED','FAILED','ROLLED_BACK','SUCCEEDED_UNADMITTED'])
def test_uncertain_recovered_failed_or_unadmitted_success_is_never_retried_or_skipped(runner,env,monkeypatch,state):
    source,tasks,candidate,ancestors=anchor(runner,env,'v8-one',index=1)
    stop(runner,source,monkeypatch)
    if state=='SUCCEEDED_UNADMITTED':run(runner,candidate)
    else:
        from freya.terminal_tasks import _record_check
        path=folder(runner,candidate)/'events.jsonl';events=[json.loads(line) for line in path.read_bytes().splitlines()]
        with runner.brief.workspace.task(candidate['task_id']) as handle:
            _record_check(handle,events,candidate['plan_hash'],'STARTED')
            if state=='CREATED':
                _record_check(handle,events,candidate['plan_hash'],'PROCESS_STARTED',pid=1)
                _record_check(handle,events,candidate['plan_hash'],'CREATED',ownership={'device':1,'inode':1})
            elif state=='FAILED':_record_check(handle,events,candidate['plan_hash'],'FAILED',code='fixture')
            elif state=='ROLLED_BACK':_record_check(handle,events,candidate['plan_hash'],'ROLLED_BACK',artifact='ABSENT')
    if state=='SUCCEEDED_UNADMITTED':
        assert runner.reconcile(source['task_id'])['replacement_continuation']=='REVIEW_REQUIRED'
    with pytest.raises(TaskError):prepare(runner,source)
    assert not (folder(runner,source)/'continuation.json').exists()


@pytest.mark.parametrize('change',['failed_report','replacement_claim','root_journal','anchor_cancel','anchor_journal','prefix_artifact','prefix_source','suffix_output','suffix_state','continuation_claim'])
def test_changed_pinned_evidence_blocks_run_without_any_new_action(runner,env,monkeypatch,change):
    source,tasks,candidate,ancestors=anchor(runner,env,'v8-two',index=1)
    stop(runner,source,monkeypatch)
    resumed=prepare(runner,source)
    if change=='failed_report':(folder(runner,tasks[1])/'check.json').write_text('{}')
    elif change=='replacement_claim':
        path=folder(runner,ancestors[0])/'replacement.json';claim=json.loads(path.read_bytes());claim['plan_hash']='0'*64;path.write_bytes(encoded(claim))
    elif change in ('root_journal','anchor_journal'):
        path=folder(runner,ancestors[0] if change=='root_journal' else source)/'events.jsonl'
        events=[json.loads(line) for line in path.read_bytes().splitlines()];events[-1]['time']='changed'
        path.write_bytes(b''.join(encoded(e)+b'\n' for e in events))
    elif change=='anchor_cancel':(folder(runner,source)/'cancel.json').unlink()
    elif change=='prefix_artifact':(folder(runner,tasks[0])/'check.json').write_text('{}')
    elif change=='prefix_source':(env[0]/settings()['paths'][0]).write_text('{"changed":true}')
    elif change=='suffix_output':
        path=folder(runner,candidate)/'check.json';path.write_text('{}');path.chmod(0o600)
    elif change=='suffix_state':run(runner,candidate)
    else:(folder(runner,source)/'continuation.json').unlink()
    before=history(runner,[resumed,candidate,tasks[2]])
    with pytest.raises(TaskError):run(runner,resumed)
    assert before==history(runner,[resumed,candidate,tasks[2]])


@pytest.mark.parametrize('lease',['root','root_control','failed','intermediate','intermediate_control','anchor','anchor_control','prefix','candidate','suffix'])
def test_all_ancestor_control_and_unique_member_leases_are_required(runner,env,monkeypatch,lease):
    source,tasks,candidate,ancestors=anchor(runner,env,index=1)
    stop(runner,source,monkeypatch)
    task={'root':ancestors[0],'root_control':ancestors[0],'failed':tasks[1],'intermediate':ancestors[1],
        'intermediate_control':ancestors[1],'anchor':source,'anchor_control':source,'prefix':tasks[0],'candidate':candidate,'suffix':tasks[2]}[lease]
    with runner.brief.workspace.task(task['task_id'],control=lease.endswith('_control')):
        with pytest.raises(TaskError,match='TASK_BUSY'):prepare(runner,source)
    resumed=prepare(runner,source)
    with runner.brief.workspace.task(task['task_id'],control=lease.endswith('_control')):
        with pytest.raises(TaskError,match='TASK_BUSY'):run(runner,resumed)
    assert runner.inspect(resumed['task_id'])['status']=='PREPARED'


@pytest.mark.parametrize('change',['sources','source_hash','goal','prefix','suffix','profile','depth','cycle'])
def test_forged_v9_receipts_fail_before_child_action(runner,env,monkeypatch,change):
    source,tasks,candidate,ancestors=anchor(runner,env,index=1)
    stop(runner,source,monkeypatch)
    resumed=prepare(runner,source)
    def mutate(p):
        r=p['continuation']
        if change=='sources':r['sources']=[]
        elif change=='source_hash':r['sources'][0]['journal_hash']='0'*64
        elif change=='goal':p['goal']='Different goal'
        elif change=='prefix':r['prefix'][0]['verification_sha256']='0'*64
        elif change=='suffix':p['children'].pop()
        elif change=='profile':p['profile']['max_source_sequences']=8
        elif change=='depth':r['sources']=r['sources']*5
        else:r['sources'][0]['task_id']=p['task_id']
    resumed['plan_hash']=rewrite(runner,resumed,mutate)
    before=files(runner,candidate)
    with pytest.raises(TaskError):run(runner,resumed)
    assert files(runner,candidate)==before


@pytest.mark.parametrize('after_claim',[False,True])
def test_claim_publication_crashes_leave_inert_orphan_or_same_successor(runner,env,monkeypatch,after_claim):
    source,tasks,candidate,ancestors=anchor(runner,env,index=1)
    stop(runner,source,monkeypatch)
    known=set(runner.brief.workspace.root.iterdir());original=TaskHandle.create
    def create(handle,name,data):
        if name=='continuation.json' and not after_claim:raise OSError('before publication')
        result=original(handle,name,data)
        if name=='continuation.json':raise OSError('after publication')
        return result
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle,'create',create)
        with pytest.raises(OSError):prepare(runner,source)
    orphan=runner.inspect(next(iter(set(runner.brief.workspace.root.iterdir())-known)).name)
    if not after_claim:
        with pytest.raises(TaskError,match='CLAIM_CHANGED'):run(runner,orphan)
    resumed=prepare(runner,source)
    assert (resumed['task_id']==orphan['task_id'])==after_claim
    if not after_claim:
        with pytest.raises(TaskError,match='CLAIM_CHANGED'):run(runner,orphan)
    assert run(runner,resumed)['status']=='SUCCEEDED'


def test_completed_replay_does_not_need_source_or_failed_history(runner,env,monkeypatch):
    source,tasks,candidate,ancestors=anchor(runner,env,index=1)
    stop(runner,source,monkeypatch)
    resumed=prepare(runner,source);assert run(runner,resumed)['status']=='SUCCEEDED'
    for task in [source,*ancestors]:
        directory=folder(runner,task);directory.rename(directory.with_name('hidden-'+directory.name))
    assert run(runner,resumed)['status']=='SUCCEEDED'
    with pytest.raises((TaskError,OSError)):runner.verify(resumed['task_id'])


def test_budget_checked_before_creating_parent_or_claim(runner,env,monkeypatch):
    source,tasks,candidate,ancestors=anchor(runner,env,index=1)
    stop(runner,source,monkeypatch)
    before=set(runner.brief.workspace.root.iterdir());monkeypatch.setattr('freya.replacement_continuation.MAX_PLAN_BYTES',1)
    with pytest.raises(TaskError,match='BYTE_BUDGET'):prepare(runner,source)
    assert before==set(runner.brief.workspace.root.iterdir())


def test_reconcile_is_read_only_and_marks_explicit_unverified_eligibility(runner,env,monkeypatch):
    source,tasks,candidate,ancestors=anchor(runner,env,index=1)
    stop(runner,source,monkeypatch)
    before=history(runner,[source,*ancestors,candidate])
    result=runner.reconcile(source['task_id'])
    assert result['replacement_continuation']=='PREVIEW_AVAILABLE_NOT_VERIFIED'
    assert result['lineage_validation']=='NOT_CHECKED' and result['source_freshness']=='NOT_CHECKED'
    resumed=prepare(runner,source);stop(runner,resumed,monkeypatch)
    assert runner.reconcile(resumed['task_id'])['next_step']=='REPLACEMENT_CONTINUATION_PREVIEW_AVAILABLE'
    assert before==history(runner,[source,*ancestors,candidate])


@pytest.mark.parametrize('change',['missing_cancel','failed','uncertain','completed_changed','prepared','succeeded','all_completed'])
def test_only_safe_stop_with_admitted_prefix_and_remaining_work_is_eligible(runner,env,monkeypatch,change):
    source,tasks,candidate,ancestors=anchor(runner,env,index=1)
    if change=='prepared':pass
    elif change=='succeeded':assert run(runner,source)['status']=='SUCCEEDED'
    elif change in ('failed','uncertain','completed_changed','all_completed'):
        from freya.task_sequences import _record_sequence, _step
        path=folder(runner,source)/'events.jsonl';events=[json.loads(line) for line in path.read_bytes().splitlines()]
        with runner.brief.workspace.task(source['task_id']) as handle:
            _record_sequence(handle,events,source['plan_hash'],'STARTED')
            if change in ('failed','uncertain'):
                _record_sequence(handle,events,source['plan_hash'],'STEP_STARTED',**_step(0,source['plan']['children'][0]))
                if change=='failed':_record_sequence(handle,events,source['plan_hash'],'FAILED',**_step(0,source['plan']['children'][0]),child_status='FAILED')
                else:_record_sequence(handle,events,source['plan_hash'],'RECOVERY_REQUIRED',code='CHILD_ACTION_UNCERTAIN')
            elif change=='completed_changed':_record_sequence(handle,events,source['plan_hash'],'RECOVERY_REQUIRED',code='COMPLETED_CHILD_CHANGED')
            else:
                for n,binding in enumerate(source['plan']['children']):
                    _record_sequence(handle,events,source['plan_hash'],'STEP_STARTED',**_step(n,binding))
                    assert runner.run(binding['task_id'],binding['plan_hash'])['status']=='SUCCEEDED'
                    if n<len(source['plan']['children'])-1:_record_sequence(handle,events,source['plan_hash'],'STEP_SUCCEEDED',**_step(n,binding))
                _record_sequence(handle,events,source['plan_hash'],'RECOVERY_REQUIRED',code='INTERRUPTED_NO_AUTOMATIC_RESUME')
    else:
        stop(runner,source,monkeypatch)
        (folder(runner,source)/'cancel.json').unlink()
        assert runner.reconcile(source['task_id'])['replacement_continuation']=='REVIEW_REQUIRED'
    with pytest.raises(TaskError):prepare(runner,source)
    assert not (folder(runner,source)/'continuation.json').exists()


@pytest.mark.parametrize('kind',['v1','v3','v5','v6'])
def test_legacy_sources_require_their_existing_policy(runner,env,monkeypatch,kind):
    tasks=[child(runner,'brief'),child(runner,'json-check')]
    source=runner.prepare_sequence('UsageOS','Same work.',[bind(t) for t in tasks],cancellable=kind!='v1')
    if kind!='v1':stop(runner,source,monkeypatch)
    if kind in ('v5','v6'):
        source=runner.prepare_continuation(source['task_id'],source['plan_hash'],runner.inspect(source['task_id'])['journal_hash'],repeatable=kind=='v6')
        stop(runner,source,monkeypatch)
    with pytest.raises(TaskError,match='SOURCE_REQUIRED'):prepare(runner,source)


@pytest.mark.parametrize('policy',['v5','v6','v7','v8'])
def test_v9_cannot_reset_replacement_or_legacy_continuation_limits(runner,env,monkeypatch,policy):
    source,tasks,candidate,ancestors=anchor(runner,env,index=1)
    stop(runner,source,monkeypatch);resumed=prepare(runner,source);stop(runner,resumed,monkeypatch)
    snapshot=runner.inspect(resumed['task_id'])
    with pytest.raises(TaskError):
        if policy in ('v5','v6'):runner.prepare_continuation(resumed['task_id'],resumed['plan_hash'],snapshot['journal_hash'],repeatable=policy=='v6')
        else:runner.prepare_replacement(resumed['task_id'],resumed['plan_hash'],snapshot['journal_hash'],bind(child(runner,'json-check')),repeatable=policy=='v8')


@pytest.mark.parametrize('repeatable,replacement_aware',[(True,True),(0,True),(False,1),(False,None)])
def test_conflicting_or_non_boolean_policies_fail_before_access(runner,repeatable,replacement_aware):
    with pytest.raises(TaskError,match='INVALID_CONTINUATION_POLICY'):
        runner.prepare_continuation('invalid','0'*64,'0'*64,repeatable=repeatable,replacement_aware=replacement_aware)


@pytest.mark.parametrize('change',['malformed','target_hash','self_cycle','source_changed','replacement_successor'])
def test_malformed_or_conflicting_claims_are_not_repaired(runner,env,monkeypatch,change):
    source,tasks,candidate,ancestors=anchor(runner,env,index=1)
    stop(runner,source,monkeypatch);resumed=prepare(runner,source)
    path=folder(runner,source)/'continuation.json';claim=json.loads(path.read_bytes())
    if change=='malformed':path.write_text('{')
    elif change=='replacement_successor':
        with runner.brief.workspace.task(source['task_id'],control=True) as control:
            source_snapshot=claim['source'];binding=source['plan']['children'][0]
            replacement=runner.sequence.replacement.expected_claim(source_snapshot,binding,resumed['task_id'],resumed['plan_hash'])
            control.create('replacement.json',encoded(replacement))
    else:
        if change=='target_hash':claim['plan_hash']='0'*64
        elif change=='self_cycle':claim['task_id']=source['task_id']
        else:claim['source']['journal_hash']='0'*64
        path.write_bytes(encoded(claim))
    before=path.read_bytes()
    with pytest.raises(TaskError):prepare(runner,source)
    with pytest.raises(TaskError):run(runner,resumed)
    assert path.read_bytes()==before


def test_all_leases_held_through_publication_and_child_action(runner,env,monkeypatch):
    source,tasks,candidate,ancestors=anchor(runner,env,index=1)
    stop(runner,source,monkeypatch)
    def held():
        for task in [source,*ancestors,*tasks,candidate]:
            with pytest.raises(TaskError,match='TASK_BUSY'):
                with runner.brief.workspace.task(task['task_id']):pass
        for task in [source,ancestors[0],ancestors[1]]:
            with pytest.raises(TaskError,match='TASK_BUSY'):
                with runner.brief.workspace.task(task['task_id'],control=True):pass
    original=TaskHandle.create
    def create(handle,name,data):
        if name=='continuation.json':held()
        return original(handle,name,data)
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle,'create',create);resumed=prepare(runner,source)
    original_run=runner.check._run_locked
    def action(handle,task_id,digest):
        if task_id==candidate['task_id']:held()
        return original_run(handle,task_id,digest)
    monkeypatch.setattr(runner.check,'_run_locked',action)
    assert run(runner,resumed)['status']=='SUCCEEDED'


def test_service_prefix_is_freshly_verified_once_and_replay_has_no_gets(runner,env,monkeypatch,wire):
    path=env[0]/'Projects/UsageOS/repair.json';path.write_text('{bad:}')
    tasks=[child(runner,'github-check'),runner.prepare_check('UsageOS',['Projects/UsageOS/repair.json']),child(runner,'brief')]
    root=runner.prepare_sequence('UsageOS','Complete the inspected mixed work.',[bind(t) for t in tasks])
    assert run(runner,root)['status']=='FAILED'
    path.write_text('{}');candidate=runner.prepare_check('UsageOS',['Projects/UsageOS/repair.json'])
    source=runner.prepare_replacement(root['task_id'],root['plan_hash'],runner.inspect(root['task_id'])['journal_hash'],bind(candidate),repeatable=True)
    stop(runner,source,monkeypatch,1)
    count=len(wire[0]);resumed=prepare(runner,source);assert len(wire[0])==count+1
    count=len(wire[0]);assert run(runner,resumed)['status']=='SUCCEEDED' and len(wire[0])==count+1
    count=len(wire[0]);assert run(runner,resumed)['replayed'] and len(wire[0])==count
    assert len(runner.verify(resumed['task_id'])['verification'])==3 and len(wire[0])==count+1


def test_v9_failure_stops_and_idempotent_preparation_returns_existing_failure(runner,env,monkeypatch):
    source,tasks,candidate,ancestors=anchor(runner,env,index=1)
    stop(runner,source,monkeypatch);resumed=prepare(runner,source)
    def fail(*args):raise TaskError('FIXTURE_PREWRITE_FAILURE')
    with monkeypatch.context() as patch:
        patch.setattr('freya.terminal.execute',fail)
        assert run(runner,resumed)['status']=='FAILED'
    assert runner.inspect(tasks[2]['task_id'])['status']=='PREPARED'
    assert prepare(runner,source)['task_id']==resumed['task_id']
    assert prepare(runner,source)['status']=='FAILED'
    with pytest.raises(TaskError,match='SOURCE_NOT_SAFELY_STOPPED'):prepare(runner,resumed)
