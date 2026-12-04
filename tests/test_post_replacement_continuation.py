"""Continuation keeps the shared allowance and the entire two-failure history."""
import json
import pytest
from freya.task_tools import TaskError, TaskHandle, encoded
from test_child_replacement import runner, env, wire, files
from test_continued_replacement import failed_continuation, prepare as replace
from test_replacement_continuation import stop, history
from test_task_sequences import child, bind, run, folder, rewrite, settings


def prepare(runner, source):
    return runner.prepare_continuation(source['task_id'],source['plan_hash'],
        runner.inspect(source['task_id'])['journal_hash'],continued_replacement=True)


def anchor(runner,env,monkeypatch,**options):
    source,candidate,tasks,old,ancestors=failed_continuation(runner,env,monkeypatch,**options)
    result=replace(runner,source,candidate)
    return result,tasks,candidate,[source,old,*ancestors]


@pytest.mark.parametrize('legacy',[False,True])
@pytest.mark.parametrize('index',range(3))
@pytest.mark.parametrize('stops',range(3))
def test_v10_to_v11_keeps_full_history_and_only_exact_suffix(runner,env,monkeypatch,legacy,index,stops):
    source,tasks,candidate,ancestors=anchor(runner,env,monkeypatch,legacy=legacy,index=index,stops=stops)
    stop(runner,source,monkeypatch);before=history(runner,[source,*ancestors,*tasks[:index+1]])
    resumed=prepare(runner,source);receipt=resumed['plan']['continuation']
    assert resumed['plan']['schema']=='freya.sequence-task.v11'
    assert receipt['prior_sources']==source['plan']['replacement']['continuation_sources']
    assert len(receipt['prior_sources'])==stops+1 and len(receipt['sources'])==1
    assert resumed['plan']['children']==source['plan']['children']
    assert resumed['plan']['goal']==source['plan']['goal']
    assert prepare(runner,source)['task_id']==resumed['task_id']
    assert runner.inspect(source['task_id'])['continuation_successor']['task_id']==resumed['task_id']
    assert run(runner,resumed)['status']=='SUCCEEDED'
    assert len(runner.verify(resumed['task_id'])['verification'])==3
    assert run(runner,resumed)['replayed'] and prepare(runner,source)['status']=='SUCCEEDED'
    assert before==history(runner,[source,*ancestors,*tasks[:index+1]])


@pytest.mark.parametrize('stops',range(4))
def test_safe_sources_share_one_four_source_allowance_across_v10(runner,env,monkeypatch,stops):
    source,tasks,candidate,ancestors=anchor(runner,env,monkeypatch,stops=stops)
    prior=stops+1
    for n in range(4-prior):
        stop(runner,source,monkeypatch)
        result=prepare(runner,source)
        assert len(result['plan']['continuation']['sources'])==n+1
        assert len(result['plan']['continuation']['prior_sources'])==prior
        source=result
    stop(runner,source,monkeypatch)
    before=set(runner.brief.workspace.root.iterdir())
    assert runner.reconcile(source['task_id'])['post_replacement_continuation']=='DEPTH_LIMIT_REACHED'
    with pytest.raises(TaskError,match='DEPTH_LIMIT'):prepare(runner,source)
    assert before==set(runner.brief.workspace.root.iterdir())


@pytest.mark.parametrize('index,count',[(0,0),(0,1),(0,2),(1,0),(1,1),(2,0)])
def test_v10_admitted_success_grows_verified_prefix(runner,env,monkeypatch,index,count):
    source,tasks,candidate,ancestors=anchor(runner,env,monkeypatch,index=index)
    stop(runner,source,monkeypatch,count);resumed=prepare(runner,source)
    assert len(resumed['plan']['continuation']['prefix'])==index+count
    assert resumed['plan']['children']==source['plan']['children'][count:]
    assert run(runner,resumed)['status']=='SUCCEEDED'
    assert len(runner.verify(resumed['task_id'])['verification'])==3


