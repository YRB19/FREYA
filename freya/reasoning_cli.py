"""Preview a bounded evidence packet or explicitly ask Claude about a project."""
import argparse
import json
from pathlib import Path
import sqlite3

from .claude import ClaudeConfig, ClaudeClient, ReasoningError
from .config import state_db, vault_root
from .project_context import ContextError, ProjectContext
from .projects import ProjectError
from .reasoning import prepare, answer


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db-path", default=str(state_db()))
    parser.add_argument("--vault-root", default=str(vault_root()))
    parser.add_argument("project")
    parser.add_argument("question")
    parser.add_argument("--query", required=True, help="Literal evidence search term, 1..200 characters")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--ask", action="store_true", help="Send the redacted verified packet to Anthropic; preview is the default")
    parser.add_argument("--config", type=Path, help="JSON model, rates and limits; required with --ask")
    args = parser.parse_args(argv)
    try:
        packet = prepare(ProjectContext(args.db_path, args.vault_root), args.project,
                         args.question, args.query, limit=args.limit)
        if not args.ask:
            result = {"status": "PREVIEW", "packet": packet, "model_called": False}
        elif not packet["evidence"]:
            result = answer(packet, None)
        else:
            if args.config is None:
                raise ReasoningError("--ask requires --config with an explicit model, rates and cost ceiling")
            try:
                with args.config.open("rb") as stream:
                    raw = stream.read(8001)
                if len(raw) > 8000:
                    raise ValueError()
                config = ClaudeConfig(**json.loads(raw))
            except (OSError, ValueError, TypeError, RecursionError):
                raise ReasoningError("invalid Claude config; provide model, positive token rates/cost ceiling and bounded limits") from None
            result = answer(packet, ClaudeClient(config))
        print(json.dumps(result, indent=2))
        return 0
    except (ContextError, ProjectError, ReasoningError) as exc:
        print(json.dumps({"error": str(exc)}))
    except (sqlite3.Error, OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        print(json.dumps({"error": "project evidence or local configuration unavailable; no answer produced"}))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
