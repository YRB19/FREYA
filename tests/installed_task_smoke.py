"""Exercise installed task CLI outside the checkout; no model or live state."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from freya.projects import ProjectService
from freya.state_store import FreyaStateStore, hash_file
from freya import pipeline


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
    chat = repository / "design.freya-chat.json"
    chat.write_text(json.dumps({"schema": "freya.conversation.v1", "id": "lumen-design", "title": "Database",
        "messages": [{"id": "user1", "role": "user", "speaker": "Fixture", "intent": "decision",
            "timestamp": "2026-12-02T09:00:00+05:30", "blocks": [{"type": "text", "text": "Use PostgreSQL for Lumen."}]}]}))
    pipeline.CANONICAL_READER = lambda path: "# Lumen\n## Decisions\nPrior.\n## History\nPast.\n"
    rel = str(chat.relative_to(root))
    store.touch_seen(rel, hash_file(chat))
    pipeline.handle_file(chat, rel, "changed", store)
    store._conn.close()
    command = [sys.executable, "-I", "-m", "freya.task_cli", "--db-path", str(db), "--vault-root", str(root),
               "--task-dir", str(base / "tasks")]

    def fingerprint():
        return {str(p.relative_to(base)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in (valid, invalid, chat, db)}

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
    scope = ["--allow", "brief", "--query", "PostgreSQL", "--allow", "json-check", "--file", str(valid.relative_to(root))]
    pending = invoke("prepare-goal", "Lumen", "Choose a fixed project task.", *scope, expected_code=2)
    assert pending["status"] == "SELECTION_REQUIRED" and not pending["model_called"]
    selections = []
    for tool in ("brief", "json-check"):
        task = invoke("prepare-goal", "Lumen", "Use the explicitly selected project capability.", *scope, "--select", tool)
        task_id, digest = task["task_id"], task["plan_hash"]
        assert task["selection"]["method"] == "operator" and not task["model_called"]
        plan = invoke("show", task_id)["plan"]
        assert plan["schema"].endswith(".v2") and plan["selection"]["response"]["tool"] == tool
        assert invoke("run", task_id, "--expected-plan", digest)["status"] == "SUCCEEDED"
        assert invoke("verify", task_id)["status"] == "SUCCEEDED"
        assert invoke("run", task_id, "--expected-plan", digest)["replayed"]
        selections.append({"tool": tool, "status": "SUCCEEDED", "replayed": True, "model_called": False})
    service_scope = [*scope, "--allow", "github-check", "--repository", "owner/repo", "--run-id", "123",
                     "--attempt", "1", "--head-sha", "a" * 40]
    pending = invoke("prepare-goal", "Lumen", "Choose within the full scope.", *service_scope, expected_code=2)
    assert pending["status"] == "SELECTION_REQUIRED" and len(pending["candidates"]) == 3
    for tool in ("brief", "json-check"):
        task = invoke("prepare-goal", "Lumen", "Use the explicitly selected capability.", *service_scope, "--select", tool)
        task_id, digest = task["task_id"], task["plan_hash"]
        assert task["selection"]["schema"] == "freya.task-selection.v2"
        plan = invoke("show", task_id)["plan"]
        assert plan["schema"].endswith(".v3") and not task["model_called"]
        assert invoke("run", task_id, "--expected-plan", digest)["status"] == "SUCCEEDED"
        assert invoke("verify", task_id)["status"] == "SUCCEEDED"
        assert invoke("run", task_id, "--expected-plan", digest)["replayed"]
        selections.append({"tool": tool, "receipt_schema": "freya.task-selection.v2", "status": "SUCCEEDED",
                           "replayed": True, "model_called": False})
    sequences = []
    for failing in (False, True):
        first = invoke("prepare-check", "Lumen", "--file", str((invalid if failing else valid).relative_to(root)))
        brief = invoke("prepare", "Lumen", "Quote the recorded database choice.", "--query", "PostgreSQL")
        last = invoke("prepare-check", "Lumen", "--file", str(valid.relative_to(root)))
        children = [first, brief, last]
        steps = [value for t in children for value in ("--step", t["task_id"], t["plan_hash"])]
        parent = invoke("prepare-sequence", "Lumen", "Check configuration, quote the choice and check again.", *steps)
        task_id, digest = parent["task_id"], parent["plan_hash"]
        assert invoke("show", task_id)["plan"]["schema"] == "freya.sequence-task.v1"
        assert all(invoke("show", t["task_id"])["status"] == "PREPARED" for t in children)
        status, code = ("FAILED", 2) if failing else ("SUCCEEDED", 0)
        assert invoke("run", task_id, "--expected-plan", digest, expected_code=code)["status"] == status
        if failing:
            assert all(invoke("show", t["task_id"])["status"] == "PREPARED" for t in children[1:])
        else:
            assert len(invoke("verify", task_id)["verification"]) == 3
        assert invoke("run", task_id, "--expected-plan", digest, expected_code=code)["replayed"]
        sequences.append({"status": status, "steps": 3, "replayed": True, "later_children_untouched_on_failure": failing})
    children = [invoke("prepare-check", "Lumen", "--file", str(valid.relative_to(root))) for _ in range(2)]
    steps = [value for t in children for value in ("--step", t["task_id"], t["plan_hash"])]
    parent = invoke("prepare-sequence", "Lumen", "Check both configurations.", *steps, "--cancellable")
    task_id, digest = parent["task_id"], parent["plan_hash"]
    assert invoke("show", task_id)["plan"]["schema"] == "freya.sequence-task.v3"
    assert invoke("cancel", task_id, "--expected-plan", digest)["status"] == "CANCEL_REQUESTED"
    assert invoke("cancel", task_id, "--expected-plan", digest)["replayed"]
    assert invoke("run", task_id, "--expected-plan", digest, expected_code=2)["status"] == "CANCELLED"
    assert invoke("run", task_id, "--expected-plan", digest, expected_code=2)["replayed"]
    assert all(invoke("show", t["task_id"])["status"] == "PREPARED" for t in children)
    source_snapshot = invoke("show", task_id)
    continuation = invoke("prepare-continuation", task_id, "--expected-plan", digest,
                          "--expected-journal", source_snapshot["journal_hash"])
    assert continuation["plan"]["schema"] == "freya.sequence-task.v5"
    assert invoke("run", continuation["task_id"], "--expected-plan", continuation["plan_hash"])["status"] == "SUCCEEDED"
    assert len(invoke("verify", continuation["task_id"])["verification"]) == 2
    assert invoke("run", continuation["task_id"], "--expected-plan", continuation["plan_hash"])["replayed"]
    assert invoke("show", task_id)["events"] == source_snapshot["events"]
    # Fresh CLI processes inspect and continue a v5 source through bounded v6
    # lineage. Cancellation remains scoped to each immutable parent.
    children = [invoke("prepare-check", "Lumen", "--file", str(valid.relative_to(root))) for _ in range(2)]
    steps = [value for t in children for value in ("--step", t["task_id"], t["plan_hash"])]
    source = invoke("prepare-sequence", "Lumen", "Check both configurations again.", *steps, "--cancellable")
    ancestors = []
    for schema in ("freya.sequence-task.v5", "freya.sequence-task.v6", "freya.sequence-task.v6"):
        invoke("cancel", source["task_id"], "--expected-plan", source["plan_hash"])
        assert invoke("run", source["task_id"], "--expected-plan", source["plan_hash"], expected_code=2)["status"] == "CANCELLED"
        snapshot = invoke("show", source["task_id"])
        inspection = invoke("reconcile", source["task_id"])
        assert inspection["next_step"] == "CONTINUATION_PREVIEW_AVAILABLE"
        assert inspection["authority"] == "INSPECTION_ONLY" and inspection["source_freshness"] == "NOT_CHECKED"
        ancestors.append(snapshot)
        source = invoke("prepare-continuation", source["task_id"], "--expected-plan", source["plan_hash"],
                        "--expected-journal", snapshot["journal_hash"], *(["--repeatable"] if schema.endswith("v6") else []))
        assert source["plan"]["schema"] == schema
    assert len(source["plan"]["continuation"]["sources"]) == 3
    assert invoke("run", source["task_id"], "--expected-plan", source["plan_hash"])["status"] == "SUCCEEDED"
    assert len(invoke("verify", source["task_id"])["verification"]) == 2
    assert invoke("run", source["task_id"], "--expected-plan", source["plan_hash"])["replayed"]
    assert invoke("reconcile", source["task_id"])["next_step"] == "HISTORICAL_SUCCESS_NOT_REVERIFIED"
    assert all(invoke("show", a["task_id"])["events"] == a["events"] for a in ancestors)
    # Failed diagnostics are historical evidence: fix a separate fixture input,
    # then explicitly bind a fresh local child without rewriting old records.
    repair = repository / "repair.json"
    repair.write_text('{"unfinished":}')
    children = [invoke("prepare-check", "Lumen", "--file", str(p.relative_to(root)))
                for p in (valid, repair, valid)]
    steps = [value for t in children for value in ("--step", t["task_id"], t["plan_hash"])]
    source = invoke("prepare-sequence", "Lumen", "Complete the fixed local checks.", *steps, "--cancellable")
    assert invoke("run", source["task_id"], "--expected-plan", source["plan_hash"], expected_code=2)["status"] == "FAILED"
    def history(task):
        directory = base / "tasks" / task["task_id"]
        return {p.name: p.read_bytes() for p in directory.iterdir()
                if p.name in ("plan.json", "events.jsonl", "cancel.json", "check.json")}
    histories = [history(t) for t in (source, *children[:2])]
    repair.write_text('{"repaired":true}')
    fixed_hash = hash_file(repair)
    candidate = invoke("prepare-check", "Lumen", "--file", str(repair.relative_to(root)))
    snapshot = invoke("show", source["task_id"])
    args = ("prepare-replacement", source["task_id"], "--expected-plan", source["plan_hash"],
            "--expected-journal", snapshot["journal_hash"], "--replacement", candidate["task_id"], candidate["plan_hash"])
    from freya.task_runner import TaskRunner
    local = TaskRunner(db, root, base / "tasks", create_workspace=False)
    with local.brief.workspace.task(source["task_id"]):
        assert invoke(*args, expected_code=2)["error"] == "TASK_BUSY"
    replacement = invoke(*args)
    assert replacement["plan"]["schema"] == "freya.sequence-task.v7"
    assert len(replacement["plan"]["replacement"]["prefix"]) == 1
    assert invoke(*args)["task_id"] == replacement["task_id"]
    assert invoke("show", source["task_id"])["replacement_successor"]["task_id"] == replacement["task_id"]
    assert invoke("run", replacement["task_id"], "--expected-plan", replacement["plan_hash"])["status"] == "SUCCEEDED"
    assert len(invoke("verify", replacement["task_id"])["verification"]) == 3
    assert invoke("run", replacement["task_id"], "--expected-plan", replacement["plan_hash"])["replayed"]
    assert invoke(*args, expected_code=2)["status"] == "SUCCEEDED"
    assert histories == [history(t) for t in (source, *children[:2])]
    assert hash_file(repair) == fixed_hash
    # Two explicit replacement hops retain both failed diagnostics. The first
    # candidate deliberately observes the same invalid fixture; no auto-fix runs.
    multi = repository / "multi.json"
    multi.write_text('{"unfinished":}')
    children = [invoke("prepare-check", "Lumen", "--file", str(p.relative_to(root)))
                for p in (valid, multi, valid)]
    steps = [value for t in children for value in ("--step", t["task_id"], t["plan_hash"])]
    ancestor = invoke("prepare-sequence", "Lumen", "Complete two inspected replacement hops.", *steps)
    assert invoke("run", ancestor["task_id"], "--expected-plan", ancestor["plan_hash"], expected_code=2)["status"] == "FAILED"
    old = invoke("prepare-check", "Lumen", "--file", str(multi.relative_to(root)))
    snapshot = invoke("show", ancestor["task_id"])
    first = invoke("prepare-replacement", ancestor["task_id"], "--expected-plan", ancestor["plan_hash"],
        "--expected-journal", snapshot["journal_hash"], "--replacement", old["task_id"], old["plan_hash"], "--repeatable")
    assert first["plan"]["schema"] == "freya.sequence-task.v8"
    assert invoke("run", first["task_id"], "--expected-plan", first["plan_hash"], expected_code=2)["status"] == "FAILED"
    histories = [history(t) for t in (ancestor, first, old, *children[:2])]
    multi.write_text('{"repaired":true}')
    multi_hash = hash_file(multi)
    candidate = invoke("prepare-check", "Lumen", "--file", str(multi.relative_to(root)))
    snapshot = invoke("show", first["task_id"])
    args = ("prepare-replacement", first["task_id"], "--expected-plan", first["plan_hash"],
        "--expected-journal", snapshot["journal_hash"], "--replacement", candidate["task_id"], candidate["plan_hash"], "--repeatable")
    with local.brief.workspace.task(ancestor["task_id"]):
        assert invoke(*args, expected_code=2)["error"] == "TASK_BUSY"
    final = invoke(*args)
    assert len(final["plan"]["replacement"]["sources"]) == 2
    assert invoke(*args)["task_id"] == final["task_id"]
    # Cancel the final replacement and explicitly continue it twice in fresh
    # processes. The failed attempts and original successor claims stay pinned.
    invoke("cancel", final["task_id"], "--expected-plan", final["plan_hash"])
    assert invoke("run", final["task_id"], "--expected-plan", final["plan_hash"], expected_code=2)["status"] == "CANCELLED"
    assert invoke("reconcile", final["task_id"])["replacement_continuation"] == "PREVIEW_AVAILABLE_NOT_VERIFIED"
    def continuation_args(task):
        snapshot = invoke("show", task["task_id"])
        return ("prepare-continuation", task["task_id"], "--expected-plan", task["plan_hash"],
            "--expected-journal", snapshot["journal_hash"], "--replacement-aware")
    args = continuation_args(final)
    with local.brief.workspace.task(ancestor["task_id"]):
        assert invoke(*args, expected_code=2)["error"] == "TASK_BUSY"
    continued = invoke(*args)
    assert continued["plan"]["schema"] == "freya.sequence-task.v9"
    assert invoke(*args)["task_id"] == continued["task_id"]
    assert invoke("show", final["task_id"])["continuation_successor"]["task_id"] == continued["task_id"]
    invoke("cancel", continued["task_id"], "--expected-plan", continued["plan_hash"])
    assert invoke("run", continued["task_id"], "--expected-plan", continued["plan_hash"], expected_code=2)["status"] == "CANCELLED"
    second = invoke(*continuation_args(continued))
    assert len(second["plan"]["continuation"]["sources"]) == 2
    assert invoke("reconcile", continued["task_id"])["next_step"] == "REPLACEMENT_CONTINUATION_PREVIEW_AVAILABLE"
    sealed = [history(t) for t in (ancestor, first, old, final, continued, *children[:2])]
    claim_paths = [base / "tasks" / t["task_id"] / name for t, name in
        ((ancestor, "replacement.json"), (first, "replacement.json"), (final, "continuation.json"), (continued, "continuation.json"))]
    claims = [p.read_bytes() for p in claim_paths]
    assert invoke("run", second["task_id"], "--expected-plan", second["plan_hash"])["status"] == "SUCCEEDED"
    assert len(invoke("verify", second["task_id"])["verification"]) == 3
    assert invoke("run", second["task_id"], "--expected-plan", second["plan_hash"])["replayed"]
    assert invoke(*continuation_args(continued), expected_code=2)["status"] == "SUCCEEDED"
    assert sealed == [history(t) for t in (ancestor, first, old, final, continued, *children[:2])]
    assert claims == [p.read_bytes() for p in claim_paths]
    assert histories == [history(t) for t in (ancestor, first, old, *children[:2])]
    assert hash_file(multi) == multi_hash
    # One prior replacement, a failed v9 and one remaining v10 replacement.
    continued_file = repository / "continued.json"
    continued_file.write_text('{"unfinished":}')
    children = [invoke("prepare-check", "Lumen", "--file", str(p.relative_to(root)))
                for p in (valid, continued_file, valid)]
    steps = [v for t in children for v in ("--step", t["task_id"], t["plan_hash"])]
    original = invoke("prepare-sequence", "Lumen", "Complete the original bounded chain.", *steps)
    assert invoke("run", original["task_id"], "--expected-plan", original["plan_hash"], expected_code=2)["status"] == "FAILED"
    old = invoke("prepare-check", "Lumen", "--file", str(continued_file.relative_to(root)))
    snapshot = invoke("show", original["task_id"])
    anchor = invoke("prepare-replacement", original["task_id"], "--expected-plan", original["plan_hash"],
        "--expected-journal", snapshot["journal_hash"], "--replacement", old["task_id"], old["plan_hash"], "--repeatable")
    invoke("cancel", anchor["task_id"], "--expected-plan", anchor["plan_hash"])
    assert invoke("run", anchor["task_id"], "--expected-plan", anchor["plan_hash"], expected_code=2)["status"] == "CANCELLED"
    failed_v9 = invoke(*continuation_args(anchor))
    assert invoke("run", failed_v9["task_id"], "--expected-plan", failed_v9["plan_hash"], expected_code=2)["status"] == "FAILED"
    before_history = [history(t) for t in (original, anchor, failed_v9, old, *children[:2])]
    continued_file.write_text('{"repaired":true}')
    fixed_continued_hash = hash_file(continued_file)
    candidate = invoke("prepare-check", "Lumen", "--file", str(continued_file.relative_to(root)))
    snapshot = invoke("show", failed_v9["task_id"])
    args = ("prepare-replacement", failed_v9["task_id"], "--expected-plan", failed_v9["plan_hash"],
        "--expected-journal", snapshot["journal_hash"], "--replacement", candidate["task_id"], candidate["plan_hash"], "--continued")
    with local.brief.workspace.task(original["task_id"]):
        assert invoke(*args, expected_code=2)["error"] == "TASK_BUSY"
    result = invoke(*args)
    assert result["plan"]["schema"] == "freya.sequence-task.v10"
    assert len(result["plan"]["replacement"]["replacement_sources"]) == 1
    assert invoke(*args)["task_id"] == result["task_id"]
    claim_paths = [base / "tasks" / t["task_id"] / name for t, name in
        ((original, "replacement.json"), (anchor, "continuation.json"), (failed_v9, "replacement.json"))]
    invoke("cancel", result["task_id"], "--expected-plan", result["plan_hash"])
    assert invoke("run", result["task_id"], "--expected-plan", result["plan_hash"], expected_code=2)["status"] == "CANCELLED"
    def post_args(task):
        snapshot = invoke("show", task["task_id"])
        return ("prepare-continuation", task["task_id"], "--expected-plan", task["plan_hash"],
                "--expected-journal", snapshot["journal_hash"], "--continued-replacement")
    assert invoke("reconcile", result["task_id"])["post_replacement_continuation"] == "PREVIEW_AVAILABLE_NOT_VERIFIED"
    with local.brief.workspace.task(failed_v9["task_id"]):
        assert invoke(*post_args(result), expected_code=2)["error"] == "TASK_BUSY"
    first_v11 = invoke(*post_args(result))
    invoke("cancel", first_v11["task_id"], "--expected-plan", first_v11["plan_hash"])
    assert invoke("run", first_v11["task_id"], "--expected-plan", first_v11["plan_hash"], expected_code=2)["status"] == "CANCELLED"
    resumed = invoke(*post_args(first_v11))
    assert resumed["plan"]["schema"] == "freya.sequence-task.v11"
    assert len(resumed["plan"]["continuation"]["sources"]) == 2
    assert len(resumed["plan"]["continuation"]["prior_sources"]) == 1
    assert invoke(*post_args(first_v11))["task_id"] == resumed["task_id"]
    claim_paths.extend(base / "tasks" / t["task_id"] / "continuation.json" for t in (result, first_v11))
    claims = [p.read_bytes() for p in claim_paths]
    stopped_history = [history(t) for t in (result, first_v11)]
    with local.brief.workspace.task(result["task_id"], control=True):
        assert invoke("run", resumed["task_id"], "--expected-plan", resumed["plan_hash"], expected_code=2)["error"] == "TASK_BUSY"
    assert invoke("run", resumed["task_id"], "--expected-plan", resumed["plan_hash"])["status"] == "SUCCEEDED"
    assert len(invoke("verify", resumed["task_id"])["verification"]) == 3
    assert invoke("run", resumed["task_id"], "--expected-plan", resumed["plan_hash"])["replayed"]
    assert invoke(*post_args(first_v11), expected_code=2)["status"] == "SUCCEEDED"
    assert invoke(*args, expected_code=2)["status"] == "CANCELLED"
    assert before_history == [history(t) for t in (original, anchor, failed_v9, old, *children[:2])]
    assert stopped_history == [history(t) for t in (result, first_v11)]
    assert claims == [p.read_bytes() for p in claim_paths]
    assert hash_file(continued_file) == fixed_continued_hash
    # A restart publishes a preview only; an interrupted publication resumes via CLI.
    restart_file = repository / "restart.json"
    restart_file.write_text('{"unfinished":}')
    restart_children = [invoke("prepare-check", "Lumen", "--file", str(p.relative_to(root))) for p in (valid, restart_file)]
    steps = [v for t in restart_children for v in ("--step", t["task_id"], t["plan_hash"])]
    restart_root = invoke("prepare-sequence", "Lumen", "Finish the explicitly selected restart work.", *steps)
    assert invoke("run", restart_root["task_id"], "--expected-plan", restart_root["plan_hash"], expected_code=2)["status"] == "FAILED"
    restart_file.write_text('{}')
    restart_hash = hash_file(restart_file)
    restart_candidate = invoke("prepare-check", "Lumen", "--file", str(restart_file.relative_to(root)))
    snapshot = invoke("show", restart_root["task_id"])
    restart_anchor = invoke("prepare-replacement", restart_root["task_id"], "--expected-plan", restart_root["plan_hash"],
        "--expected-journal", snapshot["journal_hash"], "--replacement", restart_candidate["task_id"], restart_candidate["plan_hash"], "--repeatable")
    invoke("cancel", restart_anchor["task_id"], "--expected-plan", restart_anchor["plan_hash"])
    assert invoke("run", restart_anchor["task_id"], "--expected-plan", restart_anchor["plan_hash"], expected_code=2)["status"] == "CANCELLED"
    snapshot = invoke("show", restart_anchor["task_id"])
    restart_args = ("prepare-restart", "--source", restart_anchor["task_id"], restart_anchor["plan_hash"], snapshot["journal_hash"])
    with local.brief.workspace.task(restart_root["task_id"]):
        assert invoke(*restart_args, expected_code=2)["error"] == "TASK_BUSY"
    batch = invoke(*restart_args)
    assert batch["authority"] == "CONTINUATION_PREVIEW_PUBLICATION_ONLY"
    assert invoke("reconcile", batch["task_id"])["next_step"] == "PREPARED_NOT_STARTED"
    original_history = [history(t) for t in (restart_root, restart_anchor, *restart_children, restart_candidate)]
    from freya.task_tools import TaskHandle
    append_event = TaskHandle.append_event
    def interrupted(handle, event):
        if event["plan_hash"] == batch["plan_hash"] and event["state"] == "STEP_PUBLISHED":
            raise KeyboardInterrupt()
        return append_event(handle, event)
    TaskHandle.append_event = interrupted
    try:
        try:
            local.run(batch["task_id"], batch["plan_hash"])
        except KeyboardInterrupt:
            pass
        else:
            raise AssertionError("fixture must interrupt after durable successor claim")
    finally:
        TaskHandle.append_event = append_event
    claimed = invoke("show", restart_anchor["task_id"])["continuation_successor"]
    assert invoke("reconcile", batch["task_id"])["next_step"] == "IDEMPOTENT_PUBLICATION_MAY_RESUME"
    published = invoke("run", batch["task_id"], "--expected-plan", batch["plan_hash"])
    successor = published["publications"][0]
    assert successor["task_id"] == claimed["task_id"] and successor["plan_hash"] == claimed["plan_hash"]
    assert invoke("show", successor["task_id"])["status"] == "PREPARED"
    assert invoke("show", restart_candidate["task_id"])["status"] == "PREPARED"
    assert invoke("run", batch["task_id"], "--expected-plan", batch["plan_hash"])["replayed"]
    assert invoke("verify", batch["task_id"])["verification"][0]["child_results"] == "NOT_VERIFIED"
    assert original_history == [history(t) for t in (restart_root, restart_anchor, *restart_children, restart_candidate)]
    assert invoke("run", successor["task_id"], "--expected-plan", successor["plan_hash"])["status"] == "SUCCEEDED"
    assert len(invoke("verify", successor["task_id"])["verification"]) == 2
    assert invoke("verify", batch["task_id"])["verification"][0]["successor_state"] == "SUCCEEDED"
    assert hash_file(restart_file) == restart_hash
    # Original and unclaimed v5/v6 histories enter the claimed policy without
    # backfilling old claims. A fresh CLI resumes the exact durable publication.
    claimed_sources, claimed_children, legacy_ancestors = [], [], []
    for legacy in (False, True):
        children = [invoke("prepare-check", "Lumen", "--file", str(valid.relative_to(root))) for _ in range(2)]
        steps = [value for t in children for value in ("--step", t["task_id"], t["plan_hash"])]
        source = invoke("prepare-sequence", "Lumen", "Continue only these inspected checks.", *steps, "--cancellable")
        for policy in ([None, "--repeatable"] if legacy else []):
            invoke("cancel", source["task_id"], "--expected-plan", source["plan_hash"])
            assert invoke("run", source["task_id"], "--expected-plan", source["plan_hash"], expected_code=2)["status"] == "CANCELLED"
            legacy_ancestors.append(source)
            snapshot = invoke("show", source["task_id"])
            source = invoke("prepare-continuation", source["task_id"], "--expected-plan", source["plan_hash"],
                "--expected-journal", snapshot["journal_hash"], *([policy] if policy else []))
        invoke("cancel", source["task_id"], "--expected-plan", source["plan_hash"])
        assert invoke("run", source["task_id"], "--expected-plan", source["plan_hash"], expected_code=2)["status"] == "CANCELLED"
        claimed_sources.append(invoke("show", source["task_id"]))
        claimed_children.extend(children)
    args = [value for t in claimed_sources for value in ("--source", t["task_id"], t["plan_hash"], t["journal_hash"])]
    claimed_batch = invoke("prepare-restart", *args)
    assert [e["preview"]["schema"] for e in claimed_batch["plan"]["entries"]] == ["freya.sequence-task.v12"] * 2
    preserved = [history(t) for t in (*claimed_sources, *legacy_ancestors, *claimed_children)]
    def interrupted_claimed(handle, event):
        if event["plan_hash"] == claimed_batch["plan_hash"] and event["state"] == "STEP_PUBLISHED":
            raise KeyboardInterrupt()
        return append_event(handle, event)
    TaskHandle.append_event = interrupted_claimed
    try:
        try:
            local.run(claimed_batch["task_id"], claimed_batch["plan_hash"])
        except KeyboardInterrupt:
            pass
        else:
            raise AssertionError("fixture must interrupt claimed original publication")
    finally:
        TaskHandle.append_event = append_event
    first_claim = invoke("show", claimed_sources[0]["task_id"])["continuation_successor"]
    assert first_claim["schema"] == "freya.continuation-claim.v1"
    published = invoke("run", claimed_batch["task_id"], "--expected-plan", claimed_batch["plan_hash"])
    assert published["publications"][0]["task_id"] == first_claim["task_id"] and published["child_actions"] == 0
    assert all(invoke("show", t["task_id"])["status"] == "PREPARED" for t in claimed_children)
    assert preserved == [history(t) for t in (*claimed_sources, *legacy_ancestors, *claimed_children)]
    assert all(not (base / "tasks" / t["task_id"] / "continuation.json").exists() for t in legacy_ancestors)
    assert invoke("run", claimed_batch["task_id"], "--expected-plan", claimed_batch["plan_hash"])["replayed"]
    assert len(invoke("verify", claimed_batch["task_id"])["verification"]) == 2
    for source, successor in zip(claimed_sources, published["publications"]):
        args = ("prepare-continuation", source["task_id"], "--expected-plan", source["plan_hash"], "--expected-journal", source["journal_hash"])
        assert invoke(*args, "--claimed")["task_id"] == successor["task_id"]
        assert invoke(*args, "--repeatable", expected_code=2)["error"] == "CLAIMED_CONTINUATION_POLICY_REQUIRED"
    targets = [invoke("show", t["task_id"]) for t in published["publications"]]
    args = [value for t in targets for value in ("--target", t["task_id"], t["plan_hash"], t["journal_hash"])]
    execution = invoke("prepare-execution", *args)
    assert execution["plan"]["schema"] == "freya.execution-queue.v1"
    assert all(invoke("show", t["task_id"])["status"] == "PREPARED" for t in targets)
    assert invoke("run", execution["task_id"], "--expected-plan", execution["plan_hash"])["status"] == "SUCCEEDED"
    assert len(invoke("verify", execution["task_id"])["verification"]) == 2
    assert invoke("run", execution["task_id"], "--expected-plan", execution["plan_hash"])["replayed"]
    for source, successor in zip(claimed_sources, published["publications"]):
        args = ("prepare-continuation", source["task_id"], "--expected-plan", source["plan_hash"], "--expected-journal", source["journal_hash"])
        assert invoke("run", successor["task_id"], "--expected-plan", successor["plan_hash"])["replayed"]
        assert len(invoke("verify", successor["task_id"])["verification"]) == 2
        assert invoke(*args, "--claimed", expected_code=2)["status"] == "SUCCEEDED"
    assert preserved[:4] == [history(t) for t in (*claimed_sources, *legacy_ancestors)]
    # A completed target without its queue receipt is never silently adopted.
    # Inspect its outputs and bind only the untouched target in a new queue.
    targets = []
    for _ in range(2):
        children = [invoke("prepare-check", "Lumen", "--file", str(valid.relative_to(root))) for _ in range(2)]
        steps = [value for t in children for value in ("--step", t["task_id"], t["plan_hash"])]
        source = invoke("prepare-sequence", "Lumen", "Keep these exact checks after interruption.", *steps, "--cancellable")
        invoke("cancel", source["task_id"], "--expected-plan", source["plan_hash"])
        assert invoke("run", source["task_id"], "--expected-plan", source["plan_hash"], expected_code=2)["status"] == "CANCELLED"
        snapshot = invoke("show", source["task_id"])
        target = invoke("prepare-continuation", source["task_id"], "--expected-plan", source["plan_hash"], "--expected-journal", snapshot["journal_hash"], "--claimed")
        targets.append(invoke("show", target["task_id"]))
    args = [value for t in targets for value in ("--target", t["task_id"], t["plan_hash"], t["journal_hash"])]
    interrupted_queue = invoke("prepare-execution", *args)
    def interrupted_execution(handle, event):
        if event["plan_hash"] == interrupted_queue["plan_hash"] and event["state"] == "STEP_SUCCEEDED":
            raise KeyboardInterrupt()
        return append_event(handle, event)
    TaskHandle.append_event = interrupted_execution
    try:
        try:
            local.run(interrupted_queue["task_id"], interrupted_queue["plan_hash"])
        except KeyboardInterrupt:
            pass
        else:
            raise AssertionError("fixture must interrupt after target verification")
    finally:
        TaskHandle.append_event = append_event
    assert invoke("show", targets[0]["task_id"])["status"] == "SUCCEEDED"
    assert invoke("show", targets[1]["task_id"])["status"] == "PREPARED"
    sealed = [history(t) for t in targets]
    assert invoke("run", interrupted_queue["task_id"], "--expected-plan", interrupted_queue["plan_hash"], expected_code=2)["status"] == "RECOVERY_REQUIRED"
    assert invoke("run", interrupted_queue["task_id"], "--expected-plan", interrupted_queue["plan_hash"], expected_code=2)["replayed"]
    assert sealed == [history(t) for t in targets]
    assert len(invoke("verify", targets[0]["task_id"])["verification"]) == 2
    last = invoke("show", targets[1]["task_id"])
    explicit = invoke("prepare-execution", "--target", last["task_id"], last["plan_hash"], last["journal_hash"])
    assert invoke("run", explicit["task_id"], "--expected-plan", explicit["plan_hash"])["status"] == "SUCCEEDED"
    assert len(invoke("verify", explicit["task_id"])["verification"]) == 1
    # Exercise installed v2 ordering and a deterministic admission-budget stop.
    # The admitted high-priority target completes; a fresh CLI only replays the
    # budget receipt until the untouched target receives a new explicit preview.
    def pending_successor():
        leaves = [invoke("prepare-check", "Lumen", "--file", str(valid.relative_to(root))) for _ in range(2)]
        steps = [value for t in leaves for value in ("--step", t["task_id"], t["plan_hash"])]
        parent = invoke("prepare-sequence", "Lumen", "Respect the inspected queue schedule.", *steps, "--cancellable")
        invoke("cancel", parent["task_id"], "--expected-plan", parent["plan_hash"])
        assert invoke("run", parent["task_id"], "--expected-plan", parent["plan_hash"], expected_code=2)["status"] == "CANCELLED"
        snapshot = invoke("show", parent["task_id"])
        target = invoke("prepare-continuation", parent["task_id"], "--expected-plan", parent["plan_hash"],
            "--expected-journal", snapshot["journal_hash"], "--claimed")
        return invoke("show", target["task_id"])
    targets = [pending_successor(), pending_successor()]
    args = [value for t, priority in zip(targets, (0, 9)) for value in
        ("--target", t["task_id"], t["plan_hash"], t["journal_hash"], "--priority", str(priority))]
    scheduled = invoke("prepare-execution", *args, "--max-seconds", "1")
    assert scheduled["plan"]["schema"] == "freya.execution-queue.v2"
    assert [e["target"]["task_id"] for e in scheduled["plan"]["entries"]] == [targets[1]["task_id"], targets[0]["task_id"]]
    from freya import queue_scheduling
    original_clock = queue_scheduling._clock_ns
    elapsed = [0]
    def exhaust_after_completion(handle, event):
        result = append_event(handle, event)
        if event["plan_hash"] == scheduled["plan_hash"] and event["state"] == "STEP_SUCCEEDED":
            elapsed[0] = 1_000_000_000
        return result
    queue_scheduling._clock_ns = lambda: elapsed[0]
    TaskHandle.append_event = exhaust_after_completion
    try:
        stopped = local.run(scheduled["task_id"], scheduled["plan_hash"])
    finally:
        queue_scheduling._clock_ns = original_clock
        TaskHandle.append_event = append_event
    assert stopped["status"] == "BUDGET_EXHAUSTED" and stopped["recorded_elapsed_ns"] == 1_000_000_000
    assert [t["task_id"] for t in stopped["completed"]] == [targets[1]["task_id"]]
    assert invoke("show", targets[0]["task_id"])["status"] == "PREPARED"
    assert invoke("show", targets[1]["task_id"])["status"] == "SUCCEEDED"
    sealed = [history(t) for t in targets]
    assert invoke("run", scheduled["task_id"], "--expected-plan", scheduled["plan_hash"], expected_code=2)["replayed"]
    assert invoke("reconcile", scheduled["task_id"])["next_step"] == "INSPECT_UNTOUCHED_TARGETS_PREPARE_NEW_QUEUE"
    assert sealed == [history(t) for t in targets]
    last = invoke("show", targets[0]["task_id"])
    new_queue = invoke("prepare-execution", "--target", last["task_id"], last["plan_hash"], last["journal_hash"],
        "--priority", "9", "--max-seconds", "10")
    assert invoke("run", new_queue["task_id"], "--expected-plan", new_queue["plan_hash"])["status"] == "SUCCEEDED"
    assert len(invoke("verify", new_queue["task_id"])["verification"]) == 1
    # Historical reports preserve overlapping observations instead of presenting
    # an older queue's missing admission as current untouched work.
    observed = [execution, interrupted_queue, scheduled, new_queue]
    sealed = [history(t) for t in (*observed, *targets)]
    args = [value for q in observed for value in ("--queue", q["task_id"])]
    reporting = invoke("report-queues", *args)
    assert reporting["status"] == "REPORTED" and reporting["queues_observed"] == 4
    assert [q["recorded_state"] for q in reporting["queues"]] == ["SUCCEEDED", "RECOVERY_REQUIRED", "BUDGET_EXHAUSTED", "SUCCEEDED"]
    assert reporting["target_occurrences"] == 7 and reporting["unique_target_plan_bindings"] == 6
    assert reporting["overlapping_targets"][0]["task_id"] == targets[0]["task_id"]
    assert reporting["queues"][2]["targets"][1]["receipt_state"] == "NO_ADMISSION_RECEIPT"
    assert reporting["queues"][3]["targets"][0]["receipt_state"] == "COMPLETED_RECEIPT"
    assert reporting["result_freshness"] == reporting["target_freshness"] == "NOT_CHECKED"
    digest = reporting.pop("report_hash")
    from freya.task_tools import encoded, sha256
    assert digest == sha256(encoded(reporting))
    assert invoke("report-queues", *args)["report_hash"] == digest
    partial = invoke("report-queues", *args, "--queue", "task-" + "f" * 32, expected_code=2)
    assert partial["status"] == "PARTIAL" and partial["queues_observed"] == 4 and partial["queues_unavailable"] == 1
    assert partial["queues"][-1]["code"] == "QUEUE_NOT_FOUND"
    assert sealed == [history(t) for t in (*observed, *targets)]
    assert before == fingerprint() and not (root / "Notion").exists()
    return {"schema": "freya.installed-task-sequence-validation.v1", "python": sys.version,
            "checks": results, "selections": selections, "sequences": sequences, "cancellation": "PASS_BEFORE_RUN", "continuation": "PASS_UNTOUCHED_SUFFIX", "source_and_database_unchanged": True,
            "child_replacement": "PASS_FAILED_REPORT_PRESERVED_FRESH_PROCESS",
            "repeated_replacement": "PASS_TWO_HOPS_HISTORY_AND_ANCESTOR_LEASE",
            "replacement_continuation": "PASS_V8_TO_V9_REPEATED_STOPS_FRESH_PROCESS",
            "continuation_claims_and_history_unchanged": True,
            "continued_replacement": "PASS_V9_FAILURE_REMAINING_V10_REPLACEMENT",
            "post_replacement_continuation": "PASS_V10_TO_REPEATED_V11_SHARED_ALLOWANCE_FRESH_PROCESS",
            "restart_coordination": "PASS_INTERRUPTED_PUBLICATION_SAME_CLAIM_NO_CHILD_ACTIONS_FRESH_CLI_RESUME",
            "claimed_continuation": "PASS_ORIGINAL_AND_V5_V6_NO_BACKFILL_SAME_CLAIM_FRESH_CLI_RESUME",
            "execution_queue": "PASS_FIXED_HASH_EXECUTION_INDEPENDENT_VERIFICATION_NO_INTERRUPTED_ADOPTION_EXPLICIT_UNTOUCHED_REQUEUE",
            "queue_scheduling": "PASS_PRIORITY_BOUND_ELAPSED_STOP_VERIFIED_TARGET_FRESH_PROCESS_REPLAY_EXPLICIT_REQUEUE",
            "queue_reporting": "PASS_FRESH_PROCESS_MIXED_QUEUE_STATES_OVERLAP_PARTIAL_COVERAGE_NO_HISTORY_OR_SOURCE_CHANGES",
            "replacement_history_unchanged": True, "replacement_source_busy_refused": True,
            "repeated_continuation": "PASS_V5_TO_V6_LINEAGE", "restart_inspection": "PASS_READ_ONLY",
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
