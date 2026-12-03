"""Explicit retries preserve history and cannot branch, drift scope or self-retry."""
import json
import urllib.error
import io
import pytest

from freya import task_cli
from freya.service_retries import TRANSIENT
from freya.task_tools import TaskError, TaskHandle, encoded
from freya import service_tasks, github_check
from test_task_sequences import runner, env, wire, child, bind, run, folder, rewrite
from test_service_tasks import response
from test_project_context import fingerprint


def failed(runner, wire, code='GITHUB_HTTP_429_NO_RETRY', *, selected=False):
    source = child(runner, 'github-check', selected=selected)
    if code == 'GITHUB_RUN_NOT_COMPLETED':
        wire[1].append(response(status='in_progress'))
    else:
        wire[1].append(urllib.error.HTTPError('synthetic-url', int(code.split('_')[2]), 'private prose', {}, io.BytesIO(b'private body')))
    assert run(runner, source)['status'] == 'FAILED'
    return source


def prepare(runner, source):
    view = runner.inspect(source['task_id'])
    return runner.prepare_retry(source['task_id'], source['plan_hash'], view['journal_hash'])


def history(runner, source):
    return {name: (folder(runner, source) / name).read_bytes() for name in ('plan.json', 'events.jsonl')}


@pytest.mark.parametrize('code', sorted(TRANSIENT))
@pytest.mark.parametrize('selected', [False, True])
def test_offline_retry_preserves_source_and_selected_goal_then_runs_verifies_and_replays(runner, env, wire, code, selected):
    source = failed(runner, wire, code, selected=selected)
    saved = history(runner, source); db = fingerprint(env[2])
    calls = len(wire[0])
    retry = prepare(runner, source)
    assert retry['plan']['schema'] == 'freya.github-check-task.v3' and len(wire[0]) == calls
    assert retry['plan']['retry']['goal'] == ('Use this fixed capability.' if selected else None)
    assert retry['plan']['request'] == runner.inspect(source['task_id'])['plan']['request']
    claim = runner.inspect(source['task_id'])['retry_successor']
    assert claim['task_id'] == retry['task_id'] and claim['plan_hash'] == retry['plan_hash']
    assert run(runner, retry)['status'] == 'SUCCEEDED' and len(wire[0]) == calls + 2
    assert runner.verify(retry['task_id'])['verification']['independent_fetch'] == 'MATCH'
    assert run(runner, retry)['replayed'] and len(wire[0]) == calls + 3
    assert saved == history(runner, source) and fingerprint(env[2]) == db
    assert not (folder(runner, source) / 'service.json').exists()


def test_preparation_returns_same_successor_and_complete_chain_has_only_two_retries(runner, wire):
    source = failed(runner, wire)
    first = prepare(runner, source)
    assert prepare(runner, source)['task_id'] == first['task_id']
    assert prepare(runner, source)['replayed']
    wire[1].append(urllib.error.HTTPError('synthetic', 503, 'private', {}, io.BytesIO()))
    assert run(runner, first)['status'] == 'FAILED'
    second = prepare(runner, first)
    assert len(second['plan']['retry']['sources']) == 2
    wire[1].append(urllib.error.HTTPError('synthetic', 503, 'private', {}, io.BytesIO()))
    assert run(runner, second)['status'] == 'FAILED'
    assert prepare(runner, first)['task_id'] == second['task_id']
    with pytest.raises(TaskError, match='RETRY_LIMIT_REACHED'):
        prepare(runner, second)
    assert len(list(runner.brief.workspace.root.iterdir())) == 3 and len(wire[0]) == 3


@pytest.mark.parametrize('code', [301, 400, 401, 403, 404, 501])
def test_nontransient_failure_is_not_retried(runner, wire, code):
    source = failed(runner, wire, f'GITHUB_HTTP_{code}_NO_RETRY')
    with pytest.raises(TaskError, match='NOT_ELIGIBLE'):
        prepare(runner, source)
    assert len(list(runner.brief.workspace.root.iterdir())) == 1


@pytest.mark.parametrize('status', ['in_progress', []])
def test_pending_or_malformed_status_is_not_retried_from_ambiguous_legacy_code(runner, wire, status):
    source = child(runner, 'github-check')
    wire[1].append(response(status=status))
    result = run(runner, source)
    assert result['status'] == 'FAILED' and result['receipt']['code'] == 'GITHUB_RUN_NOT_COMPLETED'
    with pytest.raises(TaskError, match='NOT_ELIGIBLE'):
        prepare(runner, source)
    assert len(wire[0]) == 1


