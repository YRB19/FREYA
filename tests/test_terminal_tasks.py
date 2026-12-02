"""Real subprocess checks, independent verification and durable failure boundaries."""
import json
import os
import signal
from pathlib import Path
import subprocess
import sys

import pytest

from freya import json_check, task_cli, terminal, terminal_tasks
from freya.project_context import ProjectContext
from freya.task_runner import TaskRunner
from freya.task_tools import TaskError, TaskHandle, TaskWorkspace, decode, encoded, sha256
from freya.terminal_tasks import JsonCheckService
from test_projects import env, accept


@pytest.fixture
def check(env, tmp_path):
    root, store, service, *_ = env
    accept(service)
    repo = root / "Projects/Lumen"
    repo.mkdir(parents=True)
    (repo / "config.json").write_bytes(b'{"enabled":true}')
    return JsonCheckService(ProjectContext(store.db_path, root), TaskWorkspace(tmp_path / "tasks", root))


def prepare(check):
    return check.prepare("Lumen", ["Projects/Lumen/config.json"])


def run(check, task):
    return check.run(task["task_id"], task["plan_hash"])


def source(check):
    return check.context.root / "Projects/Lumen/config.json"


def artifact(check, task):
    return check.workspace.root / task["task_id"] / "check.json"


def test_real_check_readback_replay_and_source_state_unchanged(check, monkeypatch):
    body = source(check).read_bytes()
    db = Path(check.context.view.db_path).read_bytes()
    task = prepare(check)
    assert task["model_called"] is False and not artifact(check, task).exists()
    result = run(check, task)
    assert result["status"] == "SUCCEEDED" and result["canonical_operations"] == 0
    report = json.loads(artifact(check, task).read_bytes())
    assert report["result"]["files"][0]["code"] == "VALID"
    assert report["process"]["exit_code"] == 0 and report["process"]["process_reaped"]
    assert check.verify(task["task_id"])["verification"]["independent_result"] == "MATCH"
    journal = check.inspect(task["task_id"])["events"]
    assert [e["state"] for e in journal] == ["PREPARED", "STARTED", "PROCESS_STARTED", "CREATED", "SUCCEEDED"]
    monkeypatch.setattr(terminal, "execute", lambda *a: pytest.fail("replayed a subprocess"))
    assert run(check, task)["replayed"]
    assert source(check).read_bytes() == body and Path(check.context.view.db_path).read_bytes() == db
    assert check.inspect(task["task_id"])["events"] == journal


@pytest.mark.parametrize("body,code", [
    (b'{}', "VALID"), (b' \n[1, 2] \t', "VALID"), (b'"[{\\\"}]"', "VALID"),
    (b'1e400', "VALID"), (b'', "INVALID_JSON"), (b'{} {}', "INVALID_JSON"),
    (b'\xc2\xa0{}', "INVALID_JSON"), (b'\xef\xbb\xbf{}', "INVALID_JSON"),
    (b'{"a":1,"a":2}', "DUPLICATE_KEY"), (b'{"x":NaN}', "NONSTANDARD_NUMBER"),
    (b'Infinity', "NONSTANDARD_NUMBER"), (b'-Infinity', "NONSTANDARD_NUMBER"),
    (b'\xff', "INVALID_UTF8"), (b'[' * 129 + b']' * 129, "NESTING_LIMIT"),
    (b'9' * 1001, "NUMBER_LIMIT"), (b'01', "INVALID_JSON"),
])
def test_real_worker_matches_independent_verifier_and_retains_failed_report(check, body, code, monkeypatch):
    source(check).write_bytes(body)
    task = prepare(check)
    result = run(check, task)
    assert result["status"] == ("SUCCEEDED" if code == "VALID" else "FAILED")
    report = json.loads(artifact(check, task).read_bytes())
    assert report["result"]["files"][0]["code"] == code
    assert check.verify(task["task_id"])["verification"]["read_back"] == "MATCH"
    monkeypatch.setattr(terminal, "execute", lambda *a: pytest.fail("replayed a failed check"))
    assert run(check, task)["replayed"]
    assert source(check).read_bytes() == body


