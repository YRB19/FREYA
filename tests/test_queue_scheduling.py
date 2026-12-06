"""Stable inspected priorities, elapsed admission limits and local terminal replay."""
import itertools
import json
import pytest

from freya.task_tools import TaskError, TaskHandle, encoded
from freya.queue_scheduling import NANOSECONDS, MAX_ELAPSED_NS
from test_execution_queue import runner, env, wire, successor, frozen
from test_task_sequences import run, folder, rewrite, bind
from test_restart_coordination import binding


@pytest.fixture
def clock(monkeypatch):
    value=[0]
    monkeypatch.setattr('freya.queue_scheduling._clock_ns',lambda:value[0])
    return value


def prepare(runner,*targets,priorities=None,max_seconds=1):
    return runner.prepare_execution([binding(runner,t) for t in targets],priorities=priorities,max_seconds=max_seconds)


def targets(runner,env,monkeypatch,size=3,kind='v12',count=0,**options):
    return [successor(runner,env,monkeypatch,kind,count,**options)[0] for _ in range(size)]


@pytest.mark.parametrize('kind',['v9','v11','v12'])
@pytest.mark.parametrize('count',range(3))
def test_scheduled_routes_preserve_exact_prefix_history_and_verify(runner,env,monkeypatch,clock,kind,count):
    target,history=successor(runner,env,monkeypatch,kind,count);before=frozen(runner,history)
    queue=prepare(runner,target,max_seconds=3600);assert queue['plan']['schema']=='freya.execution-queue.v2'
    assert queue['plan']['entries'][0]['plan']==target['plan']
    result=run(runner,queue);assert result['status']=='SUCCEEDED'
    assert result['recorded_elapsed_ns']==0 and not result['remaining_targets']
    assert len(runner.verify(queue['task_id'])['verification'][0]['verification'])==3
    assert before==frozen(runner,history)


@pytest.mark.parametrize('priorities',list(itertools.permutations([0,4,9]))+[(4,4,4),(9,0,9),(0,0,9)])
def test_priority_order_and_ties_are_immutable_and_stable(runner,env,monkeypatch,clock,priorities):
    ts=targets(runner,env,monkeypatch);before=frozen(runner,ts)
    queue=prepare(runner,*ts,priorities=list(priorities));entries=queue['plan']['entries']
    order=sorted(range(3),key=lambda i:(-priorities[i],i))
    assert [e['input_index'] for e in entries]==order
    assert [e['target']['task_id'] for e in entries]==[ts[i]['task_id'] for i in order]
    assert before==frozen(runner,ts)
    assert [c['task_id'] for c in run(runner,queue)['completed']]==[ts[i]['task_id'] for i in order]


@pytest.mark.parametrize('budget',[0,-1,3601,True,False,1.0,'1',[],{}])
def test_invalid_time_budgets_refuse_before_target_access_or_creation(runner,monkeypatch,budget):
    def forbidden(*args):raise AssertionError('target access forbidden')
    monkeypatch.setattr(runner.scheduled_execution,'_prepare_entries',forbidden)
    with pytest.raises(TaskError,match='TIME_BUDGET'):
        runner.prepare_execution([{'task_id':'not-read'}],max_seconds=budget)


@pytest.mark.parametrize('priorities',[[],[0,1],(0,),[True],[-1],[10],[1.0],['1'],[{}],{}])
def test_invalid_priorities_refuse_before_target_access(runner,monkeypatch,priorities):
    def forbidden(*args):raise AssertionError('target access forbidden')
    monkeypatch.setattr(runner.scheduled_execution,'_prepare_entries',forbidden)
    with pytest.raises(TaskError,match='PRIORITIES'):
        runner.prepare_execution([{'task_id':'not-read'}],priorities=priorities,max_seconds=1)


def test_priorities_require_an_explicit_budget(runner):
    with pytest.raises(TaskError,match='TIME_BUDGET'):runner.prepare_execution([{}],priorities=[1])


