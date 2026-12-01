"""Review project onboarding: python -m freya.project_cli --help."""
import argparse
import json
from pathlib import Path

from .projects import ProjectCatalog, ProjectError, ProjectService
from .state_store import FreyaStateStore


def main(argv=None):
    parser = argparse.ArgumentParser(description="Review project source associations; never writes canonical files")
    parser.add_argument("--db-path", default=str(Path.home() / ".local/share/knowledge-system/freya/freya_state.sqlite3"))
    parser.add_argument("--vault-root", default=str(Path.home() / "Developer/Developer"))
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list")
    commands.add_parser("history")
    prepare = commands.add_parser("prepare")
    prepare.add_argument("manifest_file")
    show = commands.add_parser("show")
    show.add_argument("request_id")
    resolve = commands.add_parser("resolve")
    resolve.add_argument("source_path")
    for name in ("accept", "reject"):
        command = commands.add_parser(name)
        command.add_argument("request_id")
        command.add_argument("--reviewer", required=True)
        command.add_argument("--reason", required=True)
    args = parser.parse_args(argv)
    if not Path(args.db_path).is_file():
        print(json.dumps({"error": "state database does not exist"}))
        return 2
    store = FreyaStateStore(args.db_path)
    try:
        service = ProjectService(store, args.vault_root)
        if args.command == "prepare":
            try:
                with Path(args.manifest_file).open("rb") as f:
                    data = f.read(65537)
                if len(data) > 65536:
                    raise ValueError("oversized input")
                manifest = json.loads(data.decode("utf-8"))
            except (OSError, ValueError, UnicodeError):
                raise ProjectError("manifest must be readable UTF-8 JSON of at most 65536 bytes") from None
            result = service.prepare(manifest)
        elif args.command == "show":
            result = service.inspect(args.request_id)
        elif args.command == "list":
            result = service.list()
        elif args.command == "history":
            result = service.history()
        elif args.command == "resolve":
            from dataclasses import asdict
            from .projects import _path
            result = asdict(ProjectCatalog(store, args.vault_root).resolve(_path(args.source_path)))
        else:
            result = service.decide(args.request_id, args.command.upper(), reviewer=args.reviewer, reason=args.reason)
        print(json.dumps(result, indent=2))
        return 0
    except ProjectError as exc:
        print(json.dumps({"error": str(exc)}))
        return 2
    finally:
        store._conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
