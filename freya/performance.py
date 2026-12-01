"""Offline workload measurements and explicitly read-only project retrieval probes."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import platform
import sqlite3
import tempfile
import time

from . import pipeline
from .conversations import PARSER_VERSION
from .knowledge_extractor import EXTRACTOR_VERSION
from .project_context import ProjectContext
from .readonly_db import ReadOnlyStateView
from .review import _redact
from .state_store import FreyaStateStore
from .watcher import FreyaWatcher, _DebouncedHandler


BUDGETS_MS = {"cold_settle": 1000, "unchanged_settle": 100,
              "cached_search": 500, "verified_search": 1000}
PROJECTS = ("UsageOS", "ResearchOS", "StudioOS")


def distribution(values):
    """Nearest-rank percentiles; keep individual measurements out of reports."""
    values = sorted(values)
    if not values:
        return {"samples": 0, "p50_ms": None, "p95_ms": None, "max_ms": None}
    return {"samples": len(values), "p50_ms": round(values[math.ceil(len(values) * .5) - 1], 3),
            "p95_ms": round(values[math.ceil(len(values) * .95) - 1], 3),
            "max_ms": round(values[-1], 3)}


def _validate(repeats):
    if type(repeats) is not int or not 1 <= repeats <= 30:
        raise ValueError("repeats must be 1..30")


def _fingerprint(db_path):
    digest = hashlib.sha256()
    with ReadOnlyStateView(db_path)._conn_ro() as conn:
        conn.execute("BEGIN")
        for line in conn.iterdump():
            digest.update(line.encode())
            digest.update(b"\n")
    return digest.hexdigest()


class _Measurements:
    def __init__(self):
        self.times = {}
        self.failures = []
        self.failure_count = 0
        self.attempts = 0

    def call(self, name, fn):
        self.attempts += 1
        start = time.perf_counter()
        try:
            return fn()
        except Exception as exc:
            self.failure_count += 1
            # No source content, server bodies, filenames or exception prose.
            if len(self.failures) < 100:
                self.failures.append({"operation": name, "type": type(exc).__name__})
            return None
        finally:
            self.times.setdefault(name, []).append((time.perf_counter() - start) * 1000)

    def report(self):
        timings = {name: distribution(values) for name, values in self.times.items()}
        exceeded = [name for name, timing in timings.items()
                    if name in BUDGETS_MS and timing["p95_ms"] > BUDGETS_MS[name]]
        return {"timings": timings, "attempts": self.attempts,
                "failure_count": self.failure_count,
                "failure_rate": self.failure_count / self.attempts if self.attempts else 0,
                "failures": self.failures, "budgets_p95_ms": BUDGETS_MS,
                "budgets_exceeded": exceeded}


def _retrieval(db_path, root, projects, query, repeats, measurements):
    context = ProjectContext(db_path, root)
    results = []
    for project in projects:
        row = {"project": project, "cached_matches": None, "verified_matches": None,
               "excluded_sources": None, "timings": {}}
        for verified, label in ((False, "cached_search"), (True, "verified_search")):
            first_sample = len(measurements.times.get(label, []))
            for _ in range(repeats):
                result = measurements.call(label, lambda: context.search(
                    project, query, limit=20, verify_sources=verified))
                if result is not None:
                    row["verified_matches" if verified else "cached_matches"] = result["total"]
                    if verified:
                        row["excluded_sources"] = len(result["excluded_sources"])
            row["timings"][label] = distribution(measurements.times[label][first_sample:])
        results.append(row)
    return results


def _base(mode):
    return {"schema": "freya.performance.v1", "mode": mode,
            "environment": {"python": platform.python_version(), "platform": platform.system()},
            "versions": {"extractor": EXTRACTOR_VERSION, "conversation_parser": PARSER_VERSION},
            "execution_mode": "PLAN_ONLY",
            "model_usage": {"calls": 0, "input_tokens": 0, "output_tokens": 0,
                            "scope": "deterministic ingestion/retrieval only; no reasoning requests"}}


def benchmark_retrieval(db_path, root, projects, *, query, repeats=5):
    """No write-capable store, migrations, MCP, extraction or model construction."""
    _validate(repeats)
    if not 1 <= len(projects) <= 10 or len(set(projects)) != len(projects):
        raise ValueError("choose 1..10 distinct projects")
    # ProjectContext validates names/query/paths. Fingerprints detect concurrent
    # external database writes too; a mismatch is never attributed to this probe.
    before = _fingerprint(db_path)
    measurements = _Measurements()
    results = _retrieval(db_path, root, projects, query, repeats, measurements)
    same = before == _fingerprint(db_path)
    report = {**_base("read_only_retrieval"), **measurements.report(), "projects": results,
              "database_unchanged_during_probe": same,
              "database_observation": "Concurrent writers can change this fingerprint; this command opens only read-only connections."}
    report["checks_passed"] = not measurements.failures
    return _redact(report)


def _workloads(root, documents, messages):
    paths = []
    for project in PROJECTS:
        folder = root / project
        folder.mkdir()
        for i in range(documents):
            path = folder / f"design-{i}.md"
            path.write_text(f"# {project}\n{project} depends on PostgreSQL.\n")
            paths.append(path)
        code = folder / "runtime.py"
        code.write_text("import fastapi\napp = fastapi.FastAPI()\n")
        paths.append(code)
        chat = {"schema": "freya.conversation.v1", "id": project.lower() + "-benchmark",
                "title": "Synthetic project decisions", "messages": [
                    {"id": f"m{i}", "role": "user" if i % 2 else "assistant",
                     "speaker": "Synthetic operator" if i % 2 else "Synthetic assistant",
                     "timestamp": "2026-12-01T00:00:00+00:00", "intent": "decision",
                     "blocks": [{"type": "text", "text": f"Use PostgreSQL for {project} feature {i}."}]}
                    for i in range(messages)]}
        path = folder / "design.freya-chat.json"
        path.write_text(json.dumps(chat))
        paths.append(path)
    return paths


def benchmark_synthetic(*, repeats=5, documents=8, messages=100):
    _validate(repeats)
    if type(documents) is not int or not 1 <= documents <= 50 or type(messages) is not int or not 1 <= messages <= 300:
        raise ValueError("documents must be 1..50 and messages 1..300 per project")
    if any(hook is not None for hook in (pipeline.CANONICAL_READER, pipeline.CANONICAL_LOOKUP,
                                         pipeline.CANONICAL_RELATIONSHIP_LOOKUP)):
        raise ValueError("synthetic benchmarks require a separate process with no canonical hooks")
    measurements = _Measurements()
    with tempfile.TemporaryDirectory(prefix="freya-benchmark-") as tmp:
        root = Path(tmp).resolve() / "vault"
        root.mkdir()
        paths = _workloads(root, documents, messages)
        source_bytes = sum(path.stat().st_size for path in paths)
        db_path = Path(tmp).resolve() / "state.sqlite3"
        store = FreyaStateStore(db_path)
        watcher = FreyaWatcher(root, store, lambda p, rel, kind: pipeline.handle_file(p, rel, kind, store))
        try:
            for path in paths:
                measurements.call("cold_settle", lambda: watcher._settle(path))
            plans_before = store._conn.execute("SELECT count(*) FROM plans").fetchone()[0]
            calls_before = watcher.metrics()["pipeline_calls"]
            for _ in range(repeats):
                for path in paths:
                    measurements.call("unchanged_settle", lambda: watcher._settle(path))
            cache = watcher.metrics()
            checks = {"unchanged_pipeline_skipped": cache["pipeline_calls"] == calls_before,
                      "unchanged_plan_count": store._conn.execute("SELECT count(*) FROM plans").fetchone()[0] == plans_before,
                      "all_sources_extracted": all(store.get(str(p.relative_to(root))).extraction_version == EXTRACTOR_VERSION for p in paths)}
            before_reads = _fingerprint(db_path)
            results = _retrieval(db_path, root, PROJECTS, "PostgreSQL", repeats, measurements)
            checks["retrieval_database_unchanged"] = before_reads == _fingerprint(db_path)
            checks["all_projects_have_evidence"] = all(row["verified_matches"] and row["cached_matches"] for row in results)
            path = paths[0]
            path.write_text(path.read_text() + "UsageOS uses Python.\n")
            measurements.call("changed_settle", lambda: watcher._settle(path))
            checks["changed_content_reprocessed"] = watcher.metrics()["pipeline_calls"] == calls_before + 1
            rel = str(path.relative_to(root))
            with store._cursor() as conn:
                conn.execute("UPDATE files SET extraction_version=? WHERE path=?", (EXTRACTOR_VERSION - 1, rel))
            measurements.call("rule_upgrade_settle", lambda: watcher._settle(path))
            checks["rule_version_reprocessed"] = (watcher.metrics()["pipeline_calls"] == calls_before + 2 and
                                                   store.get(rel).extraction_version == EXTRACTOR_VERSION)
            # Freshness gate must exclude the old cache after an unprocessed edit.
            path.write_text(path.read_text() + "Unprocessed edit.\n")
            fresh = measurements.call("freshness_gate", lambda: ProjectContext(db_path, root).search(
                "UsageOS", "PostgreSQL", verify_sources=True))
            checks["changed_source_excluded"] = fresh is not None and any(
                s["source_file"] == rel and "SOURCE_CHANGED" in s["issues"] for s in fresh["excluded_sources"])
            handler = _DebouncedHandler(root, lambda p: None, max_pending=64)
            try:
                for i in range(640):
                    handler._schedule(str(root / f"burst-{i}.md"))
                queue = handler.metrics()
                checks["queue_bound_visible"] = queue["pending"] == queue["capacity"] == 64 and queue["overflow"] == 576 and queue["needs_reconcile"]
            finally:
                handler.stop()
            report = {**_base("synthetic_three_projects"), **measurements.report(), "projects": results,
                "workload": {"projects": 3, "files": len(paths), "source_bytes": source_bytes,
                             "documents_per_project": documents, "code_files_per_project": 1,
                             "chat_messages_per_project": messages, "unchanged_repeats": repeats},
                "cache_reuse": {"hits": cache["cache_hits"], "attempts": len(paths) * repeats,
                                "ratio": cache["cache_hits"] / (len(paths) * repeats)},
                "queue_probe": queue, "checks": checks,
                "checks_passed": all(checks.values()) and not measurements.failures,
                "canonical_operations": 0}
            return _redact(report)
        finally:
            watcher.stop()
            store._conn.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--documents", type=int, default=8, help="Synthetic documents per project, 1..50")
    parser.add_argument("--messages", type=int, default=100, help="Synthetic chat messages per project, 1..300")
    parser.add_argument("--db-path", type=Path, help="Explicit existing database for read-only retrieval mode")
    parser.add_argument("--vault-root", type=Path)
    parser.add_argument("--project", action="append", help="Repeat for 1..10 projects in read-only mode")
    parser.add_argument("--query", default="PostgreSQL")
    parser.add_argument("--output", type=Path, help="Save aggregate JSON report to this explicit path")
    parser.add_argument("--enforce-budgets", action="store_true", help="Exit unsuccessfully if a p95 budget is exceeded")
    args = parser.parse_args(argv)
    try:
        if any((args.db_path, args.vault_root, args.project)):
            if not all((args.db_path, args.vault_root, args.project)):
                raise ValueError("read-only mode requires --db-path, --vault-root and --project")
            report = benchmark_retrieval(args.db_path, args.vault_root, args.project, query=args.query, repeats=args.repeats)
        else:
            report = benchmark_synthetic(repeats=args.repeats, documents=args.documents, messages=args.messages)
        text = json.dumps(report, indent=2)
        if args.output:
            args.output.write_text(text + "\n")
        print(text)
        return 0 if report["checks_passed"] and not (args.enforce_budgets and report["budgets_exceeded"]) else 2
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, AttributeError, RuntimeError, RecursionError):
        print(json.dumps({"error": "benchmark unavailable; check paths, inputs and supported database schema; details withheld"}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
