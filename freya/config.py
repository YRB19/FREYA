"""Shared local configuration. Credentials are never part of diagnostics."""
import os
from pathlib import Path


def vault_root():
    return Path(os.environ.get("FREYA_VAULT_ROOT", str(Path.home() / "Developer/Developer"))).expanduser()


def data_dir():
    return Path(os.environ.get("FREYA_DATA_DIR", str(Path.home() / ".local/share/knowledge-system/freya"))).expanduser()


def state_db():
    return Path(os.environ.get("FREYA_STATE_DB", str(data_dir() / "freya_state.sqlite3"))).expanduser()


def enforcer_path():
    return Path(os.environ.get("FREYA_ENFORCER_PATH", str(Path.home() / ".local/share/knowledge-system/enforcer/enforcer.py"))).expanduser()


def mcp_url():
    return os.environ.get("FREYA_MCP_URL", "http://127.0.0.1:27200/mcp")
