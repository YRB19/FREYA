"""Candidate choices stay distinct from source authorship and write approval."""
from copy import deepcopy
import json

import pytest

from freya import pipeline, phase8_runner, review_cli
from freya.candidates import CandidateService
from freya.canonical_executor import CanonicalExecutor
from freya.entity_resolver import canonical_path_for_entity
from freya.review import ReviewService, ReviewError
from freya.state_store import FreyaStateStore, hash_file
from enforcer_support import load_real_enforcer
from test_layer8_canonical_executor import FakeMcpAdapter


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    root = tmp_path / "vault"
    rel = "ChatGPT Data/UsageOS/chat.md"
    source = root / rel
    source.parent.mkdir(parents=True)
    source.write_text("UsageOS depends on PostgreSQL.\nUsageOS runs on ATLAS.\n")
    store = FreyaStateStore(tmp_path / "state.sqlite3")
    store.touch_seen(rel, hash_file(source))
    path = canonical_path_for_entity("UsageOS")
    note = "# UsageOS\n## Decisions\nExisting decisions.\n## History\nPast.\n"
    mcp = FakeMcpAdapter(initial={path: note})
    monkeypatch.setattr(pipeline, "CANONICAL_READER", mcp.read)
    pipeline.handle_file(source, rel, "changed", store)
    pid = store._conn.execute("SELECT plan_id FROM plans ORDER BY rowid DESC LIMIT 1").fetchone()[0]
    reviews = ReviewService(store, root, mcp.read)
    packet = reviews.prepare(pid)
    candidates = CandidateService(reviews)
    items = candidates.list(packet["review_id"])["candidates"]
    assert len(items) == 2
    yield candidates, reviews, store, mcp, packet["review_id"], items, source, path
    store._conn.close()


def decide(fixture, index, action="CLARIFY", statement="Use PostgreSQL for the UsageOS database."):
    candidates, _, _, _, rid, items, _, _ = fixture
    return candidates.decide(rid, items[index]["candidate_id"], action, reviewer="owner", reason="Verified intended project decision",
                             statement=statement if action == "CLARIFY" else None)


def resolved(fixture):
    candidates, _, _, _, rid, _, _, _ = fixture
    decide(fixture, 0)
    decide(fixture, 1, "DISMISS")
    return candidates.replan(rid)["plan_id"]


def approve(reviews, pid):
    packet = reviews.prepare(pid)
    assert packet["acceptance_blockers"] == []
    reviews.decide(packet["review_id"], "ACCEPT", reviewer="owner", reason="Checked complete derived diff")
    return packet["review_id"]


def test_full_pipeline_clarification_requires_separate_approval_then_applies_only_decision(fixture):
    candidates, reviews, store, mcp, root_id, _, source, path = fixture
    original = store.get_plan(reviews._load(root_id)["plan_id"])
    original_source = source.read_bytes()
    pid = resolved(fixture)
    plan = store.get_plan(pid)
    assert plan["summary"] == {"APPEND": 1}
    p = plan["proposals"][0]
    assert p["section"] == "Decisions" and p["temporal_state"] == "DECIDED"
    assert p["provenance"]["evidence_classification"] == "USER_ACCEPTANCE"
    assert "IMPLEMENTED" not in p["proposed_content"] and "Operator Clarification" in p["proposed_content"]
    assert store.get_plan(original["plan_id"]) == original and source.read_bytes() == original_source
    assert store.get(str(source.relative_to(reviews.root))).extracted_knowledge["facts"] == []
    assert store._conn.execute("SELECT count(*) FROM relationships").fetchone()[0] == 0
    assert mcp.calls == []
    assert phase8_runner.run_plan(pid, "APPLY", store=store)["error"]
    rid = approve(reviews, pid)
    executor = CanonicalExecutor(store, enforcer=load_real_enforcer(), mcp_adapter=mcp)
    result = phase8_runner.run_plan(pid, "APPLY", store=store, executor=executor,
                                    review_id=rid, review_service=reviews)
    assert result["by_status"] == {"COMMITTED": 1}
    assert "Use PostgreSQL for the UsageOS database." in mcp.files[path]
    assert mcp.files[path].endswith("## History\nPast.\n") and source.read_bytes() == original_source


