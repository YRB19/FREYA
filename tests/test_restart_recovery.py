import pytest

from freya.canonical_executor import CanonicalExecutor
from freya.state_store import FreyaStateStore
from test_layer8_canonical_executor import FakeMcpAdapter, TEST_ENTITY, TEST_PATH


@pytest.mark.parametrize("result", [OSError("offline"), {"error": "not a note"}])
def test_unavailable_read_is_not_absence_and_retains_lock(tmp_path, result):
    store = FreyaStateStore(str(tmp_path / "state.sqlite3"))
    tid = "tx-unreadable"
    store.record_transaction(tid, None, "fp-unreadable", TEST_ENTITY, TEST_PATH,
                              "CREATE", "APPLY", "APPLYING", pre_hash=None)
    assert store.acquire_path_lock(TEST_PATH, tid)
    mcp = FakeMcpAdapter()

    def read(path):
        if isinstance(result, Exception):
            raise result
        return result

    mcp.read = read
    findings = CanonicalExecutor(store, mcp_adapter=mcp).recover_incomplete_transactions()
    assert findings[0]["classification"] == "READ_UNAVAILABLE"
    assert store.get_transaction(tid)["state"] == "RECOVERY_REQUIRED"
    assert store.get_path_lock(TEST_PATH)["transaction_id"] == tid
    assert mcp.calls == []


def test_missing_target_path_is_not_classified_as_absence(tmp_path):
    store = FreyaStateStore(str(tmp_path / "state.sqlite3"))
    store.record_transaction("tx-no-path", None, "fp-no-path", TEST_ENTITY, None,
                              "CREATE", "APPLY", "APPLYING", pre_hash=None)
    result = CanonicalExecutor(store, mcp_adapter=FakeMcpAdapter()).recover_incomplete_transactions()
    assert result[0]["classification"] == "READ_UNAVAILABLE"
