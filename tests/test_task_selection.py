"""Bounded choice, provider contract and immutable binding to existing task tools."""
import json

import pytest

from freya import task_cli, tasks, terminal_tasks
from freya.projects import ProjectService
from freya.task_runner import TaskRunner
from freya.task_tools import TaskError, encoded, sha256
from test_conversations import env, REL
from test_openai_provider import client, response
from test_project_context import fingerprint, ingest


@pytest.fixture
def runner(env, tmp_path):
    projects = ProjectService(env[2], env[0])
    packet = projects.prepare({"name": "UsageOS", "canonical_path": "Notion/UsageOS/UsageOS.md", "aliases": [],
        "sources": [{"kind": "repository", "path": "Projects/UsageOS", "scope": "tree"}]})
    projects.decide(packet["request_id"], "ACCEPT", reviewer="owner", reason="Synthetic repository")
    ingest(env, REL, env[1].read_text())
    repo = env[0] / "Projects/UsageOS"
    repo.mkdir(parents=True)
    (repo / "config.json").write_text('{"private_value":"not sent to selector"}')
    return TaskRunner(env[2].db_path, env[0], tmp_path / "tasks")


def settings(**changes):
    return {"query": "PostgreSQL", "paths": ["Projects/UsageOS/config.json"], **changes}


def prepare(runner, **kwargs):
    return runner.prepare_goal("UsageOS", "Choose the appropriate fixed task for this project.",
                               ["brief", "json-check"], **settings(**kwargs))


def selector(tool="json-check", reason="The goal needs the fixed JSON check.", raw=None, **options):
    wire = response()
    wire["output"][0]["content"][0]["text"] = raw if raw is not None else json.dumps({"tool": tool, "reason": reason})
    return client([{"input_tokens": 100}, wire], **options)


def folder(runner, task):
    return runner.brief.workspace.root / task["task_id"]


@pytest.mark.parametrize("tool", ["brief", "json-check"])
def test_model_choice_prepares_bound_plan_and_run_verify_replay_make_no_model_calls(runner, env, monkeypatch, tool):
    model = selector(tool)
    before = fingerprint(env[2])
    original = env[1].read_bytes()
    task = prepare(runner, client=model)
    assert task["status"] == "PREPARED" and task["model_called"] and not task["draft_model_called"]
    plan = runner.inspect(task["task_id"])["plan"]
    assert plan["schema"] == ("freya.brief-task.v2" if tool == "brief" else "freya.json-check-task.v2")
    assert plan["selection"] == task["selection"]
    assert task["selection"]["authority"] == "UNVERIFIED_MODEL_SELECTION"
    assert task["selection"]["model_budget"]["max_model_calls"] == 1
    assert len(model._http.calls) == 2  # counter plus one logical completion
    assert not (folder(runner, task) / ("brief.md" if tool == "brief" else "check.json")).exists()
    def fail(*args):
        pytest.fail("model called during an action or replay")
    monkeypatch.setattr(model, "complete", fail)
    assert runner.run(task["task_id"], task["plan_hash"])["status"] == "SUCCEEDED"
    assert runner.verify(task["task_id"])["status"] == "SUCCEEDED"
    assert runner.run(task["task_id"], task["plan_hash"])["replayed"]
    assert fingerprint(env[2]) == before and env[1].read_bytes() == original


def test_transport_schema_has_only_choice_and_reason_and_receives_no_source_values(runner):
    model = selector()
    prepare(runner, client=model)
    count, generate = [json.loads(req.data) for req, _ in model._http.calls]
    schema = generate["text"]["format"]["schema"]
    assert schema["additionalProperties"] is False
    assert set(schema["properties"]) == {"tool", "reason"}
    assert schema["properties"]["tool"]["enum"] == ["brief", "json-check", "clarify"]
    message = json.loads(generate["input"][0]["content"])
    assert set(message) == {"project", "goal", "capabilities"}
    assert "not sent to selector" not in generate["input"][0]["content"]
    assert "Use PostgreSQL for the UsageOS database" not in generate["input"][0]["content"]
    assert generate["tool_choice"] == "none" and generate["store"] is False and "tools" not in generate
    assert count["input"] == generate["input"]


