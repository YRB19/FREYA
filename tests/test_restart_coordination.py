"""Bounded publication resumes safely and never runs a continuation's children."""
import json
import pytest
from freya.task_tools import TaskError, TaskHandle, encoded
from test_child_replacement import runner, env, wire
from test_task_sequences import run, folder, rewrite, child, bind, settings
from test_replacement_continuation import anchor as old_anchor, stop, prepare as old_continue
from test_post_replacement_continuation import anchor as new_anchor, prepare as new_continue


def source(runner,env,monkeypatch,kind='v8',*,count=0,index=0,**options):
    if kind in ('v7','v8','v9'):
        task,tasks,candidate,ancestors=old_anchor(runner,env,'v7' if kind=='v7' else 'v8-one',index=index,**options)
        if kind=='v9':
            stop(runner,task,monkeypatch);ancestors=[task,*ancestors];task=old_continue(runner,task)
    else:
        task,tasks,candidate,ancestors=new_anchor(runner,env,monkeypatch,index=index,**options)
        if kind=='v11':
            stop(runner,task,monkeypatch);ancestors=[task,*ancestors];task=new_continue(runner,task)
    stop(runner,task,monkeypatch,count)
    return task,tasks,candidate,ancestors


def binding(runner,task):
    return {k:runner.inspect(task['task_id'])[k] for k in ('task_id','plan_hash','journal_hash')}


def prepare(runner,*tasks):
    return runner.prepare_restart([binding(runner,t) for t in tasks])


def frozen(runner,tasks):
    return [{p.name:p.read_bytes() for p in folder(runner,t).iterdir()
             if p.name not in ('.lock','.control.lock','continuation.json')} for t in tasks]


@pytest.mark.parametrize('kind',['v7','v8','v9','v10','v11'])
@pytest.mark.parametrize('count',range(3))
def test_fixed_preview_routes_preserve_history_and_never_run_children(runner,env,monkeypatch,kind,count):
    task,tasks,candidate,ancestors=source(runner,env,monkeypatch,kind,count=count)
    all_tasks=[task,*tasks,candidate,*ancestors];before=frozen(runner,all_tasks)
    result=prepare(runner,task)
    preview=result['plan']['entries'][0]['preview']
    assert preview['schema']==('freya.sequence-task.v11' if kind in ('v10','v11') else 'freya.sequence-task.v9')
    assert preview['children']==task['plan']['children'][count:]
    assert len(preview['continuation']['prefix'])==count
    assert not (folder(runner,task)/'continuation.json').exists()
    def no_action(*args):raise AssertionError('child action forbidden')
    with monkeypatch.context() as patch:
        for backend in [runner.brief,runner.check,runner.github]:patch.setattr(backend,'_run_locked',no_action)
        published=run(runner,result)
        assert published['status']=='SUCCEEDED' and published['child_actions']==0
        assert published['authority']=='CONTINUATION_PREVIEW_PUBLICATION_ONLY'
        assert len(published['publications'])==1
        assert run(runner,result)['replayed']
        check=runner.verify(result['task_id'])['verification'][0]
        assert check['publication']=='VERIFIED' and check['child_results']=='NOT_VERIFIED'
    assert before==frozen(runner,all_tasks)
    successor=published['publications'][0]
    assert runner.inspect(successor['task_id'])['status']=='PREPARED'
    assert run(runner,successor)['status']=='SUCCEEDED'
    assert len(runner.verify(successor['task_id'])['verification'])==3


@pytest.mark.parametrize('size',[1,2,3])
def test_fixed_order_publishes_at_most_three_independent_explicit_sources(runner,env,monkeypatch,size):
    tasks=[source(runner,env,monkeypatch,k)[0] for k in ['v8','v10','v11'][:size]]
    result=prepare(runner,*tasks);published=run(runner,result)
    assert [p['index'] for p in published['publications']]==list(range(size))
    assert published['status']=='SUCCEEDED'
    assert [runner.inspect(p['task_id'])['plan']['continuation']['sources'][-1]['task_id'] for p in published['publications']]==[t['task_id'] for t in tasks]
    assert all(runner.inspect(p['task_id'])['status']=='PREPARED' for p in published['publications'])
    assert len(runner.verify(result['task_id'])['verification'])==size


