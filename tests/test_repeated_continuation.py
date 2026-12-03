"""Bounded lineage and restart inspection cannot retry or silently approve work."""
import json
import pytest
from freya import task_cli
from freya.task_tools import TaskError, TaskHandle, encoded
from test_task_sequences import runner, env, wire, child, bind, run, folder, rewrite
from test_sequence_continuation import stopped, prepare as one_hop


def prepare(runner, source):
    snapshot = runner.inspect(source['task_id'])
    return runner.prepare_continuation(source['task_id'], source['plan_hash'], snapshot['journal_hash'], repeatable=True)


def stop(runner, parent, monkeypatch, after=0):
    with monkeypatch.context() as patch:
        if after:
            target = parent['plan']['children'][after - 1]['task_id']
            backend = runner._backend(target)
            original = backend._run_locked
            def action(handle, task_id, digest):
                result = original(handle, task_id, digest)
                if task_id == target:
                    runner.cancel(parent['task_id'], parent['plan_hash'])
                return result
            patch.setattr(backend, '_run_locked', action)
        else:
            runner.cancel(parent['task_id'], parent['plan_hash'])
        assert run(runner, parent)['status'] == 'CANCELLED'


def history(runner, tasks):
    return {str(p): p.read_bytes() for task in tasks for p in folder(runner, task).iterdir()
            if p.name not in ('.lock', '.control.lock')}


@pytest.mark.parametrize('legacy', [False, True])
@pytest.mark.parametrize('count', [0, 1])
def test_repeated_stops_preserve_every_ancestor_and_never_repeat_actions(runner, monkeypatch, wire, legacy, count):
    source, tasks = stopped(runner, monkeypatch, count)
    first = one_hop(runner, source) if legacy else prepare(runner, source)
    stop(runner, first, monkeypatch, 1)
    saved = history(runner, [source, first, *tasks[:count + 1]])
    final = prepare(runner, first)
    receipt = final['plan']['continuation']
    assert final['plan']['schema'] == 'freya.sequence-task.v6'
    assert [s['task_id'] for s in receipt['sources']] == [source['task_id'], first['task_id']]
    assert len(receipt['prefix']) == count + 1
    assert run(runner, final)['status'] == 'SUCCEEDED'
    assert len(runner.verify(final['task_id'])['verification']) == 3
    calls = len(wire[0])
    assert run(runner, final)['replayed'] and len(wire[0]) == calls
    assert saved == history(runner, [source, first, *tasks[:count + 1]])
    assert all(runner.inspect(t['task_id'])['status'] == 'SUCCEEDED' for t in tasks)


def test_lineage_verifies_each_prefix_once_under_all_leases(runner, monkeypatch, wire):
    source, tasks = stopped(runner, monkeypatch, 1, kinds=['github-check', 'brief', 'json-check'])
    first = prepare(runner, source)
    stop(runner, first, monkeypatch, 1)
    original = runner.github._verify_locked
    calls = []
    def verify(*args):
        calls.append(True)
        for t in [source, first, *tasks]:
            with pytest.raises(TaskError, match='TASK_BUSY'):
                run(runner, t)
        for t in [source, first]:
            with pytest.raises(TaskError, match='TASK_BUSY'):
                runner.cancel(t['task_id'], t['plan_hash'])
        return original(*args)
    monkeypatch.setattr(runner.github, '_verify_locked', verify)
    final = prepare(runner, first)
    assert len(calls) == 1
    assert run(runner, final)['status'] == 'SUCCEEDED' and len(calls) == 2
    assert len(runner.verify(final['task_id'])['verification']) == 3 and len(calls) == 3
    network = len(wire[0])
    assert run(runner, final)['replayed'] and len(calls) == 3 and len(wire[0]) == network


def test_four_sources_are_allowed_then_fifth_is_refused_without_new_plan(runner, monkeypatch):
    source, _ = stopped(runner, monkeypatch, 0)
    for count in range(1, 5):
        source = prepare(runner, source)
        assert len(source['plan']['continuation']['sources']) == count
        stop(runner, source, monkeypatch)
    before = len(list(runner.brief.workspace.root.iterdir()))
    with pytest.raises(TaskError, match='CONTINUATION_DEPTH_LIMIT'):
        prepare(runner, source)
    assert len(list(runner.brief.workspace.root.iterdir())) == before