@pytest.mark.parametrize('case', ['prepared', 'success', 'known_failure', 'transport', 'uncertain', 'recovered_success'])
def test_ineligible_or_uncertain_sources_never_launch_or_create_retries(runner, wire, case):
    source = child(runner, 'github-check')
    if case == 'known_failure':
        wire[1].extend([response(conclusion='failure')] * 2)
    elif case == 'transport':
        wire[1].append(TimeoutError('private'))
    elif case == 'uncertain':
        wire[1].extend([response(), TimeoutError('private')])
    if case != 'prepared':
        run(runner, source)
    if case == 'recovered_success':
        # A once-completed action remains ineligible after output recovery.
        run(runner, source)
        path = folder(runner, source) / 'service.json'
        path.unlink()
        assert run(runner, source)['status'] == 'RECOVERY_REQUIRED'
        assert runner.recover(source['task_id'], source['plan_hash'])['status'] == 'ROLLED_BACK'
    before = len(wire[0])
    with pytest.raises(TaskError, match='NOT_ELIGIBLE'):
        prepare(runner, source)
    assert len(wire[0]) == before and len(list(runner.brief.workspace.root.iterdir())) == 1


def test_explicit_recovery_can_authorize_new_read_after_uncertain_owned_report(runner, wire):
    source = child(runner, 'github-check')
    wire[1].extend([response(), TimeoutError('private')])
    assert run(runner, source)['status'] == 'RECOVERY_REQUIRED'
    with pytest.raises(TaskError):
        prepare(runner, source)
    assert runner.recover(source['task_id'], source['plan_hash'])['status'] == 'ROLLED_BACK'
    saved = history(runner, source)
    retry = prepare(runner, source)
    assert run(runner, retry)['status'] == 'SUCCEEDED'
    assert saved == history(runner, source)


@pytest.mark.parametrize('change', ['root_journal', 'latest_journal', 'source_plan', 'source_artifact', 'root_claim', 'latest_claim'])
def test_all_source_snapshots_outputs_and_claims_are_checked_before_fresh_action(runner, wire, change):
    source = failed(runner, wire)
    first = prepare(runner, source)
    wire[1].append(urllib.error.HTTPError('synthetic', 503, 'private', {}, io.BytesIO()))
    assert run(runner, first)['status'] == 'FAILED'
    final = prepare(runner, first)
    if change.endswith('journal'):
        target = source if change == 'root_journal' else first
        path = folder(runner, target) / 'events.jsonl'
        events = [json.loads(l) for l in path.read_bytes().splitlines()]
        events[-1]['time'] = 'changed'
        path.write_bytes(b''.join(encoded(e) + b'\n' for e in events))
    elif change == 'source_plan':
        rewrite(runner, source, lambda p: p['request'].update(head_sha='b' * 40))
    elif change == 'source_artifact':
        path = folder(runner, source) / 'service.json'; path.write_text('unknown'); path.chmod(0o600)
    else:
        target = source if change == 'root_claim' else first
        (folder(runner, target) / 'retry.json').unlink()
    calls = len(wire[0])
    with pytest.raises(TaskError):
        run(runner, final)
    assert runner.inspect(final['task_id'])['status'] == 'PREPARED' and len(wire[0]) == calls


@pytest.mark.parametrize('mutate', [
    lambda p: p['request'].update(head_sha='b' * 40),
    lambda p: p['retry']['sources'].reverse(),
    lambda p: p['retry']['sources'].pop(0),
    lambda p: p['retry']['sources'].append(p['retry']['sources'][0]),
    lambda p: p['retry']['sources'][0].update(task_id=p['task_id']),
    lambda p: p['retry']['sources'][0].update(journal_hash='f' * 64),
    lambda p: p['retry'].update(goal='Different instruction.'),
    lambda p: p['retry'].update(extra='permission'),
    lambda p: p['profile'].update(retries=10),
])
def test_rehashed_retry_cannot_drift_scope_or_forge_lineage(runner, wire, mutate):
    source = failed(runner, wire)
    first = prepare(runner, source)
    wire[1].append(urllib.error.HTTPError('synthetic', 503, 'private', {}, io.BytesIO()))
    assert run(runner, first)['status'] == 'FAILED'
    final = prepare(runner, first)
    digest = rewrite(runner, final, mutate)
    calls = len(wire[0])
    with pytest.raises(TaskError):
        runner.run(final['task_id'], digest)
    assert len(wire[0]) == calls


