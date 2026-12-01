"""Real enforcer contract with recovery writes confined to temporary storage."""
import tempfile
import uuid
import os
from pathlib import Path

import importlib.util


_sandbox = tempfile.TemporaryDirectory(prefix="freya_executor_tests_")


def load_real_enforcer():
    # A frozen real contract is the portable default. Explicit opt-in validates
    # an installed external enforcer against the same suite, still in temp state.
    path = Path(os.environ.get("FREYA_TEST_ENFORCER_PATH", str(Path(__file__).parent / "fixtures/enforcer_contract.py")))
    spec = importlib.util.spec_from_file_location("test_enforcer_contract", path)
    enforcer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(enforcer)
    enforcer.VAULT_ROOT = Path(_sandbox.name) / "vault"
    enforcer.CANONICAL_ROOT = enforcer.VAULT_ROOT / "Notion"
    enforcer.FORBIDDEN_DIRS = [enforcer.VAULT_ROOT / ".obsidian", enforcer.VAULT_ROOT / "Claude Data"]
    enforcer.RECOVERY_ROOT = Path(_sandbox.name) / "recovery"
    return enforcer


def make_store_path():
    return Path(_sandbox.name) / (uuid.uuid4().hex + ".sqlite3")
