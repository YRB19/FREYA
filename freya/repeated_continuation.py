"""Flat, bounded continuation lineage; completed actions are never retried."""
from contextlib import ExitStack, contextmanager
import uuid

from .sequence_continuation import Continuation
from .task_tools import TaskError, MAX_ARTIFACT_BYTES, encoded, sha256


MAX_SOURCES = 4
SNAPSHOT_FIELDS = {'task_id', 'plan_hash', 'journal_hash', 'cancel_sha256'}


class RepeatedContinuation(Continuation):
    def validate(self, plan):
        from .task_sequences import _hash
        receipt = plan['continuation']
        if not isinstance(receipt, dict) or set(receipt) != {'sources', 'prefix'}:
            raise TaskError('INVALID_REPEATED_CONTINUATION')
        sources = receipt['sources']
        if not isinstance(sources, list) or not 1 <= len(sources) <= MAX_SOURCES:
            raise TaskError('CONTINUATION_DEPTH_LIMIT')
        for source in sources:
            if (not isinstance(source, dict) or set(source) != SNAPSHOT_FIELDS or
                    not _hash(source['plan_hash']) or not _hash(source['journal_hash']) or
                    (source['cancel_sha256'] is not None and not _hash(source['cancel_sha256']))):
                raise TaskError('INVALID_CONTINUATION_SOURCE')
            self.workspace._id(source['task_id'])
        last = sources[-1]
        surrogate = {**plan, 'continuation': {
            'source_task_id': last['task_id'], 'source_plan_hash': last['plan_hash'],
            'source_journal_hash': last['journal_hash'], 'source_cancel_sha256': last['cancel_sha256'],
            'prefix': receipt['prefix']}}
        super().validate(surrogate)
        ids = [s['task_id'] for s in sources]
        children = plan['children'] + [p['child'] for p in receipt['prefix']]
        if len(set(ids)) != len(ids) or plan['task_id'] in ids or set(ids) & {c['task_id'] for c in children}:
            raise TaskError('CONTINUATION_LINEAGE_CYCLE')

    @staticmethod
    def _v5_snapshot(receipt):
        return {'task_id': receipt['source_task_id'], 'plan_hash': receipt['source_plan_hash'],
                'journal_hash': receipt['source_journal_hash'], 'cancel_sha256': receipt['source_cancel_sha256']}

    def _load_source(self, stack, task_id, expected_plan, expected_journal):
        from .task_sequences import CANCELLABLE_SCHEMAS, ALL_REPLACEMENT_SCHEMAS, REPLACEMENT_CONTINUATION_SCHEMA, POST_REPLACEMENT_CONTINUATION_SCHEMA, CLAIMED_CONTINUATION_SCHEMA, _hash
        if not _hash(expected_plan) or not _hash(expected_journal):
            raise TaskError('EXPECTED_SOURCE_HASHES_REQUIRED')
        handle = stack.enter_context(self.workspace.task(task_id))
        control = stack.enter_context(self.workspace.task(task_id, control=True))
        plan, digest, events = self.sequence._load(handle, task_id, expected_plan)
        if plan["schema"] == CLAIMED_CONTINUATION_SCHEMA:
            raise TaskError("CLAIMED_CONTINUATION_POLICY_REQUIRED")
        if plan["schema"] in (*ALL_REPLACEMENT_SCHEMAS, REPLACEMENT_CONTINUATION_SCHEMA, POST_REPLACEMENT_CONTINUATION_SCHEMA):
            raise TaskError("REPLACEMENT_CONTINUATION_REFUSED")
        if sha256(encoded(events)) != expected_journal:
            raise TaskError('SOURCE_JOURNAL_CHANGED')
        if events[-1]['state'] != 'CANCELLED' and not (events[-1]['state'] == 'RECOVERY_REQUIRED' and
                events[-1]['detail'].get('code') == 'INTERRUPTED_NO_AUTOMATIC_RESUME'):
            raise TaskError('SOURCE_NOT_SAFELY_STOPPED')
        raw, _ = control.read('cancel.json', 4096)
        if plan['schema'] in CANCELLABLE_SCHEMAS:
            self.sequence._cancel_request(control, task_id, digest)
            if events[-1]['state'] == 'CANCELLED' and raw is None:
                raise TaskError('SOURCE_CANCEL_REQUEST_MISSING')
        elif raw is not None:
            raise TaskError('UNEXPECTED_SOURCE_CANCEL_REQUEST')
        snapshot = {'task_id': task_id, 'plan_hash': digest, 'journal_hash': expected_journal,
                    'cancel_sha256': sha256(raw) if raw is not None else None}
        if self.sequence._continuation_claim(control,snapshot,plan['schema']) is not None:
            raise TaskError('CLAIMED_CONTINUATION_POLICY_REQUIRED')
        if self.sequence.replacement.claim(control,snapshot,plan['project']) is not None:
            raise TaskError('CONTINUATION_SOURCE_ALREADY_REPLACED')
        return plan, events, snapshot

    @contextmanager
    def _capture(self, source_id, expected_plan, expected_journal, *, receipt=None, mode='prepare'):
        from .task_sequences import CONTINUATION_SCHEMA, REPEATED_SCHEMA, CHILDREN
        with ExitStack() as stack:
            latest = self._load_source(stack, source_id, expected_plan, expected_journal)
            source = latest[0]
            if source['schema'] == CONTINUATION_SCHEMA:
                previous = [self._v5_snapshot(source['continuation'])]
            elif source['schema'] == REPEATED_SCHEMA:
                previous = source['continuation']['sources']
            else:
                previous = []
            ids = [s['task_id'] for s in previous] + [source_id]
            if len(ids) > MAX_SOURCES:
                raise TaskError('CONTINUATION_DEPTH_LIMIT')
            if len(set(ids)) != len(ids):
                raise TaskError('CONTINUATION_LINEAGE_CYCLE')
            ancestors = {}
            for snapshot in reversed(previous):
                item = self._load_source(stack, snapshot['task_id'], snapshot['plan_hash'], snapshot['journal_hash'])
                if encoded(item[2]) != encoded(snapshot):
                    raise TaskError('CONTINUATION_ANCESTOR_CHANGED')
                ancestors[snapshot['task_id']] = item
            lineage = [ancestors[s['task_id']] for s in previous] + [latest]
            snapshots = [item[2] for item in lineage]
            root = lineage[0][0]
            if root['schema'] in (CONTINUATION_SCHEMA, REPEATED_SCHEMA):
                raise TaskError('CONTINUATION_ROOT_REQUIRED')
            original = root['children']
            starts = []
            for index, (plan, events, _) in enumerate(lineage):
                start = 0
                if index:
                    prior = plan.get('continuation')
                    if plan['schema'] == CONTINUATION_SCHEMA:
                        if index != 1 or encoded(self._v5_snapshot(prior)) != encoded(snapshots[0]):
                            raise TaskError('CONTINUATION_SOURCE_LINK_MISMATCH')
                    elif plan['schema'] == REPEATED_SCHEMA:
                        if encoded(prior['sources']) != encoded(snapshots[:index]):
                            raise TaskError('CONTINUATION_SOURCE_LINK_MISMATCH')
                    else:
                        raise TaskError('CONTINUATION_SOURCE_LINK_MISMATCH')
                    start = len(prior['prefix'])
                    if encoded([p['child'] for p in prior['prefix']]) != encoded(original[:start]):
                        raise TaskError('CONTINUATION_PREFIX_BINDING_MISMATCH')
                if (plan['project'] != root['project'] or plan['goal'] != root['goal'] or
                        encoded(plan['children']) != encoded(original[start:])):
                    raise TaskError('CONTINUATION_SUFFIX_BINDING_MISMATCH')
                starts.append(start)
            members = stack.enter_context(self.sequence._members(original))
            if receipt is None:
                count = 0
                while count < len(members) and members[count][3] == 'SUCCEEDED':
                    count += 1
            else:
                count = len(receipt['prefix'])
            if count >= len(members):
                raise TaskError('NO_REMAINING_SEQUENCE_WORK')
            # Each next prefix must end at its source's durable success count,
            # or at the one admitted child whose success receipt was interrupted.
            # Current child success alone cannot authorize skipping a step.
            for index, (_, events, _) in enumerate(lineage):
                completed = sum(e['state'] == 'STEP_SUCCEEDED' for e in events)
                admitted = sum(e['state'] == 'STEP_STARTED' for e in events) > completed
                boundary = starts[index + 1] if index + 1 < len(starts) else count
                lower = starts[index] + completed
                if boundary not in ({lower, lower + 1} if admitted else {lower}):
                    raise TaskError('CONTINUATION_PREFIX_NOT_ATTESTED')
            wanted = 'SUCCEEDED' if mode == 'verify' else 'PREPARED'
            if any(m[3] != 'SUCCEEDED' for m in members[:count]) or any(m[3] != wanted for m in members[count:]):
                raise TaskError('CONTINUATION_REQUIRES_VERIFIED_PREFIX_AND_UNTOUCHED_SUFFIX')
            if mode != 'verify':
                for _, handle, binding, _ in members[count:]:
                    name = {'brief': 'brief.md', 'check': 'check.json', 'github': 'service.json'}[CHILDREN[binding['schema']]]
                    if handle.read(name, MAX_ARTIFACT_BYTES)[0] is not None:
                        raise TaskError('CONTINUATION_SUFFIX_HAS_OUTPUT')
            checks = [self._verify(m) for m in members[:count]]
            prefix = [{'child': m[2], 'verification_sha256': sha256(encoded(c['verification']))}
                      for m, c in zip(members[:count], checks)]
            for plan, _, _ in lineage[1:]:
                saved = plan['continuation']['prefix']
                if encoded(saved) != encoded(prefix[:len(saved)]):
                    raise TaskError('CONTINUATION_ANCESTOR_PREFIX_CHANGED')
            actual = {'sources': snapshots, 'prefix': prefix}
            if receipt is not None and encoded(actual) != encoded(receipt):
                raise TaskError('CONTINUATION_SOURCE_OR_PREFIX_CHANGED')
            yield root, actual, members[count:], checks

    def prepare(self, source_id, expected_plan, expected_journal):
        from .task_sequences import REPEATED_SCHEMA, REPEATED_PROFILE, _record_sequence
        with self._capture(source_id, expected_plan, expected_journal) as (root, receipt, members, checks):
            task_id = 'task-' + uuid.uuid4().hex
            plan = {'schema': REPEATED_SCHEMA, 'task_id': task_id, 'vault_root': root['vault_root'],
                    'project': root['project'], 'goal': root['goal'], 'children': [m[2] for m in members],
                    'profile': dict(REPEATED_PROFILE), 'continuation': receipt}
            self.validate(plan)
            digest = sha256(encoded(plan))
            self.workspace.new(task_id)
            with self.workspace.task(task_id) as handle:
                handle.create('plan.json', encoded({'plan': plan, 'plan_hash': digest}))
                _record_sequence(handle, [], digest, 'PREPARED')
        return self.sequence._result(task_id, digest, [{'state': 'PREPARED'}], plan=plan, verified_prefix=checks,
                                     effect='Prepared bounded inspected continuation; source records unchanged.')

    @contextmanager
    def members(self, plan, *, mode='run'):
        receipt = plan['continuation']
        last = receipt['sources'][-1]
        with self._capture(last['task_id'], last['plan_hash'], last['journal_hash'],
                           receipt=receipt, mode=mode) as (root, _, members, checks):
            if (root['goal'] != plan['goal'] or root['project'] != plan['project'] or
                    encoded([m[2] for m in members]) != encoded(plan['children'])):
                raise TaskError('CONTINUATION_SUFFIX_BINDING_MISMATCH')
            yield members, checks
