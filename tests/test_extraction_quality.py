import json

import pytest

from freya.canonical_executor import CanonicalExecutor
from freya.canonical_planner import build_plan, plan_relationship
from freya.knowledge_extractor import EXTRACTOR_VERSION, extract_knowledge
import freya.pipeline as pipeline
from freya.relationship_engine import RelationshipCandidate, facts_to_candidates
from freya.state_store import FreyaStateStore, hash_file
from test_layer8_canonical_executor import FakeMcpAdapter, make_proposal, persist


@pytest.mark.parametrize("entity,text", [
    ("ClipOS", "Preserve distinct source tracks for final mixes."),
    ("ClipOS", "Test a silent section, mixed audio tracks and a failed download."),
    ("ClipOS", "Support OBS-style MKV/multiple audio tracks through probing and optional remuxing, with original files preserved."),
    ("ClipOS", "Mix explicitly selected audio tracks with gain/limiting, preserve delayed-audio timing, and provide silent AAC when no tracks are selected."),
    ("ClipOS", "Preserve separate tracks for export; explicitly named game/desktop plus mic defaults mix game at 0.5 gain and voice at 1.0."),
    ("PersonaOS", "Proposed session state tracks contact, local turn IDs, revision, observation time, completeness and role evidence."),
    ("ClipOS", "This is an implementation roadmap; application changes have not started."),
    ("ClipOS", "The updated delivery order is 1 → 2 → 4 → 5 → 6."),
    ("ClipOS", "Upgrade pinned RQ 2.0.0 → 2.6.1 and redis-py 6.0.0 → 7.1.0."),
    ("ClipOS", "OtherProject is a Python application using PostgreSQL."),
    ("ClipOS", "OtherProject runs as a Python script on ATLAS."),
    ("UsageOS", "UsageOS tracks for final mixes."),
    ("UsageOS", "UsageOS is a productivity app."),
    ("ClipOS", "OtherProject runs on ATLAS."),
    ("ClipOS", "OtherProject is hosted on ATLAS."),
    ("ClipOS", "OtherProject depends on PostgreSQL."),
    ("UsageOS", "Depends on PostgreSQL for storage."),
])
def test_ambiguous_prose_only_produces_review_proposals(entity, text):
    result = extract_knowledge(entity, "notes.md", "hash", text, "documentation")
    assert result.facts == []
    assert facts_to_candidates(result.facts) == []
    assert result.status == "NEEDS_REVIEW"
    assert result.review_candidates
    plan = build_plan("review", [], [], "notes.md", origin="PRODUCTION",
                      review_candidates=result.review_candidates)
    assert all(p["action"] == "ESCALATE" and p["proposed_content"] == "" for p in plan["proposals"])
    assert plan["summary"] == {"ESCALATE": 1}
    assert len(plan["proposals"][0]["escalation_packet"]["candidates"]) == len(result.review_candidates)


@pytest.mark.parametrize("text,predicate,obj", [
    ("UsageOS tracks Claude usage.", "PURPOSE", "Claude usage"),
    ("- **UsageOS** tracks Claude usage.", "PURPOSE", "Claude usage"),
    ("[[UsageOS]] is a FastAPI + React application using PostgreSQL.", "IMPLEMENTED_AS", "FastAPI"),
    ("UsageOS runs as a Python script on ATLAS.", "IMPLEMENTED_AS", "Python"),
])
def test_clear_project_claims_are_preserved(text, predicate, obj):
    result = extract_knowledge("UsageOS", "notes.md", "hash", text, "documentation")
    assert any(f["predicate"] == predicate and f["object"] == obj for f in result.facts)
    assert result.review_candidates == []


