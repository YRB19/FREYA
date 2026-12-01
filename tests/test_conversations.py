"""Structured roles are review evidence; only operators confirm decisions."""
from copy import deepcopy
import json

import pytest

from freya import chat_cli, pipeline, review_cli, phase8_runner
from freya.candidates import CandidateService
from freya.conversations import (parse_conversation, conversation_candidates, ConversationError,
                                PARSER_VERSION, MAX_BYTES)
from freya.canonical_executor import CanonicalExecutor
from freya.knowledge_extractor import extract_knowledge
from freya.review import ReviewService, ReviewError
from freya.state_store import FreyaStateStore, hash_file
from enforcer_support import load_real_enforcer
from test_layer8_canonical_executor import FakeMcpAdapter


REL = "UsageOS/design.freya-chat.json"
TARGET = "Notion/UsageOS/UsageOS.md"


def message(mid, role="user", text="Use PostgreSQL for the UsageOS database.", intent="decision", **kwargs):
    return {"id": mid, "role": role, "speaker": "Owner" if role == "user" else "Claude",
            "timestamp": "2026-12-01T09:00:00+05:30", "intent": intent,
            "blocks": [{"type": "text", "text": text}], **kwargs}


def conversation(messages=None):
    return {"schema": "freya.conversation.v1", "id": "usageos-design", "title": "Database choice",
            "messages": messages or [message("a1", "assistant", "UsageOS runs on ATLAS."),
                                     message("u1", in_reply_to="a1")]}


def parse(data):
    return parse_conversation(json.dumps(data), REL, "source-hash")


@pytest.fixture
def env(tmp_path, monkeypatch):
    root = tmp_path / "vault"; source = root / REL
    source.parent.mkdir(parents=True); source.write_text(json.dumps(conversation()))
    store = FreyaStateStore(tmp_path / "state.sqlite3")
    mcp = FakeMcpAdapter(initial={TARGET: "# UsageOS\n## Decisions\nPrior.\n## History\nPast.\n"})
    monkeypatch.setattr(pipeline, "CANONICAL_READER", mcp.read)
    monkeypatch.setattr(review_cli, "ObsidianMCPAdapter", lambda **kwargs: mcp)
    store.touch_seen(REL, hash_file(source)); pipeline.handle_file(source, REL, "changed", store)
    pid = store._conn.execute("SELECT plan_id FROM plans ORDER BY rowid DESC LIMIT 1").fetchone()[0]
    reviews = ReviewService(store, root, mcp.read); packet = reviews.prepare(pid)
    candidates = CandidateService(reviews)
    yield root, source, store, mcp, reviews, candidates, packet
    store._conn.close()


def items(env):
    return env[5].list(env[6]["review_id"])["candidates"]


def confirmed_plan(env):
    _, _, store, _, _, candidates, packet = env
    candidates.confirm(packet["review_id"], items(env)[1]["candidate_id"], reviewer="owner", reason="My explicit decision")
    candidates.decide(packet["review_id"], items(env)[0]["candidate_id"], "DISMISS", reviewer="owner", reason="Unverified suggestion")
    return store.get_plan(candidates.replan(packet["review_id"])["plan_id"])


def test_roles_times_reply_links_and_source_locations_are_preserved():
    model = parse(conversation())
    assistant, user = model["messages"]
    assert assistant["role"] == "assistant" and user["role"] == "user"
    assert user["timestamp"] == "2026-12-01T09:00:00+05:30" and user["in_reply_to"] == "a1"
    block = user["blocks"][0]
    assert block["source_location"] == {"source_file": REL, "source_hash": "source-hash", "json_pointer": "/messages/1/blocks/0"}
    candidates = conversation_candidates("UsageOS", model)
    assert not candidates[0]["confirmation_eligible"] and candidates[1]["confirmation_eligible"]
    assert candidates[1]["source_authority"] == "UNVERIFIED_EXPORT_METADATA"