@pytest.mark.parametrize('unflushed', [False, True])
def test_repeated_interruption_adopts_only_admitted_success(runner, monkeypatch, wire, unflushed):
    source, tasks = stopped(runner, monkeypatch, 1)
    first = prepare(runner, source)
    original = TaskHandle.append_event
    boundary = 'STEP_SUCCEEDED' if unflushed else 'STEP_STARTED'
    def append(handle, event):
        if event['plan_hash'] == first['plan_hash'] and event['state'] == boundary:
            raise KeyboardInterrupt()
        return original(handle, event)
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle, 'append_event', append)
        with pytest.raises(KeyboardInterrupt):
            run(runner, first)
    saved = history(runner, [first])
    assert runner.reconcile(first['task_id'])['next_step'] == 'INTERRUPTED_PARENT_NEEDS_RECORDING'
    assert saved == history(runner, [first])
    with pytest.raises(TaskError, match='SOURCE_NOT_SAFELY_STOPPED'):
        prepare(runner, first)
    assert run(runner, first)['status'] == 'RECOVERY_REQUIRED'
    final = prepare(runner, first)
    assert len(final['plan']['continuation']['prefix']) == 1 + unflushed
    assert run(runner, final)['status'] == 'SUCCEEDED'


@pytest.mark.parametrize('change', ['journal', 'cancel', 'plan', 'prefix_artifact', 'prefix_source', 'suffix_state', 'suffix_output'])
def test_every_ancestor_and_child_pin_is_rechecked_before_suffix(runner, env, monkeypatch, wire, change):
    source, tasks = stopped(runner, monkeypatch, 1)
    first = prepare(runner, source)
    stop(runner, first, monkeypatch, 1)
    final = prepare(runner, first)
    if change == 'journal':
        path = folder(runner, source) / 'events.jsonl'
        events = [json.loads(l) for l in path.read_bytes().splitlines()]
        events[-1]['time'] = 'changed'
        path.write_bytes(b''.join(encoded(e) + b'\n' for e in events))
    elif change == 'cancel':
        (folder(runner, source) / 'cancel.json').unlink()
    elif change == 'plan':
        rewrite(runner, source, lambda p: p.update(goal='Changed goal.'))
    elif change == 'prefix_artifact':
        (folder(runner, tasks[0]) / 'brief.md').write_text('changed')
    elif change == 'prefix_source':
        env[1].write_text(env[1].read_text() + ' changed')
    elif change == 'suffix_state':
        run(runner, tasks[2])
    else:
        path = folder(runner, tasks[2]) / 'service.json'
        path.write_text('unknown')
        path.chmod(0o600)
    calls = len(wire[0])
    with pytest.raises((TaskError, OSError)):
        run(runner, final)
    assert runner.inspect(final['task_id'])['status'] == 'PREPARED' and len(wire[0]) == calls


@pytest.mark.parametrize('mutate', [
    lambda p: p.update(goal='Different goal.'),
    lambda p: p['continuation']['sources'].pop(0),
    lambda p: p['continuation']['sources'].reverse(),
    lambda p: p['continuation']['sources'].append(p['continuation']['sources'][0]),
    lambda p: p['continuation']['sources'][0].update(task_id=p['task_id']),
    lambda p: p['continuation']['sources'][0].update(plan_hash='f' * 64),
    lambda p: p['continuation']['sources'][0].update(journal_hash='f' * 64),
    lambda p: p['continuation']['sources'][0].update(cancel_sha256=None),
    lambda p: p['continuation'].update(prefix=[]),
    lambda p: p['continuation']['prefix'][0].update(verification_sha256='f' * 64),
    lambda p: p['children'].reverse(),
    lambda p: p['profile'].update(max_source_sequences=99),
    lambda p: p['continuation'].update(extra='authority'),
])
def test_rehashed_lineage_cannot_expand_or_forge_work(runner, monkeypatch, wire, mutate):
    source, tasks = stopped(runner, monkeypatch, 1)
    first = prepare(runner, source)
    stop(runner, first, monkeypatch)
    final = prepare(runner, first)
    digest = rewrite(runner, final, mutate)
    with pytest.raises(TaskError):
        runner.sequence.run(final['task_id'], digest)
    assert all(runner.inspect(t['task_id'])['status'] == 'PREPARED' for t in tasks[1:])
    assert wire[0] == []


