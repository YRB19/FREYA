"""Inspected untouched work after a safely stopped replacement chain."""
from contextlib import ExitStack, contextmanager
import uuid

from .repeated_continuation import RepeatedContinuation
from .task_tools import TaskError, MAX_PLAN_BYTES, MAX_ARTIFACT_BYTES, decode, encoded, sha256

SCHEMA = 'freya.sequence-task.v9'
MAX_SOURCES = 4


class ReplacementContinuation(RepeatedContinuation):
    schema = SCHEMA

    @staticmethod
    def _anchor_schemas():
        from .task_sequences import REPLACEMENT_SCHEMAS
        return REPLACEMENT_SCHEMAS

    def _check_depth(self, anchor, count):
        if count > MAX_SOURCES:
            raise TaskError('CONTINUATION_DEPTH_LIMIT')

    @staticmethod
    def _receipt(anchor, snapshots, prefix):
        return {'sources':snapshots, 'prefix':prefix}

    @staticmethod
    def _profile():
        from .task_sequences import REPLACEMENT_CONTINUATION_PROFILE
        return REPLACEMENT_CONTINUATION_PROFILE

    def _previous(self, plan):
        return plan['continuation']['sources'] if plan['schema'] == self.schema else []

    def _matches_sources(self, plan, anchor, snapshots):
        return (plan['schema'] == self.schema and encoded(plan['continuation']) ==
                encoded(self._receipt(anchor, snapshots, plan['continuation']['prefix'])))

    def _check_successor(self, snapshot, claim, successor, successor_plan, source_plan):
        if claim != self.expected_claim(snapshot, successor['task_id'], successor['plan_hash']):
            raise TaskError('CONTINUATION_SUCCESSOR_CLAIM_CHANGED')

    @staticmethod
    def _base_prefix(anchor):
        return anchor['replacement']['prefix']

    def claim(self, control, source):
        from .task_sequences import _hash
        raw, _ = control.read('continuation.json', 4096)
        if raw is None:
            return None
        claim = decode(raw)
        if (not isinstance(claim, dict) or set(claim) != {'schema', 'source', 'task_id', 'plan_hash'} or
                claim['schema'] != 'freya.replacement-continuation-claim.v1' or
                encoded(claim['source']) != encoded(source) or not _hash(claim['plan_hash'])):
            raise TaskError('INVALID_CONTINUATION_CLAIM')
        self.workspace._id(claim['task_id'])
        if claim['task_id'] == source['task_id']:
            raise TaskError('CONTINUATION_LINEAGE_CYCLE')
        return claim

    @staticmethod
    def expected_claim(source, task_id, digest):
        return {'schema':'freya.replacement-continuation-claim.v1', 'source':source, 'task_id':task_id, 'plan_hash':digest}

    def _load_source(self, stack, task_id, expected_plan, expected_journal, *, failure=False):
        from .task_sequences import _hash
        if not _hash(expected_plan) or not _hash(expected_journal):
            raise TaskError('EXPECTED_SOURCE_HASHES_REQUIRED')
        handle = stack.enter_context(self.workspace.task(task_id))
        control = stack.enter_context(self.workspace.task(task_id, control=True))
        plan, digest, events = self.sequence._load(handle, task_id, expected_plan)
        if failure:
            plan, snapshot, _ = self.sequence.replacement._source(handle, control, task_id, expected_plan, expected_journal, schemas=(self.schema,))
            if self.claim(control, snapshot) is not None:
                raise TaskError('FAILED_CONTINUATION_HAS_SUCCESSOR')
            return plan, events, snapshot, control, None
        if plan['schema'] not in (*self._anchor_schemas(), self.schema):
            raise TaskError('REPLACEMENT_CONTINUATION_SOURCE_REQUIRED')
        if sha256(encoded(events)) != expected_journal:
            raise TaskError('SOURCE_JOURNAL_CHANGED')
        if events[-1]['state'] != 'CANCELLED' and not (events[-1]['state'] == 'RECOVERY_REQUIRED' and
                events[-1]['detail'].get('code') == 'INTERRUPTED_NO_AUTOMATIC_RESUME'):
            raise TaskError('SOURCE_NOT_SAFELY_STOPPED')
        requested = self.sequence._cancel_request(control, task_id, digest)
        raw, _ = control.read('cancel.json', 4096)
        if events[-1]['state'] == 'CANCELLED' and not requested:
            raise TaskError('SOURCE_CANCEL_REQUEST_MISSING')
        snapshot = {'task_id':task_id, 'plan_hash':digest, 'journal_hash':expected_journal,
                    'cancel_sha256':sha256(raw) if raw is not None else None}
        if self.sequence.replacement.claim(control, snapshot, plan['project']) is not None:
            raise TaskError('CONTINUATION_SOURCE_ALREADY_REPLACED')
        return plan, events, snapshot, control, self.claim(control, snapshot)

    @contextmanager
    def _anchor(self, anchor, snapshot):
        # The existing replacement capture already holds all failed ancestors,
        # historical/current children and controls. Existing-claim preparation
        # mode inspects current child states without demanding a fresh attempt.
        guard = self.sequence._continuation(anchor)
        receipt = anchor['replacement']
        source = receipt['sources'][-1]['source'] if 'sources' in receipt else receipt['source']
        candidate = {k:anchor['children'][0][k] for k in ('task_id','plan_hash')}
        with guard._capture(source['task_id'], source['plan_hash'], source['journal_hash'], candidate) as (root, actual, members, checks, _, claim):
            guard._match(anchor, root, actual, members)
            if claim != guard.expected_claim(source, anchor['children'][0], snapshot['task_id'], snapshot['plan_hash']):
                raise TaskError('REPLACEMENT_SUCCESSOR_CLAIM_CHANGED')
            yield members, checks

    def _match(self, plan, anchor, receipt, members):
        if (plan['schema'] != self.schema or plan['project'] != anchor['project'] or plan['goal'] != anchor['goal'] or
                encoded(plan['continuation']) != encoded(receipt) or encoded(plan['children']) != encoded([m[2] for m in members])):
            raise TaskError('CONTINUATION_SCOPE_OR_LINEAGE_CHANGED')

    @contextmanager
    def _capture(self, source_id, expected_plan, expected_journal, *, receipt=None, mode='prepare', failure=False):
        from .task_sequences import CHILDREN
        with ExitStack() as stack:
            latest = self._load_source(stack, source_id, expected_plan, expected_journal, failure=failure)
            previous = self._previous(latest[0])
            ids = [s['task_id'] for s in previous] + [source_id]
            if len(ids) > MAX_SOURCES + int(failure):
                raise TaskError('CONTINUATION_DEPTH_LIMIT')
            if len(set(ids)) != len(ids):
                raise TaskError('CONTINUATION_LINEAGE_CYCLE')
            ancestors = [self._load_source(stack, s['task_id'], s['plan_hash'], s['journal_hash']) for s in previous]
            lineage = ancestors + [latest]
            snapshots = [s[2] for s in lineage]
            if encoded(snapshots[:-1]) != encoded(previous):
                raise TaskError('CONTINUATION_ANCESTOR_CHANGED')
            anchor = lineage[0][0]
            if anchor['schema'] not in self._anchor_schemas():
                raise TaskError('REPLACEMENT_ANCHOR_REQUIRED')
            if not failure:
                self._check_depth(anchor, len(ids))
            existing = None
            if not failure and mode == 'prepare' and latest[4] is not None:
                claim = latest[4]
                handle = stack.enter_context(self.workspace.task(claim['task_id']))
                plan, digest, events = self.sequence._load(handle, claim['task_id'], claim['plan_hash'])
                if plan['schema'] != self.schema:
                    raise TaskError('CONTINUATION_SUCCESSOR_SCHEMA_CHANGED')
                receipt = plan['continuation']
                existing = plan, digest, events
            members, base_checks = stack.enter_context(self._anchor(anchor, snapshots[0]))
            base = len(base_checks)
            starts = []
            for index, (plan, events, snapshot, _, claim) in enumerate(lineage):
                start = 0 if not index else len(plan['continuation']['prefix']) - base
                if (not 0 <= start < len(members) or plan['project'] != anchor['project'] or plan['goal'] != anchor['goal'] or
                        encoded(plan['children']) != encoded([m[2] for m in members[start:]])):
                    raise TaskError('CONTINUATION_SUFFIX_BINDING_MISMATCH')
                if index and not self._matches_sources(plan, anchor, snapshots[:index]):
                    raise TaskError('CONTINUATION_SOURCE_LINK_MISMATCH')
                if index + 1 < len(lineage):
                    successor = snapshots[index + 1]
                    self._check_successor(snapshot, claim, successor, lineage[index + 1][0], plan)
                starts.append(start)
            if failure:
                count = starts[-1] + sum(e['state'] == 'STEP_SUCCEEDED' for e in latest[1])
            elif receipt is None:
                count = 0
                while count < len(members) and members[count][3] == 'SUCCEEDED':
                    count += 1
            else:
                count = len(receipt['prefix']) - base
            if not 0 <= count < len(members):
                raise TaskError('NO_REMAINING_SEQUENCE_WORK')
            for index, (_, events, _, _, _) in enumerate(lineage):
                completed = sum(e['state'] == 'STEP_SUCCEEDED' for e in events)
                admitted = sum(e['state'] == 'STEP_STARTED' for e in events) > completed
                lower = starts[index] + completed
                boundary = starts[index + 1] if index + 1 < len(starts) else count
                if boundary not in ({lower, lower + 1} if admitted else {lower}):
                    raise TaskError('CONTINUATION_PREFIX_NOT_ATTESTED')
            if any(m[3] != 'SUCCEEDED' for m in members[:count]):
                raise TaskError('CONTINUATION_PREFIX_NOT_SUCCEEDED')
            remaining = members[count:]
            if existing is None and not failure:
                wanted = 'SUCCEEDED' if mode == 'verify' else 'PREPARED'
                if any(m[3] != wanted for m in remaining):
                    raise TaskError('CONTINUATION_REQUIRES_UNTOUCHED_SUFFIX')
                if mode != 'verify':
                    for _, handle, child, _ in remaining:
                        name = {'brief':'brief.md', 'check':'check.json', 'github':'service.json'}[CHILDREN[child['schema']]]
                        if handle.read(name, MAX_ARTIFACT_BYTES)[0] is not None:
                            raise TaskError('CONTINUATION_SUFFIX_HAS_OUTPUT')
            extra_checks = [self._verify(m) for m in members[:count]]
            checks = base_checks + extra_checks
            prefix = list(self._base_prefix(anchor)) + [
                {'child':m[2], 'verification_sha256':sha256(encoded(c['verification']))}
                for m, c in zip(members[:count], extra_checks)]
            for plan, _, _, _, _ in lineage[1:]:
                saved = plan['continuation']['prefix']
                if encoded(saved) != encoded(prefix[:len(saved)]):
                    raise TaskError('CONTINUATION_ANCESTOR_PREFIX_CHANGED')
            actual = self._receipt(anchor, snapshots, prefix)
            if receipt is not None and encoded(actual) != encoded(receipt):
                raise TaskError('CONTINUATION_SOURCE_OR_PREFIX_CHANGED')
            if existing is not None:
                self._match(existing[0], anchor, actual, remaining)
            yield anchor, actual, remaining, checks, latest[3], latest[4], existing

    def _preview(self, anchor, receipt, members):
        return {'schema':self.schema, 'vault_root':anchor['vault_root'], 'project':anchor['project'],
                'goal':anchor['goal'], 'children':[m[2] for m in members],
                'profile':dict(self._profile()), 'continuation':receipt}

    def prepare(self, source_id, expected_plan, expected_journal, *, expected_preview=None):
        from .task_sequences import _record_sequence
        with self._capture(source_id, expected_plan, expected_journal) as (anchor, receipt, members, checks, control, claim, existing):
            preview = self._preview(anchor, receipt, members)
            if expected_preview is not None and encoded(preview) != encoded(expected_preview):
                raise TaskError('RESTART_PREVIEW_CHANGED')
            if existing is not None:
                plan, digest, events = existing
                return self.sequence._result(plan['task_id'], digest, events, plan=plan, replayed=True,
                    effect='Existing continuation successor only; no new actions.')
            task_id = 'task-' + uuid.uuid4().hex
            plan = {'task_id':task_id, **preview}
            self.validate(plan)
            digest = sha256(encoded(plan))
            raw = encoded({'plan':plan, 'plan_hash':digest})
            if len(raw) > MAX_PLAN_BYTES:
                raise TaskError('TASK_PLAN_BYTE_BUDGET_EXCEEDED')
            self.workspace.new(task_id)
            with self.workspace.task(task_id) as handle:
                handle.create('plan.json', raw)
                _record_sequence(handle, [], digest, 'PREPARED')
            control.create('continuation.json', encoded(self.expected_claim(receipt['sources'][-1], task_id, digest)))
            return self.sequence._result(task_id, digest, [{'state':'PREPARED'}], plan=plan, verified_prefix=checks, replayed=False,
                effect='Prepared inspected untouched suffix; all historical records preserved.')

    @contextmanager
    def members(self, plan, *, mode='run'):
        source = plan['continuation']['sources'][-1]
        with self._capture(source['task_id'], source['plan_hash'], source['journal_hash'], receipt=plan['continuation'], mode=mode) as (anchor, actual, members, checks, _, claim, _):
            self._match(plan, anchor, actual, members)
            if claim != self.expected_claim(source, plan['task_id'], sha256(encoded(plan))):
                raise TaskError('CONTINUATION_SUCCESSOR_CLAIM_CHANGED')
            yield members, checks
