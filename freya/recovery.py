"""Explicit operator recovery; never called by the plan-only daemon.

Restores an existing APPLY transaction to its recorded pre-state. A caller
must supply the reviewed current hash (None means confirmed absence).
Every canonical write still goes through the enforcer and MCP adapter.
"""
import fcntl
import json
import os
import re
import time
import uuid
from pathlib import Path

from .canonical_executor import _sha256


def restore_reviewed_transaction(executor, transaction_id, *, expected_current_hash, reason):
    """Serialize operator restores, including reuse of a retained path lock.

    The process-scoped advisory lock releases on a crash. Its file remains
    inside the recovery artifact and never grants canonical write authority.
    """
    def blocked(message):
        return {"status": "BLOCKED", "transaction_id": transaction_id, "reason": message}

    if not isinstance(transaction_id, str) or not re.fullmatch(r"tx-[A-Za-z0-9-]+", transaction_id):
        return blocked("invalid transaction id")
    root = Path(executor.enforcer.RECOVERY_ROOT).resolve()
    artifact = root / transaction_id
    if artifact.is_symlink() or not artifact.is_dir() or not artifact.resolve().is_relative_to(root):
        return blocked("missing or unconfined recovery artifact")
    try:
        descriptor = os.open(artifact / ".review.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    except OSError:
        return blocked("could not acquire reviewed recovery lease")
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return blocked("another reviewed recovery is active")
        return _restore_reviewed_transaction(executor, transaction_id,
                                             expected_current_hash=expected_current_hash, reason=reason)
    finally:
        os.close(descriptor)


def _restore_reviewed_transaction(executor, transaction_id, *, expected_current_hash, reason):
    """Resume a reviewed rollback, preserving history and observed content.

    Refuses changed/unreadable targets, occupied locks, mismatched recovery
    evidence, and unsupported lifecycle states. Does not infer approval for
    a new proposal or mark a historical write successful.
    """
    store, enf, mcp = executor.store, executor.enforcer, executor.mcp

    def blocked(message):
        return {"status": "BLOCKED", "transaction_id": transaction_id, "reason": message}

    if not isinstance(reason, str) or not reason.strip():
        return blocked("a review reason is required")
    if expected_current_hash is not None and (
        not isinstance(expected_current_hash, str)
        or not re.fullmatch(r"[0-9a-f]{64}", expected_current_hash)
    ):
        return blocked("expected_current_hash must be SHA-256 or None for confirmed absence")
    tx = store.get_transaction(transaction_id)
    if not tx or tx["mode"] != "APPLY" or tx["state"] not in {"RECOVERY_REQUIRED", "ROLLED_BACK"}:
        return blocked("only an existing APPLY transaction awaiting reviewed recovery is eligible")
    path = tx["canonical_path"]
    existing_lock = store.get_path_lock(path) if path else None
    owned_lock = bool(existing_lock and existing_lock["transaction_id"] == transaction_id)
    if not path or (existing_lock and not owned_lock) or (not existing_lock and not store.acquire_path_lock(path, transaction_id)):
        return blocked("target is missing or locked; no lock takeover is permitted")

    started = completed = False
    try:
        manifest = enf.read_recovery_point(transaction_id)
        if (manifest.get("transaction_id") != transaction_id or manifest.get("target_path") != path
                or manifest.get("mode") != "APPLY" or manifest.get("authorization") != "APPROVED"
                or manifest.get("transaction_type", "MUTATION") != "MUTATION"
                or manifest.get("entity_scope", {}).get("primary") != [tx["entity"]]):
            return blocked("transaction and approved recovery manifest do not agree")
        state = manifest.get("status")
        if state not in {"APPLYING", "APPLIED", "VALIDATION_FAILED", "RESTORING", "RESTORED"}:
            return blocked("manifest is not at a resumable rollback state")
        artifact = Path(enf.RECOVERY_ROOT) / transaction_id
        if artifact.is_symlink() or not artifact.resolve().is_relative_to(Path(enf.RECOVERY_ROOT).resolve()):
            return blocked("recovery artifact is outside its recovery root")
        pre_existing = manifest.get("pre_existing")
        if type(pre_existing) is not bool or not enf.verify_recovery_point(transaction_id):
            return blocked("invalid or incomplete recovery point")
        if pre_existing:
            pre_file = Path(manifest.get("pre_content_file") or "")
            if not pre_file.resolve().is_relative_to(artifact.resolve()):
                return blocked("pre-state file is outside its recovery artifact")
        restore = enf.determine_restore_operation(transaction_id)
        pre_hash = _sha256(restore["content"]) if pre_existing else None
        if (restore.get("target_path") != path or pre_hash != manifest.get("pre_content_hash")
                or pre_hash != tx.get("pre_hash")):
            return blocked("pre-state hash or target does not agree with the transaction")
        current = mcp.read(path)
        if current is not None and not isinstance(current, str):
            return blocked("invalid canonical read result")
        if _sha256(current) != expected_current_hash:
            return blocked("canonical target changed since review")
        needs_write = _sha256(current) != pre_hash
        if needs_write:
            scope = enf.derive_filesystem_scope(manifest["entity_scope"])
            if not enf.validate_path(path, scope, manifest.get("filesystem_scope_requested"))["allowed"]:
                return blocked("target is outside the enforcer scope")
        # A retired entity can still have its already restored pre-state
        # attested. That grants no write scope and performs no MCP mutation.
        if state == "RESTORED" and _sha256(current) != pre_hash:
            return blocked("RESTORED target no longer matches the pre-state")

        # Persist the observed bytes BEFORE changing the manifest or target.
        backup = artifact / ("reviewed-restore-" + uuid.uuid4().hex + ".json")
        with backup.open("x", encoding="utf-8") as f:
            os.chmod(backup, 0o600)
            json.dump({"transaction_id": transaction_id, "reviewed_at": time.time(),
                       "reason": reason, "observed_hash": expected_current_hash,
                       "observed_content": current, "manifest_before": manifest,
                       "transaction_before": tx}, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        store.record_transaction_event(transaction_id, "REVIEWED_RECOVERY_STARTED", result=reason,
                                       detail={"observed_hash": expected_current_hash, "backup": str(backup)})
        started = True

        def advance(new_state):
            enf.update_transaction_state(transaction_id, new_state, note=reason)
            actual = enf.read_recovery_point(transaction_id)["status"]
            store.update_transaction(transaction_id, enforcer_state=actual)
            if actual != new_state:
                raise RuntimeError("enforcer did not attest " + new_state)
            store.record_transaction_event(transaction_id, new_state, result=reason)

        if state not in {"RESTORING", "RESTORED"}:
            if state != "VALIDATION_FAILED":
                advance("VALIDATION_FAILED")
            advance("RESTORING")
        if state != "RESTORED":
            # An already absent CREATE needs attestation, not another delete.
            if needs_write:
                if _sha256(mcp.read(path)) != expected_current_hash:
                    raise RuntimeError("canonical target changed before restoration")
                ok = mcp.overwrite(path, restore["content"]) if pre_existing else mcp.delete(path)
                if not ok:
                    raise RuntimeError("restore write failed")
            advance("RESTORED")
        verified = mcp.read(path)  # independent read; an exception is never absence
        if verified is not None and not isinstance(verified, str):
            raise RuntimeError("invalid restore read-back")
        if _sha256(verified) != pre_hash:
            raise RuntimeError("restore read-back does not match pre-state")
        advance("RESTORE_VALIDATED")
        store.update_transaction(transaction_id, state="ROLLED_BACK")
        store.record_transaction_event(transaction_id, "ROLLED_BACK",
                                       result="reviewed recovery: pre-state verified by fresh MCP read-back")
        enf.record_audit_event(transaction_id, "REVIEWED_CANONICAL_RESTORE", path, "verified",
                               extra={"observed_hash": expected_current_hash, "backup": str(backup)})
        completed = True
        return {"status": "ROLLED_BACK", "transaction_id": transaction_id, "backup": str(backup)}
    except Exception as exc:
        # Error bodies can contain MCP payloads. Persist only their type.
        if started:
            try:
                actual = enf.read_recovery_point(transaction_id).get("status")
            except Exception:
                actual = None
            store.update_transaction(transaction_id, state="RECOVERY_REQUIRED", enforcer_state=actual)
            store.record_transaction_event(transaction_id, "RECOVERY_REQUIRED", result=type(exc).__name__)
        return blocked("recovery could not be verified: " + type(exc).__name__)
    finally:
        if completed or (not started and not owned_lock):
            store.release_path_lock(path, transaction_id)
