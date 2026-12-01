"""
Deterministic Enforcer Utility for the Personal Engineering Knowledge System.

This module is the hard safety boundary for any write operation against the
Obsidian vault. It does NOT talk to MCP itself and does NOT talk to the vault
directly for canonical writes -- it only:
  - derives filesystem scope from entity scope
  - validates paths against that scope and against hard forbidden zones
  - manages recovery records (pre-state capture, transaction manifests)
  - manages transaction state transitions
  - writes an append-only audit log

Canonical MCP read/write calls are performed by the calling agent (OpenCode),
which MUST consult this module's decisions before calling any MCP write tool,
and MUST NOT call an MCP write tool if this module returns allowed=False or
raises EnforcerError.

ENTITY SCOPE NOTE: the entity->filesystem scope mapping in
derive_filesystem_scope() is a manually curated registry
(_ENTITY_SCOPE_REGISTRY) covering the canonical entities currently
authorized for documentation work. It is conservative by design: an entity
must be explicitly registered with its own narrow scope before any path
under that entity's name can be validated. A future system may derive this
registry from the knowledge model (Phase 1A/1B) instead of a hand-maintained
table, but the safety property -- unknown entity => BLOCKED, never
unrestricted -- must be preserved by any such change.
"""

import os
import json
import hashlib
import fnmatch
import tempfile
import datetime
from pathlib import Path

VAULT_ROOT = Path(tempfile.gettempdir()) / "freya-enforcer-fixture-vault"
CANONICAL_ROOT = VAULT_ROOT / "Notion"
FORBIDDEN_DIRS = [VAULT_ROOT / ".obsidian", VAULT_ROOT / "Claude Data"]
RECOVERY_ROOT = Path(tempfile.gettempdir()) / "freya-enforcer-fixture-recovery"

# Canonical entity -> filesystem scope registry.
#
# This is a manually curated, conservative allowlist. Filesystem scope is
# ALWAYS derived from entity identity via this registry -- it is never
# inferred from the requested path itself (e.g. "path contains ClipOS" is
# NOT a valid basis for granting scope). An entity absent from this
# registry has NO derivable scope: derive_filesystem_scope() raises
# EnforcerError for it, and callers MUST treat that as BLOCKED, never as
# an unrestricted/broad fallback (e.g. never substitute "Notion/**").
#
# Scopes are kept as narrow as each entity's known canonical subtree, per
# the invariant: entity scope is authoritative, filesystem scope is
# derived from it, and a request may only narrow that derived scope, never
# expand it. Adding a new entity here is a deliberate, reviewable change --
# it is not inferred automatically from vault contents.
_ENTITY_SCOPE_REGISTRY = {
    # --- test-only entities, preserved for enforcer test-suite compatibility ---
    "_ENFORCER_TEST": ["Notion/_ENFORCER_TEST.md"],
    "_ENFORCER_EXISTING_TEST": ["Notion/_ENFORCER_EXISTING_TEST.md"],
    "_ENFORCER_IDEMPOTENCY_TEST": ["Notion/_ENFORCER_IDEMPOTENCY_TEST.md"],
    "_ENFORCER_STALE_PLAN_TEST": ["Notion/_ENFORCER_STALE_PLAN_TEST.md"],
    "_ENFORCER_CRASH_BEFORE_WRITE": ["Notion/_ENFORCER_CRASH_BEFORE_WRITE.md"],
    "_ENFORCER_CRASH_AFTER_WRITE": ["Notion/_ENFORCER_CRASH_AFTER_WRITE.md"],
    "_ENFORCER_CRASH_BEFORE_WRITE_V2": ["Notion/_ENFORCER_CRASH_BEFORE_WRITE_V2.md"],
    "_ENFORCER_CRASH_DURING_ROLLBACK": ["Notion/_ENFORCER_CRASH_DURING_ROLLBACK.md"],

    # --- project entities ---
    "UsageOS": ["Notion/UsageOS*.md", "Notion/UsageOS/**"],
    "ClipOS": ["Notion/ClipOS/**", "Notion/ClipOS Logs.md"],
    "CompanionOS": ["Notion/CompanionOS/**"],
    "StudioOS": [
        "Notion/StudioOS/**",
        "Notion/StudioOS - Chapter 1 Scene Map/**",
    ],
    "PersonaOS": ["Notion/PersonaOS/**"],
    "ResearchOS": ["Notion/ResearchOS/**"],

    # --- infrastructure entities ---
    "ATLAS": ["Notion/ATLAS.md"],
    "Infrastructure/n8n": ["Notion/Infrastructure/n8n.md"],
    "Infrastructure/PostgreSQL": ["Notion/Infrastructure/PostgreSQL.md"],
    "Infrastructure/Caddy": ["Notion/Infrastructure/Caddy.md"],
}