def test_unresolved_candidates_remain_blocked_and_original_group_is_immutable(fixture):
    candidates, reviews, store, mcp, rid, items, _, _ = fixture
    original = deepcopy(store.get_plan(reviews._load(rid)["plan_id"]))
    decide(fixture, 0)
    pid = candidates.replan(rid)["plan_id"]
    packet = reviews.prepare(pid)
    assert packet["candidate_resolution"]["review_id"] == rid
    assert store.get_plan(pid)["summary"] == {"ESCALATE": 1, "APPEND": 1}
    assert len(next(p for p in packet["proposals"] if p["action"] == "ESCALATE")["escalation_packet"]["candidates"]) == 1
    with pytest.raises(ReviewError): reviews.decide(packet["review_id"], "ACCEPT", reviewer="owner", reason="Try")
    assert store.get_plan(original["plan_id"]) == original and mcp.calls == []
    with pytest.raises(ReviewError, match="original candidate"):
        candidates.list(packet["review_id"])


def test_dismiss_all_closes_queue_without_a_write_or_source_change(fixture):
    candidates, reviews, store, mcp, rid, _, source, path = fixture
    old = source.read_bytes()
    decide(fixture, 0, "DISMISS"); decide(fixture, 1, "DISMISS")
    result = candidates.replan(rid)
    assert result["summary"] == {} and store.get_plan(result["plan_id"])["proposals"] == []
    assert reviews.list_plans()["total"] == 0
    assert source.read_bytes() == old and mcp.calls == []


@pytest.mark.parametrize("action", ["DISMISS", "REVOKE", "CLARIFY"])
def test_later_candidate_choice_invalidates_accepted_derived_plan(fixture, action):
    candidates, reviews, store, mcp, root_id, _, _, _ = fixture
    pid = resolved(fixture)
    rid = approve(reviews, pid)
    decide(fixture, 0, action, "Use SQLite for the UsageOS database.")
    assert reviews.inspect(rid)["status"] == "STALE"
    with pytest.raises(ReviewError): reviews.authorize_apply(pid, rid)
    refreshed = reviews.prepare(pid)
    with pytest.raises(ReviewError): reviews.decide(refreshed["review_id"], "ACCEPT", reviewer="owner", reason="Cannot renew revoked content")
    result = candidates.replan(root_id)
    assert result["plan_id"] != pid and mcp.calls == []
    assert len(candidates.history(root_id)) == 3


def test_retry_is_idempotent_and_later_revision_rebuilds_from_original_candidates(fixture):
    candidates, reviews, store, mcp, rid, _, _, _ = fixture
    first = decide(fixture, 0)
    assert decide(fixture, 0) == {"decision_id": first["decision_id"], "replayed": True, "effect": "No canonical writes."}
    decide(fixture, 1, "DISMISS")
    plan = candidates.replan(rid)
    count = store._conn.execute("SELECT count(*) FROM plans").fetchone()[0]
    seen = list(store._conn.execute("SELECT fingerprint,seen_count FROM proposals ORDER BY fingerprint"))
    assert candidates.replan(rid)["plan_id"] == plan["plan_id"]
    assert store._conn.execute("SELECT count(*) FROM plans").fetchone()[0] == count
    assert list(store._conn.execute("SELECT fingerprint,seen_count FROM proposals ORDER BY fingerprint")) == seen
    decide(fixture, 0, "REVOKE")
    updated = store.get_plan(candidates.replan(rid)["plan_id"])
    assert updated["summary"] == {"ESCALATE": 1}
    assert candidates.list(rid, undecided=True)["total"] == 1


@pytest.mark.parametrize("change", ["source", "ledger", "canonical", "absence", "unavailable", "new_plan", "version", "origin"])
def test_changed_or_unavailable_context_cannot_clarify_or_replan(fixture, change):
    candidates, reviews, store, mcp, rid, _, source, path = fixture
    decide(fixture, 0)
    if change == "source": source.write_text("Changed source")
    elif change == "ledger": store.touch_seen(str(source.relative_to(reviews.root)), "different")
    elif change == "canonical": mcp.files[path] += "External edit"
    elif change == "absence": del mcp.files[path]
    elif change == "unavailable":
        def failure(path): raise OSError("private service response")
        reviews.read = failure
    elif change == "version": store._conn.execute("UPDATE files SET extraction_version=0")
    elif change == "origin": store._conn.execute("UPDATE plans SET origin='VALIDATION'")
    else:
        old = store.get_plan(reviews._load(rid)["plan_id"]); old["plan_id"] = "unrelated-new-plan"
        store.record_plan(old, source_file=str(source.relative_to(reviews.root)))
    with pytest.raises(ReviewError): decide(fixture, 1)
    with pytest.raises(ReviewError): candidates.replan(rid)
    decide(fixture, 0, "REVOKE")  # revocation/history remain available during outages
    assert candidates.history(rid)[-1]["action"] == "REVOKE" and mcp.calls == []


