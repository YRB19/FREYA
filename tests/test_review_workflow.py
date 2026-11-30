"""Operator decisions bind immutable plans to independently observed context."""
from copy import deepcopy
import json

import pytest

from freya import phase8_runner, review_cli
from freya.knowledge_extractor import EXTRACTOR_VERSION
from freya.review import ReviewService, ReviewError
from freya.state_store import FreyaStateStore, hash_file
from freya.relationship_engine import RelationshipCandidate
from test_layer8_canonical_executor import TEST_PATH, make_proposal, FakeMcpAdapter
from enforcer_support import load_real_enforcer
from freya.canonical_executor import CanonicalExecutor
from freya import pipeline
from freya.entity_resolver import canonical_path_for_entity


SOURCE = "UsageOS/README.md"
NOTE = "# Project\n## Notes\nExisting.\n## History\nPast.\n"


@pytest.fixture
def setup(tmp_path):
    root = tmp_path / "vault"
    source = root / SOURCE
    source.parent.mkdir(parents=True)
    source.write_text("UsageOS is implemented as a Python application.\n")
    store = FreyaStateStore(tmp_path / "state.sqlite3")
    digest = hash_file(source)
    store.touch_seen(SOURCE, digest)
    store.set_extraction_result(SOURCE, extraction_status="COMPLETE", extracted_knowledge={},
        relationships=[], conflicts=[], escalation_packet=None, confidence="HIGH",
        extracted_content_hash=digest, extraction_version=EXTRACTOR_VERSION)
    p = make_proposal(current_content=NOTE, proposed_content="Reviewed fact.")
    p["provenance"]["source_file"] = SOURCE
    plan = {"plan_id": "review-plan", "origin": "PRODUCTION", "proposals": [p],
            "input_snapshot": {"source_file": SOURCE, "extractor_version": EXTRACTOR_VERSION}}
    store.record_plan(plan, source_file=SOURCE)
    store.record_proposals(plan["proposals"], plan_id=plan["plan_id"])
    mcp = FakeMcpAdapter(initial={TEST_PATH: NOTE})
    service = ReviewService(store, root, mcp.read)
    yield service, store, mcp, plan, source
    store._conn.close()


def accept(service, plan):
    packet = service.prepare(plan["plan_id"])
    assert packet["acceptance_blockers"] == []
    service.decide(packet["review_id"], "ACCEPT", reviewer="owner", reason="Compared sources and intended change")
    return packet["review_id"]


def test_prepare_shows_project_evidence_and_middle_section_diff_without_writes(setup):
    service, store, mcp, plan, _ = setup
    packet = service.prepare(plan["plan_id"])
    preview = packet["proposals"][0]
    assert packet["projects"] == [plan["proposals"][0]["entity"]]
    assert preview["provenance"]["source_file"] == SOURCE
    assert preview["reason"] and preview["evidence"]
    assert "+Reviewed fact." in preview["diff"] and " Past." in preview["diff"]
    assert mcp.files[TEST_PATH] == NOTE and mcp.calls == []
    assert service.prepare(plan["plan_id"])["review_id"] == packet["review_id"]
    assert store._conn.execute("SELECT count(*) FROM review_packets").fetchone()[0] == 1
    assert store._conn.execute("SELECT count(*) FROM transactions").fetchone()[0] == 0


def test_accept_reject_reaccept_preserves_history_and_never_writes(setup):
    service, store, mcp, plan, _ = setup
    rid = accept(service, plan)
    assert service.authorize_apply(plan["plan_id"], rid) == plan
    service.decide(rid, "REJECT", reviewer="owner", reason="Revoke approval")
    with pytest.raises(ReviewError, match="current accepted"):
        service.authorize_apply(plan["plan_id"], rid)
    service.decide(rid, "ACCEPT", reviewer="owner", reason="Reviewed again")
    assert [d["decision"] for d in service.history(plan["plan_id"])] == ["ACCEPT", "REJECT", "ACCEPT"]
    assert service.inspect(rid)["status"] == "ACCEPT"
    assert mcp.calls == [] and mcp.files[TEST_PATH] == NOTE


