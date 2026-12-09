"""Shared admission authority under real filesystem/process failure boundaries."""
from dataclasses import asdict
from decimal import Decimal, localcontext
import fcntl
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import urllib.error

import pytest

from freya import budget_cli, planning_budget, reasoning_cli, task_cli
from freya.claude import ClaudeClient, ClaudeConfig
from freya.model_client import ReasoningError
from freya.openai_provider import OpenAIClient, OpenAIConfig
from freya.planning_budget import PlanningBudget, BudgetError, reservation_nano
from freya.task_tools import encoded, sha256
from test_openai_provider import config, response
from test_reasoning import HTTP, response as claude_response
from test_task_selection import runner, env


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(socket.socket, 'connect', lambda *a: pytest.fail('live network'))
    monkeypatch.setattr('freya.model_client.load_api_key', lambda *a: pytest.fail('secret loader'))


@pytest.fixture
def budget(tmp_path):
    vault = tmp_path / 'vault'; vault.mkdir()
    return PlanningBudget(tmp_path / 'budget', vault, create=True, max_cost_usd='1', max_requests=10)


def records(budget):
    return [json.loads(line) for line in (budget.workspace.root / 'reservations.jsonl').read_bytes().splitlines()]


def model(budget, provider='OPENAI', values=None, **settings):
    cfg = config(**settings)
    cls = OpenAIClient
    reply = response()
    if provider == 'ANTHROPIC':
        cfg = ClaudeConfig(**{**asdict(cfg), 'model': 'claude-test'})
        cls, reply = ClaudeClient, claude_response()
    client = cls(cfg, api_key='synthetic-credential', budget=budget)
    client._http = HTTP(values if values is not None else [{'input_tokens': 100}, reply])
    return client


@pytest.mark.parametrize('provider', ['OPENAI', 'ANTHROPIC'])
def test_durable_reserve_precedes_count_and_generation_and_keeps_legacy_metrics(budget, provider):
    client = model(budget, provider)
    original = client._http.open
    observations = []
    def observe(*args, **kwargs):
        observations.append(PlanningBudget(budget.workspace.root, budget.vault).inspect()['reserved_requests'])
        return original(*args, **kwargs)
    client._http.open = observe
    text, metrics = client.complete('private goal', 'private evidence', {'type': 'object'})
    assert observations == [1, 1] and metrics['reserved_cost_usd'] < float(budget.inspect()['reserved_cost_usd'])
    assert budget.inspect()['reserved_requests'] == 1
    row = records(budget)[0]
    assert row['provider'] == provider and row['reserved_nano_usd'] == reservation_nano(client.config)
    assert row['config'] == asdict(client.config)
    assert not any(s in (budget.workspace.root / 'reservations.jsonl').read_text() for s in
                   ['private goal', 'private evidence', 'synthetic-credential', text])
    assert set(metrics) == {'model', 'input_tokens', 'output_tokens', 'estimated_cost_usd', 'reserved_cost_usd',
                           'elapsed_ms', 'retries_limit'} | ({'provider'} if provider == 'OPENAI' else set())


def test_exact_nanodollar_cost_boundary_then_rejection_before_count(tmp_path):
    vault = tmp_path / 'vault'; vault.mkdir()
    amount = reservation_nano(config())
    cap = format(Decimal(amount * 2) / planning_budget.NANO, 'f')
    budget = PlanningBudget(tmp_path / 'budget', vault, create=True, max_cost_usd=cap, max_requests=3)
    for _ in range(2):
        model(PlanningBudget(budget.workspace.root, vault)).complete('s', 'm', {})
    before = budget.inspect()
    assert before['remaining_cost_usd'] == '0' and before['remaining_requests'] == 1
    client = model(budget, values=[])
    with pytest.raises(BudgetError, match='EXHAUSTED'): client.complete('s', 'm', {})
    assert not client._http.calls and budget.inspect() == before


def test_request_count_caps_independent_of_usd(tmp_path):
    vault = tmp_path / 'vault'; vault.mkdir()
    budget = PlanningBudget(tmp_path / 'budget', vault, create=True, max_cost_usd='10', max_requests=1)
    model(budget).complete('s', 'm', {})
    client = model(budget, values=[])
    with pytest.raises(BudgetError, match='EXHAUSTED'): client.complete('s', 'm', {})
    assert not client._http.calls and float(budget.inspect()['remaining_cost_usd']) > 0


