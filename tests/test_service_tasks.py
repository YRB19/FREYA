"""Public-service scope, HTTP isolation, result freshness and durable recovery."""
import io
import json
from pathlib import Path
import ssl
from types import SimpleNamespace
import urllib.error

import pytest

from freya import github_check as github, service_tasks, task_cli
from freya.task_runner import TaskRunner
from freya.task_tools import TaskError, encoded, sha256
from test_projects import env, accept, manifest


SCOPE = {"repository": "owner/repo", "run_id": 123, "attempt": 1, "head_sha": "a" * 40}


def response(**changes):
    return {"id": 123, "run_attempt": 1, "head_sha": "a" * 40, "workflow_id": 456,
            "repository": {"full_name": "Owner/Repo", "private": False}, "status": "completed",
            "conclusion": "success", "html_url": "https://untrusted.invalid/ignored", **changes}


class Response(io.BytesIO):
    status = 200
    headers = {"Content-Type": "application/json; charset=utf-8"}

    def geturl(self):
        return github.endpoint(SCOPE)


@pytest.fixture
def wire(monkeypatch):
    calls, replies = [], []

    def open_http(self, request, timeout):
        calls.append((request, timeout))
        item = replies.pop(0) if replies else response()
        if isinstance(item, Exception):
            raise item
        return item if isinstance(item, Response) else Response(encoded(item) if not isinstance(item, bytes) else item)

    monkeypatch.setattr("urllib.request.OpenerDirector.open", open_http)
    return calls, replies


@pytest.fixture
def runner(env, tmp_path):
    root, store, projects, *_ = env
    accept(projects)
    return TaskRunner(store.db_path, root, tmp_path / "tasks")


def prepare(runner):
    return runner.prepare_github("Lumen", **SCOPE)


def run(runner, task):
    return runner.run(task["task_id"], task["plan_hash"])


def artifact(runner, task):
    return runner.brief.workspace.root / task["task_id"] / "service.json"


def test_offline_preview_run_independent_fetch_verify_and_historical_replay(runner, wire):
    calls, replies = wire
    db = Path(runner.brief.context.view.db_path)
    before = db.read_bytes()
    task = prepare(runner)
    assert calls == [] and not artifact(runner, task).exists()
    assert runner.inspect(task["task_id"])["plan"] == task["plan"]
    result = run(runner, task)
    assert result["status"] == "SUCCEEDED" and result["remote_writes"] == 0 and not result["model_called"]
    assert len(calls) == 2 and result["receipt"]["independent_fetch"] == "MATCH"
    report = json.loads(artifact(runner, task).read_bytes())
    assert "untrusted.invalid" not in json.dumps(report)
    assert report["result"]["html_url"].startswith("https://github.com/owner/repo/")
    assert runner.verify(task["task_id"])["verification"]["remote_freshness"] == "MATCH"
    journal = runner.inspect(task["task_id"])["events"]
    assert [e["state"] for e in journal] == ["PREPARED", "STARTED", "CREATED", "SUCCEEDED"]
    assert run(runner, task)["replayed"] and len(calls) == 3
    assert runner.inspect(task["task_id"])["events"] == journal and db.read_bytes() == before


@pytest.mark.parametrize("conclusion", sorted(github.CONCLUSIONS - {"success"}))
def test_completed_non_success_retains_verified_failed_report(runner, wire, conclusion):
    calls, replies = wire
    replies.extend([response(conclusion=conclusion)] * 3)
    task = prepare(runner)
    assert run(runner, task)["status"] == "FAILED"
    assert runner.verify(task["task_id"])["verification"]["independent_fetch"] == "MATCH"
    assert json.loads(artifact(runner, task).read_bytes())["result"]["conclusion"] == conclusion
    assert run(runner, task)["replayed"] and len(calls) == 3


