"""Executor contract regressions; all state and canonical content are temporary."""
from copy import deepcopy
import json

import pytest

from freya.canonical_executor import CanonicalExecutor, ExecutorError
from freya.state_store import FreyaStateStore
from freya import phase8_runner
from freya.reconciliation import Phase9AReconciliation
from test_layer8_canonical_executor import (
    TEST_PATH, make_proposal, new_executor,
)


class NoExternalAccess:
    def __getattr__(self, name):
        raise AssertionError(f"unexpected external access: {name}")


def save(store, proposals, origin="PRODUCTION", plan_id="boundary-plan"):
    plan = {"plan_id": plan_id, "origin": origin, "proposals": proposals}
    store.record_plan(plan)
    store.record_proposals(proposals, plan_id=plan_id)
    return plan


@pytest.fixture
def isolated(tmp_path):
    store = FreyaStateStore(tmp_path / "state.sqlite3")
    executor = CanonicalExecutor(store, enforcer=NoExternalAccess(), mcp_adapter=NoExternalAccess())
    yield executor, store
    store._conn.close()


@pytest.mark.parametrize("mode", ["PLAN_ONLY", "plan_only", "", None, "UNKNOWN"])
@pytest.mark.parametrize("origin", ["PRODUCTION", "VALIDATION"])
@pytest.mark.parametrize("batch", [False, True])
def test_nonexecuting_modes_never_access_external_services(isolated, mode, origin, batch):
    executor, store = isolated
    proposal = make_proposal()
    plan = save(store, [proposal], origin)
    result = (executor.execute_plan(plan, mode)[0] if batch else executor.execute_proposal(proposal, mode))
    assert result["status"] == ("PLAN_ONLY" if mode == "PLAN_ONLY" else "VALIDATION_FAILED")
    assert store._conn.execute("SELECT count(*) FROM path_locks").fetchone()[0] == 0
    assert store.list_incomplete_transactions() == []
    if result["transaction_id"]:
        assert store.get_transaction(result["transaction_id"])["plan_id"] == plan["plan_id"]
        assert executor.recover_incomplete_transactions() == []


@pytest.mark.parametrize("batch", [False, True])
def test_forged_plan_origin_cannot_authorize_apply(isolated, batch):
    executor, store = isolated
    proposal = make_proposal()
    plan = save(store, [proposal], origin="VALIDATION")
    plan["origin"] = "PRODUCTION"
    result = (executor.execute_plan(plan, "APPLY")[0] if batch else
              executor.execute_proposal(proposal, "APPLY", _plan=plan))
    assert result["status"] == "BLOCKED"
    assert result["reason"] == "ORIGIN_VALIDATION_APPLY_BLOCKED"


@pytest.mark.parametrize("field,value", [
    ("section", "Other section"), ("current_content", None),
    ("current_content", "externally edited snapshot"), ("proposed_content", "injected"),
    ("provenance", {"source_file": "forged.md"}), ("depends_on", ["absent"]),
    ("evidence", ["fabricated"]), ("risk", "HIGH"), ("confidence", "LOW"),
    ("reason", "forged"), ("temporal_state", "HISTORICAL"), ("proposal_id", "outsider"),
])
@pytest.mark.parametrize("batch", [False, True])
def test_entire_proposal_is_bound_to_saved_plan(isolated, field, value, batch):
    executor, store = isolated
    proposal = make_proposal()
    plan = save(store, [proposal])
    supplied = deepcopy(plan)
    supplied["proposals"][0][field] = value
    result = (executor.execute_plan(supplied, "APPLY")[0] if batch else
              executor.execute_proposal(supplied["proposals"][0], "APPLY"))
    assert result["status"] == "VALIDATION_FAILED"


def test_saved_plan_membership_is_required(isolated):
    executor, store = isolated
    first = make_proposal()
    second = make_proposal()
    save(store, [first], plan_id="first")
    plan = save(store, [second], plan_id="second")
    assert executor.execute_proposal(first, "APPLY", _plan=plan)["status"] == "VALIDATION_FAILED"


@pytest.mark.parametrize("field,value", [("action", []), ("risk", {}), ("fingerprint", []),
                                         ("proposal_id", None), ("entity", {}),
                                         ("current_content", []), ("depends_on", None)])
def test_malformed_proposal_types_fail_without_sqlite_or_external_calls(isolated, field, value):
    executor, store = isolated
    proposal = make_proposal()
    proposal[field] = value
    assert executor.execute_proposal(proposal, "APPLY")["status"] == "VALIDATION_FAILED"
    assert store._conn.execute("SELECT count(*) FROM transactions").fetchone()[0] == 0


def test_plan_only_is_terminal_for_health_and_restart(isolated, tmp_path):
    executor, store = isolated
    plan = save(store, [make_proposal()])
    executor.execute_plan(plan, "PLAN_ONLY")
    recovery = tmp_path / "recovery"
    recovery.mkdir()
    report = Phase9AReconciliation(tmp_path / "state.sqlite3", recovery_dir=recovery).reconcile()
    assert report.overall_status == "HEALTHY"
    assert report.findings == []


