"""New claims bound legacy history without rewriting old unclaimed edges."""
import json
import pytest
from freya.task_tools import TaskError, TaskHandle, encoded
from test_task_sequences import runner,env,wire,child,bind,run,folder,rewrite,settings
from test_sequence_ordering import model
from test_replacement_continuation import stop
from test_sequence_continuation import prepare as v5
from test_repeated_continuation import prepare as v6


def prepare(runner,task):
    snapshot=runner.inspect(task['task_id'])
    return runner.prepare_continuation(task['task_id'],task['plan_hash'],snapshot['journal_hash'],claimed=True)


def chain(runner,monkeypatch,*,root=3,count=0,legacy='none',selected=False,kinds=None):
    from freya.task_sequences import _record_sequence, _step
    tasks=[child(runner,k,selected=selected) for k in (kinds or ['brief','json-check','json-check'])]
    task=runner.prepare_sequence('UsageOS','Keep these exact original tasks.',[bind(t) for t in tasks],
        cancellable=root in (3,4),**({'client':model(['step1','step2','step3'])} if root in (2,4) else {}))
    if root in (3,4):stop(runner,task,monkeypatch,count)
    else:
        with runner.brief.workspace.task(task['task_id']) as handle:
            events=runner.sequence._load(handle,task['task_id'])[2]
            _record_sequence(handle,events,task['plan_hash'],'STARTED')
            for index in range(count):
                _record_sequence(handle,events,task['plan_hash'],'STEP_STARTED',**_step(index,task['plan']['children'][index]))
                assert run(runner,tasks[index])['status']=='SUCCEEDED'
                _record_sequence(handle,events,task['plan_hash'],'STEP_SUCCEEDED',**_step(index,task['plan']['children'][index]))
        assert run(runner,task)['status']=='RECOVERY_REQUIRED'
    ancestors=[]
    for kind in ([] if legacy=='none' else legacy.split('-')):
        ancestors.append(task);task=(v5 if kind=='v5' else v6)(runner,task);stop(runner,task,monkeypatch)
    return task,tasks,ancestors


def frozen(runner,tasks):
    return [{p.name:p.read_bytes() for p in folder(runner,t).iterdir() if p.name not in ('.lock','.control.lock','continuation.json')} for t in tasks]


@pytest.mark.parametrize('root',[1,2,3,4])
@pytest.mark.parametrize('legacy',['none','v5','v6'])
@pytest.mark.parametrize('count',range(3))
def test_original_and_legacy_paths_publish_one_exact_claimed_successor(runner,env,monkeypatch,root,legacy,count):
    source,tasks,ancestors=chain(runner,monkeypatch,root=root,count=count,legacy=legacy)
    before=frozen(runner,[source,*tasks[:count],*ancestors]);result=prepare(runner,source)
    assert result['plan']['schema']=='freya.sequence-task.v12'
    assert len(result['plan']['continuation']['sources'])==1+len(ancestors)
    assert len(result['plan']['continuation']['prefix'])==count
    assert result['plan']['children']==source['plan']['children'][count if legacy=='none' else 0:]
    assert result['plan']['goal']==source['plan']['goal']
    assert runner.inspect(source['task_id'])['continuation_successor']['task_id']==result['task_id']
    assert prepare(runner,source)['task_id']==result['task_id']
    assert run(runner,result)['status']=='SUCCEEDED'
    assert len(runner.verify(result['task_id'])['verification'])==3
    assert run(runner,result)['replayed'] and prepare(runner,source)['status']=='SUCCEEDED'
    assert before==frozen(runner,[source,*tasks[:count],*ancestors])
    assert all(not (folder(runner,t)/'continuation.json').exists() for t in ancestors)


@pytest.mark.parametrize('root',[1,2,3,4])
def test_selected_intent_and_mixed_legacy_v5_v6_edges_remain_unchanged(runner,env,monkeypatch,root):
    source,tasks,ancestors=chain(runner,monkeypatch,root=root,count=1,legacy='v5-v6',selected=True)
    before=frozen(runner,[source,*ancestors]);result=prepare(runner,source)
    assert len(result['plan']['continuation']['sources'])==3
    assert run(runner,result)['status']=='SUCCEEDED' and len(runner.verify(result['task_id'])['verification'])==3
    assert before==frozen(runner,[source,*ancestors])