@pytest.mark.parametrize("field,value", [
    ("repository", "https://github.com/owner/repo"), ("repository", "owner/repo?x=1"),
    ("repository", "owner/.."), ("repository", "owner/repo/x"), ("repository", "owner/repo%2fx"),
    ("repository", "o\n/r"), ("run_id", True), ("run_id", "123"), ("run_id", 0), ("run_id", 2**63),
    ("repository", "owner/sk-" + "x" * 25), ("repository", "sk-" + "x" * 25 + "/repo"),
    ("repository", "owner/AKIA" + "A" * 16),
    ("attempt", 0), ("attempt", True), ("attempt", 1001), ("head_sha", "a" * 39),
    ("head_sha", "main"), ("head_sha", []),
])
def test_scope_rejected_offline_before_any_task(runner, wire, field, value):
    scope = {**SCOPE, field: value}
    with pytest.raises(TaskError, match="INVALID_GITHUB_RUN_SCOPE"):
        runner.prepare_github("Lumen", **scope)
    assert wire[0] == [] and list(runner.brief.workspace.root.iterdir()) == []


def test_project_and_case_normalization(runner, wire):
    task = runner.prepare_github("lumen", "Owner/REPO", 123, 1, "A" * 40)
    assert task["plan"]["catalog"]["project"] == "Lumen" and task["plan"]["request"] == SCOPE
    with pytest.raises(TaskError, match="KNOWN_SERVICE_PROJECT_REQUIRED"):
        runner.prepare_github("Unknown", **SCOPE)
    assert wire[0] == []


def test_builtin_project_without_accepted_projects(env, tmp_path, wire):
    root, store, *_ = env
    runner = TaskRunner(store.db_path, root, tmp_path / "builtin-tasks")
    task = runner.prepare_github("UsageOS", **SCOPE)
    assert runner.inspect(task["task_id"])["plan"]["catalog"]["project"] == "UsageOS"
    assert run(runner, task)["status"] == "SUCCEEDED"


@pytest.mark.parametrize("changes", [
    {"id": 124}, {"id": True}, {"run_attempt": 2}, {"run_attempt": True}, {"head_sha": "b" * 40},
    {"repository": {"full_name": "other/repo", "private": False}},
    {"repository": {"full_name": "owner/repo", "private": True}}, {"repository": {}},
    {"workflow_id": 0}, {"workflow_id": True}, {"status": "in_progress"}, {"status": ["completed"]},
    {"conclusion": "unknown"}, {"conclusion": []}, {"conclusion": None},
])
def test_unusable_remote_result_fails_without_artifact(runner, wire, changes):
    wire[1].append(response(**changes))
    task = prepare(runner)
    assert run(runner, task)["status"] == "FAILED"
    assert not artifact(runner, task).exists() and len(wire[0]) == 1
    assert run(runner, task)["replayed"] and len(wire[0]) == 1


@pytest.mark.parametrize("raw", [b'[]', b'{"id":123,"id":123}', b'{} junk', b'{"id":NaN}', b'\xff', b'x' * 256001])
def test_invalid_or_oversized_json_no_report(runner, wire, raw):
    wire[1].append(raw)
    task = prepare(runner)
    assert run(runner, task)["status"] == "FAILED" and not artifact(runner, task).exists()


def test_header_and_environment_isolation_and_call_limit(wire, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "private-environment-token")
    monkeypatch.setenv("HTTPS_PROXY", "http://private-proxy.invalid")
    client = github.GitHubAttemptClient()
    client.fetch(SCOPE)
    client.fetch(SCOPE)
    with pytest.raises(TaskError, match="REQUEST_BUDGET"):
        client.fetch(SCOPE)
    for req, timeout in wire[0]:
        assert req.full_url == github.endpoint(SCOPE) and req.get_method() == "GET" and req.data is None
        headers = {k.lower(): v for k, v in req.header_items()}
        assert set(headers) == {"accept", "accept-encoding", "x-github-api-version", "user-agent"}
        assert headers["x-github-api-version"] == github.PROFILE["api_version"] and 0 < timeout <= 20
    assert not any(isinstance(h, __import__('urllib.request', fromlist=['ProxyHandler']).ProxyHandler) and h.proxies
                   for h in client.http.handlers)