@pytest.mark.parametrize("path", ["../config.json", "/tmp/config.json", "Projects/Lumen/.hidden.json",
    "Projects/Lumen/credentials.json", "Notion/Lumen/data.json", "Projects/Other/a.json", "Docs/Lumen.md",
    "Projects/Lumen/code.py", "Projects/Lumen/../escape.json"])
def test_refuse_non_repository_or_unsafe_paths(check, path):
    with pytest.raises(TaskError):
        check.prepare("Lumen", [path])
    assert list(check.workspace.root.iterdir()) == []


@pytest.mark.parametrize("kind", ["file_link", "directory_link", "hardlink", "fifo"])
def test_links_and_nonregular_files_refused(check, tmp_path, kind):
    path = source(check)
    path.unlink()
    if kind == "file_link":
        other = tmp_path / "outside.json"
        other.write_text('{}')
        path.symlink_to(other)
    elif kind == "directory_link":
        path.parent.rmdir()
        other = tmp_path / "outside"
        other.mkdir()
        (other / "config.json").write_text('{}')
        path.parent.symlink_to(other, target_is_directory=True)
    elif kind == "hardlink":
        other = tmp_path / "outside.json"
        other.write_text('{}')
        os.link(other, path)
    else:
        os.mkfifo(path)
    with pytest.raises(TaskError):
        prepare(check)


def test_unregistered_project_duplicate_input_and_budgets(check):
    with pytest.raises(TaskError, match="ACCEPTED_REPOSITORY_REQUIRED"):
        check.prepare("UsageOS", ["Projects/Lumen/config.json"])
    with pytest.raises(TaskError, match="DUPLICATE_JSON_SOURCE"):
        check.prepare("Lumen", ["Projects/Lumen/config.json"] * 2)
    with pytest.raises(TaskError, match="INVALID_JSON_CHECK_REQUEST"):
        check.prepare("Lumen", ["Projects/Lumen/config.json"] * 26)
    source(check).write_bytes(b' ' * 64001)
    with pytest.raises(TaskError, match="FILE_BYTE_BUDGET"):
        prepare(check)
    files = []
    for i in range(5):
        rel = f"Projects/Lumen/{i}.json"
        (check.context.root / rel).write_bytes(b' ' * 64000)
        files.append(rel)
    with pytest.raises(TaskError, match="INPUT_BYTE_BUDGET"):
        check.prepare("Lumen", files)


def test_case_alias_reads_accepted_repository_spelling(check):
    task = check.prepare("lumen", ["projects/lumen/config.json"])
    assert task["plan"]["manifest"]["files"][0]["path"] == "Projects/Lumen/config.json"
    assert run(check, task)["status"] == "SUCCEEDED"


@pytest.mark.parametrize("change", ["source", "identity", "catalog", "interpreter"])
def test_stale_plan_fails_before_process(check, env, monkeypatch, change):
    task = prepare(check)
    if change == "source":
        source(check).write_text('{"changed":true}')
    elif change == "identity":
        body = source(check).read_bytes()
        other = source(check).with_name("new.json")
        other.write_bytes(body)
        other.replace(source(check))
    elif change == "catalog":
        env[1]._conn.execute("UPDATE projects SET config_json=replace(config_json, 'LumenApp', 'LumenNew')")
        env[1]._conn.commit()
    else:
        original = terminal.profile
        monkeypatch.setattr(terminal, "profile", lambda: {**original(), "version": "changed"})
    monkeypatch.setattr(terminal, "execute", lambda *a: pytest.fail("launched stale task"))
    result = run(check, task)
    assert result["status"] == "FAILED" and not artifact(check, task).exists()


def test_source_changed_during_process_is_not_published(check, monkeypatch):
    task = prepare(check)
    original = terminal.execute
    def changed(*args):
        result = original(*args)
        source(check).write_text('{"changed":true}')
        return result
    monkeypatch.setattr(terminal, "execute", changed)
    result = run(check, task)
    assert result["status"] == "FAILED" and result["receipt"]["code"] == "STALE_SOURCE_OR_CATALOG"
    assert not artifact(check, task).exists()