# Backward-compatible alias: earlier revisions of this module exposed the
# registry under this name. Kept as an alias (not a copy) so any external
# code or tests referencing it by the old name continue to see the same
# entries.
_TEST_ENTITY_SCOPE_MAP = _ENTITY_SCOPE_REGISTRY

VALID_STATES = [
    "PLANNED", "AUTHORIZED", "PATH_VALIDATED", "RECOVERY_CREATED",
    "RECOVERY_VERIFIED", "APPLYING", "APPLIED", "READ_BACK_VERIFIED",
    "VALIDATED", "RESTORING", "RESTORED", "RESTORE_VALIDATED", "COMPLETE",
    "BLOCKED", "APPLY_FAILED", "VALIDATION_FAILED", "RESTORE_FAILED",
]

TRANSACTION_TYPES = ("MUTATION", "DELETE_ONLY")
DEFAULT_TRANSACTION_TYPE = "MUTATION"
_COMMON_PREFIX = [
    "PLANNED", "AUTHORIZED", "PATH_VALIDATED", "RECOVERY_CREATED",
    "RECOVERY_VERIFIED", "APPLYING", "APPLIED", "READ_BACK_VERIFIED",
    "VALIDATED",
]

_HAPPY_PATH_BY_TYPE = {
    "MUTATION": _COMMON_PREFIX + ["RESTORING", "RESTORED", "RESTORE_VALIDATED", "COMPLETE"],
    "DELETE_ONLY": _COMMON_PREFIX + ["COMPLETE"],
}

_FAILURE_STATES = {"BLOCKED", "APPLY_FAILED", "VALIDATION_FAILED", "RESTORE_FAILED"}


def _build_transitions(happy_path):
    transitions = {}
    for i, s in enumerate(happy_path[:-1]):
        transitions.setdefault(s, set()).add(happy_path[i + 1])
    for s in VALID_STATES:
        if s not in _FAILURE_STATES:
            transitions.setdefault(s, set()).update(_FAILURE_STATES)
    return transitions


_ALLOWED_TRANSITIONS_BY_TYPE = {
    t: _build_transitions(p) for t, p in _HAPPY_PATH_BY_TYPE.items()
}

# Rollback path (Phase 8.2-B remediation). A MUTATION transaction whose
# post-write verification failed (VALIDATION_FAILED) must be able to run and
# attest its own restoration -- RESTORING -> RESTORED -> RESTORE_VALIDATED --
# or record that restoration was impossible (RESTORE_FAILED). Every other
# failure state (BLOCKED, APPLY_FAILED, RESTORE_FAILED) stays terminal and
# DELETE_ONLY transactions are unchanged. update_transaction_state() refuses
# COMPLETE for any transaction whose history contains a failure state, so this
# edge can never turn a failed write into a successful one.
_ALLOWED_TRANSITIONS_BY_TYPE["MUTATION"]["VALIDATION_FAILED"] = {"RESTORING", "RESTORE_FAILED"}