@pytest.mark.parametrize("tool", ["brief", "json-check"])
def test_explicit_operator_choice_prepares_without_loading_model(runner, tool):
    task = prepare(runner, select=tool)
    assert task["selection"]["method"] == "operator" and not task["model_called"]
    assert task["selection"]["model_metrics"] is None
    assert runner.run(task["task_id"], task["plan_hash"])["status"] == "SUCCEEDED"


@pytest.mark.parametrize("tool", ["brief", "json-check"])
def test_single_allowed_capability_skips_even_requested_client_factory(runner, tool):
    scope = {"query": "PostgreSQL"} if tool == "brief" else {"paths": ["Projects/UsageOS/config.json"]}
    task = runner.prepare_goal("UsageOS", "Use the selected fixed capability.", [tool],
        **scope, client_factory=lambda: pytest.fail("credentials loaded for one eligible capability"))
    assert task["selection"]["method"] == "single_capability" and not task["model_called"]


def test_only_available_capability_is_selected_and_missing_evidence_never_loads_client(runner):
    task = prepare(runner, query="NoMatchingEvidence", client_factory=lambda: pytest.fail("model called with one eligible tool"))
    assert task["selection"]["response"]["tool"] == "json-check"
    result = runner.prepare_goal("UsageOS", "Prepare a brief.", ["brief"], query="NoMatchingEvidence",
                                client_factory=lambda: pytest.fail("model called without evidence"))
    assert result["status"] == "NO_CAPABILITY" and not result["model_called"]


def test_multiple_capabilities_need_explicit_selection_and_create_no_task(runner):
    result = prepare(runner)
    assert result["status"] == "SELECTION_REQUIRED" and not result["model_called"]
    assert list(runner.brief.workspace.root.iterdir()) == []


def test_clarification_is_unverified_and_creates_no_task(runner):
    model = selector("clarify", "Specify whether to quote evidence or check selected JSON syntax.")
    result = prepare(runner, client=model)
    assert result["status"] == "NEEDS_CLARIFICATION" and result["model_called"]
    assert result["selection"]["authority"] == "UNVERIFIED_MODEL_SELECTION"
    assert list(runner.brief.workspace.root.iterdir()) == []


@pytest.mark.parametrize("raw", [
    '{}', 'null', '[]', '{"tool":"shell","reason":"Run anything"}',
    '{"tool":"brief","reason":"ok","arguments":{"path":"/tmp/outside"}}',
    '{"tool":"brief","tool":"json-check","reason":"duplicate"}',
    '{"tool":"json-check","reason":NaN}', '{"tool":true,"reason":"bad"}',
    '{"tool":"json-check","reason":""}', '{"tool":"json-check","reason":"' + 'x' * 1001 + '"}',
    json.dumps({"tool": "json-check", "reason": "\ud800"}),
    '{"tool":"json-check","reason":"api_key=\"abcdefghijklmnop1234567890\""}', 'x' * 8001,
])
def test_malformed_or_widened_selection_is_rejected_without_persisting(runner, raw):
    with pytest.raises(TaskError, match="INVALID_MODEL_SELECTION_RESPONSE"):
        prepare(runner, client=selector(raw=raw))
    assert list(runner.brief.workspace.root.iterdir()) == []


@pytest.mark.parametrize("changes", [
    {"allowed": []}, {"allowed": ["shell"]}, {"allowed": ["brief", "brief"]},
    {"goal": ""}, {"goal": 'api_key="abcdefghijklmnop1234567890"'},
    {"query": None}, {"query": "x" * 201}, {"paths": []}, {"paths": ["../config.json"]},
    {"paths": ["Projects/UsageOS/credentials.json"]}, {"limit": True}, {"limit": 51},
])
def test_invalid_scope_fails_before_credentials_or_task_creation(runner, changes):
    args = {"project": "UsageOS", "goal": "Choose a task.", "allowed": ["brief", "json-check"],
            **settings(), **changes}
    with pytest.raises((TaskError, ValueError)):
        runner.prepare_goal(**args, client_factory=lambda: pytest.fail("credentials loaded before valid scope"))
    assert list(runner.brief.workspace.root.iterdir()) == []


