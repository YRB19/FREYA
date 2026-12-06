"""Explicit stable priorities and cooperative elapsed-time admission budgets."""
from time import monotonic_ns as _clock_ns
import uuid

from .execution_queue import ExecutionQueue, PROFILE, TRANSITIONS, TERMINAL
from .task_tools import TaskError, encoded
from .tasks import _record

SCHEMA = 'freya.execution-queue.v2'
NANOSECONDS = 1_000_000_000
MAX_ELAPSED_NS = 2**63 - 1
SCHEDULED_PROFILE = {**PROFILE, 'max_priority':9, 'max_budget_seconds':3600,
    'ordering':'HIGHER_PRIORITY_FIRST_STABLE_INPUT_ORDER',
    'elapsed_policy':'MONOTONIC_BETWEEN_TARGET_ADMISSIONS_ADMITTED_TARGET_MAY_FINISH'}
BUDGET_TRANSITIONS = {k:set(v) for k,v in TRANSITIONS.items()}
for _state in ('STARTED','STEP_SUCCEEDED'):
    BUDGET_TRANSITIONS[_state].add('BUDGET_EXHAUSTED')
BUDGET_TRANSITIONS['BUDGET_EXHAUSTED'] = set()


class ScheduledExecutionQueue(ExecutionQueue):
    schema = SCHEMA
    profile = SCHEDULED_PROFILE
    transitions = BUDGET_TRANSITIONS
    terminal = TERMINAL | {'BUDGET_EXHAUSTED'}

    def _plan_fields(self):
        return super()._plan_fields() | {'budget'}

    def _entry_fields(self):
        return super()._entry_fields() | {'priority','input_index'}

    def _options(self,targets,priorities,max_seconds):
        if not isinstance(targets,list) or not 1 <= len(targets) <= self.profile['max_targets']:
            raise TaskError('EXECUTION_TARGET_LIMIT')
        if type(max_seconds) is not int or not 1 <= max_seconds <= self.profile['max_budget_seconds']:
            raise TaskError('INVALID_EXECUTION_TIME_BUDGET')
        if (not isinstance(priorities,list) or len(priorities) != len(targets) or
                any(type(p) is not int or not 0 <= p <= self.profile['max_priority'] for p in priorities)):
            raise TaskError('INVALID_EXECUTION_PRIORITIES')

    def _validate_schedule(self,plan):
        budget = plan['budget']
        if not isinstance(budget,dict) or set(budget) != {'max_seconds'}:
            raise TaskError('INVALID_EXECUTION_TIME_BUDGET')
        entries = plan['entries']
        self._options(entries,[e['priority'] for e in entries],budget['max_seconds'])
        positions = [e['input_index'] for e in entries]
        if (any(type(i) is not int for i in positions) or sorted(positions) != list(range(len(entries))) or
                entries != sorted(entries,key=lambda e:(-e['priority'],e['input_index']))):
            raise TaskError('INVALID_EXECUTION_PRIORITY_ORDER')

    def prepare(self,targets,*,priorities=None,max_seconds=None):
        if priorities is None and isinstance(targets,list):
            priorities = [0]*len(targets)
        self._options(targets,priorities,max_seconds)
        entries = self._prepare_entries(targets)
        entries = [{**e,'priority':p,'input_index':i} for i,(e,p) in enumerate(zip(entries,priorities))]
        entries.sort(key=lambda e:(-e['priority'],e['input_index']))
        plan = {'schema':self.schema,'task_id':'task-'+uuid.uuid4().hex,'vault_root':str(self.sequence.context.root),
            'profile':dict(self.profile),'entries':entries,'budget':{'max_seconds':max_seconds}}
        return self._publish(plan)

    def _journal_events(self,plan,events):
        previous = 0
        stripped = []
        limit = plan['budget']['max_seconds']*NANOSECONDS
        for event in events:
            detail = event['detail'];state = event['state']
            if state == 'PREPARED':
                stripped.append(event)
                continue
            elapsed = detail.get('elapsed_ns')
            if type(elapsed) is not int or not previous <= elapsed <= MAX_ELAPSED_NS:
                raise TaskError('INVALID_EXECUTION_ELAPSED_TIME')
            if ((state == 'STEP_STARTED' and elapsed >= limit) or
                    (state == 'BUDGET_EXHAUSTED' and elapsed < limit) or
                    (detail.get('code') == 'EXECUTION_INTERRUPTED_NO_AUTOMATIC_RESUME' and elapsed != previous)):
                raise TaskError('INVALID_EXECUTION_BUDGET_RECEIPT')
            previous = elapsed
            stripped.append({**event,'detail':{k:v for k,v in detail.items() if k != 'elapsed_ns'}})
        return stripped

    def _budget_event(self,plan,state,detail,count,active):
        if state != 'BUDGET_EXHAUSTED':
            return False
        if (active or count >= len(plan['entries']) or
                encoded(detail) != encoded(self._step(plan,count))):
            raise TaskError('INVALID_EXECUTION_BUDGET_STOP')
        return True

    @staticmethod
    def _now():
        try:
            value = _clock_ns()
        except Exception as exc:
            raise TaskError('EXECUTION_CLOCK_UNAVAILABLE') from exc
        if type(value) is not int or value < 0:
            raise TaskError('EXECUTION_CLOCK_UNAVAILABLE')
        return value

    def _runtime(self,plan):
        return {'started_ns':self._now(),'last_ns':0}

    def _elapsed(self,runtime):
        elapsed = self._now()-runtime['started_ns']
        if not runtime['last_ns'] <= elapsed <= MAX_ELAPSED_NS:
            raise TaskError('EXECUTION_CLOCK_UNAVAILABLE')
        runtime['last_ns'] = elapsed
        return elapsed

    def _record(self,handle,events,digest,state,*,_runtime=None,_elapsed_ns=None,**detail):
        elapsed = (_elapsed_ns if _elapsed_ns is not None else self._elapsed(_runtime) if _runtime is not None else
                   events[-1]['detail'].get('elapsed_ns',0))
        if type(elapsed) is not int or not events[-1]['detail'].get('elapsed_ns',0) <= elapsed <= MAX_ELAPSED_NS:
            raise TaskError('EXECUTION_CLOCK_UNAVAILABLE')
        _record(handle,events,digest,state,transitions=self.transitions,elapsed_ns=elapsed,**detail)

    def _expired(self,plan,handle,events,digest,runtime,index,*,admit=False):
        elapsed = self._elapsed(runtime)
        expired = elapsed >= plan['budget']['max_seconds']*NANOSECONDS
        if expired or admit:
            self._record(handle,events,digest,'BUDGET_EXHAUSTED' if expired else 'STEP_STARTED',
                _elapsed_ns=elapsed,**self._step(plan,index))
        return expired

    def _before_target(self,plan,handle,events,digest,runtime,index):
        with self.workspace.task(plan['task_id'],control=True) as control:
            if self.sequence._cancel_request(control,plan['task_id'],digest):
                self._record(handle,events,digest,'CANCELLED',_runtime=runtime)
                return True
            return self._expired(plan,handle,events,digest,runtime,index)

    def _record_admission(self,plan,handle,events,digest,runtime,index):
        return not self._expired(plan,handle,events,digest,runtime,index,admit=True)

    def _result(self,task_plan,digest,journal,**extra):
        result = super()._result(task_plan,digest,journal,**extra)
        completed = len(result['completed'])
        result.update(budget=task_plan['budget'],recorded_elapsed_ns=journal[-1].get('detail',{}).get('elapsed_ns'),
            elapsed_freshness='RECORDED_NOT_RUNNING',remaining_target_freshness='NOT_CHECKED',
            remaining_targets=[e['target'] for e in task_plan['entries'][completed:]])
        return result

    def reconcile(self,task_id):
        result = super().reconcile(task_id)
        if result['status'] == 'BUDGET_EXHAUSTED':
            result['next_step'] = 'INSPECT_UNTOUCHED_TARGETS_PREPARE_NEW_QUEUE'
        return result