class EnforcerError(Exception):
    pass


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def derive_filesystem_scope(entity_scope: dict) -> list:
    """entity_scope = {"primary": [...], "secondary": [...]}. Returns a list
    of vault-relative glob patterns, looked up from _ENTITY_SCOPE_REGISTRY.
    An entity not present in the registry has no derivable scope: this
    raises EnforcerError, and callers MUST treat that as BLOCKED, never as
    unrestricted access (never fall back to a broad/default scope)."""
    primary = entity_scope.get("primary", [])
    patterns = []
    for entity in primary:
        mapped = _ENTITY_SCOPE_REGISTRY.get(entity)
        if mapped is None:
            raise EnforcerError(
                f"No filesystem scope mapping for entity '{entity}' "
                f"(unknown entity; not in _ENTITY_SCOPE_REGISTRY -- BLOCKED, not unrestricted)"
            )
        patterns.extend(mapped)
    return patterns


def _canonicalize(path_str: str) -> Path:
    p = Path(path_str)
    if not p.is_absolute():
        p = VAULT_ROOT / p
    return Path(os.path.abspath(str(p)))


def _is_relative_to(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def _pattern_within(requested_pattern: str, derived_patterns: list) -> bool:
    for dp in derived_patterns:
        if requested_pattern == dp:
            return True
        if fnmatch.fnmatch(requested_pattern, dp):
            return True
    return False


def _path_matches_pattern(rel_path: Path, pattern: str) -> bool:
    return fnmatch.fnmatch(str(rel_path), pattern)


def validate_path(path_str: str, derived_scope: list, requested_scope: list = None) -> dict:
    """Returns {"allowed": bool, "reason": str, "resolved_path": str|None}.
    Fails closed: any uncertainty results in allowed=False."""
    if not path_str or ".." in Path(path_str).parts:
        return {"allowed": False, "reason": "path is empty or contains traversal ('..')", "resolved_path": None}

    resolved = _canonicalize(path_str)

    if not _is_relative_to(resolved, CANONICAL_ROOT):
        return {"allowed": False, "reason": "path is outside Notion/ (canonical root)", "resolved_path": str(resolved)}

    for forbidden in FORBIDDEN_DIRS:
        if _is_relative_to(resolved, forbidden):
            return {"allowed": False, "reason": f"path is inside forbidden directory {forbidden}", "resolved_path": str(resolved)}

    effective_scope = derived_scope
    if requested_scope:
        for pattern in requested_scope:
            if not _pattern_within(pattern, derived_scope):
                return {
                    "allowed": False,
                    "reason": f"requested filesystem_scope '{pattern}' exceeds derived scope {derived_scope} (BLOCKED/ESCALATE)",
                    "resolved_path": str(resolved),
                }
        effective_scope = requested_scope

    rel = resolved.relative_to(VAULT_ROOT)
    if not any(_path_matches_pattern(rel, pat) for pat in effective_scope):
        return {"allowed": False, "reason": f"path {rel} does not match effective scope {effective_scope}", "resolved_path": str(resolved)}

    return {"allowed": True, "reason": "ok", "resolved_path": str(resolved)}


def _atomic_write(path: Path, content: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp_", suffix=".swap")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, str(path))
    except Exception:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise


def create_recovery_point(transaction_id, entity_scope, filesystem_scope_derived,
                           filesystem_scope_requested, target_path, pre_existing,
                           pre_content, mode="APPLY", authorization="APPROVED",
                           model=None, mcp_server="mcp-tools-istefox",
                           intended_operation="create",
                           transaction_type=DEFAULT_TRANSACTION_TYPE):
    if transaction_type not in TRANSACTION_TYPES:
        raise EnforcerError("unknown transaction_type: " + str(transaction_type))
    tx_dir = RECOVERY_ROOT / transaction_id
    (tx_dir / "prestate").mkdir(parents=True, exist_ok=True)
    (tx_dir / "poststate").mkdir(parents=True, exist_ok=True)

    pre_content_hash = hashlib.sha256(pre_content.encode()).hexdigest() if pre_content is not None else None

    manifest = {
        "transaction_id": transaction_id,
        "timestamp_created": _now(),
        "status": "PLANNED",
        "transaction_type": transaction_type,
        "mode": mode,
        "authorization": authorization,
        "entity_scope": entity_scope,
        "filesystem_scope_derived": filesystem_scope_derived,
        "filesystem_scope_requested": filesystem_scope_requested,
        "target_path": target_path,
        "pre_existing": pre_existing,
        "pre_content_hash": pre_content_hash,
        "pre_content_file": None,
        "intended_operation": intended_operation,
        "model": model,
        "mcp_server": mcp_server,
        "state_history": [{"state": "PLANNED", "timestamp": _now()}],
    }

    if pre_existing and pre_content is not None:
        pre_file = tx_dir / "prestate" / (Path(target_path).name + ".txt")
        _atomic_write(pre_file, pre_content)
        manifest["pre_content_file"] = str(pre_file)

    manifest_path = tx_dir / "manifest.json"
    _atomic_write(manifest_path, json.dumps(manifest, indent=2))
    _append_log(transaction_id, "RECOVERY_CREATED", target_path, "manifest and prestate written")
    return manifest


def read_recovery_point(transaction_id):
    manifest_path = RECOVERY_ROOT / transaction_id / "manifest.json"
    if not manifest_path.exists():
        raise EnforcerError(f"no recovery point found for transaction {transaction_id}")
    with open(manifest_path) as f:
        return json.load(f)


def verify_recovery_point(transaction_id) -> bool:
    try:
        manifest = read_recovery_point(transaction_id)
    except EnforcerError:
        return False

    required = ["transaction_id", "target_path", "pre_existing", "intended_operation"]
    if any(k not in manifest for k in required):
        return False
    if manifest["transaction_id"] != transaction_id:
        return False
    if manifest["pre_existing"]:
        pf = manifest.get("pre_content_file")
        if not pf or not Path(pf).exists():
            return False
    return True


def validate_recovery_point(transaction_id) -> bool:
    # Kept distinct from verify_recovery_point in the API surface in case
    # future logic needs deeper semantic validation beyond structural checks.
    return verify_recovery_point(transaction_id)


def update_transaction_state(transaction_id, new_state, note=""):
    if new_state not in VALID_STATES:
        raise EnforcerError(f"unknown state '{new_state}'")

    manifest = read_recovery_point(transaction_id)
    current = manifest["status"]
    tx_type = manifest.get("transaction_type", DEFAULT_TRANSACTION_TYPE)
    if tx_type not in _ALLOWED_TRANSITIONS_BY_TYPE:
        tx_type = DEFAULT_TRANSACTION_TYPE

    allowed_next = _ALLOWED_TRANSITIONS_BY_TYPE[tx_type].get(current, set())
    if new_state not in allowed_next and new_state != current:
        raise EnforcerError(f"invalid transition {current} -> {new_state} (transaction_type={tx_type})")
    if new_state == "COMPLETE":
        failed = [h["state"] for h in manifest.get("state_history", []) if h.get("state") in _FAILURE_STATES]
        if failed:
            raise EnforcerError(f"cannot COMPLETE a transaction that passed through failure state(s) {failed}")

    manifest["status"] = new_state
    manifest["state_history"].append({"state": new_state, "timestamp": _now(), "note": note})

    manifest_path = RECOVERY_ROOT / transaction_id / "manifest.json"
    _atomic_write(manifest_path, json.dumps(manifest, indent=2))
    _append_log(transaction_id, new_state, manifest.get("target_path"), note)
    return manifest


def determine_restore_operation(transaction_id) -> dict:
    manifest = read_recovery_point(transaction_id)
    if manifest["pre_existing"]:
        pf = manifest.get("pre_content_file")
        if not pf or not Path(pf).exists():
            raise EnforcerError("pre_existing=True but pre-state content file missing; cannot safely restore")
        with open(pf) as f:
            content = f.read()
        return {"operation": "restore_content", "target_path": manifest["target_path"], "content": content}
    else:
        return {"operation": "delete", "target_path": manifest["target_path"]}


def record_audit_event(transaction_id, event, target, result, extra=None):
    _append_log(transaction_id, event, target, result, extra)


def _append_log(transaction_id, event, target, result, extra=None):
    log_path = RECOVERY_ROOT / transaction_id / "log.txt"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    line = f"{_now()}\t{transaction_id}\t{event}\t{target}\t{result}"
    if extra:
        line += f"\t{extra}"
    with open(log_path, "a") as f:
        f.write(line + "\n")
