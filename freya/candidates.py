"""Explicit candidate decisions and derived plans; never mutates graph or notes."""
from copy import deepcopy
from collections import Counter
import json
import time

from .canonical_planner import plan_fact
from .canonical_executor import CanonicalExecutor, ExecutorError
from .review import ReviewError, _digest, _json, _redact
from .projects import ProjectCatalog
from .conversations import conversation_candidates


def latest_decisions(store, review_id):
    return {r["candidate_id"]: dict(r) for r in store._conn.execute('''
        SELECT * FROM candidate_decisions WHERE id IN (
            SELECT max(id) FROM candidate_decisions WHERE review_id=? GROUP BY candidate_id)
        ORDER BY candidate_id''', (review_id,))}


def decisions_hash(store, review_id):
    return _digest(latest_decisions(store, review_id))


class CandidateService:
    def __init__(self, reviews):
        self.reviews = reviews
        self.store = reviews.store

    def _root(self, review_id):
        row = self.reviews._load(review_id)
        plan = self.store.get_plan(row["plan_id"])
        if not plan or plan.get("input_snapshot", {}).get("candidate_resolution") is not None:
            raise ReviewError("use the original candidate review, not a derived plan review")
        candidates = {}
        for p in plan.get("proposals", []):
            packet = p.get("escalation_packet") or {}
            if p.get("action") != "ESCALATE" or not isinstance(packet.get("candidates"), list):
                continue
            for item in packet["candidates"]:
                if not isinstance(item, dict) or item.get("entity") != p.get("entity"):
                    raise ReviewError("candidate entity does not match its proposal")
                cid = "candidate-" + _digest({"proposal_id": p["proposal_id"], "candidate": item})[:32]
                candidates[cid] = {**_redact(item), "candidate_id": cid, "proposal_id": p["proposal_id"],
                                   "entity": p["entity"]}
        return row, plan, candidates

    def _current(self, review_id):
        row, plan, candidates = self._root(review_id)
        _, context = self.reviews._context(plan["plan_id"])
        expected = json.loads(row["context_json"])
        source = self.store._conn.execute("SELECT source_file FROM plans WHERE plan_id=?", (plan["plan_id"],)).fetchone()[0]
        if source != plan.get("input_snapshot", {}).get("source_file"):
            raise ReviewError("source identity is ambiguous; create a fresh source plan")
        # Check the full intervening history, not only its latest row. A
        # concurrent derived save must not hide a newer unrelated source plan.
        for newer in self.store._conn.execute('''SELECT plan_json FROM plans
                WHERE source_file=? AND rowid>(SELECT rowid FROM plans WHERE plan_id=?)''', (source, plan["plan_id"])):
            snapshot = json.loads(newer["plan_json"]).get("input_snapshot")
            lineage = snapshot.get("candidate_resolution") if isinstance(snapshot, dict) else None
            if not isinstance(lineage, dict) or lineage.get("review_id") != review_id:
                raise ReviewError("source has a newer unrelated plan; inspect that plan")
        if context["latest_plan_id"] != plan["plan_id"]:
            newest = self.store.get_plan(context["latest_plan_id"])
            lineage = (newest or {}).get("input_snapshot", {}).get("candidate_resolution") or {}
            if lineage.get("review_id") != review_id:
                raise ReviewError("source has a newer unrelated plan; inspect that plan")
            # Our own derived plans intentionally supersede their root. No
            # other source/authority/canonical change is allowed by this rule.
            context["latest_plan_id"] = expected["latest_plan_id"]
            context["issues"] = [i for i in context["issues"] if i != "SUPERSEDED_PLAN"]
        if context != expected or context["issues"]:
            raise ReviewError("candidate review is stale or unavailable; inspect current evidence")
        return row, plan, candidates

    def list(self, review_id, *, limit=50, offset=0, undecided=False):
        if not 1 <= limit <= 200 or offset < 0:
            raise ReviewError("limit must be 1..200 and offset nonnegative")
        _, plan, candidates = self._root(review_id)
        decisions = latest_decisions(self.store, review_id)
        items = []
        for cid, item in candidates.items():
            decision = decisions.get(cid)
            if undecided and decision and decision["action"] != "REVOKE":
                continue
            items.append({**item, "recorded_decision": decision})
        return _redact({"review_id": review_id, "plan_id": plan["plan_id"],
                        "freshness": "NOT_CHECKED", "total": len(items), "limit": limit, "offset": offset,
                        "candidates": items[offset:offset + limit]})

    def decide(self, review_id, candidate_id, action, *, reviewer, reason, statement=None):
        if action not in {"CLARIFY", "DISMISS", "REVOKE"}:
            raise ReviewError("action must be CLARIFY, DISMISS or REVOKE")
        _, _, candidates = self._root(review_id)
        if candidate_id not in candidates:
            raise ReviewError("candidate not found in this review")
        if not isinstance(reviewer, str) or not reviewer.strip() or not isinstance(reason, str) or not reason.strip():
            raise ReviewError("reviewer and reason are required")
        if action == "CLARIFY":
            self._current(review_id)
            if not isinstance(statement, str):
                raise ReviewError("clarification requires an explicit operator statement")
            statement = statement.strip()
            if (not statement or len(statement) > 2000 or
                    any(ord(c) < 32 or c in "\x7f\u2028\u2029" for c in statement)):
                raise ReviewError("statement must be a single paragraph of 1..2000 characters")
            if _redact(statement) != statement:
                raise ReviewError("secret-shaped content is not allowed in a clarification")
        elif statement is not None:
            raise ReviewError("only CLARIFY accepts a statement")
        reviewer, reason = _redact(reviewer.strip()), _redact(reason.strip())
        old = self.store._conn.execute('''SELECT * FROM candidate_decisions
            WHERE review_id=? AND candidate_id=? ORDER BY id DESC LIMIT 1''', (review_id, candidate_id)).fetchone()
        values = {"action": action, "statement": statement, "reviewer": reviewer, "reason": reason}
        if old and all(old[k] == v for k, v in values.items()):
            return {"decision_id": old["id"], "replayed": True, "effect": "No canonical writes."}
        with self.store._cursor() as cur:
            cur.execute('''INSERT INTO candidate_decisions
                (review_id,candidate_id,action,statement,reviewer,reason,created_at) VALUES (?,?,?,?,?,?,?)''',
                        (review_id, candidate_id, action, statement, reviewer, reason, time.time()))
            decision_id = cur.lastrowid
        return {"decision_id": decision_id, "replayed": False,
                "effect": "Recorded only; derive and review a new plan before any write."}

    def confirm(self, review_id, candidate_id, *, reviewer, reason):
        _, plan, candidates = self._current(review_id)
        item = candidates.get(candidate_id)
        if not item or not item.get("confirmation_eligible") or not item.get("decision_statement"):
            raise ReviewError("only a directly stated structured user decision can be confirmed; clarify other evidence explicitly")
        record = self.store.get(plan["input_snapshot"]["source_file"])
        model = (record.extracted_knowledge or {}).get("conversation") if record else None
        try:
            regenerated = conversation_candidates(item["entity"], model)
        except (KeyError, TypeError, ValueError):
            raise ReviewError("structured source evidence is unavailable") from None
        original = {k: v for k, v in item.items() if k not in {"candidate_id", "proposal_id"}}
        if original not in regenerated:
            raise ReviewError("candidate does not match the structured source evidence")
        return self.decide(review_id, candidate_id, "CLARIFY", reviewer=reviewer, reason=reason,
                           statement=item["decision_statement"])

    def history(self, review_id):
        self._root(review_id)
        return _redact([dict(r) for r in self.store._conn.execute(
            "SELECT * FROM candidate_decisions WHERE review_id=? ORDER BY id", (review_id,))])

    def replan(self, review_id):
        row, parent, candidates = self._current(review_id)
        try:
            CanonicalExecutor._validated_proposals(parent)
        except ExecutorError:
            raise ReviewError("source plan has an invalid dependency graph") from None
        decisions = latest_decisions(self.store, review_id)
        effective = {cid: d for cid, d in decisions.items() if d["action"] != "REVOKE"}
        if not decisions:
            raise ReviewError("no candidate decisions to replan")
        digest = decisions_hash(self.store, review_id)
        plan_id = "resolution-" + _digest({"review_id": review_id, "decisions": digest})[:32]
        existing = self.store.get_plan(plan_id)
        if existing:
            self._index_missing(existing)
            return {"plan_id": plan_id, "replayed": True, "summary": existing["summary"]}
        candidate_groups = {item["proposal_id"] for item in candidates.values()}
        # Dropping an unresolved prerequisite must never satisfy dependents.
        if any(candidate_groups.intersection(p.get("depends_on", [])) for p in parent["proposals"]):
            raise ReviewError("candidate-group dependencies require a fresh source plan")
        proposals = []
        for p in parent["proposals"]:
            if p["proposal_id"] not in candidate_groups:
                proposals.append(deepcopy(p))
                continue
            remaining = [item for cid, item in candidates.items()
                         if item["proposal_id"] == p["proposal_id"] and cid not in effective]
            if remaining:
                original_items = [{k: v for k, v in item.items() if k not in {"candidate_id", "proposal_id"}}
                                  for item in remaining]
                retained = deepcopy(p)
                retained["escalation_packet"]["candidates"] = original_items
                retained["evidence"] = [{"excerpt": i.get("source_excerpt", ""), "reason": i.get("reason", "")}
                                        for i in original_items]
                retained["provenance"]["evidence_summary"] = original_items[0].get("source_excerpt", "")[:200]
                retained["proposal_id"] = retained["fingerprint"] = _digest(
                    {"group": p["proposal_id"], "remaining": original_items})[:16]
                proposals.append(retained)
        source = parent["input_snapshot"]["source_file"]
        for cid, decision in effective.items():
            if decision["action"] != "CLARIFY":
                continue
            item = candidates[cid]
            confirmed = bool(item.get("confirmation_eligible") and item.get("decision_statement") == decision["statement"])
            # This is a new operator decision, not a reclassification of AI
            # output as implementation evidence. No relationship inference.
            fact = {"fact_type": "DECISION", "subject": item["entity"],
                    "predicate": "CONFIRMED_USER_DECISION" if confirmed else "OPERATOR_CLARIFICATION",
                    "object": decision["statement"], "source_excerpt": decision["statement"],
                    "temporal_status": "DECIDED", "evidence_type": "USER_ACCEPTANCE", "confidence": "HIGH"}
            def read(path):
                try:
                    content = self.reviews.read(path)
                except Exception:
                    raise ReviewError("canonical read unavailable during replanning") from None
                if content is not None and not isinstance(content, str):
                    raise ReviewError("invalid canonical read during replanning")
                return content
            proposal = plan_fact(fact, source, canonical_reader=read,
                                 canonical_targets=ProjectCatalog(self.store, self.reviews.root).targets).to_dict()
            group = next(p for p in parent["proposals"] if p["proposal_id"] == item["proposal_id"])
            if proposal["canonical_path"] != group.get("canonical_path"):
                raise ReviewError("canonical target changed; create a fresh source plan")
            proposal["provenance"].update({"candidate_id": cid, "operator_decision_id": decision["id"],
                                            "operator_reviewer": decision["reviewer"], "candidate_review_id": review_id,
                                            "original_candidate_excerpt": item.get("source_excerpt", "")})
            proposal["provenance"]["candidate_decisions"] = [{"candidate_id": cid,
                "decision_id": decision["id"], "reviewer": decision["reviewer"],
                "original_excerpt": item.get("source_excerpt", "")}]
            if item.get("conversation_evidence"):
                link = {"conversation_evidence": item["conversation_evidence"],
                        "operator_confirmed_source_statement": confirmed,
                        "source_roles_authenticated": False}
                proposal["provenance"].update(link)
                proposal["provenance"]["candidate_decisions"][0].update(link)
            proposals.append(proposal)
        # Equal statements produce one proposal; lineage still binds every
        # candidate decision, including independent dismissals/revocations.
        unique = {}
        for p in proposals:
            prior = unique.get(p["fingerprint"])
            if prior:
                p["evidence"] = list(prior["evidence"]) + [e for e in p["evidence"] if e not in prior["evidence"]]
                lineage = prior["provenance"].get("candidate_decisions", [])
                p["provenance"]["candidate_decisions"] = lineage + p["provenance"].get("candidate_decisions", [])
            unique[p["fingerprint"]] = p
        proposals = list(unique.values())
        plan = deepcopy(parent)
        plan.update(plan_id=plan_id, generated_at=time.time(), proposals=proposals,
                    summary=dict(Counter(p["action"] for p in proposals)),
                    escalations=[p for p in proposals if p["action"] == "ESCALATE"],
                    blocked=[p for p in proposals if p["action"] == "BLOCKED"])
        plan["input_snapshot"]["candidate_resolution"] = {"review_id": review_id, "decisions_hash": digest}
        plan["input_snapshot"]["operator_clarification_count"] = sum(d["action"] == "CLARIFY" for d in effective.values())
        plan["input_snapshot"]["dismissed_candidate_count"] = sum(d["action"] == "DISMISS" for d in effective.values())
        plan["input_snapshot"]["review_candidate_count"] = sum(
            len((p.get("escalation_packet") or {}).get("candidates", [])) for p in proposals)
        self._current(review_id)  # strict reads again; errors never become absence
        if digest != decisions_hash(self.store, review_id):
            raise ReviewError("candidate decisions changed; retry replanning")
        try:
            CanonicalExecutor._validated_proposals(plan)
        except ExecutorError:
            raise ReviewError("derived plan has an invalid dependency graph") from None
        plan = _redact(plan)
        try:
            self.store.record_plan(plan, source_file=source)
        except ValueError:
            # Another operator may have saved this deterministic plan while
            # we planned. Reuse its immutable record, never rewrite it.
            winner = self.store.get_plan(plan_id)
            if (not winner or winner.get("input_snapshot", {}).get("candidate_resolution") !=
                    plan["input_snapshot"]["candidate_resolution"]):
                raise ReviewError("derived plan conflict; inspect current plans") from None
            self._index_missing(winner)
            return {"plan_id": plan_id, "replayed": True, "summary": winner["summary"]}
        self._index_missing(plan)
        return {"plan_id": plan_id, "replayed": False, "summary": plan["summary"],
                "effect": "New plan only; inspect and approve it separately."}

    def _index_missing(self, plan):
        missing = [p for p in plan["proposals"] if self.store.get_proposal_plan_id(p["fingerprint"]) is None]
        if missing:
            self.store.record_proposals(missing, plan_id=plan["plan_id"])


def resolution_binding(reviews, metadata):
    """Live lineage is part of the review context, never approval inheritance."""
    if (not isinstance(metadata, dict) or set(metadata) != {"review_id", "decisions_hash"} or
            not all(isinstance(v, str) for v in metadata.values())):
        return {"valid": False}
    current_hash = decisions_hash(reviews.store, metadata["review_id"])
    valid = current_hash == metadata["decisions_hash"]
    try:
        CandidateService(reviews)._current(metadata["review_id"])
    except ReviewError:
        valid = False
    return {"valid": valid, "decisions_hash": current_hash}