def test_mixed_valid_and_ambiguous_claims_are_separated():
    result = extract_knowledge("UsageOS", "notes.md", "hash",
                               "UsageOS tracks Claude usage. Preserve source tracks for export.", "documentation")
    assert len(result.facts) == 1
    assert len(result.review_candidates) == 1
    plan = build_plan("mixed", result.facts, [], "notes.md", origin="PRODUCTION",
                      canonical_reader=lambda path: "# UsageOS\n", review_candidates=result.review_candidates)
    assert plan["summary"] == {"APPEND": 1, "ESCALATE": 1}


def test_review_content_is_redacted():
    result = extract_knowledge("ClipOS", "notes.md", "hash",
                               "Audio tracks for api_key=sk-abcdefghijklmnopqrstuvwx.", "documentation")
    assert "sk-abcdefghijklmnopqrstuvwx" not in json.dumps(result.to_dict())


def test_archived_conversation_claims_require_authorship_review():
    result = extract_knowledge("UsageOS", "Claude Data/UsageOS/chat.md", "hash",
                               "UsageOS tracks Claude usage. We plan to a file.", "documentation")
    assert result.facts == []
    assert result.status == "NEEDS_REVIEW"
    assert {c["reason"] for c in result.review_candidates} == {"UNVERIFIED_TRANSCRIPT_AUTHORSHIP"}


def test_reviews_are_grouped_without_losing_distinct_objects():
    text = "This is a whimsical + imaginary app."
    result = extract_knowledge("UsageOS", "notes.md", "hash", text, "documentation")
    assert len(result.review_candidates) == 2
    candidates = result.review_candidates * 2
    plan = build_plan("review", [], [], "notes.md", origin="PRODUCTION", review_candidates=candidates)
    assert len(plan["proposals"]) == 1
    assert len(plan["proposals"][0]["escalation_packet"]["candidates"]) == 2


def test_superseded_graph_record_cannot_be_rendered_as_current():
    row = {"source_entity": "UsageOS", "rel_type": "USES", "target": "n8n", "status": "SUPERSEDED",
           "temporal_status": "IMPLEMENTED", "confidence": "MEDIUM", "source_files": ["notes.md"],
           "evidence": [{"evidence_type": "USER_STATEMENT"}]}
    proposal = plan_relationship(row, canonical_reader=lambda path: "# UsageOS\nUses n8n.\n")
    assert proposal.action == "MARK_SUPERSEDED"
    assert proposal.temporal_state == "SUPERSEDED"
    assert "[SUPERSEDED," in proposal.proposed_content


def test_rule_upgrade_reprocesses_same_bytes_once_and_preserves_review(tmp_path, monkeypatch):
    store = FreyaStateStore(str(tmp_path / "state.sqlite3"))
    rel = "UsageOS/README.md"
    path = tmp_path / rel
    path.parent.mkdir()
    path.write_text("UsageOS tracks Claude usage. Preserve source tracks for export.")
    sha = hash_file(path)
    store.touch_seen(rel, sha)
    monkeypatch.setattr(pipeline, "CANONICAL_READER", lambda path: "# UsageOS\n")
    pipeline.handle_file(path, rel, "changed", store)
    store._conn.execute("UPDATE files SET extraction_version=1 WHERE path=?", (rel,))
    store._conn.commit()
    pipeline.handle_file(path, rel, "changed", store)
    record = store.get(rel)
    assert record.extraction_version == EXTRACTOR_VERSION
    assert len(record.extracted_knowledge["facts"]) == 1  # old fingerprint did not hide it
    assert record.escalation_packet["reason"] == "AMBIGUOUS_EXTRACTION"
    assert len(record.extracted_knowledge["review_candidates"]) == 1
    plan_count = store._conn.execute("SELECT count(*) FROM plans").fetchone()[0]
    pipeline.handle_file(path, rel, "changed", store)
    assert store._conn.execute("SELECT count(*) FROM plans").fetchone()[0] == plan_count
    assert store.get(rel).escalation_packet == record.escalation_packet


