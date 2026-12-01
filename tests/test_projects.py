"""Reviewed onboarding connects real pipeline inputs without granting writes."""
from copy import deepcopy
import json

import pytest

from freya import pipeline, project_cli
from freya.candidates import CandidateService
from freya.canonical_executor import CanonicalExecutor
from freya.projects import ProjectCatalog, ProjectError, ProjectService, registry_hash
from freya.review import ReviewError, ReviewService
from freya.state_store import FreyaStateStore, hash_file
from freya.watcher import FreyaWatcher


@pytest.fixture
def env(tmp_path, monkeypatch):
    root = tmp_path / "vault"
    root.mkdir()
    store = FreyaStateStore(tmp_path / "state.sqlite3")
    service = ProjectService(store, root)
    reads = []
    def read(path):
        reads.append(path)
        return "# Lumen\n## Purpose\nExisting purpose.\n## Decisions\nPrior.\n## History\nPast.\n"
    monkeypatch.setattr(pipeline, "CANONICAL_READER", read)
    yield root, store, service, read, reads
    store._conn.close()


def manifest(name="Lumen"):
    return {"name": name, "canonical_path": f"Notion/{name}/{name}.md", "aliases": [name + "App"],
            "sources": [{"kind": "repository", "path": f"Projects/{name}", "scope": "tree"},
                        {"kind": "document", "path": f"Docs/{name}.md", "scope": "file"},
                        {"kind": "chat", "path": f"Conversations/{name}", "scope": "tree"}]}


def accept(service, config=None):
    packet = service.prepare(config or manifest())
    result = service.decide(packet["request_id"], "ACCEPT", reviewer="owner", reason="Checked source ownership")
    return packet, result


def ingest(env, rel, text):
    root, store, *_ = env
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    store.touch_seen(rel, hash_file(path))
    pipeline.handle_file(path, rel, "changed", store)
    return path


def latest(store, rel):
    return store.get_plan(store._conn.execute("SELECT plan_id FROM plans WHERE source_file=? ORDER BY rowid DESC LIMIT 1", (rel,)).fetchone()[0])


def test_review_before_registration_and_atomic_idempotent_acceptance(env):
    root, store, service, _, reads = env
    packet = service.prepare(manifest())
    assert registry_hash(store) is None and service.list()["projects"] == [] and reads == []
    assert service.inspect(packet["request_id"])["configuration"]["sources"] == packet["configuration"]["sources"]
    assert not list(root.rglob("*"))
    service.decide(packet["request_id"], "ACCEPT", reviewer="owner", reason="Reviewed")
    digest = registry_hash(store)
    assert digest and len(service.history()) == 1
    assert service.decide(packet["request_id"], "ACCEPT", reviewer="owner", reason="Replay")["replayed"]
    assert registry_hash(store) == digest and len(service.history()) == 1 and not list(root.rglob("*"))
    with pytest.raises(ProjectError):
        service.decide(packet["request_id"], "REJECT", reviewer="owner", reason="Contradict")