@pytest.mark.parametrize("statement", [None, "", "x" * 2001, "first\nsecond", "unsafe\x00control", "one\u2028two", "one\rnext", "sk-ant-usr-" + "x" * 48])
def test_invalid_or_secret_operator_statements_never_enter_decisions(fixture, statement):
    candidates, _, store, _, rid, items, _, _ = fixture
    with pytest.raises(ReviewError):
        candidates.decide(rid, items[0]["candidate_id"], "CLARIFY", reviewer="owner", reason="Try", statement=statement)
    assert candidates.history(rid) == []


def test_candidate_identity_and_operator_fields_are_required(fixture):
    candidates, _, _, _, rid, items, _, _ = fixture
    for kw in ({"candidate_id": "forged", "reviewer": "owner", "reason": "Why"},
               {"candidate_id": items[0]["candidate_id"], "reviewer": "", "reason": "Why"},
               {"candidate_id": items[0]["candidate_id"], "reviewer": "owner", "reason": ""}):
        with pytest.raises(ReviewError): candidates.decide(rid, action="DISMISS", **kw)
    with pytest.raises(ReviewError): candidates.replan(rid)
    with pytest.raises(ReviewError): candidates.list(rid, limit=201)


def test_equal_clarifications_deduplicate_without_losing_candidate_links(fixture):
    candidates, _, store, _, rid, _, _, _ = fixture
    decide(fixture, 0); decide(fixture, 1)
    plan = store.get_plan(candidates.replan(rid)["plan_id"])
    assert plan["summary"] == {"APPEND": 1}
    assert len(plan["proposals"][0]["provenance"]["candidate_decisions"]) == 2


def test_candidate_catalog_and_history_need_no_mcp_and_redact_audit_text(fixture):
    candidates, reviews, _, _, rid, _, _, _ = fixture
    def forbidden(path): raise AssertionError("listing must not read MCP")
    reviews.read = forbidden
    secret = "sk-ant-usr-" + "x" * 48
    items = candidates.list(rid, limit=1, offset=1)
    assert items["total"] == 2 and len(items["candidates"]) == 1
    candidates.decide(rid, items["candidates"][0]["candidate_id"], "DISMISS", reviewer=secret, reason=secret)
    assert secret not in json.dumps(candidates.history(rid))