@pytest.mark.parametrize('change',['empty','too_many','tuple','duplicate','missing','extra','bad_id','plan_hash','journal_hash'])
def test_closed_explicit_inputs_are_checked_before_creating_batch(runner,env,monkeypatch,change):
    task,*_=source(runner,env,monkeypatch);b=binding(runner,task);sources=[dict(b)]
    if change=='empty':sources=[]
    elif change=='too_many':sources=[b]*4
    elif change=='tuple':sources=(b,)
    elif change=='duplicate':sources=[b,b]
    elif change=='missing':sources[0].pop('journal_hash')
    elif change=='extra':sources[0]['run']=True
    elif change=='bad_id':sources[0]['task_id']='../escape'
    else:sources[0][change]='0'*64
    before=set(runner.brief.workspace.root.iterdir())
    with pytest.raises(TaskError):runner.prepare_restart(sources)
    assert before==set(runner.brief.workspace.root.iterdir())


@pytest.mark.parametrize('kind',['original','v5','v6','brief','check'])
def test_original_legacy_sources_route_to_claimed_policy_and_non_sequences_refuse(runner,env,monkeypatch,kind):
    if kind in ('brief','check'):
        task=child(runner,'brief' if kind=='brief' else 'json-check')
        with pytest.raises(TaskError):runner.prepare_restart([{'task_id':task['task_id'],'plan_hash':task['plan_hash'],'journal_hash':'0'*64}])
    else:
        task=runner.prepare_sequence('UsageOS','Exact original work.',[bind(child(runner,'brief')),bind(child(runner,'json-check'))],cancellable=True)
        stop(runner,task,monkeypatch)
        if kind!='original':
            task=runner.prepare_continuation(task['task_id'],task['plan_hash'],runner.inspect(task['task_id'])['journal_hash'],repeatable=kind=='v6');stop(runner,task,monkeypatch)
        result=prepare(runner,task)
        assert result['plan']['entries'][0]['preview']['schema']=='freya.sequence-task.v12'
        assert run(runner,result)['status']=='SUCCEEDED'


@pytest.mark.parametrize('kind',['v9','v10','v11'])
def test_depth_exhaustion_cannot_be_reset_by_coordinator(runner,env,monkeypatch,kind):
    task,*_=source(runner,env,monkeypatch,kind)
    if kind=='v9':
        while len(task['plan']['continuation']['sources'])<4:
            task=old_continue(runner,task);stop(runner,task,monkeypatch)
    else:
        if kind=='v10':depth=len(task['plan']['replacement']['continuation_sources'])
        else:depth=len(task['plan']['continuation']['prior_sources'])+len(task['plan']['continuation']['sources'])
        while depth<4:
            task=new_continue(runner,task);stop(runner,task,monkeypatch);depth+=1
    with pytest.raises(TaskError,match='DEPTH_LIMIT'):prepare(runner,task)


@pytest.mark.parametrize('boundary',['STARTED','STEP_STARTED','STEP_PUBLISHED','SUCCEEDED'])
@pytest.mark.parametrize('after',[False,True])
def test_journal_interruption_resumes_only_idempotent_publication(runner,env,monkeypatch,boundary,after):
    task,tasks,candidate,ancestors=source(runner,env,monkeypatch,'v10')
    batch=prepare(runner,task);original=TaskHandle.append_event
    def append(handle,event):
        wanted=event['plan_hash']==batch['plan_hash'] and event['state']==boundary
        if wanted and not after:raise KeyboardInterrupt()
        result=original(handle,event)
        if wanted:raise KeyboardInterrupt()
        return result
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle,'append_event',append)
        with pytest.raises(KeyboardInterrupt):run(runner,batch)
    before=runner.inspect(task['task_id'])['continuation_successor']
    result=run(runner,batch)
    assert result['status']=='SUCCEEDED' and len(result['publications'])==1
    if before:assert result['publications'][0]['task_id']==before['task_id']
    assert runner.inspect(candidate['task_id'])['status']=='PREPARED'
    assert len([e for e in runner.inspect(batch['task_id'])['events'] if e['state']=='STEP_STARTED'])==1