def test_registered_sources_drive_pipeline_and_chat_never_becomes_fact(env):
    root, store, service, read, reads = env
    accept(service)
    source = ingest(env, "Projects/Lumen/runtime.py", "import fastapi\n")
    plan = latest(store, "Projects/Lumen/runtime.py")
    assert store.get("Projects/Lumen/runtime.py").entity == "Lumen"
    assert plan["input_snapshot"]["project_registry_hash"] == registry_hash(store)
    assert {p["canonical_path"] for p in plan["proposals"]} == {"Notion/Lumen/Lumen.md"}
    graph_before = [tuple(r) for r in store._conn.execute("SELECT * FROM relationships")]
    chat = ingest(env, "Conversations/Lumen/session.md", "Lumen depends on PostgreSQL.\nLumen runs on ATLAS.\n")
    record = store.get("Conversations/Lumen/session.md")
    assert record.extracted_knowledge["facts"] == []
    assert len(record.extracted_knowledge["review_candidates"]) == 2
    assert all(c["authority_reason"] == "REGISTERED_CHAT_REQUIRES_SPEAKER_REVIEW" for c in record.extracted_knowledge["review_candidates"])
    assert [tuple(r) for r in store._conn.execute("SELECT * FROM relationships")] == graph_before
    reviews = ReviewService(store, root, read)
    packet = reviews.prepare(latest(store, "Conversations/Lumen/session.md")["plan_id"])
    candidates = CandidateService(reviews)
    items = candidates.list(packet["review_id"])["candidates"]
    candidates.decide(packet["review_id"], items[0]["candidate_id"], "CLARIFY", reviewer="owner", reason="My decision", statement="Use PostgreSQL for Lumen.")
    candidates.decide(packet["review_id"], items[1]["candidate_id"], "DISMISS", reviewer="owner", reason="Unsupported runtime")
    derived = candidates.replan(packet["review_id"])
    child = store.get_plan(derived["plan_id"])
    assert child["summary"] == {"APPEND": 1}
    assert child["proposals"][0]["canonical_path"] == "Notion/Lumen/Lumen.md"
    child_review = reviews.prepare(child["plan_id"])
    assert child_review["acceptance_blockers"] == ["PROJECT_WRITE_SCOPE_NOT_INTEGRATED"]
    with pytest.raises(ReviewError):
        reviews.decide(child_review["review_id"], "ACCEPT", reviewer="owner", reason="Not enough write authority")
    assert source.read_text() == "import fastapi\n" and chat.read_text().startswith("Lumen depends")
    assert not (root / "Notion").exists()


def test_names_alone_only_suggest_unknown_projects_and_bindings_use_path_boundaries(env):
    _, store, service, *_ = env
    accept(service)
    catalog = ProjectCatalog(store)
    assert catalog.resolve("misc.md", "LumenApp will help.").status == "AMBIGUOUS"
    assert catalog.resolve("misc.md", "LumenAppended is different.").status == "UNKNOWN"
    assert catalog.resolve("Projects/Lumenish/a.md").status == "UNKNOWN"
    assert catalog.resolve("Docs/Lumen.md/child").status == "UNKNOWN"
    assert catalog.resolve("Projects/Lumen/a.md", "UsageOS uses Python.").entity == "Lumen"
    assert catalog.resolve("Projects/Lumen/UsageOS/a.md").status == "AMBIGUOUS"
    # Separate catalog instances/stores cannot change the built-in resolver.
    from freya.entity_resolver import canonical_path_for_entity, resolve_entity
    assert canonical_path_for_entity("Lumen") is None
    assert resolve_entity("Projects/Lumen/a.md").status == "UNKNOWN"


@pytest.mark.parametrize("change", [
    {"name": "usageos"}, {"aliases": ["UsageOS"]}, {"aliases": ["Lumen"]},
    {"canonical_path": "Notion/ATLAS.md"}, {"canonical_path": "../outside.md"},
    {"canonical_path": "/Notion/Lumen.md"}, {"canonical_path": "Notion/Lumen/../Lumen.md"},
    {"canonical_path": "Notion/Lumen.base"}, {"canonical_path": "Notion//Lumen.md"},
    {"aliases": "LumenApp"}, {"aliases": ["LumenApp", "lumenapp"]},
    {"name": "bad\nname"}, {"name": " spaced "}, {"unexpected": True},
    {"sources": []}, {"sources": [{"kind": "chat", "scope": "tree", "path": "Notion"}]},
    {"sources": [{"kind": "document", "scope": "file", "path": ".env"}]},
    {"sources": [{"kind": "chat", "scope": "tree", "path": "ChatGPT Data/UsageOS"}]},
    {"sources": [{"kind": "chat", "scope": "tree", "path": "chats/../../else"}]},
    {"sources": [{"kind": "repository", "scope": "file", "path": "repo.py"}]},
    {"sources": [{"kind": "invalid", "scope": "tree", "path": "repo"}]},
    {"sources": [{"kind": [], "scope": "tree", "path": "repo"}]},
    {"sources": [{"kind": "chat", "scope": {}, "path": "repo"}]},
])
def test_invalid_or_colliding_configuration_does_not_persist(env, change):
    _, store, service, *_ = env
    config = manifest(); config.update(change)
    with pytest.raises(ProjectError): service.prepare(config)
    assert store._conn.execute("SELECT count(*) FROM project_requests").fetchone()[0] == 0
    assert registry_hash(store) is None


