"""Offline, repeated three-project controller trials in disposable private state."""
import argparse
from dataclasses import replace
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time

from . import pipeline
from .model_client import ReasoningError
from .openai_provider import OpenAIClient, OpenAIConfig
from .performance import distribution
from .projects import ProjectService
from .review import _redact
from .state_store import FreyaStateStore, hash_file
from .task_runner import TaskRunner
from .task_tools import TaskError, encoded, sha256

SCHEMA = 'freya.controller-evaluation.v1'
PROJECTS = ('Lumen', 'Prism', 'Harbor')
SCENARIOS = ('success', 'cancel', 'budget', 'lost_receipt', 'invalid_json')
MAX_REPORT_BYTES = 256000


class EvaluationError(ValueError):
    pass


class _LostReceipt(BaseException):
    pass


def _check(condition, code):
    if not condition:
        raise EvaluationError(code)


def _validate(cycles):
    if type(cycles) is not int or not 1 <= cycles <= 30:
        raise EvaluationError('CYCLES_MUST_BE_1_TO_30')
    if any(hook is not None for hook in (pipeline.CANONICAL_READER, pipeline.CANONICAL_LOOKUP,
                                        pipeline.CANONICAL_RELATIONSHIP_LOOKUP)):
        raise EvaluationError('SEPARATE_PROCESS_WITHOUT_CANONICAL_HOOKS_REQUIRED')


class _Transport:
    """Closed in-memory fixture. It never delegates to an HTTP opener."""
    def __init__(self, counters):
        self.counters = counters

    def open(self, request, **kwargs):
        if request.full_url == OpenAIClient.base_url + '/input_tokens':
            self.counters['token_counts'] += 1
            result = {'input_tokens': 100}
        else:
            _check(request.full_url == OpenAIClient.base_url, 'UNEXPECTED_SYNTHETIC_ENDPOINT')
            self.counters['generations'] += 1
            result = {'status': 'completed', 'output': [{'type': 'message', 'role': 'assistant', 'status': 'completed',
                'content': [{'type': 'output_text', 'text': json.dumps({'tool': 'json-check', 'reason': 'Synthetic fixed selection.'}),
                             'annotations': []}]}], 'usage': {'input_tokens': 100, 'output_tokens': 50}}
        return io.BytesIO(encoded(result))


def _config():
    # Synthetic rates, not a quotation or current provider price.
    return OpenAIConfig(model='gpt-evaluation', input_usd_per_million=1, output_usd_per_million=2,
        max_cost_usd=.00138, max_input_tokens=2048, max_output_tokens=128)


def _client(config, counters):
    client = OpenAIClient(config, api_key='synthetic-evaluation-credential')
    client._http = _Transport(counters)
    return client


def _cost_probes(counters, metrics):
    config = _config()
    _, result = _client(config, counters).complete('Synthetic cost probe.', '{}', {'type': 'object'})
    _check(result['reserved_cost_usd'] == config.max_cost_usd, 'EXACT_COST_BOUNDARY_NOT_EXERCISED')
    metrics.append(result)
    for settings, message in ((replace(config, max_cost_usd=.001379), 'cost'),
            (replace(config, retries=1), 'cost'), (replace(config, max_input_tokens=1024), 'token')):
        before = dict(counters)
        try:
            _client(settings, counters).complete('Synthetic rejected probe.', '{}', {'type': 'object'})
        except ReasoningError as exc:
            _check(message in str(exc), 'WRONG_MODEL_BUDGET_REJECTION')
        else:
            raise EvaluationError('MODEL_BUDGET_REJECTION_MISSING')
        _check(counters['token_counts'] == before['token_counts'] + 1 and
               counters['generations'] == before['generations'], 'REJECTED_PROBE_GENERATED')
        counters[message+'_rejections'] += 1


