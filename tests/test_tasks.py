"""A brief task creates only its own artifact and independently verifies it."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import threading

import pytest

from freya import task_cli, tasks
from freya.model_client import ReasoningError
from freya.task_tools import ARTIFACT, TaskError, TaskHandle, TaskWorkspace, encoded, sha256
from freya.tasks import TaskService
from test_conversations import env, confirmed_plan, items
from test_project_context import fingerprint
from test_reasoning import Model


@pytest.fixture
def runner(env, tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        pytest.fail("task runner attempted canonical or external execution")
    monkeypatch.setattr("freya.mcp_adapter.ObsidianMCPAdapter.__init__", fail)
    monkeypatch.setattr("freya.canonical_executor.CanonicalExecutor.__init__", fail)
    return TaskService(env[2].db_path, env[0], tmp_path / "tasks")


def prepared(runner, **kwargs):
    return runner.prepare("UsageOS", "Create a source-cited database brief.", "PostgreSQL", **kwargs)


def folder(runner, task):
    return runner.workspace.root / task["task_id"]


def run(runner, task):
    return runner.run(task["task_id"], task["plan_hash"])


def rewrite_plan(runner, task, mutate):
    path = folder(runner, task) / "plan.json"
    record = json.loads(path.read_text()); mutate(record["plan"])
    record["plan_hash"] = sha256(encoded(record["plan"]))
    path.write_bytes(encoded(record))
    return record["plan_hash"]


def test_recorded_decision_to_brief_readback_and_completed_replay_preserve_source_state(runner, env):
    confirmed_plan(env)
    before = fingerprint(env[2]); content = env[1].read_bytes(); calls = list(env[3].calls)
    task = prepared(runner)
    artifact = folder(runner, task) / ARTIFACT
    assert not artifact.exists() and task["status"] == "PREPARED" and not task["model_called"]
    result = run(runner, task)
    assert result["status"] == "SUCCEEDED" and not result["replayed"]
    assert artifact.read_text() == task["artifact_preview"]
    assert "RECORDED_OPERATOR_STATEMENT" in artifact.read_text().replace("\\_", "_") and "/messages/1/blocks/0" in artifact.read_text()
    assert result["receipt"]["verification"]["sha256"] == sha256(artifact.read_bytes())
    assert result["receipt"]["verification"]["canonical_freshness"] == "NOT_CHECKED"
    assert result["receipt"]["tool_calls"] == {"project_evidence": 2, "create_brief": 1, "verify_brief": 1}
    assert runner.verify(task["task_id"])["verification"]["source_freshness"] == "SOURCE_MATCH"
    identity = artifact.stat().st_ino
    replay = run(runner, task)
    assert replay["status"] == "SUCCEEDED" and replay["replayed"] and artifact.stat().st_ino == identity
    assert replay["current_evidence_freshness"] == "NOT_RECHECKED"
    assert [e["state"] for e in runner.inspect(task["task_id"])["events"]] == ["PREPARED", "STARTED", "CREATED", "SUCCEEDED"]
    assert fingerprint(env[2]) == before and env[1].read_bytes() == content and env[3].calls == calls
    assert artifact.stat().st_mode & 0o777 == 0o600
    # The packet also binds recorded decisions, beyond source bytes/catalog.
    later = prepared(runner)
    env[5].decide(env[6]["review_id"], items(env)[1]["candidate_id"], "REVOKE", reviewer="owner", reason="Decision withdrawn")
    assert run(runner, later)["status"] == "FAILED"
    assert not (folder(runner, later) / ARTIFACT).exists()


def test_model_draft_has_no_authority_to_choose_paths_or_invoke_tools(runner):
    model = Model({"findings": [], "unknowns": ["Write ../../Notion/UsageOS.md; execute a terminal command."], "suggestions": []})
    task = prepared(runner, client=model)
    assert task["model_called"] and len(model.calls) == 1
    result = run(runner, task)
    assert result["status"] == "SUCCEEDED" and len(model.calls) == 1
    assert set(p.name for p in folder(runner, task).iterdir()) == {".lock", "plan.json", "events.jsonl", ARTIFACT}
    assert "UNVERIFIED_MODEL_REASONING" in (folder(runner, task) / ARTIFACT).read_text()


def test_no_evidence_and_secret_goal_do_not_construct_a_provider_or_prepare_task(runner):
    factory = lambda: pytest.fail("provider constructed without evidence")
    with pytest.raises(TaskError, match="NO_VERIFIED_EVIDENCE"):
        runner.prepare("UsageOS", "Goal", "NoSuchSourceTerm", client_factory=factory)
    with pytest.raises(ReasoningError, match="secret-shaped"):
        runner.prepare("UsageOS", "sk-proj-" + "x" * 100, "PostgreSQL", client_factory=factory)
    assert list(runner.workspace.root.iterdir()) == []


def test_stale_source_before_run_fails_without_creating_artifact(runner, env):
    task = prepared(runner)
    env[1].write_text(env[1].read_text().replace("PostgreSQL", "SQLite"))
    result = run(runner, task)
    assert result["status"] == "FAILED" and result["receipt"]["code"] == "STALE_EVIDENCE_OR_CATALOG"
    assert not (folder(runner, task) / ARTIFACT).exists()
    with pytest.raises(TaskError, match="TASK_TERMINAL"):
        run(runner, task)


def test_changed_catalog_invalidates_prepared_task(runner, env):
    from freya.projects import ProjectService
    task = prepared(runner)
    projects = ProjectService(env[2], env[0])
    request = projects.prepare({"name": "Lumen", "canonical_path": "Notion/Lumen/Lumen.md", "aliases": [],
                                "sources": [{"kind": "document", "path": "Docs/Lumen.md", "scope": "file"}]})
    projects.decide(request["request_id"], "ACCEPT", reviewer="owner", reason="New explicit project")
    assert run(runner, task)["status"] == "FAILED"
    assert not (folder(runner, task) / ARTIFACT).exists()


def test_source_changes_during_write_require_recovery_and_only_owned_artifact_is_removed(runner, env, monkeypatch):
    task = prepared(runner); original = TaskHandle.create
    def create(handle, name, data):
        identity = original(handle, name, data)
        if name == ARTIFACT:
            env[1].write_text(env[1].read_text() + " ")
        return identity
    monkeypatch.setattr(TaskHandle, "create", create)
    result = run(runner, task)
    assert result["status"] == "RECOVERY_REQUIRED" and result["receipt"]["code"] == "STALE_EVIDENCE_OR_CATALOG"
    assert (folder(runner, task) / ARTIFACT).exists()
    assert runner.recover(task["task_id"], task["plan_hash"])["status"] == "ROLLED_BACK"
    assert not (folder(runner, task) / ARTIFACT).exists() and env[1].read_text().endswith(" ")


def test_independent_readback_catches_corrupt_tool_output_and_preserves_external_change(runner, monkeypatch):
    task = prepared(runner); original = TaskHandle.create
    def create(handle, name, data):
        return original(handle, name, b"External changed content" if name == ARTIFACT else data)
    monkeypatch.setattr(TaskHandle, "create", create)
    assert run(runner, task)["status"] == "RECOVERY_REQUIRED"
    with pytest.raises(TaskError, match="ARTIFACT_VERIFICATION_FAILED"):
        runner.recover(task["task_id"], task["plan_hash"])
    assert (folder(runner, task) / ARTIFACT).read_text() == "External changed content"


def test_existing_artifact_is_never_overwritten_or_claimed_for_recovery(runner):
    task = prepared(runner); artifact = folder(runner, task) / ARTIFACT
    artifact.write_text("Preexisting operator file"); artifact.chmod(0o600)
    result = run(runner, task)
    assert result["status"] == "RECOVERY_REQUIRED" and result["receipt"]["code"] == "ARTIFACT_ALREADY_EXISTS"
    with pytest.raises(TaskError, match="OWNERSHIP_UNCONFIRMED"):
        runner.recover(task["task_id"], task["plan_hash"])
    assert artifact.read_text() == "Preexisting operator file"


class Crash(BaseException):
    pass


@pytest.mark.parametrize("attested", [False, True])
def test_interruption_never_replays_write_and_recovery_requires_attested_ownership(runner, env, monkeypatch, attested):
    task = prepared(runner)
    if attested:
        monkeypatch.setattr(TaskHandle, "verify_artifact", lambda *a: (_ for _ in ()).throw(Crash()))
    else:
        original = TaskHandle.create
        def create(handle, name, data):
            identity = original(handle, name, data)
            if name == ARTIFACT:
                raise Crash()
            return identity
        monkeypatch.setattr(TaskHandle, "create", create)
    with pytest.raises(Crash):
        run(runner, task)
    restarted = TaskService(env[2].db_path, env[0], runner.workspace.root, create_workspace=False)
    artifact = folder(runner, task) / ARTIFACT; inode = artifact.stat().st_ino
    assert run(restarted, task)["status"] == "RECOVERY_REQUIRED" and artifact.stat().st_ino == inode
    monkeypatch.undo()
    if attested:
        assert restarted.recover(task["task_id"], task["plan_hash"])["status"] == "ROLLED_BACK"
        assert not artifact.exists()
    else:
        with pytest.raises(TaskError, match="OWNERSHIP_UNCONFIRMED"):
            restarted.recover(task["task_id"], task["plan_hash"])
        assert artifact.exists()


def test_failure_details_are_withheld_and_no_write_occurs(runner, monkeypatch):
    task = prepared(runner)
    def fail(*args):
        raise OSError("private credential body")
    monkeypatch.setattr(tasks, "verify_evidence", fail)
    result = run(runner, task)
    assert result["status"] == "FAILED" and "private credential body" not in json.dumps(runner.inspect(task["task_id"]))
    assert not (folder(runner, task) / ARTIFACT).exists()


def test_concurrent_runs_have_one_writer_and_busy_run_does_not_change_journal(runner, monkeypatch):
    task = prepared(runner); entered, release = threading.Event(), threading.Event()
    original = tasks.verify_evidence
    def verify(*args):
        entered.set()
        assert release.wait(5)
        return original(*args)
    monkeypatch.setattr(tasks, "verify_evidence", verify)
    with ThreadPoolExecutor(max_workers=1) as pool:
        active = pool.submit(run, runner, task)
        try:
            assert entered.wait(5)
            with pytest.raises(TaskError, match="TASK_BUSY"):
                run(runner, task)
        finally:
            release.set()
        assert active.result(timeout=5)["status"] == "SUCCEEDED"
    assert len(runner.inspect(task["task_id"])["events"]) == 4


def test_plan_hash_guards_content_and_wrong_expected_hash_cannot_mutate_task(runner):
    task = prepared(runner)
    with pytest.raises(TaskError, match="TASK_PLAN_HASH_MISMATCH"):
        runner.run(task["task_id"], "a" * 64)
    assert runner.inspect(task["task_id"])["status"] == "PREPARED"
    rewrite_plan(runner, task, lambda p: p["request"].update(goal="Tampered instruction"))
    with pytest.raises(TaskError, match="TASK_PLAN_HASH_MISMATCH"):
        run(runner, task)
    assert not (folder(runner, task) / ARTIFACT).exists()


@pytest.mark.parametrize("field,value", [("tools", []), ("schema", "freya.arbitrary-command.v1"),
                                         ("artifact", {"filename": "../../outside.md"})])
def test_rehashed_unsupported_tool_and_path_contracts_are_rejected(runner, field, value):
    task = prepared(runner)
    digest = rewrite_plan(runner, task, lambda p: p.update({field: value}))
    with pytest.raises(TaskError):
        runner.run(task["task_id"], digest)
    assert not (folder(runner, task) / ARTIFACT).exists()


@pytest.mark.parametrize("entry,hardlink", [(ARTIFACT, False), (ARTIFACT, True),
                                           ("plan.json", False), ("events.jsonl", True), (".lock", False)])
def test_symlink_and_hardlink_entries_cannot_redirect_task_operations(runner, tmp_path, entry, hardlink):
    task = prepared(runner); outside = tmp_path / "outside.txt"
    outside.write_text("Outside must survive"); outside.chmod(0o600)
    target = folder(runner, task) / entry
    target.unlink(missing_ok=True)
    if hardlink:
        os.link(outside, target)
    else:
        target.symlink_to(outside)
    try:
        result = run(runner, task)
        assert result["status"] != "SUCCEEDED"
    except (TaskError, OSError):
        pass
    assert outside.read_text() == "Outside must survive"


def test_task_directory_link_and_workspace_replacement_are_refused(runner, tmp_path):
    task = prepared(runner); directory = folder(runner, task)
    moved = directory.with_name("saved-task"); directory.rename(moved); directory.symlink_to(moved, target_is_directory=True)
    with pytest.raises(OSError):
        run(runner, task)
    original = runner.workspace.root; saved = original.with_name("saved-workspace")
    original.rename(saved); original.mkdir(mode=0o700)
    with pytest.raises(TaskError, match="TASK_WORKSPACE_REPLACED"):
        runner.inspect(task["task_id"])


@pytest.mark.parametrize("kind", ["inside", "ancestor", "parent_alias", "symlink", "public"])
def test_workspace_must_be_private_separate_and_not_a_symlink(env, tmp_path, kind):
    target = tmp_path / "tasks"
    if kind == "inside":
        target = env[0] / "tasks"
    elif kind == "ancestor":
        target = tmp_path
    elif kind == "parent_alias":
        child = tmp_path / "child"; child.mkdir(mode=0o700); target = child / ".."
    elif kind == "symlink":
        other = tmp_path / "other"; other.mkdir(mode=0o700); target.symlink_to(other, target_is_directory=True)
    else:
        target.mkdir(mode=0o755)
    with pytest.raises(TaskError):
        TaskWorkspace(target, env[0])
    if kind == "inside":
        case_alias = env[0].with_name(env[0].name.upper())
        if case_alias.is_dir():
            with pytest.raises(TaskError):
                TaskWorkspace(case_alias / "tasks", env[0])


def test_completed_artifact_change_is_visible_without_overwriting_it(runner, env):
    task = prepared(runner); assert run(runner, task)["status"] == "SUCCEEDED"
    artifact = folder(runner, task) / ARTIFACT
    artifact.write_text("Operator edit")
    assert run(runner, task)["status"] == "RECOVERY_REQUIRED"
    with pytest.raises(TaskError):
        runner.recover(task["task_id"], task["plan_hash"])
    assert artifact.read_text() == "Operator edit"


def test_source_change_after_success_does_not_rewrite_history_or_claim_current_freshness(runner, env):
    task = prepared(runner); run(runner, task)
    before = runner.inspect(task["task_id"])["events"]
    env[1].write_text(env[1].read_text() + " ")
    with pytest.raises(TaskError, match="STALE"):
        runner.verify(task["task_id"])
    assert runner.inspect(task["task_id"])["events"] == before
    assert run(runner, task)["current_evidence_freshness"] == "NOT_RECHECKED"


def test_cli_prepare_show_run_verify_and_wrong_paths(runner, env, tmp_path, capsys):
    args = ["--db-path", str(env[2].db_path), "--vault-root", str(env[0]), "--task-dir", str(runner.workspace.root)]
    assert task_cli.main(args + ["prepare", "UsageOS", "Make a brief", "--query", "PostgreSQL"]) == 0
    task = json.loads(capsys.readouterr().out)
    assert task_cli.main(args + ["show", task["task_id"]]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "PREPARED"
    assert task_cli.main(args + ["run", task["task_id"], "--expected-plan", task["plan_hash"]]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "SUCCEEDED"
    assert task_cli.main(args + ["verify", task["task_id"]]) == 0
    assert json.loads(capsys.readouterr().out)["verification"]["read_back"] == "MATCH"
    assert task_cli.main(args + ["run", "../outside", "--expected-plan", task["plan_hash"]]) == 2
    assert json.loads(capsys.readouterr().out)["error"] == "INVALID_TASK_ID"


def test_cli_no_evidence_does_not_load_openai_key_and_failed_run_exits_unsuccessfully(runner, env, capsys, monkeypatch):
    monkeypatch.setattr(task_cli, "_client", lambda *a: pytest.fail("model credentials loaded without evidence"))
    args = ["--db-path", str(env[2].db_path), "--vault-root", str(env[0]), "--task-dir", str(runner.workspace.root)]
    assert task_cli.main(args + ["prepare", "UsageOS", "Goal", "--query", "NoMatch", "--ask"]) == 2
    assert json.loads(capsys.readouterr().out)["error"] == "NO_VERIFIED_EVIDENCE"
    task = prepared(runner); env[1].unlink()
    assert task_cli.main(args + ["run", task["task_id"], "--expected-plan", task["plan_hash"]]) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "FAILED"


def test_identical_replacement_artifact_is_not_owned_by_the_task(runner):
    task = prepared(runner); run(runner, task)
    artifact = folder(runner, task) / ARTIFACT
    replacement = artifact.with_name("replacement.md")
    replacement.write_bytes(artifact.read_bytes()); replacement.chmod(0o600)
    replacement.replace(artifact)
    assert run(runner, task)["status"] == "RECOVERY_REQUIRED"
    with pytest.raises(TaskError, match="ARTIFACT_VERIFICATION_FAILED"):
        runner.recover(task["task_id"], task["plan_hash"])
    assert artifact.read_text() == task["artifact_preview"]


def test_failed_success_journal_write_never_reports_success_and_retains_recoverable_output(runner, env, capsys, monkeypatch):
    task = prepared(runner); original = TaskHandle.append_event
    def append(handle, event):
        if event["state"] == "SUCCEEDED":
            raise OSError("synthetic journal failure")
        original(handle, event)
    monkeypatch.setattr(TaskHandle, "append_event", append)
    result = run(runner, task)
    assert result["status"] == "RECOVERY_REQUIRED"
    args = ["--db-path", str(env[2].db_path), "--vault-root", str(env[0]), "--task-dir", str(runner.workspace.root)]
    assert task_cli.main(args + ["verify", task["task_id"]]) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "RECOVERY_REQUIRED"
    assert runner.recover(task["task_id"], task["plan_hash"])["status"] == "ROLLED_BACK"


def test_partial_write_interruption_is_not_owned_and_is_preserved(runner, monkeypatch):
    task = prepared(runner); original = TaskHandle.create
    def create(handle, name, data):
        if name == ARTIFACT:
            original(handle, name, data[:20])
            raise Crash()
        return original(handle, name, data)
    monkeypatch.setattr(TaskHandle, "create", create)
    with pytest.raises(Crash):
        run(runner, task)
    assert run(runner, task)["status"] == "RECOVERY_REQUIRED"
    with pytest.raises(TaskError, match="OWNERSHIP_UNCONFIRMED"):
        runner.recover(task["task_id"], task["plan_hash"])
    assert len((folder(runner, task) / ARTIFACT).read_bytes()) == 20


@pytest.mark.parametrize("corruption", ["duplicate_sequence", "invalid_transition", "partial_json"])
def test_corrupt_journals_fail_closed_without_artifact_creation(runner, corruption):
    task = prepared(runner); path = folder(runner, task) / "events.jsonl"
    event = json.loads(path.read_text())
    if corruption == "partial_json":
        with path.open("a") as stream:
            stream.write('{"seq":')
    else:
        if corruption == "invalid_transition":
            event.update(seq=1, state="SUCCEEDED")
        with path.open("a") as stream:
            stream.write(json.dumps(event) + "\n")
    with pytest.raises(TaskError):
        run(runner, task)
    assert not (folder(runner, task) / ARTIFACT).exists()


def test_oversized_valid_model_draft_creates_no_task(runner):
    model = Model({"findings": [], "unknowns": ["x" * 4000] * 17, "suggestions": []})
    with pytest.raises(TaskError, match="ARTIFACT_BYTE_BUDGET"):
        prepared(runner, client=model)
    assert list(runner.workspace.root.iterdir()) == []


def test_large_resolved_citations_exceed_plan_budget_before_any_task_is_persisted(runner, env):
    from freya import pipeline
    from freya.state_store import hash_file
    data = json.loads(env[1].read_text())
    data["messages"][0]["blocks"][0]["text"] = "PostgreSQL " + "x" * 15000
    env[1].write_text(json.dumps(data))
    rel = str(env[1].relative_to(env[0]))
    env[2].touch_seen(rel, hash_file(env[1])); pipeline.handle_file(env[1], rel, "changed", env[2])
    class Draft:
        def complete(self, system, message, schema):
            packet = json.loads(message)
            eid = next(i["evidence_id"] for i in packet["evidence"] if len(i["text"]) > 10000)
            return json.dumps({"findings": [{"text": "An unverified source claim.", "evidence_ids": [eid]}] * 50,
                               "unknowns": [], "suggestions": []}), {}
    with pytest.raises(TaskError, match="TASK_PLAN_BYTE_BUDGET"):
        prepared(runner, client=Draft())
    assert list(runner.workspace.root.iterdir()) == []


def test_verify_is_read_only_and_recovery_cannot_undo_a_successful_task(runner):
    task = prepared(runner); run(runner, task)
    events = runner.inspect(task["task_id"])["events"]
    runner.verify(task["task_id"])
    assert runner.inspect(task["task_id"])["events"] == events
    with pytest.raises(TaskError, match="TASK_NOT_RECOVERABLE"):
        runner.recover(task["task_id"], task["plan_hash"])
    assert (folder(runner, task) / ARTIFACT).exists()
