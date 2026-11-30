import hashlib
import json

import pytest

from enforcer_support import load_real_enforcer
from freya.canonical_executor import CanonicalExecutor
from freya.commit_attestation import HAPPY_PATH
from freya.reconciliation import Phase9AReconciliation
from freya.recovery import restore_reviewed_transaction
from freya.state_store import FreyaStateStore
from test_layer8_canonical_executor import TEST_ENTITY, TEST_PATH, FakeMcpAdapter, make_proposal, persist, new_executor


PRE = "## Notes\nBefore.\n"
POST = "## Notes\nBefore.\nNew.\n"


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def crash(tmp_path, stage="READ_BACK_VERIFIED"):
    enf = load_real_enforcer()
    enf.RECOVERY_ROOT = tmp_path / "recovery"
    tid = "tx-restart-proof"
    enf.create_recovery_point(tid, {"primary": [TEST_ENTITY]}, [TEST_PATH], None,
                              TEST_PATH, True, PRE, mode="APPLY", intended_operation="append")
    for state in HAPPY_PATH[1:HAPPY_PATH.index(stage) + 1]:
        enf.update_transaction_state(tid, state)
    store = FreyaStateStore(tmp_path / "state.sqlite3")
    store.record_transaction(tid, None, "fp-proof", TEST_ENTITY, TEST_PATH, "APPEND", "APPLY",
                             state="READ_BACK_VERIFIED", enforcer_state=stage, pre_hash=digest(PRE))
    store.update_transaction(tid, post_hash=digest(POST))
    store.record_transaction_event(tid, "EXECUTION_STARTED")
    store.record_transaction_event(tid, "READ_BACK_VERIFIED")
    assert store.acquire_path_lock(TEST_PATH, tid)
    return CanonicalExecutor(store, enforcer=enf, mcp_adapter=FakeMcpAdapter({TEST_PATH: POST})), tid


@pytest.mark.parametrize("stage", HAPPY_PATH[7:])
def test_restart_finishes_attested_commit_without_reapplying(tmp_path, stage):
    ex, tid = crash(tmp_path, stage)
    result = ex.recover_incomplete_transactions()[0]
    assert result["classification"] == "APPLIED_CONFIRMED"
    assert ex.store.get_transaction(tid)["enforcer_state"] == "COMPLETE"
    assert ex.enforcer.read_recovery_point(tid)["status"] == "COMPLETE"
    assert ex.store.get_path_lock(TEST_PATH) is None
    assert ex.mcp.calls == []
    assert ex.mcp.files[TEST_PATH] == POST
    report = Phase9AReconciliation(tmp_path / "state.sqlite3", ex.enforcer.RECOVERY_ROOT).reconcile()
    assert report.overall_status == "HEALTHY"
    assert any(e["event"] == "COMMITTED" and "read-back" in e["result"]
               for e in ex.store.get_transaction_events(tid))


@pytest.mark.parametrize("defect", ["authorization", "target", "manifest_mode", "tx_mode", "history",
                                    "prestate", "missing", "escape", "transaction_type", "post_hash"])
def test_hash_match_without_valid_attestation_stays_quarantined(tmp_path, defect):
    ex, tid = crash(tmp_path)
    manifest_file = ex.enforcer.RECOVERY_ROOT / tid / "manifest.json"
    manifest = json.loads(manifest_file.read_text())
    if defect == "authorization":
        manifest["authorization"] = "DENIED"
    elif defect == "target":
        manifest["target_path"] = "Notion/Other.md"
    elif defect == "manifest_mode":
        manifest["mode"] = "DRY_RUN"
    elif defect == "tx_mode":
        ex.store._conn.execute("UPDATE transactions SET mode='DRY_RUN' WHERE transaction_id=?", (tid,))
        ex.store._conn.commit()
    elif defect == "history":
        manifest["state_history"].insert(1, {"state": "VALIDATION_FAILED"})
    elif defect == "prestate":
        (ex.enforcer.RECOVERY_ROOT / tid / "prestate" / "_ENFORCER_TEST.md.txt").write_text("corrupt")
    elif defect == "transaction_type":
        manifest["transaction_type"] = "DELETE_ONLY"
    elif defect == "post_hash":
        ex.store._conn.execute("UPDATE transactions SET post_hash=NULL WHERE transaction_id=?", (tid,))
        ex.store._conn.commit()
    manifest_file.write_text(json.dumps(manifest))
    if defect == "missing":
        manifest_file.unlink()
    elif defect == "escape":
        outside = tmp_path / "outside.json"
        manifest_file.rename(outside)
        manifest_file.symlink_to(outside)
    result = ex.recover_incomplete_transactions()[0]
    assert result["new_state"] == "RECOVERY_REQUIRED"
    assert ex.store.get_path_lock(TEST_PATH)["transaction_id"] == tid
    assert ex.store.get_transaction(tid)["state"] != "COMMITTED"
    assert ex.mcp.calls == []