def test_integer_reserve_includes_retries_and_sub_nanodollar_rounding():
    assert reservation_nano(config(retries=2)) == 3 * reservation_nano(config())
    assert reservation_nano(config(input_usd_per_million=5e-324, output_usd_per_million=5e-324)) == 1
    # A tiny positive addition above an integer must still round upward.
    assert reservation_nano(config(max_input_tokens=1024, input_usd_per_million=1,
                                   output_usd_per_million=5e-324)) == 1024001


@pytest.mark.parametrize('value', ['0', '-1', 'nan', 'Infinity', '1e-3', '1000001', '0.0000000001', '', ' 1', 1, True])
def test_bad_limit_does_not_create_state(tmp_path, value):
    vault = tmp_path / 'vault'; vault.mkdir()
    with pytest.raises(BudgetError):
        PlanningBudget(tmp_path / 'budget', vault, create=True, max_cost_usd=value, max_requests=1)
    assert not (tmp_path / 'budget').exists()


@pytest.mark.parametrize('count', [0, 257, True, 1.5])
def test_bad_count_does_not_create_state(tmp_path, count):
    vault = tmp_path / 'vault'; vault.mkdir()
    with pytest.raises(BudgetError):
        PlanningBudget(tmp_path / 'budget', vault, create=True, max_cost_usd='1', max_requests=count)
    assert not (tmp_path / 'budget').exists()


@pytest.mark.parametrize('failure', ['timeout', 'billing', 'invalid_json', 'invalid_usage', 'per_request_cost', 'byte_limit', 'interrupt'])
def test_failures_keep_full_reservation_without_replay_or_refund(budget, failure):
    if failure == 'timeout': values = [TimeoutError('private')]
    elif failure == 'billing': values = [urllib.error.HTTPError('private', 429, 'private', {}, io.BytesIO(b'{"error":{"code":"insufficient_quota"}}'))]
    elif failure == 'invalid_json': values = [{'input_tokens': 100}, b'not JSON']
    elif failure == 'invalid_usage': values = [{'input_tokens': 100}, response(usage={})]
    else: values = [{'input_tokens': 100}]
    client = model(budget, values=values, **({'max_cost_usd': .00001} if failure == 'per_request_cost' else {}))
    if failure == 'interrupt':
        client._http.open = lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt())
    before = budget.inspect()
    with pytest.raises((ReasoningError, KeyboardInterrupt)):
        client.complete('private', 'x' * 65000 if failure == 'byte_limit' else 'm', {})
    after = PlanningBudget(budget.workspace.root, budget.vault).inspect()
    assert after['reserved_requests'] == before['reserved_requests'] + 1
    assert records(budget)[0]['reserved_nano_usd'] == reservation_nano(client.config)
    assert len(client._http.calls) <= 2


def test_explicit_429_retry_uses_one_retry_inclusive_reservation(budget, monkeypatch):
    monkeypatch.setattr('freya.model_client.time.sleep', lambda *a: None)
    reject = urllib.error.HTTPError('private', 429, 'private', {}, io.BytesIO())
    client = model(budget, values=[{'input_tokens': 100}, reject, response()], retries=1)
    client.complete('s', 'm', {})
    assert len(client._http.calls) == 3 and budget.inspect()['reserved_requests'] == 1
    assert records(budget)[0]['reserved_nano_usd'] == 2 * reservation_nano(config())


