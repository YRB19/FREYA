"""Service-enabled receipts preserve legacy contracts and operator-only scope."""
import json

import pytest

from freya import github_check, service_tasks, task_cli
from freya.task_tools import TaskError, encoded, sha256
from test_task_selection import runner, selector, settings, folder, env, prepare as legacy_prepare
from test_service_tasks import wire, SCOPE
from test_project_context import fingerprint


ALL = ["brief", "json-check", "github-check"]
SCHEMAS = {"brief": "freya.brief-task.v3", "json-check": "freya.json-check-task.v3", "github-check": "freya.github-check-task.v2"}


def prepare(runner, **kwargs):
    return runner.prepare_goal("UsageOS", "Choose the appropriate fixed capability.", ALL,
                               **{**settings(), "github": dict(SCOPE), **kwargs})


def rewrite(runner, task, mutate):
    path = folder(runner, task) / "plan.json"
    record = json.loads(path.read_bytes())
    mutate(record["plan"])
    digest = sha256(encoded(record["plan"]))
    record["plan_hash"] = digest
    path.write_bytes(encoded(record))
    journal = path.with_name("events.jsonl")
    events = [json.loads(line) for line in journal.read_bytes().splitlines()]
    for event in events:
        event["plan_hash"] = digest
    journal.write_bytes(b"".join(encoded(event) + b'\n' for event in events))
    return digest


@pytest.mark.parametrize("tool", ALL)
@pytest.mark.parametrize("method", ["operator", "openai"])
def test_three_choices_bind_v2_receipt_and_preserve_action_contract(runner, wire, env, monkeypatch, tool, method):
    model = selector(tool) if method == "openai" else None
    before, source = fingerprint(env[2]), env[1].read_bytes()
    task = prepare(runner, **({"client": model} if model else {"select": tool}))
    assert task["selection"]["schema"] == "freya.task-selection.v2"
    assert task["selection"]["method"] == method and wire[0] == []
    plan = runner.inspect(task["task_id"])["plan"]
    assert plan["schema"] == SCHEMAS[tool] and plan["selection"] == task["selection"]
    assert plan["selection"]["request"]["github"] == SCOPE
    if model:
        assert len(model._http.calls) == 2
        monkeypatch.setattr(model, "complete", lambda *a: pytest.fail("model called during execution"))
    assert runner.run(task["task_id"], task["plan_hash"])["status"] == "SUCCEEDED"
    assert len(wire[0]) == (2 if tool == "github-check" else 0)
    assert runner.verify(task["task_id"])["status"] == "SUCCEEDED"
    calls = len(wire[0])
    assert runner.run(task["task_id"], task["plan_hash"])["replayed"] and len(wire[0]) == calls
    assert fingerprint(env[2]) == before and env[1].read_bytes() == source


def test_service_prompt_uses_only_minimal_metadata_and_enum(runner, wire):
    model = selector("github-check")
    prepare(runner, client=model)
    count, generate = [json.loads(req.data) for req, _ in model._http.calls]
    schema = generate["text"]["format"]["schema"]
    assert set(schema["properties"]) == {"tool", "reason"} and not schema["additionalProperties"]
    assert schema["properties"]["tool"]["enum"] == ["brief", "github-check", "json-check", "clarify"]
    message = json.loads(generate["input"][0]["content"])
    assert set(message) == {"project", "goal", "capabilities"}
    assert all(set(c) == {"tool", "description", "item_count"} for c in message["capabilities"])
    for text in ("owner/repo", "a" * 40, "PostgreSQL", "Projects/UsageOS/config.json", "not sent to selector"):
        assert text not in generate["input"][0]["content"]
    assert generate["store"] is False and generate["tool_choice"] == "none" and "tools" not in generate
    assert count["input"] == generate["input"] and wire[0] == []


def test_single_service_is_offline_even_when_model_requested_and_scope_normalized(runner, wire):
    task = runner.prepare_goal("usageos", "Inspect a pinned workflow attempt.", ["github-check"],
        github={**SCOPE, "repository": "OWNER/Repo", "head_sha": "A" * 40},
        client_factory=lambda: pytest.fail("credentials loaded for a single capability"))
    receipt = task["selection"]
    assert receipt["method"] == "single_capability" and not task["model_called"]
    assert receipt["request"]["github"] == SCOPE and receipt["request"]["project"] == "UsageOS"
    assert receipt["candidates"][0]["item_count"] == 1 and wire[0] == []


@pytest.mark.parametrize("mode", ["pending", "clarify"])
def test_pending_and_clarification_create_no_task_or_service_request(runner, wire, mode):
    result = prepare(runner, **({"client": selector("clarify")} if mode == "clarify" else {}))
    assert result["status"] == ("NEEDS_CLARIFICATION" if mode == "clarify" else "SELECTION_REQUIRED")
    assert list(runner.brief.workspace.root.iterdir()) == [] and wire[0] == []


