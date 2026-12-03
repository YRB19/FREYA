"""Flat bounded lineage preserves every failed attempt and completed position."""
import json
import pytest
from freya.task_tools import TaskError, TaskHandle, encoded
from test_child_replacement import runner, env, wire, failed, files
from test_task_sequences import bind, child, run, folder, rewrite, settings


def prepare(runner, source, candidate, *, repeatable=True):
    return runner.prepare_replacement(source['task_id'], source['plan_hash'],
        runner.inspect(source['task_id'])['journal_hash'], bind(candidate), repeatable=repeatable)


def chain(runner, env, *, legacy=False, index=1, selected=False, modeled=False, cancellable=False):
    root, tasks, first_candidate = failed(runner, env, index, selected=selected, modeled=modeled, cancellable=cancellable, fix=False)
    first = prepare(runner, root, first_candidate, repeatable=not legacy)
    assert run(runner, first)['status'] == 'FAILED'
    (env[0]/'Projects/UsageOS/repair.json').write_text('{}')
    if selected:
        final_candidate = runner.prepare_goal('UsageOS', 'Check these exact inputs.', ['brief','json-check'],
            **settings(paths=['Projects/UsageOS/repair.json']), select='json-check')
    else:
        final_candidate = runner.prepare_check('UsageOS',['Projects/UsageOS/repair.json'])
    return root, tasks, first_candidate, first, final_candidate


@pytest.mark.parametrize('legacy',[False,True])
@pytest.mark.parametrize('index',range(3))
@pytest.mark.parametrize('modeled,cancellable',[(False,False),(True,False),(False,True),(True,True)])
def test_two_hops_from_all_original_schemas_preserve_history_and_execute_only_new_work(runner,env,legacy,index,modeled,cancellable):
    root,tasks,old,first,candidate=chain(runner,env,legacy=legacy,index=index,modeled=modeled,cancellable=cancellable)
    historical=[root,*tasks[:index+1],old,first]
    before=[files(runner,t) for t in historical]
    final=prepare(runner,first,candidate)
    assert final['plan']['schema']=='freya.sequence-task.v8'
    receipt=final['plan']['replacement']
    assert len(receipt['sources'])==2 and len(receipt['prefix'])==index
    assert [s['source']['task_id'] for s in receipt['sources']]==[root['task_id'],first['task_id']]
    assert final['plan']['goal']==root['plan']['goal']
    assert [c['task_id'] for c in final['plan']['children']]==[candidate['task_id'],*[t['task_id'] for t in tasks[index+1:]]]
    assert prepare(runner,first,candidate)['task_id']==final['task_id']
    assert run(runner,final)['status']=='SUCCEEDED'
    assert len(runner.verify(final['task_id'])['verification'])==3
    assert run(runner,final)['replayed']
    assert prepare(runner,first,candidate)['status']=='SUCCEEDED'
    assert before==[files(runner,t) for t in historical]
    assert runner.inspect(first['task_id'])['replacement_successor']['task_id']==final['task_id']


@pytest.mark.parametrize('legacy',[False,True])
def test_selected_intent_survives_both_hops(runner,env,legacy):
    root,tasks,old,first,candidate=chain(runner,env,legacy=legacy,selected=True)
    final=prepare(runner,first,candidate)
    assert run(runner,final)['status']=='SUCCEEDED'
    assert len(runner.verify(final['task_id'])['verification'])==3


@pytest.mark.parametrize('legacy',[False,True])
def test_later_failure_grows_prefix_and_preserves_previous_success(runner,env,legacy):
    a=env[0]/'Projects/UsageOS/a.json';b=env[0]/'Projects/UsageOS/b.json'
    a.write_text('{bad:}');b.write_text('{bad:}')
    tasks=[runner.prepare_check('UsageOS',[f'Projects/UsageOS/{name}.json']) for name in ['a','b']]+[child(runner,'brief')]
    root=runner.prepare_sequence('UsageOS','Finish all exact inputs.',[bind(t) for t in tasks])
    assert run(runner,root)['status']=='FAILED'
    a.write_text('{}');candidate=runner.prepare_check('UsageOS',['Projects/UsageOS/a.json'])
    first=prepare(runner,root,candidate,repeatable=not legacy)
    assert run(runner,first)['status']=='FAILED'
    assert runner.inspect(candidate['task_id'])['status']=='SUCCEEDED'
    prior=files(runner,candidate)
    b.write_text('{}');replacement=runner.prepare_check('UsageOS',['Projects/UsageOS/b.json'])
    final=prepare(runner,first,replacement)
    assert [p['child']['task_id'] for p in final['plan']['replacement']['prefix']]==[candidate['task_id']]
    assert run(runner,final)['status']=='SUCCEEDED'
    assert len(runner.verify(final['task_id'])['verification'])==3
    assert files(runner,candidate)==prior