@pytest.mark.parametrize('change', ['tail', 'truncate', 'reorder', 'duplicate_id', 'amount', 'config', 'policy', 'checkpoint', 'stage', 'duplicate_key', 'oversize'])
def test_corrupt_or_uncertain_history_blocks_before_network(budget, change):
    for _ in range(2): model(budget).complete('s', 'm', {})
    root = budget.workspace.root; history = root / 'reservations.jsonl'
    rows = records(budget)
    if change == 'tail': history.write_bytes(history.read_bytes()[:-2])
    elif change == 'truncate': history.write_bytes(encoded(rows[0]) + b'\n')
    elif change == 'reorder': history.write_bytes(b'\n'.join(encoded(r) for r in rows[::-1]) + b'\n')
    elif change in {'duplicate_id', 'amount', 'config'}:
        if change == 'duplicate_id': rows[1]['request_id'] = rows[0]['request_id']
        elif change == 'amount': rows[1]['reserved_nano_usd'] = 1
        else: rows[1]['config']['retries'] = True
        rows[1]['hash'] = sha256(encoded({k: v for k, v in rows[1].items() if k != 'hash'}))
        history.write_bytes(b'\n'.join(encoded(r) for r in rows) + b'\n')
        (root / 'head.json').write_bytes(encoded({'head_hash': rows[1]['hash'], 'count': 2}))
    elif change == 'policy':
        path = root / 'budget.json'; policy = json.loads(path.read_bytes()); policy['max_requests'] = 11; path.write_bytes(encoded(policy))
    elif change == 'checkpoint': (root / 'head.json').write_bytes(b'{}')
    elif change == 'stage': (root / '.head.next').write_bytes(b'partial')
    elif change == 'duplicate_key': history.write_bytes(b'{"sequence":1,"sequence":2}\n')
    else: history.write_bytes(b'x' * (planning_budget.MAX_BYTES + 1))
    client = model(budget, values=[])
    with pytest.raises(BudgetError): client.complete('s', 'm', {})
    assert not client._http.calls


@pytest.mark.parametrize('entry', ['budget.json', 'reservations.jsonl', 'head.json', '.budget.lock'])
@pytest.mark.parametrize('fault', ['missing', 'symlink', 'hardlink', 'permissions'])
def test_unsafe_or_missing_entries_fail_closed(budget, entry, fault):
    path = budget.workspace.root / entry
    if fault in {'missing', 'symlink'}:
        path.unlink()
        if fault == 'symlink': path.symlink_to(budget.workspace.root / 'private-missing')
    elif fault == 'hardlink': os.link(path, budget.workspace.root / 'alias')
    else: path.chmod(0o644)
    client = model(budget, values=[])
    with pytest.raises(BudgetError): client.complete('s', 'm', {})
    assert not client._http.calls