@pytest.mark.parametrize('legacy',['none','v5','v6','v5-v6'])
def test_repeat_claimed_stops_share_the_four_source_limit_with_old_edges(runner,env,monkeypatch,legacy):
    source,tasks,ancestors=chain(runner,monkeypatch,legacy=legacy)
    for count in range(len(ancestors)+1,5):
        result=prepare(runner,source);assert len(result['plan']['continuation']['sources'])==count
        source=result;stop(runner,source,monkeypatch)
    before=set(runner.brief.workspace.root.iterdir())
    assert runner.reconcile(source['task_id'])['claimed_continuation']=='DEPTH_LIMIT_REACHED'
    with pytest.raises(TaskError,match='DEPTH_LIMIT'):prepare(runner,source)
    assert before==set(runner.brief.workspace.root.iterdir())


@pytest.mark.parametrize('legacy',['v5','v6'])
@pytest.mark.parametrize('present',[False,True])
def test_historical_legacy_edges_can_be_unclaimed_or_exactly_claimed(runner,env,monkeypatch,legacy,present):
    source,tasks,ancestors=chain(runner,monkeypatch,count=1,legacy=legacy)
    if present:
        old=ancestors[0];snapshot=runner.inspect(old['task_id']);receipt={k:snapshot[k] for k in ('task_id','plan_hash','journal_hash')};receipt['cancel_sha256']=source['plan']['continuation'].get('source_cancel_sha256') if legacy=='v5' else source['plan']['continuation']['sources'][0]['cancel_sha256']
        with runner.brief.workspace.task(old['task_id'],control=True) as control:
            control.create('continuation.json',encoded(runner.sequence.claimed_continuation.expected_claim(receipt,source['task_id'],source['plan_hash'])))
    result=prepare(runner,source);assert run(runner,result)['status']=='SUCCEEDED'
    assert (folder(runner,ancestors[0])/'continuation.json').exists()==present


@pytest.mark.parametrize('change',['source_hash','source_journal','cancel','old_source_journal','old_prefix','prefix_artifact','prefix_source','suffix_output','suffix_state','claim','old_claim'])
def test_changed_history_or_claims_refuse_before_new_child_actions(runner,env,monkeypatch,change):
    source,tasks,ancestors=chain(runner,monkeypatch,count=1,legacy='v5-v6');result=prepare(runner,source)
    if change in ('source_hash','source_journal','old_source_journal'):
        task=ancestors[0] if change=='old_source_journal' else source
        if change=='source_hash':
            path=folder(runner,task)/'plan.json';record=json.loads(path.read_bytes());record['plan']['goal']='Changed';path.write_bytes(encoded(record))
        else:
            path=folder(runner,task)/'events.jsonl';events=[json.loads(line) for line in path.read_bytes().splitlines()];events[-1]['time']='changed';path.write_bytes(b''.join(encoded(e)+b'\n' for e in events))
    elif change=='cancel':(folder(runner,source)/'cancel.json').unlink()
    elif change=='old_prefix':
        task=ancestors[1];rewrite(runner,task,lambda p:p['continuation']['prefix'][0].update(verification_sha256='0'*64))
    elif change=='prefix_artifact':(folder(runner,tasks[0])/'brief.md').write_text('changed')
    elif change=='prefix_source':env[1].write_text('changed source')
    elif change=='suffix_output':
        path=folder(runner,tasks[1])/'check.json';path.write_text('{}');path.chmod(0o600)
    elif change=='suffix_state':assert run(runner,tasks[1])['status']=='SUCCEEDED'
    elif change=='claim':(folder(runner,source)/'continuation.json').unlink()
    else:
        old=ancestors[0];snapshot=result['plan']['continuation']['sources'][0]
        with runner.brief.workspace.task(old['task_id'],control=True) as control:
            control.create('continuation.json',encoded(runner.sequence.claimed_continuation.expected_claim(snapshot,result['task_id'],result['plan_hash'])))
    before=frozen(runner,[result,*tasks[1:]])
    with pytest.raises(TaskError):run(runner,result)
    assert before==frozen(runner,[result,*tasks[1:]])


@pytest.mark.parametrize('lease',['root','root_control','v5','v5_control','v6','v6_control','prefix','child1','child2'])
def test_every_unique_ancestor_control_and_child_lease_is_required(runner,env,monkeypatch,lease):
    source,tasks,ancestors=chain(runner,monkeypatch,count=1,legacy='v5-v6')
    task={'root':ancestors[0],'root_control':ancestors[0],'v5':ancestors[1],'v5_control':ancestors[1],
          'v6':source,'v6_control':source,'prefix':tasks[0],'child1':tasks[1],'child2':tasks[2]}[lease]
    with runner.brief.workspace.task(task['task_id'],control=lease.endswith('_control')):
        with pytest.raises(TaskError,match='TASK_BUSY'):prepare(runner,source)
    result=prepare(runner,source)
    with runner.brief.workspace.task(task['task_id'],control=lease.endswith('_control')):
        with pytest.raises(TaskError,match='TASK_BUSY'):run(runner,result)
    assert runner.inspect(result['task_id'])['status']=='PREPARED'


