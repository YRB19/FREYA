"""Benchmarks exercise real isolated processing; real-state probes stay read-only."""
import json

import pytest

from freya import performance, pipeline
from test_conversations import env
from test_project_context import fingerprint


def no_external_access(monkeypatch):
    def fail(*args, **kwargs):
        pytest.fail("benchmark attempted external or model access")
    monkeypatch.setattr("freya.mcp_adapter.ObsidianMCPAdapter.__init__", fail)
    monkeypatch.setattr("freya.model_client.ProviderHTTPClient.__init__", fail)
    for hook in ("CANONICAL_READER", "CANONICAL_LOOKUP", "CANONICAL_RELATIONSHIP_LOOKUP"):
        monkeypatch.setattr(pipeline, hook, None)


def test_three_project_benchmark_measures_real_cache_invalidation_and_queue_bounds(monkeypatch):
    no_external_access(monkeypatch)
    report = performance.benchmark_synthetic(repeats=2, documents=2, messages=8)
    assert report["checks_passed"] and all(report["checks"].values())
    assert report["workload"]["files"] == 12 and report["workload"]["projects"] == 3
    assert report["cache_reuse"] == {"hits": 24, "attempts": 24, "ratio": 1.0}
    assert report["timings"]["cold_settle"]["samples"] == 12
    assert report["timings"]["unchanged_settle"]["samples"] == 24
    assert report["timings"]["verified_search"]["samples"] == 6
    assert all(row["verified_matches"] > 0 and row["excluded_sources"] == 0 for row in report["projects"])
    assert report["attempts"] == 51 and report["failure_count"] == 0
    assert report["model_usage"]["calls"] == report["canonical_operations"] == 0
    assert report["queue_probe"]["overflow"] == 576


def test_real_state_probe_never_constructs_a_writer_or_changes_sources(env, monkeypatch):
    no_external_access(monkeypatch)
    before = fingerprint(env[2]); content = env[1].read_bytes()
    def fail(*args, **kwargs):
        pytest.fail("read-only benchmark constructed a writer or re-extracted")
    monkeypatch.setattr("freya.state_store.FreyaStateStore.__init__", fail)
    monkeypatch.setattr(pipeline, "handle_file", fail)
    report = performance.benchmark_retrieval(env[2].db_path, env[0], ["UsageOS"], query="PostgreSQL", repeats=2)
    assert report["checks_passed"] and report["database_unchanged_during_probe"]
    assert report["projects"][0]["verified_matches"] == 2
    assert report["attempts"] == 4 and fingerprint(env[2]) == before and env[1].read_bytes() == content
    assert report["mode"] == "read_only_retrieval" and report["model_usage"]["calls"] == 0


def test_read_only_probe_reports_stale_sources_and_unknown_project_failure(env):
    env[1].write_text(env[1].read_text() + " ")
    report = performance.benchmark_retrieval(env[2].db_path, env[0], ["UsageOS"], query="PostgreSQL", repeats=1)
    assert report["projects"][0]["cached_matches"] == 2
    assert report["projects"][0]["verified_matches"] == 0 and report["projects"][0]["excluded_sources"] == 1
    report = performance.benchmark_retrieval(env[2].db_path, env[0], ["Unknown"], query="PostgreSQL", repeats=1)
    assert not report["checks_passed"] and report["failure_rate"] == 1 and report["failure_count"] == 2
    assert "unknown project" not in json.dumps(report)


def test_failure_rate_counts_all_failures_while_error_details_remain_bounded():
    measured = performance._Measurements()
    def fail():
        raise ValueError("private exception prose")
    for _ in range(120):
        assert measured.call("probe", fail) is None
    report = measured.report()
    assert report["failure_count"] == 120 and report["failure_rate"] == 1
    assert len(report["failures"]) == 100 and "private" not in json.dumps(report)


def test_cli_report_output_and_budget_failure_control(tmp_path, monkeypatch, capsys):
    report = {"checks_passed": True, "budgets_exceeded": ["cached_search"]}
    monkeypatch.setattr(performance, "benchmark_synthetic", lambda **k: report)
    out = tmp_path / "report.json"
    assert performance.main(["--output", str(out)]) == 0
    assert json.loads(out.read_text()) == report and json.loads(capsys.readouterr().out) == report
    assert performance.main(["--enforce-budgets"]) == 2


def test_cli_missing_database_and_incomplete_arguments_never_create_state(tmp_path, capsys):
    missing = tmp_path / "missing.sqlite3"
    for args in (["--db-path", str(missing)],
                 ["--db-path", str(missing), "--vault-root", str(tmp_path), "--project", "UsageOS"]):
        assert performance.main(args) == 2
        assert not missing.exists() and "details withheld" in capsys.readouterr().out


@pytest.mark.parametrize("kwargs", [{"repeats": 0}, {"repeats": 31}, {"documents": 51}, {"messages": 301}])
def test_synthetic_workload_is_bounded_before_state_creation(kwargs):
    with pytest.raises(ValueError):
        performance.benchmark_synthetic(**kwargs)


def test_synthetic_workload_refuses_live_canonical_hooks(monkeypatch):
    monkeypatch.setattr(pipeline, "CANONICAL_READER", lambda *a: pytest.fail("live read"))
    with pytest.raises(ValueError, match="separate process"):
        performance.benchmark_synthetic()