def test_unadmitted_external_success_does_not_become_prefix(runner, monkeypatch):
    source, tasks = stopped(runner, monkeypatch, 0)
    first = prepare(runner, source)
    stop(runner, first, monkeypatch)
    run(runner, tasks[0])
    with pytest.raises(TaskError, match='PREFIX_NOT_ATTESTED'):
        prepare(runner, first)


@pytest.mark.parametrize('state', ['STARTED', 'FAILED', 'ROLLED_BACK'])
def test_uncertain_failed_and_recovered_suffix_is_refused(runner, monkeypatch, state):
    from freya.tasks import _record
    source, tasks = stopped(runner, monkeypatch, 1, kinds=['brief'] * 3)
    first = prepare(runner, source)
    stop(runner, first, monkeypatch)
    with runner.brief.workspace.task(tasks[1]['task_id']) as handle:
        _, _, events = runner.brief._load(handle, tasks[1]['task_id'])
        _record(handle, events, tasks[1]['plan_hash'], 'STARTED')
        if state == 'FAILED':
            _record(handle, events, tasks[1]['plan_hash'], state, code='fixture')
        elif state == 'ROLLED_BACK':
            _record(handle, events, tasks[1]['plan_hash'], state)
    assert runner.reconcile(first['task_id'])['next_step'] == 'CHILD_RECOVERY_REVIEW_REQUIRED'
    with pytest.raises(TaskError):
        prepare(runner, first)


def test_reconcile_is_read_only_and_never_checks_freshness_or_actions(runner, monkeypatch):
    source, tasks = stopped(runner, monkeypatch, 1)
    saved = history(runner, [source, *tasks])
    def forbidden(*args, **kwargs):
        raise AssertionError('restart inspection attempted work')
    for backend in [runner.brief, runner.check, runner.github]:
        monkeypatch.setattr(backend, '_run_locked', forbidden)
        monkeypatch.setattr(backend, '_verify_locked', forbidden)
    monkeypatch.setattr(TaskHandle, 'append_event', forbidden)
    monkeypatch.setattr(TaskHandle, 'create', forbidden)
    report = runner.reconcile(source['task_id'])
    assert report['authority'] == 'INSPECTION_ONLY' and report['model_called'] is False
    assert report['next_step'] == 'CONTINUATION_PREVIEW_AVAILABLE'
    assert report['journal_hash'] == runner.inspect(source['task_id'])['journal_hash']
    assert report['artifact_integrity'] == report['source_freshness'] == report['lineage_validation'] == 'NOT_CHECKED'
    assert [c['status'] for c in report['children']] == ['SUCCEEDED', 'PREPARED', 'PREPARED']
    assert saved == history(runner, [source, *tasks])


def test_cli_repeatable_and_reconcile_and_prepared_pending_success_classification(runner, env, monkeypatch, wire, capsys):
    source, _ = stopped(runner, monkeypatch, 1)
    snapshot = runner.inspect(source['task_id'])
    args = ['--db-path', str(env[2].db_path), '--vault-root', str(env[0]), '--task-dir', str(runner.brief.workspace.root)]
    assert task_cli.main(args + ['prepare-continuation', source['task_id'], '--expected-plan', source['plan_hash'],
                                '--expected-journal', snapshot['journal_hash'], '--repeatable']) == 0
    final = json.loads(capsys.readouterr().out)
    assert final['plan']['schema'] == 'freya.sequence-task.v6'
    assert runner.reconcile(final['task_id'])['next_step'] == 'PREPARED_NOT_STARTED'
    assert task_cli.main(args + ['reconcile', final['task_id']]) == 0
    assert json.loads(capsys.readouterr().out)['authority'] == 'INSPECTION_ONLY'
    assert run(runner, final)['status'] == 'SUCCEEDED'
    assert runner.reconcile(final['task_id'])['next_step'] == 'HISTORICAL_SUCCESS_NOT_REVERIFIED'
    tasks = [child(runner, 'brief') for _ in range(2)]
    parent = runner.prepare_sequence('UsageOS', 'Goal.', [bind(t) for t in tasks], cancellable=True)
    runner.cancel(parent['task_id'], parent['plan_hash'])
    assert runner.reconcile(parent['task_id'])['next_step'] == 'CANCEL_REQUEST_PENDING'