def test_cli_candidate_workflow_and_statement_file_validation(fixture, monkeypatch, capsys, tmp_path):
    candidates, reviews, store, mcp, rid, items, source, _ = fixture
    monkeypatch.setattr(review_cli, "ObsidianMCPAdapter", lambda **kwargs: mcp)
    prefix = ["--db-path", str(store.db_path), "--vault-root", str(reviews.root)]
    assert review_cli.main(prefix + ["candidates", rid]) == 0
    assert json.loads(capsys.readouterr().out)["total"] == 2
    statement = tmp_path / "statement.txt"; statement.write_text("Use PostgreSQL for the UsageOS database.\n")
    assert review_cli.main(prefix + ["clarify", rid, items[0]["candidate_id"], "--statement-file", str(statement),
                                   "--reviewer", "owner", "--reason", "My decision"]) == 0
    capsys.readouterr()
    assert review_cli.main(prefix + ["dismiss", rid, items[1]["candidate_id"], "--reviewer", "owner", "--reason", "Incidental claim"]) == 0
    capsys.readouterr()
    assert review_cli.main(prefix + ["replan", rid]) == 0
    assert json.loads(capsys.readouterr().out)["summary"] == {"APPEND": 1}
    assert review_cli.main(prefix + ["candidate-history", rid]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 2
    statement.write_bytes(b"x" * 8193)
    assert review_cli.main(prefix + ["clarify", rid, items[0]["candidate_id"], "--statement-file", str(statement),
                                   "--reviewer", "owner", "--reason", "Invalid"]) == 2
    assert "8192" in json.loads(capsys.readouterr().out)["error"] and mcp.calls == []


def test_revoke_all_restores_unresolved_candidates_in_a_fresh_plan(fixture):
    candidates, _, store, _, rid, _, _, _ = fixture
    resolved(fixture)
    decide(fixture, 0, "REVOKE"); decide(fixture, 1, "REVOKE")
    plan = store.get_plan(candidates.replan(rid)["plan_id"])
    assert plan["summary"] == {"ESCALATE": 1}
    assert len(plan["proposals"][0]["escalation_packet"]["candidates"]) == 2
    assert candidates.list(rid, undecided=True)["total"] == 2


def test_dismissing_an_unresolved_prerequisite_cannot_satisfy_a_dependency(fixture):
    candidates, reviews, store, _, rid, _, source, _ = fixture
    plan = store.get_plan(reviews._load(rid)["plan_id"])
    dependent = deepcopy(plan["proposals"][0]); dependent["proposal_id"] = dependent["fingerprint"] = "dependent"
    dependent["action"] = "NO_CHANGE"; dependent["escalation_packet"] = None
    dependent["requires_escalation"] = False; dependent["depends_on"] = [plan["proposals"][0]["proposal_id"]]
    plan["plan_id"] = "dependency-plan"; plan["proposals"].append(dependent)
    store.record_plan(plan, source_file=str(source.relative_to(reviews.root)))
    review = reviews.prepare(plan["plan_id"])
    for item in candidates.list(review["review_id"])["candidates"]:
        candidates.decide(review["review_id"], item["candidate_id"], "DISMISS", reviewer="owner", reason="Discard")
    with pytest.raises(ReviewError, match="dependencies"):
        candidates.replan(review["review_id"])


@pytest.mark.parametrize("when", ["planner_read", "final_check"])
def test_read_failure_or_external_edit_during_replanning_creates_no_plan(fixture, when):
    candidates, reviews, store, mcp, rid, _, _, path = fixture
    decide(fixture, 0); decide(fixture, 1, "DISMISS")
    count = store._conn.execute("SELECT count(*) FROM plans").fetchone()[0]
    read = reviews.read
    calls = 0
    def racing_read(target):
        nonlocal calls
        calls += 1
        if when == "planner_read" and calls == 2:
            raise OSError("private response sk-ant-usr-" + "x" * 48)
        if when == "final_check" and calls == 3:
            mcp.files[path] += "External edit"
        return read(target)
    reviews.read = racing_read
    with pytest.raises(ReviewError) as exc:
        candidates.replan(rid)
    assert "private response" not in str(exc.value)
    assert store._conn.execute("SELECT count(*) FROM plans").fetchone()[0] == count and mcp.calls == []


def test_concurrent_identical_replan_reuses_the_winning_immutable_plan(fixture, monkeypatch):
    candidates, _, store, _, rid, _, _, _ = fixture
    decide(fixture, 0); decide(fixture, 1, "DISMISS")
    record = store.record_plan
    def save_first(plan, **kwargs):
        winner = deepcopy(plan); winner["generated_at"] += 1
        record(winner, **kwargs)
        record(plan, **kwargs)  # normal immutable-record collision
    monkeypatch.setattr(store, "record_plan", save_first)
    result = candidates.replan(rid)
    assert result["replayed"]
    assert store.get_plan(result["plan_id"])["summary"] == {"APPEND": 1}


def test_late_derived_save_cannot_hide_an_intervening_unrelated_source_plan(fixture):
    candidates, reviews, store, _, rid, _, source, _ = fixture
    child = store.get_plan(resolved(fixture))
    newer = deepcopy(child); newer["plan_id"] = "new-source-plan"
    del newer["input_snapshot"]["candidate_resolution"]
    rel = str(source.relative_to(reviews.root))
    store.record_plan(newer, source_file=rel)
    late = deepcopy(child); late["plan_id"] = "late-concurrent-derived-save"
    store.record_plan(late, source_file=rel)
    packet = reviews.prepare(late["plan_id"])
    with pytest.raises(ReviewError): reviews.decide(packet["review_id"], "ACCEPT", reviewer="owner", reason="Cannot hide source replan")
    with pytest.raises(ReviewError, match="newer unrelated"):
        candidates.replan(rid)