@pytest.mark.parametrize('elapsed',[NANOSECONDS-1,NANOSECONDS,NANOSECONDS+1])
def test_exact_budget_boundary_at_initial_target_precheck(runner,env,monkeypatch,clock,elapsed):
    ts=targets(runner,env,monkeypatch,size=1);queue=prepare(runner,*ts)
    original=runner.scheduled_execution._runtime
    def runtime(plan):
        result=original(plan);clock[0]=elapsed;return result
    monkeypatch.setattr(runner.scheduled_execution,'_runtime',runtime)
    result=run(runner,queue);assert result['status']==('SUCCEEDED' if elapsed<NANOSECONDS else 'BUDGET_EXHAUSTED')
    assert runner.inspect(ts[0]['task_id'])['status']==('SUCCEEDED' if elapsed<NANOSECONDS else 'PREPARED')


def test_expired_budget_checks_no_target_state_or_service(runner,env,monkeypatch,clock,wire):
    ts=targets(runner,env,monkeypatch,size=1,count=1,kinds=['github-check']*3);queue=prepare(runner,*ts)
    original=runner.scheduled_execution._runtime
    def runtime(plan):
        value=original(plan);clock[0]+=NANOSECONDS;return value
    monkeypatch.setattr(runner.scheduled_execution,'_runtime',runtime)
    def forbidden(*args):raise AssertionError('expired run must not access target')
    monkeypatch.setattr(runner.scheduled_execution,'_prepared',forbidden)
    calls=len(wire[0]);result=run(runner,queue)
    assert result['status']=='BUDGET_EXHAUSTED' and not result['completed'] and len(wire[0])==calls


def test_time_spent_checking_target_is_counted_before_durable_admission(runner,env,monkeypatch,clock):
    ts=targets(runner,env,monkeypatch,size=1);queue=prepare(runner,*ts);before=frozen(runner,ts)
    original=runner.scheduled_execution._prepared
    def prepared(*args):
        result=original(*args);clock[0]+=NANOSECONDS;return result
    monkeypatch.setattr(runner.scheduled_execution,'_prepared',prepared)
    assert run(runner,queue)['status']=='BUDGET_EXHAUSTED'
    assert before==frozen(runner,ts)
    assert not any(e['state']=='STEP_STARTED' for e in runner.inspect(queue['task_id'])['events'])


def test_decision_and_admission_receipt_share_one_clock_sample(runner,env,monkeypatch,clock):
    ts=targets(runner,env,monkeypatch,size=1);queue=prepare(runner,*ts)
    original=runner.scheduled_execution._elapsed
    def elapsed(runtime):
        result=original(runtime);clock[0]=NANOSECONDS;return result
    # Advance only after the admission sample, allowing the admitted target to finish.
    admission=runner.scheduled_execution._record_admission
    def admit(*args):
        with monkeypatch.context() as patch:
            patch.setattr(runner.scheduled_execution,'_elapsed',elapsed);return admission(*args)
    monkeypatch.setattr(runner.scheduled_execution,'_record_admission',admit)
    assert run(runner,queue)['status']=='SUCCEEDED'
    event=next(e for e in runner.inspect(queue['task_id'])['events'] if e['state']=='STEP_STARTED')
    assert event['detail']['elapsed_ns']==0


@pytest.mark.parametrize('during',['action','verification','completion_receipt'])
def test_admitted_target_may_finish_but_later_targets_remain_untouched(runner,env,monkeypatch,clock,during):
    ts=targets(runner,env,monkeypatch);queue=prepare(runner,*ts,priorities=[0,9,4]);first=ts[1]
    if during=='action':
        original=runner.sequence._run_locked
        def advance(*args):clock[0]+=2*NANOSECONDS;return original(*args)
        monkeypatch.setattr(runner.sequence,'_run_locked',advance)
    elif during=='verification':
        original=runner.sequence._verify_locked
        def advance(*args):
            result=original(*args);clock[0]+=2*NANOSECONDS;return result
        monkeypatch.setattr(runner.sequence,'_verify_locked',advance)
    else:
        append=TaskHandle.append_event
        def advance(handle,event):
            result=append(handle,event)
            if event['plan_hash']==queue['plan_hash'] and event['state']=='STEP_SUCCEEDED':clock[0]+=2*NANOSECONDS
            return result
        monkeypatch.setattr(TaskHandle,'append_event',advance)
    result=run(runner,queue);assert result['status']=='BUDGET_EXHAUSTED'
    assert [c['task_id'] for c in result['completed']]==[first['task_id']]
    assert result['recorded_elapsed_ns']>=NANOSECONDS
    assert runner.inspect(ts[0]['task_id'])['status']==runner.inspect(ts[2]['task_id'])['status']=='PREPARED'


