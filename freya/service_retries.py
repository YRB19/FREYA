"""Explicit inspected GitHub retry previews with one durable successor per source."""
from contextlib import ExitStack, contextmanager
import re
import uuid

from .task_tools import TaskError, MAX_ARTIFACT_BYTES, encoded, decode, sha256
from .task_selection import _text

SCHEMA = 'freya.github-check-task.v3'
MAX_RETRIES = 2
TRANSIENT = {'GITHUB_HTTP_429_NO_RETRY', 'GITHUB_HTTP_500_NO_RETRY', 'GITHUB_HTTP_502_NO_RETRY',
             'GITHUB_HTTP_503_NO_RETRY', 'GITHUB_HTTP_504_NO_RETRY'}
SOURCE_FIELDS = {'task_id', 'plan_hash', 'journal_hash'}


def _hash(value):
    return isinstance(value, str) and re.fullmatch(r'[a-f0-9]{64}', value) is not None


def _body(plan):
    return {k: v for k, v in plan.items() if k not in {'schema', 'task_id', 'selection', 'retry'}}


class GitHubRetries:
    def __init__(self, service):
        self.service = service
        self.workspace = service.workspace

    def validate(self, plan):
        receipt = plan['retry']
        if (not isinstance(receipt, dict) or set(receipt) != {'sources', 'goal'} or
                not isinstance(receipt['sources'], list) or not 1 <= len(receipt['sources']) <= MAX_RETRIES or
                (receipt['goal'] is not None and not _text(receipt['goal'], 2000))):
            raise TaskError('INVALID_RETRY_RECEIPT')
        ids = []
        for source in receipt['sources']:
            if (not isinstance(source, dict) or set(source) != SOURCE_FIELDS or
                    not _hash(source['plan_hash']) or not _hash(source['journal_hash'])):
                raise TaskError('INVALID_RETRY_SOURCE')
            self.workspace._id(source['task_id'])
            ids.append(source['task_id'])
        if len(set(ids)) != len(ids) or plan['task_id'] in ids:
            raise TaskError('RETRY_LINEAGE_CYCLE')

    def claim(self, control, source):
        raw, _ = control.read('retry.json', 4096)
        if raw is None:
            return None
        claim = decode(raw)
        if (not isinstance(claim, dict) or set(claim) != {'schema', 'source', 'task_id', 'plan_hash'} or
                claim['schema'] != 'freya.github-retry-claim.v1' or encoded(claim['source']) != encoded(source) or
                not _hash(claim['plan_hash'])):
            raise TaskError('INVALID_RETRY_CLAIM')
        self.workspace._id(claim['task_id'])
        if claim['task_id'] == source['task_id']:
            raise TaskError('RETRY_LINEAGE_CYCLE')
        return claim

    @staticmethod
    def expected_claim(source, task_id, digest):
        return {'schema': 'freya.github-retry-claim.v1', 'source': source, 'task_id': task_id, 'plan_hash': digest}

    def _source(self, stack, task_id, expected_plan, expected_journal):
        if not _hash(expected_plan) or not _hash(expected_journal):
            raise TaskError('EXPECTED_SOURCE_HASHES_REQUIRED')
        handle = stack.enter_context(self.workspace.task(task_id))
        control = stack.enter_context(self.workspace.task(task_id, control=True))
        plan, digest, events = self.service._load(handle, task_id, expected_plan)
        if sha256(encoded(events)) != expected_journal:
            raise TaskError('RETRY_SOURCE_JOURNAL_CHANGED')
        states = [e['state'] for e in events]
        state = states[-1]
        failed = [e['detail'].get('code') for e in events if e['state'] == 'FAILED']
        if ('SUCCEEDED' in states or any(not isinstance(code, str) or code not in TRANSIENT for code in failed) or
                state not in {'FAILED', 'ROLLED_BACK'} or
                (state == 'FAILED' and ('CREATED' in states or not failed)) or
                (state == 'ROLLED_BACK' and events[-1]['detail'] not in ({'artifact': 'ABSENT'}, {'artifact': 'REMOVED'}))):
            raise TaskError('RETRY_SOURCE_NOT_ELIGIBLE')
        if handle.read('service.json', MAX_ARTIFACT_BYTES)[0] is not None:
            raise TaskError('RETRY_SOURCE_HAS_OUTPUT')
        snapshot = {'task_id': task_id, 'plan_hash': digest, 'journal_hash': expected_journal}
        return plan, snapshot, control, self.claim(control, snapshot)

    @contextmanager
    def _capture(self, source_id, expected_plan, expected_journal):
        with ExitStack() as stack:
            latest = self._source(stack, source_id, expected_plan, expected_journal)
            previous = latest[0]['retry']['sources'] if latest[0]['schema'] == SCHEMA else []
            if len(previous) + 1 > MAX_RETRIES:
                raise TaskError('RETRY_LIMIT_REACHED')
            ids = [s['task_id'] for s in previous] + [source_id]
            if len(set(ids)) != len(ids):
                raise TaskError('RETRY_LINEAGE_CYCLE')
            ancestors = [self._source(stack, s['task_id'], s['plan_hash'], s['journal_hash']) for s in previous]
            lineage = ancestors + [latest]
            root = lineage[0][0]
            if root['schema'] == SCHEMA:
                raise TaskError('RETRY_ROOT_REQUIRED')
            goal = root.get('selection', {}).get('request', {}).get('goal')
            snapshots = [item[1] for item in lineage]
            for index, (plan, snapshot, control, claim) in enumerate(lineage):
                if encoded(_body(plan)) != encoded(_body(root)):
                    raise TaskError('RETRY_SCOPE_CHANGED')
                if index and (plan['schema'] != SCHEMA or encoded(plan['retry']) != encoded({'sources': snapshots[:index], 'goal': goal})):
                    raise TaskError('RETRY_SOURCE_LINK_CHANGED')
                if index + 1 < len(lineage):
                    next_source = lineage[index + 1][1]
                    if claim != self.expected_claim(snapshot, next_source['task_id'], next_source['plan_hash']):
                        raise TaskError('RETRY_SUCCESSOR_CLAIM_CHANGED')
            self.service._current(root)
            yield root, {'sources': snapshots, 'goal': goal}, latest[2], latest[3]

    def prepare(self, source_id, expected_plan, expected_journal):
        from .service_tasks import _record_service
        with self._capture(source_id, expected_plan, expected_journal) as (root, receipt, control, claim):
            if claim is not None:
                with self.workspace.task(claim['task_id']) as handle:
                    plan, digest, events = self.service._load(handle, claim['task_id'], claim['plan_hash'])
                    self._match(plan, root, receipt)
                return self.service._result(plan['task_id'], digest, events, plan=plan, replayed=True,
                    effect='Existing successor only; inspect its current state. No new retry or action.')
            task_id = 'task-' + uuid.uuid4().hex
            plan = {**_body(root), 'schema': SCHEMA, 'task_id': task_id, 'retry': receipt}
            self.validate(plan)
            digest = sha256(encoded(plan))
            from .task_tools import MAX_PLAN_BYTES
            raw = encoded({'plan': plan, 'plan_hash': digest})
            if len(raw) > MAX_PLAN_BYTES:
                raise TaskError('TASK_PLAN_BYTE_BUDGET_EXCEEDED')
            self.workspace.new(task_id)
            with self.workspace.task(task_id) as handle:
                handle.create('plan.json', raw)
                _record_service(handle, [], digest, 'PREPARED')
            control.create('retry.json', encoded(self.expected_claim(receipt['sources'][-1], task_id, digest)))
            return self.service._result(task_id, digest, [{'state': 'PREPARED'}], plan=plan, replayed=False,
                effect='Offline retry preview; inspect the new plan hash. Source history preserved.')

    @staticmethod
    def _match(plan, root, receipt):
        if plan['schema'] != SCHEMA or encoded(plan['retry']) != encoded(receipt) or encoded(_body(plan)) != encoded(_body(root)):
            raise TaskError('RETRY_SCOPE_OR_LINEAGE_CHANGED')

    @contextmanager
    def guard(self, plan, digest):
        source = plan['retry']['sources'][-1]
        with self._capture(source['task_id'], source['plan_hash'], source['journal_hash']) as (root, receipt, _, claim):
            self._match(plan, root, receipt)
            if claim != self.expected_claim(source, plan['task_id'], digest):
                raise TaskError('RETRY_SUCCESSOR_CLAIM_CHANGED')
            yield