def test_tls_ignores_environment_key_logging_and_certificate_overrides(tmp_path, monkeypatch):
    keylog = tmp_path / "must-not-exist.log"
    cert_file, cert_dir = tmp_path / "untrusted.pem", tmp_path / "untrusted-certs"
    cert_file.write_text("not a CA certificate")
    cert_dir.mkdir()
    monkeypatch.setenv("SSLKEYLOGFILE", str(keylog))
    monkeypatch.setenv("SSL_CERT_FILE", str(cert_file))
    monkeypatch.setenv("SSL_CERT_DIR", str(cert_dir))
    loaded = []
    original = ssl.SSLContext.load_verify_locations
    def load(self, cafile=None, capath=None, cadata=None):
        loaded.append((cafile, capath))
        return original(self, cafile=cafile, capath=capath, cadata=cadata)
    monkeypatch.setattr(ssl.SSLContext, "load_verify_locations", load)
    context = github._system_tls()
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
    assert context.keylog_filename is None and not keylog.exists()
    assert loaded and all(str(cert_file) != f and str(cert_dir) != d for f, d in loaded)


def test_missing_system_tls_roots_fails_closed(monkeypatch):
    monkeypatch.setattr(ssl, "get_default_verify_paths", lambda: SimpleNamespace(openssl_cafile=None, openssl_capath=None))
    with pytest.raises(TaskError, match="SYSTEM_CA_STORE_UNAVAILABLE"):
        github.GitHubAttemptClient()


def test_plan_budget_failure_creates_no_task_directory(runner, wire, monkeypatch):
    monkeypatch.setattr(service_tasks, "MAX_PLAN_BYTES", 1)
    with pytest.raises(TaskError, match="TASK_PLAN_BYTE_BUDGET_EXCEEDED"):
        prepare(runner)
    assert list(runner.brief.workspace.root.iterdir()) == [] and wire[0] == []


def test_library_results_redact_untrusted_detail(runner):
    result = runner.github._result("task-" + "1" * 32, "a" * 64, [{"state": "FAILED"}],
                                  receipt={"detail": "sk-" + "x" * 25})
    assert result["receipt"]["detail"].startswith("[REDACTED:")


@pytest.mark.parametrize("status", [301, 403, 404, 429, 500])
def test_http_failures_withheld_no_retry(runner, wire, status):
    wire[1].append(urllib.error.HTTPError(github.endpoint(SCOPE), status, "private server prose", {}, io.BytesIO(b'secret')))
    task = prepare(runner)
    result = run(runner, task)
    assert result["status"] == "FAILED" and len(wire[0]) == 1
    assert result["receipt"]["code"] == f"GITHUB_HTTP_{status}_NO_RETRY"


def test_redirect_handler_refuses_even_before_following():
    with pytest.raises(TaskError, match="REDIRECT_REFUSED"):
        github._NoRedirect().redirect_request(None, None, 302, "redirect", {}, "http://127.0.0.1")


@pytest.mark.parametrize("change", ["url", "status", "content_type", "encoding"])
def test_unexpected_http_response(runner, wire, change):
    reply = Response(encoded(response()))
    if change == "url":
        reply.geturl = lambda: "https://attacker.invalid/"
    elif change == "status":
        reply.status = 201
    elif change == "content_type":
        reply.headers = {"Content-Type": "text/html"}
    else:
        reply.headers = {"Content-Type": "application/json", "Content-Encoding": "gzip"}
    wire[1].append(reply)
    assert run(runner, prepare(runner))["status"] == "FAILED"


