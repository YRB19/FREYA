import hashlib
import json
from pathlib import Path

import pytest

from enforcer_support import load_real_enforcer
from freya.canonical_executor import CanonicalExecutor
from freya.recovery import restore_reviewed_transaction
from freya.state_store import FreyaStateStore
from test_layer8_canonical_executor import FakeMcpAdapter, TEST_ENTITY, TEST_PATH


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest() if text is not None else None


def setup_recovery(tmp_path, stage="RESTORING", current="corrupted test write", pre=None):
    enf = load_real_enforcer()
    enf.RECOVERY_ROOT = tmp_path / "recovery"
    tid = "tx-reviewed"
    enf.create_recovery_point(tid, {"primary": [TEST_ENTITY]}, [TEST_PATH], None,
                              TEST_PATH, pre is not None, pre)
    stages = ["AUTHORIZED", "PATH_VALIDATED", "RECOVERY_CREATED", "RECOVERY_VERIFIED",
              "APPLYING", "APPLIED", "VALIDATION_FAILED", "RESTORING", "RESTORED"]
    for state in stages[:stages.index(stage) + 1]:
        enf.update_transaction_state(tid, state)
    store = FreyaStateStore(str(tmp_path / "state.sqlite3"))
    store.record_transaction(tid, None, "fp-reviewed", TEST_ENTITY, TEST_PATH,
                              "CREATE" if pre is None else "APPEND", "APPLY",
                              "RECOVERY_REQUIRED", enforcer_state=stage, pre_hash=digest(pre))
    store.record_transaction_event(tid, "EXECUTION_STARTED")
    mcp = FakeMcpAdapter(initial={TEST_PATH: current} if current is not None else {})
    return CanonicalExecutor(store, enforcer=enf, mcp_adapter=mcp), tid


def restore(ex, tid, current="corrupted test write"):
    return restore_reviewed_transaction(ex, tid, expected_current_hash=digest(current),
                                         reason="reviewed disposable crash experiment")


@pytest.mark.parametrize("stage", ["APPLYING", "APPLIED", "VALIDATION_FAILED", "RESTORING"])
@pytest.mark.parametrize("current", [None, "corrupted test write"])
def test_resumes_real_enforcer_and_preserves_evidence(tmp_path, stage, current):
    ex, tid = setup_recovery(tmp_path, stage, current)
    history = ex.enforcer.read_recovery_point(tid)["state_history"]
    result = restore(ex, tid, current)
    assert result["status"] == "ROLLED_BACK"
    assert ex.mcp.read(TEST_PATH) is None
    assert ex.mcp.calls == ([("delete", TEST_PATH)] if current is not None else [])
    tx = ex.store.get_transaction(tid)
    assert (tx["state"], tx["enforcer_state"]) == ("ROLLED_BACK", "RESTORE_VALIDATED")
    manifest = ex.enforcer.read_recovery_point(tid)
    assert manifest["state_history"][:len(history)] == history
    assert manifest["status"] == "RESTORE_VALIDATED"
    backup = json.loads(Path(result["backup"]).read_text())
    assert backup["observed_content"] == current
    assert backup["manifest_before"]["state_history"] == history
    assert ex.store.get_transaction_events(tid)[-1]["event"] == "ROLLED_BACK"
    assert ex.store.get_path_lock(TEST_PATH) is None


def test_restores_exact_preexisting_snapshot(tmp_path):
    ex, tid = setup_recovery(tmp_path, pre="original content\n")
    assert restore(ex, tid)["status"] == "ROLLED_BACK"
    assert ex.mcp.read(TEST_PATH) == "original content\n"


def test_changed_target_does_not_modify_evidence_or_content(tmp_path):
    ex, tid = setup_recovery(tmp_path)
    before = ex.enforcer.read_recovery_point(tid)
    assert restore(ex, tid, "different reviewed content")["status"] == "BLOCKED"
    assert ex.enforcer.read_recovery_point(tid) == before
    assert ex.mcp.calls == []
    assert ex.store.get_path_lock(TEST_PATH) is None


def test_occupied_lock_is_never_taken_over(tmp_path):
    ex, tid = setup_recovery(tmp_path)
    assert ex.store.acquire_path_lock(TEST_PATH, "tx-retained")
    assert restore(ex, tid)["status"] == "BLOCKED"
    assert ex.store.get_path_lock(TEST_PATH)["transaction_id"] == "tx-retained"
    assert ex.mcp.calls == []


def test_invalid_review_preserves_preexisting_owned_quarantine(tmp_path):
    ex, tid = setup_recovery(tmp_path)
    assert ex.store.acquire_path_lock(TEST_PATH, tid)
    assert restore(ex, tid, "wrong reviewed content")["status"] == "BLOCKED"
    assert ex.store.get_path_lock(TEST_PATH)["transaction_id"] == tid
    assert ex.mcp.calls == []


