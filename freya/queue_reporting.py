"""Bounded historical observations of explicitly selected execution queues."""
from .review import _redact
from .task_tools import TaskError, encoded, sha256

SCHEMA = 'freya.queue-report.v1'
MAX_QUEUES = 10
MAX_REPORT_BYTES = 256000
RECEIPTS = ('COMPLETED_RECEIPT', 'ADMITTED_NO_COMPLETION_RECEIPT', 'NO_ADMISSION_RECEIPT')


def _queue(runner, task_id):
    backend = runner._backend(task_id)
    if backend not in (runner.execution, runner.scheduled_execution):
        raise TaskError('QUEUE_REPORT_REQUIRES_EXECUTION_QUEUE')
    snapshot = backend.reconcile(task_id)
    plan, events = snapshot['plan'], snapshot['events']
    completed = {e['detail']['index']: e['detail'] for e in events if e['state'] == 'STEP_SUCCEEDED'}
    admitted = {e['detail']['index'] for e in events if e['state'] == 'STEP_STARTED'}
    scheduled = backend is runner.scheduled_execution
    targets = []
    for index, entry in enumerate(plan['entries']):
        receipt = completed.get(index)
        targets.append({'index': index, 'project': entry['plan']['project'], 'goal': entry['plan']['goal'],
            'prepared_target': dict(entry['target']),
            'priority': entry['priority'] if scheduled else None,
            'input_index': entry['input_index'] if scheduled else index,
            'receipt_state': RECEIPTS[0] if receipt else RECEIPTS[1] if index in admitted else RECEIPTS[2],
            'completion_receipt': dict(receipt) if receipt else None})
    return {'task_id': task_id, 'availability': 'LOCAL_SNAPSHOT', 'queue_schema': plan['schema'],
        'plan_hash': snapshot['plan_hash'], 'journal_hash': snapshot['journal_hash'],
        'recorded_state': snapshot['status'], 'last_event': dict(events[-1]),
        'cancellation_requested': snapshot['cancellation_requested'], 'next_step': snapshot['next_step'],
        'ordering': 'HIGHER_PRIORITY_FIRST_STABLE_INPUT_ORDER' if scheduled else 'FIXED_INPUT_ORDER',
        'budget': dict(plan['budget']) if scheduled else None,
        'recorded_elapsed_ns': snapshot['recorded_elapsed_ns'] if scheduled else None,
        'elapsed_freshness': 'RECORDED_NOT_RUNNING' if scheduled else 'NOT_APPLICABLE',
        'targets': targets}


def _unavailable(task_id, exc):
    code = ('QUEUE_BUSY' if isinstance(exc, TaskError) and str(exc) == 'TASK_BUSY' else
            'QUEUE_NOT_FOUND' if isinstance(exc, FileNotFoundError) else
            'NOT_AN_EXECUTION_QUEUE' if isinstance(exc, TaskError) and str(exc) in
                {'QUEUE_REPORT_REQUIRES_EXECUTION_QUEUE', 'UNSUPPORTED_TASK_PLAN'} else
            'QUEUE_RECORD_UNAVAILABLE')
    return {'task_id': task_id, 'availability': 'UNAVAILABLE', 'code': code,
            'next_step': 'INSPECT_QUEUE_NO_AUTOMATIC_RESUME'}


def report(runner, queue_ids):
    if not isinstance(queue_ids, list) or not 1 <= len(queue_ids) <= MAX_QUEUES:
        raise TaskError('QUEUE_REPORT_LIMIT')
    for task_id in queue_ids:
        runner.brief.workspace._id(task_id)
    if len(set(queue_ids)) != len(queue_ids):
        raise TaskError('DUPLICATE_REPORT_QUEUE')
    queues = []
    for task_id in queue_ids:
        try:
            queues.append(_queue(runner, task_id))
        except (TaskError, OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError, RecursionError) as exc:
            queues.append(_unavailable(task_id, exc))
    projects, overlaps, bindings = {}, {}, set()
    totals = {state: 0 for state in RECEIPTS}
    for queue in queues:
        for target in queue.get('targets', []):
            project = target['project']
            group = projects.setdefault(project, {'project': project, 'queue_ids': [],
                'target_occurrences': 0, 'receipt_counts': {state: 0 for state in RECEIPTS}})
            if queue['task_id'] not in group['queue_ids']:
                group['queue_ids'].append(queue['task_id'])
            group['target_occurrences'] += 1
            group['receipt_counts'][target['receipt_state']] += 1
            totals[target['receipt_state']] += 1
            binding = target['prepared_target']
            bindings.add((binding['task_id'], binding['plan_hash']))
            overlaps.setdefault(binding['task_id'], []).append({'queue_id': queue['task_id'],
                'queue_plan_hash': queue['plan_hash'], 'target_plan_hash': binding['plan_hash'],
                'receipt_state': target['receipt_state']})
    available = sum(q['availability'] == 'LOCAL_SNAPSHOT' for q in queues)
    result = _redact({'schema': SCHEMA, 'status': 'REPORTED' if available == len(queues) else 'PARTIAL',
        'authority': 'OBSERVE_EXPLICIT_QUEUES_ONLY',
        'consistency': 'PER_QUEUE_LEASED_NOT_ATOMIC_ACROSS_QUEUES',
        'aggregate_scope': 'AVAILABLE_QUEUE_ENTRY_OCCURRENCES_ONLY',
        'target_freshness': 'NOT_CHECKED', 'result_freshness': 'NOT_CHECKED',
        'lineage_freshness': 'NOT_CHECKED', 'source_freshness': 'NOT_CHECKED',
        'queues_requested': len(queues), 'queues_observed': available, 'queues_unavailable': len(queues)-available,
        'target_occurrences': sum(totals.values()), 'unique_target_plan_bindings': len(bindings),
        'receipt_counts': totals, 'queues': queues, 'projects': list(projects.values()),
        'overlapping_targets': [{'task_id': task_id, 'occurrences': rows} for task_id, rows in overlaps.items() if len(rows) > 1],
        'canonical_operations': 0, 'remote_writes': 0, 'model_called': False})
    result['report_hash'] = sha256(encoded(result))
    if len(encoded(result)) > MAX_REPORT_BYTES:
        raise TaskError('QUEUE_REPORT_BYTE_BUDGET_EXCEEDED')
    return result