@pytest.mark.parametrize("mode", ["DRY_RUN", "APPLY"])
def test_historical_plan_cannot_execute_after_its_source_is_upgraded(tmp_path, mode):
    store = FreyaStateStore(str(tmp_path / "state.sqlite3"))
    proposal = make_proposal()
    persist(store, proposal)
    source = proposal["canonical_path"]
    store.touch_seen(source, "hash")
    store._conn.execute("UPDATE files SET extraction_version=? WHERE path=?", (EXTRACTOR_VERSION, source))
    store._conn.commit()
    mcp = FakeMcpAdapter()
    executor = CanonicalExecutor(store, mcp_adapter=mcp)
    result = executor.execute_proposal(proposal, mode=mode)
    assert result["status"] == "STALE"
    assert result["reason"] == "OUTDATED_EXTRACTOR_VERSION"
    assert mcp.calls == []
    # Altering caller-supplied metadata cannot bypass persisted inputs.
    plan = store.get_plan("plan-test")
    plan["input_snapshot"] = {"extractor_version": EXTRACTOR_VERSION}
    assert executor.execute_plan(plan, mode=mode)[0]["status"] == "STALE"


def test_rule_upgrade_withdraws_graph_claim_without_deleting_evidence(tmp_path, monkeypatch):
    store = FreyaStateStore(str(tmp_path / "state.sqlite3"))
    rel = "UsageOS/README.md"
    path = tmp_path / rel
    path.parent.mkdir()
    path.write_text("This is an implementation roadmap; application changes have not started.")
    store.touch_seen(rel, hash_file(path))
    monkeypatch.setattr(pipeline, "CANONICAL_READER", None)
    pipeline.handle_file(path, rel, "changed", store)
    old = store.upsert_relationship(RelationshipCandidate(
        "UsageOS", "IMPLEMENTED_AS", "implementation roadmap;", "IMPLEMENTED", "MEDIUM",
        evidence=[{"source_excerpt": "legacy extraction"}]), "ACTIVE", source_path=rel)
    store._conn.execute("UPDATE files SET extraction_version=1 WHERE path=?", (rel,))
    store._conn.commit()
    pipeline.handle_file(path, rel, "changed", store)
    row = store.get_relationship_by_fingerprint(old["fingerprint"])
    assert row["status"] == "NEEDS_REVIEW"
    assert row["evidence"] == old["evidence"]
    assert row["source_files"] == old["source_files"]
    assert store.get_active_relationships_for_source("UsageOS") == []
    assert plan_relationship(row).action == "ESCALATE"


@pytest.mark.parametrize("reviewed,supports,expected", [(False, False, "ACTIVE"),
                                                       (True, True, "ACTIVE"),
                                                       (True, False, "NEEDS_REVIEW")])
def test_graph_review_waits_for_all_sources_and_keeps_corroboration(tmp_path, reviewed, supports, expected):
    store = FreyaStateStore(str(tmp_path / "state.sqlite3"))
    candidate = RelationshipCandidate("UsageOS", "IMPLEMENTED_AS", "Python", "IMPLEMENTED", "MEDIUM")
    row = store.upsert_relationship(candidate, "ACTIVE", source_path="first.md")
    store.confirm_relationship(row["fingerprint"], candidate, source_path="second.md")
    for source, version, facts in [
        ("first.md", EXTRACTOR_VERSION, []),
        ("second.md", EXTRACTOR_VERSION if reviewed else 1,
         [{"subject": "UsageOS", "predicate": "IMPLEMENTED_AS", "object": "Python",
           "temporal_status": "IMPLEMENTED", "confidence": "MEDIUM"}] if supports else []),
    ]:
        store.touch_seen(source, "hash")
        store._conn.execute("UPDATE files SET extraction_version=?, extracted_knowledge=? WHERE path=?",
                            (version, json.dumps({"observed_facts": facts}), source))
    store._conn.commit()
    pipeline._review_previous_graph_evidence("first.md", ["UsageOS"], store)
    assert store.get_relationship_by_fingerprint(row["fingerprint"])["status"] == expected
