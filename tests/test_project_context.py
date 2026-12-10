"""Retrieval stays read-only, attributable and explicit about stale evidence."""
import hashlib
import json
import sqlite3

import pytest

from freya import context_cli, pipeline
from freya.project_context import ProjectContext, ContextError
from freya.projects import ProjectService
from freya.readonly_db import ReadOnlyStateView
from freya.state_store import hash_file
from test_conversations import env, items, confirmed_plan, REL, conversation, message


def service(env):
    return ProjectContext(env[2].db_path, env[0])


def fingerprint(store):
    return hashlib.sha256("\n".join(store._conn.iterdump()).encode()).hexdigest()


def ingest(env, rel, text):
    root, _, store, *_ = env
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    store.touch_seen(rel, hash_file(path))
    pipeline.handle_file(path, rel, "changed", store)
    return path


def test_native_evidence_citations_and_literal_search(env):
    result = service(env).search("usageos", "postgresql", kind="chat")
    assert result["project"] == "UsageOS" and result["total"] == 1
    item = result["results"][0]
    assert item["role"] == "user" and item["authority"] == "UNVERIFIED_EXPORT_METADATA"
    assert item["source_freshness"] == "NOT_CHECKED"
    assert item["citation"] == {"source_file": REL, "source_hash": hash_file(env[1]),
                                "json_pointer": "/messages/1/blocks/0"}
    checked = service(env).search("UsageOS", "postgresql", kind="chat", verify_sources=True)["results"][0]
    assert checked["evidence_id"] == item["evidence_id"] and checked["source_freshness"] == "SOURCE_MATCH"
    candidate = service(env).search("UsageOS", "PostgreSQL", kind="candidate")["results"][0]
    assert candidate["citation"]["json_pointer"] == "/messages/1/blocks/0"
    assistant = service(env).search("UsageOS", "atlas", kind="chat")["results"][0]
    assert assistant["role"] == "assistant" and assistant["authority"] == "UNVERIFIED_EXPORT_METADATA"
    assert service(env).search("UsageOS", "% OR 1=1")['total'] == 0


def test_recorded_statements_separate_from_source_claims_and_review_acceptance(env):
    plan = confirmed_plan(env)
    result = service(env).search("UsageOS", "PostgreSQL", kind="operator_statement")
    assert result["total"] == 1
    item = result["results"][0]
    assert item["authority"] == "RECORDED_OPERATOR_STATEMENT" and item["review_freshness"] == "NOT_CHECKED"
    assert item["review_id"] == env[6]["review_id"]
    overview = service(env).overview("UsageOS")["sources"][0]
    assert overview["latest_plan"]["plan_id"] == plan["plan_id"]
    assert overview["latest_plan"]["recorded_review"] is None
    packet = env[4].prepare(plan["plan_id"])
    env[4].decide(packet["review_id"], "ACCEPT", reviewer="owner", reason="Checked")
    overview = service(env).overview("UsageOS")["sources"][0]
    assert overview["latest_plan"]["recorded_review"]["decision"] == "ACCEPT"
    assert overview["latest_plan"]["review_freshness"] == "NOT_CHECKED"
    assert service(env).search("UsageOS", "PostgreSQL", kind="fact")["total"] == 0
    env[5].decide(env[6]["review_id"], items(env)[1]["candidate_id"], "REVOKE", reviewer="owner", reason="Changed mind")
    assert service(env).search("UsageOS", "PostgreSQL", kind="operator_statement")["total"] == 0


