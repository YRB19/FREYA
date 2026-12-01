"""
FREYA — Filesystem Watcher (Layer 1)

Event-driven (watchdog/FSEvents on macOS) rather than polling, per spec.
Debounces rapid-fire events (editors write in bursts), computes content
hashes, and hands off to the state store for the idempotency check —
then calls `on_ready(path, record)` only for files that actually need
processing (new content, not already VERIFIED/IGNORED).

Also runs a slower periodic reconciliation pass (Layer 12 seed) to catch
anything the fs-event stream missed (the spec is explicit: never rely on
events alone).
"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from watchdog.events import FileSystemEventHandler, FileSystemEvent
from watchdog.observers import Observer

from .classifier import is_protected_path, is_historical_path
from .state_store import FreyaStateStore, hash_file
from .projects import confined_path, ProjectError

log = logging.getLogger("freya.watcher")

DEBOUNCE_SECONDS = 1.5
MAX_PENDING_PATHS = 1024


def _vault_relative(root: Path, path: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


class _DebouncedHandler(FileSystemEventHandler):
    """One worker and a bounded map; overflow is repaired by reconciliation."""

    def __init__(self, root: Path, on_settled: Callable[[Path], None], *,
                 max_pending=MAX_PENDING_PATHS, debounce_seconds=DEBOUNCE_SECONDS):
        if type(max_pending) is not int or not 1 <= max_pending <= 10000:
            raise ValueError("max_pending must be 1..10000")
        if (type(debounce_seconds) not in (int, float) or
                not 0 <= debounce_seconds <= 60):
            raise ValueError("debounce_seconds must be 0..60")
        self.root = root
        self.on_settled = on_settled
        self.max_pending = max_pending
        self.debounce_seconds = debounce_seconds
        self._pending: dict[str, float] = {}
        self._condition = threading.Condition()
        self._worker = None
        self._closed = False
        self._generation = 0
        self._needs_reconcile = False
        self._counts = dict(scheduled=0, coalesced=0, overflow=0, high_water=0,
                            callbacks=0, callback_failures=0, shutdown_discarded=0)

    def start(self):
        with self._condition:
            if self._closed:
                raise RuntimeError("stopped debounce handler cannot be restarted")
            if self._worker is None:
                self._worker = threading.Thread(target=self._run, name="freya-debounce", daemon=True)
                self._worker.start()

    def stop(self, timeout=5):
        with self._condition:
            self._closed = True
            if self._pending:
                self._counts["shutdown_discarded"] += len(self._pending)
                self._needs_reconcile = True
                self._generation += 1
            self._pending.clear()
            self._condition.notify_all()
            worker = self._worker
        if worker is not None:
            worker.join(timeout=timeout)
        return worker is None or not worker.is_alive()

    def metrics(self):
        with self._condition:
            return {**self._counts, "pending": len(self._pending), "capacity": self.max_pending,
                    "needs_reconcile": self._needs_reconcile,
                    "worker_alive": self._worker is not None and self._worker.is_alive(),
                    "generation": self._generation}

    def reconciled(self, generation):
        with self._condition:
            # An overflow/failure during the scan still needs a later pass.
            if self._generation == generation:
                self._needs_reconcile = False

    def _schedule(self, path: str) -> None:
        with self._condition:
            if self._closed:
                return
            self._counts["scheduled"] += 1
            if path in self._pending:
                self._counts["coalesced"] += 1
            elif len(self._pending) >= self.max_pending:
                self._counts["overflow"] += 1
                self._generation += 1
                self._needs_reconcile = True
                return
            self._pending[path] = time.monotonic() + self.debounce_seconds
            self._counts["high_water"] = max(self._counts["high_water"], len(self._pending))
            self._condition.notify()

    def _run(self):
        while True:
            with self._condition:
                while not self._closed:
                    if not self._pending:
                        self._condition.wait()
                        continue
                    path = min(self._pending, key=self._pending.get)
                    remaining = self._pending[path] - time.monotonic()
                    if remaining > 0:
                        self._condition.wait(timeout=remaining)
                        continue
                    del self._pending[path]
                    break
                if self._closed:
                    return
            try:
                self.on_settled(Path(path))
            except Exception:
                log.exception("debounced processing failed; reconciliation required")
                with self._condition:
                    self._counts["callback_failures"] += 1
                    self._generation += 1
                    self._needs_reconcile = True
            finally:
                with self._condition:
                    self._counts["callbacks"] += 1

    def on_created(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._schedule(event.src_path)

    def on_modified(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._schedule(event.src_path)

    def on_moved(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            # treat old path as deleted, new path as settled-created
            self._schedule(event.dest_path)

    def on_deleted(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._schedule(event.src_path)  # handled as "missing" in _settle


class FreyaWatcher:
    """
    Wraps watchdog Observer + debounce + idempotency gate + reconciliation.

    Usage:
        w = FreyaWatcher(root, store, on_ready=my_pipeline_entry)
        w.start()
        ...
        w.reconcile()   # can also be called on a timer/cron
        w.stop()
    """

    def __init__(
        self,
        root: str | Path,
        store: FreyaStateStore,
        on_ready: Callable[[Path, str, str], None],
        # on_ready(absolute_path, vault_relative_path, event_kind)
        # event_kind in {"changed", "deleted"}
        ignore_check: Optional[Callable[[str], bool]] = None,
        max_pending: int = MAX_PENDING_PATHS,
    ):
        self.root = Path(root).resolve()
        self.store = store
        self.on_ready = on_ready
        self.ignore_check = ignore_check or (lambda rel: False)
        # Live events and reconciliation share one SQLite writer lease.
        self._settle_lock = threading.RLock()
        self._metrics = dict(settle_calls=0, cache_hits=0, pipeline_calls=0,
                             settle_failures=0, settle_total_ms=0.0, settle_max_ms=0.0)
        self._observer = Observer()
        self._handler = _DebouncedHandler(self.root, self._settle, max_pending=max_pending)

    def start(self) -> None:
        self._handler.start()
        try:
            self._observer.schedule(self._handler, str(self.root), recursive=True)
            self._observer.start()
        except Exception:
            self._handler.stop()
            raise
        log.info("FREYA watcher started on %s", self.root)

    def stop(self) -> None:
        self._observer.stop()
        if self._observer.is_alive():
            self._observer.join(timeout=5)
        if not self._handler.stop():
            log.warning("watcher callback still running at shutdown; pending callbacks cancelled")

    def metrics(self):
        with self._settle_lock:
            return {**self._metrics, "queue": self._handler.metrics()}

    # ---- core settle logic (shared by live events + reconciliation) ----

    def _settle(self, abspath: Path) -> None:
        with self._settle_lock:
            started = time.monotonic()
            self._metrics["settle_calls"] += 1
            try:
                self._settle_serial(abspath)
            except Exception:
                self._metrics["settle_failures"] += 1
                raise
            finally:
                elapsed = (time.monotonic() - started) * 1000
                self._metrics["settle_total_ms"] += elapsed
                self._metrics["settle_max_ms"] = max(self._metrics["settle_max_ms"], elapsed)

    def _settle_serial(self, abspath: Path) -> None:
        rel = _vault_relative(self.root, abspath)

        if is_protected_path(rel):
            self.store.audit(rel, None, "skipped_protected", {"reason": ".obsidian is never touched"})
            return

        try:
            confined_path(self.root, rel)
        except ProjectError:
            self.store.audit(rel, None, "skipped_unconfined_source", {})
            return

        if not abspath.exists():
            self.store.mark_unavailable(rel)
            self._metrics["pipeline_calls"] += 1
            self.on_ready(abspath, rel, "deleted")
            return

        if self.ignore_check(rel):
            self.store.touch_seen(rel, "")  # record we saw it, but don't hash big/irrelevant files
            self.store.set_status(rel, "IGNORED")
            return

        try:
            content_hash = hash_file(abspath)
        except OSError as e:
            self.store.audit(rel, None, "hash_failed", {"error": str(e)})
            return

        record, changed = self.store.touch_seen(rel, content_hash)
        if not changed:
            self._metrics["cache_hits"] += 1
            return  # idempotency: identical content already fully processed

        self.store.audit(rel, record.entity, "discovered",
                          {"content_hash": content_hash, "historical_zone": is_historical_path(rel)})
        self._metrics["pipeline_calls"] += 1
        self.on_ready(abspath, rel, "changed")

    # ---- reconciliation (Layer 12 seed) --------------------------------

    def reconcile(self) -> dict:
        """
        Walks the tree once, comparing against known state. Catches:
          - missed fs events
          - files deleted while FREYA was down
          - hash mismatches (content changed while FREYA was down)
        Returns a summary dict for health reporting.
        """
        with self._settle_lock:
            generation = self._handler.metrics()["generation"]
            summary = self._reconcile_serial()
            self._handler.reconciled(generation)
            summary["performance"] = self.metrics()
            return summary

    def _reconcile_serial(self) -> dict:
        seen_on_disk: set[str] = set()
        settled = 0
        for p in self.root.rglob("*"):
            if p.is_dir():
                continue
            rel = _vault_relative(self.root, p)
            if is_protected_path(rel):
                continue
            seen_on_disk.add(rel)

        known = self.store.known_paths()
        missing = known - seen_on_disk
        for rel in missing:
            self.store.mark_unavailable(rel)

        # re-settle anything on disk that isn't VERIFIED/IGNORED with current hash
        for p in self.root.rglob("*"):
            if p.is_dir():
                continue
            self._settle(p)
            settled += 1

        summary = {"on_disk": len(seen_on_disk), "marked_unavailable": len(missing), "rechecked": settled}
        self.store.audit(None, None, "reconciliation_pass", summary)
        return summary