@pytest.mark.parametrize('after',[False,True])
def test_claim_crashes_leave_inert_orphan_or_same_durable_successor(runner,env,monkeypatch,after):
    source,tasks,ancestors=chain(runner,monkeypatch,legacy='v5');known=set(runner.brief.workspace.root.iterdir());original=TaskHandle.create
    def create(handle,name,data):
        if name=='continuation.json' and not after:raise OSError('before claim')
        result=original(handle,name,data)
        if name=='continuation.json':raise OSError('after claim')
        return result
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle,'create',create)
        with pytest.raises(OSError):prepare(runner,source)
    orphan=runner.inspect(next(iter(set(runner.brief.workspace.root.iterdir())-known)).name)
    if not after:
        with pytest.raises(TaskError,match='CLAIM_CHANGED'):run(runner,orphan)
    result=prepare(runner,source);assert (result['task_id']==orphan['task_id'])==after
    assert run(runner,result)['status']=='SUCCEEDED'


@pytest.mark.parametrize('policy',['v5','v6','v7','v8','v9','v10','v11'])
def test_no_older_policy_can_fork_claimed_source_or_reset_v12(runner,env,monkeypatch,policy):
    source,tasks,ancestors=chain(runner,monkeypatch);result=prepare(runner,source)
    for task in (source,result):
        if task is result:stop(runner,result,monkeypatch)
        snapshot=runner.inspect(task['task_id'])
        with pytest.raises(TaskError):
            if policy in ('v5','v6','v9','v11'):
                runner.prepare_continuation(task['task_id'],task['plan_hash'],snapshot['journal_hash'],repeatable=policy=='v6',replacement_aware=policy=='v9',continued_replacement=policy=='v11')
            else:runner.prepare_replacement(task['task_id'],task['plan_hash'],snapshot['journal_hash'],bind(child(runner,'json-check')),repeatable=policy=='v8',continued=policy=='v10')


@pytest.mark.parametrize('flags',[{'claimed':1},{'claimed':None},{'claimed':True,'repeatable':True},{'claimed':True,'replacement_aware':True},{'claimed':True,'continued_replacement':True}])
def test_claimed_flag_is_boolean_and_mutually_exclusive(runner,flags):
    with pytest.raises(TaskError,match='INVALID_CONTINUATION_POLICY'):runner.prepare_continuation('bad','0'*64,'0'*64,**flags)


def test_claimed_byte_budget_precedes_workspace_or_claim_creation(runner,env,monkeypatch):
    source,tasks,ancestors=chain(runner,monkeypatch);before=set(runner.brief.workspace.root.iterdir())
    monkeypatch.setattr('freya.replacement_continuation.MAX_PLAN_BYTES',1)
    with pytest.raises(TaskError,match='BYTE_BUDGET'):prepare(runner,source)
    assert before==set(runner.brief.workspace.root.iterdir())


def test_claimed_completed_replay_does_not_load_ancestors(runner,env,monkeypatch):
    source,tasks,ancestors=chain(runner,monkeypatch,count=1,legacy='v5-v6');result=prepare(runner,source);assert run(runner,result)['status']=='SUCCEEDED'
    for task in [source,*ancestors]:
        directory=folder(runner,task);directory.rename(directory.with_name('hidden-'+directory.name))
    assert run(runner,result)['replayed']
    with pytest.raises((OSError,TaskError)):runner.verify(result['task_id'])