def test_live_hash_check_suppresses_changed_missing_and_symlinked_sources(env, tmp_path):
    assert service(env).search("UsageOS", "PostgreSQL", verify_sources=True)["total"] >= 1
    env[1].write_text(env[1].read_text().replace("PostgreSQL", "SQLite"))
    # Cached reads are clearly unchecked; explicit verification excludes old evidence.
    assert service(env).search("UsageOS", "PostgreSQL")["total"] >= 1
    result = service(env).search("UsageOS", "PostgreSQL", verify_sources=True)
    assert result["total"] == 0 and result["excluded_sources"][0]["issues"] == ["SOURCE_CHANGED"]
    env[1].unlink()
    assert service(env).overview("UsageOS", verify_sources=True)["sources"][0]["source_freshness"] == "SOURCE_UNAVAILABLE"
    other = tmp_path / "outside.json"; other.write_text("outside")
    env[1].symlink_to(other)
    assert service(env).search("UsageOS", "outside", verify_sources=True)["total"] == 0


def test_cached_hash_version_parser_and_unavailable_gates(env):
    _, _, store, *_ = env
    for update in ({"extraction_version": 0}, {"content_hash": "changed"}, {"status": "UNAVAILABLE"}):
        original = store.get(REL)
        with store._cursor() as c:
            key, value = next(iter(update.items()))
            c.execute(f"UPDATE files SET {key}=? WHERE path=?", (value, REL))
        assert service(env).search("UsageOS", "PostgreSQL")["total"] == 0
        store._upsert(original)
    knowledge = store.get(REL).extracted_knowledge
    knowledge["conversation_parser_version"] = 0
    with store._cursor() as c:
        c.execute("UPDATE files SET extracted_knowledge=? WHERE path=?", (json.dumps(knowledge), REL))
    assert service(env).search("UsageOS", "PostgreSQL")["total"] == 0


def test_cross_project_attribution_and_catalog_invalidation(env):
    ingest(env, "ATLAS/README.md", "# ATLAS\nATLAS uses PostgreSQL.\n")
    assert all(r["citation"]["source_file"] != "ATLAS/README.md" for r in service(env).search("UsageOS", "PostgreSQL")["results"])
    # An accepted association overrides stale content-only ownership.
    ingest(env, "Docs/design.md", "# UsageOS\nUsageOS uses PostgreSQL.\n")
    manifest = {"name": "Lumen", "canonical_path": "Notion/Lumen/Lumen.md", "aliases": [],
                "sources": [{"kind": "document", "path": "Docs/design.md", "scope": "file"}]}
    projects = ProjectService(env[2], env[0]); req = projects.prepare(manifest)
    projects.decide(req["request_id"], "ACCEPT", reviewer="owner", reason="Owns this document")
    result = service(env).overview("UsageOS")
    assert all(s["path"] != "Docs/design.md" for s in result["sources"])
    lumen = service(env).overview("Lumen")["sources"][0]
    assert "ATTRIBUTION_UNRESOLVED" in lumen["issues"] and "CATALOG_CHANGED" in lumen["issues"]
    assert service(env).search("Lumen", "PostgreSQL")["total"] == 0
    assert service(env).search("UsageOS", "PostgreSQL")["total"] == 0


def test_independent_source_observations_survive_fact_dedup(env):
    for path in ("UsageOS/first.md", "UsageOS/second.md"):
        ingest(env, path, "# UsageOS\nUsageOS depends on PostgreSQL.\n")
    result = service(env).search("UsageOS", "PostgreSQL", kind="fact")
    assert {r["citation"]["source_file"] for r in result["results"]} == {"UsageOS/first.md", "UsageOS/second.md"}
    assert all(r["authority"] == "PROJECT_DOCUMENTATION" for r in result["results"])


def test_no_database_mutation_or_mcp_calls_and_stable_pagination(env, monkeypatch):
    before = fingerprint(env[2])
    def fail(*args, **kwargs):
        pytest.fail("retrieval must not construct a write-capable store or call MCP")
    monkeypatch.setattr("freya.state_store.FreyaStateStore.__init__", fail)
    monkeypatch.setattr("freya.mcp_adapter.ObsidianMCPAdapter.__init__", fail)
    first = service(env).search("UsageOS", "UsageOS", limit=1)
    second = service(env).search("UsageOS", "UsageOS", limit=1, offset=1)
    assert first["total"] >= 2 and first["results"][0]["evidence_id"] != second["results"][0]["evidence_id"]
    assert service(env).search("UsageOS", "UsageOS", limit=1)["results"] == first["results"]
    service(env).overview("UsageOS", verify_sources=True)
    assert fingerprint(env[2]) == before
    with ReadOnlyStateView(env[2].db_path)._conn_ro() as conn:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM files")


