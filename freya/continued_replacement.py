"""Use the one remaining replacement after an inspected v9 failure."""
from contextlib import contextmanager
import uuid

from .child_replacement import ChildReplacement
from .task_tools import TaskError, MAX_PLAN_BYTES, MAX_ARTIFACT_BYTES, encoded, sha256

SCHEMA = 'freya.sequence-task.v10'


class ContinuedReplacement(ChildReplacement):
    def validate(self, plan):
        receipt = plan['replacement']
        fields = {'source','failed','prefix','replacement_sources','continuation_sources'}
        if not isinstance(receipt, dict) or set(receipt) != fields:
            raise TaskError('INVALID_CONTINUED_REPLACEMENT')
        prior = receipt['replacement_sources']
        if not isinstance(prior, list) or len(prior) != 1:
            raise TaskError('REPLACEMENT_LIMIT_REACHED')
        super().validate({**plan, 'replacement':{k:receipt[k] for k in ('source','failed','prefix')}})
        self.sequence.repeated.validate({**plan, 'continuation':{'sources':receipt['continuation_sources'], 'prefix':receipt['prefix']}})
        self.sequence.repeated_replacement.validate({**plan, 'replacement':{'sources':prior, 'prefix':receipt['prefix']}})
        parents = [receipt['source']['task_id'], *[s['task_id'] for s in receipt['continuation_sources']], prior[0]['source']['task_id']]
        failed = [receipt['failed']['child']['task_id'], prior[0]['failed']['child']['task_id']]
        current = [plan['task_id'], *[c['task_id'] for c in plan['children']], *[p['child']['task_id'] for p in receipt['prefix']]]
        if len(set(parents + failed)) != len(parents + failed) or set(parents + failed) & set(current):
            raise TaskError('REPLACEMENT_LINEAGE_CYCLE')

    @contextmanager
    def _capture(self, source_id, expected_plan, expected_journal, candidate, *, mode='prepare'):
        from .task_sequences import CHILDREN, _hash
        if not isinstance(candidate, dict) or set(candidate) != {'task_id','plan_hash'} or not _hash(candidate['plan_hash']):
            raise TaskError('INVALID_REPLACEMENT_CANDIDATE')
        self.workspace._id(candidate['task_id'])
        # Inspect the failed terminal source under all existing v9/anchor leases;
        # this does not grant v9 continuation authority for failed work.
        with self.sequence.replacement_continuation._capture(source_id, expected_plan, expected_journal,
                mode='failure_inspection', failure=True) as (anchor, history, remaining, checks, control, _, _):
            prior = self.sequence.repeated_replacement._receipt(anchor)['sources']
            if len(prior) != 1:
                raise TaskError('REPLACEMENT_LIMIT_REACHED')
            forbidden = {s['task_id'] for s in history['sources']}
            forbidden.update(s['source']['task_id'] for s in prior)
            forbidden.update(s['failed']['child']['task_id'] for s in prior)
            forbidden.update(c['task_id'] for c in anchor['children'])
            forbidden.update(p['child']['task_id'] for p in anchor['replacement']['prefix'])
            if candidate['task_id'] in forbidden:
                raise TaskError('NEW_REPLACEMENT_CHILD_REQUIRED')
            source = history['sources'][-1]
            claim = self.claim(control, source, anchor['project'])
            if claim is not None and any(claim['candidate'][k] != candidate[k] for k in candidate):
                raise TaskError('REPLACEMENT_ALREADY_CLAIMED')
            _, failed = self._failed(remaining[0])
            with self.sequence._members([candidate], preparing=True) as selected:
                new = selected[0]
                if claim is not None and encoded(claim['candidate']) != encoded(new[2]):
                    raise TaskError('REPLACEMENT_CLAIM_BINDING_CHANGED')
                kind = self.sequence.repeated_replacement._same_intent(remaining[0], new)
                members = [new, *remaining[1:]]
                if not (mode == 'prepare' and claim is not None):
                    wanted = 'SUCCEEDED' if mode == 'verify' else 'PREPARED'
                    if any(m[3] != wanted for m in members):
                        raise TaskError('REPLACEMENT_REQUIRES_UNTOUCHED_SUFFIX')
                    if mode != 'verify':
                        for _, handle, binding, _ in members:
                            name = {'brief':'brief.md','check':'check.json','github':'service.json'}[CHILDREN[binding['schema']]]
                            if handle.read(name, MAX_ARTIFACT_BYTES)[0] is not None:
                                raise TaskError('REPLACEMENT_SUFFIX_HAS_OUTPUT')
                        self._fresh(new, kind)
                receipt = {'source':source, 'failed':failed, 'prefix':history['prefix'],
                           'replacement_sources':prior, 'continuation_sources':history['sources'][:-1]}
                yield anchor, receipt, members, checks, control, claim

    @staticmethod
    def _match(plan, anchor, receipt, members):
        if (plan['schema'] != SCHEMA or plan['project'] != anchor['project'] or plan['goal'] != anchor['goal'] or
                encoded(plan['replacement']) != encoded(receipt) or encoded(plan['children']) != encoded([m[2] for m in members])):
            raise TaskError('REPLACEMENT_SOURCE_OR_BINDINGS_CHANGED')

    def prepare(self, source_id, expected_plan, expected_journal, candidate):
        from .task_sequences import CONTINUED_REPLACEMENT_PROFILE, _record_sequence
        with self._capture(source_id, expected_plan, expected_journal, candidate) as (anchor, receipt, members, checks, control, claim):
            if claim is not None:
                with self.workspace.task(claim['task_id']) as handle:
                    plan, digest, events = self.sequence._load(handle, claim['task_id'], claim['plan_hash'])
                    self._match(plan, anchor, receipt, members)
                return self.sequence._result(plan['task_id'], digest, events, plan=plan, replayed=True,
                    effect='Existing continued-chain replacement only; no new actions.')
            task_id = 'task-' + uuid.uuid4().hex
            plan = {'schema':SCHEMA, 'task_id':task_id, 'vault_root':anchor['vault_root'], 'project':anchor['project'],
                    'goal':anchor['goal'], 'children':[m[2] for m in members], 'profile':dict(CONTINUED_REPLACEMENT_PROFILE), 'replacement':receipt}
            self.validate(plan)
            digest = sha256(encoded(plan))
            raw = encoded({'plan':plan,'plan_hash':digest})
            if len(raw) > MAX_PLAN_BYTES:
                raise TaskError('TASK_PLAN_BYTE_BUDGET_EXCEEDED')
            self.workspace.new(task_id)
            with self.workspace.task(task_id) as handle:
                handle.create('plan.json',raw)
                _record_sequence(handle,[],digest,'PREPARED')
            control.create('replacement.json',encoded(self.expected_claim(receipt['source'],members[0][2],task_id,digest)))
            return self.sequence._result(task_id,digest,[{'state':'PREPARED'}],plan=plan,verified_prefix=checks,replayed=False,
                effect='Prepared the remaining bounded local replacement; historical records preserved.')