@pytest.mark.parametrize("stdout,exit_code", [(b'{}', 0), (b'not-json', 0), (b'{"schema":0}', 1)])
def test_forged_or_malformed_subprocess_report_fails_closed(check, monkeypatch, stdout, exit_code):
    task = prepare(check)
    def forged(payload, fd, on_start):
        on_start(123)
        return stdout, {"exit_code": exit_code}
    monkeypatch.setattr(terminal, "execute", forged)
    result = run(check, task)
    assert result["status"] == "FAILED" and not artifact(check, task).exists()


def test_forged_valid_result_for_invalid_source_is_independently_rejected(check, monkeypatch):
    source(check).write_bytes(b'not json')
    task = prepare(check)
    def forged(payload, fd, on_start):
        on_start(123)
        manifest = task["plan"]["manifest"]
        fake = {"schema": "freya.json-check-result.v1", "files": [{"path": manifest["files"][0]["path"],
                  "sha256": manifest["files"][0]["sha256"], "code": "VALID"}]}
        return encoded(fake), {"exit_code": 0}
    monkeypatch.setattr(terminal, "execute", forged)
    assert run(check, task)["receipt"]["code"] == "TERMINAL_RESULT_VERIFICATION_FAILED"


def test_plan_hash_and_profile_contract(check, monkeypatch):
    task = prepare(check)
    with pytest.raises(TaskError, match="HASH_MISMATCH"):
        check.run(task["task_id"], "0" * 64)
    path = check.workspace.root / task["task_id"] / "plan.json"
    record = decode(path.read_bytes())
    record["plan"]["profile"]["flags"].append("-m")
    record["plan_hash"] = sha256(encoded(record["plan"]))
    path.write_bytes(encoded(record))
    with pytest.raises(TaskError, match="INVALID_TASK_JOURNAL"):
        check.run(task["task_id"], record["plan_hash"])
    journal = path.with_name("events.jsonl")
    event = decode(journal.read_bytes())
    event["plan_hash"] = record["plan_hash"]
    journal.write_bytes(encoded(event) + b'\n')
    monkeypatch.setattr(terminal, "execute", lambda *a: pytest.fail("executed modified profile"))
    assert check.run(task["task_id"], record["plan_hash"])["receipt"]["code"] == "TERMINAL_PROFILE_OR_INTERPRETER_CHANGED"


def test_completed_report_tampering_is_visible_and_preserved(check):
    task = prepare(check)
    assert run(check, task)["status"] == "SUCCEEDED"
    artifact(check, task).write_text('{}')
    with pytest.raises(TaskError, match="VERIFICATION_FAILED"):
        check.verify(task["task_id"])
    assert run(check, task)["status"] == "RECOVERY_REQUIRED"
    with pytest.raises(TaskError, match="VERIFICATION_FAILED"):
        check.recover(task["task_id"], task["plan_hash"])
    assert artifact(check, task).read_text() == '{}'


@pytest.mark.parametrize("stage", ["STARTED", "PROCESS_STARTED", "CREATED"])
def test_interrupted_task_never_replays_and_explicit_recovery_removes_only_owned_report(check, stage, monkeypatch):
    task = prepare(check)
    original = terminal_tasks._record_check
    def interrupted(handle, events, digest, state, **detail):
        original(handle, events, digest, state, **detail)
        if state == stage:
            raise KeyboardInterrupt()
    monkeypatch.setattr(terminal_tasks, "_record_check", interrupted)
    with pytest.raises(KeyboardInterrupt):
        run(check, task)
    monkeypatch.setattr(terminal_tasks, "_record_check", original)
    monkeypatch.setattr(terminal, "execute", lambda *a: pytest.fail("replayed interrupted task"))
    assert run(check, task)["status"] == "RECOVERY_REQUIRED"
    assert check.recover(task["task_id"], task["plan_hash"])["status"] == "ROLLED_BACK"
    assert not artifact(check, task).exists()


