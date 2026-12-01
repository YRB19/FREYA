"""Reviewed project associations. Configuration grants no canonical write scope."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import time
import uuid

from .classifier import redact_for_extraction
from .entity_resolver import ENTITY_REGISTRY, EntityResolution, resolve_entity


class ProjectError(ValueError):
    pass


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _digest(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def _configs(store):
    return [json.loads(r[0]) for r in store._conn.execute("SELECT config_json FROM projects ORDER BY name")]


def registry_hash(store):
    configs = _configs(store)
    return _digest(configs) if configs else None


def plan_registry_current(store, plan):
    return plan.get("input_snapshot", {}).get("project_registry_hash") == registry_hash(store)


def _path(value):
    if (not isinstance(value, str) or not value or len(value) > 400 or
            "\\" in value or any(ord(c) < 32 or ord(c) == 127 for c in value) or
            str(PurePosixPath(value)) != value or PurePosixPath(value).is_absolute() or
            any(p.startswith(".") for p in PurePosixPath(value).parts)):
        raise ProjectError("paths must be normalized vault-relative paths without hidden or parent components")
    if redact_for_extraction(value) != value:
        raise ProjectError("secret-shaped configuration is not allowed")
    return value


def _contains(source, path):
    a, b = source["path"].casefold(), path.casefold()
    return a == b or (source["scope"] == "tree" and b.startswith(a + "/"))


def confined_path(root, rel):
    """Check links inside the resolved vault, allowing OS aliases above it."""
    root = Path(root).resolve()
    parts = PurePosixPath(rel).parts
    try:
        valid = (bool(parts) and not PurePosixPath(rel).is_absolute() and ".." not in parts and
                 not any(root.joinpath(*parts[:i]).is_symlink() for i in range(1, len(parts) + 1)) and
                 (root / rel).resolve().is_relative_to(root))
    except (OSError, RuntimeError, ValueError):
        valid = False
    if not valid:
        raise ProjectError("associated path must stay inside the vault without symlinks")


class ProjectCatalog:
    def __init__(self, store, vault_root=None):
        self.configs = _configs(store)
        self.hash = _digest(self.configs) if self.configs else None
        self.root = Path(vault_root).resolve() if vault_root is not None else None
        if self.root and any(c["vault_root"] != str(self.root) for c in self.configs):
            raise ProjectError("project configuration belongs to a different vault")
        self.targets = {e.name: e.vault_note for e in ENTITY_REGISTRY}
        self.targets.update({c["name"]: c["canonical_path"] for c in self.configs})
        self.dynamic_names = {c["name"] for c in self.configs} - {e.name for e in ENTITY_REGISTRY}

    def binding(self, rel):
        matches = [(c, s) for c in self.configs for s in c["sources"] if _contains(s, rel)]
        return matches[0] if matches else None

    def resolve(self, rel, content=None):
        original = resolve_entity(rel, content)
        binding = self.binding(rel)
        if not binding:
            # Aliases aid discovery, never establish new ownership by themselves.
            mentions = {c["name"]: 0.55 for c in self.configs if content and
                        any(re.search(r"(?<!\w)" + re.escape(a) + r"(?!\w)", content, re.I)
                            for a in (c["name"], *c["aliases"]))}
            if mentions and original.confidence != "HIGH":
                candidates = {**original.candidates, **mentions}
                return EntityResolution(status="AMBIGUOUS", candidates=candidates,
                    evidence=original.evidence + [{"signal": "unbound_project_mention", "entity": n} for n in mentions])
            return original
        config, source = binding
        strong = {name for name, score in original.candidates.items() if score >= 0.75}
        evidence = original.evidence + [{"signal": "registered_source", "entity": config["name"],
                                         "path": source["path"], "kind": source["kind"]}]
        if strong - {config["name"]}:
            return EntityResolution(status="AMBIGUOUS", candidates={**original.candidates, config["name"]: 0.95},
                                    evidence=evidence)
        return EntityResolution(status="RESOLVED", entity=config["name"], confidence="HIGH",
                                candidates={config["name"]: 0.95}, evidence=evidence)


class ProjectService:
    def __init__(self, store, vault_root):
        self.store = store
        self.root = Path(vault_root).resolve()
        if not self.root.is_dir():
            raise ProjectError("vault root must be an existing directory")

    def _validate(self, manifest):
        if not isinstance(manifest, dict) or set(manifest) != {"name", "canonical_path", "aliases", "sources"}:
            raise ProjectError("manifest requires exactly name, canonical_path, aliases and sources")
        name = manifest["name"]
        builtins = {e.name: e for e in ENTITY_REGISTRY}
        if not isinstance(name, str) or (name not in builtins and not re.fullmatch(r"[A-Za-z][A-Za-z0-9 _:-]{0,79}", name)) or name != name.strip():
            raise ProjectError("project name must be 1..80 simple characters")
        target = _path(manifest["canonical_path"])
        if not target.startswith("Notion/") or not target.endswith(".md"):
            raise ProjectError("canonical target must be an explicit Markdown path under Notion/")
        aliases, sources = manifest["aliases"], manifest["sources"]
        if (not isinstance(aliases, list) or len(aliases) > 30 or any(
                not isinstance(a, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _:-]{0,79}", a) or a != a.strip() for a in aliases)):
            raise ProjectError("aliases must be at most 30 simple names of 1..80 characters")
        if len({a.casefold() for a in [name, *aliases]}) != len(aliases) + 1:
            raise ProjectError("duplicate project names or aliases")
        if not isinstance(sources, list) or not 1 <= len(sources) <= 100:
            raise ProjectError("provide 1..100 explicit source associations")
        normalized = []
        for source in sources:
            if (not isinstance(source, dict) or set(source) != {"kind", "path", "scope"} or
                    not isinstance(source["kind"], str) or not isinstance(source["scope"], str) or
                    source["kind"] not in {"repository", "document", "chat"} or source["scope"] not in {"file", "tree"}):
                raise ProjectError("sources require kind (repository/document/chat), path and scope (file/tree)")
            rel = _path(source["path"])
            if rel.split("/")[0].casefold() == "notion":
                raise ProjectError("canonical content cannot be registered as source evidence")
            if source["kind"] == "repository" and source["scope"] != "tree":
                raise ProjectError("repository sources require tree scope")
            normalized.append(dict(source))
        config = {"name": name, "canonical_path": target, "aliases": sorted(aliases, key=str.casefold),
                  "sources": sorted(normalized, key=lambda s: (s["path"].casefold(), s["kind"], s["scope"])),
                  "vault_root": str(self.root)}
        if redact_for_extraction(_json(config)) != _json(config):
            raise ProjectError("secret-shaped configuration is not allowed")
        catalog = ProjectCatalog(self.store, self.root)
        old = next((c for c in catalog.configs if c["name"].casefold() == name.casefold()), None)
        if old and (old["name"] != name or old["canonical_path"] != target or
                    not set(old["aliases"]).issubset(aliases) or any(s not in normalized for s in old["sources"])):
            raise ProjectError("existing projects only accept additive associations/aliases; renames, removal and retargeting need migration")
        for other_name, other_path in catalog.targets.items():
            if other_name.casefold() == name.casefold():
                if other_name != name or other_path != target:
                    raise ProjectError("existing project name or canonical target cannot be overridden")
            elif other_path and other_path.casefold() == target.casefold():
                raise ProjectError("canonical target already belongs to another project")
        occupied = {}
        for e in ENTITY_REGISTRY:
            for alias in (e.name, *e.content_aliases):
                occupied[alias.casefold()] = e.name
        for c in catalog.configs:
            for alias in (c["name"], *c["aliases"]):
                occupied[alias.casefold()] = c["name"]
        if any(a.casefold() in occupied and occupied[a.casefold()] != name for a in (name, *aliases)):
            raise ProjectError("project name or alias collides with an existing entity")
        associations = [(c["name"], s) for c in catalog.configs if c["name"] != name for s in c["sources"]]
        for i, source in enumerate(normalized):
            for other_name, other in associations + [(name, s) for s in normalized[:i]]:
                if _contains(source, other["path"]) or _contains(other, source["path"]):
                    raise ProjectError("source associations overlap; select disjoint files/trees")
            result = resolve_entity(source["path"])
            if any(n != name and weight >= 0.75 for n, weight in result.candidates.items()):
                raise ProjectError("source path strongly identifies a different built-in entity")
        # Resolve every root again at acceptance; missing future paths are allowed.
        for rel in (target, *(s["path"] for s in normalized)):
            confined_path(self.root, rel)
        if (self.root / target).exists() and not (self.root / target).is_file():
            raise ProjectError("canonical target is not a file")
        for source in normalized:
            path = self.root / source["path"]
            if path.exists() and (path.is_dir() != (source["scope"] == "tree")):
                raise ProjectError("source scope does not match its filesystem type")
        return config, catalog

    def prepare(self, manifest):
        config, catalog = self._validate(manifest)
        payload = {"configuration": config, "base_registry_hash": catalog.hash,
                   "effect": "Associate sources and generate plans only; no canonical write authority."}
        request_id = "project-" + uuid.uuid4().hex
        with self.store._cursor() as cur:
            cur.execute("INSERT OR IGNORE INTO project_requests VALUES (?,?,?)", (request_id, _json(payload), time.time()))
        return {"request_id": request_id, **payload}

    def inspect(self, request_id):
        row = self.store._conn.execute("SELECT payload_json FROM project_requests WHERE request_id=?", (request_id,)).fetchone()
        if not row:
            raise ProjectError("project request not found")
        payload = json.loads(row[0])
        event = self.store._conn.execute("SELECT * FROM project_events WHERE request_id=?", (request_id,)).fetchone()
        return {"request_id": request_id, **payload, "recorded_decision": dict(event) if event else None,
                "fresh": payload["base_registry_hash"] == registry_hash(self.store)}

    def decide(self, request_id, decision, *, reviewer, reason):
        if decision not in {"ACCEPT", "REJECT"}:
            raise ProjectError("decision must be ACCEPT or REJECT")
        if any(not isinstance(v, str) or not v.strip() or len(v) > 2000 for v in (reviewer, reason)):
            raise ProjectError("reviewer and reason must be nonempty and at most 2000 characters")
        reviewer, reason = (redact_for_extraction(v.strip()) for v in (reviewer, reason))
        # Serialize approval with all other registrations. Never bless a stale
        # collision check or a partially persisted event/configuration pair.
        with self.store._cursor() as cur:
            cur.execute("BEGIN IMMEDIATE")
            packet = self.inspect(request_id)
            prior = packet["recorded_decision"]
            if prior:
                if prior["decision"] != decision:
                    raise ProjectError("request already decided; prepare a fresh request")
                return {"request_id": request_id, "decision": decision, "replayed": True}
            if decision == "ACCEPT":
                if not packet["fresh"]:
                    raise ProjectError("project catalog changed; prepare and inspect a fresh request")
                config = packet["configuration"]
                if config["vault_root"] != str(self.root):
                    raise ProjectError("project request belongs to a different vault")
                manifest = {k: v for k, v in config.items() if k != "vault_root"}
                checked, _ = self._validate(manifest)
                cur.execute("INSERT INTO projects VALUES (?,?) ON CONFLICT(name) DO UPDATE SET config_json=excluded.config_json",
                            (checked["name"], _json(checked)))
            cur.execute("INSERT INTO project_events (request_id,decision,reviewer,reason,created_at) VALUES (?,?,?,?,?)",
                        (request_id, decision, reviewer, reason, time.time()))
        return {"request_id": request_id, "decision": decision, "replayed": False,
                "effect": "No files written. Reconciliation will re-evaluate sources under the new catalog."}

    def list(self):
        catalog = ProjectCatalog(self.store, self.root)
        return {"registry_hash": catalog.hash, "projects": catalog.configs,
                "builtin_entities": [{"name": e.name, "canonical_path": e.vault_note} for e in ENTITY_REGISTRY],
                "write_authority": "Unchanged; new project APPLY scope is not integrated."}

    def history(self):
        return [dict(r) for r in self.store._conn.execute("SELECT * FROM project_events ORDER BY id")]