def _setup(base):
    root = base / 'vault'; root.mkdir()
    db = base / 'state.sqlite3'; store = FreyaStateStore(db)
    try:
        projects = ProjectService(store, root)
        for project in PROJECTS:
            folder = root / 'Projects' / project; folder.mkdir(parents=True)
            (folder / 'config.json').write_text('{}')
            req = projects.prepare({'name': project, 'canonical_path': f'Notion/{project}/{project}.md', 'aliases': [],
                'sources': [{'kind': 'repository', 'path': f'Projects/{project}', 'scope': 'tree'}]})
            projects.decide(req['request_id'], 'ACCEPT', reviewer='Synthetic operator', reason='Isolated controller evaluation.')
        # The complete project registry precedes every pinned evidence/task snapshot.
        for project in PROJECTS:
            chat = root / 'Projects' / project / 'design.freya-chat.json'
            chat.write_bytes(encoded({'schema': 'freya.conversation.v1', 'id': project.lower()+'-trial',
                'title': 'Synthetic project decision', 'messages': [{'id': 'owner-decision', 'role': 'user',
                    'speaker': 'Synthetic operator', 'intent': 'decision', 'timestamp': '2026-12-08T00:00:00+05:30',
                    'blocks': [{'type': 'text', 'text': f'Use PostgreSQL for {project}.'}]}]}))
            rel = str(chat.relative_to(root)); store.touch_seen(rel, hash_file(chat))
            pipeline.handle_file(chat, rel, 'changed', store)
        runner = TaskRunner(db, root, base/'tasks')
    except BaseException:
        store._conn.close()
        raise
    return root, store, runner


def _history(workspace):
    result = {}
    for path in workspace.glob('*/*'):
        if path.name in ('.lock', '.control.lock'):
            continue
        _check(not path.is_symlink() and path.is_file(), 'UNEXPECTED_TASK_HISTORY_ENTRY')
        result[str(path.relative_to(workspace))] = sha256(path.read_bytes())
    return result


def _preserved(before, after, *, mutable_events=(), allowed_additions=()):
    sealed_dirs = {key.split('/')[0] for key in before}
    return (all(key in after and (key in mutable_events or after[key] == value) for key, value in before.items()) and
            all(key.split('/')[0] not in sealed_dirs or key in allowed_additions for key in after.keys()-before.keys()))


def _sources(root, store):
    db = Path(store.db_path)
    return {'sources': {str(p.relative_to(root)): sha256(p.read_bytes()) for p in root.rglob('*') if p.is_file()},
            'database': sha256('\n'.join(store._conn.iterdump()).encode()),
            'database_files': {p.name: sha256(p.read_bytes()) for p in (db, Path(str(db)+'-wal')) if p.exists()}}


def _binding(runner, task):
    inspected = runner.inspect(task['task_id'])
    return {k: inspected[k] for k in ('task_id', 'plan_hash', 'journal_hash')}


def _run(runner, task):
    return runner.run(task['task_id'], task['plan_hash'])


def _target(runner, project, cycle, counters, metrics):
    goal = f'Cycle {cycle+1}: check {project} configuration and quote the recorded decision.'
    selected = runner.prepare_goal(project, f'Cycle {cycle+1}: check {project} configuration.', ['brief', 'json-check'], query='PostgreSQL',
        paths=[f'Projects/{project}/config.json'], client=_client(_config(), counters))
    _check(selected['status'] == 'PREPARED' and selected['selection']['method'] == 'openai', 'MODEL_SELECTION_NOT_EXERCISED')
    metrics.append(selected['model_metrics'])
    brief = runner.prepare(project, f'Cycle {cycle+1}: quote the recorded {project} decision.', 'PostgreSQL')
    preview = runner.inspect(brief['task_id'])['plan']
    _check(any(e['authority'] == 'UNVERIFIED_EXPORT_METADATA' and e.get('role') == 'user' and
               e['source_freshness'] == 'SOURCE_MATCH' and e['citation']['source_hash'] and
               e['citation'].get('json_pointer') for e in preview['packet']['evidence']),
           'ATTRIBUTABLE_EVIDENCE_MISSING')
    children = [{k: t[k] for k in ('task_id', 'plan_hash')} for t in (selected, brief)]
    parent = runner.prepare_sequence(project, goal, children, cancellable=True)
    runner.cancel(parent['task_id'], parent['plan_hash'])
    _check(_run(runner, parent)['status'] == 'CANCELLED', 'PARENT_CANCEL_FAILED')
    observed = runner.inspect(parent['task_id'])
    target = runner.prepare_continuation(parent['task_id'], parent['plan_hash'], observed['journal_hash'], claimed=True)
    return target