@pytest.mark.parametrize('change',['malformed','source','target_hash','self_cycle','extra','replacement_claim'])
def test_unknown_or_conflicting_claims_are_never_repaired(runner,env,monkeypatch,change):
    source,tasks,ancestors=chain(runner,monkeypatch);result=prepare(runner,source)
    path=folder(runner,source)/'continuation.json';claim=json.loads(path.read_bytes())
    if change=='malformed':path.write_text('{')
    elif change=='replacement_claim':
        with runner.brief.workspace.task(source['task_id'],control=True) as control:
            control.create('replacement.json',encoded(runner.sequence.replacement.expected_claim(claim['source'],source['plan']['children'][0],result['task_id'],result['plan_hash'])))
    else:
        if change=='source':claim['source']['journal_hash']='0'*64
        elif change=='target_hash':claim['plan_hash']='0'*64
        elif change=='self_cycle':claim['task_id']=source['task_id']
        else:claim['run']=True
        path.write_bytes(encoded(claim))
    before=path.read_bytes()
    with pytest.raises(TaskError):prepare(runner,source)
    with pytest.raises(TaskError):run(runner,result)
    assert before==path.read_bytes()


@pytest.mark.parametrize('change',['sources','source_hash','goal','prefix','children','profile','cycle','depth'])
def test_forged_v12_receipts_cannot_drop_history_or_change_execution(runner,env,monkeypatch,change):
    source,tasks,ancestors=chain(runner,monkeypatch,count=1,legacy='v5');result=prepare(runner,source)
    def mutate(p):
        r=p['continuation']
        if change=='sources':r['sources']=r['sources'][1:]
        elif change=='source_hash':r['sources'][0]['journal_hash']='0'*64
        elif change=='goal':p['goal']='Other goal.'
        elif change=='prefix':r['prefix'][0]['verification_sha256']='0'*64
        elif change=='children':p['children'].pop()
        elif change=='profile':p['profile']['successor_claim']='OPTIONAL'
        elif change=='cycle':r['sources'][0]['task_id']=p['task_id']
        else:r['sources']*=3
    result['plan_hash']=rewrite(runner,result,mutate);before=frozen(runner,tasks)
    with pytest.raises(TaskError):run(runner,result)
    assert before==frozen(runner,tasks)


@pytest.mark.parametrize('legacy',['v5','v6'])
def test_preexisting_unclaimed_sibling_cannot_run_after_new_source_claim(runner,env,monkeypatch,legacy):
    source,tasks,ancestors=chain(runner,monkeypatch,count=1)
    sibling=(v5 if legacy=='v5' else v6)(runner,source)
    result=prepare(runner,source);before=frozen(runner,[sibling,*tasks])
    with pytest.raises(TaskError,match='CLAIMED_CONTINUATION_POLICY_REQUIRED'):run(runner,sibling)
    assert before==frozen(runner,[sibling,*tasks])
    assert run(runner,result)['status']=='SUCCEEDED'


def test_new_v12_edges_require_claims_even_after_later_stops(runner,env,monkeypatch):
    source,tasks,ancestors=chain(runner,monkeypatch,count=1,legacy='v5')
    first=prepare(runner,source);stop(runner,first,monkeypatch);second=prepare(runner,first)
    (folder(runner,source)/'continuation.json').unlink()
    with pytest.raises(TaskError,match='CLAIM_CHANGED'):run(runner,second)
    assert runner.inspect(tasks[1]['task_id'])['status']=='PREPARED'


def test_all_unique_leases_stay_held_during_claim_publication_and_action(runner,env,monkeypatch):
    source,tasks,ancestors=chain(runner,monkeypatch,count=1,legacy='v5-v6')
    def held():
        for task in [source,*ancestors,*tasks]:
            with pytest.raises(TaskError,match='TASK_BUSY'):
                with runner.brief.workspace.task(task['task_id']):pass
        for task in [source,*ancestors]:
            with pytest.raises(TaskError,match='TASK_BUSY'):
                with runner.brief.workspace.task(task['task_id'],control=True):pass
    original=TaskHandle.create
    def create(handle,name,data):
        if name=='continuation.json':held()
        return original(handle,name,data)
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle,'create',create);result=prepare(runner,source)
    original_run=runner.check._run_locked
    def action(handle,task_id,digest):
        if task_id==tasks[1]['task_id']:held()
        return original_run(handle,task_id,digest)
    monkeypatch.setattr(runner.check,'_run_locked',action);assert run(runner,result)['status']=='SUCCEEDED'


@pytest.mark.parametrize('after',[0,1])
def test_cancellation_stops_only_new_admissions_and_next_claimed_suffix_is_exact(runner,env,monkeypatch,after):
    source,tasks,ancestors=chain(runner,monkeypatch);result=prepare(runner,source);stop(runner,result,monkeypatch,after)
    assert runner.inspect(tasks[after]['task_id'])['status']=='PREPARED'
    next_task=prepare(runner,result);assert len(next_task['plan']['continuation']['prefix'])==after
    assert run(runner,next_task)['status']=='SUCCEEDED'