@pytest.mark.parametrize('modeled,cancellable',[(False,False),(True,False),(False,True),(True,True)])
def test_original_selected_intent_survives_all_schema_paths(runner,env,monkeypatch,modeled,cancellable):
    source,tasks,candidate,ancestors=anchor(runner,env,monkeypatch,selected=True,modeled=modeled,cancellable=cancellable)
    stop(runner,source,monkeypatch);resumed=prepare(runner,source)
    assert run(runner,resumed)['status']=='SUCCEEDED'
    assert len(runner.verify(resumed['task_id'])['verification'])==3


@pytest.mark.parametrize('admitted,completed',[(False,False),(True,False),(True,True)])
def test_interrupted_admission_skips_only_exact_fresh_success(runner,env,monkeypatch,admitted,completed):
    from freya.task_sequences import _record_sequence, _step
    source,tasks,candidate,ancestors=anchor(runner,env,monkeypatch)
    with runner.brief.workspace.task(source['task_id']) as handle:
        events=runner.sequence._load(handle,source['task_id'])[2]
        _record_sequence(handle,events,source['plan_hash'],'STARTED')
        if admitted:_record_sequence(handle,events,source['plan_hash'],'STEP_STARTED',**_step(0,source['plan']['children'][0]))
    if completed:assert run(runner,candidate)['status']=='SUCCEEDED'
    assert run(runner,source)['status']=='RECOVERY_REQUIRED'
    resumed=prepare(runner,source)
    assert len(resumed['plan']['children'])==2-int(completed)
    assert run(runner,resumed)['status']=='SUCCEEDED'
    assert len(runner.verify(resumed['task_id'])['verification'])==3


@pytest.mark.parametrize('change',['failed_report','failed_child_journal','root_journal','v7_v8_journal','v9_journal','v10_journal',
    'v10_cancel','old_continuation_claim','old_replacement_claim','new_replacement_claim','successor_claim',
    'prefix_artifact','prefix_source','candidate_source','candidate_state','suffix_output','suffix_state'])
def test_any_changed_pinned_history_or_suffix_blocks_before_new_action(runner,env,monkeypatch,change):
    source,tasks,candidate,ancestors=anchor(runner,env,monkeypatch)
    stop(runner,source,monkeypatch);resumed=prepare(runner,source)
    v9,old,root,v8,failed=ancestors
    if change=='failed_report':(folder(runner,failed)/'check.json').write_text('{}')
    elif change.endswith('_journal'):
        task={'failed_child_journal':old,'root_journal':root,'v7_v8_journal':v8,'v9_journal':v9,'v10_journal':source}[change]
        path=folder(runner,task)/'events.jsonl';events=[json.loads(line) for line in path.read_bytes().splitlines()]
        events[-1]['time']='changed';path.write_bytes(b''.join(encoded(e)+b'\n' for e in events))
    elif change=='v10_cancel':(folder(runner,source)/'cancel.json').unlink()
    elif change.endswith('_claim'):
        task,name={'old_continuation_claim':(v8,'continuation.json'),'old_replacement_claim':(root,'replacement.json'),
                   'new_replacement_claim':(v9,'replacement.json'),'successor_claim':(source,'continuation.json')}[change]
        (folder(runner,task)/name).unlink()
    elif change=='prefix_artifact':(folder(runner,tasks[0])/'check.json').write_text('{}')
    elif change=='prefix_source':(env[0]/settings()['paths'][0]).write_text('{"changed":true}')
    elif change=='candidate_source':(env[0]/'Projects/UsageOS/repair.json').write_text('{"changed":true}')
    elif change=='candidate_state':assert run(runner,candidate)['status']=='SUCCEEDED'
    elif change=='suffix_output':
        path=folder(runner,tasks[2])/'check.json';path.write_text('{}');path.chmod(0o600)
    else:assert run(runner,tasks[2])['status']=='SUCCEEDED'
    before=history(runner,[resumed,candidate,tasks[2]])
    if change=='candidate_source':
        assert run(runner,resumed)['status']=='FAILED'
        assert runner.inspect(tasks[2]['task_id'])['status']=='PREPARED'
        assert not (folder(runner,candidate)/'check.json').exists()
    else:
        with pytest.raises(TaskError):run(runner,resumed)
        assert before==history(runner,[resumed,candidate,tasks[2]])


