"""One inspected local replacement; completed work and source history stay intact."""
from contextlib import contextmanager
import uuid

from .sequence_continuation import Continuation
from .task_tools import TaskError, MAX_ARTIFACT_BYTES, MAX_PLAN_BYTES, decode, encoded, sha256, verify_evidence

SCHEMA = 'freya.sequence-task.v7'
SOURCE_FIELDS = {'task_id', 'plan_hash', 'journal_hash', 'cancel_sha256'}


class ChildReplacement(Continuation):
    def validate(self, plan):
        from .task_sequences import CHILDREN, _hash
        receipt = plan['replacement']
        if not isinstance(receipt, dict) or set(receipt) != {'source', 'prefix', 'failed'}:
            raise TaskError('INVALID_REPLACEMENT_RECEIPT')
        source = receipt['source']
        if (not isinstance(source, dict) or set(source) != SOURCE_FIELDS or not _hash(source['plan_hash']) or
                not _hash(source['journal_hash']) or (source['cancel_sha256'] is not None and not _hash(source['cancel_sha256']))):
            raise TaskError('INVALID_REPLACEMENT_SOURCE')
        surrogate = {**plan, 'continuation': {'source_task_id': source['task_id'], 'source_plan_hash': source['plan_hash'],
            'source_journal_hash': source['journal_hash'], 'source_cancel_sha256': source['cancel_sha256'], 'prefix': receipt['prefix']}}
        super().validate(surrogate)
        failed = receipt['failed']
        if (not isinstance(failed, dict) or set(failed) != {'child', 'journal_hash', 'state', 'artifact_sha256'} or
                not _hash(failed['journal_hash']) or failed['state'] not in ('FAILED', 'ROLLED_BACK') or
                (failed['artifact_sha256'] is not None and not _hash(failed['artifact_sha256'])) or
                (failed['state'] == 'ROLLED_BACK' and failed['artifact_sha256'] is not None)):
            raise TaskError('INVALID_REPLACED_CHILD')
        self._binding_valid(failed['child'], plan['project'])
        if CHILDREN[failed['child']['schema']] not in ('brief', 'check') or CHILDREN[plan['children'][0]['schema']] != CHILDREN[failed['child']['schema']]:
            raise TaskError('LOCAL_REPLACEMENT_REQUIRED')
        ids = [c['task_id'] for c in plan['children']] + [p['child']['task_id'] for p in receipt['prefix']]
        if failed['child']['task_id'] in [plan['task_id'], source['task_id'], *ids]:
            raise TaskError('REPLACEMENT_MEMBER_CYCLE')

    def _binding_valid(self, child, project):
        from .task_sequences import CHILDREN, _hash
        if (not isinstance(child, dict) or set(child) != {'task_id', 'plan_hash', 'schema', 'project'} or
                not _hash(child['plan_hash']) or not isinstance(child['schema'], str) or child['schema'] not in CHILDREN or
                child['project'] != project):
            raise TaskError('INVALID_REPLACEMENT_BINDING')
        self.workspace._id(child['task_id'])

    def claim(self, control, source, project):
        from .task_sequences import _hash, CHILDREN
        raw, _ = control.read('replacement.json', 4096)
        if raw is None:
            return None
        claim = decode(raw)
        if (not isinstance(claim, dict) or set(claim) != {'schema', 'source', 'candidate', 'task_id', 'plan_hash'} or
                claim['schema'] != 'freya.child-replacement-claim.v1' or encoded(claim['source']) != encoded(source) or
                not _hash(claim['plan_hash'])):
            raise TaskError('INVALID_REPLACEMENT_CLAIM')
        self._binding_valid(claim['candidate'], project)
        self.workspace._id(claim['task_id'])
        if CHILDREN[claim['candidate']['schema']] not in ('brief', 'check') or len({source['task_id'], claim['task_id'], claim['candidate']['task_id']}) != 3:
            raise TaskError('INVALID_REPLACEMENT_CLAIM')
        return claim

    @staticmethod
    def expected_claim(source, candidate, task_id, digest):
        return {'schema': 'freya.child-replacement-claim.v1', 'source': source, 'candidate': candidate,
                'task_id': task_id, 'plan_hash': digest}

    def _source(self, handle, control, task_id, expected_plan, expected_journal, *, schemas=None):
        from .task_sequences import SCHEMA, MODEL_SCHEMA, CANCELLABLE_SCHEMA, CANCELLABLE_MODEL_SCHEMA, CANCELLABLE_SCHEMAS, _hash
        if not _hash(expected_plan) or not _hash(expected_journal):
            raise TaskError('EXPECTED_SOURCE_HASHES_REQUIRED')
        plan, digest, events = self.sequence._load(handle, task_id, expected_plan)
        if plan['schema'] not in (schemas or (SCHEMA, MODEL_SCHEMA, CANCELLABLE_SCHEMA, CANCELLABLE_MODEL_SCHEMA)):
            raise TaskError('REPLACEMENT_REQUIRES_ORIGINAL_SEQUENCE')
        if sha256(encoded(events)) != expected_journal:
            raise TaskError('REPLACEMENT_SOURCE_JOURNAL_CHANGED')
        if events[-1]['state'] != 'FAILED' and not (events[-1]['state'] == 'RECOVERY_REQUIRED' and
                events[-1]['detail'].get('code') in ('INTERRUPTED_NO_AUTOMATIC_RESUME', 'CHILD_ACTION_UNCERTAIN')):
            raise TaskError('REPLACEMENT_SOURCE_NOT_STOPPED')
        count = sum(e['state'] == 'STEP_SUCCEEDED' for e in events)
        if count >= len(plan['children']) or sum(e['state'] == 'STEP_STARTED' for e in events) != count + 1:
            raise TaskError('REPLACEMENT_FAILURE_NOT_ADMITTED')
        raw, _ = control.read('cancel.json', 4096)
        if plan['schema'] in CANCELLABLE_SCHEMAS:
            self.sequence._cancel_request(control, task_id, digest)
        elif raw is not None:
            raise TaskError('UNEXPECTED_SOURCE_CANCEL_REQUEST')
        snapshot = {'task_id': task_id, 'plan_hash': digest, 'journal_hash': expected_journal,
                    'cancel_sha256': sha256(raw) if raw is not None else None}
        if self.sequence._continuation_claim(control,snapshot,plan['schema']) is not None:
            raise TaskError('REPLACEMENT_SOURCE_HAS_CONTINUATION')
        return plan, snapshot, count

    def _failed(self, member):
        from .task_sequences import CHILDREN
        backend, handle, child, state = member
        if CHILDREN[child['schema']] not in ('brief', 'check'):
            raise TaskError('LOCAL_REPLACEMENT_REQUIRED')
        plan, _, events = backend._load(handle, child['task_id'], child['plan_hash'])
        name = 'brief.md' if CHILDREN[child['schema']] == 'brief' else 'check.json'
        raw, _ = handle.read(name, MAX_ARTIFACT_BYTES)
        if state not in ('FAILED', 'ROLLED_BACK') or any(e['state'] == 'SUCCEEDED' for e in events):
            raise TaskError('FAILED_OR_RECOVERED_LOCAL_CHILD_REQUIRED')
        created = any(e['state'] == 'CREATED' for e in events)
        if state == 'ROLLED_BACK':
            if raw is not None or events[-1]['detail'].get('artifact') not in ('ABSENT', 'REMOVED'):
                raise TaskError('REPLACEMENT_RECOVERY_NOT_CONFIRMED')
        elif raw is not None:
            from .terminal_tasks import _integrity
            if CHILDREN[child['schema']] != 'check' or not created or events[-1]['detail'].get('code') != 'JSON_VALIDATION_FAILED':
                raise TaskError('REPLACEMENT_OUTPUT_NOT_OWNED')
            report, _ = _integrity(handle, events)
            if (not isinstance(report, dict) or report.get('schema') != 'freya.json-check-artifact.v1' or
                    report.get('task_id') != child['task_id'] or report.get('plan_hash') != child['plan_hash'] or
                    report.get('project') != child['project'] or report.get('authority') != 'LOCAL_JSON_CHECK_ONLY'):
                raise TaskError('REPLACEMENT_HISTORICAL_REPORT_BINDING_CHANGED')
        elif created:
            raise TaskError('REPLACEMENT_RECORDED_OUTPUT_MISSING')
        return plan, {'child': child, 'journal_hash': sha256(encoded(events)), 'state': state,
                      'artifact_sha256': sha256(raw) if raw is not None else None}

    @staticmethod
    def _intent(plan, kind):
        selection = plan.get('selection')
        selected = selection['request'] if selection is not None else None
        if kind == 'brief':
            return {'request': plan['request'], 'catalog': plan['packet']['project_registry_hash'], 'selection': selected}
        manifest = plan['manifest']
        return {'project': manifest['project'], 'catalog': manifest['catalog_hash'], 'selection': selected,
                'files': [{k: f[k] for k in ('path', 'repository', 'repository_identity')} for f in manifest['files']]}

    def _fresh(self, member, kind):
        backend, handle, child, _ = member
        plan, _, _ = backend._load(handle, child['task_id'], child['plan_hash'])
        if kind == 'brief':
            verify_evidence(self.sequence.context, plan)
        else:
            from .terminal import profile
            if encoded(plan['profile']) != encoded(profile()):
                raise TaskError('TERMINAL_PROFILE_OR_INTERPRETER_CHANGED')
            backend._current(plan)
        return plan

    @contextmanager
    def _capture(self, source_id, expected_plan, expected_journal, candidate, *, mode='prepare'):
        from .task_sequences import CHILDREN, _hash
        if not isinstance(candidate, dict) or set(candidate) != {'task_id', 'plan_hash'} or not _hash(candidate['plan_hash']):
            raise TaskError('INVALID_REPLACEMENT_CANDIDATE')
        self.workspace._id(candidate['task_id'])
        with self.workspace.task(source_id) as source_handle, self.workspace.task(source_id, control=True) as control:
            source, snapshot, count = self._source(source_handle, control, source_id, expected_plan, expected_journal)
            if candidate['task_id'] in [source_id, *[c['task_id'] for c in source['children']]]:
                raise TaskError('NEW_REPLACEMENT_CHILD_REQUIRED')
            claim = self.claim(control, snapshot, source['project'])
            if claim is not None and any(claim['candidate'][k] != candidate[k] for k in candidate):
                raise TaskError('REPLACEMENT_ALREADY_CLAIMED')
            with self.sequence._members(source['children']) as original, self.sequence._members([candidate], preparing=True) as selected:
                new = selected[0]
                if claim is not None and encoded(claim['candidate']) != encoded(new[2]):
                    raise TaskError('REPLACEMENT_CLAIM_BINDING_CHANGED')
                old_plan, failed = self._failed(original[count])
                kind = CHILDREN[failed['child']['schema']]
                new_plan, _, _ = new[0]._load(new[1], new[2]['task_id'], new[2]['plan_hash'])
                if (CHILDREN[new[2]['schema']] != kind or new[2]['project'] != source['project'] or
                        encoded(self._intent(old_plan, kind)) != encoded(self._intent(new_plan, kind))):
                    raise TaskError('REPLACEMENT_INTENT_OR_SCOPE_CHANGED')
                if any(m[3] != 'SUCCEEDED' for m in original[:count]):
                    raise TaskError('REPLACEMENT_PREFIX_NOT_SUCCEEDED')
                existing = mode == 'prepare' and claim is not None
                remaining = [new, *original[count + 1:]]
                if not existing:
                    wanted = 'SUCCEEDED' if mode == 'verify' else 'PREPARED'
                    if any(m[3] != wanted for m in remaining):
                        raise TaskError('REPLACEMENT_REQUIRES_UNTOUCHED_SUFFIX')
                    if mode != 'verify':
                        for _, handle, binding, _ in remaining:
                            name = {'brief': 'brief.md', 'check': 'check.json', 'github': 'service.json'}[CHILDREN[binding['schema']]]
                            if handle.read(name, MAX_ARTIFACT_BYTES)[0] is not None:
                                raise TaskError('REPLACEMENT_SUFFIX_HAS_OUTPUT')
                        self._fresh(new, kind)
                checks = [self._verify(m) for m in original[:count]]
                receipt = {'source': snapshot, 'failed': failed,
                           'prefix': [{'child': m[2], 'verification_sha256': sha256(encoded(c['verification']))}
                                      for m, c in zip(original[:count], checks)]}
                yield source, receipt, remaining, checks, control, claim

    @staticmethod
    def _match(plan, source, receipt, members):
        if (plan['schema'] != SCHEMA or plan['goal'] != source['goal'] or plan['project'] != source['project'] or
                encoded(plan['replacement']) != encoded(receipt) or encoded(plan['children']) != encoded([m[2] for m in members])):
            raise TaskError('REPLACEMENT_SOURCE_OR_BINDINGS_CHANGED')

    def prepare(self, source_id, expected_plan, expected_journal, candidate):
        from .task_sequences import REPLACEMENT_PROFILE, _record_sequence
        with self._capture(source_id, expected_plan, expected_journal, candidate) as (source, receipt, members, checks, control, claim):
            if claim is not None:
                with self.workspace.task(claim['task_id']) as handle:
                    plan, digest, events = self.sequence._load(handle, claim['task_id'], claim['plan_hash'])
                    self._match(plan, source, receipt, members)
                return self.sequence._result(plan['task_id'], digest, events, plan=plan, replayed=True,
                    effect='Existing replacement successor only; inspect its current state. No new actions.')
            task_id = 'task-' + uuid.uuid4().hex
            plan = {'schema': SCHEMA, 'task_id': task_id, 'vault_root': source['vault_root'], 'project': source['project'],
                    'goal': source['goal'], 'children': [m[2] for m in members], 'profile': dict(REPLACEMENT_PROFILE), 'replacement': receipt}
            self.validate(plan)
            digest = sha256(encoded(plan))
            raw = encoded({'plan': plan, 'plan_hash': digest})
            if len(raw) > MAX_PLAN_BYTES:
                raise TaskError('TASK_PLAN_BYTE_BUDGET_EXCEEDED')
            self.workspace.new(task_id)
            with self.workspace.task(task_id) as handle:
                handle.create('plan.json', raw)
                _record_sequence(handle, [], digest, 'PREPARED')
            control.create('replacement.json', encoded(self.expected_claim(receipt['source'], members[0][2], task_id, digest)))
            return self.sequence._result(task_id, digest, [{'state': 'PREPARED'}], plan=plan, verified_prefix=checks, replayed=False,
                effect='Prepared one inspected local replacement and untouched suffix; source records unchanged.')

    @contextmanager
    def members(self, plan, *, mode='run'):
        receipt = plan['replacement']
        source = receipt['source']
        candidate = {k: plan['children'][0][k] for k in ('task_id', 'plan_hash')}
        with self._capture(source['task_id'], source['plan_hash'], source['journal_hash'], candidate, mode=mode) as (root, actual, members, checks, _, claim):
            self._match(plan, root, actual, members)
            if claim != self.expected_claim(source, plan['children'][0], plan['task_id'], sha256(encoded(plan))):
                raise TaskError('REPLACEMENT_SUCCESSOR_CLAIM_CHANGED')
            yield members, checks