@pytest.mark.parametrize('after',[False,True])
def test_claim_publication_crash_adopts_same_successor_or_leaves_inert_orphan(runner,env,monkeypatch,after):
    task,*_=source(runner,env,monkeypatch,'v11');batch=prepare(runner,task)
    known=set(runner.brief.workspace.root.iterdir());original=TaskHandle.create
    def create(handle,name,data):
        if name=='continuation.json' and not after:raise OSError('before claim')
        value=original(handle,name,data)
        if name=='continuation.json':raise OSError('after claim')
        return value
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle,'create',create)
        with pytest.raises(OSError):run(runner,batch)
    orphan=runner.inspect(next(iter(set(runner.brief.workspace.root.iterdir())-known)).name)
    if not after:
        with pytest.raises(TaskError,match='CLAIM_CHANGED'):run(runner,orphan)
    result=run(runner,batch);assert result['status']=='SUCCEEDED'
    assert (result['publications'][0]['task_id']==orphan['task_id'])==after
    assert runner.inspect(result['publications'][0]['task_id'])['status']=='PREPARED'


@pytest.mark.parametrize('already_acted',[False,True])
def test_two_prepared_batches_adopt_one_exact_matching_claim(runner,env,monkeypatch,already_acted):
    task,*_=source(runner,env,monkeypatch,'v10');first=prepare(runner,task);second=prepare(runner,task)
    a=run(runner,first)['publications'][0]
    if already_acted:assert run(runner,a)['status']=='SUCCEEDED'
    b=run(runner,second)['publications'][0];assert a==b
    check=runner.verify(second['task_id'])['verification'][0]
    assert check['successor_state']==('SUCCEEDED' if already_acted else 'PREPARED') and check['child_results']=='NOT_VERIFIED'
    with pytest.raises(TaskError,match='ALREADY_HAS_SUCCESSOR'):prepare(runner,task)


@pytest.mark.parametrize('change',['journal','cancel','failed_report','prefix_source','suffix_state','claim','preview_goal','preview_children','preview_receipt'])
def test_changed_source_or_preview_fail_stops_with_no_child_action(runner,env,monkeypatch,change):
    task,tasks,candidate,ancestors=source(runner,env,monkeypatch,'v10',index=1)
    batch=prepare(runner,task)
    if change=='journal':
        path=folder(runner,task)/'events.jsonl';events=[json.loads(line) for line in path.read_bytes().splitlines()];events[-1]['time']='changed';path.write_bytes(b''.join(encoded(e)+b'\n' for e in events))
    elif change=='cancel':(folder(runner,task)/'cancel.json').unlink()
    elif change=='failed_report':(folder(runner,ancestors[-1])/'check.json').write_text('{}')
    elif change=='prefix_source':(env[0]/settings()['paths'][0]).write_text('{"changed":true}')
    elif change=='suffix_state':assert run(runner,candidate)['status']=='SUCCEEDED'
    elif change=='claim':
        path=folder(runner,task)/'continuation.json';path.write_text('{');path.chmod(0o600)
    else:
        def mutate(p):
            preview=p['entries'][0]['preview']
            if change=='preview_goal':preview['goal']='Different goal.'
            elif change=='preview_children':preview['children']=preview['children'][:1]
            else:preview['continuation']['prefix'][0]['verification_sha256']='0'*64
        batch['plan_hash']=rewrite(runner,batch,mutate)
    before=frozen(runner,[task,*tasks,candidate,*ancestors])
    result=run(runner,batch);assert result['status']=='FAILED' and not result['publications']
    assert before==frozen(runner,[task,*tasks,candidate,*ancestors])
    assert run(runner,batch)['replayed']


def test_failure_on_second_source_keeps_first_publication_and_does_not_admit_third(runner,env,monkeypatch):
    tasks=[source(runner,env,monkeypatch,k)[0] for k in ('v7','v10','v11')];batch=prepare(runner,*tasks)
    (folder(runner,tasks[1])/'cancel.json').unlink()
    result=run(runner,batch);assert result['status']=='FAILED' and len(result['publications'])==1
    assert runner.inspect(result['publications'][0]['task_id'])['status']=='PREPARED'
    assert not (folder(runner,tasks[2])/'continuation.json').exists()
    assert len([e for e in runner.inspect(batch['task_id'])['events'] if e['state']=='STEP_STARTED'])==2


