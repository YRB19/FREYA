"""Operator review commands: python -m freya.review_cli --help."""
import argparse
import json
from pathlib import Path

from .mcp_adapter import ObsidianMCPAdapter
from .review import ReviewError, ReviewService
from .state_store import FreyaStateStore


def main(argv=None):
    parser = argparse.ArgumentParser(description="Inspect and decide FREYA plans; never writes canonical notes")
    parser.add_argument("--db-path", default=str(Path.home() / ".local/share/knowledge-system/freya/freya_state.sqlite3"))
    parser.add_argument("--vault-root", default=str(Path.home() / "Developer/Developer"))
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", help="List latest plans without MCP calls; freshness is unchecked")
    listing.add_argument("--project")
    listing.add_argument("--limit", type=int, default=50)
    listing.add_argument("--offset", type=int, default=0)
    listing.add_argument("--include-empty", action="store_true")
    listing.add_argument("--undecided", action="store_true", help="Only plans without a recorded decision")
    show = commands.add_parser("show", help="Prepare an immutable, redacted inspection packet")
    show.add_argument("plan_id")
    status = commands.add_parser("status", help="Revalidate a packet against live source and canonical state")
    status.add_argument("review_id")
    for name in ("accept", "reject"):
        command = commands.add_parser(name, help="Record a decision only; never applies changes")
        command.add_argument("review_id")
        command.add_argument("--reviewer", required=True)
        command.add_argument("--reason", required=True)
    history = commands.add_parser("history", help="Show append-only decisions for a plan")
    history.add_argument("plan_id")
    args = parser.parse_args(argv)
    # A mistyped DB path must not silently create a fresh empty state store.
    if not Path(args.db_path).is_file():
        print(json.dumps({"error": "state database does not exist"}))
        return 2
    store = FreyaStateStore(args.db_path)
    try:
        adapter = None
        def read(path):
            nonlocal adapter
            if adapter is None:
                adapter = ObsidianMCPAdapter(vault_root=args.vault_root, timeout=3)
            return adapter.read(path)
        service = ReviewService(store, args.vault_root, read)
        if args.command == "list":
            result = service.list_plans(project=args.project, limit=args.limit, offset=args.offset,
                                        include_empty=args.include_empty, undecided=args.undecided)
        elif args.command == "show":
            result = service.prepare(args.plan_id)
        elif args.command == "status":
            result = service.inspect(args.review_id)
        elif args.command == "history":
            result = service.history(args.plan_id)
        else:
            result = service.decide(args.review_id, args.command.upper(), reviewer=args.reviewer, reason=args.reason)
        print(json.dumps(result, indent=2))
        return 0
    except ReviewError as exc:
        print(json.dumps({"error": str(exc)}))
        return 2
    finally:
        store._conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
