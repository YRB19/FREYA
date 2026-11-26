"""Read-only planning hook; MCP outages leave proposals awaiting review."""
import logging
import time

from .mcp_adapter import McpUnavailable, ObsidianMCPAdapter

log = logging.getLogger("freya.canonical_reader")


class CanonicalReader:
    def __init__(self, vault_root: str, adapter=None):
        self._adapter = adapter if adapter is not None else ObsidianMCPAdapter(
            vault_root=vault_root, timeout=3.0,
        )
        self._retry_at = 0.0

    def __call__(self, path: str):
        if time.monotonic() < self._retry_at:
            return None
        try:
            content = self._adapter.read(path)
        except (McpUnavailable, ValueError, OSError):
            # Do not persist server error bodies, credentials, or a fake
            # empty snapshot. None makes the planner explicitly escalate.
            log.warning("canonical read unavailable for %s; proposal requires review", path)
            self._retry_at = time.monotonic() + 30.0
            return None
        return content if isinstance(content, str) else None