@pytest.mark.parametrize('when',['before','after_first','interrupted_admitted'])
def test_cancellation_uses_control_lease_and_stops_later_publications(runner,env,monkeypatch,when):
    tasks=[source(runner,env,monkeypatch,k)[0] for k in ('v8','v10')];batch=prepare(runner,*tasks)
    if when=='before':
        with runner.brief.workspace.task(batch['task_id']):
            assert runner.cancel(batch['task_id'],batch['plan_hash'])['status']=='CANCEL_REQUESTED'
    original=runner.restart._publish
    def publish(entry):
        if when=='interrupted_admitted':
            runner.cancel(batch['task_id'],batch['plan_hash']);raise KeyboardInterrupt()
        result=original(entry)
        if when=='after_first':runner.cancel(batch['task_id'],batch['plan_hash'])
        return result
    with monkeypatch.context() as patch:
        patch.setattr(runner.restart,'_publish',publish)
        if when=='interrupted_admitted':
            with pytest.raises(KeyboardInterrupt):run(runner,batch)
        else:result=run(runner,batch)
    if when=='interrupted_admitted':result=run(runner,batch)
    assert result['status']=='CANCELLED' and len(result['publications'])==int(when!='before')
    assert not (folder(runner,tasks[1])/'continuation.json').exists()
    assert run(runner,batch)['replayed']


@pytest.mark.parametrize('lease',['root','root_control','first_failed','v8','v8_control','v9','v9_control','second_failed',
    'source','source_control','prefix','candidate','suffix'])
def test_source_and_all_history_leases_gate_prepare_and_publication(runner,env,monkeypatch,lease):
    task,tasks,candidate,ancestors=source(runner,env,monkeypatch,'v10',index=1)
    v9,old,root,v8,failed=ancestors
    chosen={'root':root,'root_control':root,'first_failed':failed,'v8':v8,'v8_control':v8,'v9':v9,'v9_control':v9,
            'second_failed':old,'source':task,'source_control':task,'prefix':tasks[0],'candidate':candidate,'suffix':tasks[2]}[lease]
    with runner.brief.workspace.task(chosen['task_id'],control=lease.endswith('_control')):
        with pytest.raises(TaskError,match='TASK_BUSY'):prepare(runner,task)
    batch=prepare(runner,task)
    with runner.brief.workspace.task(chosen['task_id'],control=lease.endswith('_control')):
        assert run(runner,batch)['status']=='FAILED'
    assert not (folder(runner,task)/'continuation.json').exists()
    assert runner.inspect(candidate['task_id'])['status']=='PREPARED'


@pytest.mark.parametrize('control',[False,True])
def test_batch_leases_refuse_competing_run_without_changing_history(runner,env,monkeypatch,control):
    task,*_=source(runner,env,monkeypatch);batch=prepare(runner,task);before=frozen(runner,[batch])
    with runner.brief.workspace.task(batch['task_id'],control=control):
        with pytest.raises(TaskError,match='TASK_BUSY'):run(runner,batch)
    assert before==frozen(runner,[batch])


def test_complete_historical_leases_and_batch_lease_stay_held_through_publication(runner,env,monkeypatch):
    task,tasks,candidate,ancestors=source(runner,env,monkeypatch,'v10',index=1);batch=prepare(runner,task)
    original=TaskHandle.create
    def create(handle,name,data):
        if name=='continuation.json':
            for t in [batch,task,*tasks,candidate,*ancestors]:
                with pytest.raises(TaskError,match='TASK_BUSY'):
                    with runner.brief.workspace.task(t['task_id']):pass
            for t in [task,ancestors[0],ancestors[2],ancestors[3]]:
                with pytest.raises(TaskError,match='TASK_BUSY'):
                    with runner.brief.workspace.task(t['task_id'],control=True):pass
        return original(handle,name,data)
    monkeypatch.setattr(TaskHandle,'create',create);assert run(runner,batch)['status']=='SUCCEEDED'


