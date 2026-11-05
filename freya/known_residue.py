"""Static registry of known historical Phase 8 residue (data only).

A registry entry downgrades a finding ONLY when ALL of these match exactly:
  * the transaction id,
  * the canonical path of that transaction,
  * the finding category (listed in ``suppresses``).
Anything else at the same path, or from the same transaction in another
category, is still reported. Entries are never used to release, delete or
repair anything.

Each mapping below was derived from the production database
(transactions.canonical_path) and the recovery artifacts, not assumed.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import FrozenSet, Optional, Tuple


@dataclass(frozen=True)
class ResidueEntry:
    tx_id: str
    path: str
    reason: str
    suppresses: FrozenSet[str]


REGISTRY: Tuple[ResidueEntry, ...] = (
    ResidueEntry(
        "tx-d9d44f355acd4b87",
        "Notion/_ENFORCER_CRASH_BEFORE_WRITE.md",
        "Phase 8.4 crash-before-write experiment; transaction left "
        "RECOVERY_REQUIRED and its path lock intentionally preserved",
        frozenset({"TX_RECOVERY_REQUIRED", "LOCK_ON_RECOVERY_REQUIRED_TX"}),
    ),
    ResidueEntry(
        "tx-b6c1f10f30f34726",
        "Notion/_ENFORCER_TEST.md",
        "Phase 8.2-A disposable CREATE APPLY (COMMITTED); target file "
        "intentionally retained",
        frozenset(),
    ),
    ResidueEntry(
        "tx-9890a2b96e4f47a3",
        "Notion/_ENFORCER_ROLLBACK_TEST.md",
        "Phase 8.2-B rollback experiment before remediation; enforcer_state "
        "left at APPLIED",
        frozenset({"TX_ENFORCER_STATE_MISMATCH"}),
    ),
)

# Disposable test targets retained on purpose (for Phase 9B drift handling).
RETAINED_TEST_PATHS = frozenset({"Notion/_ENFORCER_TEST.md"})


def lookup(tx_id: Optional[str], path: Optional[str], category: str) -> Optional[ResidueEntry]:
    """Return the registry entry only on an exact (tx, path, category) match."""
    if not tx_id or not path:
        return None
    for e in REGISTRY:
        if e.tx_id == tx_id and e.path == path and category in e.suppresses:
            return e
    return None
