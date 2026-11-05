"""Read-only SQLite access for Phase 9 reconciliation.

This is the ONLY database access path used by Phase 9 reconciliation.

* The connection is opened with SQLite's URI ``mode=ro`` flag, so the engine
  itself refuses writes (this is not a convention, it is enforced by SQLite).
* ``PRAGMA query_only=ON`` is set as a second, independent guard.
* A missing database file is never created: ``mode=ro`` raises
  ``sqlite3.OperationalError`` and that error is propagated unchanged, so a
  genuine connection problem is reported with its real message.
* ``FreyaStateStore`` is deliberately NOT used here: its constructor can run
  DDL/pragmas and must never be instantiated against the production database
  by a read-only reconciliation.
* No write-capable connection is ever exposed by this module.
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


class ReadOnlyStateView:
    """Hands out read-only connections to a FREYA state database."""

    def __init__(self, db_path):
        self.db_path = str(Path(os.fspath(db_path)).expanduser().resolve())

    @contextmanager
    def _conn_ro(self) -> Iterator[sqlite3.Connection]:
        uri = "file:" + self.db_path.replace("?", "%3f").replace("#", "%23") + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, isolation_level=None)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA query_only=ON")
            yield conn
        finally:
            conn.close()