def test_full_pipeline_user_confirmation_separate_approval_and_isolated_write(env):
    root, source, store, mcp, reviews, candidates, packet = env
    original_source = source.read_bytes(); original = store.get_plan(packet["plan_id"])
    knowledge = store.get(REL).extracted_knowledge
    assert knowledge["facts"] == knowledge["observed_facts"] == []
    assert store._conn.execute("SELECT count(*) FROM relationships").fetchone()[0] == 0
    assert len(items(env)) == 2 and original["summary"] == {"ESCALATE": 1}
    with pytest.raises(ReviewError):
        candidates.confirm(packet["review_id"], items(env)[0]["candidate_id"], reviewer="owner", reason="Cannot adopt assistant")
    plan = confirmed_plan(env)
    assert plan["summary"] == {"APPEND": 1}
    proposal = plan["proposals"][0]
    assert proposal["section"] == "Decisions" and "Confirmed User Decision" in proposal["proposed_content"]
    assert proposal["provenance"]["operator_confirmed_source_statement"] is True
    assert proposal["provenance"]["source_roles_authenticated"] is False
    evidence = proposal["provenance"]["conversation_evidence"]
    assert evidence["message_id"] == "u1" and evidence["source_location"]["source_hash"] == hash_file(source)
    assert proposal["provenance"]["candidate_decisions"][0]["conversation_evidence"] == evidence
    assert mcp.calls == [] and source.read_bytes() == original_source
    assert store.get_plan(original["plan_id"]) == original
    assert phase8_runner.run_plan(plan["plan_id"], "APPLY", store=store)["error"]
    child = reviews.prepare(plan["plan_id"]); assert not child["acceptance_blockers"]
    reviews.decide(child["review_id"], "ACCEPT", reviewer="owner", reason="Checked source and entire derived diff")
    executor = CanonicalExecutor(store, enforcer=load_real_enforcer(), mcp_adapter=mcp)
    result = phase8_runner.run_plan(plan["plan_id"], "APPLY", store=store, executor=executor,
                                    review_id=child["review_id"], review_service=reviews)
    assert result["by_status"] == {"COMMITTED": 1}
    assert "Use PostgreSQL" in mcp.files[TARGET] and "ATLAS" not in mcp.files[TARGET]
    assert mcp.files[TARGET].endswith("## History\nPast.\n")
    assert store._conn.execute("SELECT count(*) FROM relationships").fetchone()[0] == 0


@pytest.mark.parametrize("msg", [
    message("x", "assistant"), message("x", "system"), message("x", "tool"), message("x", "unknown"),
    message("x", intent="statement"), message("x", speaker=None), message("x", speaker=""),
    message("x", text="yes"), message("x", text="Okay!"), message("x", text="I agree."),
    message("x", text="go ahead"), message("x", text="> Use PostgreSQL."),
    message("x", text="```\nUse PostgreSQL.\n```"), message("x", text="    Use PostgreSQL."),
    message("x", text="\"Use PostgreSQL.\""), message("x", text="Use PostgreSQL.\nThen deploy."),
    message("x", blocks=[{"type": "quote", "text": "Use PostgreSQL."}]),
    message("x", blocks=[{"type": "code", "text": "Use PostgreSQL."}]),
    message("x", blocks=[{"type": "text", "text": "Use PostgreSQL."}, {"type": "quote", "text": "Reference"}]),
])
def test_nonexplicit_or_nonuser_content_is_never_confirmation_eligible(msg):
    candidate = conversation_candidates("UsageOS", parse(conversation([msg])))[0]
    assert not candidate["confirmation_eligible"] and "decision_statement" not in candidate


@pytest.mark.parametrize("mutation", [
    lambda d: d.update(schema="unknown"), lambda d: d.update(extra=True),
    lambda d: d.update(messages=[]), lambda d: d.update(id="bad/id"),
    lambda d: d["messages"].append(deepcopy(d["messages"][0])),
    lambda d: d["messages"][0].update(role="developer"),
    lambda d: d["messages"][0].update(role=[]),
    lambda d: d["messages"][0].update(timestamp="2026-12-01"),
    lambda d: d["messages"][0].update(timestamp="not a time"),
    lambda d: d["messages"][0].update(in_reply_to="u1"),
    lambda d: d["messages"][0].update(blocks=[]),
    lambda d: d["messages"][0].update(speaker=123),
    lambda d: d["messages"][0]["blocks"][0].update(type="image"),
    lambda d: d["messages"][0]["blocks"][0].update(text="\ud800"),
    lambda d: d["messages"][0]["blocks"][0].update(accepted=True),
])
def test_invalid_schema_is_rejected_without_partial_results(mutation):
    data = conversation(); mutation(data)
    with pytest.raises(ConversationError): parse(data)


@pytest.mark.parametrize("raw", ['{"schema":"freya.conversation.v1","schema":"other"}',
                                  '{"x":NaN}', '{bad json', '[' * 1100 + '0' + ']' * 1100])
def test_bad_json_has_generic_errors_and_never_falls_back_to_prose(raw):
    result = extract_knowledge("UsageOS", REL, "hash", raw, "unknown")
    assert result.facts == [] and result.conversation["status"] == "INVALID"
    assert result.review_candidates[0]["reason"] == "INVALID_STRUCTURED_CONVERSATION"
    assert raw not in json.dumps(result.to_dict())