def test_fail_stop_and_same_failed_successor_are_not_retried(runner,env,monkeypatch):
    source,tasks,ancestors=chain(runner,monkeypatch,count=1);result=prepare(runner,source)
    def fail(*args):raise TaskError('FIXTURE_PREWRITE_FAILURE')
    with monkeypatch.context() as patch:
        patch.setattr('freya.terminal.execute',fail);assert run(runner,result)['status']=='FAILED'
    assert runner.inspect(tasks[2]['task_id'])['status']=='PREPARED'
    assert prepare(runner,source)['status']=='FAILED'
    with pytest.raises(TaskError,match='SOURCE_NOT_SAFELY_STOPPED'):prepare(runner,result)


def test_fresh_service_prefix_is_checked_once_and_replay_has_no_gets(runner,env,monkeypatch,wire):
    source,tasks,ancestors=chain(runner,monkeypatch,count=1,legacy='v5-v6',kinds=['github-check','brief','json-check'])
    calls=len(wire[0]);result=prepare(runner,source);assert len(wire[0])==calls+1
    calls=len(wire[0]);assert run(runner,result)['status']=='SUCCEEDED' and len(wire[0])==calls+1
    calls=len(wire[0]);assert run(runner,result)['replayed'] and len(wire[0])==calls
    assert len(runner.verify(result['task_id'])['verification'])==3 and len(wire[0])==calls+1


def test_reconciliation_is_read_only_and_distinguishes_existing_successor(runner,env,monkeypatch):
    source,tasks,ancestors=chain(runner,monkeypatch,count=1,legacy='v5');before=frozen(runner,[source,*ancestors,*tasks])
    result=runner.reconcile(source['task_id']);assert result['claimed_continuation']=='PREVIEW_AVAILABLE_NOT_VERIFIED'
    assert result['lineage_validation']=='NOT_CHECKED' and result['source_freshness']=='NOT_CHECKED'
    assert before==frozen(runner,[source,*ancestors,*tasks])
    first=prepare(runner,source);assert runner.reconcile(source['task_id'])['claimed_continuation']=='SUCCESSOR_ALREADY_PUBLISHED'
    stop(runner,first,monkeypatch);assert runner.reconcile(first['task_id'])['next_step']=='CLAIMED_CONTINUATION_PREVIEW_AVAILABLE'


@pytest.mark.parametrize('root',[1,2,3,4])
@pytest.mark.parametrize('legacy',['none','v5','v6','v5-v6'])
def test_restart_coordinates_original_legacy_and_claimed_chains_without_child_actions(runner,env,monkeypatch,root,legacy):
    from test_restart_coordination import binding
    source,tasks,ancestors=chain(runner,monkeypatch,root=root,count=1,legacy=legacy)
    batch=runner.prepare_restart([binding(runner,source)])
    assert batch['plan']['entries'][0]['preview']['schema']=='freya.sequence-task.v12'
    before=frozen(runner,[source,*tasks,*ancestors]);published=run(runner,batch)
    assert published['status']=='SUCCEEDED' and published['child_actions']==0
    assert before==frozen(runner,[source,*tasks,*ancestors])
    successor=published['publications'][0];assert runner.inspect(successor['task_id'])['status']=='PREPARED'
    assert run(runner,batch)['replayed']
    assert runner.verify(batch['task_id'])['verification'][0]['child_results']=='NOT_VERIFIED'
    assert run(runner,successor)['status']=='SUCCEEDED'


@pytest.mark.parametrize('after',[False,True])
def test_restart_publication_crash_resumes_same_legacy_source_claim(runner,env,monkeypatch,after):
    from test_restart_coordination import binding
    source,tasks,ancestors=chain(runner,monkeypatch,count=1,legacy='v5-v6');batch=runner.prepare_restart([binding(runner,source)])
    original=TaskHandle.create
    def create(handle,name,data):
        if name=='continuation.json' and not after:raise OSError('before claim')
        result=original(handle,name,data)
        if name=='continuation.json':raise OSError('after claim')
        return result
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle,'create',create)
        with pytest.raises(OSError):run(runner,batch)
    claimed=runner.inspect(source['task_id'])['continuation_successor']
    published=run(runner,batch);assert published['status']=='SUCCEEDED'
    if after:assert published['publications'][0]['task_id']==claimed['task_id']
    assert runner.inspect(tasks[1]['task_id'])['status']=='PREPARED'


