"""Event bursts, shutdown and cache invalidation preserve work and review state."""
import json
import threading
import time

import pytest

from freya import pipeline
from freya.knowledge_extractor import EXTRACTOR_VERSION
from freya.state_store import FreyaStateStore
from freya.watcher import FreyaWatcher, _DebouncedHandler
from test_conversations import env, confirmed_plan, REL


def eventually(predicate):
    deadline = time.monotonic() + 3
    while not predicate() and time.monotonic() < deadline:
        threading.Event().wait(.005)
    assert predicate()


def test_burst_coalesces_paths_and_bounds_pending_without_spawning_timers(tmp_path):
    handler = _DebouncedHandler(tmp_path, lambda p: pytest.fail("not started"), max_pending=4)
    try:
        for _ in range(100):
            handler._schedule("same.md")
        for i in range(50):
            handler._schedule(f"file-{i}.md")
        metrics = handler.metrics()
        assert metrics["pending"] == metrics["high_water"] == metrics["capacity"] == 4
        assert metrics["coalesced"] == 99 and metrics["overflow"] == 47
        assert metrics["needs_reconcile"] and not metrics["worker_alive"]
    finally:
        assert handler.stop()
    assert handler.metrics()["pending"] == 0 and handler.metrics()["shutdown_discarded"] == 4


def test_single_worker_preserves_new_event_while_callback_is_running(tmp_path):
    entered, release = threading.Event(), threading.Event()
    calls = []
    def callback(path):
        calls.append(path.name)
        if len(calls) == 1:
            entered.set()
            assert release.wait(3)
    handler = _DebouncedHandler(tmp_path, callback, debounce_seconds=0)
    handler._schedule("first.md")
    handler.start()
    try:
        assert entered.wait(3)
        for _ in range(30):
            handler._schedule("first.md")
        handler._schedule("second.md")
        assert calls == ["first.md"]
        release.set()
        eventually(lambda: handler.metrics()["callbacks"] == 3)
        assert calls == ["first.md", "first.md", "second.md"]
        assert handler.metrics()["coalesced"] == 29
    finally:
        release.set()
        assert handler.stop()


def test_callback_failure_is_visible_and_does_not_kill_worker(tmp_path):
    calls = []
    def callback(path):
        calls.append(path.name)
        if path.name == "bad.md":
            raise RuntimeError("synthetic failure")
    handler = _DebouncedHandler(tmp_path, callback, debounce_seconds=0)
    handler._schedule("bad.md"); handler._schedule("good.md")
    handler.start()
    try:
        eventually(lambda: handler.metrics()["callbacks"] == 2)
        assert calls == ["bad.md", "good.md"]
        assert handler.metrics()["callback_failures"] == 1 and handler.metrics()["needs_reconcile"]
        handler.reconciled(handler.metrics()["generation"])
        assert not handler.metrics()["needs_reconcile"]
    finally:
        assert handler.stop()


def test_stop_cancels_pending_callbacks_and_refuses_later_events(tmp_path):
    calls = []
    handler = _DebouncedHandler(tmp_path, calls.append, debounce_seconds=60)
    handler._schedule("pending.md"); handler.start()
    assert handler.stop(timeout=1)
    handler._schedule("late.md")
    assert calls == [] and handler.metrics()["pending"] == 0
    assert handler.metrics()["shutdown_discarded"] == 1 and not handler.metrics()["worker_alive"]
    with pytest.raises(RuntimeError):
        handler.start()


def test_shutdown_reports_inflight_work_and_cancels_remaining_paths(tmp_path):
    entered, release = threading.Event(), threading.Event()
    calls = []
    def callback(path):
        calls.append(path.name)
        entered.set()
        assert release.wait(3)
    handler = _DebouncedHandler(tmp_path, callback, debounce_seconds=0)
    handler._schedule("active.md"); handler.start()
    try:
        assert entered.wait(3)
        handler._schedule("cancelled.md")
        assert handler.stop(timeout=.01) is False
        assert handler.metrics()["shutdown_discarded"] == 1
    finally:
        release.set()
        assert handler.stop(timeout=3)
    assert calls == ["active.md"] and handler.metrics()["callbacks"] == 1


