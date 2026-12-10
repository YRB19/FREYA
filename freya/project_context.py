"""Bounded, deterministic retrieval of cached project evidence; no write APIs."""
from collections import Counter
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from .classifier import METADATA_FILE_NAMES, classify, redact_for_extraction
from .conversations import is_conversation_path, PARSER_VERSION
from .knowledge_extractor import EXTRACTOR_VERSION
from .projects import ProjectCatalog, ProjectError, confined_path
from .readonly_db import ReadOnlyStateView
from .review import _digest, _redact, _relative


class ContextError(ValueError):
    pass


MAX_FILES = 10000
MAX_PROJECT_SOURCES = 1000
MAX_ITEMS = 20000
MAX_SOURCE_BYTES = 500000
MAX_VERIFY_BYTES = 5000000
KINDS = {"fact", "candidate", "chat", "operator_statement"}


def _extraction_eligibility(path):
    """Current filename rules only: no source read, cache trust or authority."""
    path = Path(path)
    if path.name in METADATA_FILE_NAMES:
        return "SOURCE_METADATA"
    classification = classify(path)
    if classification.ignorable:
        return "SOURCE_IGNORED"
    if (is_conversation_path(str(path)) or classification.category in {
            "source_code", "documentation", "project_specification", "configuration"}):
        return "SUPPORTED_FORMAT"
    return "UNSUPPORTED_EXTRACTION_FORMAT"