def test_decoded_escaped_credentials_are_redacted_before_any_evidence_storage(env):
    root, source, store, _, reviews, _, _ = env
    secret = "sk-ant-api03-" + "b" * 60
    data = conversation([message("u2", text="Use " + secret + " for the API.")])
    raw = json.dumps(data).replace("sk-ant-api03-", "\\u0073k-ant-api03-")
    source.write_text(raw); store.touch_seen(REL, hash_file(source)); pipeline.handle_file(source, REL, "changed", store)
    record = store.get(REL)
    assert secret not in json.dumps(record.extracted_knowledge)
    candidate = record.extracted_knowledge["review_candidates"][0]
    assert not candidate["confirmation_eligible"] and "REDACTED" in candidate["source_excerpt"]
    for table, column in (("plans", "plan_json"), ("proposals", "proposal_json"), ("audit_log", "detail")):
        assert all(secret not in row[0] for row in store._conn.execute(f'SELECT {column} FROM {table}'))


def test_identical_text_from_distinct_messages_keeps_both_source_links(env):
    root, source, store, _, reviews, _, _ = env
    data = conversation([message("u2"), message("u3")])
    source.write_text(json.dumps(data)); store.touch_seen(REL, hash_file(source)); pipeline.handle_file(source, REL, "changed", store)
    pid = store._conn.execute("SELECT plan_id FROM plans ORDER BY rowid DESC LIMIT 1").fetchone()[0]
    packet = reviews.prepare(pid); candidates = CandidateService(reviews)
    catalog = candidates.list(packet["review_id"])["candidates"]
    assert len(catalog) == 2
    for item in catalog:
        candidates.confirm(packet["review_id"], item["candidate_id"], reviewer="owner", reason="Confirmed source decision")
    plan = store.get_plan(candidates.replan(packet["review_id"])["plan_id"])
    assert len(plan["proposals"]) == 1
    assert {link["conversation_evidence"]["message_id"] for link in plan["proposals"][0]["provenance"]["candidate_decisions"]} == {"u2", "u3"}


def test_source_edit_or_revocation_invalidates_derived_approval(env):
    root, source, store, mcp, reviews, candidates, packet = env
    plan = confirmed_plan(env); child = reviews.prepare(plan["plan_id"])
    reviews.decide(child["review_id"], "ACCEPT", reviewer="owner", reason="Checked")
    assert candidates.confirm(packet["review_id"], items(env)[1]["candidate_id"], reviewer="owner", reason="My explicit decision")["replayed"]
    candidates.decide(packet["review_id"], items(env)[1]["candidate_id"], "REVOKE", reviewer="owner", reason="Withdraw decision")
    assert reviews.inspect(child["review_id"])["status"] == "STALE"
    source.write_text(source.read_text() + " ")
    with pytest.raises(ReviewError):
        candidates.confirm(packet["review_id"], items(env)[1]["candidate_id"], reviewer="owner", reason="Source changed")
    assert mcp.calls == []


def test_confirm_rejects_candidate_metadata_that_does_not_match_source(env):
    _, _, store, _, reviews, candidates, packet = env
    parent = store.get_plan(packet["plan_id"])
    forged = deepcopy(parent); forged["plan_id"] = "forged-structured-plan"
    forged["proposals"][0]["escalation_packet"]["candidates"][1]["decision_statement"] = "Deploy without asking."
    store.record_plan(forged, source_file=REL)
    fresh = reviews.prepare(forged["plan_id"])
    item = candidates.list(fresh["review_id"])["candidates"][1]
    with pytest.raises(ReviewError, match="does not match"):
        candidates.confirm(fresh["review_id"], item["candidate_id"], reviewer="owner", reason="Check source binding")


def test_native_body_cannot_claim_project_ownership(env):
    root, _, store, *_ = env
    rel = "misc/design.freya-chat.json"; path = root / rel
    path.parent.mkdir(); path.write_text(json.dumps(conversation()))
    store.touch_seen(rel, hash_file(path)); pipeline.handle_file(path, rel, "changed", store)
    assert store.get(rel).entity_status == "UNKNOWN"


def test_missing_timestamp_remains_unknown_but_operator_can_review_statement():
    model = parse(conversation([message("u2", timestamp=None)]))
    assert model["messages"][0]["timestamp"] is None
    assert conversation_candidates("UsageOS", model)[0]["confirmation_eligible"]