@pytest.mark.parametrize('legacy',[False,True])
def test_two_is_total_limit_even_when_prior_hop_is_v7(runner,env,legacy):
    root,tasks,old,first,candidate=chain(runner,env,legacy=legacy)
    # Prepare the second attempt against invalid bytes so it also fails.
    (env[0]/'Projects/UsageOS/repair.json').write_text('{bad:}')
    candidate=runner.prepare_check('UsageOS',['Projects/UsageOS/repair.json'])
    final=prepare(runner,first,candidate)
    assert run(runner,final)['status']=='FAILED'
    other=runner.prepare_check('UsageOS',['Projects/UsageOS/repair.json'])
    before=set(runner.brief.workspace.root.iterdir())
    with pytest.raises(TaskError,match='LIMIT_REACHED'):prepare(runner,final,other)
    assert before==set(runner.brief.workspace.root.iterdir())
    assert runner.reconcile(final['task_id'])['next_step']=='REPLACEMENT_REVIEW_REQUIRED'


@pytest.mark.parametrize('change',['root_journal','root_cancel','first_journal','old_report','first_report','root_claim','first_claim','missing_root_claim','prefix_artifact','candidate_source','suffix_state','suffix_output'])
def test_changed_ancestor_receipts_and_inputs_block_run_before_any_new_action(runner,env,change):
    root,tasks,old,first,candidate=chain(runner,env,cancellable=True)
    final=prepare(runner,first,candidate)
    if change in ('root_journal','first_journal'):
        path=folder(runner,root if change=='root_journal' else first)/'events.jsonl'
        events=[json.loads(line) for line in path.read_bytes().splitlines()];events[-1]['time']='changed'
        path.write_bytes(b''.join(encoded(e)+b'\n' for e in events))
    elif change=='root_cancel':runner.cancel(root['task_id'],root['plan_hash'])
    elif change in ('old_report','first_report','prefix_artifact'):
        task={'old_report':tasks[1],'first_report':old,'prefix_artifact':tasks[0]}[change]
        (folder(runner,task)/'check.json').write_text('{}')
    elif change in ('root_claim','first_claim'):
        path=folder(runner,root if change=='root_claim' else first)/'replacement.json'
        claim=json.loads(path.read_bytes());claim['plan_hash']='0'*64;path.write_bytes(encoded(claim))
    elif change=='missing_root_claim':(folder(runner,root)/'replacement.json').unlink()
    elif change=='candidate_source':(env[0]/'Projects/UsageOS/repair.json').write_text('{"new":true}')
    elif change=='suffix_state':run(runner,tasks[2])
    else:
        path=folder(runner,tasks[2])/'check.json';path.write_text('{}');path.chmod(0o600)
    before=[files(runner,t) for t in [final,candidate,tasks[2]]]
    with pytest.raises(TaskError):run(runner,final)
    assert before==[files(runner,t) for t in [final,candidate,tasks[2]]]


@pytest.mark.parametrize('which',['root','root_control','first','first_control','root_failed','first_failed','prefix','suffix','candidate'])
def test_all_unique_ancestor_and_child_leases_are_required(runner,env,which):
    root,tasks,old,first,candidate=chain(runner,env)
    task={'root':root,'root_control':root,'first':first,'first_control':first,'root_failed':tasks[1],
          'first_failed':old,'prefix':tasks[0],'suffix':tasks[2],'candidate':candidate}[which]
    with runner.brief.workspace.task(task['task_id'],control=which.endswith('_control')):
        with pytest.raises(TaskError,match='TASK_BUSY'):prepare(runner,first,candidate)
    final=prepare(runner,first,candidate)
    with runner.brief.workspace.task(task['task_id'],control=which.endswith('_control')):
        with pytest.raises(TaskError,match='TASK_BUSY'):run(runner,final)
    assert runner.inspect(final['task_id'])['status']=='PREPARED'