@pytest.mark.parametrize("change", ["source", "json", "catalog"])
def test_changed_inputs_during_model_selection_invalidate_the_preparation(runner, env, monkeypatch, change):
    model = selector()
    original = model.complete
    def mutate(*args):
        result = original(*args)
        if change == "source":
            env[1].write_text('{}')
        elif change == "json":
            (env[0] / "Projects/UsageOS/config.json").write_text('{}')
        else:
            env[2]._conn.execute("UPDATE projects SET config_json=replace(config_json,'\"aliases\":[]','\"aliases\":[\"NewAlias\"]')")
            env[2]._conn.commit()
        return result
    monkeypatch.setattr(model, "complete", mutate)
    with pytest.raises(TaskError, match="STALE_SELECTION_INPUTS"):
        prepare(runner, client=model)
    assert list(runner.brief.workspace.root.iterdir()) == []


def test_budget_failure_and_ambiguous_provider_failure_do_not_prepare_or_retry(runner):
    model = client([{"input_tokens": 100}], max_cost_usd=.00001)
    with pytest.raises(ValueError, match="cost"):
        prepare(runner, client=model)
    assert len(model._http.calls) == 1
    model = client([{"input_tokens": 100}, OSError("private provider failure")])
    with pytest.raises(ValueError, match="no automatic replay"):
        prepare(runner, client=model)
    assert len(model._http.calls) == 2 and list(runner.brief.workspace.root.iterdir()) == []


@pytest.mark.parametrize("field,value", [("estimated_cost_usd", 1), ("input_tokens", True),
    ("reserved_cost_usd", float('nan')), ("provider", "anthropic"), ("model", "gpt-other")])
def test_invalid_metrics_fail_before_plan_creation(runner, monkeypatch, field, value):
    model = selector()
    original = model.complete
    def changed(*args):
        text, metrics = original(*args)
        return text, {**metrics, field: value}
    monkeypatch.setattr(model, 'complete', changed)
    with pytest.raises(TaskError, match="INVALID_SELECTION_METRICS"):
        prepare(runner, client=model)
    assert list(runner.brief.workspace.root.iterdir()) == []


@pytest.mark.parametrize("tool,mutation", [
    ("brief", lambda r: r["request"].update(goal="A different goal")),
    ("brief", lambda r: r["response"].update(tool="json-check")),
    ("brief", lambda r: r["candidates"][0].update(snapshot_sha256="0" * 64)),
    ("json-check", lambda r: r["request"].update(paths=["Projects/UsageOS/other.json"])),
    ("json-check", lambda r: r.update(method="openai")),
])
def test_rehashed_receipt_cannot_change_backend_binding(runner, tool, mutation):
    task = prepare(runner, select=tool)
    path = folder(runner, task) / "plan.json"
    record = json.loads(path.read_bytes())
    mutation(record["plan"]["selection"])
    digest = sha256(encoded(record["plan"]))
    record["plan_hash"] = digest
    path.write_bytes(encoded(record))
    # Also rewrite the private journal to test semantic binding beyond hashing.
    journal = path.with_name("events.jsonl")
    event = json.loads(journal.read_bytes())
    event["plan_hash"] = digest
    journal.write_bytes(encoded(event) + b'\n')
    with pytest.raises(TaskError):
        runner.run(task["task_id"], digest)
    assert not (folder(runner, task) / ("brief.md" if tool == "brief" else "check.json")).exists()