@pytest.mark.parametrize('lease',['root','root_control','first_failed','v8','v8_control','v9','v9_control','second_failed',
    'v10','v10_control','v11','v11_control','prefix','candidate','suffix'])
def test_every_unique_historical_control_and_member_lease_is_required(runner,env,monkeypatch,lease):
    source,tasks,candidate,ancestors=anchor(runner,env,monkeypatch)
    stop(runner,source,monkeypatch);first=prepare(runner,source);stop(runner,first,monkeypatch)
    v9,old,root,v8,failed=ancestors
    task={'root':root,'root_control':root,'first_failed':failed,'v8':v8,'v8_control':v8,'v9':v9,'v9_control':v9,
          'second_failed':old,'v10':source,'v10_control':source,'v11':first,'v11_control':first,'prefix':tasks[0],'candidate':candidate,'suffix':tasks[2]}[lease]
    with runner.brief.workspace.task(task['task_id'],control=lease.endswith('_control')):
        with pytest.raises(TaskError,match='TASK_BUSY'):prepare(runner,first)
    resumed=prepare(runner,first)
    with runner.brief.workspace.task(task['task_id'],control=lease.endswith('_control')):
        with pytest.raises(TaskError,match='TASK_BUSY'):run(runner,resumed)
    assert runner.inspect(resumed['task_id'])['status']=='PREPARED'


@pytest.mark.parametrize('change',['sources','prior_sources','source_hash','prior_hash','goal','prefix','suffix','profile','depth','cycle','cross_cycle'])
def test_forged_v11_receipt_never_runs_child(runner,env,monkeypatch,change):
    source,tasks,candidate,ancestors=anchor(runner,env,monkeypatch)
    stop(runner,source,monkeypatch);resumed=prepare(runner,source)
    def mutate(p):
        r=p['continuation']
        if change in ('sources','prior_sources'):r[change]=[]
        elif change=='source_hash':r['sources'][0]['journal_hash']='0'*64
        elif change=='prior_hash':r['prior_sources'][0]['journal_hash']='0'*64
        elif change=='goal':p['goal']='Other goal.'
        elif change=='prefix':r['prefix'][0]['verification_sha256']='0'*64
        elif change=='suffix':p['children'].pop()
        elif change=='profile':p['profile']['max_source_sequences']=8
        elif change=='depth':r['sources']=r['sources']*4
        elif change=='cycle':r['sources'][0]['task_id']=p['task_id']
        else:r['prior_sources'][0]['task_id']=r['sources'][0]['task_id']
    resumed['plan_hash']=rewrite(runner,resumed,mutate);before=files(runner,candidate)
    with pytest.raises(TaskError):run(runner,resumed)
    assert files(runner,candidate)==before


@pytest.mark.parametrize('after_claim',[False,True])
def test_both_claim_publication_crashes_preserve_single_successor(runner,env,monkeypatch,after_claim):
    source,tasks,candidate,ancestors=anchor(runner,env,monkeypatch)
    stop(runner,source,monkeypatch);known=set(runner.brief.workspace.root.iterdir());original=TaskHandle.create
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
    resumed=prepare(runner,source);assert (resumed['task_id']==orphan['task_id'])==after_claim
    assert run(runner,resumed)['status']=='SUCCEEDED'