@pytest.mark.parametrize('change',['source_order','source_hash','failed_hash','prefix_hash','goal','suffix','profile','depth','source_cycle'])
def test_forged_flat_receipts_and_scope_fail_closed(runner,env,change):
    root,tasks,old,first,candidate=chain(runner,env)
    final=prepare(runner,first,candidate)
    def mutate(p):
        receipt=p['replacement']
        if change=='source_order':receipt['sources'].reverse()
        elif change=='source_hash':receipt['sources'][0]['source']['plan_hash']='0'*64
        elif change=='failed_hash':receipt['sources'][0]['failed']['journal_hash']='0'*64
        elif change=='prefix_hash':receipt['prefix'][0]['verification_sha256']='0'*64
        elif change=='goal':p['goal']='Changed goal'
        elif change=='suffix':p['children'].pop()
        elif change=='profile':p['profile']['max_replacements']=9
        elif change=='depth':receipt['sources'].append(receipt['sources'][0])
        else:receipt['sources'][1]['source']['task_id']=receipt['sources'][0]['source']['task_id']
    final['plan_hash']=rewrite(runner,final,mutate)
    before=files(runner,candidate)
    with pytest.raises(TaskError):run(runner,final)
    assert files(runner,candidate)==before


@pytest.mark.parametrize('after_claim',[False,True])
def test_publication_crashes_keep_orphan_inert_or_return_same_successor(runner,env,monkeypatch,after_claim):
    root,tasks,old,first,candidate=chain(runner,env)
    known=set(runner.brief.workspace.root.iterdir())
    original=TaskHandle.create
    def create(handle,name,data):
        if name=='replacement.json' and not after_claim:raise OSError('before publication')
        result=original(handle,name,data)
        if name=='replacement.json':raise OSError('after publication')
        return result
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle,'create',create)
        with pytest.raises(OSError):prepare(runner,first,candidate)
    created=next(iter(set(runner.brief.workspace.root.iterdir())-known))
    orphan=runner.inspect(created.name)
    if not after_claim:
        with pytest.raises(TaskError,match='CLAIM_CHANGED'):run(runner,orphan)
    final=prepare(runner,first,candidate)
    assert (final['task_id']==orphan['task_id'])==after_claim
    if not after_claim:
        with pytest.raises(TaskError,match='CLAIM_CHANGED'):run(runner,orphan)
    assert run(runner,final)['status']=='SUCCEEDED'


@pytest.mark.parametrize('when',['before','after_candidate'])
def test_new_parent_cancellation_does_not_change_ancestors(runner,env,monkeypatch,when):
    root,tasks,old,first,candidate=chain(runner,env)
    final=prepare(runner,first,candidate)
    before=[files(runner,t) for t in [root,first,old]]
    if when=='before':runner.cancel(final['task_id'],final['plan_hash'])
    original=runner.check._run_locked
    def action(handle,task_id,digest):
        result=original(handle,task_id,digest)
        if task_id==candidate['task_id']:runner.cancel(final['task_id'],final['plan_hash'])
        return result
    with monkeypatch.context() as patch:
        patch.setattr(runner.check,'_run_locked',action)
        assert run(runner,final)['status']=='CANCELLED'
    assert runner.inspect(tasks[2]['task_id'])['status']=='PREPARED'
    assert runner.reconcile(final['task_id'])['next_step']=='REPLACEMENT_REVIEW_REQUIRED'
    assert before==[files(runner,t) for t in [root,first,old]]
    for repeatable in [False,True]:
        with pytest.raises(TaskError):runner.prepare_continuation(final['task_id'],final['plan_hash'],runner.inspect(final['task_id'])['journal_hash'],repeatable=repeatable)


def test_success_replay_requires_no_ancestor_availability(runner,env):
    root,tasks,old,first,candidate=chain(runner,env)
    final=prepare(runner,first,candidate)
    assert run(runner,final)['status']=='SUCCEEDED'
    for task in [root,first,old,tasks[1]]:
        directory=folder(runner,task);directory.rename(directory.with_name('hidden-'+directory.name))
    assert run(runner,final)['status']=='SUCCEEDED'
    with pytest.raises((TaskError,OSError)):runner.verify(final['task_id'])


def test_one_successor_and_policy_switch_cannot_replace_claim(runner,env):
    root,tasks,old,first,candidate=chain(runner,env,legacy=True)
    with pytest.raises(TaskError,match='POLICY_MISMATCH'):prepare(runner,root,old)
    final=prepare(runner,first,candidate)
    other=runner.prepare_check('UsageOS',['Projects/UsageOS/repair.json'])
    with pytest.raises(TaskError,match='ALREADY_CLAIMED'):prepare(runner,first,other)
    with pytest.raises(TaskError,match='ORIGINAL_SEQUENCE'):prepare(runner,first,candidate,repeatable=False)
    assert run(runner,final)['status']=='SUCCEEDED'