def test_global_proposal_upsert_cannot_redefine_saved_plan(isolated):
    executor, store = isolated
    proposal = make_proposal()
    old = save(store, [proposal], plan_id="old")
    changed = deepcopy(proposal)
    changed["section"] = "Other section"
    new = save(store, [changed], plan_id="new")
    assert store.get_proposal(proposal["fingerprint"])["section"] == "Other section"
    assert executor.execute_plan(old, "PLAN_ONLY")[0]["status"] == "PLAN_ONLY"
    assert executor.execute_plan(new, "PLAN_ONLY")[0]["status"] == "PLAN_ONLY"
    assert executor.execute_proposal(changed, "APPLY")["status"] == "VALIDATION_FAILED"


@pytest.mark.parametrize("change", ["origin", "content", "source"])
def test_plan_ids_cannot_be_rebound(isolated, change):
    _, store = isolated
    plan = save(store, [make_proposal()], origin="VALIDATION")
    original = deepcopy(plan)
    store.record_plan(plan)  # exact replay is idempotent
    source = None
    if change == "origin":
        plan["origin"] = "PRODUCTION"
    elif change == "content":
        plan["proposals"][0]["proposed_content"] = "changed"
    else:
        source = "different-source.md"
    with pytest.raises(ValueError, match="immutable"):
        store.record_plan(plan, source_file=source)
    assert store.get_plan(plan["plan_id"]) == original


@pytest.mark.parametrize("defect", ["cycle", "self", "missing", "duplicate_id", "duplicate_fp",
                                    "string_deps", "duplicate_dep", "invalid_member"])
def test_invalid_graph_rejects_whole_plan_before_execution(isolated, defect):
    executor, store = isolated
    a, b = make_proposal(), make_proposal()
    b["depends_on"] = [a["proposal_id"]]
    if defect == "cycle":
        a["depends_on"] = [b["proposal_id"]]
    elif defect == "self":
        a["depends_on"] = [a["proposal_id"]]
    elif defect == "missing":
        b["depends_on"] = ["absent"]
    elif defect == "duplicate_id":
        b["proposal_id"] = a["proposal_id"]
    elif defect == "duplicate_fp":
        b["fingerprint"] = a["fingerprint"]
    elif defect == "string_deps":
        b["depends_on"] = a["proposal_id"]
    elif defect == "duplicate_dep":
        b["depends_on"] *= 2
    plan = save(store, [a, b])
    if defect == "invalid_member":
        # Represent malformed persisted input without relying on the proposal index.
        plan["proposals"].append(None)
        store._conn.execute("UPDATE plans SET plan_json=? WHERE plan_id=?",
                            (json.dumps(plan), plan["plan_id"]))
        store._conn.commit()
    results = executor.execute_plan(plan, "APPLY")
    assert results and all(r["status"] == "VALIDATION_FAILED" for r in results)
    assert store._conn.execute("SELECT count(*) FROM transactions").fetchone()[0] == 0


@pytest.mark.parametrize("action", ["ESCALATE", "BLOCKED"])
def test_review_prerequisite_blocks_all_descendants(isolated, action):
    executor, store = isolated
    a = make_proposal(action=action)
    b = make_proposal(depends_on=[a["proposal_id"]])
    c = make_proposal(depends_on=[b["proposal_id"]])
    plan = save(store, [c, b, a])
    results = executor.execute_plan(plan, "APPLY")
    assert [r["status"] for r in results] == ["NOT_APPLICABLE", "SKIPPED_DEPENDENCY_FAILED",
                                             "SKIPPED_DEPENDENCY_FAILED"]
    # The single-proposal API cannot bypass the plan's prerequisites either.
    assert executor.execute_proposal(c, "APPLY", _plan=plan)["status"] == "SKIPPED_DEPENDENCY_FAILED"
    assert store.list_incomplete_transactions() == []


def test_valid_dependency_dry_run_uses_completed_results():
    executor, store, mcp = new_executor(initial_files={TEST_PATH: "## Notes\nExisting content.\n"})
    a = make_proposal()
    b = make_proposal(depends_on=[a["proposal_id"]])
    plan = save(store, [b, a])
    results = executor.execute_plan(plan, "DRY_RUN")
    assert [r["proposal_id"] for r in results] == [a["proposal_id"], b["proposal_id"]]
    assert all(r["status"] == "DRY_RUN_VALIDATED" for r in results)
    assert mcp.calls == []


def test_long_dependency_graph_avoids_recursion_limit():
    proposals = {}
    for i in range(2000):
        proposals[str(i)] = {"depends_on": [str(i - 1)] if i else []}
    assert CanonicalExecutor._topological_order(proposals) == list(proposals)
    proposals["0"]["depends_on"] = ["1999"]
    with pytest.raises(ExecutorError, match="cyclic"):
        CanonicalExecutor._topological_order(proposals)


@pytest.mark.parametrize("status", ["SKIPPED_DEPENDENCY_FAILED", "ROLLED_BACK", "RECOVERY_REQUIRED", "UNKNOWN"])
def test_cli_reports_unsuccessful_execution(monkeypatch, status):
    monkeypatch.setattr(phase8_runner, "run_plan", lambda *a, **kw: {
        "plan_id": "test", "mode": "DRY_RUN", "results": [{"status": status}],
    })
    assert phase8_runner.main(["--plan-id", "test"]) == 1
