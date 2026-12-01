"""
freya/canonical_executor.py -- Phase 8: Canonical Write Executor.

Executes already-approved Phase 7 ChangeProposal records against the real
Obsidian vault, through the real knowledge-enforcer. This module is not a
reasoning layer: it never decides whether a fact is true, whether a
relationship exists, or whether something is current -- those decisions
belong to Layers 4-7. It only answers "is this already-approved change
safe to execute, and was it written correctly?"

Write path (never bypassed):
    Phase 7 proposal -> Phase 8 validation -> knowledge-enforcer
        -> Obsidian MCP adapter -> read-back verification -> commit/audit

There is no direct-filesystem canonical write path anywhere in this
module. All writes go through `mcp_adapter`, an injected object satisfying
the McpAdapter protocol below -- the real implementation
(ObsidianMCPAdapter, in freya/mcp_adapter.py) talks to the same
mcp-tools-istefox server FREYA's read-side already depends on. Recovery,
scope derivation, and path validation always go through the real
knowledge-enforcer module (imported from
~/.local/share/knowledge-system/enforcer/enforcer.py), never
reimplemented here.
"""
from __future__ import annotations

import hashlib
import importlib.util
import os
import uuid
from collections import deque
from pathlib import Path
from typing import Optional

from .classifier import redact_for_extraction
from .state_store import FreyaStateStore
from .markdown_sections import SectionError, section_parts
from .commit_attestation import attest_verified_commit
from .projects import plan_registry_current
from .conversations import plan_conversation_current

MODE_PLAN_ONLY = "PLAN_ONLY"
MODE_DRY_RUN = "DRY_RUN"
MODE_APPLY = "APPLY"
VALID_MODES = (MODE_PLAN_ONLY, MODE_DRY_RUN, MODE_APPLY)

WRITE_ACTIONS = {
    "CREATE", "UPDATE", "APPEND", "REPLACE_SECTION",
    "ADD_RELATIONSHIP", "REMOVE_RELATIONSHIP",
    "MARK_SUPERSEDED", "MARK_HISTORICAL",
}
NO_WRITE_ACTIONS = {"NO_CHANGE", "ESCALATE", "BLOCKED"}

# Plan-origin safety gate (Phase 8 operational-integration change). A plan
# is either explicitly PRODUCTION or explicitly VALIDATION; anything else
# (missing, null, empty, misspelled, lowercase, "test", etc.) is treated
# as unknown and fails closed. This is intentionally strict and exact --
# no case-folding, no aliasing -- so a typo can never silently widen what
# is APPLYable. See state_store.record_plan/get_plan for how `origin` is
# persisted and read back as the authoritative value.
ORIGIN_PRODUCTION = "PRODUCTION"
ORIGIN_VALIDATION = "VALIDATION"
VALID_ORIGINS = (ORIGIN_PRODUCTION, ORIGIN_VALIDATION)


def _origin_block_reason(origin: Optional[str], mode: str) -> Optional[str]:
    """Returns None if execution in this mode is allowed for this origin,
    else a short machine-readable block reason. Required behavior:
      DRY_RUN: PRODUCTION -> allowed, VALIDATION -> allowed, anything else -> BLOCKED
      APPLY:   PRODUCTION -> allowed, VALIDATION -> BLOCKED,  anything else -> BLOCKED
    An unrecognized origin is NEVER treated as PRODUCTION."""
    if origin not in VALID_ORIGINS:
        return "ORIGIN_UNKNOWN_OR_MISSING"
    if mode == MODE_APPLY and origin != ORIGIN_PRODUCTION:
        return "ORIGIN_VALIDATION_APPLY_BLOCKED"
    return None

REQUIRED_PROPOSAL_FIELDS = (
    "proposal_id", "action", "entity", "canonical_path", "section",
    "proposed_content", "reason", "evidence", "provenance",
    "temporal_state", "confidence", "risk", "fingerprint",
)
REQUIRED_PROVENANCE_FIELDS = (
    "source_file", "evidence_classification", "temporal_state", "confidence",
)

ENFORCER_DIR = os.path.expanduser("~/.local/share/knowledge-system/enforcer")


class ExecutorError(Exception):
    pass


def _sha256(text: Optional[str]) -> Optional[str]:
    if text is None:
        return None
    return hashlib.sha256(text.encode()).hexdigest()