def test_byte_budget_checked_before_workspace_creation(runner,env,monkeypatch):
    root,tasks,old,first,candidate=chain(runner,env)
    before=set(runner.brief.workspace.root.iterdir())
    monkeypatch.setattr('freya.repeated_replacement.MAX_PLAN_BYTES',1)
    with pytest.raises(TaskError,match='BYTE_BUDGET'):prepare(runner,first,candidate)
    assert before==set(runner.brief.workspace.root.iterdir())
    assert not (folder(runner,first)/'replacement.json').exists()


def test_later_brief_failure_can_follow_json_replacement(runner,env,monkeypatch):
    path=env[0]/'Projects/UsageOS/repair.json';path.write_text('{bad:}')
    tasks=[runner.prepare_check('UsageOS',['Projects/UsageOS/repair.json']),child(runner,'brief'),child(runner,'json-check')]
    root=runner.prepare_sequence('UsageOS','Complete fixed mixed work.',[bind(t) for t in tasks])
    assert run(runner,root)['status']=='FAILED'
    path.write_text('{}');replacement=runner.prepare_check('UsageOS',['Projects/UsageOS/repair.json'])
    first=prepare(runner,root,replacement)
    def fail(*args):raise TaskError('FIXTURE_PREWRITE_FAILURE')
    with monkeypatch.context() as patch:
        patch.setattr('freya.tasks.verify_evidence',fail)
        assert run(runner,first)['status']=='FAILED'
    final=prepare(runner,first,child(runner,'brief'))
    assert len(final['plan']['replacement']['prefix'])==1
    assert run(runner,final)['status']=='SUCCEEDED'
    assert len(runner.verify(final['task_id'])['verification'])==3


@pytest.mark.parametrize('kind',['brief','json-check'])
def test_second_interrupted_attempt_requires_confirmed_child_recovery(runner,env,monkeypatch,kind):
    tasks=[child(runner,kind),child(runner,'json-check')]
    root=runner.prepare_sequence('UsageOS','Complete original work.',[bind(t) for t in tasks])
    def fail(*args):raise TaskError('FIXTURE_PREWRITE_FAILURE')
    with monkeypatch.context() as patch:
        patch.setattr('freya.tasks.verify_evidence' if kind=='brief' else 'freya.terminal.execute',fail)
        assert run(runner,root)['status']=='FAILED'
    old=child(runner,kind);first=prepare(runner,root,old)
    original=TaskHandle.append_event
    def append(handle,event):
        if event['plan_hash']==old['plan_hash'] and event['state']=='SUCCEEDED':raise KeyboardInterrupt()
        return original(handle,event)
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle,'append_event',append)
        with pytest.raises(KeyboardInterrupt):run(runner,first)
    assert run(runner,first)['status']=='RECOVERY_REQUIRED'
    candidate=child(runner,kind)
    with pytest.raises(TaskError,match='FAILED_OR_RECOVERED'):prepare(runner,first,candidate)
    assert runner.recover(old['task_id'],old['plan_hash'])['status']=='ROLLED_BACK'
    final=prepare(runner,first,candidate)
    assert run(runner,final)['status']=='SUCCEEDED'
    assert final['plan']['replacement']['sources'][-1]['failed']['state']=='ROLLED_BACK'


def test_successful_replacement_never_becomes_failed_work_after_recovery(runner,env):
    root,tasks,old,first,candidate=chain(runner,env)
    from freya.terminal_tasks import _record_check
    path=folder(runner,old)/'events.jsonl';events=[json.loads(line) for line in path.read_bytes().splitlines()]
    events[-1]['state']='SUCCEEDED';path.write_bytes(b''.join(encoded(e)+b'\n' for e in events))
    with runner.brief.workspace.task(old['task_id']) as handle:_record_check(handle,events,old['plan_hash'],'RECOVERY_REQUIRED',code='fixture')
    runner.recover(old['task_id'],old['plan_hash'])
    with pytest.raises(TaskError,match='FAILED_OR_RECOVERED'):prepare(runner,first,candidate)


@pytest.mark.parametrize('repeatable',[0,1,None,'yes'])
def test_policy_requires_real_boolean(runner,repeatable):
    with pytest.raises(TaskError,match='INVALID_REPLACEMENT_POLICY'):
        runner.prepare_replacement('invalid','0'*64,'0'*64,{},repeatable=repeatable)