def test_same_transaction_cannot_run_two_reviewed_restores(tmp_path):
    ex, tid = setup_recovery(tmp_path)
    assert ex.store.acquire_path_lock(TEST_PATH, tid)
    delete = ex.mcp.delete
    concurrent = []

    def attempt_second_restore(path):
        concurrent.append(restore(ex, tid))
        return delete(path)

    ex.mcp.delete = attempt_second_restore
    assert restore(ex, tid)["status"] == "ROLLED_BACK"
    assert concurrent[0]["status"] == "BLOCKED"
    assert "another reviewed recovery" in concurrent[0]["reason"]
    assert ex.mcp.calls == [("delete", TEST_PATH)]
    # A later request reaches the ordinary terminal-manifest guard, rather
    # than being blocked by a stale operator lease. Completed history is
    # preserved; this API does not replay completed restoration lifecycles.
    later = restore(ex, tid, None)
    assert later["status"] == "BLOCKED"
    assert "resumable rollback state" in later["reason"]
    assert ex.store.get_path_lock(TEST_PATH) is None


@pytest.mark.parametrize("field,value", [("target_path", "Notion/Other.md"),
                                       ("pre_content_hash", "bad-hash"),
                                       ("authorization", "DENIED")])
def test_inconsistent_manifest_blocks_restoration(tmp_path, field, value):
    ex, tid = setup_recovery(tmp_path)
    path = ex.enforcer.RECOVERY_ROOT / tid / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest[field] = value
    path.write_text(json.dumps(manifest))
    assert restore(ex, tid)["status"] == "BLOCKED"
    assert ex.mcp.calls == []


def test_cannot_attest_absence_when_verification_read_fails(tmp_path):
    ex, tid = setup_recovery(tmp_path)
    read = ex.mcp.read

    def unavailable_after_delete(path):
        if ex.mcp.calls:
            raise OSError("unavailable")
        return read(path)

    ex.mcp.read = unavailable_after_delete
    assert restore(ex, tid)["status"] == "BLOCKED"
    assert ex.store.get_transaction(tid)["state"] == "RECOVERY_REQUIRED"
    assert ex.enforcer.read_recovery_point(tid)["status"] == "RESTORED"
    assert ex.store.get_path_lock(TEST_PATH)["transaction_id"] == tid


def test_failed_initial_read_leaves_manifest_and_target_untouched(tmp_path):
    ex, tid = setup_recovery(tmp_path)
    before = ex.enforcer.read_recovery_point(tid)

    def unavailable(path):
        raise OSError("unavailable")

    ex.mcp.read = unavailable
    assert restore(ex, tid)["status"] == "BLOCKED"
    assert ex.enforcer.read_recovery_point(tid) == before
    assert ex.mcp.calls == []
    assert ex.store.get_path_lock(TEST_PATH) is None


def test_changed_target_during_backup_is_not_overwritten(tmp_path):
    ex, tid = setup_recovery(tmp_path)
    read = ex.mcp.read
    reads = 0

    def changed(path):
        nonlocal reads
        reads += 1
        if reads == 2:
            ex.mcp.files[path] = "new user content"
        return read(path)

    ex.mcp.read = changed
    assert restore(ex, tid)["status"] == "BLOCKED"
    assert ex.mcp.files[TEST_PATH] == "new user content"
    assert ex.mcp.calls == []
    assert ex.store.get_transaction(tid)["state"] == "RECOVERY_REQUIRED"


def test_prestate_outside_recovery_artifact_is_rejected(tmp_path):
    ex, tid = setup_recovery(tmp_path, pre="original content")
    outside = tmp_path / "outside.txt"
    outside.write_text("original content")
    path = ex.enforcer.RECOVERY_ROOT / tid / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest["pre_content_file"] = str(outside)
    path.write_text(json.dumps(manifest))
    assert restore(ex, tid)["status"] == "BLOCKED"
    assert ex.mcp.calls == []


@pytest.mark.parametrize("current", [None, "corrupted test write"])
def test_retired_entity_can_only_attest_an_already_restored_target(tmp_path, current):
    ex, tid = setup_recovery(tmp_path, current=current)
    # Use the real enforcer's unknown-entity rejection, with a historical
    # approved manifest for an entity no longer in its current registry.
    ex.store._conn.execute("UPDATE transactions SET entity='RetiredTestEntity' WHERE transaction_id=?", (tid,))
    ex.store._conn.commit()
    path = ex.enforcer.RECOVERY_ROOT / tid / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest["entity_scope"] = {"primary": ["RetiredTestEntity"]}
    path.write_text(json.dumps(manifest))
    result = restore(ex, tid, current)
    assert result["status"] == ("ROLLED_BACK" if current is None else "BLOCKED")
    assert ex.mcp.calls == []