def test_last_target_overrun_is_verified_success_not_budget_failure(runner,env,monkeypatch,clock):
    ts=targets(runner,env,monkeypatch,size=1);queue=prepare(runner,*ts)
    original=runner.sequence._run_locked
    def advance(*args):clock[0]+=3*NANOSECONDS;return original(*args)
    monkeypatch.setattr(runner.sequence,'_run_locked',advance)
    result=run(runner,queue);assert result['status']=='SUCCEEDED' and result['recorded_elapsed_ns']==3*NANOSECONDS
    assert runner.verify(queue['task_id'])['result_freshness']=='VERIFIED'


@pytest.mark.parametrize('when',['before','during','before_admission'])
def test_cancellation_precedes_budget_stop_without_retracting_admitted_work(runner,env,monkeypatch,clock,when):
    ts=targets(runner,env,monkeypatch);queue=prepare(runner,*ts)
    if when=='before':runner.cancel(queue['task_id'],queue['plan_hash'])
    elif when=='during':
        original=runner.sequence._run_locked
        def cancel(*args):
            result=original(*args);clock[0]+=2*NANOSECONDS;runner.cancel(queue['task_id'],queue['plan_hash']);return result
        monkeypatch.setattr(runner.sequence,'_run_locked',cancel)
    else:
        original=runner.scheduled_execution._prepared
        def cancel(*args):
            result=original(*args);clock[0]+=2*NANOSECONDS;runner.cancel(queue['task_id'],queue['plan_hash']);return result
        monkeypatch.setattr(runner.scheduled_execution,'_prepared',cancel)
    result=run(runner,queue);assert result['status']=='CANCELLED'
    assert len(result['completed'])==int(when=='during')


@pytest.mark.parametrize('state',['STARTED','STEP_STARTED','STEP_SUCCEEDED','BUDGET_EXHAUSTED','SUCCEEDED'])
@pytest.mark.parametrize('after',[False,True])
def test_interruption_never_restarts_clock_or_accesses_targets(runner,env,monkeypatch,clock,state,after):
    ts=targets(runner,env,monkeypatch,size=1 if state=='SUCCEEDED' else 2);queue=prepare(runner,*ts)
    if state=='BUDGET_EXHAUSTED':
        original=runner.scheduled_execution._runtime
        def runtime(plan):
            result=original(plan);clock[0]+=NANOSECONDS;return result
        monkeypatch.setattr(runner.scheduled_execution,'_runtime',runtime)
    append=TaskHandle.append_event
    def interrupt(handle,event):
        if event['plan_hash']==queue['plan_hash'] and event['state']==state:
            if after:append(handle,event)
            raise KeyboardInterrupt()
        return append(handle,event)
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle,'append_event',interrupt)
        with pytest.raises(KeyboardInterrupt):run(runner,queue)
    if state=='STARTED' and not after:return # PREPARED never admitted anything.
    before=frozen(runner,ts)
    def forbidden(*args):raise AssertionError('no clock or target access after interruption')
    monkeypatch.setattr('freya.queue_scheduling._clock_ns',forbidden)
    monkeypatch.setattr(runner.scheduled_execution,'_prepared',forbidden)
    result=run(runner,queue)
    assert result['status']==(state if after and state in ('BUDGET_EXHAUSTED','SUCCEEDED') else 'RECOVERY_REQUIRED')
    assert run(runner,queue)['replayed'] and before==frozen(runner,ts)
    assert runner.reconcile(queue['task_id'])['lineage_validation']=='NOT_CHECKED'


@pytest.mark.parametrize('value',[-1,None,True,1.5,'bad'])
def test_bad_clock_before_start_refuses_without_changing_queue_or_targets(runner,env,monkeypatch,clock,value):
    ts=targets(runner,env,monkeypatch,size=1);queue=prepare(runner,*ts);before=frozen(runner,[queue,*ts])
    monkeypatch.setattr('freya.queue_scheduling._clock_ns',lambda:value)
    with pytest.raises(TaskError,match='CLOCK_UNAVAILABLE'):run(runner,queue)
    assert before==frozen(runner,[queue,*ts])