def test_busy_budget_and_replaced_root_block_before_network(budget):
    with (budget.workspace.root / '.budget.lock').open('rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(BudgetError, match='BUSY'): model(budget).complete('s', 'm', {})
    root = budget.workspace.root; root.rename(root.with_name('old-budget')); root.mkdir(mode=0o700)
    with pytest.raises(BudgetError): model(budget).complete('s', 'm', {})


@pytest.mark.parametrize('fault', ['short_write', 'journal_fsync', 'checkpoint_write', 'checkpoint_replace'])
def test_persistence_faults_prevent_requests_and_do_not_self_repair(budget, monkeypatch, fault):
    original_write = os.write
    writes = []
    def write(fd, body):
        writes.append(body)
        if fault == 'short_write' and len(writes) == 1: return original_write(fd, body[:10])
        if fault == 'checkpoint_write' and len(writes) == 2: raise OSError('private')
        return original_write(fd, body)
    with monkeypatch.context() as patch:
        patch.setattr(os, 'write', write)
        if fault == 'journal_fsync': patch.setattr(os, 'fsync', lambda *a: (_ for _ in ()).throw(OSError('private')))
        if fault == 'checkpoint_replace': patch.setattr(os, 'replace', lambda *a, **k: (_ for _ in ()).throw(OSError('private')))
        client = model(budget, values=[])
        with pytest.raises(BudgetError): client.complete('s', 'm', {})
        assert not client._http.calls
    with pytest.raises(BudgetError): PlanningBudget(budget.workspace.root, budget.vault)


def test_init_is_never_reset_and_binding_refuses_other_vault(budget, tmp_path):
    model(budget).complete('s', 'm', {})
    before = budget.inspect()
    with pytest.raises(BudgetError):
        PlanningBudget(budget.workspace.root, budget.vault, create=True, max_cost_usd='10', max_requests=20)
    assert budget.inspect() == before
    other = tmp_path / 'other-vault'; other.mkdir()
    with pytest.raises(BudgetError): PlanningBudget(budget.workspace.root, other)
    with pytest.raises(BudgetError): PlanningBudget(Path(budget.vault) / 'budget', budget.vault, create=True, max_cost_usd='1', max_requests=2)


def test_separate_process_reserves_then_exits_without_refund(budget):
    code = """import os,sys
from freya.planning_budget import PlanningBudget
from freya.openai_provider import OpenAIConfig
b=PlanningBudget(sys.argv[1],sys.argv[2])
b.reserve(OpenAIConfig('gpt-test',1,5,.1),'OPENAI')
os._exit(17)
"""
    result = subprocess.run([sys.executable, '-c', code, str(budget.workspace.root), budget.vault], capture_output=True, timeout=15)
    assert result.returncode == 17
    assert PlanningBudget(budget.workspace.root, budget.vault).inspect()['reserved_requests'] == 1


@pytest.mark.parametrize('command', ['reasoning', 'prepare', 'prepare-goal', 'prepare-sequence'])
def test_all_model_cli_paths_share_ledger_and_execution_does_not(runner, env, tmp_path, monkeypatch, capsys, command):
    budget = PlanningBudget(tmp_path / 'ledger', env[0], create=True, max_cost_usd='1', max_requests=1)
    path = tmp_path / 'config.json'; path.write_text(json.dumps(asdict(config())))
    seen = []
    def factory(cfg, **kwargs):
        client = OpenAIClient(cfg, api_key='synthetic-credential', **kwargs)
        value = response()
        if command == 'prepare-goal': value['output'][0]['content'][0]['text'] = '{"tool":"json-check","reason":"Fixed check."}'
        elif command == 'prepare-sequence': value['output'][0]['content'][0]['text'] = '{"order":["step2","step1"],"reason":"Fixed order."}'
        client._http = HTTP([{'input_tokens':100},value]); seen.append(client)
        return client
    module = reasoning_cli if command == 'reasoning' else task_cli
    monkeypatch.setattr(module, 'OpenAIClient', factory)
    common = ['--db-path', str(env[2].db_path), '--vault-root', str(env[0])]
    if command == 'reasoning': args = [*common, 'UsageOS', 'What is recorded?', '--query', 'PostgreSQL']
    else:
        args = [*common, '--task-dir', str(runner.brief.workspace.root), command, 'UsageOS', 'Check selected inputs.']
        if command == 'prepare': args += ['--query', 'PostgreSQL']
        elif command == 'prepare-goal': args += ['--allow', 'json-check', '--allow', 'brief', '--query', 'PostgreSQL', '--file', 'Projects/UsageOS/config.json']
        else:
            children = [runner.prepare_check('UsageOS', ['Projects/UsageOS/config.json']),
                        runner.prepare('UsageOS', 'Quote evidence.', 'PostgreSQL')]
            for task in children: args += ['--step', task['task_id'], task['plan_hash']]
    args += ['--ask', '--config', str(path), '--budget-dir', str(budget.workspace.root)]
    assert module.main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert budget.inspect()['reserved_requests'] == 1 and len(seen[0]._http.calls) == 2
    before = budget.inspect()
    assert module.main(args) == 2
    assert 'EXHAUSTED' in json.loads(capsys.readouterr().out)['error'] and not seen[-1]._http.calls
    if command != 'reasoning':
        assert runner.run(result['task_id'], result['plan_hash'])['status'] == 'SUCCEEDED'
        runner.verify(result['task_id']); runner.run(result['task_id'], result['plan_hash'])
    assert budget.inspect() == before


def test_preview_no_evidence_and_manual_choice_do_not_open_budget(runner, env, tmp_path, capsys):
    missing = tmp_path / 'missing'
    common = ['--db-path', str(env[2].db_path), '--vault-root', str(env[0])]
    query = [*common, 'UsageOS', 'Question?', '--query', 'PostgreSQL', '--budget-dir', str(missing)]
    assert reasoning_cli.main(query) == 0
    assert json.loads(capsys.readouterr().out)['status'] == 'PREVIEW'
    query[query.index('PostgreSQL')] = 'no-matching-evidence'
    assert reasoning_cli.main([*query, '--ask']) == 0
    assert json.loads(capsys.readouterr().out)['status'] == 'NO_EVIDENCE'
    assert task_cli.main([*common, '--task-dir', str(runner.brief.workspace.root), 'prepare-goal', 'UsageOS', 'Check JSON.',
                         '--allow', 'json-check', '--file', 'Projects/UsageOS/config.json', '--select', 'json-check',
                         '--budget-dir', str(missing)]) == 0
    assert not missing.exists()


def test_budget_cli_is_bounded_and_show_preserves_bytes(budget, capsys):
    args = ['--budget-dir', str(budget.workspace.root), '--vault-root', budget.vault]
    before = {p.name:p.read_bytes() for p in budget.workspace.root.iterdir()}
    assert budget_cli.main([*args, 'show']) == 0
    assert json.loads(capsys.readouterr().out)['reserved_requests'] == 0
    assert before == {p.name:p.read_bytes() for p in budget.workspace.root.iterdir()}
    assert budget_cli.main([*args, 'init', '--max-cost-usd', '2', '--max-requests', '2']) == 2


def test_last_directory_fsync_failure_keeps_charge_after_restart(budget, monkeypatch):
    original = os.fsync; calls = []
    def fsync(fd):
        calls.append(fd)
        if len(calls) == 4: raise OSError('private')
        return original(fd)
    client = model(budget, values=[])
    with monkeypatch.context() as patch:
        patch.setattr(os, 'fsync', fsync)
        with pytest.raises(BudgetError): client.complete('s', 'm', {})
    assert not client._http.calls
    restarted = PlanningBudget(budget.workspace.root, budget.vault)
    assert restarted.inspect()['reserved_requests'] == 1
    model(restarted).complete('s', 'm', {})
    assert restarted.inspect()['reserved_requests'] == 2


def test_policy_change_before_first_reservation_disagrees_with_checkpoint(budget):
    path = budget.workspace.root / 'budget.json'
    body = json.loads(path.read_bytes()); body['max_nano_usd'] *= 2; path.write_bytes(encoded(body))
    client = model(budget, values=[])
    with pytest.raises(BudgetError): client.complete('s', 'm', {})
    assert not client._http.calls


def test_money_authority_does_not_depend_on_ambient_decimal_precision(budget):
    with localcontext() as context:
        context.prec = 2
        assert planning_budget.limit_nano('1.234567891') == 1234567891
        model(budget).complete('s', 'm', {})
        assert budget.inspect()['reserved_cost_usd'] == '0.0195'
        assert budget.inspect()['remaining_cost_usd'] == '0.9805'


def test_maximum_history_is_bounded_and_fully_validated(tmp_path):
    root = tmp_path / 'vault'; root.mkdir()
    budget = PlanningBudget(tmp_path / 'budget', root, create=True, max_cost_usd='10', max_requests=256)
    for _ in range(256): budget.reserve(config(), 'OPENAI')
    assert budget.inspect()['reserved_requests'] == 256
    assert (budget.workspace.root / 'reservations.jsonl').stat().st_size <= planning_budget.MAX_BYTES
    with pytest.raises(BudgetError, match='EXHAUSTED'): model(budget, values=[]).complete('s', 'm', {})


@pytest.mark.parametrize('provider', ['openai', 'anthropic'])
def test_missing_budget_precedes_secret_loading_in_real_reasoning_cli(runner, env, tmp_path, capsys, provider):
    cfg = asdict(config()); cfg['model'] = 'gpt-test' if provider == 'openai' else 'claude-test'
    path = tmp_path / 'model.json'; path.write_text(json.dumps(cfg))
    missing = tmp_path / 'missing'
    assert reasoning_cli.main(['--db-path', str(env[2].db_path), '--vault-root', str(env[0]), 'UsageOS',
        'Question?', '--query', 'PostgreSQL', '--ask', '--provider', provider,
        '--config', str(path), '--budget-dir', str(missing)]) == 2
    assert json.loads(capsys.readouterr().out)['error'] == 'PLANNING_BUDGET_UNAVAILABLE_OR_UNSAFE'
    assert not missing.exists()