def test_redaction_before_output_and_matching(env):
    token = "sk-ant-api03-" + "a" * 100
    knowledge = env[2].get(REL).extracted_knowledge
    knowledge["conversation"]["messages"][0]["blocks"][0]["text"] = "UsageOS credential " + token
    with env[2]._cursor() as c:
        c.execute("UPDATE files SET extracted_knowledge=? WHERE path=?", (json.dumps(knowledge), REL))
    result = service(env).search("UsageOS", "credential")
    assert token not in json.dumps(result) and "[REDACTED" in json.dumps(result)
    assert service(env).search("UsageOS", "a" * 60)["total"] == 0
    with pytest.raises(ContextError, match="secret-shaped"):
        service(env).search("UsageOS", token)


def test_bounds_unknown_projects_and_missing_db(env, tmp_path, monkeypatch, capsys):
    for kwargs in ({"limit": 201}, {"offset": -1}):
        with pytest.raises(ContextError):
            service(env).overview("UsageOS", **kwargs)
    with pytest.raises(ContextError):
        service(env).search("UsageOS", " ")
    with pytest.raises(ContextError):
        service(env).overview("MadeUp")
    monkeypatch.setattr("freya.project_context.MAX_ITEMS", 1)
    with pytest.raises(ContextError, match="budget"):
        service(env).search("UsageOS", "UsageOS")
    missing = tmp_path / "missing.sqlite3"
    assert context_cli.main(["--db-path", str(missing), "overview", "UsageOS"]) == 2
    assert not missing.exists() and "unavailable or incompatible" in capsys.readouterr().out


def test_verification_budget_is_visible(env, monkeypatch):
    monkeypatch.setattr("freya.project_context.MAX_VERIFY_BYTES", 1)
    result = service(env).search("UsageOS", "UsageOS", verify_sources=True)
    assert result["total"] == 0
    assert "VERIFICATION_BUDGET_EXCEEDED" in result["excluded_sources"][0]["issues"]


@pytest.mark.parametrize('snapshot', [None, ''])
@pytest.mark.parametrize('present', [True, False])
def test_missing_extraction_snapshot_is_not_a_disk_change_or_source_probe(env, monkeypatch, snapshot, present):
    with env[2]._cursor() as cursor:
        cursor.execute('UPDATE files SET extracted_content_hash=? WHERE path=?', (snapshot, REL))
    if not present: env[1].unlink()
    before = fingerprint(env[2])
    monkeypatch.setattr('freya.project_context.confined_path', lambda *a: pytest.fail('no snapshot to compare; do not probe source'))
    overview = service(env).overview('UsageOS', verify_sources=True)
    source = overview['sources'][0]
    assert source['source_freshness'] == 'SNAPSHOT_UNAVAILABLE'
    assert 'SNAPSHOT_UNAVAILABLE' in source['issues'] and 'SOURCE_CHANGED' not in source['issues']
    assert overview['canonical_freshness'] == 'NOT_CHECKED'
    result = service(env).search('UsageOS', 'PostgreSQL', verify_sources=True)
    assert result['total'] == 0 and 'SNAPSHOT_UNAVAILABLE' in result['excluded_sources'][0]['issues']
    assert fingerprint(env[2]) == before