@pytest.mark.parametrize('change',['backwards','exception','huge'])
def test_clock_failure_midrun_leaves_inspection_boundary_without_action(runner,env,monkeypatch,clock,change):
    ts=targets(runner,env,monkeypatch,size=1);queue=prepare(runner,*ts);original=runner.scheduled_execution._before_target
    def before(*args):
        if change=='backwards':clock[0]=-1
        elif change=='huge':clock[0]=MAX_ELAPSED_NS+1
        else:
            def fail():raise OSError('clock fixture')
            monkeypatch.setattr('freya.queue_scheduling._clock_ns',fail)
        return original(*args)
    monkeypatch.setattr(runner.scheduled_execution,'_before_target',before)
    with pytest.raises(TaskError,match='CLOCK_UNAVAILABLE'):run(runner,queue)
    assert run(runner,queue)['status']=='RECOVERY_REQUIRED'
    assert runner.inspect(ts[0]['task_id'])['status']=='PREPARED'


@pytest.mark.parametrize('change',['priority','position','order','ties','budget','budget_extra','profile','entry_extra','missing_priority'])
def test_forged_schedules_refuse_before_target_actions(runner,env,monkeypatch,clock,change):
    ts=targets(runner,env,monkeypatch);queue=prepare(runner,*ts,priorities=[9,4,0])
    def mutate(p):
        if change=='priority':p['entries'][0]['priority']=True
        elif change=='position':p['entries'][0]['input_index']=1
        elif change=='order':p['entries'].reverse()
        elif change=='ties':
            for e in p['entries']:e['priority']=0
            p['entries'].reverse()
        elif change=='budget':p['budget']['max_seconds']=1.0
        elif change=='budget_extra':p['budget']['reset_on_restart']=True
        elif change=='profile':p['profile']['max_priority']=10
        elif change=='entry_extra':p['entries'][0]['auto_retry']=True
        else:p['entries'][0].pop('priority')
    queue['plan_hash']=rewrite(runner,queue,mutate);before=frozen(runner,ts)
    with pytest.raises(TaskError):run(runner,queue)
    assert before==frozen(runner,ts)


@pytest.mark.parametrize('change',['missing','negative','bool','float','huge','backwards','expired_admission','early_budget','final_budget','active_budget','wrong_index','extra','prepared_elapsed','wrong_recovery_elapsed'])
def test_closed_elapsed_journals_refuse_invalid_timing_and_budget_receipts(runner,env,monkeypatch,clock,change):
    ts=targets(runner,env,monkeypatch,size=1);queue=prepare(runner,*ts);assert run(runner,queue)['status']=='SUCCEEDED'
    path=folder(runner,queue)/'events.jsonl';events=[json.loads(l) for l in path.read_bytes().splitlines()]
    if change in ('missing','negative','bool','float','huge'):
        if change=='missing':events[2]['detail'].pop('elapsed_ns')
        else:events[2]['detail']['elapsed_ns']={'negative':-1,'bool':True,'float':0.0,'huge':MAX_ELAPSED_NS+1}[change]
    elif change=='backwards':events[1]['detail']['elapsed_ns']=1
    elif change=='expired_admission':
        for e in events[2:]:e['detail']['elapsed_ns']=NANOSECONDS
    elif change=='early_budget':events=events[:2]+[{**events[2],'state':'BUDGET_EXHAUSTED'}]
    elif change=='final_budget':events[-1].update(state='BUDGET_EXHAUSTED',detail={**events[2]['detail'],'elapsed_ns':NANOSECONDS})
    elif change=='active_budget':events=events[:3]+[{**events[3],'state':'BUDGET_EXHAUSTED','detail':{**events[2]['detail'],'elapsed_ns':NANOSECONDS}}]
    elif change=='wrong_index':events=events[:2]+[{**events[2],'state':'BUDGET_EXHAUSTED','detail':{**events[2]['detail'],'index':1,'elapsed_ns':NANOSECONDS}}]
    elif change=='extra':events[2]['detail']['deadline']=True
    elif change=='prepared_elapsed':events[0]['detail']['elapsed_ns']=0
    else:events=events[:3]+[{**events[3],'state':'RECOVERY_REQUIRED','detail':{'code':'EXECUTION_INTERRUPTED_NO_AUTOMATIC_RESUME','elapsed_ns':1}}]
    path.write_bytes(b''.join(encoded(e)+b'\n' for e in events));before=frozen(runner,ts)
    with pytest.raises(TaskError):run(runner,queue)
    assert before==frozen(runner,ts)


