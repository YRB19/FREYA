"""Safe untouched work after v10 without resetting either chain allowance."""
from .replacement_continuation import ReplacementContinuation, MAX_SOURCES
from .continued_replacement import SCHEMA as ANCHOR_SCHEMA
from .task_tools import TaskError

SCHEMA = 'freya.sequence-task.v11'


class PostReplacementContinuation(ReplacementContinuation):
    schema = SCHEMA

    @staticmethod
    def _anchor_schemas():
        return (ANCHOR_SCHEMA,)

    @staticmethod
    def _profile():
        from .task_sequences import POST_REPLACEMENT_CONTINUATION_PROFILE
        return POST_REPLACEMENT_CONTINUATION_PROFILE

    @staticmethod
    def _receipt(anchor, snapshots, prefix):
        return {'sources':snapshots, 'prefix':prefix,
                'prior_sources':anchor['replacement']['continuation_sources']}

    def _check_depth(self, anchor, count):
        if len(anchor['replacement']['continuation_sources']) + count > MAX_SOURCES:
            raise TaskError('CONTINUATION_DEPTH_LIMIT')

    def validate(self, plan):
        receipt = plan['continuation']
        if not isinstance(receipt, dict) or set(receipt) != {'sources','prior_sources','prefix'}:
            raise TaskError('INVALID_POST_REPLACEMENT_CONTINUATION')
        super().validate({**plan, 'continuation':{k:receipt[k] for k in ('sources','prefix')}})
        super().validate({**plan, 'continuation':{'sources':receipt['prior_sources'], 'prefix':receipt['prefix']}})
        ids = [s['task_id'] for s in receipt['sources'] + receipt['prior_sources']]
        if len(ids) > MAX_SOURCES:
            raise TaskError('CONTINUATION_DEPTH_LIMIT')
        if len(set(ids)) != len(ids):
            raise TaskError('CONTINUATION_LINEAGE_CYCLE')