@pytest.mark.parametrize('policy',['v5','v6','v7','v8','v9','v10'])
def test_v11_cannot_reset_any_legacy_or_replacement_policy(runner,env,monkeypatch,policy):
    source,tasks,candidate,ancestors=anchor(runner,env,monkeypatch)
    stop(runner,source,monkeypatch);resumed=prepare(runner,source);stop(runner,resumed,monkeypatch)
    snap=runner.inspect(resumed['task_id'])
    with pytest.raises(TaskError):
        if policy in ('v5','v6','v9'):runner.prepare_continuation(resumed['task_id'],resumed['plan_hash'],snap['journal_hash'],repeatable=policy=='v6',replacement_aware=policy=='v9')
        else:runner.prepare_replacement(resumed['task_id'],resumed['plan_hash'],snap['journal_hash'],bind(child(runner,'json-check')),repeatable=policy=='v8',continued=policy=='v10')


@pytest.mark.parametrize('flags',[{'continued_replacement':1},{'continued_replacement':None},
    {'repeatable':True,'continued_replacement':True},{'replacement_aware':True,'continued_replacement':True}])
def test_policy_flags_are_real_booleans_and_exclusive(runner,flags):
    with pytest.raises(TaskError,match='INVALID_CONTINUATION_POLICY'):
        runner.prepare_continuation('bad','0'*64,'0'*64,**flags)


def test_byte_budget_before_parent_creation_or_claim(runner,env,monkeypatch):
    source,tasks,candidate,ancestors=anchor(runner,env,monkeypatch)
    stop(runner,source,monkeypatch);before=set(runner.brief.workspace.root.iterdir())
    monkeypatch.setattr('freya.replacement_continuation.MAX_PLAN_BYTES',1)
    with pytest.raises(TaskError,match='BYTE_BUDGET'):prepare(runner,source)
    assert before==set(runner.brief.workspace.root.iterdir())


def test_completed_replay_uses_local_results_without_any_ancestor(runner,env,monkeypatch):
    source,tasks,candidate,ancestors=anchor(runner,env,monkeypatch)
    stop(runner,source,monkeypatch);resumed=prepare(runner,source);assert run(runner,resumed)['status']=='SUCCEEDED'
    for task in [source,*ancestors]:
        path=folder(runner,task);path.rename(path.with_name('hidden-'+path.name))
    assert run(runner,resumed)['replayed']
    with pytest.raises((TaskError,OSError)):runner.verify(resumed['task_id'])


@pytest.mark.parametrize('change',['missing_cancel','failed','uncertain','completed_changed','prepared','succeeded','unadmitted_success','all_completed'])
def test_only_safe_stops_with_attested_success_and_untouched_work_advertise_preview(runner,env,monkeypatch,change):
    from freya.task_sequences import _record_sequence, _step
    source,tasks,candidate,ancestors=anchor(runner,env,monkeypatch)
    if change=='prepared':pass
    elif change=='succeeded':assert run(runner,source)['status']=='SUCCEEDED'
    elif change in ('failed','uncertain','completed_changed','all_completed'):
        with runner.brief.workspace.task(source['task_id']) as handle:
            events=runner.sequence._load(handle,source['task_id'])[2]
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
                    _record_sequence(handle,events,source['plan_hash'],'STEP_SUCCEEDED',**_step(n,binding))
                _record_sequence(handle,events,source['plan_hash'],'RECOVERY_REQUIRED',code='INTERRUPTED_NO_AUTOMATIC_RESUME')
    else:
        stop(runner,source,monkeypatch)
        if change=='missing_cancel':(folder(runner,source)/'cancel.json').unlink()
        else:assert run(runner,candidate)['status']=='SUCCEEDED'
    before=history(runner,[source,*ancestors,candidate])
    assert runner.reconcile(source['task_id'])['post_replacement_continuation']!='PREVIEW_AVAILABLE_NOT_VERIFIED'
    with pytest.raises(TaskError):prepare(runner,source)
    assert before==history(runner,[source,*ancestors,candidate])