def test_unknown_artifact_and_crash_before_ownership_record_preserved(check, monkeypatch):
    task = prepare(check)
    original = TaskHandle.create
    def interrupted(handle, name, data):
        result = original(handle, name, data)
        if name == "check.json":
            raise KeyboardInterrupt()
        return result
    monkeypatch.setattr(TaskHandle, "create", interrupted)
    with pytest.raises(KeyboardInterrupt):
        run(check, task)
    assert run(check, task)["status"] == "RECOVERY_REQUIRED"
    with pytest.raises(TaskError, match="OWNERSHIP_UNCONFIRMED"):
        check.recover(task["task_id"], task["plan_hash"])
    assert artifact(check, task).exists()


def test_existing_output_is_not_overwritten(check):
    task = prepare(check)
    artifact(check, task).write_text('owned by someone else')
    artifact(check, task).chmod(0o600)
    assert run(check, task)["status"] == "RECOVERY_REQUIRED"
    assert artifact(check, task).read_text() == 'owned by someone else'


def test_minimal_environment_no_project_cwd_and_inherited_lease(check, monkeypatch):
    task = prepare(check)
    monkeypatch.setenv("OPENAI_API_KEY", "test-value-not-for-child")
    monkeypatch.setenv("PYTHONPATH", str(check.context.root))
    original = terminal.subprocess.Popen
    observed = []
    def inspect(*args, **kwargs):
        assert kwargs["env"] == terminal.ENV and kwargs["cwd"] == "/"
        assert kwargs["close_fds"] and kwargs["start_new_session"]
        assert len(kwargs["pass_fds"]) == 1
        assert args[0][1:5] == ["-I", "-S", "-B", "-c"] and args[0][5] == terminal.WORKER
        observed.append(True)
        return original(*args, **kwargs)
    monkeypatch.setattr(terminal.subprocess, "Popen", inspect)
    assert run(check, task)["status"] == "SUCCEEDED" and observed


@pytest.mark.parametrize("worker,code", [
    ("import time; time.sleep(10)", "TERMINAL_WALL_TIME_EXCEEDED"),
    ("import sys; sys.stdout.write('x' * 50000); sys.stdout.flush()", "TERMINAL_OUTPUT_BUDGET_EXCEEDED"),
    ("import sys; sys.stderr.write('x' * 50000); sys.stderr.flush()", "TERMINAL_OUTPUT_BUDGET_EXCEEDED"),
    ("import sys; sys.stderr.write('private exception body'); sys.exit(2)", "TERMINAL_WORKER_FAILED_DETAILS_WITHHELD"),
])
def test_process_limits_reap_child_and_withhold_prose(check, monkeypatch, worker, code):
    monkeypatch.setattr(terminal, "WORKER", worker)
    # Shorten only the timeout case. Output/error cases need the production
    # startup allowance, especially for cold interpreters on hosted macOS.
    if code == "TERMINAL_WALL_TIME_EXCEEDED":
        monkeypatch.setitem(terminal.LIMITS, "wall_seconds", .4)
    task = prepare(check)
    pids = []
    original = terminal.subprocess.Popen
    def track(*a, **kw):
        process = original(*a, **kw)
        pids.append(process.pid)
        return process
    monkeypatch.setattr(terminal.subprocess, "Popen", track)
    result = run(check, task)
    assert result["status"] == "FAILED" and result["receipt"]["code"] == code, result
    assert "private exception" not in json.dumps(check.inspect(task["task_id"]))
    with pytest.raises(ProcessLookupError):
        os.kill(pids[0], 0)


def test_worker_inherits_lease_after_parent_descriptor_closes(check):
    task = prepare(check)
    with check.workspace.task(task["task_id"]) as handle:
        child = subprocess.Popen([sys.executable, "-I", "-S", "-c", "import time; time.sleep(10)"],
                                 pass_fds=(handle.lease_fd,))
    try:
        with pytest.raises(TaskError, match="TASK_BUSY"):
            check.inspect(task["task_id"])
    finally:
        child.kill()
        child.wait()
    assert check.inspect(task["task_id"])["status"] == "PREPARED"


