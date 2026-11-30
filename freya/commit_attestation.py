"""Validate and finish a verified write's external enforcer lifecycle.

This never edits canonical content. A matching canonical hash alone cannot
establish approval, intact recovery evidence, or a successful lifecycle.
"""
import hashlib
from pathlib import Path
import re


HAPPY_PATH = (
    "PLANNED", "AUTHORIZED", "PATH_VALIDATED", "RECOVERY_CREATED", "RECOVERY_VERIFIED",
    "APPLYING", "APPLIED", "READ_BACK_VERIFIED", "VALIDATED", "RESTORING", "RESTORED",
    "RESTORE_VALIDATED", "COMPLETE",
)


def attest_verified_commit(enforcer, tx):
    tid = tx["transaction_id"]
    if (not re.fullmatch(r"tx-[A-Za-z0-9-]+", tid) or tx["mode"] != "APPLY" or
            not isinstance(tx.get("post_hash"), str) or not re.fullmatch(r"[0-9a-f]{64}", tx["post_hash"])):
        raise ValueError("transaction lacks verified APPLY identity/hash")
    root = Path(enforcer.RECOVERY_ROOT).resolve()
    artifact = root / tid
    manifest_file = artifact / "manifest.json"
    if (artifact.is_symlink() or not artifact.resolve().is_relative_to(root) or
            not manifest_file.resolve().is_relative_to(artifact.resolve())):
        raise ValueError("recovery artifact escapes its root")
    manifest = enforcer.read_recovery_point(tid)
    if (manifest.get("transaction_id") != tid or manifest.get("target_path") != tx["canonical_path"]
            or manifest.get("mode") != "APPLY" or manifest.get("authorization") != "APPROVED"
            or manifest.get("transaction_type") != "MUTATION"
            or manifest.get("entity_scope", {}).get("primary") != [tx["entity"]]
            or manifest.get("intended_operation") != tx["action"].lower()
            or manifest.get("pre_content_hash") != tx.get("pre_hash")
            or type(manifest.get("pre_existing")) is not bool
            or not enforcer.verify_recovery_point(tid)):
        raise ValueError("approved recovery manifest does not match the transaction")
    if manifest["pre_existing"]:
        backup = Path(manifest.get("pre_content_file") or "")
        if (not backup.resolve().is_relative_to(artifact.resolve()) or not backup.is_file()
                or hashlib.sha256(backup.read_bytes()).hexdigest() != tx.get("pre_hash")):
            raise ValueError("recovery pre-state is missing, outside the artifact, or corrupt")
    elif tx.get("pre_hash") is not None:
        raise ValueError("absent pre-state has a content hash")
    states = [entry["state"] for entry in manifest["state_history"]]
    status = manifest["status"]
    if status not in HAPPY_PATH[7:] or states != list(HAPPY_PATH[:HAPPY_PATH.index(status) + 1]):
        raise ValueError("manifest does not attest an uninterrupted verified write")
    for state in HAPPY_PATH[HAPPY_PATH.index(status) + 1:]:
        enforcer.update_transaction_state(tid, state, note="finalizing verified write; no content restore performed")
        if enforcer.read_recovery_point(tid)["status"] != state:
            raise ValueError("enforcer did not attest " + state)
    return "COMPLETE"