class ProjectContext:
    def __init__(self, db_path, vault_root):
        self.view = ReadOnlyStateView(db_path)
        self.root = Path(vault_root).expanduser().resolve()

    def _inventory(self, conn, project):
        catalog = ProjectCatalog(SimpleNamespace(_conn=conn), self.root)
        names = [n for n in catalog.targets if n.casefold() == project.casefold()]
        if len(names) != 1:
            raise ContextError("unknown project; use a built-in or accepted project name")
        name = names[0]
        rows = conn.execute('''SELECT path,entity,entity_status,entity_candidates,multi_entities,
            status,classification,content_hash,extracted_content_hash,extraction_version,
            processing_registry_hash,last_processed_ts FROM files ORDER BY path LIMIT ?''',
            (MAX_FILES + 1,)).fetchall()
        if len(rows) > MAX_FILES:
            raise ContextError("catalog exceeds the 10000-file retrieval budget")
        sources = []
        for row in rows:
            item = dict(row)
            binding = catalog.binding(item["path"])
            resolution = catalog.resolve(item["path"])
            # Present ownership wins over an old extraction's attribution.
            strong = {n for n, score in resolution.candidates.items() if score >= .75}
            if (binding and binding[0]["name"] != name) or (strong and name not in strong):
                continue
            cached = item["entity"] == name or name in json.loads(item["multi_entities"] or "[]")
            mentioned = name in json.loads(item["entity_candidates"] or "{}")
            associated = bool(binding and binding[0]["name"] == name)
            if not (cached or mentioned or associated):
                continue
            issues = []
            if not _relative(item["path"]):
                issues.append("INVALID_SOURCE_PATH")
            if not cached or item["entity_status"] not in {"RESOLVED", "MULTI_ENTITY"}:
                issues.append("ATTRIBUTION_UNRESOLVED")
            if resolution.status == "AMBIGUOUS":
                issues.append("ATTRIBUTION_UNRESOLVED")
            if item["status"] in {"UNAVAILABLE", "FAILED", "IGNORED"}:
                issues.append("SOURCE_" + item["status"])
            if item["extraction_version"] != EXTRACTOR_VERSION:
                issues.append("EXTRACTION_OUTDATED")
            if not item["content_hash"] or item["content_hash"] != item["extracted_content_hash"]:
                issues.append("EXTRACTION_HASH_MISMATCH")
            if item["processing_registry_hash"] != catalog.hash:
                issues.append("CATALOG_CHANGED")
            eligibility = _extraction_eligibility(item["path"])
            if eligibility != "SUPPORTED_FORMAT":
                issues.append(eligibility)
            sources.append({**item, "source_kind": binding[1]["kind"] if binding else "unregistered",
                            "extraction_eligibility": eligibility,
                            "issues": sorted(set(issues)), "source_freshness": "NOT_CHECKED"})
        if len(sources) > MAX_PROJECT_SOURCES:
            raise ContextError("project exceeds the 1000-source retrieval budget")
        return name, catalog, sources

    def _verify(self, sources):
        remaining = MAX_VERIFY_BYTES
        for source in sources:
            if not source['extracted_content_hash']:
                source['source_freshness'] = 'SNAPSHOT_UNAVAILABLE'
                source['issues'] = sorted(set(source['issues'] + ['SNAPSHOT_UNAVAILABLE']))
                continue
            state = "SOURCE_UNAVAILABLE"
            try:
                confined_path(self.root, source["path"])
                path = self.root / source["path"]
                if not path.is_file():
                    raise OSError()
                if remaining <= 0:
                    state = "VERIFICATION_BUDGET_EXCEEDED"
                else:
                    with path.open("rb") as handle:
                        data = handle.read(min(MAX_SOURCE_BYTES, remaining) + 1)
                    remaining -= len(data)
                    if len(data) > MAX_SOURCE_BYTES:
                        state = "SOURCE_TOO_LARGE"
                    elif remaining < 0:
                        state = "VERIFICATION_BUDGET_EXCEEDED"
                    else:
                        state = ("SOURCE_MATCH" if hashlib.sha256(data).hexdigest() == source["extracted_content_hash"]
                                 else "SOURCE_CHANGED")
            except (OSError, ValueError, RuntimeError, ProjectError):
                pass
            source["source_freshness"] = state
            if state != "SOURCE_MATCH":
                source["issues"] = sorted(set(source["issues"] + [state]))

    @staticmethod
    def _page(limit, offset):
        if type(limit) is not int or not 1 <= limit <= 200 or type(offset) is not int or offset < 0:
            raise ContextError("limit must be 1..200 and offset nonnegative")

    @staticmethod
    def _base(name, catalog):
        return {"project": name, "canonical_path": catalog.targets[name],
                "project_registry_hash": catalog.hash, "canonical_freshness": "NOT_CHECKED",
                "effect": "Read-only cached evidence; no approval, execution or model calls. Source hash checks do not validate canonical state or review freshness."}

    def overview(self, project, *, limit=50, offset=0, verify_sources=False):
        self._page(limit, offset)
        with self.view._conn_ro() as conn:
            conn.execute("BEGIN")  # One consistent database snapshot, including decisions/catalog.
            name, catalog, sources = self._inventory(conn, project)
            page = sources[offset:offset + limit]
            if verify_sources:
                self._verify(page)
            for source in page:
                self._knowledge(conn, source)
                row = conn.execute('''SELECT plan_id FROM plans WHERE source_file=?
                    ORDER BY created_at DESC,rowid DESC LIMIT 1''', (source["path"],)).fetchone()
                source["latest_plan"] = None
                if row:
                    decision = conn.execute('''SELECT review_id,decision,created_at FROM review_decisions
                        WHERE plan_id=? ORDER BY id DESC LIMIT 1''', (row[0],)).fetchone()
                    source["latest_plan"] = {"plan_id": row[0],
                        "recorded_review": dict(decision) if decision else None,
                        "review_freshness": "NOT_CHECKED"}
            return _redact({**self._base(name, catalog), "total_sources": len(sources),
                "configured_sources": next((c["sources"] for c in catalog.configs if c["name"] == name), []),
                "cached_status_counts": dict(Counter(s["status"] for s in sources)),
                "limit": limit, "offset": offset, "sources": page})

    def _knowledge(self, conn, source):
        row = conn.execute("SELECT extracted_knowledge FROM files WHERE path=?", (source["path"],)).fetchone()
        knowledge = json.loads(row[0] or "{}")
        if knowledge.get("project_registry_hash") != source["processing_registry_hash"]:
            source["issues"].append("EXTRACTION_CATALOG_MISMATCH")
        if knowledge.get("extractor_version") != EXTRACTOR_VERSION:
            source["issues"].append("EXTRACTION_PAYLOAD_OUTDATED")
        model = knowledge.get("conversation")
        if is_conversation_path(source["path"]):
            if (type(knowledge.get("conversation_parser_version")) is not int or
                    knowledge["conversation_parser_version"] != PARSER_VERSION or not isinstance(model, dict) or
                    model.get("status") != "VALID" or type(model.get("parser_version")) is not int or
                    model["parser_version"] != PARSER_VERSION or
                    model.get("source_hash") != source["extracted_content_hash"] or model.get("source_file") != source["path"]):
                source["issues"].append("CONVERSATION_CACHE_INVALID")
        source["issues"] = sorted(set(source["issues"]))
        return knowledge

    def _items(self, conn, source, project, knowledge):
        citation = {"source_file": source["path"], "source_hash": source["extracted_content_hash"]}
        if is_conversation_path(source["path"]):
            model = knowledge["conversation"]
            for message in model["messages"]:
                for block in message["blocks"]:
                    yield {"kind": "chat", "text": block["text"], "authority": "UNVERIFIED_EXPORT_METADATA",
                        "role": message["role"], "speaker": message["speaker"], "timestamp": message["timestamp"],
                        "message_id": message["id"], "in_reply_to": message["in_reply_to"],
                        "block_type": block["type"], "citation": {**citation,
                            "json_pointer": block["source_location"]["json_pointer"]}}
        else:
            # Observations retain independent supporting sources lost by cross-file fact dedup.
            for fact in knowledge.get("observed_facts", knowledge.get("facts", [])):
                if fact.get("subject") == project:
                    yield {"kind": "fact", "text": fact.get("source_excerpt") or fact["object"],
                        "authority": fact["evidence_type"], "claim": fact, "citation": citation}
        for candidate in knowledge.get("review_candidates", []):
            if candidate.get("entity") == project:
                yield {"kind": "candidate", "text": candidate.get("source_excerpt") or candidate.get("object", ""),
                    "authority": "REQUIRES_REVIEW", "claim": candidate, "citation": {**citation,
                        **({"json_pointer": candidate["conversation_evidence"]["source_location"]["json_pointer"]}
                           if candidate.get("conversation_evidence") else {})}}
        # Latest append-only action per original candidate. A recorded statement is
        # not a current accepted plan, and never establishes implemented behavior.
        rows = conn.execute('''SELECT d.* FROM candidate_decisions d
            JOIN review_packets r ON r.review_id=d.review_id JOIN plans p ON p.plan_id=r.plan_id
            WHERE p.source_file=? AND d.id=(SELECT max(x.id) FROM candidate_decisions x
                WHERE x.review_id=d.review_id AND x.candidate_id=d.candidate_id)
            AND d.action='CLARIFY' ORDER BY d.review_id,d.id LIMIT ?''', (source["path"], MAX_ITEMS + 1))
        previous_review, members, bound_hash = None, {}, None
        for index, row in enumerate(rows):
            if index >= MAX_ITEMS:
                raise ContextError("source exceeds the 20000-decision retrieval budget")
            # Load/hash a review's candidate set once, rather than once per decision.
            if row["review_id"] != previous_review:
                previous_review = row["review_id"]
                root = conn.execute('''SELECT p.plan_json,r.context_json FROM review_packets r
                    JOIN plans p ON p.plan_id=r.plan_id WHERE r.review_id=?''', (previous_review,)).fetchone()
                plan, context = json.loads(root[0]), json.loads(root[1])
                bound_hash = context.get("sources", {}).get(source["path"], {}).get("extracted_hash")
                members = {}
                if plan.get("input_snapshot", {}).get("candidate_resolution") is not None:
                    continue
                for proposal in plan.get("proposals", []):
                    if proposal.get("action") != "ESCALATE" or proposal.get("entity") != project:
                        continue
                    for candidate in (proposal.get("escalation_packet") or {}).get("candidates", []):
                        if candidate.get("entity") == project:
                            cid = "candidate-" + _digest({"proposal_id": proposal["proposal_id"], "candidate": candidate})[:32]
                            members[cid] = candidate
            candidate = members.get(row["candidate_id"])
            # Old source versions remain history, not current-source search evidence.
            if candidate is None or bound_hash != citation["source_hash"]:
                continue
            yield {"kind": "operator_statement", "text": row["statement"],
                "authority": "RECORDED_OPERATOR_STATEMENT", "review_freshness": "NOT_CHECKED",
                "source_statement_confirmed": bool(candidate.get("confirmation_eligible") and
                    candidate.get("decision_statement") == row["statement"]),
                "source_roles_authenticated": False,
                "review_id": row["review_id"], "candidate_id": row["candidate_id"], "decision_id": row["id"],
                "reviewer": row["reviewer"], "citation": {**citation,
                    **({"json_pointer": candidate["conversation_evidence"]["source_location"]["json_pointer"]}
                       if candidate.get("conversation_evidence") else {})}}

    def search(self, project, query, *, kind=None, limit=50, offset=0, verify_sources=False):
        self._page(limit, offset)
        if not isinstance(query, str) or not query.strip() or len(query) > 200:
            raise ContextError("query must contain 1..200 characters")
        if redact_for_extraction(query) != query:
            raise ContextError("secret-shaped search text is not allowed")
        if kind is not None and kind not in KINDS:
            raise ContextError("unknown evidence kind")
        with self.view._conn_ro() as conn:
            conn.execute("BEGIN")
            name, catalog, sources = self._inventory(conn, project)
            if verify_sources:
                self._verify(sources)
            matches, inspected, total = [], 0, 0
            for source in sources:
                knowledge = self._knowledge(conn, source)
                if source["issues"]:
                    continue
                for item in self._items(conn, source, name, knowledge):
                    inspected += 1
                    if inspected > MAX_ITEMS:
                        raise ContextError("project exceeds the 20000-evidence retrieval budget")
                    # Redact before matching so credentials cannot become a search oracle.
                    item = _redact(item)
                    if kind and item["kind"] != kind:
                        continue
                    if query.casefold().strip() not in item["text"].casefold():
                        continue
                    item["evidence_id"] = "evidence-" + _digest(item)[:32]
                    item["source_freshness"] = source["source_freshness"]
                    if offset <= total < offset + limit:
                        matches.append(item)
                    total += 1
            return _redact({**self._base(name, catalog), "query": query, "total": total,
                "limit": limit, "offset": offset, "inspected_evidence": inspected,
                "excluded_sources": [{"source_file": s["path"], "issues": s["issues"]} for s in sources if s["issues"]],
                "results": matches})