@pytest.mark.parametrize('change',['malformed','target_hash','source_changed','self_cycle','replacement_claim'])
def test_unknown_changed_or_conflicting_successors_are_never_repaired(runner,env,monkeypatch,change):
    source,tasks,candidate,ancestors=anchor(runner,env,monkeypatch)
    stop(runner,source,monkeypatch);resumed=prepare(runner,source)
    path=folder(runner,source)/'continuation.json';claim=json.loads(path.read_bytes())
    if change=='malformed':path.write_text('{')
    elif change=='replacement_claim':
        with runner.brief.workspace.task(source['task_id'],control=True) as control:
            control.create('replacement.json',encoded(runner.sequence.replacement.expected_claim(claim['source'],source['plan']['children'][0],resumed['task_id'],resumed['plan_hash'])))
    else:
        if change=='target_hash':claim['plan_hash']='0'*64
        elif change=='source_changed':claim['source']['journal_hash']='0'*64
        else:claim['task_id']=source['task_id']
        path.write_bytes(encoded(claim))
    before=path.read_bytes()
    with pytest.raises(TaskError):prepare(runner,source)
    with pytest.raises(TaskError):run(runner,resumed)
    assert path.read_bytes()==before


def test_all_leases_stay_held_during_publication_and_action(runner,env,monkeypatch):
    source,tasks,candidate,ancestors=anchor(runner,env,monkeypatch)
    stop(runner,source,monkeypatch)
    def held():
        for task in [source,*ancestors,*tasks,candidate]:
            with pytest.raises(TaskError,match='TASK_BUSY'):
                with runner.brief.workspace.task(task['task_id']):pass
        for task in [source,ancestors[0],ancestors[2],ancestors[3]]:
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
    monkeypatch.setattr(runner.check,'_run_locked',action);assert run(runner,resumed)['status']=='SUCCEEDED'


@pytest.mark.parametrize('when',['before','after_candidate'])
def test_new_task_cancellation_stops_later_admissions(runner,env,monkeypatch,when):
    source,tasks,candidate,ancestors=anchor(runner,env,monkeypatch)
    stop(runner,source,monkeypatch);resumed=prepare(runner,source)
    if when=='before':runner.cancel(resumed['task_id'],resumed['plan_hash'])
    original=runner.check._run_locked
    def action(handle,task_id,digest):
        result=original(handle,task_id,digest)
        if task_id==candidate['task_id']:runner.cancel(resumed['task_id'],resumed['plan_hash'])
        return result
    with monkeypatch.context() as patch:
        patch.setattr(runner.check,'_run_locked',action);assert run(runner,resumed)['status']=='CANCELLED'
    assert runner.inspect(tasks[2]['task_id'])['status']=='PREPARED'
    assert runner.reconcile(resumed['task_id'])['post_replacement_continuation']=='PREVIEW_AVAILABLE_NOT_VERIFIED'
    next_task=prepare(runner,resumed);assert run(runner,next_task)['status']=='SUCCEEDED'


def test_v11_failure_stops_suffix_and_returns_same_failed_successor(runner,env,monkeypatch):
    source,tasks,candidate,ancestors=anchor(runner,env,monkeypatch)
    stop(runner,source,monkeypatch);resumed=prepare(runner,source)
    def fail(*args):raise TaskError('FIXTURE_PREWRITE_FAILURE')
    with monkeypatch.context() as patch:
        patch.setattr('freya.terminal.execute',fail);assert run(runner,resumed)['status']=='FAILED'
    assert runner.inspect(tasks[2]['task_id'])['status']=='PREPARED'
    assert prepare(runner,source)['task_id']==resumed['task_id'] and prepare(runner,source)['status']=='FAILED'
    with pytest.raises(TaskError,match='SOURCE_NOT_SAFELY_STOPPED'):prepare(runner,resumed)


