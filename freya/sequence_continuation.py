"""New inspected work from an unchanged stopped sequence, never an action retry."""
from contextlib import contextmanager
import uuid
from .task_tools import TaskError, MAX_ARTIFACT_BYTES, encoded, sha256


class Continuation:
    def __init__(self, sequence):
        self.sequence = sequence
        self.workspace = sequence.workspace

    def validate(self, plan):
        from .task_sequences import CHILDREN, _hash
        receipt = plan['continuation']
        fields = {'source_task_id','source_plan_hash','source_journal_hash','source_cancel_sha256','prefix'}
        if (not isinstance(receipt,dict) or set(receipt)!=fields or
                not _hash(receipt['source_plan_hash']) or not _hash(receipt['source_journal_hash']) or
                (receipt['source_cancel_sha256'] is not None and not _hash(receipt['source_cancel_sha256'])) or
                not isinstance(receipt['prefix'],list) or not 0 <= len(receipt['prefix']) <= 2):
            raise TaskError('INVALID_CONTINUATION_RECEIPT')
        self.workspace._id(receipt['source_task_id'])
        children = list(plan['children'])
        for item in receipt['prefix']:
            if not isinstance(item,dict) or set(item)!={'child','verification_sha256'} or not _hash(item['verification_sha256']):
                raise TaskError('INVALID_CONTINUATION_PREFIX')
            child=item['child']
            if (not isinstance(child,dict) or set(child)!={'task_id','plan_hash','schema','project'} or
                    not _hash(child['plan_hash']) or not isinstance(child['schema'],str) or child['schema'] not in CHILDREN or child['project']!=plan['project']):
                raise TaskError('INVALID_CONTINUATION_PREFIX')
            self.workspace._id(child['task_id']);children.append(child)
        ids=[c['task_id'] for c in children]
        if not 2 <= len(children) <= 3 or len(set(ids))!=len(ids) or plan['task_id'] in ids or receipt['source_task_id'] in [plan['task_id'],*ids]:
            raise TaskError('INVALID_CONTINUATION_MEMBERS')

    def _verify(self, member):
        backend,handle,child,state=member
        if state!='SUCCEEDED':raise TaskError('CONTINUATION_PREFIX_NOT_SUCCEEDED')
        result=backend._verify_locked(handle,child['task_id'])
        if result['status']!='SUCCEEDED' or result['task_id']!=child['task_id'] or result['plan_hash']!=child['plan_hash']:
            raise TaskError('CONTINUATION_VERIFICATION_BINDING_MISMATCH')
        return {'task_id':child['task_id'],'plan_hash':child['plan_hash'],'verification':result['verification']}

    @contextmanager
    def _capture(self, source_id, expected_plan, expected_journal, *, receipt=None, mode='prepare'):
        from .task_sequences import SCHEMA, MODEL_SCHEMA, CANCELLABLE_SCHEMA, CANCELLABLE_MODEL_SCHEMA, CHILDREN, _hash
        if not _hash(expected_plan) or not _hash(expected_journal):raise TaskError('EXPECTED_SOURCE_HASHES_REQUIRED')
        with self.workspace.task(source_id) as source_handle, self.workspace.task(source_id,control=True) as control:
            source,digest,events=self.sequence._load(source_handle,source_id,expected_plan)
            if source['schema'] not in (SCHEMA,MODEL_SCHEMA,CANCELLABLE_SCHEMA,CANCELLABLE_MODEL_SCHEMA):
                raise TaskError('NESTED_CONTINUATION_REFUSED')
            if sha256(encoded(events))!=expected_journal:raise TaskError('SOURCE_JOURNAL_CHANGED')
            state=events[-1]['state']
            if state!='CANCELLED' and not (state=='RECOVERY_REQUIRED' and events[-1]['detail'].get('code')=='INTERRUPTED_NO_AUTOMATIC_RESUME'):
                raise TaskError('SOURCE_NOT_SAFELY_STOPPED')
            raw,_=control.read('cancel.json',4096)
            if source['schema'] in (CANCELLABLE_SCHEMA,CANCELLABLE_MODEL_SCHEMA):
                self.sequence._cancel_request(control,source_id,digest)
                if state=='CANCELLED' and raw is None:raise TaskError('SOURCE_CANCEL_REQUEST_MISSING')
            elif raw is not None:raise TaskError('UNEXPECTED_SOURCE_CANCEL_REQUEST')
            cancel_hash=sha256(raw) if raw is not None else None
            snapshot={'task_id':source_id,'plan_hash':digest,'journal_hash':expected_journal,'cancel_sha256':cancel_hash}
            if self.sequence._continuation_claim(control,snapshot,source['schema']) is not None:
                raise TaskError('CLAIMED_CONTINUATION_POLICY_REQUIRED')
            if self.sequence.replacement.claim(control,snapshot,source['project']) is not None:
                raise TaskError('CONTINUATION_SOURCE_ALREADY_REPLACED')
            completed=sum(e['state']=='STEP_SUCCEEDED' for e in events)
            admitted=sum(e['state']=='STEP_STARTED' for e in events)>completed
            with self.sequence._members(source['children']) as members:
                if receipt is None:
                    count=completed+int(admitted and members[completed][3]=='SUCCEEDED')
                else:
                    count=len(receipt['prefix'])
                    if count not in ({completed,completed+1} if admitted else {completed}):raise TaskError('CONTINUATION_PREFIX_NOT_ATTESTED')
                if count>=len(members):raise TaskError('NO_REMAINING_SEQUENCE_WORK')
                wanted='SUCCEEDED' if mode=='verify' else 'PREPARED'
                if any(m[3]!='SUCCEEDED' for m in members[:count]) or any(m[3]!=wanted for m in members[count:]):
                    raise TaskError('CONTINUATION_REQUIRES_VERIFIED_PREFIX_AND_UNTOUCHED_SUFFIX')
                if mode!='verify':
                    for _,handle,binding,_ in members[count:]:
                        name={'brief':'brief.md','check':'check.json','github':'service.json'}[CHILDREN[binding['schema']]]
                        if handle.read(name,MAX_ARTIFACT_BYTES)[0] is not None:raise TaskError('CONTINUATION_SUFFIX_HAS_OUTPUT')
                checks=[self._verify(m) for m in members[:count]]
                actual={'source_task_id':source_id,'source_plan_hash':digest,'source_journal_hash':expected_journal,'source_cancel_sha256':cancel_hash,
                        'prefix':[{'child':m[2],'verification_sha256':sha256(encoded(c['verification']))} for m,c in zip(members[:count],checks)]}
                if receipt is not None and encoded(actual)!=encoded(receipt):raise TaskError('CONTINUATION_SOURCE_OR_PREFIX_CHANGED')
                yield source,actual,members[count:],checks

    def prepare(self, source_id, expected_plan, expected_journal):
        from .task_sequences import CONTINUATION_SCHEMA, CONTINUATION_PROFILE, _record_sequence
        with self._capture(source_id,expected_plan,expected_journal) as (source,receipt,members,checks):
            task_id='task-'+uuid.uuid4().hex
            plan={'schema':CONTINUATION_SCHEMA,'task_id':task_id,'vault_root':source['vault_root'],'project':source['project'],'goal':source['goal'],
                  'children':[m[2] for m in members],'profile':dict(CONTINUATION_PROFILE),'continuation':receipt}
            self.validate(plan);digest=sha256(encoded(plan));self.workspace.new(task_id)
            with self.workspace.task(task_id) as handle:
                handle.create('plan.json',encoded({'plan':plan,'plan_hash':digest}));_record_sequence(handle,[],digest,'PREPARED')
        return self.sequence._result(task_id,digest,[{'state':'PREPARED'}],plan=plan,verified_prefix=checks,
            effect='Prepared untouched suffix; inspect the new plan hash before running. Source records unchanged.')

    @contextmanager
    def members(self, plan, *, mode='run'):
        receipt=plan['continuation']
        with self._capture(receipt['source_task_id'],receipt['source_plan_hash'],receipt['source_journal_hash'],receipt=receipt,mode=mode) as (source,actual,members,checks):
            if source['goal']!=plan['goal'] or source['project']!=plan['project'] or encoded([m[2] for m in members])!=encoded(plan['children']):
                raise TaskError('CONTINUATION_SUFFIX_BINDING_MISMATCH')
            yield members,checks

    def verify(self, plan):
        with self.members(plan,mode='verify') as (members,checks):
            return checks+[self._verify(m) for m in members]