@pytest.mark.parametrize('root',[1,2,3,4])
@pytest.mark.parametrize('claimed',[False,True])
def test_unflushed_admitted_success_is_verified_without_rerunning_child(runner,env,monkeypatch,root,claimed):
    tasks=[child(runner,'json-check') for _ in range(3)]
    source=runner.prepare_sequence('UsageOS','Keep the admitted success.',[bind(t) for t in tasks],
        cancellable=root in (3,4),**({'client':model(['step1','step2','step3'])} if root in (2,4) else {}))
    if claimed:
        from freya.task_sequences import _record_sequence
        with runner.brief.workspace.task(source['task_id']) as handle:
            events=runner.sequence._load(handle,source['task_id'])[2]
            _record_sequence(handle,events,source['plan_hash'],'STARTED')
        assert run(runner,source)['status']=='RECOVERY_REQUIRED'
        source=prepare(runner,source)
    append=TaskHandle.append_event
    def interrupt(handle,event):
        if event['plan_hash']==source['plan_hash'] and event['state']=='STEP_SUCCEEDED':raise KeyboardInterrupt()
        return append(handle,event)
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle,'append_event',interrupt)
        with pytest.raises(KeyboardInterrupt):run(runner,source)
    assert run(runner,source)['status']=='RECOVERY_REQUIRED'
    before=frozen(runner,tasks[:1]);successor=prepare(runner,source)
    assert len(successor['plan']['continuation']['prefix'])==1
    assert run(runner,successor)['status']=='SUCCEEDED'
    assert len(runner.verify(successor['task_id'])['verification'])==3
    assert before==frozen(runner,tasks[:1])


@pytest.mark.parametrize('legacy',['none','v5-v6'])
@pytest.mark.parametrize('claimed',[False,True])
def test_restart_refuses_changed_admitted_prefix_even_if_another_claim_was_published(runner,env,monkeypatch,legacy,claimed):
    from freya.task_sequences import _record_sequence, _step
    from test_restart_coordination import binding
    tasks=[child(runner,'json-check') for _ in range(3)]
    source=runner.prepare_sequence('UsageOS','Retain the inspected preview.',[bind(t) for t in tasks],cancellable=True)
    if legacy!='none':
        stop(runner,source,monkeypatch);source=v5(runner,source)
        stop(runner,source,monkeypatch);source=v6(runner,source)
    with runner.brief.workspace.task(source['task_id']) as handle:
        events=runner.sequence._load(handle,source['task_id'])[2]
        _record_sequence(handle,events,source['plan_hash'],'STARTED')
        _record_sequence(handle,events,source['plan_hash'],'STEP_STARTED',**_step(0,source['plan']['children'][0]))
    assert run(runner,source)['status']=='RECOVERY_REQUIRED'
    batch=runner.prepare_restart([binding(runner,source)])
    assert not batch['plan']['entries'][0]['preview']['continuation']['prefix']
    assert run(runner,tasks[0])['status']=='SUCCEEDED'
    external=prepare(runner,source) if claimed else None
    result=run(runner,batch);assert result['status']=='FAILED' and not result['publications']
    if claimed:
        assert runner.inspect(source['task_id'])['continuation_successor']['task_id']==external['task_id']
    else:assert not (folder(runner,source)/'continuation.json').exists()
    assert runner.inspect(tasks[1]['task_id'])['status']=='PREPARED'


def test_forged_legacy_successor_cannot_reenter_unclaimed_policy_after_v12(runner,env,monkeypatch):
    from freya.task_sequences import REPEATED_PROFILE
    source,tasks,_=chain(runner,monkeypatch)
    first=prepare(runner,source);stop(runner,first,monkeypatch)
    forged=prepare(runner,first);stop(runner,forged,monkeypatch)
    forged['plan_hash']=rewrite(runner,forged,lambda p:p.update(schema='freya.sequence-task.v6',profile=dict(REPEATED_PROFILE)))
    path=folder(runner,forged)/'cancel.json';cancel=json.loads(path.read_bytes());cancel['plan_hash']=forged['plan_hash'];path.write_bytes(encoded(cancel))
    path=folder(runner,first)/'continuation.json';claim=json.loads(path.read_bytes());claim['plan_hash']=forged['plan_hash'];path.write_bytes(encoded(claim))
    before=frozen(runner,tasks)
    with pytest.raises(TaskError,match='CLAIMED_CONTINUATION_POLICY_REQUIRED'):prepare(runner,forged)
    assert before==frozen(runner,tasks)
