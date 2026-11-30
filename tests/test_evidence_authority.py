import pytest
import json

from freya.knowledge_extractor import EXTRACTOR_VERSION, extract_knowledge
from freya.pipeline import _run_relationship_engine
from freya.relationship_engine import RelationshipCandidate, evaluate_candidate
from freya.state_store import FreyaStateStore


def candidate(rel_type="DEPENDS_ON", target="PostgreSQL", confidence="HIGH", temporal="IMPLEMENTED"):
    return RelationshipCandidate("UsageOS", rel_type, target, temporal, confidence,
                                 evidence=[{"source_excerpt": "UsageOS depends on " + target}])


@pytest.fixture
def store(tmp_path):
    result = FreyaStateStore(tmp_path / "state.sqlite3")
    yield result
    result._conn.close()


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("temporal", ["IMPLEMENTED", "HISTORICAL"])
def test_low_confidence_never_confirms_supersedes_or_adds(store, existing, temporal):
    old = store.upsert_relationship(candidate(), "ACTIVE", "first.md")
    proposed = candidate(confidence="LOW", temporal=temporal)
    result = evaluate_candidate(proposed, old if existing else None, [old])
    assert result.action == "NEEDS_REVIEW"
    assert store.get_relationship_by_fingerprint(old["fingerprint"]) == old
    with pytest.raises(ValueError, match="confidence"):
        store.confirm_relationship(old["fingerprint"], proposed, "untrusted.md")
    with pytest.raises(ValueError, match="confidence"):
        store.upsert_relationship(proposed, "ACTIVE", "untrusted.md")


def test_low_historical_evidence_cannot_supersede_through_pipeline(store):
    old = store.upsert_relationship(candidate("ORCHESTRATED_BY", "n8n"), "ACTIVE", "architecture.md")
    facts = [{"subject": "UsageOS", "predicate": "PREVIOUSLY_USED", "object": "n8n",
              "temporal_status": "HISTORICAL", "confidence": "LOW", "evidence_type": "HISTORICAL_STATE"}]
    assert _run_relationship_engine("uncertain.md", facts, store) == []
    assert store.get_relationship_by_fingerprint(old["fingerprint"]) == old


@pytest.mark.parametrize("rel_type", ["USES", "DEPENDS_ON"])
def test_multiple_dependencies_coexist(store, rel_type):
    first = candidate(rel_type)
    old = store.upsert_relationship(first, "ACTIVE", "architecture.md")
    second = candidate(rel_type, "Redis")
    assert evaluate_candidate(second, None, [old]).action == "ADD"
    store.upsert_relationship(second, "ACTIVE", "architecture.md")
    assert len(store.get_active_relationships_for_source("UsageOS")) == 2


def test_single_runtime_conflict_remains_reviewable(store):
    old = store.upsert_relationship(candidate("RUNS_ON", "ATLAS"), "ACTIVE", "first.md")
    assert evaluate_candidate(candidate("RUNS_ON", "n8n"), None, [old]).action == "CONFLICT"


@pytest.mark.parametrize("temporal", ["PROPOSED", "HISTORICAL", "UNKNOWN"])
def test_noncurrent_statement_does_not_confirm_current_edge(store, temporal):
    old = store.upsert_relationship(candidate(), "ACTIVE", "first.md")
    assert evaluate_candidate(candidate(temporal=temporal), old, [old]).action == "NEEDS_REVIEW"


def test_source_versions_are_retained_without_inflating_confirmations(store):
    p = candidate()
    store.touch_seen("first.md", "version-1")
    old = store.upsert_relationship(p, "ACTIVE", "first.md")
    for _ in range(3):
        store.confirm_relationship(old["fingerprint"], p, "first.md")
    row = store.get_relationship_by_fingerprint(old["fingerprint"])
    assert row["confirm_count"] == 1 and len(row["evidence"]) == 1
    assert store._conn.execute("SELECT count(*) FROM relationship_observations").fetchone()[0] == 1
    store.touch_seen("first.md", "version-2")
    store.confirm_relationship(old["fingerprint"], p, "first.md")
    store.touch_seen("second.md", "independent-version")
    store.confirm_relationship(old["fingerprint"], p, "second.md")
    row = store.get_relationship_by_fingerprint(old["fingerprint"])
    assert row["confirm_count"] == 2
    assert len(row["evidence"]) == 1
    versions = store._conn.execute("SELECT source_hash FROM relationship_observations ORDER BY source_hash").fetchall()
    assert [r[0] for r in versions] == ["independent-version", "version-1", "version-2"]