@pytest.mark.parametrize('policy', [None, 1, 'yes', []])
def test_repeatable_policy_is_strict(runner, policy):
    with pytest.raises(TaskError, match='INVALID_CONTINUATION_POLICY'):
        runner.prepare_continuation('task-invalid', 'f' * 64, 'f' * 64, repeatable=policy)


@pytest.mark.parametrize('modeled', [False, True])
@pytest.mark.parametrize('cancellable', [False, True])
def test_all_original_sequence_versions_can_start_bounded_lineage(runner, monkeypatch, modeled, cancellable):
    from test_sequence_ordering import model
    tasks = [child(runner, 'brief') for _ in range(2)]
    source = runner.prepare_sequence('UsageOS', 'Goal.', [bind(t) for t in tasks], cancellable=cancellable,
                                    **({'client': model(['step1', 'step2'])} if modeled else {}))
    original = TaskHandle.append_event
    def append(handle, event):
        if event['plan_hash'] == source['plan_hash'] and event['state'] == 'STEP_STARTED':
            raise KeyboardInterrupt()
        return original(handle, event)
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle, 'append_event', append)
        with pytest.raises(KeyboardInterrupt):
            run(runner, source)
    assert run(runner, source)['status'] == 'RECOVERY_REQUIRED'
    final = prepare(runner, source)
    assert final['plan']['continuation']['prefix'] == []
    assert run(runner, final)['status'] == 'SUCCEEDED'


def test_completed_replay_ignores_ancestor_availability_but_checks_all_artifacts(runner, monkeypatch, wire):
    source, tasks = stopped(runner, monkeypatch, 1)
    first = prepare(runner, source)
    stop(runner, first, monkeypatch, 1)
    final = prepare(runner, first)
    assert run(runner, final)['status'] == 'SUCCEEDED'
    saved = history(runner, [final])
    (folder(runner, source) / 'plan.json').unlink()
    calls = len(wire[0])
    assert run(runner, final)['replayed'] and len(wire[0]) == calls
    with pytest.raises(TaskError):
        runner.verify(final['task_id'])
    assert saved == history(runner, [final])
    (folder(runner, tasks[0]) / 'brief.md').write_text('changed')
    assert run(runner, final)['status'] == 'RECOVERY_REQUIRED' and len(wire[0]) == calls
    assert runner.reconcile(final['task_id'])['next_step'] == 'MANUAL_RECOVERY_REVIEW'


def test_completed_child_after_last_parent_receipt_means_no_new_work(runner, monkeypatch, wire):
    source, tasks = stopped(runner, monkeypatch, 2)
    first = prepare(runner, source)
    original = TaskHandle.append_event
    def append(handle, event):
        if event['plan_hash'] == first['plan_hash'] and event['state'] == 'SUCCEEDED':
            raise KeyboardInterrupt()
        return original(handle, event)
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle, 'append_event', append)
        with pytest.raises(KeyboardInterrupt):
            run(runner, first)
    assert run(runner, first)['status'] == 'RECOVERY_REQUIRED'
    assert runner.reconcile(first['task_id'])['next_step'] == 'NO_UNTOUCHED_WORK'
    with pytest.raises(TaskError, match='NO_REMAINING'):
        prepare(runner, first)


@pytest.mark.parametrize('mutate', [
    lambda p: p['continuation']['sources'].pop(0),
    lambda p: p['continuation'].update(prefix=[]),
    lambda p: p.update(goal='Forged ancestor goal.'),
])
def test_rehashed_latest_ancestor_cannot_skip_links_or_rebind_root(runner, monkeypatch, mutate):
    source, _ = stopped(runner, monkeypatch, 1)
    first = prepare(runner, source)
    stop(runner, first, monkeypatch)
    second = prepare(runner, first)
    stop(runner, second, monkeypatch)
    second['plan_hash'] = rewrite(runner, second, mutate)
    with pytest.raises(TaskError):
        prepare(runner, second)


def test_child_task_reconcile_is_refused_and_missing_workspace_is_not_created(runner, env, tmp_path, capsys):
    task = child(runner, 'brief')
    with pytest.raises(TaskError, match='INVALID_SEQUENCE_PLAN'):
        runner.reconcile(task['task_id'])
    absent = tmp_path / 'absent-tasks'
    assert task_cli.main(['--db-path', str(env[2].db_path), '--vault-root', str(env[0]), '--task-dir', str(absent),
                          'reconcile', 'task-missing']) == 2
    assert not absent.exists()