def test_unextracted_source_does_not_spend_other_sources_verification_budget(env, monkeypatch):
    ready = ingest(env, 'UsageOS/ready.md', '# UsageOS\nUsageOS depends on PostgreSQL.\n')
    with env[2]._cursor() as cursor:
        cursor.execute('UPDATE files SET extracted_content_hash=NULL WHERE path=?', (REL,))
    monkeypatch.setattr('freya.project_context.MAX_VERIFY_BYTES', ready.stat().st_size)
    result = service(env).overview('UsageOS', verify_sources=True)
    observed = {s['path']: s['source_freshness'] for s in result['sources']}
    assert observed[REL] == 'SNAPSHOT_UNAVAILABLE' and observed['UsageOS/ready.md'] == 'SOURCE_MATCH'
    search = service(env).search('UsageOS', 'PostgreSQL', verify_sources=True)
    assert any(r['citation']['source_file'] == 'UsageOS/ready.md' for r in search['results'])


@pytest.mark.parametrize('command', ['overview', 'search'])
def test_cli_names_unavailable_extraction_snapshot_without_freshness_authority(env, capsys, command):
    with env[2]._cursor() as cursor:
        cursor.execute('UPDATE files SET extracted_content_hash=NULL WHERE path=?', (REL,))
    args = ['--db-path', str(env[2].db_path), '--vault-root', str(env[0]), command, 'UsageOS']
    if command == 'search': args.append('PostgreSQL')
    assert context_cli.main([*args, '--verify-sources']) == 0
    result = json.loads(capsys.readouterr().out)
    assert result['canonical_freshness'] == 'NOT_CHECKED'
    if command == 'overview': assert result['sources'][0]['source_freshness'] == 'SNAPSHOT_UNAVAILABLE'
    else: assert result['total'] == 0 and 'SNAPSHOT_UNAVAILABLE' in result['excluded_sources'][0]['issues']


def test_statement_from_old_source_version_does_not_cite_new_bytes(env):
    confirmed_plan(env)
    text = env[1].read_text().replace("PostgreSQL", "SQLite")
    ingest(env, REL, text)
    result = service(env).search("UsageOS", "PostgreSQL", kind="operator_statement")
    assert result["total"] == 0
    assert service(env).search("UsageOS", "SQLite", kind="chat")["total"] == 1


def test_empty_registered_project_exposes_unprocessed_associations(env):
    projects = ProjectService(env[2], env[0])
    manifest = {"name": "Lumen", "canonical_path": "Notion/Lumen/Lumen.md", "aliases": [],
                "sources": [{"kind": "chat", "path": "Chats/Lumen", "scope": "tree"}]}
    request = projects.prepare(manifest)
    projects.decide(request["request_id"], "ACCEPT", reviewer="owner", reason="Explicit future source")
    result = service(env).overview("lumen")
    assert result["total_sources"] == 0 and result["configured_sources"] == manifest["sources"]


def test_many_recorded_decisions_keep_distinct_source_locations_and_pages(env):
    ingest(env, REL, json.dumps(conversation([message("u" + str(i),
        text="Use PostgreSQL for UsageOS feature " + str(i) + ".") for i in range(30)])))
    pid = env[2]._conn.execute("SELECT plan_id FROM plans WHERE source_file=? ORDER BY rowid DESC LIMIT 1", (REL,)).fetchone()[0]
    packet = env[4].prepare(pid)
    for candidate in env[5].list(packet["review_id"])["candidates"]:
        env[5].confirm(packet["review_id"], candidate["candidate_id"], reviewer="owner", reason="My decision")
    result = service(env).search("UsageOS", "PostgreSQL", kind="operator_statement", limit=20)
    second = service(env).search("UsageOS", "PostgreSQL", kind="operator_statement", limit=20, offset=20)
    assert result["total"] == second["total"] == 30
    results = result["results"] + second["results"]
    assert len({r["citation"]["json_pointer"] for r in results}) == 30
    assert all(r["source_statement_confirmed"] for r in results)


def test_cli_returns_valid_json_without_approving_anything(env, capsys):
    assert context_cli.main(["--db-path", str(env[2].db_path), "--vault-root", str(env[0]),
                             "search", "UsageOS", "PostgreSQL", "--kind", "chat"]) == 0
    assert json.loads(capsys.readouterr().out)["total"] == 1
