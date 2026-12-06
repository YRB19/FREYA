"""Execute only explicitly inspected successors; interruption never resumes actions."""
import uuid
from contextlib import ExitStack

from .task_tools import TaskError, MAX_PLAN_BYTES, decode, encoded, sha256
from .tasks import _events, _record

SCHEMA = 'freya.execution-queue.v1'
PROFILE = {'max_targets':3, 'max_child_actions':9, 'max_target_verifications':3,
           'max_verified_children':9, 'model_calls':0, 'canonical_operations':0, 'remote_writes':0,
           'interruption_policy':'INSPECT_NO_AUTOMATIC_RESUME', 'failure_policy':'STOP',
           'cancellation':'BETWEEN_TARGET_ADMISSIONS'}
TRANSITIONS = {'PREPARED':{'STARTED','CANCELLED'},
               'STARTED':{'STEP_STARTED','FAILED','RECOVERY_REQUIRED','CANCELLED'},
               'STEP_STARTED':{'STEP_SUCCEEDED','FAILED','RECOVERY_REQUIRED'},
               'STEP_SUCCEEDED':{'STEP_STARTED','FAILED','RECOVERY_REQUIRED','SUCCEEDED','CANCELLED'},
               'SUCCEEDED':set(), 'FAILED':set(), 'RECOVERY_REQUIRED':set(), 'CANCELLED':set()}
TERMINAL = {'SUCCEEDED','FAILED','RECOVERY_REQUIRED','CANCELLED'}