@pytest.mark.parametrize("when", ["before_open", "during_read"])
def test_deadline_budget(wire, monkeypatch, when):
    clock = [0.0]
    monkeypatch.setattr(github.time, "monotonic", lambda: clock[0])
    client = github.GitHubAttemptClient()
    if when == "before_open":
        clock[0] = 21
    else:
        class SlowResponse(Response):
            def read1(self, n):
                clock[0] = 21
                return super().read1(n)
        wire[1].append(SlowResponse(encoded(response())))
    with pytest.raises(TaskError, match="DEADLINE"):
        client.fetch(SCOPE)
    assert len(wire[0]) == (0 if when == "before_open" else 1)


def test_ambiguous_transport_failure_never_retries(runner, wire):
    wire[1].append(TimeoutError("sensitive detail"))
    result = run(runner, prepare(runner))
    assert result["receipt"]["code"] == "GITHUB_UNAVAILABLE_NO_RETRY" and len(wire[0]) == 1


def test_remote_change_after_write_retains_owned_report_for_recovery(runner, wire):
    wire[1].extend([response(), response(conclusion="failure")])
    task = prepare(runner)
    assert run(runner, task)["status"] == "RECOVERY_REQUIRED" and artifact(runner, task).exists()
    assert len(wire[0]) == 2
    assert run(runner, task)["status"] == "RECOVERY_REQUIRED" and len(wire[0]) == 2
    assert runner.recover(task["task_id"], task["plan_hash"])["status"] == "ROLLED_BACK"
    assert not artifact(runner, task).exists() and len(wire[0]) == 2


def test_verify_remote_change_is_readonly_and_success_replay_is_historical(runner, wire):
    task = prepare(runner)
    assert run(runner, task)["status"] == "SUCCEEDED"
    journal = runner.inspect(task["task_id"])["events"]
    wire[1].append(response(conclusion="failure"))
    with pytest.raises(TaskError, match="REMOTE_GITHUB_RESULT_CHANGED"):
        runner.verify(task["task_id"])
    assert runner.inspect(task["task_id"])["events"] == journal
    assert run(runner, task)["replayed"] and len(wire[0]) == 3


def test_catalog_change_before_network_and_during_fetch(runner, env, wire, monkeypatch):
    task = prepare(runner)
    accept(env[2], manifest("Other"))
    assert run(runner, task)["receipt"]["code"] == "STALE_SERVICE_CATALOG" and wire[0] == []
    task = prepare(runner)
    original = github.GitHubAttemptClient.fetch
    def changed(self, scope):
        result = original(self, scope)
        if len(wire[0]) == 1:
            accept(env[2], manifest("Third"))
        return result
    monkeypatch.setattr(github.GitHubAttemptClient, "fetch", changed)
    assert run(runner, task)["status"] == "RECOVERY_REQUIRED"


@pytest.mark.parametrize("edit", ["profile", "tools", "filename", "scope", "extra", "schema", "catalog"])
def test_rehashed_unsupported_plans_fail_before_network(runner, wire, edit):
    task = prepare(runner)
    folder = artifact(runner, task).parent
    record = json.loads((folder / "plan.json").read_bytes())
    plan = record["plan"]
    if edit == "profile": plan["profile"]["credentials"] = True
    elif edit == "tools": plan["tools"][0]["max_calls_per_run"] = 10
    elif edit == "filename": plan["artifact"]["filename"] = "../output"
    elif edit == "scope": plan["request"]["repository"] = "evil.invalid/path/escape"
    elif edit == "extra": plan["extra"] = "action"
    elif edit == "schema": plan["schema"] = []
    else: plan["catalog"]["catalog_hash"] = []
    record["plan_hash"] = sha256(encoded(plan))
    (folder / "plan.json").write_bytes(encoded(record))
    with pytest.raises(TaskError): runner.run(task["task_id"], record["plan_hash"])
    assert wire[0] == []


