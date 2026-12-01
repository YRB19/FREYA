import json
import pytest

from freya import config, doctor
from freya.canonical_executor import load_real_enforcer, ExecutorError
from freya.mcp_adapter import ObsidianMCPAdapter


def test_explicit_runtime_paths_and_endpoint(monkeypatch, tmp_path):
    for key, value in {"FREYA_DATA_DIR": str(tmp_path), "FREYA_VAULT_ROOT": str(tmp_path / "vault"),
                       "FREYA_STATE_DB": str(tmp_path / "custom.db"),
                       "FREYA_MCP_URL": "http://127.0.0.1:9999/mcp"}.items():
        monkeypatch.setenv(key, value)
    assert config.data_dir() == tmp_path
    assert config.state_db() == tmp_path / "custom.db"
    assert config.vault_root() == tmp_path / "vault"
    assert ObsidianMCPAdapter(api_key="synthetic").base_url == config.mcp_url()
    assert ObsidianMCPAdapter(base_url="http://localhost/explicit", api_key="synthetic").base_url.endswith("/explicit")


def test_missing_external_enforcer_fails_without_fixture_fallback(monkeypatch, tmp_path):
    monkeypatch.setenv("FREYA_ENFORCER_PATH", str(tmp_path / "missing.py"))
    with pytest.raises(ExecutorError, match="FREYA_ENFORCER_PATH"):
        load_real_enforcer()


def test_doctor_default_never_probes_external(monkeypatch):
    monkeypatch.setattr(ObsidianMCPAdapter, "__init__", lambda *a, **k: pytest.fail("network probe"))
    assert doctor.diagnose()["external_checked"] is False


def test_doctor_external_is_presence_and_initialize_only(monkeypatch, tmp_path):
    sentinel = "private-credential-value"
    monkeypatch.setenv("OBSIDIAN_MCP_TOKEN", sentinel)
    monkeypatch.setenv("FREYA_VAULT_ROOT", str(tmp_path))
    external = tmp_path / "enforcer.py"
    external.write_text("raise RuntimeError('must not import')")
    monkeypatch.setenv("FREYA_ENFORCER_PATH", str(external))
    monkeypatch.setattr(ObsidianMCPAdapter, "ping", lambda self: False)
    result = doctor.diagnose(check_external=True)
    assert result["checks"]["enforcer"]["ok"]
    assert not result["ok"] and not result["checks"]["mcp"]["ok"]
    assert sentinel not in json.dumps(result)