@pytest.mark.parametrize('change',['seq_bool','time','entry_hash','start_index','publication_index','publication_hash',
    'publication_self','publication_child','publication_extra','failed_detail','missing_publication'])
def test_closed_exact_journals_refuse_forged_local_replay(runner,env,monkeypatch,change):
    task,tasks,candidate,ancestors=source(runner,env,monkeypatch);batch=prepare(runner,task);assert run(runner,batch)['status']=='SUCCEEDED'
    path=folder(runner,batch)/'events.jsonl';events=[json.loads(line) for line in path.read_bytes().splitlines()]
    if change=='seq_bool':events[0]['seq']=False
    elif change=='time':events[0]['time']=1
    elif change=='entry_hash':events[2]['detail']['entry_sha256']='0'*64
    elif change=='start_index':events[2]['detail']['index']=1
    elif change=='publication_index':events[3]['detail']['index']=False
    elif change=='publication_hash':events[3]['detail']['plan_hash']='bad'
    elif change=='publication_self':events[3]['detail']['task_id']=batch['task_id']
    elif change=='publication_child':events[3]['detail']['task_id']=candidate['task_id']
    elif change=='publication_extra':events[3]['detail']['run']=True
    elif change=='failed_detail':events[3]['state']='FAILED';events=events[:4]
    else:events.pop(3);events[-1]['seq']=3
    path.write_bytes(b''.join(encoded(e)+b'\n' for e in events))
    with pytest.raises(TaskError):run(runner,batch)


@pytest.mark.parametrize('change',['profile','entries','duplicate','policy','source','project','cycle'])
def test_forged_restart_plans_refuse_before_publication(runner,env,monkeypatch,change):
    task,*_=source(runner,env,monkeypatch);batch=prepare(runner,task)
    def mutate(p):
        if change=='profile':p['profile']['child_actions']=1
        elif change=='entries':p['entries']=[]
        elif change=='duplicate':p['entries']*=2
        elif change=='policy':p['entries'][0]['preview']['schema']='freya.sequence-task.v6'
        elif change=='source':p['entries'][0]['source']['plan_hash']='0'*64
        elif change=='project':p['entries'][0]['preview']['project']='Other'
        else:p['task_id']=task['task_id']
    batch['plan_hash']=rewrite(runner,batch,mutate)
    with pytest.raises(TaskError):run(runner,batch)
    assert not (folder(runner,task)/'continuation.json').exists()


def test_byte_budget_is_checked_before_new_workspace_or_source_claim(runner,env,monkeypatch):
    task,*_=source(runner,env,monkeypatch);before=set(runner.brief.workspace.root.iterdir())
    monkeypatch.setattr('freya.restart_coordination.MAX_PLAN_BYTES',1)
    with pytest.raises(TaskError,match='BYTE_BUDGET'):prepare(runner,task)
    assert before==set(runner.brief.workspace.root.iterdir())
    assert not (folder(runner,task)/'continuation.json').exists()


def test_completed_replay_is_local_and_reconciliation_is_read_only(runner,env,monkeypatch):
    task,tasks,candidate,ancestors=source(runner,env,monkeypatch,'v11',index=1);batch=prepare(runner,task)
    before=frozen(runner,[batch,task,*ancestors]);inspection=runner.reconcile(batch['task_id'])
    assert inspection['next_step']=='PREPARED_NOT_STARTED' and inspection['source_freshness']=='NOT_CHECKED'
    assert inspection['lineage_validation']=='NOT_CHECKED' and before==frozen(runner,[batch,task,*ancestors])
    assert run(runner,batch)['status']=='SUCCEEDED';before=frozen(runner,[batch])
    for t in [task,*ancestors]:
        directory=folder(runner,t);directory.rename(directory.with_name('hidden-'+directory.name))
    assert run(runner,batch)['replayed']
    assert runner.reconcile(batch['task_id'])['next_step']=='HISTORICAL_PREVIEWS_NOT_REVERIFIED'
    with pytest.raises((TaskError,OSError)):runner.verify(batch['task_id'])
    assert before==frozen(runner,[batch])
    with pytest.raises(TaskError,match='NO_RECOVERABLE_ARTIFACT'):runner.recover(batch['task_id'],batch['plan_hash'])


