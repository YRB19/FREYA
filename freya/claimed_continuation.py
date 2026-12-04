"""Claimed continuations retain legacy history without retroactive claim writes."""
from contextlib import contextmanager

from .replacement_continuation import ReplacementContinuation
from .task_tools import TaskError, decode, encoded, sha256

SCHEMA = 'freya.sequence-task.v12'


class ClaimedContinuation(ReplacementContinuation):
    schema = SCHEMA

    @staticmethod
    def _anchor_schemas():
        from .task_sequences import SCHEMA, MODEL_SCHEMA, CANCELLABLE_SCHEMA, CANCELLABLE_MODEL_SCHEMA
        return (SCHEMA, MODEL_SCHEMA, CANCELLABLE_SCHEMA, CANCELLABLE_MODEL_SCHEMA)

    @staticmethod
    def _profile():
        from .task_sequences import CLAIMED_CONTINUATION_PROFILE
        return CLAIMED_CONTINUATION_PROFILE

    @staticmethod
    def _base_prefix(anchor):
        return []

    @contextmanager
    def _anchor(self, anchor, snapshot):
        with self.sequence._members(anchor['children']) as members:
            yield members, []

    def _previous(self, plan):
        from .task_sequences import CONTINUATION_SCHEMA, REPEATED_SCHEMA
        if plan['schema'] == CONTINUATION_SCHEMA:
            return [self._v5_snapshot(plan['continuation'])]
        if plan['schema'] in (REPEATED_SCHEMA, self.schema):
            return plan['continuation']['sources']
        return []

    def _matches_sources(self, plan, anchor, snapshots):
        from .task_sequences import CONTINUATION_SCHEMA, REPEATED_SCHEMA
        receipt = plan['continuation']
        if plan['schema'] == CONTINUATION_SCHEMA:
            return encoded([self._v5_snapshot(receipt)]) == encoded(snapshots)
        return plan['schema'] in (REPEATED_SCHEMA, self.schema) and encoded(receipt['sources']) == encoded(snapshots)

    def _check_successor(self, snapshot, claim, successor, successor_plan, source_plan):
        from .task_sequences import CONTINUATION_SCHEMA, REPEATED_SCHEMA
        if source_plan['schema'] == self.schema and successor_plan['schema'] != self.schema:
            raise TaskError('CLAIMED_CONTINUATION_POLICY_REQUIRED')
        if claim is None and successor_plan['schema'] in (CONTINUATION_SCHEMA, REPEATED_SCHEMA):
            return  # Historical unclaimed legacy edge; never backfill its source.
        super()._check_successor(snapshot, claim, successor, successor_plan, source_plan)

    @staticmethod
    def expected_claim(source, task_id, digest):
        return {'schema':'freya.continuation-claim.v1', 'source':source, 'task_id':task_id, 'plan_hash':digest}

    def claim(self, control, source):
        from .task_sequences import _hash
        raw,_ = control.read('continuation.json',4096)
        if raw is None:
            return None
        claim = decode(raw)
        if (not isinstance(claim,dict) or set(claim) != {'schema','source','task_id','plan_hash'} or
                claim['schema'] != 'freya.continuation-claim.v1' or encoded(claim['source']) != encoded(source) or not _hash(claim['plan_hash'])):
            raise TaskError('INVALID_CONTINUATION_CLAIM')
        self.workspace._id(claim['task_id'])
        if claim['task_id'] == source['task_id']:
            raise TaskError('CONTINUATION_LINEAGE_CYCLE')
        return claim

    def _load_source(self, stack, task_id, expected_plan, expected_journal, *, failure=False):
        from .task_sequences import CONTINUATION_SCHEMA, REPEATED_SCHEMA, CANCELLABLE_SCHEMAS, _hash
        if failure:
            raise TaskError('CLAIMED_CONTINUATION_CANNOT_REPLACE_FAILURE')
        if not _hash(expected_plan) or not _hash(expected_journal):
            raise TaskError('EXPECTED_SOURCE_HASHES_REQUIRED')
        handle = stack.enter_context(self.workspace.task(task_id))
        control = stack.enter_context(self.workspace.task(task_id,control=True))
        plan,digest,events = self.sequence._load(handle,task_id,expected_plan)
        if plan['schema'] not in (*self._anchor_schemas(), CONTINUATION_SCHEMA, REPEATED_SCHEMA, self.schema):
            raise TaskError('CLAIMED_CONTINUATION_SOURCE_REQUIRED')
        if sha256(encoded(events)) != expected_journal:
            raise TaskError('SOURCE_JOURNAL_CHANGED')
        if events[-1]['state'] != 'CANCELLED' and not (events[-1]['state'] == 'RECOVERY_REQUIRED' and
                events[-1]['detail'].get('code') == 'INTERRUPTED_NO_AUTOMATIC_RESUME'):
            raise TaskError('SOURCE_NOT_SAFELY_STOPPED')
        raw,_ = control.read('cancel.json',4096)
        if plan['schema'] in CANCELLABLE_SCHEMAS:
            requested = self.sequence._cancel_request(control,task_id,digest)
            if events[-1]['state'] == 'CANCELLED' and not requested:
                raise TaskError('SOURCE_CANCEL_REQUEST_MISSING')
        elif raw is not None or events[-1]['state'] == 'CANCELLED':
            raise TaskError('UNEXPECTED_SOURCE_CANCEL_REQUEST')
        snapshot = {'task_id':task_id,'plan_hash':digest,'journal_hash':expected_journal,
                    'cancel_sha256':sha256(raw) if raw is not None else None}
        if self.sequence.replacement.claim(control,snapshot,plan['project']) is not None:
            raise TaskError('CONTINUATION_SOURCE_ALREADY_REPLACED')
        return plan,events,snapshot,control,self.claim(control,snapshot)
