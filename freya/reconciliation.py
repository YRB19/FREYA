"""Phase 9A: read-only transaction, path-lock and recovery-artifact reconciliation.

Hard guarantees
  * Database access goes only through ``ReadOnlyStateView`` (SQLite ``mode=ro``).
  * Nothing here imports or calls the canonical executor, the enforcer or the
    MCP adapter. Findings are in-memory only; nothing is repaired or deleted.
  * A component that cannot be evaluated is reported UNKNOWN with the real
    exception text; errors are never converted into a healthy result.

Transaction and artifact contract
  * See TERMINAL_STATES and EXPECTED_ENFORCER_STATE for supported outcomes.
    Unsuccessful execution is reported explicitly; unresolved writes require
    review and retain their quarantine. The enforcer pairs
    COMMITTED<->COMPLETE and ROLLED_BACK<->RESTORE_VALIDATED, DRY_RUN_VALIDATED
    <->RECOVERY_VERIFIED. Terminal transactions emit an event named like the state.
  * Recovery artifact = directory ``<recovery>/<transaction_id>/manifest.json``
    (+ a pre-state file). Manifest keys consulted here: transaction_id,
    target_path, status, pre_existing, pre_content_hash (NULLABLE),
    pre_content_file, state_history[{state,timestamp,note}]. The post hash lives
    in SQLite (transactions.post_hash), NOT in the manifest, and ``action`` is
    not a manifest field.
  * Historical ``tx-*`` directories with no database row are reported as ONE
    aggregated INFO finding. Current tests use temporary recovery roots.
Anything not listed above is not assumed.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import known_residue
from .health_report import ComponentStatus, Finding, HealthReport, component_status, redact
from .readonly_db import ReadOnlyStateView

DEFAULT_RECOVERY_DIR = "~/.local/share/knowledge-system/recovery"
LOCK_STALE_SECONDS = 6 * 3600
SAMPLE = 5

TERMINAL_STATES = frozenset(
    {"COMMITTED", "ROLLED_BACK", "NOT_APPLICABLE", "DRY_RUN_VALIDATED", "ALREADY_APPLIED", "STALE",
     "PLAN_ONLY", "SKIPPED_DEPENDENCY_FAILED", "BLOCKED", "VALIDATION_FAILED", "WRITE_FAILED", "ROLLBACK_FAILED"}
)
# state -> acceptable enforcer_state values (None = enforcer never ran)
EXPECTED_ENFORCER_STATE = {
    "COMMITTED": {"COMPLETE"},
    "ROLLED_BACK": {"RESTORE_VALIDATED"},
    "DRY_RUN_VALIDATED": {"RECOVERY_VERIFIED"},
    "NOT_APPLICABLE": {None},
    "PLAN_ONLY": {None},
    "SKIPPED_DEPENDENCY_FAILED": {None},
    "ALREADY_APPLIED": {None},
    "STALE": {None, "RECOVERY_VERIFIED"},
    "BLOCKED": {None, "RECOVERY_VERIFIED"},
    "VALIDATION_FAILED": {None},
    "WRITE_FAILED": {"APPLY_FAILED", "VALIDATION_FAILED"},
    "ROLLBACK_FAILED": {"RESTORE_FAILED"},
}
IN_FLIGHT_EVENTS = frozenset({"EXECUTION_STARTED", "PATH_VALIDATED", "RECOVERY_VERIFIED", "APPLYING"})


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


class Phase9AReconciliation:
    def __init__(self, store, recovery_dir=None, lock_stale_seconds: float = LOCK_STALE_SECONDS):
        if hasattr(store, "_conn_ro"):
            self.view = store
        elif isinstance(store, (str, os.PathLike)):
            self.view = ReadOnlyStateView(store)
        else:
            self.view = store  # fails loudly (UNKNOWN + real error) at load time
        self.recovery_dir = Path(os.fspath(recovery_dir or DEFAULT_RECOVERY_DIR)).expanduser()
        self.lock_stale_seconds = float(lock_stale_seconds)

    # ------------------------------------------------------------------ public
    def reconcile(self, now: Optional[float] = None) -> HealthReport:
        now = time.time() if now is None else float(now)
        report = HealthReport(timestamp=now)
        try:
            txs, evs, locks = self._load()
        except Exception as exc:  # reported accurately, never swallowed into success
            err = f"{type(exc).__name__}: {exc}"
            report.add(ComponentStatus(
                "sqlite", "UNKNOWN", error=err, evidence={"error": err},
                findings=[Finding(
                    component="sqlite", category="SQLITE_UNAVAILABLE", severity="ERROR",
                    summary="state database could not be read", evidence={"error": err},
                    confidence="high",
                    recommended_action="restore read access; reconciliation cannot proceed")]))
            for name in ("transactions", "path_locks", "recovery"):
                report.add(ComponentStatus(name, "UNKNOWN", error=f"not evaluated: sqlite unavailable ({err})"))
            return report

        report.add(ComponentStatus("sqlite", "HEALTHY", evidence={
            "transactions": len(txs), "transaction_events": len(evs), "path_locks": len(locks)}))
        for name, fn in (
            ("transactions", lambda: self._transactions(txs, evs)),
            ("path_locks", lambda: self._locks(txs, locks, now)),
            ("recovery", lambda: self._recovery(txs)),
        ):
            try:
                findings, evidence = fn()
                report.add(ComponentStatus(name, component_status(findings), findings, evidence))
            except Exception as exc:
                err = f"{type(exc).__name__}: {exc}"
                report.add(ComponentStatus(name, "UNKNOWN", error=err, evidence={"error": err}))
        return report

    # ----------------------------------------------------------------- loading
    def _load(self) -> Tuple[List[dict], List[dict], List[dict]]:
        with self.view._conn_ro() as conn:
            conn.execute("BEGIN")  # one consistent snapshot for all three reads
            txs = [dict(r) for r in conn.execute("SELECT * FROM transactions ORDER BY transaction_id")]
            evs = [dict(r) for r in conn.execute("SELECT rowid AS _rowid, * FROM transaction_events ORDER BY rowid")]
            locks = [dict(r) for r in conn.execute("SELECT * FROM path_locks ORDER BY canonical_path")]
        return txs, evs, locks

    @staticmethod
    def _emit(out: List[Finding], f: Finding) -> None:
        e = known_residue.lookup(f.transaction_id, f.canonical_path, f.category)
        if e is not None:  # exact (tx, path, category) match only
            f.severity = "INFO"
            f.known_residue = True
            f.escalation_required = False
            f.repair_permitted = False
            f.temporal_classification = "historical"
            f.evidence = redact({**f.evidence, "classification": "KNOWN_HISTORICAL_RESIDUE",
                                 "residue_reason": e.reason})
            f.recommended_action = "preserve; do not release, delete or repair"
        out.append(f)

    @staticmethod
    def _txev(t: dict) -> Dict[str, Any]:
        return {k: t.get(k) for k in ("state", "enforcer_state", "action", "mode", "pre_hash", "post_hash", "error")}

    # ------------------------------------------------------------ transactions
    def _transactions(self, txs, evs):
        out: List[Finding] = []
        by_tx: Dict[str, List[dict]] = {}
        for e in evs:
            by_tx.setdefault(e["transaction_id"], []).append(e)
        ids = {t["transaction_id"] for t in txs}
        for t in txs:
            tid, st, es = t["transaction_id"], t["state"], t.get("enforcer_state")
            events = by_tx.get(tid, [])
            names = [e["event"] for e in events]
            base = dict(component="transactions", transaction_id=tid, canonical_path=t.get("canonical_path"),
                        entity=t.get("entity"), current_state=st, observed_state=es,
                        provenance={"source": "sqlite:transactions+transaction_events"})
            ev = self._txev(t)
            if st == "RECOVERY_REQUIRED":
                restarts = [e for e in events if e["event"] == "RESTART_RECOVERY"]
                ambiguous = bool(restarts) and "AMBIGUOUS" in str(restarts[-1].get("result"))
                self._emit(out, Finding(
                    category="TX_AMBIGUOUS_OUTCOME" if ambiguous else "TX_RECOVERY_REQUIRED",
                    severity="WARNING", escalation_required=True,
                    summary=f"{tid} is RECOVERY_REQUIRED" + (" with an AMBIGUOUS outcome" if ambiguous else ""),
                    evidence={**ev, "events": names}, recommended_action=(
                        "do not treat as success; confirm actual canonical state through MCP, then decide; "
                        "if it is Phase 8 experiment residue, register it explicitly"), **base))
            elif st in {"WRITE_FAILED", "ROLLBACK_FAILED"}:
                self._emit(out, Finding(
                    category="TX_EXECUTION_FAILED", severity="ERROR", escalation_required=True,
                    summary=f"{tid} failed ({st}); target remains quarantined",
                    evidence={**ev, "events": names}, recommended_action="review canonical and recovery evidence before any further write", **base))
            elif st in {"BLOCKED", "VALIDATION_FAILED", "STALE", "SKIPPED_DEPENDENCY_FAILED", "ROLLED_BACK"}:
                self._emit(out, Finding(
                    category="TX_EXECUTION_UNSUCCESSFUL", severity="INFO",
                    summary=f"{tid} did not commit ({st})", evidence={**ev, "events": names},
                    recommended_action="review or replan if the requested change is still needed", **base))
            elif st not in TERMINAL_STATES:
                self._emit(out, Finding(
                    category="TX_UNRECOGNIZED_OR_INFLIGHT_STATE", severity="WARNING", escalation_required=True,
                    summary=f"{tid} has non-terminal/unrecognized state {st!r}", evidence={**ev, "events": names},
                    confidence="medium", recommended_action="determine whether the transaction is still running", **base))
            expected = EXPECTED_ENFORCER_STATE.get(st)
            if expected is not None and es not in expected:
                self._emit(out, Finding(
                    category="TX_ENFORCER_STATE_MISMATCH", severity="ERROR",
                    summary=f"{tid}: state {st} but enforcer_state {es!r} (expected one of {sorted(map(str, expected))})",
                    evidence=ev, recommended_action="inspect transaction/enforcer lifecycle; no automatic repair", **base))
            if st == "COMMITTED":
                if not t.get("post_hash"):
                    self._emit(out, Finding(
                        category="TX_COMMITTED_WITHOUT_POST_HASH", severity="ERROR", subject="post_hash",
                        summary=f"{tid} is COMMITTED but has no post_hash", evidence=ev,
                        recommended_action="verify canonical content via MCP read-back", **base))
                if not any(e["event"] == "COMMITTED" and "read-back" in str(e.get("result")) for e in events):
                    self._emit(out, Finding(
                        category="TX_COMMITTED_WITHOUT_READBACK_EVENT", severity="ERROR", subject="readback",
                        summary=f"{tid} is COMMITTED without a read-back-verified COMMITTED event",
                        evidence={**ev, "events": names},
                        recommended_action="verify canonical content via MCP read-back", **base))
            if st in TERMINAL_STATES and st not in names:
                self._emit(out, Finding(
                    category="TX_LIFECYCLE_MISSING_TERMINAL_EVENT", severity="WARNING", subject="terminal_event",
                    summary=f"{tid} is {st} but has no {st} event", evidence={**ev, "events": names},
                    recommended_action="inspect transaction_events", **base))
            if "EXECUTION_STARTED" not in names:
                self._emit(out, Finding(
                    category="TX_LIFECYCLE_NO_START_EVENT", severity="WARNING", subject="start_event",
                    summary=f"{tid} has no EXECUTION_STARTED event", evidence={**ev, "events": names},
                    recommended_action="inspect transaction_events", **base))
            if st in ("COMMITTED", "ROLLED_BACK") and names and names[-1] in IN_FLIGHT_EVENTS:
                self._emit(out, Finding(
                    category="TX_TERMINAL_WITH_INFLIGHT_LAST_EVENT", severity="WARNING", subject="last_event",
                    summary=f"{tid} is {st} but its last event is {names[-1]}", evidence={**ev, "events": names},
                    recommended_action="inspect transaction_events", **base))
        orphan = sorted({e["transaction_id"] for e in evs if e["transaction_id"] not in ids})
        if orphan:
            self._emit(out, Finding(
                component="transactions", category="EVENTS_WITHOUT_TRANSACTION", severity="ERROR", subject="orphan_events",
                summary=f"{len(orphan)} transaction id(s) have events but no transaction row",
                evidence={"count": len(orphan), "sample": orphan[:SAMPLE]},
                recommended_action="investigate; do not delete"))
        return out, {"transactions": len(txs), "events": len(evs)}

    # ------------------------------------------------------------------- locks
    def _locks(self, txs, locks, now):
        out: List[Finding] = []
        by_id = {t["transaction_id"]: t for t in txs}
        active_by_path: Dict[str, List[str]] = {}
        for t in txs:
            if t["state"] not in TERMINAL_STATES and t["state"] != "RECOVERY_REQUIRED":
                active_by_path.setdefault(t.get("canonical_path"), []).append(t["transaction_id"])
        for lk in locks:
            tid, path, at = lk["transaction_id"], lk["canonical_path"], lk.get("locked_at")
            age = round(now - float(at), 1) if at is not None else None
            t = by_id.get(tid)
            base = dict(component="path_locks", transaction_id=tid, canonical_path=path,
                        provenance={"source": "sqlite:path_locks"})
            ev = {"locked_at": at, "age_seconds": age}
            if t is None:
                self._emit(out, Finding(
                    category="LOCK_ORPHANED", severity="ERROR", summary=f"lock on {path} owned by nonexistent {tid}",
                    evidence=ev, recommended_action="report only; do not release automatically", **base))
                continue
            st = t["state"]
            ev.update(owner_state=st, owner_enforcer_state=t.get("enforcer_state"))
            if t.get("canonical_path") != path:
                self._emit(out, Finding(
                    category="LOCK_PATH_MISMATCH", severity="ERROR", subject="path",
                    summary=f"lock path {path} differs from owner transaction path {t.get('canonical_path')}",
                    evidence=ev, current_state=st, recommended_action="inspect; do not release automatically", **base))
            if st in {"RECOVERY_REQUIRED", "WRITE_FAILED", "ROLLBACK_FAILED"}:
                self._emit(out, Finding(
                    category="LOCK_ON_RECOVERY_REQUIRED_TX", severity="WARNING", current_state=st,
                    summary=f"lock on {path} is held by RECOVERY_REQUIRED {tid}", evidence=ev,
                    escalation_required=True, recommended_action="report only; recovery decision needed", **base))
            elif st in TERMINAL_STATES:
                self._emit(out, Finding(
                    category="LOCK_ON_TERMINAL_TX", severity="ERROR", current_state=st,
                    summary=f"lock on {path} is retained by terminal ({st}) {tid}", evidence=ev,
                    recommended_action="report only; release requires separate authorization", **base))
            else:
                stale = age is not None and age > self.lock_stale_seconds
                self._emit(out, Finding(
                    category="LOCK_STALE_INFLIGHT" if stale else "LOCK_ACTIVE",
                    severity="WARNING" if stale else "INFO", current_state=st,
                    summary=f"lock on {path} held by in-flight {tid} ({'stale' if stale else 'active'})",
                    evidence=ev, recommended_action="verify the owner is still running" if stale else "none", **base))
            others = sorted(other for other in active_by_path.get(path, []) if other != tid)
            if others:
                self._emit(out, Finding(
                    category="LOCK_CONFLICT", severity="WARNING", subject="conflict", current_state=st,
                    summary=f"other active transaction(s) target locked path {path}",
                    evidence={**ev, "other_transactions": others[:SAMPLE]},
                    recommended_action="inspect concurrent transactions", **base))
        return out, {"locks": len(locks)}

    # ---------------------------------------------------------------- recovery
    @staticmethod
    def _manifest(d: Path) -> Tuple[Optional[dict], Optional[str]]:
        mp = d / "manifest.json"
        if not mp.is_file():
            return None, "manifest.json missing"
        try:
            m = json.loads(mp.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            return None, f"unreadable or invalid JSON ({type(e).__name__})"
        if not isinstance(m, dict):
            return None, "manifest is not a JSON object"
        if not isinstance(m.get("transaction_id"), str):
            return None, "manifest lacks transaction_id"
        for key in ("target_path", "pre_content_file", "pre_content_hash"):
            if m.get(key) is not None and not isinstance(m[key], str):
                return None, f"manifest {key} must be a string or null"
        if m.get("pre_existing") is not None and not isinstance(m["pre_existing"], bool):
            return None, "manifest pre_existing must be a boolean or null"
        return m, None

    @staticmethod
    def _prestate(d: Path, m: dict) -> Optional[Path]:
        p = m.get("pre_content_file")
        if not p:
            return None
        cand = Path(p)
        root = d.resolve()
        for c in (cand if cand.is_absolute() else d / cand, d / cand.name, d / "prestate" / cand.name):
            if c.resolve().is_relative_to(root) and c.is_file():
                return c
        return None

    def _recovery(self, txs):
        out: List[Finding] = []
        root = self.recovery_dir
        if not root.is_dir():
            out.append(Finding(
                component="recovery", category="RECOVERY_STORE_MISSING", severity="CRITICAL",
                summary=f"recovery store {root} is not an accessible directory",
                evidence={"path": str(root)}, recommended_action="no APPLY may proceed until the recovery store is available"))
            return out, {"recovery_dir": str(root)}
        by_id = {t["transaction_id"]: t for t in txs}
        entries = sorted(root.iterdir(), key=lambda p: p.name)
        present = {e.name for e in entries if e.is_dir()}
        unreferenced, unref_bad, odd = [], [], []
        for d in entries:
            if not d.is_dir() or not d.name.startswith("tx-"):
                odd.append(d.name)
                continue
            m, problem = self._manifest(d)
            t = by_id.get(d.name)
            if t is None:
                unreferenced.append(d.name)
                if problem:
                    unref_bad.append((d.name, problem))
                continue
            base = dict(component="recovery", transaction_id=d.name, canonical_path=t.get("canonical_path"),
                        current_state=t["state"], observed_state=t.get("enforcer_state"),
                        provenance={"source": "recovery_artifact+sqlite:transactions", "artifact": d.name})
            if problem:
                self._emit(out, Finding(
                    category="RECOVERY_MALFORMED_ARTIFACT", severity="ERROR", summary=f"artifact for {d.name}: {problem}",
                    evidence={"problem": problem}, recommended_action="do not modify; inspect manually", **base))
                continue
            self._check_referenced(out, d, m, t, base)
        for tid, t in sorted(by_id.items()):
            if t.get("enforcer_state") is not None and tid not in present:
                sev = "ERROR" if t["state"] in ("COMMITTED", "ROLLED_BACK", "RECOVERY_REQUIRED") else "WARNING"
                self._emit(out, Finding(
                    component="recovery", category="RECOVERY_ARTIFACT_MISSING", severity=sev, transaction_id=tid,
                    canonical_path=t.get("canonical_path"), current_state=t["state"], observed_state=t.get("enforcer_state"),
                    summary=f"{tid} reached the enforcer ({t.get('enforcer_state')}) but has no recovery artifact",
                    evidence=self._txev(t), recommended_action="do not fabricate artifacts; investigate"))
        if unreferenced:
            out.append(Finding(
                component="recovery", category="RECOVERY_UNREFERENCED_ARTIFACTS", severity="INFO", subject="unreferenced",
                summary=f"{len(unreferenced)} recovery artifact(s) have no matching transaction row",
                evidence={"count": len(unreferenced), "sample": unreferenced[:SAMPLE],
                          "note": "consistent with Layer 8/enforcer test runs writing to the real recovery root; not a defect"},
                confidence="medium", temporal_classification="historical",
                recommended_action="none; recovery artifacts are audit evidence and must not be deleted"))
        if unref_bad:
            out.append(Finding(
                component="recovery", category="RECOVERY_MALFORMED_ARTIFACT", severity="WARNING", subject="unreferenced_malformed",
                summary=f"{len(unref_bad)} unreferenced recovery artifact(s) are malformed",
                evidence={"count": len(unref_bad), "sample": [f"{n}: {p}" for n, p in unref_bad[:SAMPLE]]},
                recommended_action="inspect; do not modify"))
        if odd:
            out.append(Finding(
                component="recovery", category="RECOVERY_UNEXPECTED_ENTRY", severity="INFO", subject="unexpected_entry",
                summary=f"{len(odd)} non tx-* entr(y/ies) in the recovery store",
                evidence={"count": len(odd), "sample": odd[:SAMPLE]}, recommended_action="none"))
        return out, {"recovery_dir": str(root), "directories": len(present),
                     "referenced": len(present) - len(unreferenced) - sum(1 for e in entries if e.is_dir() and not e.name.startswith("tx-")),
                     "unreferenced": len(unreferenced)}

    def _check_referenced(self, out, d: Path, m: dict, t: dict, base: dict) -> None:
        tid = d.name
        if m["transaction_id"] != tid:
            self._emit(out, Finding(category="RECOVERY_ID_MISMATCH", severity="ERROR", subject="id",
                summary=f"manifest transaction_id {m['transaction_id']} != directory {tid}",
                evidence={"manifest_id": m["transaction_id"]}, recommended_action="do not modify; inspect", **base))
        tp = m.get("target_path")
        if not tp:
            self._emit(out, Finding(category="RECOVERY_TARGET_MISSING", severity="ERROR", subject="target",
                summary=f"manifest for {tid} lacks target_path",
                evidence={"manifest_target": tp}, recommended_action="do not restore; inspect", **base))
        if tp and t.get("canonical_path") and tp != t["canonical_path"]:
            self._emit(out, Finding(category="RECOVERY_TARGET_MISMATCH", severity="ERROR", subject="target",
                summary=f"manifest target_path {tp} != transaction path {t['canonical_path']}",
                evidence={"manifest_target": tp}, recommended_action="inspect", **base))
        mh, dh = m.get("pre_content_hash"), t.get("pre_hash")
        if mh and dh and mh != dh:
            self._emit(out, Finding(category="RECOVERY_PRE_HASH_MISMATCH", severity="ERROR", subject="pre_hash",
                summary=f"manifest pre_content_hash differs from transactions.pre_hash for {tid}",
                evidence={"manifest": mh, "sqlite": dh}, recommended_action="do not restore; inspect", **base))
        if m.get("pre_existing") is True:
            if not mh:
                self._emit(out, Finding(category="RECOVERY_PRE_STATE_MISSING", severity="WARNING", subject="pre_hash_null",
                    summary=f"{tid} had a pre-existing target but the manifest has no pre_content_hash",
                    evidence={"pre_existing": True}, confidence="medium", recommended_action="inspect", **base))
            pf = self._prestate(d, m)
            if pf is None:
                self._emit(out, Finding(category="RECOVERY_PRESTATE_FILE_MISSING", severity="ERROR", subject="prestate_file",
                    summary=f"pre-state file for {tid} is missing or outside its recovery artifact",
                    evidence={"pre_content_file": m.get("pre_content_file")}, recommended_action="inspect", **base))
            elif mh and _sha256_file(pf) != mh:
                self._emit(out, Finding(category="RECOVERY_PRESTATE_FILE_HASH_MISMATCH", severity="ERROR", subject="prestate_hash",
                    summary=f"pre-state file for {tid} does not match its recorded hash",
                    evidence={"file": pf.name, "recorded": mh}, recommended_action="inspect; never restore from it", **base))
        if t["state"] == "COMMITTED" and m.get("status") != "COMPLETE":
            self._emit(out, Finding(category="RECOVERY_STATE_INCONSISTENT", severity="WARNING", subject="status",
                summary=f"{tid} is COMMITTED but manifest status is {m.get('status')!r}",
                evidence={"manifest_status": m.get("status")}, recommended_action="inspect", **base))
        hist = m.get("state_history")
        if isinstance(hist, list) and hist and isinstance(hist[-1], dict):
            last = hist[-1].get("state")
            if t.get("enforcer_state") and last and last != t["enforcer_state"]:
                self._emit(out, Finding(category="RECOVERY_ENFORCER_STATE_DIVERGENCE", severity="WARNING", subject="state_history",
                    summary=f"manifest last state {last} != enforcer_state {t['enforcer_state']} for {tid}",
                    evidence={"manifest_last_state": last}, confidence="medium", recommended_action="inspect", **base))
