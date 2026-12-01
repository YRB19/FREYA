"""Local dependency checks; external probing is explicit and read-only."""
import argparse
import importlib.metadata
import json
import sys

from .config import vault_root, enforcer_path


def diagnose(*, check_external=False):
    checks = {"python": {"ok": (3, 10) <= sys.version_info[:2] < (3, 15),
                          "detail": "Supported Python: 3.10–3.14"}}
    for name in ("watchdog",):
        try:
            version = importlib.metadata.version(name)
            checks[name] = {"ok": True, "version": version}
        except importlib.metadata.PackageNotFoundError:
            checks[name] = {"ok": False, "detail": "Install FREYA runtime dependencies with pip install ."}
    if check_external:
        checks["vault"] = {"ok": vault_root().is_dir(), "detail": "Configure FREYA_VAULT_ROOT"}
        # Do not import arbitrary external Python simply to check its presence.
        checks["enforcer"] = {"ok": enforcer_path().is_file(),
                              "detail": "Configure FREYA_ENFORCER_PATH; presence does not validate the contract"}
        from .mcp_adapter import ObsidianMCPAdapter
        try:
            reachable = ObsidianMCPAdapter(timeout=3).ping()
        except (OSError, ValueError, TypeError):
            reachable = False
        checks["mcp"] = {"ok": reachable,
                         "detail": "Configure FREYA_MCP_URL and OBSIDIAN_MCP_TOKEN or the vault plugin token; initialize probe only"}
    return {"ok": all(c["ok"] for c in checks.values()), "checks": checks,
            "external_checked": check_external, "execution_mode": "PLAN_ONLY"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--external", action="store_true", help="Check vault/enforcer presence and initialize MCP; no canonical reads/writes")
    args = parser.parse_args(argv)
    result = diagnose(check_external=args.external)
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