@pytest.mark.parametrize("change", ["source", "source_deleted", "ledger", "extractor", "canonical", "canonical_deleted", "plan", "origin"])
def test_context_changes_invalidate_approval(setup, change):
    service, store, mcp, plan, source = setup
    rid = accept(service, plan)
    if change == "source": source.write_text("An unprocessed edit")
    elif change == "source_deleted": source.unlink()
    elif change == "ledger": store.touch_seen(SOURCE, "changed-ledger")
    elif change == "extractor": store._conn.execute("UPDATE files SET extraction_version=0")
    elif change == "canonical": mcp.files[TEST_PATH] += "External edit"
    elif change == "canonical_deleted": del mcp.files[TEST_PATH]
    elif change == "origin": store._conn.execute("UPDATE plans SET origin='VALIDATION'")
    else:
        newer = deepcopy(plan); newer["plan_id"] = "newer-plan"
        store.record_plan(newer, source_file=SOURCE)
    assert service.inspect(rid)["status"] == "STALE"
    with pytest.raises(ReviewError): service.authorize_apply(plan["plan_id"], rid)
    with pytest.raises(ReviewError): service.decide(rid, "ACCEPT", reviewer="owner", reason="Reuse stale snapshot")
    assert mcp.calls == []


def test_read_failure_is_not_absence_and_rejection_still_works(setup):
    service, store, mcp, plan, _ = setup
    rid = accept(service, plan)
    def unavailable(path): raise OSError("private service error body")
    service.read = unavailable
    status = service.inspect(rid)
    assert status["status"] == "STALE"
    assert "CANONICAL_READ_UNAVAILABLE:" + TEST_PATH in status["current_issues"]
    assert "private service error body" not in json.dumps(status)
    service.decide(rid, "REJECT", reviewer="owner", reason="Revoke during outage")
    assert service.history(plan["plan_id"])[-1]["decision"] == "REJECT"
    with pytest.raises(ReviewError): service.authorize_apply(plan["plan_id"], rid)


@pytest.mark.parametrize("action", ["ESCALATE", "BLOCKED"])
def test_accept_cannot_promote_unresolved_claims(setup, action):
    service, store, mcp, plan, _ = setup
    unresolved = deepcopy(plan); unresolved["plan_id"] = "unresolved"
    unresolved["proposals"][0].update(action=action, current_content=None, requires_escalation=True,
        escalation_packet={"question": "Who made this claim?", "candidates": [{"source_excerpt": "Assistant suggestion"}]})
    store.record_plan(unresolved, source_file=SOURCE)
    packet = service.prepare("unresolved")
    assert packet["proposals"][0]["escalation_packet"]["candidates"]
    with pytest.raises(ReviewError): service.decide(packet["review_id"], "ACCEPT", reviewer="owner", reason="Blind acceptance")
    service.decide(packet["review_id"], "REJECT", reviewer="owner", reason="Needs clarification")
    assert store.get_plan("unresolved")["proposals"][0]["action"] == action and mcp.calls == []


def test_secret_redaction_covers_preview_metadata_history_and_old_note(setup):
    service, store, mcp, plan, _ = setup
    secret = "sk-ant-usr-" + "x" * 48
    changed = deepcopy(plan); changed["plan_id"] = "secret"
    p = changed["proposals"][0]
    p.update(reason=secret, evidence=[secret], proposed_content=secret,
             current_content=NOTE + secret, escalation_packet={"excerpt": secret})
    mcp.files[TEST_PATH] = p["current_content"]
    store.record_plan(changed, source_file=SOURCE)
    packet = service.prepare("secret")
    assert secret not in json.dumps(packet)
    assert packet["acceptance_blockers"]
    service.decide(packet["review_id"], "REJECT", reviewer=secret, reason=secret)
    assert secret not in json.dumps(service.history("secret"))
    for row in store._conn.execute("SELECT packet_json FROM review_packets"):
        assert secret not in row[0]