def load_real_enforcer():
    """Imports the real, external knowledge-enforcer module. Never
    reimplemented here -- if it can't be imported, that's BLOCKED, not a
    cue to substitute FREYA's own logic."""
    enforcer_path = Path(ENFORCER_DIR) / "enforcer.py"
    if not enforcer_path.exists():
        raise ExecutorError(f"enforcer not found at {enforcer_path}")
    spec = importlib.util.spec_from_file_location("knowledge_enforcer", str(enforcer_path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate_proposal_schema(proposal: dict) -> Optional[str]:
    """Structural validation only. Returns None if valid, else a reason
    string. Never reinterprets or repairs a malformed proposal."""
    if not isinstance(proposal, dict):
        return "proposal is not a dict"
    for field in REQUIRED_PROPOSAL_FIELDS:
        if field not in proposal:
            return f"missing required field: {field}"
    for field in ("proposal_id", "action", "risk", "fingerprint"):
        if not isinstance(proposal[field], str) or not proposal[field]:
            return f"invalid string field: {field}"
    if proposal["action"] not in WRITE_ACTIONS | NO_WRITE_ACTIONS:
        return f"unsupported action: {proposal['action']}"
    if proposal["risk"] not in {"LOW", "MEDIUM", "HIGH"}:
        return f"invalid risk: {proposal['risk']}"
    for field in ("entity", "canonical_path", "section", "current_content", "proposed_content"):
        if proposal.get(field) is not None and not isinstance(proposal[field], str):
            return f"invalid text field: {field}"
    if proposal["action"] in WRITE_ACTIONS and not isinstance(proposal["proposed_content"], str):
        return "write proposal requires text content"
    if proposal["action"] in WRITE_ACTIONS - {"CREATE"} and not isinstance(proposal.get("current_content"), str):
        return "write proposal requires a planning-time snapshot"
    dependencies = proposal.get("depends_on", [])
    if not isinstance(dependencies, list) or any(not isinstance(d, str) or not d for d in dependencies):
        return "depends_on must be a list of proposal IDs"
    return None


def _proposal_contract(proposal: dict) -> dict:
    """Exclude storage/transport annotations, never execution fields."""
    return {k: v for k, v in proposal.items() if k not in {"_plan_id", "_seen_count"}}


def validate_provenance(proposal: dict) -> Optional[str]:
    prov = proposal.get("provenance")
    if not isinstance(prov, dict):
        return "missing provenance"
    for field in REQUIRED_PROVENANCE_FIELDS:
        if not prov.get(field):
            return f"provenance missing required field: {field}"
    return None


def _contains_secret(text: str) -> bool:
    """Reuses classifier.redact_for_extraction's own _SECRET_PATTERNS
    (via its redaction side effect) rather than re-implementing secret
    detection here: if redaction changes the text, a secret-shaped
    substring was present."""
    if not text:
        return False
    return redact_for_extraction(text) != text


def scan_proposal_for_secrets(proposal: dict) -> Optional[str]:
    """Final secret-scan boundary. Phase 7 should already have redacted,
    but Phase 8 re-checks the exact bytes about to be written."""
    content = proposal.get("proposed_content") or ""
    if _contains_secret(content):
        return "secret-like content detected in proposed_content"
    return None


class McpAdapter:
    """Protocol for the canonical write mechanism. The real implementation
    (ObsidianMCPAdapter, freya/mcp_adapter.py) talks to mcp-tools-istefox.
    Tests inject an in-memory fake satisfying this same interface -- never
    a direct filesystem write, in tests or in production."""

    def ping(self) -> bool:
        raise NotImplementedError

    def read(self, canonical_path: str) -> Optional[str]:
        raise NotImplementedError

    def create(self, canonical_path: str, content: str) -> bool:
        raise NotImplementedError

    def append_to_section(self, canonical_path: str, section: str, content: str) -> bool:
        raise NotImplementedError

    def replace_section(self, canonical_path: str, section: str, content: str) -> bool:
        raise NotImplementedError

    def overwrite(self, canonical_path: str, content: str) -> bool:
        """Used only for restore-on-rollback, writing back an exact prior
        snapshot the enforcer's recovery point captured -- not a general
        canonical write path for proposals."""
        raise NotImplementedError

    def delete(self, canonical_path: str) -> bool:
        raise NotImplementedError


class CanonicalExecutor:
    def __init__(self, store: FreyaStateStore, enforcer=None, mcp_adapter: Optional[McpAdapter] = None):
        self.store = store
        self._enforcer = enforcer
        self._mcp = mcp_adapter

    @property
    def enforcer(self):
        if self._enforcer is None:
            self._enforcer = load_real_enforcer()
        return self._enforcer

    @property
    def mcp(self) -> McpAdapter:
        if self._mcp is None:
            from .mcp_adapter import ObsidianMCPAdapter
            self._mcp = ObsidianMCPAdapter()
        return self._mcp

    def _event(self, tx_id, event, result=None, detail=None):
        self.store.record_transaction_event(tx_id, event, result=result, detail=detail)

    def execute_proposal(self, proposal: dict, mode: str = MODE_DRY_RUN, _plan: Optional[dict] = None) -> dict:
        """Executes a single Phase 7 proposal. Returns a result dict with
        at least {"status": ..., "transaction_id": ...}. Never raises for
        ordinary validation/safety failures -- those are reported as a
        status (BLOCKED/STALE/ESCALATE/VALIDATION_FAILED/...), per spec."""
        return self._execute_proposal(proposal, mode, _plan, satisfied_dependencies=set())

    def _execute_proposal(self, proposal, mode, plan_context, satisfied_dependencies, validated_plan=None,
                          batch_target=None):
        if mode not in VALID_MODES:
            return {"status": "VALIDATION_FAILED", "transaction_id": None,
                    "proposal_id": proposal.get("proposal_id") if isinstance(proposal, dict) else None,
                    "reason": "INVALID_EXECUTION_MODE"}
        err = validate_proposal_schema(proposal)
        if err:
            return {"status": "VALIDATION_FAILED", "transaction_id": None,
                    "proposal_id": proposal.get("proposal_id") if isinstance(proposal, dict) else None,
                    "reason": err}
        fingerprint = proposal["fingerprint"]
        plan_id = plan_context.get("plan_id") if isinstance(plan_context, dict) else None
        if plan_id is None:
            plan_id = proposal.get("_plan_id")
        if plan_id is None:
            plan_id = self.store.get_proposal_plan_id(fingerprint)
        if not isinstance(plan_id, str):
            plan_id = None
        tx_id = f"tx-{uuid.uuid4().hex[:16]}"
        entity = proposal["entity"]
        canonical_path = proposal["canonical_path"]
        action = proposal["action"]

        self.store.record_transaction(tx_id, plan_id,
                                       fingerprint, entity, canonical_path, action, mode, state="PLANNED")
        self._event(tx_id, "EXECUTION_STARTED", detail={"mode": mode, "action": action})

        def fail(status, reason):
            self.store.update_transaction(tx_id, state=status, error=reason)
            self._event(tx_id, status, result=reason)
            return {"status": status, "transaction_id": tx_id, "reason": reason,
                    "proposal_id": proposal.get("proposal_id") if isinstance(proposal, dict) else None}

        # Caller metadata only selects a persisted plan. It never supplies
        # execution authority, including through the legacy _plan argument.
        if validated_plan is not None:
            plan = validated_plan[0]
        else:
            plan = self.store.get_plan(plan_id) if plan_id else None
        origin_block = _origin_block_reason(plan.get("origin") if plan else None, mode)
        if origin_block is not None:
            return fail("BLOCKED", origin_block)

        if self.store.plan_uses_outdated_extraction(plan_id):
            return fail("STALE", "PROJECT_REGISTRY_CHANGED" if not plan_registry_current(self.store, plan)
                        else "OUTDATED_CONVERSATION_PARSER_VERSION" if not plan_conversation_current(self.store, plan)
                        else "OUTDATED_EXTRACTOR_VERSION")

        try:
            proposals = validated_plan[1] if validated_plan is not None else self._validated_proposals(plan)
        except ExecutorError as e:
            return fail("VALIDATION_FAILED", str(e))
        persisted = proposals.get(proposal["proposal_id"])
        if persisted is None:
            return fail("VALIDATION_FAILED", "proposal is not a member of the persisted plan")
        if _proposal_contract(persisted) != _proposal_contract(proposal):
            return fail("VALIDATION_FAILED", "proposal does not match the persisted plan record")
        # Never execute from caller-owned nested objects after validation.
        proposal = persisted
        for dependency_id in proposal.get("depends_on", []):
            if dependency_id not in satisfied_dependencies:
                return fail("SKIPPED_DEPENDENCY_FAILED", "a dependency did not succeed; execute the complete plan")

        if action in NO_WRITE_ACTIONS:
            self.store.update_transaction(tx_id, state="NOT_APPLICABLE")
            self._event(tx_id, "NOT_APPLICABLE", result=action)
            return {"status": "NOT_APPLICABLE", "transaction_id": tx_id,
                     "reason": f"Phase 7 action is {action}, never a write", "proposal_id": proposal.get("proposal_id")}

        err = validate_provenance(proposal)
        if err:
            return fail("VALIDATION_FAILED", err)

        err = scan_proposal_for_secrets(proposal)
        if err:
            return fail("BLOCKED", err)

        if mode == MODE_PLAN_ONLY:
            self.store.update_transaction(tx_id, state="PLAN_ONLY")
            self._event(tx_id, "PLAN_ONLY", result="execution disabled")
            return {"status": "PLAN_ONLY", "transaction_id": tx_id,
                    "proposal_id": proposal["proposal_id"], "reason": "execution disabled in PLAN_ONLY"}

        already = self.store.get_committed_transaction_for_fingerprint(fingerprint)
        if already is not None:
            self.store.update_transaction(tx_id, state="ALREADY_APPLIED")
            self._event(tx_id, "ALREADY_APPLIED", result=already["transaction_id"])
            return {"status": "ALREADY_APPLIED", "transaction_id": tx_id,
                     "reason": f"fingerprint already committed by {already['transaction_id']}", "proposal_id": proposal.get("proposal_id")}

        try:
            enf = self.enforcer
        except ExecutorError as e:
            return fail("BLOCKED", f"enforcer unavailable: {e}")

        entity_scope = {"primary": [entity]} if entity else {"primary": []}
        try:
            derived_scope = enf.derive_filesystem_scope(entity_scope)
        except enf.EnforcerError as e:
            return fail("BLOCKED", f"no derivable filesystem scope for entity: {e}")

        path_check = enf.validate_path(canonical_path or "", derived_scope)
        if not path_check["allowed"]:
            return fail("BLOCKED", f"path rejected by enforcer: {path_check['reason']}")

        if self.store.get_unresolved_transaction_for_path(canonical_path):
            return fail("BLOCKED", "target has an unresolved write; reviewed recovery is required")

        if not self.store.acquire_path_lock(canonical_path, tx_id):
            return fail("BLOCKED", f"path {canonical_path} is locked by another in-flight transaction")

        try:
            result = self._execute_locked(tx_id, proposal, mode, enf, entity_scope, derived_scope,
                                          canonical_path, action, fingerprint, batch_target)
            result.setdefault("proposal_id", proposal["proposal_id"])
            return result
        except Exception as e:
            tx = self.store.get_transaction(tx_id)
            uncertain = tx["state"] in {"APPLYING", "APPLIED", "READ_BACK_VERIFIED", "VERIFICATION_FAILED",
                                         "RESTORING", "RESTORED", "ROLLBACK_FAILED", "RECOVERY_REQUIRED"}
            try:
                self.store.update_transaction(tx_id, enforcer_state=enf.read_recovery_point(tx_id)["status"])
            except Exception:
                pass  # preserve the last observed state if its manifest is unavailable
            return fail("RECOVERY_REQUIRED" if uncertain else "BLOCKED", f"execution interrupted: {type(e).__name__}: {e}")
        finally:
            tx = self.store.get_transaction(tx_id)
            if tx["state"] not in {"RECOVERY_REQUIRED", "ROLLBACK_FAILED", "WRITE_FAILED"}:
                self.store.release_path_lock(canonical_path, tx_id)

    def _execute_locked(self, tx_id, proposal, mode, enf, entity_scope, derived_scope, canonical_path,
                        action, fingerprint, batch_target=None):
        def fail(status, reason):
            self.store.update_transaction(tx_id, state=status, error=reason)
            self._event(tx_id, status, result=reason)
            return {"status": status, "transaction_id": tx_id, "reason": reason, "proposal_id": proposal.get("proposal_id")}

        try:
            mcp_ok = self.mcp.ping()
        except Exception:
            mcp_ok = False
        if not mcp_ok:
            return fail("BLOCKED", "Obsidian MCP unavailable")

        try:
            current_text = self.mcp.read(canonical_path)
            if current_text is not None and not isinstance(current_text, str):
                raise ExecutorError("invalid canonical read result")
        except Exception as e:
            return fail("BLOCKED", f"canonical read failed: {e}")

        planned_snapshot = batch_target["expected"] if batch_target is not None else proposal.get("current_content")
        if action == "CREATE":
            # CREATE is only ever planned against an absent target -- Layer 7
            # never supplies a current_content snapshot for it (there is
            # nothing to snapshot). If the target now exists, canonical
            # state changed since planning: this is the stale-plan case,
            # not a silent overwrite. The real Obsidian create_vault_file
            # call overwrites an existing file unconditionally, so this
            # check is load-bearing, not defense in depth.
            if current_text is not None:
                self.store.update_transaction(tx_id, state="STALE", pre_hash=_sha256(current_text))
                self._event(tx_id, "STALE", result="CREATE target now exists; was planned against an absent target")
                return {"status": "STALE", "transaction_id": tx_id,
                         "reason": "CREATE target now exists -- canonical state changed since this proposal was planned, refusing to overwrite",
                         "proposal_id": proposal.get("proposal_id")}
        else:
            if _sha256(planned_snapshot) != _sha256(current_text):
                self.store.update_transaction(tx_id, state="STALE", pre_hash=_sha256(current_text))
                self._event(tx_id, "STALE", result="canonical state changed since planning")
                return {"status": "STALE", "transaction_id": tx_id,
                         "reason": "canonical file changed since this proposal was planned -- not applied, needs replanning",
                         "proposal_id": proposal.get("proposal_id")}
            try:
                section_parts(current_text, proposal.get("section"))
            except SectionError as e:
                return fail("VALIDATION_FAILED", str(e))

        if batch_target is not None and batch_target.get("previous_transaction_id"):
            self._event(tx_id, "BATCH_SNAPSHOT_VALIDATED", detail={
                "previous_transaction_id": batch_target["previous_transaction_id"],
                "original_snapshot_hash": _sha256(proposal.get("current_content")),
                "expected_snapshot_hash": _sha256(planned_snapshot),
            })

        pre_hash = _sha256(current_text)
        self.store.update_transaction(tx_id, state="PATH_VALIDATED", pre_hash=pre_hash)
        self._event(tx_id, "PATH_VALIDATED")

        try:
            enf.create_recovery_point(
                tx_id, entity_scope, derived_scope, None, canonical_path,
                pre_existing=current_text is not None, pre_content=current_text,
                mode=mode, mcp_server="mcp-tools-istefox", intended_operation=action.lower(),
            )
            enf.update_transaction_state(tx_id, "AUTHORIZED")
            enf.update_transaction_state(tx_id, "PATH_VALIDATED")
            enf.update_transaction_state(tx_id, "RECOVERY_CREATED")
        except enf.EnforcerError as e:
            return fail("BLOCKED", f"enforcer recovery creation failed: {e}")

        if not enf.verify_recovery_point(tx_id):
            return fail("BLOCKED", "enforcer recovery point failed verification -- refusing to write")
        enf.update_transaction_state(tx_id, "RECOVERY_VERIFIED")
        self.store.update_transaction(tx_id, state="RECOVERY_CREATED", enforcer_state="RECOVERY_VERIFIED")
        self._event(tx_id, "RECOVERY_VERIFIED")

        if mode == MODE_DRY_RUN:
            # The real enforcer's transition graph only allows moving to
            # the NEXT state in its MUTATION happy-path sequence -- it has
            # no "skip ahead to VALIDATED" transition, and pushing it
            # through APPLYING/APPLIED/READ_BACK_VERIFIED here would be
            # dishonest bookkeeping (claiming APPLIED when nothing was
            # applied). Discovered by testing, not inspection: an early
            # version of this code called update_transaction_state(...,
            # "VALIDATED") directly from RECOVERY_VERIFIED and the real
            # enforcer correctly rejected it. DRY_RUN therefore leaves the
            # enforcer's own manifest at RECOVERY_VERIFIED -- the only
            # thing that actually happened -- and tracks its own
            # DRY_RUN_VALIDATED status purely in FREYA's transactions table.
            self.store.update_transaction(tx_id, state="DRY_RUN_VALIDATED", enforcer_state="RECOVERY_VERIFIED")
            self._event(tx_id, "DRY_RUN_VALIDATED", result="zero writes performed")
            return {"status": "DRY_RUN_VALIDATED", "transaction_id": tx_id,
                     "reason": "would apply; dry-run performed no write", "proposal_id": proposal.get("proposal_id"), "pre_hash": pre_hash}

        if mode != MODE_APPLY:
            return fail("BLOCKED", "only APPLY may mutate canonical state")

        # Recovery preparation can take time. Refuse an edit observed in
        # that window; the MCP heading API has no atomic compare-and-swap.
        try:
            latest = self.mcp.read(canonical_path)
            if latest is not None and not isinstance(latest, str):
                raise ExecutorError("invalid canonical read result")
            if _sha256(latest) != pre_hash:
                return fail("STALE", "canonical target changed during recovery preparation")
        except Exception as e:
            return fail("BLOCKED", f"pre-write canonical read failed: {e}")

        enf.update_transaction_state(tx_id, "APPLYING")
        self.store.update_transaction(tx_id, state="APPLYING", enforcer_state="APPLYING")
        self._event(tx_id, "APPLYING")

        try:
            applied = self._dispatch_write(action, proposal)
        except Exception as e:
            st = self._enf_advance(enf, tx_id, "VALIDATION_FAILED", note="write outcome unconfirmed")
            self.store.update_transaction(tx_id, state="RECOVERY_REQUIRED", enforcer_state=st, error=str(e))
            self._event(tx_id, "WRITE_FAILED", result=str(e))
            self._event(tx_id, "RECOVERY_REQUIRED", result="write outcome unconfirmed; path quarantined")
            return {"status": "RECOVERY_REQUIRED", "transaction_id": tx_id, "reason": f"write raised: {e}", "proposal_id": proposal.get("proposal_id")}

        if not applied:
            st = self._enf_advance(enf, tx_id, "VALIDATION_FAILED", note="write outcome unconfirmed")
            self.store.update_transaction(tx_id, state="RECOVERY_REQUIRED", enforcer_state=st)
            self._event(tx_id, "WRITE_FAILED", result="mcp write returned falsy")
            self._event(tx_id, "RECOVERY_REQUIRED", result="write outcome unconfirmed; path quarantined")
            return {"status": "RECOVERY_REQUIRED", "transaction_id": tx_id, "reason": "MCP write did not confirm success", "proposal_id": proposal.get("proposal_id")}

        enf.update_transaction_state(tx_id, "APPLIED")
        self.store.update_transaction(tx_id, state="APPLIED", enforcer_state="APPLIED")
        self._event(tx_id, "APPLIED")

        try:
            post_text = self.mcp.read(canonical_path)
        except Exception as e:
            return self._rollback(tx_id, enf, canonical_path, f"read-back failed: {e}")

        verify_err = self._verify_write(action, proposal, current_text, post_text)
        if verify_err:
            return self._rollback(tx_id, enf, canonical_path, verify_err)

        post_hash = _sha256(post_text)
        enf.update_transaction_state(tx_id, "READ_BACK_VERIFIED")
        self.store.update_transaction(tx_id, state="READ_BACK_VERIFIED", enforcer_state="READ_BACK_VERIFIED", post_hash=post_hash)
        self._event(tx_id, "READ_BACK_VERIFIED", result="read-back verified", detail={"post_hash": post_hash})
        attest_verified_commit(enf, self.store.get_transaction(tx_id))
        enf.record_audit_event(tx_id, "CANONICAL_WRITE_COMMITTED", canonical_path, "success",
                                extra={"action": action, "fingerprint": fingerprint})

        self.store.update_transaction(tx_id, state="COMMITTED", enforcer_state="COMPLETE", post_hash=post_hash)
        self._event(tx_id, "COMMITTED", result="read-back verified")
        if batch_target is not None:
            batch_target["expected"] = post_text
            batch_target["previous_transaction_id"] = tx_id
        return {"status": "COMMITTED", "transaction_id": tx_id, "reason": "applied and read-back verified",
                 "proposal_id": proposal.get("proposal_id"), "pre_hash": pre_hash, "post_hash": post_hash}

    def _dispatch_write(self, action: str, proposal: dict) -> bool:
        path = proposal["canonical_path"]
        content = proposal["proposed_content"]
        section = proposal.get("section")
        if action == "CREATE":
            return self.mcp.create(path, content)
        if action in ("APPEND", "ADD_RELATIONSHIP", "MARK_HISTORICAL", "MARK_SUPERSEDED"):
            return self.mcp.append_to_section(path, section, content)
        if action in ("UPDATE", "REPLACE_SECTION", "REMOVE_RELATIONSHIP"):
            return self.mcp.replace_section(path, section, content)
        raise ExecutorError(f"unsupported action for write dispatch: {action}")

    def _verify_write(self, action: str, proposal: dict, current_text: Optional[str], post_text: Optional[str]) -> Optional[str]:
        if not isinstance(post_text, str):
            return "read-back returned no content"
        marker = (proposal.get("proposed_content") or "").strip("\r\n")
        if action == "CREATE":
            if marker and marker not in post_text:
                return "expected content not found in canonical note after write"
        else:
            try:
                old = section_parts(current_text or "", proposal.get("section"))
                new = section_parts(post_text, proposal.get("section"))
            except SectionError as e:
                return str(e)
            if old.prefix != new.prefix or old.suffix != new.suffix:
                return "unrelated content or target heading was altered by the write"
            if action in ("UPDATE", "REPLACE_SECTION", "REMOVE_RELATIONSHIP"):
                if new.body.strip("\r\n") != marker:
                    return "target section does not match the proposed replacement"
            else:
                original = old.body.rstrip("\r\n")
                if not new.body.startswith(original):
                    return "pre-existing target section content was altered"
                addition = new.body[len(original):]
                if ((original and not addition.startswith(("\n", "\r\n"))) or
                        addition.strip("\r\n") != marker):
                    return "target section does not contain the exact proposed append"
        if _contains_secret(post_text):
            return "secret-like content present in canonical note after write"
        return None

    @staticmethod
    def _enf_advance(enf, tx_id: str, new_state: str, note: str = "") -> Optional[str]:
        """Advances the enforcer manifest and returns the manifest's ACTUAL
        resulting status -- the value transactions.enforcer_state must
        mirror. A transition the enforcer refuses is not treated as having
        happened: the caller sees the unchanged status and must not claim
        the state it wanted."""
        try:
            enf.update_transaction_state(tx_id, new_state, note=note)
        except enf.EnforcerError:
            pass
        try:
            return enf.read_recovery_point(tx_id)["status"]
        except Exception:
            return None

    def _rollback(self, tx_id: str, enf, canonical_path: str, reason: str) -> dict:
        """Executor-driven rollback of a write whose verification failed.

        Enforcer lifecycle on this path:
            APPLIED -> VALIDATION_FAILED -> RESTORING -> RESTORED -> RESTORE_VALIDATED
        or, if restoration cannot be completed and independently verified,
        RESTORE_FAILED (never RESTORE_VALIDATED). A transaction that passed
        through a failure state can never reach COMPLETE (enforcer guard).

        Restoration is only validated by a FRESH MCP read after the restore
        operation: the captured pre-state hash for a pre-existing file, or
        confirmed absence for a file the write newly created. The restore
        operation's own ok result is never sufficient. transactions.
        enforcer_state is synchronised to the manifest at every step."""
        self.store.update_transaction(tx_id, state="VERIFICATION_FAILED", error=reason)
        self._event(tx_id, "VERIFICATION_FAILED", result=reason)
        st = self._enf_advance(enf, tx_id, "VALIDATION_FAILED", note=reason)
        self.store.update_transaction(tx_id, enforcer_state=st)

        try:
            restore = enf.determine_restore_operation(tx_id)
        except enf.EnforcerError as e:
            st = self._enf_advance(enf, tx_id, "RESTORE_FAILED", note=f"restore plan unavailable: {e}")
            self.store.update_transaction(tx_id, state="RECOVERY_REQUIRED", enforcer_state=st, error=str(e))
            self._event(tx_id, "RECOVERY_REQUIRED", result=str(e))
            return {"status": "RECOVERY_REQUIRED", "transaction_id": tx_id,
                     "reason": f"verification failed ({reason}) and restore plan unavailable: {e}"}

        op = restore["operation"]
        st = self._enf_advance(enf, tx_id, "RESTORING", note=f"rollback after verification failure ({op})")
        self.store.update_transaction(tx_id, enforcer_state=st)
        self._event(tx_id, "RESTORING", result=op)

        try:
            if op == "restore_content":
                ok = self.mcp.overwrite(canonical_path, restore["content"])
            else:
                ok = self.mcp.delete(canonical_path)
        except Exception:
            ok = False

        if not ok:
            st = self._enf_advance(enf, tx_id, "RESTORE_FAILED", note="restore write failed")
            self.store.update_transaction(tx_id, state="ROLLBACK_FAILED", enforcer_state=st, error="restore write failed")
            self._event(tx_id, "ROLLBACK_FAILED", result="restore write failed")
            return {"status": "ROLLBACK_FAILED", "transaction_id": tx_id,
                     "reason": f"verification failed ({reason}) and rollback write failed -- RECOVERY_REQUIRED"}

        st = self._enf_advance(enf, tx_id, "RESTORED", note=f"{op} performed; independent verification pending")
        self.store.update_transaction(tx_id, enforcer_state=st)
        self._event(tx_id, "RESTORED", result=op)

        # Independent verification through a fresh read. A failed read is
        # "cannot confirm", never "absent".
        try:
            restored_text = self.mcp.read(canonical_path)
            read_ok = True
        except Exception:
            restored_text = None
            read_ok = False
        if op == "restore_content":
            verified = read_ok and _sha256(restored_text) == _sha256(restore.get("content"))
            fail_msg = "restored content hash mismatch" if read_ok else "could not re-read target to verify restoration"
            ok_msg = "restored to exact pre-state, hash verified"
        else:
            verified = read_ok and restored_text is None
            fail_msg = "target still present after delete" if read_ok else "could not re-read target to confirm it is absent"
            ok_msg = "created target deleted; fresh MCP read confirms it is absent"

        if not verified:
            st = self._enf_advance(enf, tx_id, "RESTORE_FAILED", note=fail_msg)
            self.store.update_transaction(tx_id, state="ROLLBACK_FAILED", enforcer_state=st, error=fail_msg)
            self._event(tx_id, "ROLLBACK_FAILED", result=fail_msg)
            return {"status": "ROLLBACK_FAILED", "transaction_id": tx_id,
                     "reason": f"verification failed ({reason}); rollback did not verify: {fail_msg} -- RECOVERY_REQUIRED"}

        st = self._enf_advance(enf, tx_id, "RESTORE_VALIDATED", note=ok_msg)
        if st != "RESTORE_VALIDATED":
            msg = f"restoration verified but the enforcer could not attest it (manifest status {st})"
            self.store.update_transaction(tx_id, state="RECOVERY_REQUIRED", enforcer_state=st, error=msg)
            self._event(tx_id, "RECOVERY_REQUIRED", result=msg)
            return {"status": "RECOVERY_REQUIRED", "transaction_id": tx_id,
                     "reason": f"verification failed ({reason}); {msg}"}

        self.store.update_transaction(tx_id, state="ROLLED_BACK", enforcer_state=st)
        self._event(tx_id, "RESTORE_VALIDATED", result=ok_msg)
        self._event(tx_id, "ROLLED_BACK", result=ok_msg)
        enf.record_audit_event(tx_id, "CANONICAL_WRITE_ROLLED_BACK", canonical_path, "restored",
                                extra={"operation": op, "reason": reason})
        return {"status": "ROLLED_BACK", "transaction_id": tx_id,
                 "reason": f"verification failed ({reason}); rolled back to pre-state, verified"}

    def execute_plan(self, plan: dict, mode: str = MODE_DRY_RUN) -> list[dict]:
        """Executes every proposal in a persisted Phase 7 plan, in
        dependency order. If a proposal fails, its dependents are skipped
        -- no partial graph corruption from applying a change on top of a
        failed prerequisite."""
        def rejected(status, reason):
            items = plan.get("proposals") if isinstance(plan, dict) else None
            if not isinstance(items, list) or not items:
                items = [None]
            return [{"status": status, "proposal_id": p.get("proposal_id") if isinstance(p, dict) else None,
                     "reason": reason, "transaction_id": None} for p in items]

        if mode not in VALID_MODES:
            return rejected("VALIDATION_FAILED", "INVALID_EXECUTION_MODE")
        plan_id = plan.get("plan_id") if isinstance(plan, dict) else None
        persisted = self.store.get_plan(plan_id) if isinstance(plan_id, str) else None
        origin_block = _origin_block_reason(persisted.get("origin") if persisted else None, mode)
        if origin_block is not None:
            return rejected("BLOCKED", origin_block)
        if self.store.plan_uses_outdated_extraction(plan_id):
            return rejected("STALE", "PROJECT_REGISTRY_CHANGED" if not plan_registry_current(self.store, persisted)
                            else "OUTDATED_CONVERSATION_PARSER_VERSION" if not plan_conversation_current(self.store, persisted)
                            else "OUTDATED_EXTRACTOR_VERSION")
        try:
            proposals = self._validated_proposals(persisted)
            supplied = self._validated_proposals(plan)
            if ({pid: _proposal_contract(p) for pid, p in supplied.items()} !=
                    {pid: _proposal_contract(p) for pid, p in proposals.items()}):
                raise ExecutorError("plan proposals do not match the persisted plan record")
            batch_targets = {}
            for proposal in proposals.values():
                if proposal["action"] not in WRITE_ACTIONS:
                    continue
                path = proposal["canonical_path"]
                snapshot = proposal.get("current_content")
                if path in batch_targets:
                    target = batch_targets[path]
                    if (proposal["action"] == "CREATE" or target["create"] or
                            snapshot != target["baseline"]):
                        raise ExecutorError("same-note proposals must share one existing-note snapshot; replan mixed CREATE or snapshots")
                else:
                    batch_targets[path] = {"baseline": snapshot, "expected": snapshot,
                                           "create": proposal["action"] == "CREATE", "sections": {}}
                section = proposal.get("section")
                sections = batch_targets[path]["sections"]
                replaces = proposal["action"] in {"UPDATE", "REPLACE_SECTION", "REMOVE_RELATIONSHIP"}
                if section in sections and (sections[section] or replaces):
                    raise ExecutorError("overlapping section replacements require a new reviewed plan")
                sections[section] = replaces
        except ExecutorError as e:
            return rejected("VALIDATION_FAILED", str(e))

        order = self._topological_order(proposals)
        results = []
        blocked_ids: set = set()
        satisfied_ids: set = set()
        failed_paths: set = set()
        for pid in order:
            proposal = proposals[pid]
            path = proposal["canonical_path"]
            if proposal["action"] in WRITE_ACTIONS and path in failed_paths:
                results.append({"status": "SKIPPED_TARGET_FAILED", "proposal_id": pid,
                                "reason": "an earlier change to the same target did not succeed"})
                blocked_ids.add(pid)
                continue
            depends_on = proposal.get("depends_on", [])
            if any(d in blocked_ids for d in depends_on):
                results.append({"status": "SKIPPED_DEPENDENCY_FAILED", "proposal_id": pid,
                                 "reason": "a dependency did not succeed"})
                blocked_ids.add(pid)
                continue
            result = self._execute_proposal(proposal, mode, persisted, satisfied_ids,
                                            validated_plan=(persisted, proposals),
                                            batch_target=batch_targets.get(path) if mode == MODE_APPLY else None)
            results.append(result)
            succeeded = result["status"] in ("COMMITTED", "DRY_RUN_VALIDATED", "ALREADY_APPLIED", "PLAN_ONLY")
            succeeded |= result["status"] == "NOT_APPLICABLE" and proposal["action"] == "NO_CHANGE"
            if succeeded:
                satisfied_ids.add(pid)
            else:
                blocked_ids.add(pid)
                if proposal["action"] in WRITE_ACTIONS:
                    failed_paths.add(path)
        return results

    @staticmethod
    def _validated_proposals(plan: dict) -> dict:
        items = plan.get("proposals")
        if not isinstance(items, list):
            raise ExecutorError("plan proposals must be a list")
        proposals = {}
        fingerprints = set()
        for proposal in items:
            err = validate_proposal_schema(proposal)
            if err:
                raise ExecutorError(err)
            pid, fingerprint = proposal["proposal_id"], proposal["fingerprint"]
            if pid in proposals or fingerprint in fingerprints:
                raise ExecutorError("duplicate proposal ID or fingerprint")
            proposals[pid] = proposal
            fingerprints.add(fingerprint)
        CanonicalExecutor._topological_order(proposals)
        return proposals

    @staticmethod
    def _topological_order(proposals: dict) -> list:
        """Validate and order the graph in O(proposals + dependencies)."""
        counts = {}
        dependents = {pid: [] for pid in proposals}
        for pid, proposal in proposals.items():
            dependencies = proposal.get("depends_on", [])
            if (not isinstance(dependencies, list) or
                    any(not isinstance(d, str) or d not in proposals for d in dependencies)):
                raise ExecutorError("missing or malformed dependency")
            if len(set(dependencies)) != len(dependencies):
                raise ExecutorError("duplicate dependency")
            counts[pid] = len(dependencies)
            for dependency in dependencies:
                dependents[dependency].append(pid)
        ready = deque(pid for pid in proposals if counts[pid] == 0)
        order = []
        while ready:
            pid = ready.popleft()
            order.append(pid)
            for dependent in dependents[pid]:
                counts[dependent] -= 1
                if counts[dependent] == 0:
                    ready.append(dependent)
        if len(order) != len(proposals):
            raise ExecutorError("cyclic proposal dependencies")
        return order

    def recover_incomplete_transactions(self) -> list:
        """Classify interrupted writes; finish proven enforcer attestations.

        Never reapply canonical content. Unresolved outcomes retain quarantine.
        """
        results = []
        for tx in self.store.list_incomplete_transactions():
            canonical_path = tx["canonical_path"]
            if canonical_path and not self._retain_recovery_lock(tx):
                self.store.update_transaction(tx["transaction_id"], state="RECOVERY_REQUIRED")
                self._event(tx["transaction_id"], "RESTART_RECOVERY", result="LOCK_CONFLICT")
                results.append({"transaction_id": tx["transaction_id"],
                                "classification": "LOCK_CONFLICT", "new_state": "RECOVERY_REQUIRED"})
                continue
            try:
                if not canonical_path:
                    raise ExecutorError("transaction has no canonical path")
                current_text = self.mcp.read(canonical_path)
                if current_text is not None and not isinstance(current_text, str):
                    raise ExecutorError("invalid canonical read result")
                current_hash = _sha256(current_text)
            except Exception:
                # An outage is not evidence of absence, even for CREATE
                # (whose pre_hash is None). Keep its lock for review.
                self.store.update_transaction(tx["transaction_id"], state="RECOVERY_REQUIRED")
                self._event(tx["transaction_id"], "RESTART_RECOVERY", result="READ_UNAVAILABLE")
                if canonical_path:
                    self._retain_recovery_lock(tx)
                results.append({"transaction_id": tx["transaction_id"],
                                "classification": "READ_UNAVAILABLE", "new_state": "RECOVERY_REQUIRED"})
                continue

            if tx.get("post_hash") and current_hash == tx.get("post_hash"):
                try:
                    enf = self.enforcer
                    attest_verified_commit(enf, tx)
                    latest = self.mcp.read(canonical_path)
                    if not isinstance(latest, str) or _sha256(latest) != tx["post_hash"]:
                        raise ExecutorError("canonical target changed or became unavailable during attestation")
                    enf.record_audit_event(tx["transaction_id"], "CANONICAL_WRITE_COMMITTED", canonical_path,
                                           "success", extra={"restart_verified": True})
                    classification, new_state = "APPLIED_CONFIRMED", "COMMITTED"
                    self.store.update_transaction(tx["transaction_id"], enforcer_state="COMPLETE")
                    self._event(tx["transaction_id"], "COMMITTED", result="restart read-back verified; enforcer COMPLETE")
                except Exception as e:
                    classification, new_state = "APPLIED_UNATTESTED", "RECOVERY_REQUIRED"
                    try:
                        self.store.update_transaction(tx["transaction_id"], enforcer_state=self.enforcer.read_recovery_point(tx["transaction_id"])["status"])
                    except Exception:
                        pass
                    self._event(tx["transaction_id"], "COMMIT_ATTESTATION_FAILED", result=type(e).__name__ + ": " + str(e))
            elif current_hash == tx.get("pre_hash"):
                classification, new_state = "NOT_APPLIED", "RECOVERY_REQUIRED"
            else:
                classification, new_state = "AMBIGUOUS", "RECOVERY_REQUIRED"

            self.store.update_transaction(tx["transaction_id"], state=new_state)
            self._event(tx["transaction_id"], "RESTART_RECOVERY", result=classification)

            if canonical_path and new_state == "COMMITTED":
                self.store.release_path_lock(canonical_path, tx["transaction_id"])
                self._event(tx["transaction_id"], "PATH_LOCK_RELEASED_ON_RECOVERY",
                            result=f"released own lock on {canonical_path} after verified commit")
            elif canonical_path:
                self._retain_recovery_lock(tx)

            results.append({"transaction_id": tx["transaction_id"], "classification": classification, "new_state": new_state})
        return results

    def _retain_recovery_lock(self, tx):
        path, tid = tx["canonical_path"], tx["transaction_id"]
        lock = self.store.get_path_lock(path)
        if lock is None:
            self.store.acquire_path_lock(path, tid)
            lock = self.store.get_path_lock(path)
        self._event(tid, "RECOVERY_PATH_QUARANTINED" if lock and lock["transaction_id"] == tid
                    else "RECOVERY_PATH_LOCK_CONFLICT", result="unresolved write requires reviewed recovery")
        return bool(lock and lock["transaction_id"] == tid)