def test_target_change_during_attestation_is_preserved(tmp_path):
    ex, tid = crash(tmp_path)
    advance = ex.enforcer.update_transaction_state

    def edit(txid, state, **kwargs):
        advance(txid, state, **kwargs)
        if state == "COMPLETE":
            ex.mcp.files[TEST_PATH] = "User's newer content"

    ex.enforcer.update_transaction_state = edit
    assert ex.recover_incomplete_transactions()[0]["new_state"] == "RECOVERY_REQUIRED"
    assert ex.mcp.files[TEST_PATH] == "User's newer content"
    assert ex.store.get_path_lock(TEST_PATH)["transaction_id"] == tid
    assert ex.mcp.calls == []
    assert ex.store.get_transaction(tid)["enforcer_state"] == "COMPLETE"


def test_restart_does_not_take_over_another_owner(tmp_path):
    ex, tid = crash(tmp_path)
    ex.store.release_path_lock(TEST_PATH, tid)
    ex.store.acquire_path_lock(TEST_PATH, "tx-other-owner")
    assert ex.recover_incomplete_transactions()[0]["classification"] == "LOCK_CONFLICT"
    assert ex.enforcer.read_recovery_point(tid)["status"] == "READ_BACK_VERIFIED"
    assert ex.store.get_path_lock(TEST_PATH)["transaction_id"] == "tx-other-owner"


@pytest.mark.parametrize("raises", [False, True])
def test_unconfirmed_mutation_retains_lock_and_can_be_explicitly_restored(raises):
    ex, store, mcp = new_executor(initial_files={TEST_PATH: PRE})
    append = mcp.append_to_section

    def unconfirmed(*args):
        append(*args)
        if raises:
            raise OSError("response lost after write")
        return False

    mcp.append_to_section = unconfirmed
    p = make_proposal(current_content=PRE, proposed_content="New.")
    persist(store, p)
    result = ex.execute_proposal(p, "APPLY")
    tid = result["transaction_id"]
    assert result["status"] == "RECOVERY_REQUIRED"
    assert mcp.files[TEST_PATH] == POST
    assert store.get_path_lock(TEST_PATH)["transaction_id"] == tid
    assert store.health()["executor_unresolved_count"] == 1
    # A lost lock does not remove the transaction's quarantine.
    store.release_path_lock(TEST_PATH, tid)
    replacement = make_proposal(current_content=POST)
    persist(store, replacement, plan_id="new-plan")
    assert ex.execute_proposal(replacement, "APPLY")["status"] == "BLOCKED"
    assert len(mcp.calls) == 1
    store.acquire_path_lock(TEST_PATH, tid)
    restored = restore_reviewed_transaction(ex, tid, expected_current_hash=digest(POST), reason="reviewed test recovery")
    assert restored["status"] == "ROLLED_BACK"
    assert mcp.files[TEST_PATH] == PRE
    assert store.get_path_lock(TEST_PATH) is None
    assert store.health()["executor_unresolved_count"] == 0


def test_commit_timestamp_comes_from_executor_events():
    ex, store, _ = new_executor(initial_files={TEST_PATH: PRE})
    p = make_proposal(current_content=PRE)
    persist(store, p)
    assert store.health()["last_canonical_write_ts"] is None
    assert ex.execute_proposal(p, "APPLY")["status"] == "COMMITTED"
    health = store.health()
    assert health["last_canonical_write_ts"] is not None
    assert health["executor_by_status"] == {"COMMITTED": 1}