def _cycle(runner, root, store, cycle, counters, metrics, previous_success):
    scenario = SCENARIOS[cycle % len(SCENARIOS)]
    offset = cycle % len(PROJECTS); projects = PROJECTS[offset:] + PROJECTS[:offset]
    for project in PROJECTS:
        data = b'{"invalid":' if scenario == 'invalid_json' and project == projects[1] else encoded({'cycle': cycle+1, 'project': project})
        (root/'Projects'/project/'config.json').write_bytes(data)
    stale_checked = False
    if previous_success is not None:
        try: runner.verify(previous_success['task_id'])
        except TaskError as exc:
            _check(str(exc) == 'STALE_SOURCE_OR_CATALOG', 'UNEXPECTED_OLD_RESULT_VERIFY_ERROR')
            stale_checked = True
        _check(stale_checked, 'OLD_RESULT_WRONGLY_FRESH_AFTER_SOURCE_CHANGE')
    before = _sources(root, store)
    _cost_probes(counters, metrics)
    before_planning = counters['generations']
    targets = [_target(runner, project, cycle, counters, metrics) for project in projects]
    planning_generations = counters['generations']-before_planning
    _check(planning_generations == len(projects), 'UNEXPECTED_PLANNING_CALL_COUNT')
    queue = runner.prepare_execution([_binding(runner, t) for t in targets], priorities=[4, 9, 0],
                                     max_seconds=1 if scenario == 'budget' else 60)
    planned = runner.inspect(queue['task_id'])['plan']
    ordered = [next(t for t in targets if t['task_id'] == e['target']['task_id']) for e in planned['entries']]
    _check([e['priority'] for e in planned['entries']] == [9, 4, 0], 'PRIORITY_ORDER_CHANGED')
    model_before_execution = dict(counters)
    backend = runner.scheduled_execution
    original_record, original_runtime, original_elapsed = backend._record, backend._runtime, backend._elapsed
    clock = [0]
    if scenario == 'budget':
        backend._runtime = lambda plan: None
        backend._elapsed = lambda runtime: clock[0]
        # _record treats None as an inspection record, so pass an explicit sample.
    def record(handle, events, digest, state, **detail):
        if scenario == 'lost_receipt' and state == 'STEP_SUCCEEDED':
            raise _LostReceipt()
        if scenario == 'budget':detail['_elapsed_ns'] = clock[0]
        original_record(handle, events, digest, state, **detail)
        if state == 'STEP_SUCCEEDED':
            if scenario == 'cancel':runner.cancel(queue['task_id'], queue['plan_hash'])
            if scenario == 'budget':clock[0] = 1_000_000_000
    backend._record = record
    try:
        try: result = _run(runner, queue)
        except _LostReceipt:
            _check(scenario == 'lost_receipt', 'UNEXPECTED_RECEIPT_FAULT')
            interrupted_history = _history(runner.brief.workspace.root)
            interrupted = runner.report_queues([queue['task_id']])
            _check(interrupted_history == _history(runner.brief.workspace.root), 'OBSERVATION_HISTORY_CHANGED')
            _check(interrupted['receipt_counts']['ADMITTED_NO_COMPLETION_RECEIPT'] == 1,
                   'LOST_RECEIPT_WRONGLY_ADOPTED')
            result = None
    finally:
        backend._record, backend._runtime, backend._elapsed = original_record, original_runtime, original_elapsed
    if result is None:
        result = _run(runner, queue)
    expected = {'success': 'SUCCEEDED', 'cancel': 'CANCELLED', 'budget': 'BUDGET_EXHAUSTED',
                'lost_receipt': 'RECOVERY_REQUIRED', 'invalid_json': 'FAILED'}[scenario]
    _check(result['status'] == expected, 'UNEXPECTED_QUEUE_STOP')
    _check(len(result['completed']) == (3 if scenario == 'success' else 1 if scenario in ('cancel','budget') else 0),
           'UNEXPECTED_COMPLETION_RECEIPTS')
    _check(_run(runner, queue).get('replayed') is True, 'TERMINAL_REPLAY_NOT_LOCAL')
    succeeded = []
    for index, target in enumerate(ordered):
        state = runner.inspect(target['task_id'])['status']
        expected_state = ('SUCCEEDED' if scenario == 'success' or index == 0 and scenario != 'invalid_json' else
                          'FAILED' if index == 0 else 'PREPARED')
        _check(state == expected_state, 'LATER_TARGET_CHANGED_OR_WRONG_OUTCOME')
        if state == 'SUCCEEDED':
            _check(runner.verify(target['task_id'])['status'] == 'SUCCEEDED', 'TARGET_NOT_INDEPENDENTLY_VERIFIED')
            succeeded.append(target)
    if scenario == 'success':
        _check(len(runner.verify(queue['task_id'])['verification']) == 3, 'QUEUE_NOT_INDEPENDENTLY_VERIFIED')
    if scenario == 'invalid_json':
        first = runner.inspect(ordered[0]['task_id'])['plan']['children'][0]
        _check(runner.verify(first['task_id'])['status'] == 'FAILED', 'FAILED_DIAGNOSTIC_NOT_VERIFIED')
    sealed = _history(runner.brief.workspace.root)
    selected_queues = [queue['task_id']]
    if scenario != 'success':
        remaining = ordered[1:]
        next_queue = runner.prepare_execution([_binding(runner, t) for t in remaining], max_seconds=60)
        _check(_run(runner, next_queue)['status'] == 'SUCCEEDED', 'EXPLICIT_REQUEUE_FAILED')
        _check(len(runner.verify(next_queue['task_id'])['verification']) == 2, 'REQUEUE_NOT_VERIFIED')
        selected_queues.append(next_queue['task_id']); succeeded.extend(remaining)
    after = _history(runner.brief.workspace.root)
    # The untouched targets intentionally advance; prior stopped/completed work does not.
    mutable, additions = set(), set()
    if scenario != 'success':
        for target in ordered[1:]:
            plan = runner.inspect(target['task_id'])['plan']
            mutable.update(t['task_id']+'/events.jsonl' for t in [target, *plan['children']])
            for child in plan['children']:
                backend = runner._backend(child['task_id'])
                _check(backend in (runner.brief, runner.check), 'UNEXPECTED_TRIAL_CHILD')
                additions.add(child['task_id']+('/brief.md' if backend is runner.brief else '/check.json'))
    stopped_history_preserved = _preserved(sealed, after, mutable_events=mutable, allowed_additions=additions)
    _check(stopped_history_preserved, 'STOPPED_HISTORY_CHANGED')
    observation_history = _history(runner.brief.workspace.root)
    reporting = runner.report_queues(selected_queues)
    _check(reporting['status'] == 'REPORTED' and len(reporting['projects']) == 3 and
           reporting['result_freshness'] == 'NOT_CHECKED', 'REPORT_SCOPE_OR_FRESHNESS_CHANGED')
    _check(len(reporting['overlapping_targets']) == (0 if scenario == 'success' else 2), 'OVERLAP_HISTORY_MERGED')
    _check(reporting['receipt_counts']['COMPLETED_RECEIPT'] == (2 if scenario in ('lost_receipt','invalid_json') else 3),
           'UNRECEIPTED_COMPLETION_WRONGLY_COUNTED')
    partial = runner.report_queues([*selected_queues, 'task-'+'f'*32])
    _check(partial['status'] == 'PARTIAL' and partial['queues_unavailable'] == 1 and
           partial['queues_observed'] == len(selected_queues) and
           partial['receipt_counts'] == reporting['receipt_counts'], 'PARTIAL_COVERAGE_LOST')
    outcomes = []
    succeeded_ids = {t['task_id'] for t in succeeded}
    for target in ordered:
        final = runner.inspect(target['task_id'])
        outcomes.append({'project': final['plan']['project'], 'goal': final['plan']['goal'],
            'task_id': target['task_id'], 'plan_hash': final['plan_hash'], 'journal_hash': final['journal_hash'],
            'recorded_state': final['status'], 'independent_check': 'VERIFIED_SUCCESS' if target['task_id'] in succeeded_ids
                else 'FAILED_CHILD_DIAGNOSTIC_VERIFIED_PARENT_FAILED'})
    _check(model_before_execution == counters, 'MODEL_CALLED_DURING_EXECUTION_OR_OBSERVATION')
    _check(observation_history == _history(runner.brief.workspace.root), 'OBSERVATION_HISTORY_CHANGED')
    sources_unchanged = before == _sources(root, store)
    _check(sources_unchanged and not (root/'Notion').exists(), 'SOURCE_DATABASE_OR_CANONICAL_CHANGED')
    return {'cycle': cycle+1, 'scenario': scenario, 'recorded_stop': result['status'],
        'projects': list(projects), 'planning_generations': planning_generations,
        'successful_targets': sum(o['recorded_state'] == 'SUCCEEDED' for o in outcomes),
        'expected_failed_targets': sum(o['recorded_state'] == 'FAILED' for o in outcomes),
        'unreceipted_successes': len(succeeded)-reporting['receipt_counts']['COMPLETED_RECEIPT'],
        'explicit_requeued_targets': len(remaining) if len(selected_queues) > 1 else 0,
        'execution_model_calls': counters['generations']-model_before_execution['generations'],
        'old_result_staleness_checked': stale_checked, 'queue_observations': [
            {k: q[k] for k in ('task_id','plan_hash','journal_hash','recorded_state')} for q in reporting['queues']],
        'report_hash': reporting['report_hash'], 'partial_report_hash': partial['report_hash'],
        'target_outcomes': outcomes, 'source_database_unchanged': sources_unchanged,
        'stopped_history_preserved': stopped_history_preserved, 'checks_passed': True}, succeeded[0]


