"""Real enforcer contract with recovery writes confined to temporary storage."""
import tempfile
import uuid
from pathlib import Path

from freya.canonical_executor import load_real_enforcer as _load_real_enforcer


_sandbox = tempfile.TemporaryDirectory(prefix="freya_executor_tests_")


def load_real_enforcer():
    enforcer = _load_real_enforcer()
    enforcer.RECOVERY_ROOT = Path(_sandbox.name) / "recovery"
    return enforcer


def make_store_path():
    return Path(_sandbox.name) / (uuid.uuid4().hex + ".sqlite3")