def test_scope_overlap_case_collisions_and_additive_updates(env):
    _, store, service, *_ = env
    accept(service)
    config = manifest("Other")
    config["sources"] = [{"kind": "chat", "scope": "tree", "path": "projects/lumen/nested"}]
    with pytest.raises(ProjectError): service.prepare(config)
    config["sources"] = [{"kind": "chat", "scope": "tree", "path": "Projects"}]
    with pytest.raises(ProjectError): service.prepare(config)
    config = manifest(); config["sources"].append({"kind": "document", "scope": "file", "path": "Extra/Lumen.md"})
    packet, _ = accept(service, config)
    assert len(service.list()["projects"][0]["sources"]) == 4
    for changed in (manifest(), {**config, "canonical_path": "Notion/Else.md"}, {**config, "aliases": []}):
        with pytest.raises(ProjectError): service.prepare(changed)
    duplicate = deepcopy(config); duplicate["sources"].append(duplicate["sources"][0])
    with pytest.raises(ProjectError): service.prepare(duplicate)
    assert len(service.history()) == 2


def test_stale_pending_requests_rejected_and_rejected_configuration_can_be_reconsidered(env):
    _, store, service, *_ = env
    stale = service.prepare(manifest("Other"))
    accept(service)
    with pytest.raises(ProjectError, match="catalog changed"):
        service.decide(stale["request_id"], "ACCEPT", reviewer="owner", reason="Outdated review")
    assert len(service.history()) == 1 and len(service.list()["projects"]) == 1
    service.decide(stale["request_id"], "REJECT", reviewer="owner", reason="Reconsider current catalog")
    new = service.prepare(manifest("Other"))
    assert new["request_id"] != stale["request_id"]
    service.decide(new["request_id"], "ACCEPT", reviewer="owner", reason="Current review")
    assert len(service.list()["projects"]) == 2


def test_symlink_or_type_change_after_prepare_blocks_acceptance(env, tmp_path):
    root, store, service, *_ = env
    packet = service.prepare(manifest())
    outside = tmp_path / "outside"; outside.mkdir()
    (root / "Projects").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ProjectError):
        service.decide(packet["request_id"], "ACCEPT", reviewer="owner", reason="Changed scope")
    assert registry_hash(store) is None and service.history() == []
    (root / "Projects").unlink()
    (root / "Docs").mkdir(); (root / "Docs/Lumen.md").mkdir()
    with pytest.raises(ProjectError): service.prepare(manifest())


def test_same_vault_symlink_alias_cannot_hide_overlap(env):
    root, _, service, *_ = env
    (root / "Real").mkdir(); (root / "Projects").symlink_to(root / "Real", target_is_directory=True)
    with pytest.raises(ProjectError): service.prepare(manifest())


def test_wrong_vault_cannot_accept_pending_or_use_current_catalog(env, tmp_path):
    root, store, service, *_ = env
    other = tmp_path / "other"; other.mkdir()
    packet = service.prepare(manifest())
    with pytest.raises(ProjectError):
        ProjectService(store, other).decide(packet["request_id"], "ACCEPT", reviewer="owner", reason="Wrong vault")
    service.decide(packet["request_id"], "ACCEPT", reviewer="owner", reason="Right vault")
    with pytest.raises(ProjectError): ProjectCatalog(store, other)


def test_registry_change_reprocesses_unchanged_source_and_invalidates_old_reviews(env):
    root, store, service, read, _ = env
    rel = "UsageOS/architecture.md"
    source = ingest(env, rel, "UsageOS tracks project usage.\n")
    original = latest(store, rel)
    reviews = ReviewService(store, root, read)
    packet = reviews.prepare(original["plan_id"])
    assert not packet["acceptance_blockers"]
    reviews.decide(packet["review_id"], "ACCEPT", reviewer="owner", reason="Checked")
    store.set_status(rel, "VERIFIED")
    assert not store.touch_seen(rel, hash_file(source))[1]
    accept(service)
    assert store.touch_seen(rel, hash_file(source))[1]
    assert reviews.inspect(packet["review_id"])["status"] == "STALE"
    calls = []
    class NoAccess:
        def __getattr__(self, name): calls.append(name); raise AssertionError(name)
    result = CanonicalExecutor(store, enforcer=NoAccess(), mcp_adapter=NoAccess()).execute_plan(original, "APPLY")
    assert all(r["status"] == "STALE" for r in result) and calls == []
    assert all(r["reason"] == "PROJECT_REGISTRY_CHANGED" for r in result)
    pipeline.handle_file(source, rel, "changed", store)
    new = latest(store, rel)
    assert new["plan_id"] != original["plan_id"]
    assert new["input_snapshot"]["project_registry_hash"] == registry_hash(store)
    assert store.get_plan(original["plan_id"]) == original
    count = store._conn.execute("SELECT count(*) FROM plans").fetchone()[0]
    pipeline.handle_file(source, rel, "changed", store)
    assert store._conn.execute("SELECT count(*) FROM plans").fetchone()[0] == count


