"""Exercise installed task CLI outside the checkout; no model or live state."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from freya.projects import ProjectService
from freya.state_store import FreyaStateStore


def validate(base):
    root = base / "vault"
    repository = root / "Projects/Lumen"
    repository.mkdir(parents=True)
    valid = repository / "config.json"
    invalid = repository / "invalid.json"
    valid.write_text('{"enabled":true}')
    invalid.write_text('{"unfinished":}')
    db = base / "state.sqlite3"
    store = FreyaStateStore(db)
    projects = ProjectService(store, root)
    packet = projects.prepare({"name": "Lumen", "canonical_path": "Notion/Lumen/Lumen.md", "aliases": [],
        "sources": [{"kind": "repository", "path": "Projects/Lumen", "scope": "tree"}]})
    projects.decide(packet["request_id"], "ACCEPT", reviewer="fixture", reason="Synthetic repository")
    store._conn.close()
    command = [sys.executable, "-I", "-m", "freya.task_cli", "--db-path", str(db), "--vault-root", str(root),
               "--task-dir", str(base / "tasks")]

    def fingerprint():
        return {str(p.relative_to(base)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in (valid, invalid, db)}

    def invoke(*args, expected_code=0):
        result = subprocess.run(command + list(args), cwd="/", capture_output=True, timeout=15)
        if result.returncode != expected_code:
            raise AssertionError("installed CLI exit mismatch: " + result.stdout.decode(errors="replace"))
        return json.loads(result.stdout)

    before = fingerprint()
    results = []
    for path, status, code in ((valid, "SUCCEEDED", 0), (invalid, "FAILED", 2)):
        task = invoke("prepare-check", "Lumen", "--file", str(path.relative_to(root)))
        task_id, digest = task["task_id"], task["plan_hash"]
        assert invoke("show", task_id)["status"] == "PREPARED"
        result = invoke("run", task_id, "--expected-plan", digest, expected_code=code)
        assert result["status"] == status and result["canonical_operations"] == 0
        verification = invoke("verify", task_id, expected_code=code)
        assert verification["verification"]["independent_result"] == "MATCH"
        replay = invoke("run", task_id, "--expected-plan", digest, expected_code=code)
        assert replay["replayed"] and replay["status"] == status
        results.append({"status": status, "replayed": True, "verification": verification["verification"]})
    assert before == fingerprint() and not (root / "Notion").exists()
    return {"schema": "freya.installed-json-check-validation.v1", "python": sys.version,
            "checks": results, "source_and_database_unchanged": True,
            "canonical_operations": 0, "model_calls": 0, "production_operations": 0}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="freya-installed-check-") as folder:
        report = validate(Path(folder))
    if args.output:
        args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