def test_overflow_reconciliation_recovers_every_source_and_then_reuses_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "CANONICAL_READER", None)
    root = (tmp_path / "vault").resolve(); root.mkdir()
    store = FreyaStateStore(tmp_path / "state.sqlite3")
    watcher = FreyaWatcher(root, store, lambda p, r, k: pipeline.handle_file(p, r, k, store), max_pending=2)
    try:
        for i in range(8):
            path = root / "UsageOS" / f"design-{i}.md"
            path.parent.mkdir(exist_ok=True); path.write_text("UsageOS depends on PostgreSQL.\n")
            watcher._handler._schedule(str(path))
        assert watcher.metrics()["queue"]["overflow"] == 6
        result = watcher.reconcile()
        assert result["on_disk"] == 8 and not result["performance"]["queue"]["needs_reconcile"]
        assert result["performance"]["pipeline_calls"] == 8
        assert all(store.get(f"UsageOS/design-{i}.md").extraction_version == EXTRACTOR_VERSION for i in range(8))
        plans = store._conn.execute("SELECT count(*) FROM plans").fetchone()[0]
        watcher.reconcile()
        assert watcher.metrics()["pipeline_calls"] == 8 and watcher.metrics()["cache_hits"] == 8
        assert store._conn.execute("SELECT count(*) FROM plans").fetchone()[0] == plans
    finally:
        watcher.stop(); store._conn.close()


def test_overflow_during_reconciliation_remains_pending_and_failed_scan_cannot_clear_it(tmp_path, monkeypatch):
    root = (tmp_path / "vault").resolve(); root.mkdir()
    store = FreyaStateStore(tmp_path / "state.sqlite3")
    watcher = FreyaWatcher(root, store, lambda *a: None, max_pending=1)
    def overflow():
        watcher._handler._schedule("one.md"); watcher._handler._schedule("two.md")
        return {"synthetic": True}
    try:
        monkeypatch.setattr(watcher, "_reconcile_serial", overflow)
        assert watcher.reconcile()["performance"]["queue"]["needs_reconcile"]
        def fail():
            raise OSError("scan unavailable")
        monkeypatch.setattr(watcher, "_reconcile_serial", fail)
        with pytest.raises(OSError):
            watcher.reconcile()
        assert watcher.metrics()["queue"]["needs_reconcile"]
        monkeypatch.setattr(watcher, "_reconcile_serial", lambda: {})
        assert not watcher.reconcile()["performance"]["queue"]["needs_reconcile"]
    finally:
        watcher.stop(); store._conn.close()


def test_review_cache_keeps_recorded_decisions_plans_and_review_status(env):
    confirmed_plan(env)
    store = env[2]
    tables = ("plans", "proposals", "candidate_decisions", "review_decisions", "review_packets")
    def records():
        return {table: [tuple(row) for row in store._conn.execute(f'SELECT * FROM "{table}"')] for table in tables}
    before = records()
    watcher = FreyaWatcher(env[0], store, lambda *a: pytest.fail("unchanged source entered pipeline"))
    try:
        for _ in range(4):
            watcher._settle(env[1])
        assert watcher.metrics()["cache_hits"] == 4 and records() == before
        assert store.get(REL).status == "NEEDS_REVIEW"
    finally:
        watcher.stop()


@pytest.mark.parametrize("change", ["content", "extractor", "parser", "registry", "incomplete", "failed"])
def test_changed_content_rules_registry_and_failed_processing_cannot_reuse_review_cache(env, change):
    store = env[2]
    if change == "content":
        env[1].write_text(env[1].read_text().replace("PostgreSQL", "SQLite"))
    elif change == "extractor":
        with store._cursor() as c:
            c.execute("UPDATE files SET extraction_version=? WHERE path=?", (EXTRACTOR_VERSION - 1, REL))
    elif change == "parser":
        knowledge = store.get(REL).extracted_knowledge
        knowledge["conversation_parser_version"] = 0
        with store._cursor() as c:
            c.execute("UPDATE files SET extracted_knowledge=? WHERE path=?", (json.dumps(knowledge), REL))
    elif change == "registry":
        store.set_status(REL, "NEEDS_REVIEW", processing_registry_hash="outdated")
    elif change == "incomplete":
        with store._cursor() as c:
            c.execute("UPDATE files SET extraction_status='PENDING' WHERE path=?", (REL,))
    else:
        store.set_status(REL, "FAILED")
    calls = []
    def callback(p, r, k):
        calls.append(r)
        pipeline.handle_file(p, r, k, store)
    watcher = FreyaWatcher(env[0], store, callback)
    try:
        watcher._settle(env[1])
        assert calls == [REL] and watcher.metrics()["cache_hits"] == 0
        assert store.get(REL).status == "NEEDS_REVIEW"
    finally:
        watcher.stop()


@pytest.mark.parametrize("kwargs", [{"max_pending": 0}, {"max_pending": 10001},
                                    {"max_pending": True}, {"debounce_seconds": float("nan")}])
def test_queue_configuration_is_bounded(tmp_path, kwargs):
    with pytest.raises(ValueError):
        _DebouncedHandler(tmp_path, lambda p: None, **kwargs)
