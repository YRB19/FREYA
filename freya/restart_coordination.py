"""Publish bounded continuation previews; never execute their child work."""
import uuid

from .project_context import ContextError
from .projects import ProjectError
from .task_selection import _text
from .task_tools import TaskError, MAX_PLAN_BYTES, decode, encoded, sha256
from .tasks import _events, _record
from .replacement_continuation import SCHEMA as REPLACEMENT_CONTINUATION
from .post_replacement_continuation import SCHEMA as POST_REPLACEMENT_CONTINUATION
from .claimed_continuation import SCHEMA as CLAIMED_CONTINUATION

SCHEMA = 'freya.restart-task.v1'
PROFILE = {'max_sources':3, 'max_successor_publications':3, 'max_prefix_verifications':6,
           'child_actions':0, 'model_calls':0, 'canonical_operations':0, 'remote_writes':0,
           'interruption_policy':'RESUME_IDEMPOTENT_PREVIEW_PUBLICATION_ONLY',
           'failure_policy':'STOP', 'cancellation':'BETWEEN_PUBLICATION_ADMISSIONS'}
TRANSITIONS = {'PREPARED':{'STARTED','CANCELLED'}, 'STARTED':{'STEP_STARTED','CANCELLED'},
               'STEP_STARTED':{'STEP_PUBLISHED','FAILED'}, 'STEP_PUBLISHED':{'STEP_STARTED','SUCCEEDED','CANCELLED'},
               'SUCCEEDED':set(), 'FAILED':set(), 'CANCELLED':set()}