def test_all_ancestor_execution_and_control_leases_held_through_gets(runner, wire, monkeypatch):
    source = failed(runner, wire)
    retry = prepare(runner, source)
    original = github_check.GitHubAttemptClient.fetch
    def fetch(client, scope):
        with pytest.raises(TaskError, match='TASK_BUSY'):
            run(runner, source)
        with pytest.raises(TaskError, match='TASK_BUSY'):
            with runner.brief.workspace.task(source['task_id'], control=True):
                pass
        return original(client, scope)
    monkeypatch.setattr(github_check.GitHubAttemptClient, 'fetch', fetch)
    assert run(runner, retry)['status'] == 'SUCCEEDED'


@pytest.mark.parametrize('point', ['before_claim', 'after_claim'])
def test_interrupted_preparation_never_allows_orphan_execution_or_sibling_actions(runner, wire, monkeypatch, point):
    source = failed(runner, wire)
    original = TaskHandle.create
    def create(handle, name, data):
        if name == 'retry.json':
            if point == 'after_claim':
                original(handle, name, data)
            raise KeyboardInterrupt()
        return original(handle, name, data)
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle, 'create', create)
        with pytest.raises(KeyboardInterrupt):
            prepare(runner, source)
    dirs = [p for p in runner.brief.workspace.root.iterdir() if p.name != source['task_id']]
    orphan = runner.inspect(dirs[0].name)
    calls = len(wire[0])
    if point == 'before_claim':
        with pytest.raises(TaskError, match='CLAIM_CHANGED'):
            run(runner, orphan)
    successor = prepare(runner, source)
    assert (successor['task_id'] == orphan['task_id']) == (point == 'after_claim')
    if point == 'before_claim':
        with pytest.raises(TaskError, match='CLAIM_CHANGED'):
            run(runner, orphan)
    assert run(runner, successor)['status'] == 'SUCCEEDED' and len(wire[0]) == calls + 2


def test_completed_replay_needs_no_ancestors_or_network_but_verify_does(runner, wire):
    source = failed(runner, wire)
    retry = prepare(runner, source)
    assert run(runner, retry)['status'] == 'SUCCEEDED'
    (folder(runner, source) / 'plan.json').unlink()
    calls = len(wire[0]); saved = history(runner, retry)
    assert run(runner, retry)['replayed'] and len(wire[0]) == calls
    with pytest.raises(TaskError):
        runner.verify(retry['task_id'])
    assert saved == history(runner, retry) and len(wire[0]) == calls


def test_retry_composes_as_fixed_sequence_child_and_cli_preview_is_idempotent(runner, env, wire, capsys):
    source = failed(runner, wire)
    snapshot = runner.inspect(source['task_id'])
    args = ['--db-path', str(env[2].db_path), '--vault-root', str(env[0]), '--task-dir', str(runner.brief.workspace.root),
            'prepare-retry', source['task_id'], '--expected-plan', source['plan_hash'], '--expected-journal', snapshot['journal_hash']]
    assert task_cli.main(args) == 0
    retry = json.loads(capsys.readouterr().out)
    assert task_cli.main(args) == 0
    assert json.loads(capsys.readouterr().out)['task_id'] == retry['task_id']
    other = child(runner, 'brief')
    parent = runner.prepare_sequence('UsageOS', 'Complete these fixed tasks.', [bind(retry), bind(other)], cancellable=True)
    assert run(runner, parent)['status'] == 'SUCCEEDED'
    assert len(runner.verify(parent['task_id'])['verification']) == 2
    calls = len(wire[0]); assert run(runner, parent)['replayed'] and len(wire[0]) == calls
    assert task_cli.main(args) == 2
    assert json.loads(capsys.readouterr().out)['status'] == 'SUCCEEDED'


@pytest.mark.parametrize('journal', [None, '', [], True, 'f' * 64])
def test_inspected_source_journal_is_required(runner, wire, journal):
    source = failed(runner, wire)
    with pytest.raises(TaskError):
        runner.prepare_retry(source['task_id'], source['plan_hash'], journal)