def test_reactivation_preserves_original_evidence(store):
    old = store.upsert_relationship(candidate(confidence="MEDIUM"), "ACTIVE", "first.md")
    store.mark_relationship_for_review(old["fingerprint"], "first.md", EXTRACTOR_VERSION)
    p = candidate()
    p.evidence = [{"source_excerpt": "Independent confirmed implementation."}]
    restored = store.upsert_relationship(p, "ACTIVE", "second.md")
    assert restored["source_files"] == ["first.md", "second.md"]
    assert len(restored["evidence"]) == 2
    assert restored["confirm_count"] == 2


@pytest.mark.parametrize("path", ["ChatGPT Data/UsageOS/chat.md", "nested/CHATGPT DATA/UsageOS/chat.md",
                                  "Claude Data/UsageOS/chat.md", "ChatGPT Data\\UsageOS\\chat.md"])
def test_transcript_claims_are_review_only_even_if_self_declared_accepted(path):
    content = "---\nauthor_role: user\ndecision_status: accepted\naccepted_by: owner\n---\nUsageOS depends on PostgreSQL."
    result = extract_knowledge("UsageOS", path, "version", content, "documentation")
    assert result.facts == [] and result.relationships == []
    assert result.status == "NEEDS_REVIEW"
    assert all(r["authority_reason"] == "UNVERIFIED_TRANSCRIPT_AUTHORSHIP" for r in result.review_candidates)


@pytest.mark.parametrize("header", ["source_type: ai_review", 'author_role: "assistant"',
                                    "source_type: user_statement_and_ai_proposal", "author_role: assistant # export"])
def test_ai_frontmatter_outside_export_folder_requires_review(header):
    result = extract_knowledge("UsageOS", "reviews/review.md", "version",
                               "---\n" + header + "\n---\nUsageOS depends on PostgreSQL.", "documentation")
    assert result.facts == []
    assert result.review_candidates[0]["authority_reason"] == "UNVERIFIED_AI_AUTHORSHIP"


def test_project_documentation_still_produces_attributable_facts():
    result = extract_knowledge("UsageOS", "UsageOS/README.md", "version",
                               "UsageOS depends on PostgreSQL.", "documentation")
    assert len(result.facts) == 1 and result.review_candidates == []
    assert result.facts[0]["evidence_type"] == "PROJECT_DOCUMENTATION"


@pytest.mark.parametrize("header", ["author_role: system", "source_type: ai-review", "source_type: |"])
def test_unknown_authority_metadata_fails_closed(header):
    result = extract_knowledge("UsageOS", "review.md", "version",
                               "---\n" + header + "\n---\nUsageOS depends on PostgreSQL.", "documentation")
    assert result.facts == [] and result.status == "NEEDS_REVIEW"


@pytest.mark.parametrize("text", ["> UsageOS depends on PostgreSQL.",
                                  "```markdown\nUsageOS depends on PostgreSQL.\n```",
                                  "~~~~\nUsageOS depends on PostgreSQL.\n~~~~",
                                  "> Assistant:\nUsageOS depends on PostgreSQL.",
                                  "    UsageOS depends on PostgreSQL."])
def test_quoted_or_example_claims_need_review(text):
    result = extract_knowledge("UsageOS", "UsageOS/README.md", "version", text, "documentation")
    assert result.facts == [] and result.relationships == []
    assert result.status == "NEEDS_REVIEW"
    assert {r["reason"] for r in result.review_candidates} == {"QUOTED_OR_CODE_EXAMPLE"}


def test_provider_credential_never_enters_a_chat_review_packet():
    credential = "sk-ant-usr-" + "x" * 48
    result = extract_knowledge("UsageOS", "ChatGPT Data/UsageOS/chat.md", "version",
                               "UsageOS tracks " + credential + ".", "documentation")
    assert result.facts == []
    assert credential not in json.dumps(result.to_dict())