def test_cli_dispatch_and_failure_exit_status(check, capsys):
    args = ["--db-path", check.context.view.db_path, "--vault-root", str(check.context.root),
            "--task-dir", str(check.workspace.root)]
    source(check).write_text('{"bad":}')
    assert task_cli.main(args + ["prepare-check", "Lumen", "--file", "Projects/Lumen/config.json"]) == 0
    task = json.loads(capsys.readouterr().out)
    assert task_cli.main(args + ["show", task["task_id"]]) == 0
    capsys.readouterr()
    assert task_cli.main(args + ["run", task["task_id"], "--expected-plan", task["plan_hash"]]) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "FAILED"
    assert task_cli.main(args + ["verify", task["task_id"]]) == 2
    assert json.loads(capsys.readouterr().out)["verification"]["read_back"] == "MATCH"
    runner = TaskRunner(check.context.view.db_path, check.context.root, check.workspace.root)
    assert runner.run(task["task_id"], task["plan_hash"])["replayed"]


def test_real_worker_alarm_releases_lease_without_parent_deadline(check):
    task = prepare(check)
    with check.workspace.task(task["task_id"]) as handle:
        child = subprocess.Popen([sys.executable, "-I", "-S", "-B", "-c", terminal.WORKER],
                                 env=terminal.ENV, cwd="/", stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, pass_fds=(handle.lease_fd,))
    try:
        with pytest.raises(TaskError, match="TASK_BUSY"):
            check.inspect(task["task_id"])
        # Deliberately leave stdin open: no parent selector/deadline is active.
        assert child.wait(timeout=8) == -signal.SIGALRM
    finally:
        if child.poll() is None:
            child.kill()
        child.wait()
        for pipe in (child.stdin, child.stdout, child.stderr):
            pipe.close()
    assert check.inspect(task["task_id"])["status"] == "PREPARED"


def test_unconfirmed_process_cleanup_requires_recovery(check, monkeypatch):
    task = prepare(check)
    def uncertain(payload, fd, on_start):
        on_start(123)
        raise terminal.TerminalCleanupError("TERMINAL_CLEANUP_UNCONFIRMED")
    monkeypatch.setattr(terminal, "execute", uncertain)
    assert run(check, task)["status"] == "RECOVERY_REQUIRED"


def test_explicit_verification_detects_changed_source_without_rewriting_journal(check):
    task = prepare(check)
    run(check, task)
    journal = check.inspect(task["task_id"])["events"]
    source(check).write_text('{"new":true}')
    with pytest.raises(TaskError, match="STALE_SOURCE_OR_CATALOG"):
        check.verify(task["task_id"])
    assert check.inspect(task["task_id"])["events"] == journal
    assert run(check, task)["replayed"]  # replay checks the saved artifact, never reruns a command


def test_final_source_change_requires_recovery(check, monkeypatch):
    task = prepare(check)
    original = TaskHandle.create
    def changed(handle, name, data):
        result = original(handle, name, data)
        if name == 'check.json':
            source(check).write_text('{"new":true}')
        return result
    monkeypatch.setattr(TaskHandle, 'create', changed)
    result = run(check, task)
    assert result["status"] == "RECOVERY_REQUIRED"
    # Recovery is independent of current source/catalog availability.
    source(check).unlink()
    assert check.recover(task["task_id"], task["plan_hash"])["status"] == "ROLLED_BACK"


def test_repository_identity_is_bound_even_when_source_identity_and_bytes_match(check, monkeypatch):
    task = prepare(check)
    repo = source(check).parent
    previous = repo.with_name("Previous")
    repo.rename(previous)
    repo.mkdir()
    (previous / "config.json").rename(source(check))
    monkeypatch.setattr(terminal, "execute", lambda *a: pytest.fail("launched after repository replacement"))
    assert run(check, task)["receipt"]["code"] == "STALE_SOURCE_OR_CATALOG"