class RestartCoordinator:
    def __init__(self, runner):
        self.runner = runner
        self.sequence = runner.sequence
        self.workspace = self.sequence.workspace

    def _guard(self, schema):
        if schema == CLAIMED_CONTINUATION:
            return self.sequence.claimed_continuation
        if schema == REPLACEMENT_CONTINUATION:
            return self.sequence.replacement_continuation
        if schema == POST_REPLACEMENT_CONTINUATION:
            return self.sequence.post_replacement_continuation
        raise TaskError('RESTART_REQUIRES_CLAIMED_CONTINUATION_POLICY')

    def _snapshot(self, source, *, cancellation):
        from .task_sequences import _hash
        fields = {'task_id','plan_hash','journal_hash'} | ({'cancel_sha256'} if cancellation else set())
        if (not isinstance(source, dict) or set(source) != fields or not _hash(source['plan_hash']) or
                not _hash(source['journal_hash']) or (cancellation and source['cancel_sha256'] is not None and not _hash(source['cancel_sha256']))):
            raise TaskError('INVALID_RESTART_SOURCE')
        self.workspace._id(source['task_id'])

    def _validate(self, plan):
        if (not isinstance(plan, dict) or set(plan) != {'schema','task_id','vault_root','profile','entries'} or
                plan['schema'] != SCHEMA or plan['vault_root'] != str(self.sequence.context.root) or
                encoded(plan['profile']) != encoded(PROFILE) or not isinstance(plan['entries'], list) or
                not 1 <= len(plan['entries']) <= PROFILE['max_sources']):
            raise TaskError('INVALID_RESTART_PLAN')
        self.workspace._id(plan['task_id'])
        ids = [plan['task_id']]
        for entry in plan['entries']:
            if not isinstance(entry, dict) or set(entry) != {'source','preview'}:
                raise TaskError('INVALID_RESTART_ENTRY')
            self._snapshot(entry['source'], cancellation=True)
            ids.append(entry['source']['task_id'])
            p = entry['preview']
            if (not isinstance(p, dict) or set(p) != {'schema','vault_root','project','goal','children','profile','continuation'} or
                    p['vault_root'] != plan['vault_root'] or not _text(p['project'],80) or not _text(p['goal'],2000) or
                    p['goal'] != p['goal'].strip() or not isinstance(p['children'],list) or not 1 <= len(p['children']) <= 3):
                raise TaskError('INVALID_RESTART_PREVIEW')
            guard = self._guard(p['schema'])
            if encoded(p['profile']) != encoded(guard._profile()):
                raise TaskError('INVALID_RESTART_PREVIEW_PROFILE')
            for child in p['children']:
                self.sequence.replacement._binding_valid(child,p['project'])
            guard.validate({'task_id':plan['task_id'], **p})
            if encoded(entry['source']) != encoded(p['continuation']['sources'][-1]):
                raise TaskError('RESTART_SOURCE_PREVIEW_MISMATCH')
        if len(set(ids)) != len(ids):
            raise TaskError('DUPLICATE_RESTART_SOURCE')

    @staticmethod
    def _step(plan, index):
        return {'index':index, 'entry_sha256':sha256(encoded(plan['entries'][index]))}

    def _load(self, handle, task_id, expected=None):
        from .task_sequences import _hash
        raw,_ = handle.read('plan.json',MAX_PLAN_BYTES)
        record = decode(raw) if raw is not None else None
        if (not isinstance(record,dict) or set(record) != {'plan','plan_hash'} or not _hash(record['plan_hash']) or
                (expected is not None and expected != record['plan_hash']) or sha256(encoded(record['plan'])) != record['plan_hash']):
            raise TaskError('TASK_PLAN_HASH_MISMATCH')
        plan,digest = record['plan'],record['plan_hash']
        self._validate(plan)
        if plan['task_id'] != task_id:
            raise TaskError('INVALID_RESTART_PLAN')
        events = _events(handle,digest,TRANSITIONS)
        count,active,targets = 0,False,set()
        forbidden = {task_id, *[e['source']['task_id'] for e in plan['entries']]}
        for entry in plan['entries']:
            preview = entry['preview'];receipt = preview['continuation']
            forbidden.update(c['task_id'] for c in preview['children'])
            forbidden.update(p['child']['task_id'] for p in receipt['prefix'])
            forbidden.update(s['task_id'] for s in receipt['sources'] + receipt.get('prior_sources',[]))
        for event in events:
            state,detail = event['state'],event['detail']
            if type(event['seq']) is not int or not isinstance(event['time'],str) or len(event['time']) > 80:
                raise TaskError('INVALID_RESTART_JOURNAL')
            if state == 'STEP_STARTED':
                if active or count >= len(plan['entries']) or encoded(detail) != encoded(self._step(plan,count)):
                    raise TaskError('INVALID_RESTART_ADMISSION')
                active = True
            elif state == 'STEP_PUBLISHED':
                if (not active or set(detail) != {'index','entry_sha256','task_id','plan_hash'} or
                        encoded({k:detail[k] for k in ('index','entry_sha256')}) != encoded(self._step(plan,count)) or
                        not _hash(detail['plan_hash'])):
                    raise TaskError('INVALID_RESTART_PUBLICATION')
                self.workspace._id(detail['task_id'])
                if detail['task_id'] in forbidden | targets:
                    raise TaskError('INVALID_RESTART_PUBLICATION')
                targets.add(detail['task_id']);count,active = count+1,False
            elif state == 'FAILED':
                if not active or encoded(detail) != encoded({**self._step(plan,count),'code':'RESTART_PREVIEW_UNAVAILABLE'}):
                    raise TaskError('INVALID_RESTART_FAILURE')
            elif detail or (state == 'CANCELLED' and active) or (state == 'SUCCEEDED' and (active or count != len(plan['entries']))):
                raise TaskError('INVALID_RESTART_JOURNAL')
        return plan,digest,events

    @staticmethod
    def _publications(events):
        return [{k:e['detail'][k] for k in ('index','task_id','plan_hash')} for e in events if e['state']=='STEP_PUBLISHED']

    def _result(self, task_plan, digest, journal, **extra):
        return {'task_id':task_plan['task_id'],'plan_hash':digest,'status':journal[-1]['state'],
                'authority':'CONTINUATION_PREVIEW_PUBLICATION_ONLY','publications':self._publications(journal),
                'child_actions':0,'canonical_operations':0,'remote_writes':0,'model_called':False,
                'effect':'Inspect each published continuation and its hash before running child work.', **extra}

    def prepare(self, sources):
        if not isinstance(sources,list) or not 1 <= len(sources) <= PROFILE['max_sources']:
            raise TaskError('RESTART_SOURCE_LIMIT')
        for source in sources:
            self._snapshot(source,cancellation=False)
        if len({s['task_id'] for s in sources}) != len(sources):
            raise TaskError('DUPLICATE_RESTART_SOURCE')
        from .task_sequences import REPLACEMENT_SCHEMAS, REPLACEMENT_CONTINUATION_SCHEMA, CONTINUED_REPLACEMENT_SCHEMA, POST_REPLACEMENT_CONTINUATION_SCHEMA, SCHEMA as ORIGINAL, MODEL_SCHEMA, CANCELLABLE_SCHEMA, CANCELLABLE_MODEL_SCHEMA, CONTINUATION_SCHEMA, REPEATED_SCHEMA
        entries = []
        for source in sources:
            with self.workspace.task(source['task_id']) as handle:
                original,_,_ = self.sequence._load(handle,source['task_id'],source['plan_hash'])
            if original['schema'] in (ORIGINAL, MODEL_SCHEMA, CANCELLABLE_SCHEMA, CANCELLABLE_MODEL_SCHEMA, CONTINUATION_SCHEMA, REPEATED_SCHEMA, CLAIMED_CONTINUATION):
                guard = self.sequence.claimed_continuation
            elif original['schema'] in (*REPLACEMENT_SCHEMAS,REPLACEMENT_CONTINUATION_SCHEMA):
                guard = self.sequence.replacement_continuation
            elif original['schema'] in (CONTINUED_REPLACEMENT_SCHEMA,POST_REPLACEMENT_CONTINUATION_SCHEMA):
                guard = self.sequence.post_replacement_continuation
            else:
                raise TaskError('RESTART_REQUIRES_CLAIMED_CONTINUATION_POLICY')
            with guard._capture(source['task_id'],source['plan_hash'],source['journal_hash']) as (anchor,receipt,members,_,_,_,existing):
                if existing is not None:
                    raise TaskError('RESTART_SOURCE_ALREADY_HAS_SUCCESSOR')
                entries.append({'source':receipt['sources'][-1], 'preview':guard._preview(anchor,receipt,members)})
        plan = {'schema':SCHEMA,'task_id':'task-'+uuid.uuid4().hex,'vault_root':str(self.sequence.context.root),
                'profile':dict(PROFILE),'entries':entries}
        self._validate(plan)
        digest = sha256(encoded(plan));raw = encoded({'plan':plan,'plan_hash':digest})
        if len(raw) > MAX_PLAN_BYTES:
            raise TaskError('TASK_PLAN_BYTE_BUDGET_EXCEEDED')
        self.workspace.new(plan['task_id'])
        with self.workspace.task(plan['task_id']) as handle:
            handle.create('plan.json',raw)
            _record(handle,[],digest,'PREPARED',transitions=TRANSITIONS)
        return self._result(plan,digest,[{'state':'PREPARED'}],plan=plan)

    def _publish(self, entry):
        source,preview = entry['source'],entry['preview']
        result = self._guard(preview['schema']).prepare(source['task_id'],source['plan_hash'],source['journal_hash'],expected_preview=preview)
        target = result['plan']
        if (encoded({k:v for k,v in target.items() if k != 'task_id'}) != encoded(preview) or
                target['task_id'] != result['task_id'] or sha256(encoded(target)) != result['plan_hash']):
            raise TaskError('RESTART_PUBLICATION_BINDING_CHANGED')
        return {k:result[k] for k in ('task_id','plan_hash')}

    def run(self, task_id, expected_plan):
        if expected_plan is None:
            raise TaskError('EXPECTED_PLAN_HASH_REQUIRED')
        with self.workspace.task(task_id) as handle:
            plan,digest,events = self._load(handle,task_id,expected_plan)
            if events[-1]['state'] in ('SUCCEEDED','FAILED','CANCELLED'):
                return self._result(plan,digest,events,replayed=True,source_freshness='NOT_CHECKED')
            if events[-1]['state']=='PREPARED':
                with self.workspace.task(task_id,control=True) as control:
                    if self.sequence._cancel_request(control,task_id,digest):
                        _record(handle,events,digest,'CANCELLED',transitions=TRANSITIONS)
                        return self._result(plan,digest,events)
                    _record(handle,events,digest,'STARTED',transitions=TRANSITIONS)
            for index in range(len(self._publications(events)),len(plan['entries'])):
                step = self._step(plan,index)
                if events[-1]['state'] != 'STEP_STARTED':
                    with self.workspace.task(task_id,control=True) as control:
                        if self.sequence._cancel_request(control,task_id,digest):
                            _record(handle,events,digest,'CANCELLED',transitions=TRANSITIONS)
                            return self._result(plan,digest,events)
                        _record(handle,events,digest,'STEP_STARTED',transitions=TRANSITIONS,**step)
                try:
                    target = self._publish(plan['entries'][index])
                except (TaskError,ContextError,ProjectError):
                    _record(handle,events,digest,'FAILED',transitions=TRANSITIONS,**step,code='RESTART_PREVIEW_UNAVAILABLE')
                    return self._result(plan,digest,events)
                _record(handle,events,digest,'STEP_PUBLISHED',transitions=TRANSITIONS,**step,**target)
            _record(handle,events,digest,'SUCCEEDED',transitions=TRANSITIONS)
            return self._result(plan,digest,events,replayed=False)

    def inspect(self, task_id):
        with self.workspace.task(task_id) as handle, self.workspace.task(task_id,control=True) as control:
            plan,digest,events = self._load(handle,task_id)
            cancellation = self.sequence._cancel_request(control,task_id,digest)
            return self._result(plan,digest,events,plan=plan,events=events,journal_hash=sha256(encoded(events)),
                                cancellation_requested=cancellation,source_freshness='NOT_CHECKED')

    def reconcile(self, task_id):
        result = self.inspect(task_id)
        state = result['status']
        result['next_step'] = ('HISTORICAL_PREVIEWS_NOT_REVERIFIED' if state=='SUCCEEDED' else
            'TERMINAL_BATCH_REVIEW_REQUIRED' if state in ('FAILED','CANCELLED') else
            'CANCEL_REQUEST_PENDING' if result['cancellation_requested'] and state!='STEP_STARTED' else
            'IDEMPOTENT_PUBLICATION_MAY_RESUME' if state!='PREPARED' else 'PREPARED_NOT_STARTED')
        result['lineage_validation'] = 'NOT_CHECKED'
        return result

    def cancel(self, task_id, expected_plan):
        with self.workspace.task(task_id,control=True) as control:
            # Read only the immutable plan here; the running batch owns its journal lease.
            raw,_ = control.read('plan.json',MAX_PLAN_BYTES);record = decode(raw) if raw is not None else None
            if (not isinstance(record,dict) or set(record) != {'plan','plan_hash'} or
                    expected_plan is None or record['plan_hash'] != expected_plan or sha256(encoded(record['plan'])) != expected_plan):
                raise TaskError('TASK_PLAN_HASH_MISMATCH')
            self._validate(record['plan'])
            if record['plan']['task_id'] != task_id:
                raise TaskError('INVALID_RESTART_PLAN')
            existed = self.sequence._cancel_request(control,task_id,expected_plan)
            if not existed:
                control.create('cancel.json',encoded({'schema':'freya.sequence-cancel.v1','task_id':task_id,'plan_hash':expected_plan}))
            return {'task_id':task_id,'plan_hash':expected_plan,'status':'CANCEL_REQUESTED','replayed':existed,'child_actions':0}

    def verify(self, task_id):
        with self.workspace.task(task_id) as handle:
            plan,digest,events = self._load(handle,task_id)
            if events[-1]['state']!='SUCCEEDED':
                raise TaskError('RESTART_NOT_SUCCEEDED')
            checks = []
            for entry,published in zip(plan['entries'],self._publications(events)):
                source,preview = entry['source'],entry['preview'];guard = self._guard(preview['schema'])
                with guard._capture(source['task_id'],source['plan_hash'],source['journal_hash']) as (anchor,receipt,members,_,_,_,existing):
                    if (encoded(guard._preview(anchor,receipt,members)) != encoded(preview) or existing is None or
                            existing[0]['task_id'] != published['task_id'] or existing[1] != published['plan_hash']):
                        raise TaskError('RESTART_PUBLICATION_BINDING_CHANGED')
                    checks.append({**published,'successor_state':existing[2][-1]['state'],
                                   'publication':'VERIFIED','child_results':'NOT_VERIFIED'})
            return self._result(plan,digest,events,verification=checks)

    def recover(self, task_id, expected_plan):
        with self.workspace.task(task_id) as handle:
            self._load(handle,task_id,expected_plan)
        raise TaskError('RESTART_HAS_NO_RECOVERABLE_ARTIFACT')