def test_watcher_discovers_preexisting_unowned_files_after_onboarding(env):
    root, store, service, *_ = env
    path = ingest(env, "Projects/Lumen/runtime.py", "import fastapi\n")
    assert store.get("Projects/Lumen/runtime.py").entity_status == "UNKNOWN"
    store.set_status("Projects/Lumen/runtime.py", "VERIFIED")
    accept(service)
    watcher = FreyaWatcher(root, store, lambda p, r, k: pipeline.handle_file(p, r, k, store))
    watcher._settle(path)
    assert store.get("Projects/Lumen/runtime.py").entity == "Lumen"
    assert latest(store, "Projects/Lumen/runtime.py")["proposals"]


def test_watcher_skips_external_symlink_before_hashing_or_ingestion(env, tmp_path):
    root, store, *_ = env
    outside = tmp_path / "external.md"; outside.write_text("private")
    link = root / "link.md"; link.symlink_to(outside)
    calls = []
    FreyaWatcher(root, store, lambda *args: calls.append(args))._settle(link)
    assert store.get("link.md") is None and calls == []


def test_builtin_project_can_add_sources_without_retargeting(env):
    _, store, service, *_ = env
    config = {"name": "UsageOS", "canonical_path": "Notion/UsageOS/UsageOS.md", "aliases": [],
              "sources": [{"kind": "chat", "scope": "tree", "path": "Conversations/UsageOS"}]}
    accept(service, config)
    assert ProjectCatalog(store).resolve("Conversations/UsageOS/session.md").entity == "UsageOS"
    assert ProjectCatalog(store).dynamic_names == set()


