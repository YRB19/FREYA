"""Read-only MCP planning integration checks (pytest)."""
from freya.canonical_planner import build_plan
from freya.canonical_reader import CanonicalReader
from freya.mcp_adapter import McpUnavailable, ObsidianMCPAdapter


def facts():
    return [{"fact_type": "PURPOSE", "subject": "UsageOS", "predicate": "PURPOSE",
             "object": value, "temporal_status": "OBSERVED_CURRENT",
             "evidence_type": "USER_STATEMENT", "confidence": "HIGH", "source_excerpt": ""}
            for value in ("first capability", "second capability")]


def test_one_snapshot_per_note_per_plan():
    calls = []
    def reader(path):
        calls.append(path)
        return f"# UsageOS\nSnapshot {len(calls)}\n"
    first = build_plan("first", facts(), [], "source.md", canonical_reader=reader)
    assert len(calls) == 1
    assert {p["current_content"] for p in first["proposals"]} == {"# UsageOS\nSnapshot 1\n"}
    second = build_plan("second", facts(), [], "source.md", canonical_reader=reader)
    assert len(calls) == 2
    assert {p["current_content"] for p in second["proposals"]} == {"# UsageOS\nSnapshot 2\n"}


def test_outage_escalates_and_backs_off_without_exposing_error(monkeypatch, caplog):
    now = [100.0]
    monkeypatch.setattr("freya.canonical_reader.time.monotonic", lambda: now[0])
    class Adapter:
        calls = 0
        def read(self, path):
            self.calls += 1
            raise McpUnavailable("password=never-log-this")
    adapter = Adapter()
    reader = CanonicalReader("unused", adapter=adapter)
    for i in range(2):
        plan = build_plan(str(i), facts(), [], "source.md", canonical_reader=reader)
        assert {p["action"] for p in plan["proposals"]} == {"ESCALATE"}
        assert {p["reason"] for p in plan["proposals"]} == {"CANONICAL_STATE_UNVERIFIABLE"}
    assert adapter.calls == 1
    assert "never-log-this" not in caplog.text
    now[0] += 31
    reader("Notion/UsageOS/UsageOS.md")
    assert adapter.calls == 2


def test_missing_note_is_not_an_empty_snapshot():
    class Adapter:
        def read(self, path):
            return None
    plan = build_plan("missing", facts(), [], "source.md", canonical_reader=CanonicalReader("unused", adapter=Adapter()))
    assert {p["action"] for p in plan["proposals"]} == {"ESCALATE"}


def test_adapter_uses_configured_vault_for_credentials(monkeypatch):
    seen = []
    monkeypatch.delenv("OBSIDIAN_MCP_TOKEN", raising=False)
    monkeypatch.setattr("freya.mcp_adapter._resolve_token_from_plugin_config", lambda root: seen.append(root))
    ObsidianMCPAdapter(vault_root="/custom/vault")
    assert seen == ["/custom/vault"]