def test_explicit_requeue_requires_fresh_prepared_targets_and_a_new_budget(runner,env,monkeypatch,clock):
    ts=targets(runner,env,monkeypatch,size=2);queue=prepare(runner,*ts)
    original=runner.sequence._run_locked
    def advance(*args):
        result=original(*args);clock[0]+=NANOSECONDS;return result
    with monkeypatch.context() as patch:
        patch.setattr(runner.sequence,'_run_locked',advance);assert run(runner,queue)['status']=='BUDGET_EXHAUSTED'
    with pytest.raises(TaskError):prepare(runner,ts[0],max_seconds=10)
    next_queue=prepare(runner,ts[1],max_seconds=10);assert next_queue['task_id']!=queue['task_id']
    assert run(runner,next_queue)['status']=='SUCCEEDED' and run(runner,queue)['replayed']


def test_v1_never_reads_scheduling_clock_or_accepts_v2_receipts(runner,env,monkeypatch):
    ts=targets(runner,env,monkeypatch,size=1);queue=runner.prepare_execution([binding(runner,ts[0])])
    def forbidden():raise AssertionError('v1 has no scheduling clock')
    monkeypatch.setattr('freya.queue_scheduling._clock_ns',forbidden)
    assert run(runner,queue)['status']=='SUCCEEDED'
    path=folder(runner,queue)/'events.jsonl';events=[json.loads(l) for l in path.read_bytes().splitlines()]
    events[-1]['detail']['elapsed_ns']=0;path.write_bytes(b''.join(encoded(e)+b'\n' for e in events))
    with pytest.raises(TaskError):run(runner,queue)


def test_three_registered_projects_follow_operator_priorities(runner,env,monkeypatch,clock):
    from freya.projects import ProjectService
    from test_replacement_continuation import stop
    from test_claimed_continuation import prepare as claimed
    for name in ('Lumen','Prism'):
        repo=env[0]/'Projects'/name;repo.mkdir();(repo/'config.json').write_text('{}')
        projects=ProjectService(env[2],env[0]);packet=projects.prepare({'name':name,'canonical_path':f'Notion/{name}/{name}.md','aliases':[],
            'sources':[{'kind':'repository','path':f'Projects/{name}','scope':'tree'}]})
        projects.decide(packet['request_id'],'ACCEPT',reviewer='fixture',reason='Synthetic queue project')
    # Register the full catalog before pinning any task's registry snapshot.
    ts=[successor(runner,env,monkeypatch,kinds=['json-check']*3)[0]]
    for name in ('Lumen','Prism'):
        leaves=[runner.prepare_check(name,[f'Projects/{name}/config.json']) for _ in range(2)]
        parent=runner.prepare_sequence(name,'Check only the registered project.',[bind(t) for t in leaves],cancellable=True)
        stop(runner,parent,monkeypatch);ts.append(claimed(runner,parent))
    queue=prepare(runner,*ts,priorities=[4,9,0]);assert [e['plan']['project'] for e in queue['plan']['entries']]==['Lumen','UsageOS','Prism']
    assert run(runner,queue)['status']=='SUCCEEDED' and len(runner.verify(queue['task_id'])['verification'])==3


def test_service_prefix_gets_remain_bounded_and_local_replay_has_no_clock(runner,env,monkeypatch,clock,wire):
    ts=targets(runner,env,monkeypatch,size=1,count=1,kinds=['github-check']*3)
    calls=len(wire[0]);queue=prepare(runner,*ts);assert len(wire[0])==calls+1
    calls=len(wire[0]);assert run(runner,queue)['status']=='SUCCEEDED' and len(wire[0])==calls+8
    def forbidden():raise AssertionError('terminal replay must not start a clock')
    monkeypatch.setattr('freya.queue_scheduling._clock_ns',forbidden)
    calls=len(wire[0]);assert run(runner,queue)['replayed'] and len(wire[0])==calls
    runner.verify(queue['task_id']);assert len(wire[0])==calls+3