@pytest.mark.parametrize('kind', ['brief', 'json-check'])
def test_other_task_capabilities_are_not_retried(runner, kind):
    task = child(runner, kind)
    with pytest.raises(TaskError):
        runner.prepare_retry(task['task_id'], task['plan_hash'], 'f' * 64)


@pytest.mark.parametrize('mutation', ['hash', 'target', 'source', 'extra', 'json'])
def test_malformed_claims_fail_closed_without_creating_another_task(runner, wire, mutation):
    source = failed(runner, wire)
    retry = prepare(runner, source)
    path = folder(runner, source) / 'retry.json'
    claim = json.loads(path.read_bytes())
    if mutation == 'hash': claim['plan_hash'] = 'f' * 64
    elif mutation == 'target': claim['task_id'] = source['task_id']
    elif mutation == 'source': claim['source']['journal_hash'] = 'f' * 64
    elif mutation == 'extra': claim['extra'] = 'scope'
    else:
        path.write_bytes(b'{"task_id":null,"task_id":null}')
    if mutation != 'json': path.write_bytes(encoded(claim))
    with pytest.raises(TaskError):
        prepare(runner, source)
    with pytest.raises(TaskError):
        run(runner, retry)
    assert len(list(runner.brief.workspace.root.iterdir())) == 2 and len(wire[0]) == 1


def test_interrupted_retry_requires_recovery_before_another_inspected_attempt(runner, wire, monkeypatch):
    source = failed(runner, wire)
    first = prepare(runner, source)
    original = TaskHandle.append_event
    def append(handle, event):
        original(handle, event)
        if event['plan_hash'] == first['plan_hash'] and event['state'] == 'STARTED':
            raise KeyboardInterrupt()
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle, 'append_event', append)
        with pytest.raises(KeyboardInterrupt):
            run(runner, first)
    calls = len(wire[0])
    assert run(runner, first)['status'] == 'RECOVERY_REQUIRED' and len(wire[0]) == calls
    with pytest.raises(TaskError, match='NOT_ELIGIBLE'):
        prepare(runner, first)
    assert runner.recover(first['task_id'], first['plan_hash'])['status'] == 'ROLLED_BACK'
    final = prepare(runner, first)
    assert run(runner, final)['status'] == 'SUCCEEDED' and len(wire[0]) == calls + 2


def test_known_non_success_is_still_ineligible_after_recovery(runner, wire):
    source = child(runner, 'github-check')
    wire[1].extend([response(conclusion='failure')] * 2)
    assert run(runner, source)['status'] == 'FAILED'
    (folder(runner, source) / 'service.json').unlink()
    assert run(runner, source)['status'] == 'RECOVERY_REQUIRED'
    assert runner.recover(source['task_id'], source['plan_hash'])['status'] == 'ROLLED_BACK'
    with pytest.raises(TaskError, match='NOT_ELIGIBLE'):
        prepare(runner, source)


def test_retry_byte_budget_failure_creates_neither_claim_nor_preview(runner, wire, monkeypatch):
    source = failed(runner, wire)
    monkeypatch.setattr('freya.task_tools.MAX_PLAN_BYTES', 1)
    with pytest.raises(TaskError, match='BYTE_BUDGET'):
        prepare(runner, source)
    assert not (folder(runner, source) / 'retry.json').exists()
    assert len(list(runner.brief.workspace.root.iterdir())) == 1


@pytest.mark.parametrize('when', ['prepare', 'run'])
def test_catalog_change_blocks_preview_or_execution_before_any_request(runner, wire, monkeypatch, when):
    source = failed(runner, wire)
    retry = prepare(runner, source) if when == 'run' else None
    original = github_check.catalog_snapshot
    def changed(*args, **kwargs):
        return {**original(*args, **kwargs), 'catalog_hash': 'f' * 64}
    monkeypatch.setattr(github_check, 'catalog_snapshot', changed)
    calls = len(wire[0])
    with pytest.raises(TaskError, match='STALE_SERVICE_CATALOG'):
        run(runner, retry) if retry else prepare(runner, source)
    assert len(wire[0]) == calls
    if retry:
        assert runner.inspect(retry['task_id'])['status'] == 'PREPARED'
