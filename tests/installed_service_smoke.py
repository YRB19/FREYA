"""Installed public-service CLI flow with synthetic HTTPS; no external request."""
import argparse
from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

from freya import github_check, task_cli
from freya.projects import ProjectService
from freya.state_store import FreyaStateStore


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

    class Response(io.BytesIO):
        status = 200
        headers = {"Content-Type": "application/json"}

        def geturl(self):
            return github_check.endpoint(scope)

    def open_http(opener, req, timeout):
        assert req.full_url == github_check.endpoint(scope) and req.get_method() == "GET" and req.data is None
        assert not any(k.lower() in {"authorization", "cookie", "proxy-authorization"} for k, v in req.header_items())
        calls.append(req.full_url)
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
    assert hashlib.sha256(db.read_bytes()).hexdigest() == fingerprint and list(root.iterdir()) == []
    return {"schema": "freya.installed-service-sequence-validation.v1", "python": sys.version, "results": results, "sequences": sequences,
            "synthetic_http_requests": len(calls), "external_requests": 0, "remote_writes": 0,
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