def test_list_is_paginated_filtered_and_does_not_read_mcp(setup):
    service, store, mcp, plan, _ = setup
    def forbidden(path): raise AssertionError("listing must not read MCP")
    service.read = forbidden
    assert service.list_plans(project=plan["proposals"][0]["entity"])["total"] == 1
    assert service.list_plans(project="unrelated")["total"] == 0
    assert service.list_plans(offset=1)["plans"] == []
    assert service.list_plans()["plans"][0]["freshness"] == "NOT_CHECKED"
    with pytest.raises(ReviewError): service.list_plans(limit=201)


def test_queue_omits_empty_plans_and_can_filter_recorded_decisions(setup):
    service, store, mcp, plan, _ = setup
    rid = accept(service, plan)
    assert service.list_plans(undecided=True)["total"] == 0
    assert service.list_plans()["plans"][0]["recorded_decision"] == "ACCEPT"
    empty = deepcopy(plan); empty["plan_id"] = "empty-plan"; empty["proposals"] = []
    store.record_plan(empty, source_file=SOURCE)
    assert service.list_plans()["total"] == 0
    assert service.list_plans(include_empty=True)["total"] == 1
    packet = service.prepare("empty-plan")
    assert "EMPTY_OR_INVALID_PLAN" in packet["acceptance_blockers"]
    with pytest.raises(ReviewError): service.decide(packet["review_id"], "ACCEPT", reviewer="owner", reason="Empty")


@pytest.mark.parametrize("kind", ["missing", "pending", "rejected", "stale"])
def test_operational_apply_refuses_without_current_acceptance_before_executor(setup, kind):
    service, store, mcp, plan, source = setup
    class Forbidden:
        def execute_plan(self, *a, **kw): raise AssertionError("must stop before executor")
    rid = None if kind == "missing" else service.prepare(plan["plan_id"])["review_id"]
    if kind in {"rejected", "stale"}:
        service.decide(rid, "ACCEPT", reviewer="owner", reason="Review")
        if kind == "rejected": service.decide(rid, "REJECT", reviewer="owner", reason="Revoke")
        else: source.write_text("Changed")
    result = phase8_runner.run_plan(plan["plan_id"], "APPLY", store=store,
        executor=Forbidden(), review_id=rid, review_service=service)
    assert result["error"] and not result["results"] and mcp.calls == []


def test_reviewed_apply_end_to_end_uses_real_enforcer_and_isolated_recovery(setup):
    service, store, mcp, plan, _ = setup
    rid = accept(service, plan)
    executor = CanonicalExecutor(store, enforcer=load_real_enforcer(), mcp_adapter=mcp)
    result = phase8_runner.run_plan(plan["plan_id"], "APPLY", store=store, executor=executor,
        review_id=rid, review_service=service)
    assert result["by_status"] == {"COMMITTED": 1}
    assert "Reviewed fact." in mcp.files[TEST_PATH]
    assert service.inspect(rid)["status"] == "STALE"
    assert store.get_plan(plan["plan_id"]) == plan
    assert store._conn.execute("SELECT count(*) FROM path_locks").fetchone()[0] == 0


def test_cli_missing_database_never_creates_one(tmp_path, capsys):
    missing = tmp_path / "missing.sqlite3"
    assert review_cli.main(["--db-path", str(missing), "list"]) == 2
    assert not missing.exists()
    assert "error" in json.loads(capsys.readouterr().out)
    assert phase8_runner.run_plan("missing", db_path=str(missing))["error"]
    assert not missing.exists()


