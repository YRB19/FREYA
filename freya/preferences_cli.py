"""Inspect and explicitly change durable presentation preferences."""
import argparse
import json
from pathlib import Path
import sqlite3

from .config import state_db, vault_root
from .preferences import PreferenceStore
from .presentation import OPTIONS, PreferenceError
from .project_context import ProjectContext, ContextError
from .projects import ProjectError
from .task_tools import TaskError


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--preferences-dir', type=Path, required=True, help='Private directory outside the source vault')
    parser.add_argument('--vault-root', default=str(vault_root()))
    parser.add_argument('--db-path', default=str(state_db()), help='Read-only catalog for project scope resolution')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('init', help='Initialize an empty store; existing history is preserved')
    for command in ('show', 'history', 'set', 'unset'):
        child = commands.add_parser(command)
        child.add_argument('--project', help='Accepted project name; omitted means global preferences')
        if command in ('set', 'unset'):
            child.add_argument('key', choices=sorted(OPTIONS))
            if command == 'set':
                child.add_argument('value', help='response_detail: concise/standard/detailed; suggestions: include/omit')
            child.add_argument('--expected-head', required=True, help='Exact head_hash from show/history')
            child.add_argument('--actor', required=True, help='Local operator label; not identity authentication')
    args = parser.parse_args(argv)
    try:
        project = None
        if getattr(args, 'project', None) is not None:
            project = ProjectContext(args.db_path, args.vault_root).overview(args.project, limit=1)['project']
        store = PreferenceStore(args.preferences_dir, args.vault_root, create=args.command == 'init')
        if args.command in ('set', 'unset'):
            result = store.change(args.key, args.value if args.command == 'set' else None,
                                  args.expected_head, project=project, actor=args.actor)
        else:
            result = store.inspect(project, history=args.command == 'history')
        print(json.dumps(result, indent=2))
        return 0
    except (PreferenceError, TaskError, ContextError, ProjectError) as exc:
        print(json.dumps({'error': str(exc)}))
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, AttributeError, RuntimeError, RecursionError):
        print(json.dumps({'error': 'preferences unavailable; inspect the private store; no automatic repair'}))
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