def test_expected_hash_and_busy_workspace_fail_before_network(runner, wire):
    task = prepare(runner)
    for value in [None, "invalid", "f" * 64]:
        with pytest.raises(TaskError): runner.run(task["task_id"], value)
    with runner.brief.workspace.task(task["task_id"]):
        with pytest.raises(TaskError, match="TASK_BUSY"): run(runner, task)
    assert wire[0] == []


@pytest.mark.parametrize("point", ["STARTED", "CREATED", "SUCCEEDED"])
def test_interrupted_run_never_repeats_network_and_owned_recovery(runner, wire, monkeypatch, point):
    task = prepare(runner)
    original = service_tasks._record_service
    def interrupt(handle, events, digest, state, **detail):
        if state == point: raise KeyboardInterrupt()
        return original(handle, events, digest, state, **detail)
    monkeypatch.setattr(service_tasks, "_record_service", interrupt)
    with pytest.raises(KeyboardInterrupt): run(runner, task)
    monkeypatch.setattr(service_tasks, "_record_service", original)
    calls = len(wire[0])
    if point == "STARTED":
        # No STARTED event was recorded and no network request occurred.
        assert calls == 0 and run(runner, task)["status"] == "SUCCEEDED"
        return
    assert run(runner, task)["status"] == "RECOVERY_REQUIRED" and len(wire[0]) == calls
    if point == "CREATED":
        with pytest.raises(TaskError, match="OWNERSHIP_UNCONFIRMED"):
            runner.recover(task["task_id"], task["plan_hash"])
    else:
        assert runner.recover(task["task_id"], task["plan_hash"])["status"] == "ROLLED_BACK"


@pytest.mark.parametrize("change", ["edited", "replaced", "symlink"])
def test_changed_completed_output_is_preserved(runner, wire, tmp_path, change):
    task = prepare(runner)
    assert run(runner, task)["status"] == "SUCCEEDED"
    path = artifact(runner, task)
    if change == "edited": path.write_text("external bytes")
    elif change == "replaced":
        body = path.read_bytes()
        replacement = path.with_name("replacement")
        replacement.write_bytes(body)
        replacement.chmod(0o600)
        replacement.replace(path)
    else:
        outside = tmp_path / "outside"
        outside.write_text("preserve")
        path.unlink()
        path.symlink_to(outside)
    assert run(runner, task)["status"] == "RECOVERY_REQUIRED"
    with pytest.raises((TaskError, OSError)): runner.recover(task["task_id"], task["plan_hash"])
    assert path.exists() and len(wire[0]) == 2


def test_existing_file_collision_and_failed_run_replay_preserved(runner, wire):
    task = prepare(runner)
    path = artifact(runner, task)
    path.write_text("external")
    path.chmod(0o600)
    assert run(runner, task)["status"] == "RECOVERY_REQUIRED" and path.read_text() == "external"
    with pytest.raises(TaskError, match="OWNERSHIP_UNCONFIRMED"):
        runner.recover(task["task_id"], task["plan_hash"])
    assert len(wire[0]) == 1


def test_cli_complete_flow_and_failure_exit(runner, wire, capsys):
    args = ["--db-path", str(runner.brief.context.view.db_path), "--vault-root", str(runner.brief.context.root),
            "--task-dir", str(runner.brief.workspace.root)]
    assert task_cli.main(args + ["prepare-github", "Lumen", "--repository", "owner/repo", "--run-id", "123",
                                "--attempt", "1", "--head-sha", "a" * 40]) == 0
    task = json.loads(capsys.readouterr().out)
    for command in ("show", "run", "verify", "run"):
        tail = ["--expected-plan", task["plan_hash"]] if command == "run" else []
        assert task_cli.main(args + [command, task["task_id"], *tail]) == 0
        assert json.loads(capsys.readouterr().out)["remote_writes"] == 0
    task = prepare(runner)
    wire[1].extend([response(conclusion="failure")] * 2)
    assert task_cli.main(args + ["run", task["task_id"], "--expected-plan", task["plan_hash"]]) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "FAILED"
