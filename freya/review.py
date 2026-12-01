"""Snapshot-bound operator review. No enforcer or canonical mutation calls."""
from __future__ import annotations

import difflib
import hashlib
import json
from pathlib import Path, PurePosixPath
import time

from .canonical_executor import (
    CanonicalExecutor, ExecutorError, WRITE_ACTIONS, scan_proposal_for_secrets,
    validate_provenance,
)
from .classifier import redact_for_extraction
from .knowledge_extractor import EXTRACTOR_VERSION
from .markdown_sections import section_parts, SectionError
from .state_store import hash_file
from .projects import ProjectCatalog, ProjectError
from .conversations import is_conversation_path, PARSER_VERSION, plan_conversation_current


class ReviewError(ValueError):
    pass


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _digest(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def _hash_text(value):
    return hashlib.sha256(value.encode()).hexdigest() if isinstance(value, str) else None


def _redact(value):
    if isinstance(value, str):
        return redact_for_extraction(value)
    if isinstance(value, list):
        return [_redact(v) for v in value]
    if isinstance(value, dict):
        return {redact_for_extraction(str(k)): _redact(v) for k, v in value.items()}
    return value


def _relative(path):
    return (isinstance(path, str) and bool(path) and "\\" not in path and "\0" not in path and
            bool(PurePosixPath(path).parts) and str(PurePosixPath(path)) == path and
            not PurePosixPath(path).is_absolute() and ".." not in PurePosixPath(path).parts)


class ReviewService:
    def __init__(self, store, vault_root, canonical_read):
        self.store = store
        self.root = Path(vault_root).resolve()
        # A strict read: None means confirmed absence; errors must raise.
        self.read = canonical_read

    def list_plans(self, *, project=None, limit=50, offset=0, include_empty=False, undecided=False):
        if not 1 <= limit <= 200 or offset < 0:
            raise ReviewError("limit must be 1..200 and offset nonnegative")
        # One SQL pass; listing never hashes sources or calls MCP.
        rows = self.store._conn.execute('''SELECT latest.*,
            (SELECT decision FROM review_decisions d WHERE d.plan_id=latest.plan_id
             ORDER BY id DESC LIMIT 1) AS recorded_decision FROM (
            SELECT p.*, row_number() OVER (PARTITION BY source_file
            ORDER BY created_at DESC, rowid DESC) AS rank FROM plans p)
            AS latest WHERE rank=1 ORDER BY created_at DESC, plan_id''').fetchall()
        items = []
        for row in rows:
            plan = json.loads(row["plan_json"])
            if (not include_empty and not plan.get("proposals")) or (undecided and row["recorded_decision"]):
                continue
            projects = sorted({p.get("entity") for p in plan.get("proposals", []) if p.get("entity")})
            if project and project not in projects:
                continue
            items.append({"plan_id": row["plan_id"], "source_file": row["source_file"],
                          "projects": projects, "origin": row["origin"],
                          "summary": plan.get("summary", {}),
                          "recorded_decision": row["recorded_decision"],
                          "freshness": "NOT_CHECKED"})
        return _redact({"total": len(items), "limit": limit, "offset": offset,
                        "plans": items[offset:offset + limit]})

    def _latest_decision(self, plan_id):
        row = self.store._conn.execute(
            "SELECT * FROM review_decisions WHERE plan_id=? ORDER BY id DESC LIMIT 1", (plan_id,),
        ).fetchone()
        return dict(row) if row else None

    def _context(self, plan_id):
        plan = self.store.get_plan(plan_id)
        row = self.store._conn.execute("SELECT source_file FROM plans WHERE plan_id=?", (plan_id,)).fetchone()
        if not plan or not row:
            raise ReviewError("plan not found")
        if (not isinstance(plan.get("input_snapshot", {}), dict) or
                not isinstance(plan.get("proposals"), list) or
                any(not isinstance(p, dict) for p in plan["proposals"])):
            raise ReviewError("malformed plan; replan before review")
        if (plan.get("input_snapshot", {}).get("source_file") is not None and
                not isinstance(plan["input_snapshot"]["source_file"], str)):
            raise ReviewError("invalid source identity")
        for p in plan["proposals"]:
            if (not isinstance(p.get("provenance") or {}, dict) or
                    any(p.get(k) is not None and not isinstance(p[k], str)
                        for k in ("canonical_path", "entity", "section"))):
                raise ReviewError("malformed proposal metadata; replan before review")
            if ((p.get("provenance") or {}).get("source_file") is not None and
                    not isinstance(p["provenance"]["source_file"], str)):
                raise ReviewError("invalid source identity")
        issues = []
        if plan.get("origin") != "PRODUCTION":
            issues.append("NONPRODUCTION_PLAN")
        if plan.get("input_snapshot", {}).get("extractor_version") != EXTRACTOR_VERSION:
            issues.append("OUTDATED_OR_MISSING_EXTRACTOR_VERSION")
        if not plan_conversation_current(self.store, plan):
            issues.append("OUTDATED_OR_MISSING_CONVERSATION_PARSER_VERSION")
        source = row["source_file"]
        latest = self.store._conn.execute(
            "SELECT plan_id FROM plans WHERE source_file IS ? ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (source,),
        ).fetchone()[0]
        if latest != plan_id:
            issues.append("SUPERSEDED_PLAN")
        sources = {source, plan.get("input_snapshot", {}).get("source_file")}
        for p in plan.get("proposals", []):
            sources.add((p.get("provenance") or {}).get("source_file"))
        # Relationship proposals can aggregate several sources. Bind the
        # supporting graph and every recorded source, not just its last file.
        relationship_entities = {p.get("entity") for p in plan.get("proposals", [])
                                 if p.get("section") == "Relationships" and p.get("entity")}
        graph = []
        if relationship_entities:
            for relationship in self.store.get_relationships_for_entities(sorted(relationship_entities)):
                if relationship["status"] in {"ACTIVE", "SUPERSEDED"}:
                    graph.append({k: relationship[k] for k in ("fingerprint", "status", "temporal_status",
                                  "confidence", "evidence", "source_files")})
                    sources.update(relationship["source_files"])
        sources.discard(None)
        sources.discard("")
        if any(not isinstance(rel, str) for rel in sources):
            raise ReviewError("invalid source identity")
        if not source or not sources:
            issues.append("MISSING_SOURCE_IDENTITY")
        source_context = {}
        for rel in sorted(sources):
            record = self.store.get(rel)
            digest = None
            try:
                path = self.root / rel
                if not _relative(rel) or not path.resolve().is_relative_to(self.root):
                    raise ValueError("source outside vault")
                digest = hash_file(path)
            except (OSError, ValueError):
                issues.append("SOURCE_UNAVAILABLE:" + rel)
            source_context[rel] = {
                "disk_hash": digest, "ledger_hash": record.content_hash if record else None,
                "extracted_hash": record.extracted_content_hash if record else None,
                "extractor_version": record.extraction_version if record else None,
                "entity": record.entity if record else None,
                "entity_status": record.entity_status if record else None,
                "multi_entities": record.multi_entities if record else None,
            }
            if (not record or not digest or record.content_hash != digest or
                    record.extracted_content_hash != digest or record.extraction_version != EXTRACTOR_VERSION):
                issues.append("SOURCE_NOT_CURRENT:" + rel)
            if is_conversation_path(rel):
                knowledge = (record.extracted_knowledge or {}) if record else {}
                model = knowledge.get("conversation")
                version = knowledge.get("conversation_parser_version")
                source_context[rel].update(conversation_parser_version=version,
                    conversation_model_hash=_digest(model) if isinstance(model, dict) else None)
                if type(version) is not int or version != PARSER_VERSION:
                    issues.append("SOURCE_CONVERSATION_PARSER_NOT_CURRENT:" + rel)
                if (not isinstance(model, dict) or model.get("status") != "VALID" or
                        type(model.get("parser_version")) is not int or model.get("parser_version") != PARSER_VERSION or
                        model.get("source_file") != rel or model.get("source_hash") != digest):
                    issues.append("STRUCTURED_CONVERSATION_INVALID_OR_UNBOUND:" + rel)
        canonical = {}
        for path in sorted({p.get("canonical_path") for p in plan.get("proposals", []) if p.get("canonical_path")}):
            if (not _relative(path) or PurePosixPath(path).parts[0] != "Notion" or
                    not (self.root / path).resolve().is_relative_to(self.root)):
                canonical[path] = {"state": "INVALID_PATH", "hash": None}
                issues.append("INVALID_CANONICAL_PATH:" + path)
                continue
            try:
                content = self.read(path)
                if content is not None and not isinstance(content, str):
                    raise ValueError("invalid read result")
                canonical[path] = {"state": "ABSENT" if content is None else "PRESENT", "hash": _hash_text(content)}
            except Exception:
                canonical[path] = {"state": "UNAVAILABLE", "hash": None}
                issues.append("CANONICAL_READ_UNAVAILABLE:" + path)
        context = {"plan_hash": _digest(plan), "latest_plan_id": latest,
                      "vault_root": str(self.root), "state_db": str(Path(self.store.db_path).resolve()),
                      "relationship_graph_hash": _digest(sorted(graph, key=lambda r: r["fingerprint"])),
                      "extractor_version": EXTRACTOR_VERSION, "sources": source_context,
                      "canonical": canonical, "issues": sorted(set(issues))}
        try:
            catalog = ProjectCatalog(self.store, self.root)
            if catalog.hash is not None or "project_registry_hash" in plan.get("input_snapshot", {}):
                context["project_registry_hash"] = catalog.hash
                if plan.get("input_snapshot", {}).get("project_registry_hash") != catalog.hash:
                    context["issues"].append("PROJECT_REGISTRY_CHANGED")
            if catalog.hash is not None:
                for rel in source_context:
                    record = self.store.get(rel)
                    value = (record.extracted_knowledge or {}).get("project_registry_hash") if record else None
                    source_context[rel]["project_registry_hash"] = value
                    if value != catalog.hash:
                        context["issues"].append("SOURCE_PROJECT_REGISTRY_NOT_CURRENT:" + rel)
        except ProjectError:
            context["issues"].append("PROJECT_VAULT_MISMATCH")
        if "candidate_resolution" in plan.get("input_snapshot", {}):
            from .candidates import resolution_binding
            binding = resolution_binding(self, plan["input_snapshot"]["candidate_resolution"])
            context["candidate_resolution"] = binding
            if not binding["valid"]:
                context["issues"].append("CANDIDATE_RESOLUTION_CHANGED_OR_STALE")
        return plan, context

    def _packet(self, plan, context):
        problems = list(context["issues"])
        if any(p.get("entity") in ProjectCatalog(self.store).dynamic_names for p in plan.get("proposals", [])):
            problems.append("PROJECT_WRITE_SCOPE_NOT_INTEGRATED")
        try:
            proposals = CanonicalExecutor._validated_proposals(plan)
            ordered = [proposals[pid] for pid in CanonicalExecutor._topological_order(proposals)]
        except (ExecutorError, TypeError, KeyError):
            problems.append("INVALID_PROPOSAL_GRAPH")
            ordered = []
        previews = []
        if not ordered:
            problems.append("EMPTY_OR_INVALID_PLAN")
        notes = {}
        sections = {}
        for p in ordered:
            action, path = p["action"], p.get("canonical_path")
            preview = {k: p.get(k) for k in ("proposal_id", "action", "entity", "canonical_path", "section",
                        "reason", "confidence", "risk", "temporal_state", "evidence", "provenance", "escalation_packet", "depends_on")}
            preview["diff"] = ""
            if action in {"ESCALATE", "BLOCKED"} or p.get("requires_escalation"):
                problems.append("UNRESOLVED_PROPOSAL:" + p["proposal_id"])
            if action in WRITE_ACTIONS:
                if (validate_provenance(p) or scan_proposal_for_secrets(p) or
                        _redact(p.get("current_content")) != p.get("current_content")):
                    problems.append("INVALID_OR_SECRET_WRITE:" + p["proposal_id"])
                if action == "CREATE" and p.get("current_content") is not None:
                    problems.append("CREATE_REQUIRES_ABSENT_TARGET:" + p["proposal_id"])
                expected = {"state": "ABSENT" if p.get("current_content") is None else "PRESENT",
                            "hash": _hash_text(p.get("current_content"))}
                if context["canonical"].get(path) != expected:
                    problems.append("CANONICAL_SNAPSHOT_CHANGED:" + p["proposal_id"])
                try:
                    old = notes.get(path, p.get("current_content"))
                    seen = sections.setdefault(path, {})
                    replacement = action in {"UPDATE", "REPLACE_SECTION", "REMOVE_RELATIONSHIP"}
                    if path in notes and (action == "CREATE" or notes[path] is None):
                        raise ValueError("mixed creation batch")
                    if p.get("section") in seen and (replacement or seen[p.get("section")]):
                        raise ValueError("overlapping replacement")
                    seen[p.get("section")] = replacement
                    if action == "CREATE":
                        new = p["proposed_content"]
                    else:
                        parts = section_parts(old, p["section"])
                        body = p["proposed_content"].strip("\r\n")
                        if not replacement:
                            original = parts.body.rstrip("\r\n")
                            body = original + ("\n" if original else "") + body
                        new = parts.prefix + body + ("\n\n" if parts.suffix else "\n") + parts.suffix
                    preview["diff"] = "\n".join(difflib.unified_diff(
                        (old or "").splitlines(), new.splitlines(), lineterm="",
                        fromfile=path + " (before)", tofile=path + " (intended)",
                    )) + "\n"
                    notes[path] = new
                except (SectionError, ValueError, TypeError):
                    problems.append("UNPREVIEWABLE_WRITE:" + p["proposal_id"])
            previews.append(preview)
        return _redact({"plan_id": plan["plan_id"], "origin": plan.get("origin"),
                        "candidate_resolution": plan.get("input_snapshot", {}).get("candidate_resolution"),
                        "projects": sorted({p["entity"] for p in ordered if p.get("entity")}),
                        "proposals": previews, "acceptance_blockers": sorted(set(problems)),
                        "effect": "Decision only; no canonical write or promotion of ambiguous claims.",
                        "diff_note": "Intended section changes; boundary newline normalization is allowed."})

    def prepare(self, plan_id):
        plan, context = self._context(plan_id)
        packet = self._packet(plan, context)
        review_id = "review-" + _digest({"context": context, "packet": packet})[:32]
        with self.store._cursor() as cur:
            cur.execute("INSERT OR IGNORE INTO review_packets VALUES (?,?,?,?,?)",
                        (review_id, plan_id, _json(context), _json(packet), time.time()))
        return {"review_id": review_id, **packet}

    def _load(self, review_id):
        row = self.store._conn.execute("SELECT * FROM review_packets WHERE review_id=?", (review_id,)).fetchone()
        if not row:
            raise ReviewError("review not found")
        return dict(row)

    def inspect(self, review_id):
        row = self._load(review_id)
        _, context = self._context(row["plan_id"])
        latest = self._latest_decision(row["plan_id"])
        changed = context != json.loads(row["context_json"])
        status = "STALE" if changed else (latest["decision"] if latest and latest["review_id"] == review_id else "PENDING")
        return _redact({"review_id": review_id, "status": status, "latest_decision": latest,
                        "current_issues": context["issues"], **json.loads(row["packet_json"])})

    def decide(self, review_id, decision, *, reviewer, reason):
        if decision not in {"ACCEPT", "REJECT"}:
            raise ReviewError("decision must be ACCEPT or REJECT")
        if not isinstance(reviewer, str) or not reviewer.strip() or not isinstance(reason, str) or not reason.strip():
            raise ReviewError("reviewer and reason are required")
        row = self._load(review_id)
        if decision == "ACCEPT":
            current = self.inspect(review_id)
            if current["status"] == "STALE" or current["acceptance_blockers"]:
                raise ReviewError("review is stale or has acceptance blockers; inspect and replan")
        # Rejection/revocation remains possible even during an MCP outage.
        with self.store._cursor() as cur:
            cur.execute("INSERT INTO review_decisions (review_id,plan_id,decision,reviewer,reason,created_at) VALUES (?,?,?,?,?,?)",
                        (review_id, row["plan_id"], decision, redact_for_extraction(reviewer.strip()),
                         redact_for_extraction(reason.strip()), time.time()))
            decision_id = cur.lastrowid
        return {"decision_id": decision_id, "review_id": review_id, "decision": decision,
                "effect": "Recorded only; no canonical writes."}

    def history(self, plan_id):
        if not self.store.get_plan(plan_id):
            raise ReviewError("plan not found")
        return _redact([dict(r) for r in self.store._conn.execute(
            "SELECT * FROM review_decisions WHERE plan_id=? ORDER BY id", (plan_id,))])

    def authorize_apply(self, plan_id, review_id):
        row = self._load(review_id)
        if row["plan_id"] != plan_id:
            raise ReviewError("review belongs to another plan")
        current = self.inspect(review_id)
        if current["status"] != "ACCEPT" or current["acceptance_blockers"]:
            raise ReviewError("a current accepted review without blockers is required")
        return self.store.get_plan(plan_id)