def test_cli_manifest_preview_accept_resolve_and_bad_inputs(env, tmp_path, capsys):
    root, store, service, *_ = env
    args = ["--db-path", str(store.db_path), "--vault-root", str(root)]
    file = tmp_path / "onboard.json"; file.write_text(json.dumps(manifest()))
    assert project_cli.main([*args, "prepare", str(file)]) == 0
    packet = json.loads(capsys.readouterr().out)
    assert project_cli.main([*args, "show", packet["request_id"]]) == 0
    capsys.readouterr()
    assert project_cli.main([*args, "accept", packet["request_id"], "--reviewer", "owner", "--reason", "Checked"]) == 0
    capsys.readouterr()
    assert project_cli.main([*args, "resolve", "Projects/Lumen/new.md"]) == 0
    assert json.loads(capsys.readouterr().out)["entity"] == "Lumen"
    assert project_cli.main([*args, "history"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 1
    file.write_bytes(b"x" * 65537)
    assert project_cli.main([*args, "prepare", str(file)]) == 2
    assert "xxxxxxxx" not in capsys.readouterr().out
    assert project_cli.main(["--db-path", str(tmp_path / "absent.db"), "list"]) == 2
    capsys.readouterr()
    assert not (tmp_path / "absent.db").exists()


def test_two_connections_serialize_stale_collision_checks(env):
    _, store, service, *_ = env
    a = service.prepare(manifest())
    other_store = FreyaStateStore(store.db_path)
    try:
        other = ProjectService(other_store, service.root)
        b = other.prepare(manifest("Other"))
        service.decide(a["request_id"], "ACCEPT", reviewer="one", reason="First")
        with pytest.raises(ProjectError): other.decide(b["request_id"], "ACCEPT", reviewer="two", reason="Stale")
        assert len(other.list()["projects"]) == 1
    finally:
        other_store._conn.close()


def test_registry_reattribution_preserves_old_graph_evidence_but_withdraws_authority(env):
    _, store, service, *_ = env
    rel = "Projects/Lumen/runtime.py"
    source = ingest(env, rel, "# UsageOS project\nimport fastapi\n")
    original = latest(store, rel)
    old = store.get_active_relationships_for_source("UsageOS")
    assert len(old) == 1
    accept(service)
    pipeline.handle_file(source, rel, "changed", store)
    assert store.get(rel).entity == "Lumen"
    assert store.get_relationship_by_fingerprint(old[0]["fingerprint"])["status"] == "NEEDS_REVIEW"
    assert store.get_relationship_by_fingerprint(old[0]["fingerprint"])["evidence"] == old[0]["evidence"]
    assert len(store.get_active_relationships_for_source("Lumen")) == 1
    assert store.get_plan(original["plan_id"]) == original


def test_newly_ambiguous_attribution_quarantines_previous_graph_support(env):
    _, store, service, *_ = env
    rel = "Projects/Lumen/UsageOS/runtime.py"
    source = ingest(env, rel, "import fastapi\n")
    old = store.get_active_relationships_for_source("UsageOS")[0]
    accept(service)
    pipeline.handle_file(source, rel, "changed", store)
    assert store.get(rel).entity_status == "AMBIGUOUS"
    assert store.get_relationship_by_fingerprint(old["fingerprint"])["status"] == "NEEDS_REVIEW"


def test_registered_chat_cannot_establish_implementation_from_code(env):
    _, store, service, *_ = env
    accept(service)
    ingest(env, "Conversations/Lumen/example.py", "import fastapi\n")
    record = store.get("Conversations/Lumen/example.py")
    assert not record.extracted_knowledge["facts"]
    assert record.extracted_knowledge["review_candidates"][0]["authority_reason"] == "REGISTERED_CHAT_REQUIRES_SPEAKER_REVIEW"
    assert store.get_active_relationships_for_source("Lumen") == []


def test_simultaneous_approvals_cannot_both_pass_the_same_catalog_snapshot(env):
    from concurrent.futures import ThreadPoolExecutor
    _, store, service, *_ = env
    a, b = service.prepare(manifest()), service.prepare(manifest("Other"))
    def decide(request):
        connection = FreyaStateStore(store.db_path)
        try:
            ProjectService(connection, service.root).decide(request["request_id"], "ACCEPT", reviewer="owner", reason="Concurrent approval")
            return "ACCEPTED"
        except ProjectError:
            return "STALE"
        finally:
            connection._conn.close()
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(decide, [a, b])) == ["ACCEPTED", "STALE"]
    assert len(service.history()) == len(service.list()["projects"]) == 1


def test_secret_shaped_configuration_is_rejected_and_actor_fields_are_redacted(env):
    _, store, service, *_ = env
    secret = "sk-ant-api03-" + "a" * 60
    config = manifest(); config["aliases"] = [secret]
    with pytest.raises(ProjectError): service.prepare(config)
    packet = service.prepare(manifest())
    service.decide(packet["request_id"], "REJECT", reviewer=secret, reason="Private " + secret)
    assert secret not in json.dumps(service.history())
    assert store._conn.execute("SELECT count(*) FROM project_requests").fetchone()[0] == 1


def test_system_alias_above_vault_does_not_reject_confined_sources(env, tmp_path):
    root, store, service, *_ = env
    accept(service)
    alias = tmp_path / "vault-alias"; alias.symlink_to(root, target_is_directory=True)
    source = root / "Projects/Lumen/runtime.py"
    source.parent.mkdir(parents=True); source.write_text("import fastapi\n")
    rel = "Projects/Lumen/runtime.py"
    store.touch_seen(rel, hash_file(source))
    pipeline.handle_file(alias / rel, rel, "changed", store)
    assert store.get(rel).entity == "Lumen"


def test_symlink_loop_is_reported_as_scope_error_without_breaking_watcher(env):
    root, store, service, *_ = env
    (root / "Projects").symlink_to(root / "Projects", target_is_directory=True)
    with pytest.raises(ProjectError): service.prepare(manifest())
    calls = []
    FreyaWatcher(root, store, lambda *args: calls.append(args))._settle(root / "Projects/a.md")
    assert calls == []