@pytest.mark.parametrize("scope", [None, {}, [], {**SCOPE, "extra": "argument"}, {**SCOPE, "run_id": None},
    {**SCOPE, "run_id": True}, {**SCOPE, "attempt": 0}, {**SCOPE, "head_sha": "main"},
    {**SCOPE, "repository": "https://github.com/owner/repo"}, {**SCOPE, "repository": "owner/sk-" + "x" * 25}])
def test_invalid_service_scope_rejected_before_credentials_or_network(runner, wire, scope):
    with pytest.raises(TaskError):
        prepare(runner, github=scope, client_factory=lambda: pytest.fail("credentials loaded before scope check"))
    assert list(runner.brief.workspace.root.iterdir()) == [] and wire[0] == []


def test_unused_service_scope_rejected_and_unknown_project_does_not_load_client(runner, wire):
    with pytest.raises(TaskError, match="UNUSED_SELECTION_SERVICE_SCOPE"):
        legacy_prepare(runner, github=dict(SCOPE))
    with pytest.raises(TaskError):
        runner.prepare_goal("Unknown", "Check a run.", ["github-check"], github=dict(SCOPE),
                            client_factory=lambda: pytest.fail("credentials loaded for unknown project"))
    assert list(runner.brief.workspace.root.iterdir()) == [] and wire[0] == []


def test_service_preparation_never_constructs_transport_even_with_model(runner, monkeypatch):
    monkeypatch.setattr(github_check, "GitHubAttemptClient", lambda *a, **k: pytest.fail("GitHub transport constructed before run"))
    task = prepare(runner, client=selector("github-check"))
    assert runner.inspect(task["task_id"])["status"] == "PREPARED"


@pytest.mark.parametrize("raw", [
    '{"tool":"github-check","reason":"ok","repository":"evil/repo"}',
    '{"tool":"github-check","reason":"ok","arguments":{"run_id":999}}',
    '{"tool":"shell","reason":"execute"}', '{"tool":"github-check","tool":"brief","reason":"duplicate"}',
])
def test_model_cannot_supply_service_arguments_or_widen_capabilities(runner, wire, raw):
    with pytest.raises(TaskError, match="INVALID_MODEL_SELECTION_RESPONSE"):
        prepare(runner, client=selector(raw=raw))
    assert list(runner.brief.workspace.root.iterdir()) == [] and wire[0] == []


def test_unallowed_service_choice_is_rejected_even_when_model_suggests_it(runner, wire):
    with pytest.raises(TaskError, match="INVALID_MODEL_SELECTION_RESPONSE"):
        legacy_prepare(runner, client=selector("github-check"))
    assert wire[0] == []


@pytest.mark.parametrize("change", ["catalog", "profile"])
def test_service_candidate_changes_during_selection_invalidate_all_choices(runner, env, wire, monkeypatch, change):
    model = selector("brief")
    complete = model.complete
    def mutate(*args):
        result = complete(*args)
        if change == "catalog":
            env[2]._conn.execute("UPDATE projects SET config_json=replace(config_json,'\"aliases\":[]','\"aliases\":[\"Changed\"]')")
            env[2]._conn.commit()
        else:
            monkeypatch.setitem(github_check.PROFILE, "timeout_seconds", 19)
        return result
    monkeypatch.setattr(model, "complete", mutate)
    with pytest.raises(TaskError, match="STALE_SELECTION_INPUTS"):
        prepare(runner, client=model)
    assert list(runner.brief.workspace.root.iterdir()) == [] and wire[0] == []


def test_backend_rechecks_local_service_snapshot_before_persistence(runner, wire, monkeypatch):
    original = runner.github.prepare
    def mutate(*args, **kwargs):
        monkeypatch.setitem(github_check.PROFILE, "timeout_seconds", 19)
        return original(*args, **kwargs)
    monkeypatch.setattr(runner.github, "prepare", mutate)
    with pytest.raises(TaskError, match="SELECTION_SNAPSHOT_OR_TOOL_MISMATCH"):
        prepare(runner, select="github-check")
    assert list(runner.brief.workspace.root.iterdir()) == [] and wire[0] == []


@pytest.mark.parametrize("field,value", [("repository", "other/repo"), ("run_id", 456), ("attempt", 2), ("head_sha", "b" * 40)])
def test_rehashed_scope_changes_cannot_change_selected_backend(runner, wire, field, value):
    task = prepare(runner, select="github-check")
    digest = rewrite(runner, task, lambda p: p["selection"]["request"]["github"].update({field: value}))
    with pytest.raises(TaskError, match="SELECTION_ARGUMENT_SCOPE_MISMATCH"):
        runner.run(task["task_id"], digest)
    assert wire[0] == []


