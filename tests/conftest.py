"""Run the legacy script suites independently under pytest."""
import pytest


@pytest.fixture(autouse=True)
def isolated_script_state(request, tmp_path, monkeypatch):
    module = request.module
    if hasattr(module, "TEST_ROOT") and hasattr(module, "DB_PATH"):
        monkeypatch.setattr(module, "TEST_ROOT", tmp_path / "vault")
        monkeypatch.setattr(module, "DB_PATH", str(tmp_path / "state.sqlite3"))
        module.setup()

    # These scripts report failures through a counter. Make those failures
    # fail pytest too, while retaining their standalone command behavior.
    failures_before = getattr(module, "FAIL", 0)
    yield
    assert getattr(module, "FAIL", 0) == failures_before, "script check() reported a failure"
