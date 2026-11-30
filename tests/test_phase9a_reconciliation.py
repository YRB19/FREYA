"""Phase 9A tests. Run:  python3 tests/test_phase9a_reconciliation.py
(also pytest-compatible). Uses ONLY temporary databases/recovery dirs; never the
production DB or recovery store. Schema mirrors the observed production tables."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from freya.health_report import Finding, HealthReport, ComponentStatus, component_status, overall_status, redact  # noqa: E402
from freya.reconciliation import Phase9AReconciliation  # noqa: E402
from freya.readonly_db import ReadOnlyStateView  # noqa: E402

NOW = 2_000_000_000.0
SCHEMA = """
CREATE TABLE transactions(transaction_id TEXT PRIMARY KEY, plan_id TEXT, proposal_fingerprint TEXT, entity TEXT,
  canonical_path TEXT, action TEXT, mode TEXT, state TEXT, enforcer_state TEXT, pre_hash TEXT, post_hash TEXT,
  error TEXT, created_at REAL, updated_at REAL);
CREATE TABLE transaction_events(id INTEGER PRIMARY KEY AUTOINCREMENT, transaction_id TEXT, event TEXT, result TEXT,
  detail_json TEXT, created_at REAL);
CREATE TABLE path_locks(canonical_path TEXT PRIMARY KEY, transaction_id TEXT, locked_at REAL);
"""
D9, B6, R9 = "tx-d9d44f355acd4b87", "tx-b6c1f10f30f34726", "tx-9890a2b96e4f47a3"
P_CRASH, P_TEST, P_ROLL = ("Notion/_ENFORCER_CRASH_BEFORE_WRITE.md", "Notion/_ENFORCER_TEST.md",
                           "Notion/_ENFORCER_ROLLBACK_TEST.md")
GOOD_EVENTS = {
    "COMMITTED": ["EXECUTION_STARTED", "PATH_VALIDATED", "APPLYING", "COMMITTED"],
    "ROLLED_BACK": ["EXECUTION_STARTED", "APPLYING", "ROLLED_BACK"],
    "NOT_APPLICABLE": ["EXECUTION_STARTED", "NOT_APPLICABLE"],
    "DRY_RUN_VALIDATED": ["EXECUTION_STARTED", "DRY_RUN_VALIDATED"],
}
GOOD_ES = {"COMMITTED": "COMPLETE", "ROLLED_BACK": "RESTORE_VALIDATED",
           "NOT_APPLICABLE": None, "DRY_RUN_VALIDATED": "RECOVERY_VERIFIED"}


class Env:
    def __init__(self):
        self._td = tempfile.TemporaryDirectory()
        self.dir = Path(self._td.name)
        self.db = self.dir / "state.sqlite3"
        self.rec = self.dir / "recovery"
        self.rec.mkdir()
        c = sqlite3.connect(self.db)
        c.executescript(SCHEMA)
        c.commit()
        c.close()

    def close(self):
        self._td.cleanup()

    def sql(self, q, args=()):
        c = sqlite3.connect(self.db)
        c.execute(q, args)
        c.commit()
        c.close()

    def tx(self, tid, state="COMMITTED", es="auto", path="Notion/A.md", pre=None, post="p" * 64,
           action="UPDATE", events="auto"):
        es = GOOD_ES.get(state) if es == "auto" else es
        post = post if state == "COMMITTED" else None
        self.sql("INSERT INTO transactions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (tid, "plan", "fp-" + tid, "ent", path, action, "APPLY", state, es, pre, post, None, 1.0, 2.0))
        names = GOOD_EVENTS.get(state, ["EXECUTION_STARTED"]) if events == "auto" else events
        for n in names:
            res = "read-back verified" if n == "COMMITTED" else "ok"
            self.sql("INSERT INTO transaction_events(transaction_id,event,result,detail_json,created_at) VALUES(?,?,?,?,?)",
                     (tid, n, res, "{}", 1.0))

    def event(self, tid, name, result="ok"):
        self.sql("INSERT INTO transaction_events(transaction_id,event,result,detail_json,created_at) VALUES(?,?,?,?,?)",
                 (tid, name, result, "{}", 1.0))

    def lock(self, path, tid, at=NOW - 10):
        self.sql("INSERT INTO path_locks VALUES(?,?,?)", (path, tid, at))

    def artifact(self, tid, target="Notion/A.md", pre_existing=False, pre_hash=None, prestate_bytes=None,
                 status="COMPLETE", manifest=None, raw=None, history_last=None):
        d = self.rec / tid
        d.mkdir()
        if raw is not None:
            (d / "manifest.json").write_text(raw)
            return d
        m = {"transaction_id": tid, "timestamp_created": "t", "status": status, "target_path": target,
             "pre_existing": pre_existing, "pre_content_hash": pre_hash, "pre_content_file": None,
             "state_history": [{"state": history_last or "COMPLETE", "timestamp": "t", "note": ""}]}
        if prestate_bytes is not None:
            f = d / "prestate.txt"
            f.write_bytes(prestate_bytes)
            m["pre_content_file"] = str(f)
        if manifest:
            m.update(manifest)
        (d / "manifest.json").write_text(json.dumps(m))
        return d

    def run(self, **kw):
        return Phase9AReconciliation(ReadOnlyStateView(self.db), self.rec, **kw).reconcile(now=NOW)


def cats(report, comp=None, include_residue=True):
    return sorted(f.category for f in report.findings
                  if (comp is None or f.component == comp) and (include_residue or not f.known_residue))


def with_env(fn):
    def wrapper():
        e = Env()
        try:
            fn(e)
        finally:
            e.close()
    wrapper.__name__ = fn.__name__
    return wrapper


def healthy_env(e):
    e.tx("tx-1", "COMMITTED", pre="a" * 64)
    e.artifact("tx-1", pre_existing=True, pre_hash="a" * 64, prestate_bytes=b"x")
    e.sql("UPDATE transactions SET pre_hash=? WHERE transaction_id='tx-1'", (hashlib.sha256(b"x").hexdigest(),))
    # fix manifest hash to match the real prestate bytes
    m = json.loads((e.rec / "tx-1" / "manifest.json").read_text())
    m["pre_content_hash"] = hashlib.sha256(b"x").hexdigest()
    (e.rec / "tx-1" / "manifest.json").write_text(json.dumps(m))
    e.tx("tx-2", "NOT_APPLICABLE")
    e.tx("tx-3", "DRY_RUN_VALIDATED")
    e.artifact("tx-3", pre_existing=False, status="RECOVERY_VERIFIED", history_last="RECOVERY_VERIFIED")
    e.tx("tx-4", "ROLLED_BACK")
    e.artifact("tx-4", status="RESTORE_VALIDATED", history_last="RESTORE_VALIDATED")


# ----------------------------------------------------------------- transactions
@with_env
def test_healthy_set(e):
    healthy_env(e)
    r = e.run()
    assert r.overall_status == "HEALTHY", (r.overall_status, [f.category for f in r.findings])
    assert not [f for f in r.findings if not f.known_residue and f.severity != "INFO"]
    assert r.components["sqlite"].evidence["transactions"] == 4  # real rows were read, not an empty pass


@with_env
def test_incomplete_transaction(e):
    e.tx("tx-x", "EXECUTING", es="APPLYING", events=["EXECUTION_STARTED", "APPLYING"])
    e.artifact("tx-x")
    r = e.run()
    assert "TX_UNRECOGNIZED_OR_INFLIGHT_STATE" in cats(r, "transactions")
    assert r.overall_status == "DEGRADED"
    f = [f for f in r.findings if f.category == "TX_UNRECOGNIZED_OR_INFLIGHT_STATE"][0]
    assert f.escalation_required and not f.repair_permitted


@with_env
def test_ambiguous_transaction(e):
    e.tx("tx-a", "RECOVERY_REQUIRED", es="APPLYING", events=["EXECUTION_STARTED", "APPLYING"])
    e.event("tx-a", "RESTART_RECOVERY", "AMBIGUOUS: write may have occurred")
    e.artifact("tx-a", status="APPLYING", history_last="APPLYING")
    r = e.run()
    assert cats(r, "transactions") == ["TX_AMBIGUOUS_OUTCOME"]
    assert r.overall_status != "HEALTHY"


@with_env
def test_recovery_required_not_ambiguous(e):
    e.tx("tx-r", "RECOVERY_REQUIRED", es="APPLYING", events=["EXECUTION_STARTED"])
    e.artifact("tx-r", status="APPLYING", history_last="APPLYING")
    assert cats(e.run(), "transactions") == ["TX_RECOVERY_REQUIRED"]


@with_env
def test_enforcer_state_mismatch(e):
    e.tx("tx-m", "COMMITTED", es="APPLIED")
    e.artifact("tx-m", history_last="APPLIED")
    r = e.run()
    assert "TX_ENFORCER_STATE_MISMATCH" in cats(r, "transactions")
    assert r.components["transactions"].status == "DEGRADED"


@with_env
def test_invalid_lifecycle(e):
    e.tx("tx-l1", "COMMITTED", events=["EXECUTION_STARTED", "APPLYING"])  # no COMMITTED event
    e.tx("tx-l2", "ROLLED_BACK", events=["ROLLED_BACK", "APPLYING"])       # in-flight last event
    e.tx("tx-l3", "NOT_APPLICABLE", events=["NOT_APPLICABLE"])             # no start event
    for t in ("tx-l1", "tx-l2", "tx-l3"):
        e.artifact(t) if t != "tx-l3" else None
    c = cats(e.run(), "transactions")
    assert "TX_COMMITTED_WITHOUT_READBACK_EVENT" in c and "TX_LIFECYCLE_MISSING_TERMINAL_EVENT" in c
    assert "TX_TERMINAL_WITH_INFLIGHT_LAST_EVENT" in c and "TX_LIFECYCLE_NO_START_EVENT" in c


@with_env
def test_committed_without_post_hash(e):
    e.tx("tx-p", "COMMITTED", post=None)
    e.sql("UPDATE transactions SET post_hash=NULL WHERE transaction_id='tx-p'")
    e.artifact("tx-p")
    assert "TX_COMMITTED_WITHOUT_POST_HASH" in cats(e.run(), "transactions")


@with_env
def test_orphan_events(e):
    e.event("tx-ghost", "EXECUTION_STARTED")
    assert "EVENTS_WITHOUT_TRANSACTION" in cats(e.run(), "transactions")


# ------------------------------------------------------------------------ locks
@with_env
def test_orphaned_lock(e):
    e.lock("Notion/Z.md", "tx-missing")
    r = e.run()
    assert cats(r, "path_locks") == ["LOCK_ORPHANED"] and r.components["path_locks"].status == "DEGRADED"


@with_env
def test_terminal_tx_retaining_lock(e):
    e.tx("tx-t", "COMMITTED", path="Notion/T.md")
    e.artifact("tx-t", target="Notion/T.md")
    e.lock("Notion/T.md", "tx-t")
    assert "LOCK_ON_TERMINAL_TX" in cats(e.run(), "path_locks")


def _residue_setup(e):
    e.tx(D9, "RECOVERY_REQUIRED", es="APPLYING", path=P_CRASH, events=["EXECUTION_STARTED"])
    e.artifact(D9, target=P_CRASH, status="APPLYING", history_last="APPLYING")
    e.lock(P_CRASH, D9)


@with_env
def test_known_historical_residue_lock(e):
    _residue_setup(e)
    r = e.run()
    fs = [f for f in r.findings if f.component in ("path_locks", "transactions")]
    assert len(fs) == 2 and all(f.known_residue and f.severity == "INFO" for f in fs), [f.to_dict() for f in fs]
    assert all(not f.repair_permitted and not f.escalation_required for f in fs)
    assert all(f.evidence["classification"] == "KNOWN_HISTORICAL_RESIDUE" for f in fs)
    assert r.overall_status == "HEALTHY"  # residue never degrades status


@with_env
def test_registry_is_exact_not_a_blanket(e):
    # same path, DIFFERENT tx id -> must still be reported
    e.tx("tx-new", "RECOVERY_REQUIRED", es="APPLYING", path=P_CRASH, events=["EXECUTION_STARTED"])
    e.artifact("tx-new", target=P_CRASH, status="APPLYING", history_last="APPLYING")
    e.lock(P_CRASH, "tx-new")
    r = e.run()
    assert not any(f.known_residue for f in r.findings) and r.overall_status == "DEGRADED"


@with_env
def test_registry_requires_matching_path_and_category(e):
    # registered tx id but a DIFFERENT path -> reported; and non-registered category on the registered tx -> reported
    e.tx(D9, "RECOVERY_REQUIRED", es="APPLYING", path="Notion/Other.md", events=["EXECUTION_STARTED"])
    e.artifact(D9, target="Notion/Other.md", status="APPLYING", history_last="APPLYING")
    assert not any(f.known_residue for f in e.run().findings)
    e2 = Env()
    try:
        e2.tx(R9, "ROLLED_BACK", es="APPLIED", path=P_ROLL)  # registered mismatch (suppressed)
        e2.artifact(R9, target=P_ROLL, history_last="APPLIED", status="RESTORE_VALIDATED")
        e2.sql("UPDATE transaction_events SET event='APPLYING' WHERE transaction_id=? AND event='ROLLED_BACK'", (R9,))
        r = e2.run()
        by = {f.category: f for f in r.findings}
        assert by["TX_ENFORCER_STATE_MISMATCH"].known_residue
        assert not by["TX_LIFECYCLE_MISSING_TERMINAL_EVENT"].known_residue  # other category NOT suppressed
    finally:
        e2.close()


@with_env
def test_lock_path_mismatch_and_conflict_and_stale(e):
    e.tx("tx-f", "EXECUTING", es="APPLYING", path="Notion/F.md", events=["EXECUTION_STARTED"])
    e.tx("tx-g", "EXECUTING", es="APPLYING", path="Notion/F.md", events=["EXECUTION_STARTED"])
    e.artifact("tx-f")
    e.artifact("tx-g")
    e.lock("Notion/F.md", "tx-f", at=NOW - 7 * 3600)
    e.lock("Notion/Y.md", "tx-g")  # path differs from tx-g's own path
    c = cats(e.run(), "path_locks")
    assert "LOCK_STALE_INFLIGHT" in c and "LOCK_CONFLICT" in c and "LOCK_PATH_MISMATCH" in c


@with_env
def test_fresh_inflight_lock_is_info(e):
    e.tx("tx-f", "EXECUTING", es="APPLYING", path="Notion/F.md", events=["EXECUTION_STARTED"])
    e.artifact("tx-f")
    e.lock("Notion/F.md", "tx-f", at=NOW - 5)
    f = [f for f in e.run().findings if f.component == "path_locks"][0]
    assert f.category == "LOCK_ACTIVE" and f.severity == "INFO"


# --------------------------------------------------------------------- recovery
@with_env
def test_valid_recovery_artifact(e):
    healthy_env(e)
    assert cats(e.run(), "recovery") == []  # referenced artifacts, all consistent


@with_env
def test_missing_recovery_artifact(e):
    e.tx("tx-1", "COMMITTED")
    r = e.run()
    f = [f for f in r.findings if f.category == "RECOVERY_ARTIFACT_MISSING"]
    assert len(f) == 1 and f[0].severity == "ERROR"
    e.tx("tx-2", "NOT_APPLICABLE")  # enforcer never ran -> no artifact expected
    assert len([f for f in e.run().findings if f.category == "RECOVERY_ARTIFACT_MISSING"]) == 1


@with_env
def test_malformed_recovery_artifact(e):
    e.tx("tx-1", "COMMITTED")
    e.artifact("tx-1", raw="{not json")
    e.tx("tx-2", "COMMITTED")
    (e.rec / "tx-2").mkdir()  # directory without manifest
    e.tx("tx-3", "COMMITTED")
    e.artifact("tx-3", raw="[1,2]")
    f = [f for f in e.run().findings if f.category == "RECOVERY_MALFORMED_ARTIFACT"]
    assert len(f) == 3 and all(x.severity == "ERROR" for x in f)


@with_env
def test_recovery_hash_mismatch(e):
    e.tx("tx-1", "COMMITTED", pre="a" * 64)
    e.artifact("tx-1", pre_existing=True, pre_hash="b" * 64)
    assert "RECOVERY_PRE_HASH_MISMATCH" in cats(e.run(), "recovery")


@with_env
def test_null_pre_hash_is_not_corruption(e):
    e.tx("tx-1", "COMMITTED", pre="a" * 64, action="CREATE")
    e.artifact("tx-1", pre_existing=False, pre_hash=None)  # optional hash null, no pre-existing file
    assert cats(e.run(), "recovery") == []
    e.tx("tx-2", "COMMITTED")
    e.artifact("tx-2", pre_existing=True, pre_hash=None)  # pre-existing target but null hash -> warn only
    r = e.run()
    f = [f for f in r.findings if f.category == "RECOVERY_PRE_STATE_MISSING"]
    assert len(f) == 1 and f[0].severity == "WARNING"


@with_env
def test_prestate_file_checks(e):
    h = hashlib.sha256(b"real").hexdigest()
    e.tx("tx-ok", "COMMITTED", pre=h)
    e.artifact("tx-ok", pre_existing=True, pre_hash=h, prestate_bytes=b"real")
    e.tx("tx-bad", "COMMITTED", pre=h)
    e.artifact("tx-bad", pre_existing=True, pre_hash=h, prestate_bytes=b"tampered")
    e.tx("tx-gone", "COMMITTED", pre=h)
    d = e.artifact("tx-gone", pre_existing=True, pre_hash=h, prestate_bytes=b"real")
    (d / "prestate.txt").unlink()
    r = e.run()
    by = {f.transaction_id: f.category for f in r.findings if f.category.startswith("RECOVERY_PRESTATE")}
    assert by == {"tx-bad": "RECOVERY_PRESTATE_FILE_HASH_MISMATCH", "tx-gone": "RECOVERY_PRESTATE_FILE_MISSING"}, by


@with_env
def test_prestate_relocated_recovery_dir(e):
    # manifest holds an absolute path that no longer exists (store moved): fall back to the artifact dir
    h = hashlib.sha256(b"real").hexdigest()
    e.tx("tx-1", "COMMITTED", pre=h)
    d = e.artifact("tx-1", pre_existing=True, pre_hash=h, prestate_bytes=b"real")
    m = json.loads((d / "manifest.json").read_text())
    m["pre_content_file"] = "/nonexistent/elsewhere/prestate.txt"
    (d / "manifest.json").write_text(json.dumps(m))
    assert cats(e.run(), "recovery") == []


@with_env
def test_manifest_db_disagreements(e):
    e.tx("tx-1", "COMMITTED", path="Notion/A.md")
    e.artifact("tx-1", target="Notion/OTHER.md", manifest={"transaction_id": "tx-zzz"})
    e.tx("tx-2", "COMMITTED")
    e.artifact("tx-2", status="APPLYING")
    e.tx("tx-3", "COMMITTED")
    e.artifact("tx-3", history_last="APPLIED")
    c = cats(e.run(), "recovery")
    for want in ("RECOVERY_ID_MISMATCH", "RECOVERY_TARGET_MISMATCH", "RECOVERY_STATE_INCONSISTENT",
                 "RECOVERY_ENFORCER_STATE_DIVERGENCE"):
        assert want in c, (want, c)


@with_env
def test_preexisting_target_requires_prestate_file(e):
    h = hashlib.sha256(b"original").hexdigest()
    e.tx("tx-no-backup", pre=h)
    e.artifact("tx-no-backup", pre_existing=True, pre_hash=h)
    r = e.run()
    assert cats(r, "recovery") == ["RECOVERY_PRESTATE_FILE_MISSING"]
    assert r.components["recovery"].status == "DEGRADED"


@with_env
def test_prestate_relative_path_and_external_file(e):
    data = b"original"
    h = hashlib.sha256(data).hexdigest()
    external = e.dir / "external.txt"
    external.write_bytes(data)
    for tid, name in (("tx-relative", "prestate.txt"),
                      ("tx-external", str(external)),
                      ("tx-traversal", "../../external.txt"),
                      ("tx-symlink", "prestate.txt")):
        e.tx(tid, pre=h)
        d = e.artifact(tid, pre_existing=True, pre_hash=h,
                       manifest={"pre_content_file": name})
        if tid == "tx-relative":
            (d / "prestate.txt").write_bytes(data)
        elif tid == "tx-symlink":
            (d / "prestate.txt").symlink_to(external)
    missing = [f.transaction_id for f in e.run().findings
               if f.category == "RECOVERY_PRESTATE_FILE_MISSING"]
    assert sorted(missing) == ["tx-external", "tx-symlink", "tx-traversal"]


@with_env
def test_invalid_manifest_field_does_not_hide_other_findings(e):
    e.tx("tx-malformed")
    e.artifact("tx-malformed", manifest={"pre_content_file": ["invalid"]})
    e.tx("tx-missing-target")
    e.artifact("tx-missing-target", manifest={"target_path": None})
    r = e.run()
    assert cats(r, "recovery") == ["RECOVERY_MALFORMED_ARTIFACT", "RECOVERY_TARGET_MISSING"]
    assert r.components["recovery"].status == "DEGRADED"


@with_env
def test_readonly_uri_preserves_literal_special_characters(e):
    # A literal %23 must not be interpreted as a URI-encoded #.
    moved = e.dir / "state %23 ?# café.sqlite3"
    e.db.rename(moved)
    view = ReadOnlyStateView(moved)
    with view._conn_ro() as conn:
        assert conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 0
        try:
            conn.execute("CREATE TABLE forbidden(value)")
        except sqlite3.OperationalError:
            pass
        else:
            raise AssertionError("read-only URI allowed a write")


@with_env
def test_unreferenced_artifacts_aggregated(e):
    healthy_env(e)
    for i in range(40):
        e.artifact(f"tx-test{i:03d}")
    (e.rec / "stray.txt").write_text("x")
    r = e.run()
    f = [f for f in r.findings if f.category == "RECOVERY_UNREFERENCED_ARTIFACTS"]
    assert len(f) == 1 and f[0].evidence["count"] == 40 and len(f[0].evidence["sample"]) == 5
    assert f[0].severity == "INFO" and r.components["recovery"].status == "HEALTHY"
    assert any(x.category == "RECOVERY_UNEXPECTED_ENTRY" for x in r.findings)
    assert len(r.components["recovery"].findings) == 2  # no per-artifact flood


@with_env
def test_recovery_store_missing_is_blocked(e):
    healthy_env(e)
    import shutil
    shutil.rmtree(e.rec)
    r = e.run()
    assert r.components["recovery"].status == "BLOCKED" and r.overall_status == "BLOCKED"
    assert r.blocking_issues


# ----------------------------------------------------- read-only / safety / model
@with_env
def test_readonly_connection_rejects_writes(e):
    v = ReadOnlyStateView(e.db)
    for stmt in ("INSERT INTO path_locks VALUES('p','t',1)", "UPDATE transactions SET state='X'",
                 "DELETE FROM transactions", "CREATE TABLE zz(a)"):
        with v._conn_ro() as c:
            try:
                c.execute(stmt)
                raise AssertionError("write succeeded: " + stmt)
            except sqlite3.OperationalError as ex:
                assert "readonly" in str(ex).lower(), str(ex)
    # control: the same write works on an ordinary connection, so the helper is what blocks it
    e.sql("INSERT INTO path_locks VALUES('p','t',1)")


@with_env
def test_helper_connection_is_mode_ro_independent_of_query_only(e):
    # Turn the second guard (query_only) OFF inside the helper's own connection: the URI mode=ro
    # flag alone must still make SQLite refuse the write. Kills a "mode=rw + pragma only" regression.
    with ReadOnlyStateView(e.db)._conn_ro() as c:
        assert c.execute("PRAGMA query_only").fetchone()[0] == 1
        c.execute("PRAGMA query_only=OFF")
        try:
            c.execute("INSERT INTO path_locks VALUES('p','t',1)")
            raise AssertionError("helper connection is not mode=ro")
        except sqlite3.OperationalError as ex:
            assert "readonly" in str(ex).lower(), str(ex)
    assert sqlite3.connect(e.db).execute("SELECT count(*) FROM path_locks").fetchone()[0] == 0


@with_env
def test_readonly_blocks_even_without_query_only_pragma(e):
    # mode=ro alone (the URI flag) must refuse writes
    c = sqlite3.connect("file:" + str(e.db) + "?mode=ro", uri=True)
    try:
        c.execute("INSERT INTO path_locks VALUES('p','t',1)")
        raise AssertionError("mode=ro did not block the write")
    except sqlite3.OperationalError as ex:
        assert "readonly" in str(ex).lower()
    finally:
        c.close()


@with_env
def test_missing_db_not_created_and_reported_accurately(e):
    ghost = e.dir / "nope.sqlite3"
    try:
        with ReadOnlyStateView(ghost)._conn_ro() as c:
            c.execute("SELECT 1 FROM transactions")
        raise AssertionError("expected OperationalError")
    except sqlite3.OperationalError:
        pass
    assert not ghost.exists()
    r = Phase9AReconciliation(ghost, e.rec).reconcile(now=NOW)
    assert r.overall_status == "UNKNOWN" and not ghost.exists()
    assert "OperationalError" in r.components["sqlite"].error
    assert all(r.components[n].status == "UNKNOWN" for n in ("transactions", "path_locks", "recovery"))


@with_env
def test_store_without_helper_is_reported_not_swallowed(e):
    class Broken:  # no _conn_ro -> the original defect
        pass
    r = Phase9AReconciliation(Broken(), e.rec).reconcile(now=NOW)
    assert r.overall_status == "UNKNOWN", r.overall_status
    assert "AttributeError" in r.components["sqlite"].error and "_conn_ro" in r.components["sqlite"].error
    ok = e.run()  # control: with the real helper the same environment is not UNKNOWN
    assert ok.overall_status != "UNKNOWN"


@with_env
def test_component_failure_is_unknown_with_real_error(e):
    e.sql("DROP TABLE path_locks")
    r = e.run()
    assert r.components["sqlite"].status == "UNKNOWN" and "no such table" in r.components["sqlite"].error


@with_env
def test_reconcile_does_not_mutate(e):
    healthy_env(e)

    def snap():
        h = hashlib.sha256(e.db.read_bytes()).hexdigest()
        tree = sorted((str(p.relative_to(e.rec)), hashlib.sha256(p.read_bytes()).hexdigest())
                      for p in e.rec.rglob("*") if p.is_file())
        return h, tree, sorted(os.listdir(e.dir))
    before = snap()
    e.run(); e.run()
    assert snap() == before


def test_no_writer_imports():
    code = ("import sys; import freya.reconciliation, freya.readonly_db, freya.health_report, freya.known_residue;"
            "bad=[m for m in sys.modules if m in ('freya.canonical_executor','freya.mcp_adapter','freya.state_store','enforcer')];"
            "print(bad); sys.exit(1 if bad else 0)")
    r = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_no_writer_imports_static():
    import ast
    for mod in ("reconciliation", "readonly_db", "health_report", "known_residue"):
        tree = ast.parse((ROOT / "freya" / f"{mod}.py").read_text())
        names = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                names |= {a.name for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                names.add((n.module or "") if n.level == 0 else "." * n.level + (n.module or ""))
        bad = [x for x in names if any(k in x for k in ("canonical_executor", "mcp_adapter", "state_store", "enforcer"))]
        assert not bad, (mod, bad)


@with_env
def test_deterministic_ids_and_ordering(e):
    healthy_env(e)
    e.tx("tx-m", "COMMITTED", es="APPLIED")
    e.artifact("tx-m", history_last="APPLIED")
    e.lock("Notion/Z.md", "tx-missing")
    a, b = e.run().to_dict(include_timestamp=False), e.run().to_dict(include_timestamp=False)
    assert a == b
    ids = [f["finding_id"] for c in a["components"].values() for f in c["findings"]]
    assert len(ids) == len(set(ids)) and all(i.startswith("F9A-") for i in ids)
    # id depends on identity + state, not on process order
    f1 = Finding(component="c", category="X", severity="INFO", summary="s", transaction_id="t", current_state="A")
    f2 = Finding(component="c", category="X", severity="INFO", summary="s", transaction_id="t", current_state="B")
    f3 = Finding(component="c", category="X", severity="INFO", summary="other text", transaction_id="t", current_state="A")
    assert f1.finding_id != f2.finding_id and f1.finding_id == f3.finding_id


def test_status_aggregation():
    mk = lambda sev, residue=False: Finding(component="c", category="X", severity=sev, summary="s", known_residue=residue)
    assert component_status([]) == "HEALTHY"
    assert component_status([mk("INFO")]) == "HEALTHY"
    assert component_status([mk("WARNING")]) == "DEGRADED"
    assert component_status([mk("ERROR")]) == "DEGRADED"
    assert component_status([mk("CRITICAL")]) == "BLOCKED"
    assert component_status([mk("CRITICAL", True), mk("ERROR", True)]) == "HEALTHY"
    assert component_status([], error="boom") == "UNKNOWN"
    assert overall_status(["HEALTHY", "DEGRADED"]) == "DEGRADED"
    assert overall_status(["DEGRADED", "UNKNOWN"]) == "UNKNOWN"
    assert overall_status(["UNKNOWN", "BLOCKED", "HEALTHY"]) == "BLOCKED"
    assert overall_status(["HEALTHY", "HEALTHY"]) == "HEALTHY"
    assert "OK" not in {s.value for s in __import__("freya.health_report", fromlist=["Status"]).Status}


def test_secret_redaction():
    f = Finding(component="c", category="X", severity="INFO",
                summary="auth Bearer abcdefghijklmnop1234 used",
                evidence={"error": "token=SUPERSECRETVALUE failed", "nested": ["password: hunter2hunter2", "sk-abcdefghijklmnopqrstuv"],
                          "hash": "a" * 64})
    blob = json.dumps(f.to_dict())
    for leaked in ("SUPERSECRETVALUE", "hunter2hunter2", "abcdefghijklmnop1234", "sk-abcdefghijklmnopqrstuv"):
        assert leaked not in blob, leaked
    assert "a" * 64 in blob  # hashes are not secrets


@with_env
def test_idempotent_runs(e):
    healthy_env(e)
    _residue_setup(e)
    r1, r2 = e.run(), e.run()
    assert r1.to_json(False) == r2.to_json(False)


def test_schema_fidelity_with_real_store():
    try:
        from freya.state_store import FreyaStateStore
    except Exception as ex:  # not importable in this checkout -> explicitly skipped
        print("    (skipped: FreyaStateStore not importable: %s)" % type(ex).__name__)
        return
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "real.sqlite3"
        FreyaStateStore(str(p)).close() if hasattr(FreyaStateStore, "close") else FreyaStateStore(str(p))
        c = sqlite3.connect(p)
        have = {r[0] for r in c.execute("select name from sqlite_master where type='table'")}
        c.close()
        assert {"transactions", "transaction_events", "path_locks"} <= have
        r = Phase9AReconciliation(ReadOnlyStateView(p), Path(td) / "rec").reconcile(now=NOW)
        assert r.components["sqlite"].status == "HEALTHY", r.to_json(False)
        assert r.components["transactions"].status == "HEALTHY" and r.components["path_locks"].status == "HEALTHY"


def main() -> int:
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    passed = failed = 0
    for n, f in tests:
        try:
            f()
            print("PASS:", n)
            passed += 1
        except Exception:
            print("FAIL:", n)
            traceback.print_exc()
            failed += 1
    print(f"\n{passed} passed, {failed} failed ({len(tests)} executed)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
