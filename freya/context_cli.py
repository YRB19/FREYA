"""Read-only, source-linked project overview and literal evidence search."""
import argparse
import json
from pathlib import Path
import sqlite3

from .project_context import ProjectContext, ContextError, KINDS
from .projects import ProjectError


def main(argv=None):
    parser = argparse.ArgumentParser(description="Retrieve cached project evidence without model, MCP or database writes")
    parser.add_argument("--db-path", default=str(Path.home() / ".local/share/knowledge-system/freya/freya_state.sqlite3"))
    parser.add_argument("--vault-root", default=str(Path.home() / "Developer/Developer"))
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("overview", "search"):
        command = commands.add_parser(name)
        command.add_argument("project")
        command.add_argument("--limit", type=int, default=50)
        command.add_argument("--offset", type=int, default=0)
        command.add_argument("--verify-sources", action="store_true", help="Check bounded local source hashes; no canonical/review freshness guarantee")
        if name == "search":
            command.add_argument("query")
            command.add_argument("--kind", choices=sorted(KINDS))
    args = parser.parse_args(argv)
    try:
        service = ProjectContext(args.db_path, args.vault_root)
        options = {"limit": args.limit, "offset": args.offset, "verify_sources": args.verify_sources}
        result = (service.overview(args.project, **options) if args.command == "overview" else
                  service.search(args.project, args.query, kind=args.kind, **options))
        print(json.dumps(result, indent=2))
        return 0
    except (ContextError, ProjectError) as exc:
        print(json.dumps({"error": str(exc)}))
    except (sqlite3.Error, OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        print(json.dumps({"error": "state database is unavailable or incompatible; use a current FREYA database"}))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
