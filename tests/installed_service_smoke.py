"""Installed public-service CLI flow with synthetic HTTPS; no external request."""
import argparse
from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import sys
import subprocess
import tempfile
import urllib.error
from unittest.mock import patch

from freya import github_check, task_cli
from freya.projects import ProjectService
from freya.state_store import FreyaStateStore
from freya.task_runner import TaskRunner


def validate(base):
    root = base / "vault"
    root.mkdir()
    db = base / "state.sqlite3"
    store = FreyaStateStore(db)
    projects = ProjectService(store, root)
    request = projects.prepare({"name": "Lumen", "canonical_path": "Notion/Lumen/Lumen.md", "aliases": [],
                                "sources": [{"kind": "repository", "path": "Projects/Lumen", "scope": "tree"}]})
    projects.decide(request["request_id"], "ACCEPT", reviewer="fixture", reason="Isolated service task")
    store._conn.close()
    fingerprint = hashlib.sha256(db.read_bytes()).hexdigest()
    scope = {"repository": "owner/repo", "run_id": 123, "attempt": 1, "head_sha": "a" * 40}
    calls, results, sequences = [], [], []
    conclusion = ["success"]
    failures = []

    class Response(io.BytesIO):
        status = 200
        headers = {"Content-Type": "application/json"}

        def geturl(self):
            return github_check.endpoint(scope)

    def open_http(opener, req, timeout):
        assert req.full_url == github_check.endpoint(scope) and req.get_method() == "GET" and req.data is None
        assert not any(k.lower() in {"authorization", "cookie", "proxy-authorization"} for k, v in req.header_items())
        calls.append(req.full_url)
        if failures:
            raise urllib.error.HTTPError(req.full_url, failures.pop(0), 'synthetic failure', {}, io.BytesIO())
        return Response(json.dumps({"id": 123, "run_attempt": 1, "head_sha": scope["head_sha"], "workflow_id": 456,
            "repository": {"full_name": "owner/repo", "private": False}, "status": "completed", "conclusion": conclusion[0]}).encode())

    args = ["--db-path", str(db), "--vault-root", str(root), "--task-dir", str(base / "tasks")]

    def invoke(*tail, expected=0):
        out = io.StringIO()
        with redirect_stdout(out):
            code = task_cli.main(args + list(tail))
        result = json.loads(out.getvalue())
        assert code == expected, result
        return result

    with patch("urllib.request.OpenerDirector.open", open_http):
        for selected, outcome, status, code in [(False, "success", "SUCCEEDED", 0), (False, "failure", "FAILED", 2),
                                                (True, "success", "SUCCEEDED", 0), (True, "failure", "FAILED", 2)]:
            conclusion[0] = outcome
            prior = len(calls)
            start = (["prepare-goal", "Lumen", "Check a pinned workflow.", "--allow", "github-check", "--ask"] if selected
                     else ["prepare-github", "Lumen"])
            task = invoke(*start, "--repository", "owner/repo", "--run-id", "123", "--attempt", "1", "--head-sha", scope["head_sha"])
            task_id, digest = task["task_id"], task["plan_hash"]
            plan = invoke("show", task_id)["plan"]
            assert plan["schema"] == ("freya.github-check-task.v2" if selected else "freya.github-check-task.v1")
            if selected:
                assert plan["selection"]["schema"] == "freya.task-selection.v2" and not task["model_called"]
            assert len(calls) == prior
            assert invoke("run", task_id, "--expected-plan", digest, expected=code)["status"] == status
            assert len(calls) == prior + 2
            verification = invoke("verify", task_id, expected=code)["verification"]
            assert verification["read_back"] == "MATCH" and verification["independent_fetch"] == "MATCH"
            assert invoke("run", task_id, "--expected-plan", digest, expected=code)["replayed"]
            assert len(calls) == prior + 3
            results.append({"status": status, "selected": selected, "replayed_without_network": True, "verification": verification})
        for outcome in ("success", "failure"):
            conclusion[0] = outcome
            prior = len(calls)
            children = [invoke("prepare-goal", "Lumen", "Check the pinned public run.", "--allow", "github-check",
                "--repository", "owner/repo", "--run-id", "123", "--attempt", "1", "--head-sha", scope["head_sha"]) for _ in range(2)]
            steps = [value for t in children for value in ("--step", t["task_id"], t["plan_hash"])]
            parent = invoke("prepare-sequence", "Lumen", "Run the two fixed service checks in order.", *steps)
            task_id, digest = parent["task_id"], parent["plan_hash"]
            assert invoke("show", task_id)["status"] == "PREPARED" and len(calls) == prior
            status, code = ("SUCCEEDED", 0) if outcome == "success" else ("FAILED", 2)
            assert invoke("run", task_id, "--expected-plan", digest, expected=code)["status"] == status
            if outcome == "success":
                assert len(calls) == prior + 4 and len(invoke("verify", task_id)["verification"]) == 2
                assert len(calls) == prior + 6
            else:
                assert len(calls) == prior + 2 and invoke("show", children[1]["task_id"])["status"] == "PREPARED"
            requests = len(calls)
            assert invoke("run", task_id, "--expected-plan", digest, expected=code)["replayed"] and len(calls) == requests
            sequences.append({"status": status, "replayed_without_network": True, "steps": 2, "requests": requests-prior})
        # Preparation/inspection use fresh installed processes with no transport
        # patch: they must remain offline. Action calls use synthetic HTTPS only.
        def fresh(*tail):
            process = subprocess.run([sys.executable, '-I', '-m', 'freya.task_cli', *args, *tail],
                                     capture_output=True, timeout=15, check=True, cwd='/')
            return json.loads(process.stdout)
        conclusion[0] = 'success'
        source = invoke('prepare-goal', 'Lumen', 'Check the original pinned attempt.', '--allow', 'github-check',
                        '--repository', 'owner/repo', '--run-id', '123', '--attempt', '1', '--head-sha', scope['head_sha'])
        failures.append(429)
        assert invoke('run', source['task_id'], '--expected-plan', source['plan_hash'], expected=2)['status'] == 'FAILED'
        saved = {}
        inspector = TaskRunner(db, root, base / 'tasks', create_workspace=False)
        for attempt in (1, 2):
            view = fresh('show', source['task_id'])
            for name in ('plan.json', 'events.jsonl'):
                saved[(source['task_id'], name)] = (base / 'tasks' / source['task_id'] / name).read_bytes()
            retry_args = ['prepare-retry', source['task_id'], '--expected-plan', source['plan_hash'], '--expected-journal', view['journal_hash']]
            with inspector.brief.workspace.task(source['task_id']):
                busy = subprocess.run([sys.executable, '-I', '-m', 'freya.task_cli', *args, *retry_args],
                                      capture_output=True, timeout=15, cwd='/')
                assert busy.returncode == 2 and json.loads(busy.stdout)['error'] == 'TASK_BUSY'
            requests = len(calls)
            retry = fresh(*retry_args)
            assert fresh(*retry_args)['task_id'] == retry['task_id'] and len(calls) == requests
            assert len(retry['plan']['retry']['sources']) == attempt
            assert retry['plan']['retry']['goal'] == 'Check the original pinned attempt.'
            assert fresh('show', source['task_id'])['retry_successor']['task_id'] == retry['task_id']
            saved[(source['task_id'], 'retry.json')] = (base / 'tasks' / source['task_id'] / 'retry.json').read_bytes()
            if attempt == 1:
                failures.append(503)
            result = invoke('run', retry['task_id'], '--expected-plan', retry['plan_hash'], expected=2 if attempt == 1 else 0)
            assert result['status'] == ('FAILED' if attempt == 1 else 'SUCCEEDED')
            source = retry
        assert invoke('verify', source['task_id'])['verification']['independent_fetch'] == 'MATCH'
        requests = len(calls)
        assert invoke('run', source['task_id'], '--expected-plan', source['plan_hash'])['replayed'] and len(calls) == requests
        assert all((base / 'tasks' / task_id / name).read_bytes() == data for (task_id, name), data in saved.items())
    assert hashlib.sha256(db.read_bytes()).hexdigest() == fingerprint and list(root.iterdir()) == []
    return {"schema": "freya.installed-service-sequence-validation.v1", "python": sys.version, "results": results, "sequences": sequences,
            "synthetic_http_requests": len(calls), "external_requests": 0, "remote_writes": 0,
            "explicit_retries": "PASS_TWO_RETRIES_SINGLE_SUCCESSORS", "fresh_process_offline_previews": True,
            "cross_process_source_lease_enforced": True,
            "retry_ancestor_records_unchanged": True, "original_retry_goal_preserved": True,
            "database_and_sources_unchanged": True, "canonical_operations": 0, "production_operations": 0}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="freya-installed-service-") as folder:
        report = validate(Path(folder))
    if args.output:
        args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