def test_service_prefix_is_verified_once_and_replay_makes_no_gets(runner,env,monkeypatch,wire):
    from test_replacement_continuation import prepare as v9
    path=env[0]/'Projects/UsageOS/repair.json';path.write_text('{bad:}')
    tasks=[child(runner,'github-check'),runner.prepare_check('UsageOS',['Projects/UsageOS/repair.json']),child(runner,'brief')]
    root=runner.prepare_sequence('UsageOS','Keep the exact mixed work.',[bind(t) for t in tasks]);assert run(runner,root)['status']=='FAILED'
    old=runner.prepare_check('UsageOS',['Projects/UsageOS/repair.json'])
    first=runner.prepare_replacement(root['task_id'],root['plan_hash'],runner.inspect(root['task_id'])['journal_hash'],bind(old),repeatable=True)
    stop(runner,first,monkeypatch);failed=v9(runner,first);assert run(runner,failed)['status']=='FAILED'
    path.write_text('{}');candidate=runner.prepare_check('UsageOS',['Projects/UsageOS/repair.json']);source=replace(runner,failed,candidate)
    stop(runner,source,monkeypatch);calls=len(wire[0]);resumed=prepare(runner,source);assert len(wire[0])==calls+1
    calls=len(wire[0]);assert run(runner,resumed)['status']=='SUCCEEDED' and len(wire[0])==calls+1
    calls=len(wire[0]);assert run(runner,resumed)['replayed'] and len(wire[0])==calls
    assert len(runner.verify(resumed['task_id'])['verification'])==3 and len(wire[0])==calls+1


@pytest.mark.parametrize('recovered',[False,True])
def test_brief_candidate_after_failed_or_confirmed_recovered_attempt(runner,env,monkeypatch,recovered):
    from test_replacement_continuation import prepare as v9
    tasks=[child(runner,'brief'),child(runner,'json-check')]
    root=runner.prepare_sequence('UsageOS','Keep the original brief request.',[bind(t) for t in tasks])
    def fail(*args):raise TaskError('FIXTURE_PREWRITE_FAILURE')
    with monkeypatch.context() as patch:
        patch.setattr('freya.tasks.verify_evidence',fail);assert run(runner,root)['status']=='FAILED'
    old=child(runner,'brief');first=runner.prepare_replacement(root['task_id'],root['plan_hash'],runner.inspect(root['task_id'])['journal_hash'],bind(old),repeatable=True)
    stop(runner,first,monkeypatch);failed=v9(runner,first)
    if recovered:
        original=TaskHandle.append_event
        def append(handle,event):
            if event['plan_hash']==old['plan_hash'] and event['state']=='SUCCEEDED':raise KeyboardInterrupt()
            return original(handle,event)
        with monkeypatch.context() as patch:
            patch.setattr(TaskHandle,'append_event',append)
            with pytest.raises(KeyboardInterrupt):run(runner,failed)
        assert run(runner,failed)['status']=='RECOVERY_REQUIRED'
        assert runner.recover(old['task_id'],old['plan_hash'])['status']=='ROLLED_BACK'
    else:
        with monkeypatch.context() as patch:
            patch.setattr('freya.tasks.verify_evidence',fail);assert run(runner,failed)['status']=='FAILED'
    source=replace(runner,failed,child(runner,'brief'));stop(runner,source,monkeypatch,1)
    resumed=prepare(runner,source);assert len(resumed['plan']['continuation']['prefix'])==1
    assert run(runner,resumed)['status']=='SUCCEEDED' and len(runner.verify(resumed['task_id'])['verification'])==2


@pytest.mark.parametrize('legacy,which',[(True,'original'),(True,'replacement'),(False,'replacement'),(False,'failed_v9')])
def test_new_policy_requires_v10_or_v11_sources(runner,env,monkeypatch,legacy,which):
    source,tasks,candidate,ancestors=anchor(runner,env,monkeypatch,legacy=legacy)
    task={'original':ancestors[2],'replacement':ancestors[3],'failed_v9':ancestors[0]}[which]
    with pytest.raises(TaskError,match='SOURCE_REQUIRED'):prepare(runner,task)