@pytest.mark.parametrize('kind',['v9','v11','v12'])
def test_admitted_target_failure_after_deadline_preserves_failure_not_budget_status(runner,env,monkeypatch,clock,kind):
    ts=targets(runner,env,monkeypatch,size=2,kind=kind);queue=prepare(runner,*ts)
    original=runner.sequence._run_locked
    def run_late(*args):clock[0]+=2*NANOSECONDS;return original(*args)
    def fail(*args):raise TaskError('FIXTURE_JSON_FAILURE')
    monkeypatch.setattr(runner.sequence,'_run_locked',run_late);monkeypatch.setattr('freya.terminal.execute',fail)
    assert run(runner,queue)['status']=='FAILED'
    assert runner.inspect(ts[0]['task_id'])['status']=='FAILED'
    assert runner.inspect(ts[1]['task_id'])['status']=='PREPARED'


def test_admission_decision_is_inside_queue_control_and_target_journal_leases(runner,env,monkeypatch,clock):
    ts=targets(runner,env,monkeypatch,size=1);queue=prepare(runner,*ts)
    original=runner.scheduled_execution._record_admission
    def held(*args):
        for task_id,control in ((queue['task_id'],False),(queue['task_id'],True),(ts[0]['task_id'],False)):
            with pytest.raises(TaskError,match='TASK_BUSY'):
                with runner.brief.workspace.task(task_id,control=control):pass
        return original(*args)
    monkeypatch.setattr(runner.scheduled_execution,'_record_admission',held)
    assert run(runner,queue)['status']=='SUCCEEDED'


def test_wall_clock_journal_timestamps_do_not_change_elapsed_admission_budget(runner,env,monkeypatch,clock):
    ts=targets(runner,env,monkeypatch,size=2);queue=prepare(runner,*ts);append=TaskHandle.append_event
    def wall_jump(handle,event):
        if event['plan_hash']==queue['plan_hash']:event['time']='2099-01-01T00:00:00Z' if event['seq']%2 else '1970-01-01T00:00:00Z'
        return append(handle,event)
    monkeypatch.setattr(TaskHandle,'append_event',wall_jump)
    result=run(runner,queue);assert result['status']=='SUCCEEDED' and result['recorded_elapsed_ns']==0
    assert runner.verify(queue['task_id'])['result_freshness']=='VERIFIED'


def test_preparation_and_read_only_inspection_do_not_start_the_budget_clock(runner,env,monkeypatch):
    ts=targets(runner,env,monkeypatch,size=1)
    def forbidden():raise AssertionError('preview and inspection must not start a clock')
    monkeypatch.setattr('freya.queue_scheduling._clock_ns',forbidden)
    queue=prepare(runner,*ts)
    assert runner.inspect(queue['task_id'])['recorded_elapsed_ns'] is None
    assert runner.reconcile(queue['task_id'])['next_step']=='PREPARED_NOT_STARTED'


def test_budget_terminal_replay_is_ancestor_independent_and_reports_unchecked_remaining_targets(runner,env,monkeypatch,clock):
    ts=targets(runner,env,monkeypatch,size=1);queue=prepare(runner,*ts);original=runner.scheduled_execution._runtime
    def runtime(plan):
        result=original(plan);clock[0]+=NANOSECONDS;return result
    monkeypatch.setattr(runner.scheduled_execution,'_runtime',runtime)
    assert run(runner,queue)['status']=='BUDGET_EXHAUSTED'
    def forbidden(*args):raise AssertionError('no target or clock access during terminal replay')
    monkeypatch.setattr('freya.queue_scheduling._clock_ns',forbidden);monkeypatch.setattr(runner.sequence,'_load',forbidden)
    result=run(runner,queue);assert result['replayed'] and result['remaining_target_freshness']=='NOT_CHECKED'
    assert result['remaining_targets'][0]['task_id']==ts[0]['task_id']
    assert runner.reconcile(queue['task_id'])['next_step']=='INSPECT_UNTOUCHED_TARGETS_PREPARE_NEW_QUEUE'
    with pytest.raises(TaskError,match='NOT_SUCCEEDED'):runner.verify(queue['task_id'])
