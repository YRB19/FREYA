"""Launch agent configuration and startup validation (pytest)."""
import plistlib
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from deploy.install import install_agent, render_plist
from freya.state_store import FreyaStateStore
from freya.watcher import FreyaWatcher

ROOT = Path(__file__).resolve().parents[1]


def test_launcher_uses_release_venv_and_explicit_state(tmp_path):
    data, vault = tmp_path / "data & logs", tmp_path / "vault"
    config = plistlib.loads(render_plist(data, vault))
    args = config["ProgramArguments"]
    assert args[:2] == [str(data / "current/.venv/bin/python"), str(data / "current/main.py")]
    assert args[args.index("--root") + 1] == str(vault)
    assert args[args.index("--state-db") + 1] == str(data / "freya_state.sqlite3")
    assert args[args.index("--canonical-reader") + 1] == "obsidian"
    assert "--apply" not in args


def test_missing_root_fails_before_creating_database(tmp_path):
    db = tmp_path / "state.sqlite3"
    result = subprocess.run([sys.executable, str(ROOT / "main.py"), "--root", str(tmp_path / "missing"),
                             "--state-db", str(db), "--log-file", str(tmp_path / "log")],
                            capture_output=True, text=True)
    assert result.returncode == 2
    assert "vault root is not a directory" in result.stderr
    assert not db.exists()


def test_agent_replacement_does_not_keep_old_attributes(tmp_path):
    agent = tmp_path / "agent.plist"
    agent.write_bytes(b"old")
    old_inode = agent.stat().st_ino
    if sys.platform == "darwin":
        subprocess.run(["xattr", "-w", "com.apple.quarantine", "0081;00000000;FREYATest;", str(agent)], check=True)
    content = render_plist(tmp_path / "data", tmp_path / "vault")
    install_agent(content, agent)
    assert agent.read_bytes() == content
    assert agent.stat().st_ino != old_inode
    if sys.platform == "darwin":
        attributes = subprocess.check_output(["xattr", str(agent)], text=True)
        assert "com.apple.quarantine" not in attributes.splitlines()


def test_simultaneous_events_use_one_pipeline_writer(tmp_path):
    root = tmp_path / "vault"
    root.mkdir()
    store = FreyaStateStore(str(tmp_path / "state.sqlite3"))
    active = 0
    peak = 0
    guard = threading.Lock()
    def on_ready(path, rel, kind):
        nonlocal active, peak
        with guard:
            active += 1
            peak = max(peak, active)
        time.sleep(0.01)
        store.set_status(rel, "VERIFIED")
        with guard:
            active -= 1
    watcher = FreyaWatcher(root, store, on_ready=on_ready)
    files = [root / f"note-{i}.md" for i in range(8)]
    for path in files:
        path.write_text("one file event\n")
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(watcher._settle, files))
    assert peak == 1
    assert all(store.get(path.name).status == "VERIFIED" for path in files)
