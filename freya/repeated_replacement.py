"""Two explicit local replacement hops with flat, fully checked provenance."""
from contextlib import ExitStack, contextmanager
import uuid

from .child_replacement import ChildReplacement, SCHEMA as ONE_HOP_SCHEMA
from .task_tools import TaskError, MAX_ARTIFACT_BYTES, MAX_PLAN_BYTES, encoded, sha256

SCHEMA = 'freya.sequence-task.v8'
MAX_REPLACEMENTS = 2


class RepeatedReplacement(ChildReplacement):
    @staticmethod
    def _receipt(plan):
        receipt = plan['replacement']
        if plan['schema'] == ONE_HOP_SCHEMA:
            return {'sources': [{'source': receipt['source'], 'failed': receipt['failed']}], 'prefix': receipt['prefix']}
        return receipt

    def validate(self, plan):
        from .task_sequences import CHILDREN
        receipt = plan['replacement']
        if (not isinstance(receipt, dict) or set(receipt) != {'sources', 'prefix'} or
                not isinstance(receipt['sources'], list) or not 1 <= len(receipt['sources']) <= MAX_REPLACEMENTS):
            raise TaskError('INVALID_REPEATED_REPLACEMENT')
        sources = receipt['sources']
        for item in sources:
            if not isinstance(item, dict) or set(item) != {'source', 'failed'}:
                raise TaskError('INVALID_REPLACEMENT_SOURCE_RECORD')
            # Reuse the closed v7 snapshot/failure contract, allowing a different
            # local capability at a later failure position in the same sequence.
            failed = item['failed']
            if not isinstance(failed, dict) or not isinstance(failed.get('child'), dict):
                raise TaskError('INVALID_REPLACED_CHILD')
            schema = failed['child'].get('schema')
            if not isinstance(schema, str) or CHILDREN.get(schema) not in ('brief', 'check'):
                raise TaskError('LOCAL_REPLACEMENT_REQUIRED')
            surrogate = {**plan, 'children': [{**plan['children'][0], 'schema': schema}, *plan['children'][1:]],
                         'replacement': {**item, 'prefix': receipt['prefix']}}
            super().validate(surrogate)
        ids = [s['source']['task_id'] for s in sources]
        failed_ids = [s['failed']['child']['task_id'] for s in sources]
        current = [p['child']['task_id'] for p in receipt['prefix']] + [c['task_id'] for c in plan['children']]
        if (len(set(ids + failed_ids)) != len(ids + failed_ids) or
                set(ids + failed_ids) & set([plan['task_id'], *current]) or plan['task_id'] in ids):
            raise TaskError('REPLACEMENT_LINEAGE_CYCLE')

    def _load_source(self, stack, task_id, digest, journal):
        from .task_sequences import SCHEMA as ROOT, MODEL_SCHEMA, CANCELLABLE_SCHEMA, CANCELLABLE_MODEL_SCHEMA
        handle = stack.enter_context(self.workspace.task(task_id))
        control = stack.enter_context(self.workspace.task(task_id, control=True))
        plan, snapshot, count = self._source(handle, control, task_id, digest, journal,
            schemas=(ROOT, MODEL_SCHEMA, CANCELLABLE_SCHEMA, CANCELLABLE_MODEL_SCHEMA, ONE_HOP_SCHEMA, SCHEMA))
        return plan, snapshot, count, control, self.claim(control, snapshot, plan['project'])

    def _same_intent(self, old, new):
        from .task_sequences import CHILDREN
        kind = CHILDREN[old[2]['schema']]
        old_plan, _, _ = old[0]._load(old[1], old[2]['task_id'], old[2]['plan_hash'])
        new_plan, _, _ = new[0]._load(new[1], new[2]['task_id'], new[2]['plan_hash'])
        if (CHILDREN[new[2]['schema']] != kind or new[2]['project'] != old[2]['project'] or
                encoded(self._intent(old_plan, kind)) != encoded(self._intent(new_plan, kind))):
            raise TaskError('REPLACEMENT_INTENT_OR_SCOPE_CHANGED')
        return kind

    @contextmanager
    def _capture(self, source_id, expected_plan, expected_journal, candidate, *, mode='prepare'):
        from .task_sequences import CHILDREN, _hash
        if not isinstance(candidate, dict) or set(candidate) != {'task_id', 'plan_hash'} or not _hash(candidate['plan_hash']):
            raise TaskError('INVALID_REPLACEMENT_CANDIDATE')
        self.workspace._id(candidate['task_id'])
        with ExitStack() as stack:
            latest = self._load_source(stack, source_id, expected_plan, expected_journal)
            previous = self._receipt(latest[0])['sources'] if latest[0]['schema'] in (ONE_HOP_SCHEMA, SCHEMA) else []
            if len(previous) + 1 > MAX_REPLACEMENTS:
                raise TaskError('REPLACEMENT_LIMIT_REACHED')
            ids = [s['source']['task_id'] for s in previous] + [source_id]
            if len(set(ids)) != len(ids):
                raise TaskError('REPLACEMENT_LINEAGE_CYCLE')
            ancestors = [self._load_source(stack, s['source']['task_id'], s['source']['plan_hash'], s['source']['journal_hash']) for s in previous]
            lineage = ancestors + [latest]
            root = lineage[0][0]
            if root['schema'] in (ONE_HOP_SCHEMA, SCHEMA):
                raise TaskError('REPLACEMENT_ROOT_REQUIRED')
            bindings = {}
            for plan, _, _, _, _ in lineage:
                for child in plan['children']:
                    old = bindings.setdefault(child['task_id'], child)
                    if encoded(old) != encoded(child):
                        raise TaskError('REPLACEMENT_CONFLICTING_CHILD_BINDING')
            if set(ids) & set(bindings) or candidate['task_id'] in [*ids, *bindings]:
                raise TaskError('NEW_REPLACEMENT_CHILD_REQUIRED')
            originals = stack.enter_context(self.sequence._members(list(bindings.values())))
            by_id = {m[2]['task_id']: m for m in originals}
            new = stack.enter_context(self.sequence._members([candidate], preparing=True))[0]
            records, prefix, saved_prefixes = [], [], []
            for index, (plan, snapshot, count, _, claim) in enumerate(lineage):
                if plan['project'] != root['project'] or plan['goal'] != root['goal']:
                    raise TaskError('REPLACEMENT_ROOT_SCOPE_CHANGED')
                if index:
                    prior, prior_snapshot, prior_count, _, prior_claim = lineage[index - 1]
                    expected_children = [plan['children'][0], *prior['children'][prior_count + 1:]]
                    if encoded(plan['children']) != encoded(expected_children):
                        raise TaskError('REPLACEMENT_SUFFIX_BINDING_CHANGED')
                    saved = self._receipt(plan)
                    if encoded(saved['sources']) != encoded(records) or encoded([p['child'] for p in saved['prefix']]) != encoded(prefix):
                        raise TaskError('REPLACEMENT_SOURCE_LINK_CHANGED')
                    # Every earlier candidate was new when introduced, even if
                    # it now failed or completed before a later local failure.
                    history = {c['task_id'] for item in lineage[:index] for c in item[0]['children']}
                    if plan['children'][0]['task_id'] in history:
                        raise TaskError('NEW_REPLACEMENT_CHILD_REQUIRED')
                    if prior_claim != self.expected_claim(prior_snapshot, plan['children'][0], snapshot['task_id'], snapshot['plan_hash']):
                        raise TaskError('REPLACEMENT_SUCCESSOR_CLAIM_CHANGED')
                    self._same_intent(by_id[prior['children'][prior_count]['task_id']], by_id[plan['children'][0]['task_id']])
                    saved_prefixes.append(saved['prefix'])
                prefix.extend(plan['children'][:count])
                _, failed = self._failed(by_id[plan['children'][count]['task_id']])
                record = {'source': snapshot, 'failed': failed}
                if index < len(previous) and encoded(record) != encoded(previous[index]):
                    raise TaskError('REPLACEMENT_ANCESTOR_CHANGED')
                records.append(record)
            prefix_members = [by_id[c['task_id']] for c in prefix]
            checks = [self._verify(m) for m in prefix_members]
            verified = [{'child': m[2], 'verification_sha256': sha256(encoded(c['verification']))} for m, c in zip(prefix_members, checks)]
            if any(encoded(saved) != encoded(verified[:len(saved)]) for saved in saved_prefixes):
                raise TaskError('REPLACEMENT_ANCESTOR_PREFIX_CHANGED')
            plan, snapshot, count, control, claim = latest
            if claim is not None:
                if any(claim['candidate'][k] != candidate[k] for k in candidate):
                    raise TaskError('REPLACEMENT_ALREADY_CLAIMED')
                if encoded(claim['candidate']) != encoded(new[2]):
                    raise TaskError('REPLACEMENT_CLAIM_BINDING_CHANGED')
            kind = self._same_intent(by_id[plan['children'][count]['task_id']], new)
            members = [new, *[by_id[c['task_id']] for c in plan['children'][count + 1:]]]
            if not (mode == 'prepare' and claim is not None):
                wanted = 'SUCCEEDED' if mode == 'verify' else 'PREPARED'
                if any(m[3] != wanted for m in members):
                    raise TaskError('REPLACEMENT_REQUIRES_UNTOUCHED_SUFFIX')
                if mode != 'verify':
                    for _, handle, binding, _ in members:
                        name = {'brief':'brief.md', 'check':'check.json', 'github':'service.json'}[CHILDREN[binding['schema']]]
                        if handle.read(name, MAX_ARTIFACT_BYTES)[0] is not None:
                            raise TaskError('REPLACEMENT_SUFFIX_HAS_OUTPUT')
                    self._fresh(new, kind)
            receipt = {'sources': records, 'prefix': verified}
            yield root, receipt, members, checks, control, claim

    @staticmethod
    def _match(plan, source, receipt, members):
        if (plan['schema'] != SCHEMA or plan['goal'] != source['goal'] or plan['project'] != source['project'] or
                encoded(plan['replacement']) != encoded(receipt) or encoded(plan['children']) != encoded([m[2] for m in members])):
            raise TaskError('REPLACEMENT_SOURCE_OR_BINDINGS_CHANGED')

    def prepare(self, source_id, expected_plan, expected_journal, candidate):
        from .task_sequences import REPEATED_REPLACEMENT_PROFILE, _record_sequence
        with self._capture(source_id, expected_plan, expected_journal, candidate) as (root, receipt, members, checks, control, claim):
            if claim is not None:
                with self.workspace.task(claim['task_id']) as handle:
                    plan, digest, events = self.sequence._load(handle, claim['task_id'], claim['plan_hash'])
                    if plan['schema'] != SCHEMA:
                        raise TaskError('EXISTING_REPLACEMENT_POLICY_MISMATCH')
                    self._match(plan, root, receipt, members)
                return self.sequence._result(plan['task_id'], digest, events, plan=plan, replayed=True,
                    effect='Existing replacement successor only; inspect its current state. No new actions.')
            task_id = 'task-' + uuid.uuid4().hex
            plan = {'schema': SCHEMA, 'task_id': task_id, 'vault_root': root['vault_root'], 'project': root['project'],
                    'goal': root['goal'], 'children': [m[2] for m in members], 'profile': dict(REPEATED_REPLACEMENT_PROFILE), 'replacement': receipt}
            self.validate(plan)
            digest = sha256(encoded(plan))
            raw = encoded({'plan': plan, 'plan_hash': digest})
            if len(raw) > MAX_PLAN_BYTES:
                raise TaskError('TASK_PLAN_BYTE_BUDGET_EXCEEDED')
            self.workspace.new(task_id)
            with self.workspace.task(task_id) as handle:
                handle.create('plan.json', raw)
                _record_sequence(handle, [], digest, 'PREPARED')
            control.create('replacement.json', encoded(self.expected_claim(receipt['sources'][-1]['source'], members[0][2], task_id, digest)))
            return self.sequence._result(task_id, digest, [{'state':'PREPARED'}], plan=plan, verified_prefix=checks, replayed=False,
                effect='Prepared bounded inspected local replacement; all historical records preserved.')

    @contextmanager
    def members(self, plan, *, mode='run'):
        source = plan['replacement']['sources'][-1]['source']
        candidate = {k: plan['children'][0][k] for k in ('task_id', 'plan_hash')}
        with self._capture(source['task_id'], source['plan_hash'], source['journal_hash'], candidate, mode=mode) as (root, receipt, members, checks, _, claim):
            self._match(plan, root, receipt, members)
            if claim != self.expected_claim(source, plan['children'][0], plan['task_id'], sha256(encoded(plan))):
                raise TaskError('REPLACEMENT_SUCCESSOR_CLAIM_CHANGED')
            yield members, checks
