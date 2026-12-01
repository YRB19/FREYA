#!/usr/bin/env python3
"""Prepare an isolated release; --activate switches the user's launch agent.

Legacy code, logs and state remain in place. Rollback restores the previous
launcher/current link; database backups are evidence, never auto-restored.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
from pathlib import Path
import plistlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
import venv

LABEL = "com.yoboxo.freya"
REPO = Path(__file__).resolve().parents[1]


def run(*args, **kwargs):
    return subprocess.run([str(a) for a in args], check=True, **kwargs)


def render_plist(data_dir, vault_root):
    current = data_dir / "current"
    values = {
        "@PYTHON@": str(current / ".venv/bin/python"),
        "@MAIN@": str(current / "main.py"), "@WORKING_DIR@": str(current),
        "@VAULT_ROOT@": str(vault_root),
        "@STATE_DB@": str(data_dir / "freya_state.sqlite3"),
        "@LOG_FILE@": str(data_dir / "freya.log"),
        "@STDOUT@": str(data_dir / "launchd_stdout.log"),
        "@STDERR@": str(data_dir / "launchd_stderr.log"),
    }
    def replace(value):
        if isinstance(value, str):
            return values.get(value, value)
        if isinstance(value, list):
            return [replace(v) for v in value]
        if isinstance(value, dict):
            return {k: replace(v) for k, v in value.items()}
        return value
    return plistlib.dumps(replace(plistlib.loads((REPO / "deploy" / f"{LABEL}.plist").read_bytes())))


def switch_link(current, target):
    temporary = current.with_name(".current-" + uuid.uuid4().hex)
    temporary.symlink_to(target, target_is_directory=True)
    temporary.replace(current)


def install_agent(content, agent):
    # Replacing the inode avoids retaining stale attributes (including
    # quarantine) from a previous downloaded plist at the destination.
    temporary = agent.with_name(".freya-agent-" + uuid.uuid4().hex + ".plist")
    try:
        temporary.write_bytes(content)
        temporary.chmod(0o644)
        temporary.replace(agent)
    finally:
        temporary.unlink(missing_ok=True)


def bootstrap_agent(domain, agent, attempts=10, delay=0.5):
    # launchctl can return EIO while the just-removed service is still
    # tearing down. A later identical bootstrap succeeds. Bound retries
    # to this observed exit code; permanent configuration errors fail fast.
    for attempt in range(attempts):
        result = subprocess.run(["launchctl", "bootstrap", domain, str(agent)],
                                capture_output=True, text=True)
        if result.returncode == 0:
            return
        if result.returncode != 5 or attempt == attempts - 1:
            if result.stderr:
                print(result.stderr, file=sys.stderr, end="")
            result.check_returncode()
        time.sleep(delay)


def smoke_test(release):
    with tempfile.TemporaryDirectory(prefix="freya_deploy_smoke_") as td:
        sandbox = Path(td)
        source = sandbox / "vault/UsageOS/README.md"
        source.parent.mkdir(parents=True)
        source.write_text("UsageOS depends on PostgreSQL.\n")
        run(release / ".venv/bin/python", release / "main.py", "--root", sandbox / "vault",
            "--state-db", sandbox / "state.sqlite3", "--log-file", sandbox / "freya.log",
            "--canonical-reader", "none", "--reconcile-once", cwd=release, timeout=30)
        with sqlite3.connect(sandbox / "state.sqlite3") as db:
            if (db.execute("SELECT COUNT(*) FROM plans").fetchone()[0] != 1
                    or db.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] != 0):
                raise RuntimeError("release smoke test did not produce exactly one plan and zero executions")
        if source.read_text() != "UsageOS depends on PostgreSQL.\n":
            raise RuntimeError("release smoke test modified its source note")


def check_service(service):
    previous_pid = None
    for _ in range(10):
        time.sleep(1)
        result = subprocess.run(["launchctl", "print", service], capture_output=True, text=True)
        match = re.search(r"^\s*pid = (\d+)\s*$", result.stdout, re.MULTILINE)
        pid = match.group(1) if match and "state = running" in result.stdout else None
        if pid is not None and pid == previous_pid:
            return
        previous_pid = pid
    raise RuntimeError("launch agent did not remain running; restoring the previous deployment")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.home() / "Developer/Developer")
    parser.add_argument("--data-dir", type=Path,
                        default=Path.home() / ".local/share/knowledge-system/freya")
    parser.add_argument("--activate", action="store_true", help="Install and start the tested launch agent")
    args = parser.parse_args()
    if not (3, 10) <= sys.version_info[:2] < (3, 15):
        parser.error("use supported Python 3.10–3.14 (for example python3.14)")
    if args.activate and sys.platform != "darwin":
        parser.error("launchd activation requires macOS")
    vault, data = args.root.expanduser().resolve(), args.data_dir.expanduser().resolve()
    if not vault.is_dir():
        parser.error(f"vault root does not exist: {vault}")
    current = data / "current"
    if current.exists() and not current.is_symlink():
        parser.error(f"refusing to replace non-symlink directory: {current}")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    release = data / "releases" / f"{stamp}-{revision[:12]}-{uuid.uuid4().hex[:6]}"
    release.mkdir(parents=True)
    for name in ("main.py", "requirements.txt"):
        shutil.copy2(REPO / name, release / name)
    shutil.copytree(REPO / "freya", release / "freya", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(REPO / "deploy/constraints.txt", release / "constraints.txt")
    venv.EnvBuilder(with_pip=True).create(release / ".venv")
    run(release / ".venv/bin/python", "-m", "pip", "install", "--disable-pip-version-check",
        "-r", release / "requirements.txt", "-c", release / "constraints.txt", timeout=180)
    smoke_test(release)
    manifest = {
        "source_revision": revision, "prepared_at_utc": stamp,
        "source_dirty": bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=REPO)),
        "execution_mode": "PLAN_ONLY", "vault_root": str(vault),
        "files": {str(p.relative_to(release)): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in [release / "main.py", release / "requirements.txt", release / "constraints.txt",
                            *sorted((release / "freya").glob("*.py"))]},
    }
    (release / "release.json").write_text(json.dumps(manifest, indent=2) + "\n")
    prepared_plist = release / f"{LABEL}.plist"
    prepared_plist.write_bytes(render_plist(data, vault))
    print(f"Prepared and smoke-tested release: {release}", flush=True)
    if not args.activate:
        print("Service unchanged. Run again with --activate to install and start a new tested release.")
        return

    agent = Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"
    agent.parent.mkdir(parents=True, exist_ok=True)
    domain = f"gui/{os.getuid()}"
    service = f"{domain}/{LABEL}"
    was_running = subprocess.run(["launchctl", "print", service], capture_output=True).returncode == 0
    previous = os.readlink(current) if current.is_symlink() else None
    backup = data / "backups" / release.name
    backup.mkdir(parents=True, mode=0o700)
    if agent.exists():
        shutil.copy2(agent, backup / agent.name)
    (backup / "previous.json").write_text(json.dumps({"current": previous, "was_loaded": was_running}) + "\n")
    if was_running:
        run("launchctl", "bootout", service)
    try:
        db_path = data / "freya_state.sqlite3"
        if db_path.exists():
            with sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True) as src:
                with sqlite3.connect(backup / db_path.name) as dst:
                    src.backup(dst)
        switch_link(current, release)
        install_agent(prepared_plist.read_bytes(), agent)
        run("plutil", "-lint", agent)
        bootstrap_agent(domain, agent)
        check_service(service)
        run("launchctl", "print", service)
    except Exception:
        subprocess.run(["launchctl", "bootout", service], capture_output=True)
        if previous is not None:
            switch_link(current, previous)
        elif current.is_symlink():
            current.unlink()
        if (backup / agent.name).exists():
            install_agent((backup / agent.name).read_bytes(), agent)
            if was_running:
                bootstrap_agent(domain, agent)
                check_service(service)
        elif agent.exists():
            agent.unlink()
        raise
    print(f"Activated {service}; prior launcher and database backed up in {backup}")


if __name__ == "__main__":
    main()