@pytest.mark.parametrize('state',['prepared','succeeded','failed','uncertain','missing_cancel'])
def test_unsafe_or_unstopped_sources_cannot_be_queued(runner,env,monkeypatch,state):
    task,tasks,candidate,ancestors=new_anchor(runner,env,monkeypatch,index=1)
    if state=='succeeded':assert run(runner,task)['status']=='SUCCEEDED'
    elif state=='failed':
        def fail(*args):raise TaskError('FIXTURE_FAILURE')
        with monkeypatch.context() as patch:
            patch.setattr('freya.terminal.execute',fail);assert run(runner,task)['status']=='FAILED'
    elif state=='uncertain':
        def unknown(*args):raise RuntimeError('uncertain')
        with monkeypatch.context() as patch:
            patch.setattr(runner.check,'_run_locked',unknown);assert run(runner,task)['status']=='RECOVERY_REQUIRED'
    elif state=='missing_cancel':stop(runner,task,monkeypatch);(folder(runner,task)/'cancel.json').unlink()
    before=set(runner.brief.workspace.root.iterdir())
    with pytest.raises(TaskError):prepare(runner,task)
    assert before==set(runner.brief.workspace.root.iterdir())


def test_service_prefix_gets_are_bounded_and_completed_replay_has_none(runner,env,monkeypatch,wire):
    path=env[0]/'Projects/UsageOS/repair.json';path.write_text('{bad:}')
    tasks=[child(runner,'github-check'),runner.prepare_check('UsageOS',['Projects/UsageOS/repair.json']),child(runner,'brief')]
    root=runner.prepare_sequence('UsageOS','Keep exact service prefix.',[bind(t) for t in tasks]);assert run(runner,root)['status']=='FAILED'
    path.write_text('{}');candidate=runner.prepare_check('UsageOS',['Projects/UsageOS/repair.json'])
    task=runner.prepare_replacement(root['task_id'],root['plan_hash'],runner.inspect(root['task_id'])['journal_hash'],bind(candidate),repeatable=True)
    stop(runner,task,monkeypatch);calls=len(wire[0]);batch=prepare(runner,task);assert len(wire[0])==calls+1
    calls=len(wire[0]);assert run(runner,batch)['status']=='SUCCEEDED' and len(wire[0])==calls+1
    calls=len(wire[0]);assert run(runner,batch)['replayed'] and len(wire[0])==calls
    assert len(runner.verify(batch['task_id'])['verification'])==1 and len(wire[0])==calls+1
    assert runner.inspect(candidate['task_id'])['status']=='PREPARED'


@pytest.mark.parametrize('kind',['v8','v10'])
@pytest.mark.parametrize('claimed',[False,True])
def test_newly_completed_admitted_child_cannot_silently_change_inspected_preview(runner,env,monkeypatch,kind,claimed):
    from freya.task_sequences import _record_sequence, _step
    if kind=='v8':task,tasks,candidate,ancestors=old_anchor(runner,env,'v8-one',index=0)
    else:task,tasks,candidate,ancestors=new_anchor(runner,env,monkeypatch,index=0)
    with runner.brief.workspace.task(task['task_id']) as handle:
        events=runner.sequence._load(handle,task['task_id'])[2]
        _record_sequence(handle,events,task['plan_hash'],'STARTED')
        _record_sequence(handle,events,task['plan_hash'],'STEP_STARTED',**_step(0,task['plan']['children'][0]))
    assert run(runner,task)['status']=='RECOVERY_REQUIRED'
    batch=prepare(runner,task);assert not batch['plan']['entries'][0]['preview']['continuation']['prefix']
    assert run(runner,candidate)['status']=='SUCCEEDED'
    external=(new_continue if kind=='v10' else old_continue)(runner,task) if claimed else None
    result=run(runner,batch);assert result['status']=='FAILED' and not result['publications']
    if claimed:
        assert runner.inspect(task['task_id'])['continuation_successor']['task_id']==external['task_id']
        assert runner.inspect(external['task_id'])['status']=='PREPARED'
    else:assert not (folder(runner,task)/'continuation.json').exists()