class ExecutionQueue:
    schema = SCHEMA
    profile = PROFILE
    transitions = TRANSITIONS
    terminal = TERMINAL

    def __init__(self, runner):
        self.runner = runner
        self.sequence = runner.sequence
        self.workspace = self.sequence.workspace

    def _guard(self, schema):
        try:
            return self.runner.restart._guard(schema)
        except TaskError as exc:
            raise TaskError('EXECUTION_REQUIRES_CLAIMED_CONTINUATION_POLICY') from exc

    def _binding(self, target):
        from .task_sequences import _hash
        if (not isinstance(target,dict) or set(target) != {'task_id','plan_hash','journal_hash'} or
                not _hash(target['plan_hash']) or not _hash(target['journal_hash'])):
            raise TaskError('INVALID_EXECUTION_TARGET')
        self.workspace._id(target['task_id'])

    def _plan_fields(self):
        return {'schema','task_id','vault_root','profile','entries'}

    def _entry_fields(self):
        return {'target','plan'}

    def _validate_schedule(self,plan):
        pass

    def _validate(self, plan):
        if (not isinstance(plan,dict) or set(plan) != self._plan_fields() or
                plan['schema'] != self.schema or plan['vault_root'] != str(self.sequence.context.root) or
                encoded(plan['profile']) != encoded(self.profile) or not isinstance(plan['entries'],list) or
                not 1 <= len(plan['entries']) <= self.profile['max_targets']):
            raise TaskError('INVALID_EXECUTION_PLAN')
        self.workspace._id(plan['task_id'])
        occupied = {plan['task_id']}
        for entry in plan['entries']:
            if not isinstance(entry,dict) or set(entry) != self._entry_fields():
                raise TaskError('INVALID_EXECUTION_ENTRY')
            target,p = entry['target'],entry['plan']
            self._binding(target)
            if (not isinstance(p,dict) or p.get('task_id') != target['task_id'] or
                    sha256(encoded(p)) != target['plan_hash']):
                raise TaskError('EXECUTION_TARGET_PLAN_MISMATCH')
            self._guard(p.get('schema'))
            self.sequence._validate_plan(p,target['task_id'])
            receipt = p['continuation']
            ids = {target['task_id'], *[c['task_id'] for c in p['children']],
                   *[v['child']['task_id'] for v in receipt['prefix']],
                   *[s['task_id'] for s in receipt['sources'] + receipt.get('prior_sources',[])]}
            if occupied & ids:
                raise TaskError('OVERLAPPING_EXECUTION_TARGETS')
            occupied.update(ids)
        self._validate_schedule(plan)

    def _journal_events(self,plan,events):
        return events

    def _budget_event(self,plan,state,detail,count,active):
        return False

    @staticmethod
    def _step(plan,index):
        return {'index':index,'entry_sha256':sha256(encoded(plan['entries'][index]))}

    def _load(self,handle,task_id,expected=None):
        from .task_sequences import _hash
        raw,_ = handle.read('plan.json',MAX_PLAN_BYTES)
        record = decode(raw) if raw is not None else None
        if (not isinstance(record,dict) or set(record) != {'plan','plan_hash'} or not _hash(record['plan_hash']) or
                sha256(encoded(record['plan'])) != record['plan_hash'] or
                (expected is not None and expected != record['plan_hash'])):
            raise TaskError('TASK_PLAN_HASH_MISMATCH')
        plan,digest = record['plan'],record['plan_hash']
        self._validate(plan)
        if plan['task_id'] != task_id:
            raise TaskError('INVALID_EXECUTION_PLAN')
        try:
            events = _events(handle,digest,self.transitions)
        except (TaskError,TypeError,ValueError,KeyError) as exc:
            raise TaskError('INVALID_EXECUTION_JOURNAL') from exc
        self._validate_events(plan,self._journal_events(plan,events))
        return plan,digest,events

    def _validate_events(self,plan,events):
        from .task_sequences import _hash
        count,active = 0,False
        for event in events:
            state,detail = event['state'],event['detail']
            if type(event['seq']) is not int or not isinstance(event['time'],str) or len(event['time']) > 80:
                raise TaskError('INVALID_EXECUTION_JOURNAL')
            if (('index' in detail and type(detail['index']) is not int) or
                    ('code' in detail and not isinstance(detail['code'],str)) or
                    ('entry_sha256' in detail and not _hash(detail['entry_sha256']))):
                raise TaskError('INVALID_EXECUTION_JOURNAL')
            if state == 'STEP_STARTED':
                if (active or count >= len(plan['entries']) or set(detail) != {'index','entry_sha256'} or
                        encoded(detail) != encoded(self._step(plan,count))):
                    raise TaskError('INVALID_EXECUTION_ADMISSION')
                active = True
            elif state == 'STEP_SUCCEEDED':
                if (not active or set(detail) != {'index','entry_sha256','target_journal_hash','verification_sha256'} or
                        encoded({k:detail[k] for k in ('index','entry_sha256')}) != encoded(self._step(plan,count)) or
                        not _hash(detail['target_journal_hash']) or not _hash(detail['verification_sha256'])):
                    raise TaskError('INVALID_EXECUTION_COMPLETION')
                count,active = count+1,False
            elif state in ('FAILED','RECOVERY_REQUIRED'):
                if state == 'RECOVERY_REQUIRED' and detail == {'code':'EXECUTION_INTERRUPTED_NO_AUTOMATIC_RESUME'}:
                    continue
                if count >= len(plan['entries']):
                    raise TaskError('INVALID_EXECUTION_FAILURE')
                codes = ({'TARGET_NOT_SUCCEEDED'} if active else {'TARGET_NOT_ADMITTED'}) if state=='FAILED' else {'TARGET_OUTCOME_UNCERTAIN','TARGET_RESULT_NOT_VERIFIED'} if active else set()
                if (set(detail) != {'index','entry_sha256','code'} or detail['code'] not in codes or
                        encoded({k:detail[k] for k in ('index','entry_sha256')}) != encoded(self._step(plan,count))):
                    raise TaskError('INVALID_EXECUTION_FAILURE')
            elif self._budget_event(plan,state,detail,count,active):
                continue
            elif detail or (state=='CANCELLED' and (active or count == len(plan['entries']))) or (state=='SUCCEEDED' and (active or count != len(plan['entries']))):
                raise TaskError('INVALID_EXECUTION_JOURNAL')

    @staticmethod
    def _completed(plan,events):
        return [{**plan['entries'][e['detail']['index']]['target'],
                 **{k:e['detail'][k] for k in ('index','target_journal_hash','verification_sha256')}}
                for e in events if e['state']=='STEP_SUCCEEDED']

    def _result(self,task_plan,digest,journal,**extra):
        return {'task_id':task_plan['task_id'],'plan_hash':digest,'status':journal[-1]['state'],
                'authority':'EXECUTE_EXPLICIT_SUCCESSOR_HASHES','completed':self._completed(task_plan,journal),
                'canonical_operations':0,'remote_writes':0,'model_called':False,
                'effect':'Only the fixed inspected successors may execute; interrupted work requires inspection.',**extra}

    def _prepared(self,handle,target,pinned=None):
        plan,digest,events = self.sequence._load(handle,target['task_id'],target['plan_hash'])
        self._guard(plan['schema'])
        if (events[-1]['state'] != 'PREPARED' or sha256(encoded(events)) != target['journal_hash'] or
                (pinned is not None and encoded(plan) != encoded(pinned))):
            raise TaskError('EXECUTION_TARGET_NOT_EXACTLY_PREPARED')
        with self.workspace.task(target['task_id'],control=True) as control:
            if self.sequence._cancel_request(control,target['task_id'],digest):
                raise TaskError('EXECUTION_TARGET_CANCEL_REQUESTED')
        return plan

    def prepare(self,targets):
        entries = self._prepare_entries(targets)
        plan = {'schema':self.schema,'task_id':'task-'+uuid.uuid4().hex,'vault_root':str(self.sequence.context.root),
                'profile':dict(self.profile),'entries':entries}
        return self._publish(plan)

    def _prepare_entries(self,targets):
        if not isinstance(targets,list) or not 1 <= len(targets) <= self.profile['max_targets']:
            raise TaskError('EXECUTION_TARGET_LIMIT')
        for target in targets:
            self._binding(target)
        entries = []
        for target in targets:
            with self.workspace.task(target['task_id']) as handle:
                plan = self._prepared(handle,target)
                with self.workspace.task(target['task_id'],control=True) as control:
                    if self.sequence._cancel_request(control,target['task_id'],target['plan_hash']):
                        raise TaskError('EXECUTION_TARGET_CANCEL_REQUESTED')
                    with self._guard(plan['schema']).members(plan):
                        entries.append({'target':dict(target),'plan':plan})
        return entries

    def _publish(self,plan):
        self._validate(plan)
        digest = sha256(encoded(plan));raw = encoded({'plan':plan,'plan_hash':digest})
        if len(raw) > MAX_PLAN_BYTES:
            raise TaskError('TASK_PLAN_BYTE_BUDGET_EXCEEDED')
        self.workspace.new(plan['task_id'])
        with self.workspace.task(plan['task_id']) as handle:
            handle.create('plan.json',raw)
            _record(handle,[],digest,'PREPARED',transitions=self.transitions)
        return self._result(plan,digest,[{'state':'PREPARED'}],plan=plan)

    def _record(self,handle,events,digest,state,*,_runtime=None,**detail):
        _record(handle,events,digest,state,transitions=self.transitions,**detail)

    def _runtime(self,plan):
        return None

    def _before_target(self,plan,handle,events,digest,runtime,index):
        return False

    def _record_admission(self,plan,handle,events,digest,runtime,index):
        self._record(handle,events,digest,'STEP_STARTED',_runtime=runtime,**self._step(plan,index))
        return True

    def run(self,task_id,expected_plan):
        if expected_plan is None:
            raise TaskError('EXPECTED_PLAN_HASH_REQUIRED')
        with self.workspace.task(task_id) as handle:
            plan,digest,events = self._load(handle,task_id,expected_plan)
            if events[-1]['state'] in self.terminal:
                return self._result(plan,digest,events,replayed=True,result_freshness='NOT_CHECKED')
            if events[-1]['state'] != 'PREPARED':
                self._record(handle,events,digest,'RECOVERY_REQUIRED',code='EXECUTION_INTERRUPTED_NO_AUTOMATIC_RESUME')
                return self._result(plan,digest,events,replayed=False)
            runtime = self._runtime(plan)
            def record(state,**detail):
                self._record(handle,events,digest,state,_runtime=runtime,**detail)
            with self.workspace.task(task_id,control=True) as control:
                if self.sequence._cancel_request(control,task_id,digest):
                    record('CANCELLED')
                    return self._result(plan,digest,events)
                record('STARTED')
            for index,entry in enumerate(plan['entries']):
                step = self._step(plan,index);target = entry['target']
                if self._before_target(plan,handle,events,digest,runtime,index):
                    return self._result(plan,digest,events)
                # The target journal lease stays held from exact admission through
                # execution, independent verification and the durable queue receipt.
                with ExitStack() as stack:
                    try:
                        target_handle = stack.enter_context(self.workspace.task(target['task_id']))
                        self._prepared(target_handle,target,entry['plan'])
                    except Exception:
                        record('FAILED',**step,code='TARGET_NOT_ADMITTED')
                        return self._result(plan,digest,events)
                    with self.workspace.task(task_id,control=True) as control:
                        if self.sequence._cancel_request(control,task_id,digest):
                            record('CANCELLED')
                            return self._result(plan,digest,events)
                        if not self._record_admission(plan,handle,events,digest,runtime,index):
                            return self._result(plan,digest,events)
                    try:
                        result = self.sequence._run_locked(target_handle,target['task_id'],target['plan_hash'])
                    except Exception:
                        record('RECOVERY_REQUIRED',**step,code='TARGET_OUTCOME_UNCERTAIN')
                        return self._result(plan,digest,events)
                    if result['status'] != 'SUCCEEDED':
                        uncertain = result['status'] not in ('FAILED','CANCELLED')
                        record('RECOVERY_REQUIRED' if uncertain else 'FAILED',**step,
                                     code='TARGET_OUTCOME_UNCERTAIN' if uncertain else 'TARGET_NOT_SUCCEEDED')
                        return self._result(plan,digest,events)
                    try:
                        check = self.sequence._verify_locked(target_handle,target['task_id'])
                        _,_,target_events = self.sequence._load(target_handle,target['task_id'],target['plan_hash'])
                        if check['status'] != 'SUCCEEDED' or check['plan_hash'] != target['plan_hash'] or check['task_id'] != target['task_id']:
                            raise TaskError('EXECUTION_RESULT_BINDING_CHANGED')
                    except Exception:
                        record('RECOVERY_REQUIRED',**step,code='TARGET_RESULT_NOT_VERIFIED')
                        return self._result(plan,digest,events)
                    record('STEP_SUCCEEDED',**step,
                                 target_journal_hash=sha256(encoded(target_events)),verification_sha256=sha256(encoded(check['verification'])))
            record('SUCCEEDED')
            return self._result(plan,digest,events,replayed=False)

    def inspect(self,task_id):
        with self.workspace.task(task_id) as handle, self.workspace.task(task_id,control=True) as control:
            plan,digest,events = self._load(handle,task_id)
            cancellation = self.sequence._cancel_request(control,task_id,digest)
            return self._result(plan,digest,events,plan=plan,events=events,journal_hash=sha256(encoded(events)),
                                cancellation_requested=cancellation,result_freshness='NOT_CHECKED')

    def reconcile(self,task_id):
        result = self.inspect(task_id);state = result['status']
        result['next_step'] = ('HISTORICAL_RESULTS_NOT_REVERIFIED' if state=='SUCCEEDED' else
            'INSPECT_TARGETS_NO_AUTOMATIC_RESUME' if state not in ('PREPARED','CANCELLED','FAILED') else
            'TERMINAL_QUEUE_REVIEW_REQUIRED' if state in ('CANCELLED','FAILED') else
            'CANCEL_REQUEST_PENDING' if result['cancellation_requested'] else 'PREPARED_NOT_STARTED')
        result['lineage_validation'] = 'NOT_CHECKED'
        return result

    def cancel(self,task_id,expected_plan):
        # Read only the immutable plan while execution owns the journal lease.
        with self.workspace.task(task_id,control=True) as control:
            raw,_ = control.read('plan.json',MAX_PLAN_BYTES)
            record = decode(raw) if raw is not None else None
            if (not isinstance(record,dict) or set(record) != {'plan','plan_hash'} or expected_plan is None or
                    record['plan_hash'] != expected_plan or sha256(encoded(record['plan'])) != expected_plan):
                raise TaskError('TASK_PLAN_HASH_MISMATCH')
            self._validate(record['plan'])
            if record['plan']['task_id'] != task_id:
                raise TaskError('INVALID_EXECUTION_PLAN')
            existed = self.sequence._cancel_request(control,task_id,expected_plan)
            if not existed:
                control.create('cancel.json',encoded({'schema':'freya.sequence-cancel.v1','task_id':task_id,'plan_hash':expected_plan}))
            return {'task_id':task_id,'plan_hash':expected_plan,'status':'CANCEL_REQUESTED','replayed':existed}

    def verify(self,task_id):
        with self.workspace.task(task_id) as handle:
            plan,digest,events = self._load(handle,task_id)
            if events[-1]['state'] != 'SUCCEEDED':
                raise TaskError('EXECUTION_QUEUE_NOT_SUCCEEDED')
            checks = []
            for entry,receipt in zip(plan['entries'],self._completed(plan,events)):
                target = entry['target']
                with self.workspace.task(target['task_id']) as target_handle:
                    p,_,journal = self.sequence._load(target_handle,target['task_id'],target['plan_hash'])
                    if encoded(p) != encoded(entry['plan']) or sha256(encoded(journal)) != receipt['target_journal_hash']:
                        raise TaskError('EXECUTION_TARGET_JOURNAL_CHANGED')
                    check = self.sequence._verify_locked(target_handle,target['task_id'])
                    if sha256(encoded(check['verification'])) != receipt['verification_sha256']:
                        raise TaskError('EXECUTION_RESULT_CHANGED')
                    checks.append(check)
            return self._result(plan,digest,events,verification=checks,result_freshness='VERIFIED')

    def recover(self,task_id,expected_plan):
        if expected_plan is None:
            raise TaskError('EXPECTED_PLAN_HASH_REQUIRED')
        with self.workspace.task(task_id) as handle:
            self._load(handle,task_id,expected_plan)
        raise TaskError('EXECUTION_INSPECT_TARGETS_INDIVIDUALLY_NO_AUTOMATIC_RESUME')