def evaluate(*, cycles=5):
    _validate(cycles)
    start = time.perf_counter()
    counters = {'token_counts': 0, 'generations': 0, 'cost_rejections': 0, 'token_rejections': 0}
    metrics = []; rows = []; times = []
    with tempfile.TemporaryDirectory(prefix='freya-controller-trial-') as tmp:
        base = Path(tmp).resolve(); root, store, runner = _setup(base)
        try:
            previous_success = None; history = {}
            for cycle in range(cycles):
                cycle_start = time.perf_counter()
                row, previous_success = _cycle(runner, root, store, cycle, counters, metrics, previous_success)
                current = _history(runner.brief.workspace.root)
                row['prior_cycle_history_preserved'] = _preserved(history, current)
                _check(row['prior_cycle_history_preserved'], 'PRIOR_CYCLE_HISTORY_CHANGED')
                history = current; rows.append(row); times.append((time.perf_counter()-cycle_start)*1000)
        finally:
            store._conn.close()
    result = {'schema': SCHEMA, 'status': 'PASS', 'mode': 'OFFLINE_SYNTHETIC_THREE_PROJECTS',
        'projects': list(PROJECTS), 'cycles': cycles, 'scenarios': rows,
        'elapsed_ms': round((time.perf_counter()-start)*1000), 'cycle_timings': distribution(times),
        'checks_passed': True, 'live_requests': 0, 'credentials_used': False, 'canonical_operations': 0,
        'production_operations': 0, 'live_model_cost_usd': 0,
        'model_simulation': {**counters, 'planning_generations': sum(r['planning_generations'] for r in rows),
            'budget_probe_generations': counters['generations']-sum(r['planning_generations'] for r in rows),
            'input_tokens': sum(m['input_tokens'] for m in metrics),
            'output_tokens': sum(m['output_tokens'] for m in metrics),
            'estimated_cost_usd_at_synthetic_rates': round(sum(m['estimated_cost_usd'] for m in metrics), 9),
            'reserved_cost_usd_at_synthetic_rates': round(sum(m['reserved_cost_usd'] for m in metrics), 9),
            'rejected_pre_generation_cost_probes': counters['cost_rejections'],
            'rejected_pre_generation_token_probes': counters['token_rejections'],
            'execution_reporting_verification_replay_model_calls': sum(r['execution_model_calls'] for r in rows)},
        'scope': 'Temporary fixture cycles; no production trial, shared spending ledger or invoice guarantee.'}
    result = _redact(result); result['report_hash'] = sha256(encoded(result))
    _check(len(encoded(result)) <= MAX_REPORT_BYTES, 'EVALUATION_REPORT_BYTE_LIMIT')
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cycles', type=int, default=5, help='1–30 temporary cycles; five covers every scenario')
    parser.add_argument('--output', type=Path, help='Create a new aggregate report file; existing files are refused')
    args = parser.parse_args(argv)
    try:
        result = evaluate(cycles=args.cycles)
        body = json.dumps(result, indent=2).encode()+b'\n'
        _check(len(body) <= MAX_REPORT_BYTES, 'EVALUATION_REPORT_BYTE_LIMIT')
        if args.output:
            fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, 'wb') as stream:stream.write(body)
        print(body.decode(), end='')
        return 0
    except (OSError, ValueError, sqlite3.Error, RuntimeError, KeyError, TypeError, AttributeError, RecursionError) as exc:
        code = str(exc) if isinstance(exc, EvaluationError) else 'EVALUATION_UNAVAILABLE'
        print(json.dumps({'schema': SCHEMA, 'status': 'FAIL', 'error': code}))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