def test_cli_inspect_accept_status_history_reject(setup, monkeypatch, capsys):
    service, store, mcp, plan, source = setup
    monkeypatch.setattr(review_cli, "ObsidianMCPAdapter", lambda **kwargs: mcp)
    prefix = ["--db-path", str(store.db_path), "--vault-root", str(source.parents[1])]
    assert review_cli.main(prefix + ["show", plan["plan_id"]]) == 0
    rid = json.loads(capsys.readouterr().out)["review_id"]
    assert review_cli.main(prefix + ["accept", rid, "--reviewer", "owner", "--reason", "Verified diff"]) == 0
    capsys.readouterr()
    assert review_cli.main(prefix + ["status", rid]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "ACCEPT"
    assert review_cli.main(prefix + ["reject", rid, "--reviewer", "owner", "--reason", "Revoke"]) == 0
    capsys.readouterr()
    assert review_cli.main(prefix + ["history", plan["plan_id"]]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 2
    assert mcp.calls == []


@pytest.mark.parametrize("change", ["source", "graph"])
def test_relationship_review_binds_all_recorded_supporting_sources(setup, change):
    service, store, mcp, plan, source = setup
    second = source.with_name("dependency.md")
    second.write_text("Additional supporting source")
    rel = "UsageOS/dependency.md"
    digest = hash_file(second)
    store.touch_seen(rel, digest)
    store.set_extraction_result(rel, extraction_status="COMPLETE", extracted_knowledge={},
        relationships=[], conflicts=[], escalation_packet=None, confidence="HIGH",
        extracted_content_hash=digest, extraction_version=EXTRACTOR_VERSION)
    relationship = store.upsert_relationship(RelationshipCandidate(plan["proposals"][0]["entity"],
        "DEPENDS_ON", "PostgreSQL", "IMPLEMENTED", "HIGH", source_files=[SOURCE, rel]), "ACTIVE", SOURCE)
    changed = deepcopy(plan); changed["plan_id"] = "relationship-review"
    changed["proposals"][0]["section"] = "Relationships"
    changed["proposals"][0]["current_content"] = NOTE.replace("## Notes", "## Relationships")
    mcp.files[TEST_PATH] = changed["proposals"][0]["current_content"]
    store.record_plan(changed, source_file=SOURCE)
    rid = accept(service, changed)
    if change == "source": second.write_text("Dependency is no longer supported")
    else: store.mark_relationship_for_review(relationship["fingerprint"], SOURCE, EXTRACTOR_VERSION)
    assert service.inspect(rid)["status"] == "STALE"


def test_batch_preview_advances_between_appends_and_preserves_other_section(setup):
    service, store, mcp, plan, _ = setup
    changed = deepcopy(plan); changed["plan_id"] = "batch-review"
    second = make_proposal(current_content=NOTE, proposed_content="Second reviewed fact.")
    second["provenance"]["source_file"] = SOURCE
    second["depends_on"] = [changed["proposals"][0]["proposal_id"]]
    changed["proposals"].append(second)
    store.record_plan(changed, source_file=SOURCE)
    packet = service.prepare(changed["plan_id"])
    assert packet["acceptance_blockers"] == []
    diff = packet["proposals"][1]["diff"]
    assert " Reviewed fact." in diff and "+Second reviewed fact." in diff
    assert " Past." in diff and mcp.files[TEST_PATH] == NOTE


@pytest.mark.parametrize("kind", ["source_escape", "canonical_escape", "wrong_plan", "missing_reviewer", "missing_reason"])
def test_review_cannot_bypass_paths_plan_identity_or_operator_fields(setup, kind, tmp_path):
    service, store, mcp, plan, source = setup
    if kind.endswith("escape"):
        outside = tmp_path / "outside.md"; outside.write_text("Outside the reviewed vault")
        if kind == "source_escape":
            source.unlink(); source.symlink_to(outside)
        else:
            canonical = service.root / TEST_PATH; canonical.parent.mkdir(parents=True)
            canonical.symlink_to(outside)
        packet = service.prepare(plan["plan_id"])
        assert packet["acceptance_blockers"]
        with pytest.raises(ReviewError): service.decide(packet["review_id"], "ACCEPT", reviewer="owner", reason="Try")
    elif kind == "wrong_plan":
        rid = accept(service, plan)
        with pytest.raises(ReviewError, match="another plan"): service.authorize_apply("different-plan", rid)
    else:
        packet = service.prepare(plan["plan_id"])
        with pytest.raises(ReviewError):
            service.decide(packet["review_id"], "ACCEPT", reviewer="" if kind == "missing_reviewer" else "owner",
                           reason="" if kind == "missing_reason" else "Checked")


def test_copied_review_cannot_authorize_a_different_vault(setup, tmp_path):
    service, store, mcp, plan, source = setup
    rid = accept(service, plan)
    other = tmp_path / "other-vault" / SOURCE
    other.parent.mkdir(parents=True); other.write_bytes(source.read_bytes())
    copied = ReviewService(store, other.parents[1], mcp.read)
    assert copied.inspect(rid)["status"] == "STALE"


@pytest.mark.parametrize("mode", ["DRY_RUN", "APPLY"])
def test_runner_execution_adapter_honors_the_reviewed_vault_configuration(setup, monkeypatch, mode):
    service, store, mcp, plan, source = setup
    rid = accept(service, plan) if mode == "APPLY" else None
    roots = []
    def adapter(**kwargs):
        roots.append(kwargs["vault_root"])
        return mcp
    class Executor:
        def __init__(self, supplied_store, **kwargs):
            assert supplied_store is store and kwargs["mcp_adapter"] is mcp
        def execute_plan(self, supplied_plan, **kwargs):
            assert supplied_plan == plan
            return [{"status": "DRY_RUN_VALIDATED"}]
    monkeypatch.setattr(phase8_runner, "ObsidianMCPAdapter", adapter)
    monkeypatch.setattr(phase8_runner, "CanonicalExecutor", Executor)
    root = str(source.parents[1])
    result = phase8_runner.run_plan(plan["plan_id"], mode, store=store,
        review_id=rid, review_service=service, vault_root=root)
    assert not result.get("error") and roots == [root] and mcp.calls == []


@pytest.mark.parametrize("mode", ["PLAN_ONLY", "INVALID"])
def test_nonexecuting_runner_modes_never_initialize_mcp(setup, monkeypatch, mode):
    service, store, mcp, plan, source = setup
    def forbidden(**kwargs): raise AssertionError("must not initialize MCP or read credentials")
    monkeypatch.setattr(phase8_runner, "ObsidianMCPAdapter", forbidden)
    result = phase8_runner.run_plan(plan["plan_id"], mode, store=store, vault_root=str(source.parents[1]))
    assert result["by_status"] == {"PLAN_ONLY" if mode == "PLAN_ONLY" else "VALIDATION_FAILED": 1}
    assert mcp.calls == []


def test_real_pipeline_plan_can_be_inspected_accepted_and_applied_in_isolation(setup, monkeypatch):
    service, store, mcp, _, source = setup
    source.write_text("UsageOS is a FastAPI application.\n")
    store.touch_seen(SOURCE, hash_file(source))
    target = canonical_path_for_entity("UsageOS")
    mcp.files[target] = "# UsageOS\n## Relationships\nExisting relationship notes.\n## History\nPast.\n"
    monkeypatch.setattr(pipeline, "CANONICAL_READER", mcp.read)
    pipeline.handle_file(source, SOURCE, "changed", store)
    row = store._conn.execute("SELECT plan_id FROM plans WHERE source_file=? ORDER BY rowid DESC LIMIT 1", (SOURCE,)).fetchone()
    plan = store.get_plan(row[0])
    assert plan["proposals"] and all(p["action"] == "ADD_RELATIONSHIP" for p in plan["proposals"])
    rid = accept(service, plan)
    executor = CanonicalExecutor(store, enforcer=load_real_enforcer(), mcp_adapter=mcp)
    result = phase8_runner.run_plan(plan["plan_id"], "APPLY", store=store, executor=executor,
                                    review_id=rid, review_service=service)
    assert result["by_status"] == {"COMMITTED": 1}
    assert "FastAPI" in mcp.files[target] and mcp.files[target].endswith("## History\nPast.\n")