@pytest.mark.parametrize("tool", ["brief", "json-check"])
def test_selected_tasks_keep_owned_recovery_and_original_instruction(runner, monkeypatch, tool):
    task = prepare(runner, select=tool)
    module = tasks if tool == 'brief' else terminal_tasks
    name = '_record' if tool == 'brief' else '_record_check'
    original = getattr(module, name)
    def interrupt(handle, events, digest, state, **detail):
        original(handle, events, digest, state, **detail)
        if state == 'CREATED':
            raise KeyboardInterrupt()
    monkeypatch.setattr(module, name, interrupt)
    with pytest.raises(KeyboardInterrupt):
        runner.run(task["task_id"], task["plan_hash"])
    monkeypatch.setattr(module, name, original)
    assert runner.run(task["task_id"], task["plan_hash"])["status"] == "RECOVERY_REQUIRED"
    assert runner.recover(task["task_id"], task["plan_hash"])["status"] == "ROLLED_BACK"
    assert runner.inspect(task["task_id"])["plan"]["selection"]["request"]["goal"] == task["selection"]["request"]["goal"]


def test_cli_prepares_selection_without_loading_credentials_and_reports_pending_choice(runner, monkeypatch, capsys):
    args = ["--db-path", runner.brief.context.view.db_path, "--vault-root", str(runner.brief.context.root),
            "--task-dir", str(runner.brief.workspace.root), "prepare-goal", "UsageOS", "Choose a fixed task.",
            "--allow", "brief", "--query", "PostgreSQL", "--allow", "json-check", "--file", "Projects/UsageOS/config.json"]
    assert task_cli.main(args) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "SELECTION_REQUIRED"
    monkeypatch.setattr(task_cli, "_client", lambda *a: pytest.fail("credentials loaded without ask"))
    assert task_cli.main(args + ["--select", "brief"]) == 0
    task = json.loads(capsys.readouterr().out)
    assert task["status"] == "PREPARED" and not task["model_called"]


def test_secret_shaped_model_explanation_is_rejected_as_valid_json(runner):
    model = selector(reason='api_key="abcdefghijklmnop1234567890"')
    with pytest.raises(TaskError, match="INVALID_MODEL_SELECTION_RESPONSE"):
        prepare(runner, client=model)
    assert list(runner.brief.workspace.root.iterdir()) == []


@pytest.mark.parametrize("tool", ["brief", "json-check"])
def test_selected_backend_rechecks_snapshot_before_persisting(runner, env, monkeypatch, tool):
    backend = runner.brief if tool == 'brief' else runner.check
    original = backend.prepare
    def changed(*args, **kwargs):
        if tool == 'brief':
            env[1].write_text('{}')
        else:
            (env[0] / "Projects/UsageOS/config.json").write_text('{}')
        return original(*args, **kwargs)
    monkeypatch.setattr(backend, 'prepare', changed)
    with pytest.raises(TaskError):
        prepare(runner, select=tool)
    assert list(runner.brief.workspace.root.iterdir()) == []


def test_unavailable_operator_choice_never_falls_back_to_another_capability(runner):
    with pytest.raises(TaskError, match="SELECTED_CAPABILITY_UNAVAILABLE"):
        prepare(runner, query="NoMatchingEvidence", select="brief")
    assert list(runner.brief.workspace.root.iterdir()) == []


@pytest.mark.parametrize("tool", ["brief", "json-check"])
@pytest.mark.parametrize("schema", [[], {}])
def test_nonstring_schema_is_a_controlled_error_in_dispatch_and_backend(runner, tool, schema):
    task = prepare(runner, select=tool)
    path = folder(runner, task) / "plan.json"
    record = json.loads(path.read_bytes())
    record["plan"]["schema"] = schema
    record["plan_hash"] = sha256(encoded(record["plan"]))
    path.write_bytes(encoded(record))
    backend = runner.brief if tool == 'brief' else runner.check
    for inspect in (runner.inspect, backend.inspect):
        with pytest.raises(TaskError, match="UNSUPPORTED_TASK_PLAN"):
            inspect(task["task_id"])
