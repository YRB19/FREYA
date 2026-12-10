"""Preview, explicitly apply or inspect one reviewed source Markdown replacement."""
import argparse
import json
import os
from pathlib import Path
import sqlite3
import stat

from .config import state_db, vault_root
from .document_maintenance import DocumentMaintenance, LIMITS
from .task_tools import TaskError


def _fragment(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
            raise TaskError('DOCUMENT_FRAGMENT_FILE_UNSAFE')
        body = stream.read(LIMITS['fragment_bytes'] + 1)
    if len(body) > LIMITS['fragment_bytes']: raise TaskError('DOCUMENT_FRAGMENT_BYTE_LIMIT')
    return body.decode('utf-8')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db-path', default=str(state_db()))
    parser.add_argument('--vault-root', default=str(vault_root()))
    parser.add_argument('--task-dir', type=Path, required=True, help='Private workspace outside vault on the same filesystem')
    commands = parser.add_subparsers(dest='command', required=True)
    prepare = commands.add_parser('prepare', help='Save an exact diff and original/result bytes; no source change')
    prepare.add_argument('project'); prepare.add_argument('path')
    prepare.add_argument('--old-text-file', type=Path, required=True)
    prepare.add_argument('--new-text-file', type=Path, required=True)
    for name in ['show', 'apply', 'verify', 'reconcile']:
        command = commands.add_parser(name); command.add_argument('task_id')
        if name == 'apply':
            command.add_argument('--expected-plan', required=True)
            command.add_argument('--exclusive-access', action='store_true', help='Assert other source/catalog writers and editors are stopped')
    args = parser.parse_args(argv)
    try:
        service = DocumentMaintenance(args.db_path, args.vault_root, args.task_dir, create_workspace=args.command == 'prepare')
        if args.command == 'prepare': result = service.prepare(args.project, args.path, _fragment(args.old_text_file), _fragment(args.new_text_file))
        elif args.command == 'show': result = service.inspect(args.task_id)
        elif args.command == 'apply': result = service.apply(args.task_id, args.expected_plan, exclusive_access=args.exclusive_access)
        elif args.command == 'verify': result = service.verify(args.task_id)
        else: result = service.reconcile(args.task_id)
        body = json.dumps(result, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
        if len(body.encode()) > MAX_OUTPUT: raise TaskError('DOCUMENT_OUTPUT_BYTE_LIMIT')
        print(body)
        if args.command == 'reconcile' and result['observation_status'] != 'OBSERVED': return 2
        return 0 if args.command in {'prepare', 'show', 'reconcile', 'verify'} or result['status'] == 'SUCCEEDED' else 2
    except TaskError as exc: print(json.dumps({'error': str(exc)}))
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, AttributeError, RuntimeError, RecursionError):
        print(json.dumps({'error': 'DOCUMENT_OPERATION_UNAVAILABLE_DETAILS_WITHHELD'}))
    return 2


MAX_OUTPUT = 256000

if __name__ == '__main__':
    raise SystemExit(main())