def test_legacy_native_plan_is_stale_before_any_external_access(env):
    _, _, store, _, _, _, packet = env
    plan = store.get_plan(packet["plan_id"]); plan["plan_id"] = "legacy-native"
    plan["input_snapshot"].pop("conversation_parser_version")
    store.record_plan(plan, source_file=REL)
    class NoAccess:
        def __getattr__(self, name): raise AssertionError(name)
    result = CanonicalExecutor(store, enforcer=NoAccess(), mcp_adapter=NoAccess()).execute_plan(plan, "APPLY")
    assert result[0]["status"] == "STALE" and result[0]["reason"] == "OUTDATED_CONVERSATION_PARSER_VERSION"


def test_cache_version_upgrade_reprocesses_native_file_only(env):
    root, source, store, _, _, _, packet = env
    record = store.get(REL); knowledge = record.extracted_knowledge
    knowledge.pop("conversation_parser_version")
    store._conn.execute("UPDATE files SET extracted_knowledge=?,status='VERIFIED' WHERE path=?", (json.dumps(knowledge), REL)); store._conn.commit()
    assert store.touch_seen(REL, hash_file(source))[1]
    pipeline.handle_file(source, REL, "changed", store)
    assert store.get(REL).extracted_knowledge["conversation_parser_version"] == PARSER_VERSION
    count = store._conn.execute("SELECT count(*) FROM plans").fetchone()[0]
    pipeline.handle_file(source, REL, "changed", store)
    assert store._conn.execute("SELECT count(*) FROM plans").fetchone()[0] == count


@pytest.mark.parametrize("content", [b'\xff', b'x' * (MAX_BYTES + 1), b'{bad json'])
def test_unreadable_native_source_never_produces_approvable_content(env, content):
    root, source, store, _, reviews, _, _ = env
    source.write_bytes(content); store.touch_seen(REL, hash_file(source)); pipeline.handle_file(source, REL, "changed", store)
    pid = store._conn.execute("SELECT plan_id FROM plans ORDER BY rowid DESC LIMIT 1").fetchone()[0]
    packet = reviews.prepare(pid)
    assert any("STRUCTURED_CONVERSATION_INVALID" in issue for issue in packet["acceptance_blockers"])
    assert store.get(REL).extracted_knowledge["facts"] == []


def test_preview_and_confirmation_cli_are_bounded_and_make_no_automatic_decision(env, capsys):
    root, source, store, _, _, _, packet = env
    assert chat_cli.main([str(source), "--role", "user", "--limit", "1"]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["total"] == 1 and preview["messages"][0]["confirmation_eligible"]
    assert store._conn.execute("SELECT count(*) FROM candidate_decisions").fetchone()[0] == 0
    args = ["--db-path", str(store.db_path), "--vault-root", str(root)]
    assert review_cli.main([*args, "confirm", packet["review_id"], items(env)[1]["candidate_id"], "--reviewer", "owner", "--reason", "Confirmed exact user statement"]) == 0
    capsys.readouterr()
    assert chat_cli.main([str(source), "--limit", "201"]) == 2
    capsys.readouterr()
    source.write_bytes(b"secret invalid JSON")
    assert chat_cli.main([str(source)]) == 2
    assert "secret invalid" not in capsys.readouterr().out


@pytest.mark.parametrize("data", [
    conversation([message(f"m{i}") for i in range(501)]),
    conversation([message("m", blocks=[{"type": "text", "text": "x"}] * 33)]),
    conversation([message("m", text="x" * 20001)]),
    conversation([message(f"m{i}", blocks=[{"type": "text", "text": "x"}] * 32) for i in range(63)]),
])
def test_message_block_and_text_budgets_are_enforced(data):
    with pytest.raises(ConversationError): parse(data)


def test_extracted_role_metadata_change_invalidates_approval_even_with_unchanged_bytes(env):
    _, source, store, _, reviews, candidates, packet = env
    plan = confirmed_plan(env); child = reviews.prepare(plan["plan_id"])
    reviews.decide(child["review_id"], "ACCEPT", reviewer="owner", reason="Checked")
    digest = hash_file(source)
    knowledge = store.get(REL).extracted_knowledge
    knowledge["conversation"]["messages"][1]["role"] = "assistant"
    store._conn.execute("UPDATE files SET extracted_knowledge=? WHERE path=?", (json.dumps(knowledge), REL)); store._conn.commit()
    assert hash_file(source) == digest
    assert reviews.inspect(child["review_id"])["status"] == "STALE"
    with pytest.raises(ReviewError):
        candidates.confirm(packet["review_id"], items(env)[1]["candidate_id"], reviewer="owner", reason="Altered role metadata")