def test_prefix_service_is_verified_once_and_completed_replay_has_no_network(runner,env,wire):
    path=env[0]/'Projects/UsageOS/repair.json';path.write_text('{bad:}')
    tasks=[child(runner,'github-check'),runner.prepare_check('UsageOS',['Projects/UsageOS/repair.json']),child(runner,'brief')]
    root=runner.prepare_sequence('UsageOS','Finish fixed service and local work.',[bind(t) for t in tasks])
    assert run(runner,root)['status']=='FAILED'
    first=prepare(runner,root,runner.prepare_check('UsageOS',['Projects/UsageOS/repair.json']))
    assert run(runner,first)['status']=='FAILED'
    path.write_text('{}');candidate=runner.prepare_check('UsageOS',['Projects/UsageOS/repair.json'])
    count=len(wire[0]);final=prepare(runner,first,candidate);assert len(wire[0])==count+1
    count=len(wire[0]);assert run(runner,final)['status']=='SUCCEEDED' and len(wire[0])==count+1
    count=len(wire[0]);assert run(runner,final)['replayed'] and len(wire[0])==count
    assert len(runner.verify(final['task_id'])['verification'])==3 and len(wire[0])==count+1


def test_all_ancestor_leases_stay_held_through_publication_and_action(runner,env,monkeypatch):
    root,tasks,old,first,candidate=chain(runner,env)
    def held():
        for task in [root,first,old,*tasks,candidate]:
            with pytest.raises(TaskError,match='TASK_BUSY'):
                with runner.brief.workspace.task(task['task_id']):pass
        for task in [root,first]:
            with pytest.raises(TaskError,match='TASK_BUSY'):
                with runner.brief.workspace.task(task['task_id'],control=True):pass
    original=TaskHandle.create
    def create(handle,name,data):
        if name=='replacement.json':held()
        return original(handle,name,data)
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle,'create',create)
        final=prepare(runner,first,candidate)
    action=runner.check._run_locked
    def run_locked(handle,task_id,digest):
        if task_id==candidate['task_id']:held()
        return action(handle,task_id,digest)
    monkeypatch.setattr(runner.check,'_run_locked',run_locked)
    assert run(runner,final)['status']=='SUCCEEDED'


@pytest.mark.parametrize('change',['paths','capability','selection','ran','output','stale','claim_binding'])
def test_candidate_and_claim_must_match_exact_fresh_prepared_local_scope(runner,env,change):
    root,tasks,old,first,candidate=chain(runner,env)
    if change=='paths':candidate=child(runner,'json-check')
    elif change=='capability':candidate=child(runner,'brief')
    elif change=='selection':candidate=runner.prepare_goal('UsageOS','New selection intent.',['json-check'],paths=['Projects/UsageOS/repair.json'],select='json-check')
    elif change=='ran':run(runner,candidate)
    elif change=='output':
        path=folder(runner,candidate)/'check.json';path.write_text('{}');path.chmod(0o600)
    elif change=='stale':(env[0]/'Projects/UsageOS/repair.json').write_text('{"new":true}')
    else:
        prepare(runner,first,candidate)
        path=folder(runner,first)/'replacement.json';claim=json.loads(path.read_bytes())
        claim['candidate']['schema']='freya.brief-task.v1';path.write_bytes(encoded(claim))
    before=files(runner,first)
    with pytest.raises(TaskError):prepare(runner,first,candidate)
    assert files(runner,first)==before


@pytest.mark.parametrize('source_kind',['prepared','cancelled','v5','v6','service'])
def test_only_original_or_replacement_sources_with_admitted_local_failure_are_eligible(runner,env,wire,source_kind):
    candidate=child(runner,'json-check')
    if source_kind=='service':
        tasks=[child(runner,'github-check'),child(runner,'brief')]
        source=runner.prepare_sequence('UsageOS','Inspect fixed remote result.',[bind(t) for t in tasks])
        wire[1].append(b'{}');assert run(runner,source)['status']=='FAILED'
        candidate=child(runner,'github-check')
    else:
        tasks=[child(runner,'json-check'),child(runner,'brief')]
        source=runner.prepare_sequence('UsageOS','Same work.',[bind(t) for t in tasks],cancellable=True)
        if source_kind!='prepared':
            runner.cancel(source['task_id'],source['plan_hash']);run(runner,source)
        if source_kind in ('v5','v6'):
            source=runner.prepare_continuation(source['task_id'],source['plan_hash'],runner.inspect(source['task_id'])['journal_hash'],repeatable=source_kind=='v6')
            runner.cancel(source['task_id'],source['plan_hash']);run(runner,source)
    before=set(runner.brief.workspace.root.iterdir())
    with pytest.raises(TaskError):prepare(runner,source,candidate)
    assert before==set(runner.brief.workspace.root.iterdir())