@pytest.mark.parametrize("mutation", [
    lambda p: p["selection"].update(schema="freya.task-selection.v1"),
    lambda p: p["selection"]["request"].update(allowed=["brief", "json-check"]),
    lambda p: p["selection"]["candidates"][1].update(item_count=0, available=False),
    lambda p: p["selection"]["candidates"][1].update(snapshot_sha256="0" * 64),
    lambda p: p.update(schema="freya.github-check-task.v1"),
    lambda p: p["selection"].update(schema=[]),
    lambda p: p["selection"]["request"]["github"].update(repository="OWNER/Repo"),
])
def test_invalid_receipt_versions_and_candidates_fail_before_network(runner, wire, mutation):
    task = prepare(runner, select="github-check")
    digest = rewrite(runner, task, mutation)
    with pytest.raises(TaskError): runner.run(task["task_id"], digest)
    assert wire[0] == []


@pytest.mark.parametrize("tool", ["brief", "json-check"])
@pytest.mark.parametrize("direction", ["new_to_old", "old_to_new"])
def test_old_and_new_selected_plan_versions_require_exact_receipt_schema(runner, wire, tool, direction):
    task = prepare(runner, select=tool) if direction == "new_to_old" else legacy_prepare(runner, select=tool)
    version = 2 if direction == "new_to_old" else 3
    digest = rewrite(runner, task, lambda p: p.update(schema=f"freya.{'brief' if tool == 'brief' else 'json-check'}-task.v{version}"))
    with pytest.raises(TaskError, match="INVALID_SELECTION_RECEIPT"):
        runner.run(task["task_id"], digest)
    assert wire[0] == []


def test_rehashed_backend_scope_and_snapshot_still_require_receipt_scope_match(runner, wire):
    task = prepare(runner, select="github-check")
    def mutate(plan):
        plan["request"]["run_id"] = 456
        snapshot = {"project": plan["catalog"]["project"], "catalog": plan["catalog"], "request": plan["request"], "profile": plan["profile"]}
        plan["selection"]["candidates"][1]["snapshot_sha256"] = sha256(encoded(snapshot))
    digest = rewrite(runner, task, mutate)
    with pytest.raises(TaskError, match="SELECTION_ARGUMENT_SCOPE_MISMATCH"):
        runner.run(task["task_id"], digest)
    assert wire[0] == []


def test_selected_service_keeps_original_goal_after_interruption_and_owned_recovery(runner, wire, monkeypatch):
    task = prepare(runner, select="github-check")
    original = service_tasks._record_service
    def interrupt(handle, events, digest, state, **detail):
        original(handle, events, digest, state, **detail)
        if state == "CREATED": raise KeyboardInterrupt()
    monkeypatch.setattr(service_tasks, "_record_service", interrupt)
    with pytest.raises(KeyboardInterrupt): runner.run(task["task_id"], task["plan_hash"])
    monkeypatch.setattr(service_tasks, "_record_service", original)
    calls = len(wire[0])
    assert runner.run(task["task_id"], task["plan_hash"])["status"] == "RECOVERY_REQUIRED"
    assert runner.recover(task["task_id"], task["plan_hash"])["status"] == "ROLLED_BACK"
    assert len(wire[0]) == calls
    assert runner.inspect(task["task_id"])["plan"]["selection"] == task["selection"]


def test_selection_budget_and_provider_failure_never_contact_github(runner, wire):
    from test_openai_provider import client
    for model in (client([{"input_tokens": 100}], max_cost_usd=.00001),
                  client([{"input_tokens": 100}, OSError("provider unavailable")])):
        with pytest.raises(ValueError): prepare(runner, client=model)
    assert wire[0] == [] and list(runner.brief.workspace.root.iterdir()) == []


def test_selected_service_stale_catalog_fails_before_network_at_execution(runner, env, wire):
    task = prepare(runner, select="github-check")
    env[2]._conn.execute("UPDATE projects SET config_json=replace(config_json,'\"aliases\":[]','\"aliases\":[\"Changed\"]')")
    env[2]._conn.commit()
    result = runner.run(task["task_id"], task["plan_hash"])
    assert result["status"] == "FAILED" and result["receipt"]["code"] == "STALE_SERVICE_CATALOG" and wire[0] == []


def test_cli_service_selection_pending_partial_scope_and_offline_prepare(runner, wire, capsys, monkeypatch):
    args = ["--db-path", str(runner.brief.context.view.db_path), "--vault-root", str(runner.brief.context.root),
            "--task-dir", str(runner.brief.workspace.root), "prepare-goal", "UsageOS", "Choose a fixed task.",
            "--allow", "brief", "--query", "PostgreSQL", "--allow", "github-check"]
    assert task_cli.main(args + ["--repository", "owner/repo"]) == 2
    assert "error" in json.loads(capsys.readouterr().out)
    scope = ["--repository", "owner/repo", "--run-id", "123", "--attempt", "1", "--head-sha", "a" * 40]
    assert task_cli.main(args + scope) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "SELECTION_REQUIRED"
    monkeypatch.setattr(task_cli, "_client", lambda *a: pytest.fail("model requested despite explicit selection"))
    assert task_cli.main(args + scope + ["--select", "github-check"]) == 0
    task = json.loads(capsys.readouterr().out)
    assert task["selection"]["schema"] == "freya.task-selection.v2" and not task["model_called"] and wire[0] == []
