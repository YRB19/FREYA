"""Explicit one-file Markdown maintenance, separate from automatic task queues."""
from contextlib import contextmanager
from datetime import datetime
import difflib
import errno
import fcntl
import os
from pathlib import PurePosixPath
import re
import stat
import sys
from types import SimpleNamespace
import uuid

from .classifier import SECRET_FILE_NAMES, redact_for_extraction
from .project_context import ProjectContext
from .projects import ProjectCatalog, ProjectError, _path
from .task_tools import TaskError, TaskWorkspace, MAX_PLAN_BYTES, decode, encoded, sha256
from .tasks import _record

SCHEMA = 'freya.document-edit.v1'
STAGE = 'replacement.md'
LIMITS = {'document_bytes': 32000, 'fragment_bytes': 8000, 'diff_bytes': 70000,
          'plan_bytes': 200000, 'source_replacements': 1, 'same_filesystem': True}
TRANSITIONS = {'PREPARED': {'STARTED'}, 'STARTED': {'STAGED', 'FAILED'},
               'STAGED': {'WRITE_STARTED', 'FAILED'}, 'WRITE_STARTED': {'SUCCEEDED', 'RECOVERY_REQUIRED'},
               'SUCCEEDED': set(), 'FAILED': set(), 'RECOVERY_REQUIRED': set()}


def _identity(info):
    return {'device': info.st_dev, 'inode': info.st_ino}


def _valid_identity(value):
    return (isinstance(value, dict) and set(value) == {'device', 'inode'} and
            all(type(v) is int and v >= 0 for v in value.values()) and value['inode'] > 0)


def _unsupported_metadata(fd):
    if sys.platform != 'darwin':
        return bool(os.listxattr(fd))
    # macOS SDK sys/xattr.h and sys/acl.h: query only the already-open descriptor.
    # CPython exposes listxattr on Linux but not on macOS. Never invoke a shell.
    import ctypes
    api = ctypes.CDLL(None, use_errno=True)
    api.flistxattr.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int]
    api.flistxattr.restype = ctypes.c_ssize_t
    size = api.flistxattr(fd, None, 0, 0)
    if size < 0: raise TaskError('DOCUMENT_METADATA_UNAVAILABLE')
    if size > 4096: return True
    names = ctypes.create_string_buffer(max(1, size))
    used = api.flistxattr(fd, names, size, 0)
    if not 0 <= used <= size: raise TaskError('DOCUMENT_METADATA_UNAVAILABLE')
    # This OS bookkeeping is regenerated for a new inode. User attributes,
    # quarantine, resource forks and tags are not silently discarded.
    if set(names.raw[:used].split(b'\0')) - {b'', b'com.apple.provenance'}: return True
    api.acl_get_fd.argtypes = [ctypes.c_int]; api.acl_get_fd.restype = ctypes.c_void_p
    api.acl_free.argtypes = [ctypes.c_void_p]; api.acl_free.restype = ctypes.c_int
    ctypes.set_errno(0)
    acl = api.acl_get_fd(fd)
    if acl:
        api.acl_free(acl)
        return True
    if ctypes.get_errno() != errno.ENOENT: raise TaskError('DOCUMENT_METADATA_UNAVAILABLE')
    return False


def _text(value, ceiling, *, empty=False):
    try:
        if (not isinstance(value, str) or not (0 if empty else 1) <= len(value.encode()) <= ceiling or
                any(ord(c) < 32 and c not in '\r\n\t' for c in value) or '\x7f' in value or
                redact_for_extraction(value) != value):
            raise ValueError()
    except (ValueError, UnicodeError):
        raise TaskError('INVALID_OR_SECRET_SHAPED_DOCUMENT_TEXT') from None
    return value


def _source_path(value):
    try:
        rel = _path(value)
    except ProjectError:
        raise TaskError('INVALID_DOCUMENT_SOURCE_PATH') from None
    parts = PurePosixPath(rel).parts
    if (not rel.lower().endswith('.md') or parts[0].casefold() == 'notion' or
            any(p.casefold() in SECRET_FILE_NAMES | {'credentials.md', 'secrets.md', 'passwords.md'} for p in parts)):
        raise TaskError('DOCUMENT_SOURCE_PATH_REFUSED')
    return rel


def _scope(context, project, path):
    rel = _source_path(path)
    with context.view._conn_ro() as conn:
        conn.execute('BEGIN')
        catalog = ProjectCatalog(SimpleNamespace(_conn=conn), context.root)
    configs = [c for c in catalog.configs if isinstance(project, str) and c['name'].casefold() == project.casefold()]
    binding = catalog.binding(rel)
    if (len(configs) != 1 or not binding or binding[0]['name'] != configs[0]['name'] or
            binding[1]['kind'] != 'repository' or binding[1]['scope'] != 'tree' or
            catalog.resolve(rel).status != 'RESOLVED'):
        raise TaskError('ACCEPTED_DOCUMENT_REPOSITORY_REQUIRED')
    repository = binding[1]['path']
    rel = str(PurePosixPath(repository).joinpath(*PurePosixPath(rel).parts[len(PurePosixPath(repository).parts):]))
    return configs[0]['name'], rel, repository, catalog.hash


def _read_file(fd, *, stage=False, mode=None):
    before = os.fstat(fd)
    permissions = stat.S_IMODE(before.st_mode)
    allowed = {0o600, mode} if stage else {0o600, 0o640, 0o644}
    if (not stat.S_ISREG(before.st_mode) or before.st_uid != os.getuid() or before.st_nlink != 1 or permissions not in allowed):
        raise TaskError('DOCUMENT_FILE_UNSAFE')
    if getattr(before, 'st_flags', 0) or _unsupported_metadata(fd):
        raise TaskError('DOCUMENT_EXTENDED_METADATA_UNSUPPORTED')
    os.lseek(fd, 0, os.SEEK_SET)
    body = b''
    while len(body) <= LIMITS['document_bytes']:
        chunk = os.read(fd, LIMITS['document_bytes'] + 1 - len(body))
        if not chunk: break
        body += chunk
    after = os.fstat(fd)
    if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
        raise TaskError('DOCUMENT_CHANGED_DURING_READ')
    if len(body) > LIMITS['document_bytes']:
        raise TaskError('DOCUMENT_BYTE_LIMIT')
    try:
        text = _text(body.decode('utf-8'), LIMITS['document_bytes'])
    except UnicodeError:
        raise TaskError('DOCUMENT_UTF8_REQUIRED') from None
    return text, after


@contextmanager
def _source(context, project, path, *, lease=False):
    fds = []
    try:
        project, path, repository, catalog_hash = _scope(context, project, path)
        parent = os.open(context.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW); fds.append(parent)
        directories = []
        parts = PurePosixPath(path).parts
        for index in range(len(parts)):
            info = os.fstat(parent)
            if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o022:
                raise TaskError('DOCUMENT_DIRECTORY_UNSAFE')
            directories.append({'path': '.' if index == 0 else '/'.join(parts[:index]), 'identity': _identity(info)})
            if index < len(parts) - 1:
                child = os.open(parts[index], os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
                os.close(fds.pop()); parent = child; fds.append(parent)
        if lease:
            try: fcntl.flock(parent, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError: raise TaskError('DOCUMENT_SOURCE_BUSY') from None
        source = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent); fds.append(source)
        if lease:
            try: fcntl.flock(source, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError: raise TaskError('DOCUMENT_SOURCE_BUSY') from None
        text, info = _read_file(source)
        manifest = {'project': project, 'catalog_hash': catalog_hash, 'file': {
            'path': path, 'repository': repository, 'directories': directories, 'identity': _identity(info),
            'mode': stat.S_IMODE(info.st_mode), 'group': info.st_gid,
            'bytes': len(text.encode()), 'sha256': sha256(text.encode())}}
        yield text, manifest, parent, source
    except (OSError, ProjectError):
        raise TaskError('DOCUMENT_SOURCE_UNAVAILABLE_OR_UNSAFE') from None
    finally:
        for fd in reversed(fds): os.close(fd)


def _plan(task_id, vault, request, manifest, before):
    if not isinstance(request, dict) or set(request) != {'project', 'path', 'old', 'new'}:
        raise TaskError('INVALID_DOCUMENT_REQUEST')
    _text(request['project'], 80); _source_path(request['path'])
    _text(request['old'], LIMITS['fragment_bytes']); _text(request['new'], LIMITS['fragment_bytes'], empty=True)
    _text(before, LIMITS['document_bytes'])
    if before.count(request['old']) != 1 or request['old'] == request['new']:
        raise TaskError('UNIQUE_CHANGED_DOCUMENT_FRAGMENT_REQUIRED')
    after = before.replace(request['old'], request['new'], 1)
    _text(after, LIMITS['document_bytes'])
    if (not isinstance(manifest, dict) or set(manifest) != {'project', 'catalog_hash', 'file'} or
            manifest['project'] != request['project'] or not isinstance(manifest['catalog_hash'], str) or
            not re.fullmatch(r'[a-f0-9]{64}', manifest['catalog_hash'])):
        raise TaskError('INVALID_DOCUMENT_SNAPSHOT')
    item = manifest['file']; parts = PurePosixPath(request['path']).parts
    if (not isinstance(item, dict) or set(item) != {'path', 'repository', 'directories', 'identity', 'mode', 'group', 'bytes', 'sha256'} or
            item['path'] != request['path'] or not isinstance(item['repository'], str) or
            _path(item['repository']) != item['repository'] or not item['path'].startswith(item['repository'] + '/') or
            type(item['bytes']) is not int or item['bytes'] != len(before.encode()) or
            item['sha256'] != sha256(before.encode()) or type(item['mode']) is not int or item['mode'] not in {0o600, 0o640, 0o644} or
            type(item['group']) is not int or item['group'] < 0 or
            not _valid_identity(item['identity']) or not isinstance(item['directories'], list) or
            len(item['directories']) != len(parts)):
        raise TaskError('INVALID_DOCUMENT_SNAPSHOT')
    for index, directory in enumerate(item['directories']):
        if (not isinstance(directory, dict) or set(directory) != {'path', 'identity'} or
                directory['path'] != ('.' if index == 0 else '/'.join(parts[:index])) or not _valid_identity(directory['identity'])):
            raise TaskError('INVALID_DOCUMENT_SNAPSHOT')
    lines = difflib.unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True),
                                 fromfile=request['path'], tofile=request['path'])
    diff = ''.join(line if line.endswith('\n') else line + '\n\\ No newline at end of file\n' for line in lines)
    if len(diff.encode()) > LIMITS['diff_bytes']:
        raise TaskError('DOCUMENT_DIFF_BYTE_LIMIT')
    return {'schema': SCHEMA, 'task_id': task_id, 'vault_root': vault, 'request': request, 'source': manifest,
            'before': before, 'after': after, 'diff': diff, 'limits': dict(LIMITS),
            'authority': 'EXACT_OPERATOR_REVIEW_AND_EXCLUSIVE_ACCESS_REQUIRED'}


class DocumentMaintenance:
    def __init__(self, db_path, vault_root, task_dir, *, create_workspace=False):
        self.context = ProjectContext(db_path, vault_root)
        self.workspace = TaskWorkspace(task_dir, self.context.root, create=create_workspace)
        with self.workspace._root() as fd:
            if _unsupported_metadata(fd) or getattr(os.fstat(fd), 'st_flags', 0):
                raise TaskError('DOCUMENT_WORKSPACE_METADATA_UNSAFE')

    def prepare(self, project, path, old, new):
        with _source(self.context, project, path) as (before, manifest, parent, _):
            with self.workspace._root() as root:
                if os.fstat(root).st_dev != os.fstat(parent).st_dev:
                    raise TaskError('DOCUMENT_WORKSPACE_REQUIRES_SAME_FILESYSTEM')
        task_id = 'task-' + uuid.uuid4().hex
        request = {'project': manifest['project'], 'path': manifest['file']['path'], 'old': old, 'new': new}
        plan = _plan(task_id, str(self.context.root), request, manifest, before)
        digest = sha256(encoded(plan)); raw = encoded({'plan': plan, 'plan_hash': digest})
        if len(raw) > LIMITS['plan_bytes']: raise TaskError('DOCUMENT_PLAN_BYTE_LIMIT')
        self.workspace.new(task_id)
        with self.workspace.task(task_id) as handle:
            handle.create('plan.json', raw); _record(handle, [], digest, 'PREPARED', transitions=TRANSITIONS)
        return {**self._result(task_id, digest, 'PREPARED'), 'plan': plan}

    def _load(self, handle, task_id, expected=None):
        try:
            raw, _ = handle.read('plan.json', MAX_PLAN_BYTES)
            if raw is None or len(raw) > LIMITS['plan_bytes']: raise ValueError()
            record = decode(raw)
            if not isinstance(record, dict) or set(record) != {'plan', 'plan_hash'}: raise ValueError()
            plan, digest = record['plan'], record['plan_hash']
            if (not isinstance(plan, dict) or plan['schema'] != SCHEMA or plan['task_id'] != task_id or
                    plan['vault_root'] != str(self.context.root) or sha256(encoded(plan)) != digest or
                    (expected is not None and expected != digest) or encoded(plan) != encoded(
                        _plan(task_id, str(self.context.root), plan['request'], plan['source'], plan['before']))):
                raise ValueError()
            raw, _ = handle.read('events.jsonl', 64000)
            if not raw or not raw.endswith(b'\n'): raise ValueError()
            events = [decode(line) for line in raw.splitlines()]
            if not 1 <= len(events) <= 64: raise ValueError()
            identity = None
            for index, event in enumerate(events):
                state = event['state']; detail = event['detail']
                if (set(event) != {'seq', 'state', 'plan_hash', 'time', 'detail'} or type(event['seq']) is not int or
                        event['seq'] != index or event['plan_hash'] != digest or state not in TRANSITIONS or
                        not isinstance(detail, dict) or not isinstance(event['time'], str) or
                        datetime.fromisoformat(event['time']).utcoffset() is None or
                        (index == 0 and state != 'PREPARED') or
                        (index and state not in TRANSITIONS[events[index - 1]['state']])): raise ValueError()
                if state in {'PREPARED', 'STARTED'}:
                    if detail: raise ValueError()
                elif state == 'STAGED':
                    if set(detail) != {'identity'} or not _valid_identity(detail['identity']): raise ValueError()
                    identity = detail['identity']
                elif state in {'WRITE_STARTED', 'SUCCEEDED'}:
                    required = {'identity'} | ({'sha256', 'mode'} if state == 'SUCCEEDED' else set())
                    if set(detail) != required or identity is None or detail['identity'] != identity: raise ValueError()
                    if state == 'SUCCEEDED' and (detail['sha256'] != sha256(plan['after'].encode()) or
                            type(detail['mode']) is not int or detail['mode'] != plan['source']['file']['mode']): raise ValueError()
                elif detail != {'code': 'DOCUMENT_WRITE_UNCONFIRMED' if state == 'RECOVERY_REQUIRED' else 'DOCUMENT_STAGE_FAILED'}:
                    raise ValueError()
            return plan, digest, events
        except (KeyError, TypeError, ValueError, RecursionError, OverflowError):
            raise TaskError('INVALID_DOCUMENT_PLAN_OR_JOURNAL') from None

    @staticmethod
    def _result(task_id, digest, state, *, replayed=False):
        status = state if state in {'PREPARED', 'SUCCEEDED', 'FAILED'} else 'RECOVERY_REQUIRED'
        return {'task_id': task_id, 'plan_hash': digest, 'status': status, 'recorded_state': state,
                'replayed': replayed, 'source_freshness': 'NOT_CHECKED', 'model_called': False,
                'canonical_operations': 0, 'effect': 'Source edits require explicit review; interrupted writes are never replayed.'}

    def inspect(self, task_id):
        with self.workspace.task(task_id) as handle:
            plan, digest, events = self._load(handle, task_id)
            return {**self._result(task_id, digest, events[-1]['state']), 'plan': plan, 'journal': events,
                    'journal_hash': sha256(encoded(events))}

    def _fresh(self, plan):
        with _source(self.context, plan['request']['project'], plan['request']['path']) as (text, manifest, _, _):
            if manifest != plan['source'] or text != plan['before']:
                raise TaskError('STALE_DOCUMENT_OR_CATALOG')

    def apply(self, task_id, expected_plan, *, exclusive_access=False):
        if exclusive_access is not True: raise TaskError('EXCLUSIVE_SOURCE_ACCESS_REQUIRED')
        if not isinstance(expected_plan, str) or not re.fullmatch(r'[a-f0-9]{64}', expected_plan):
            raise TaskError('EXPECTED_PLAN_HASH_REQUIRED')
        with self.workspace.task(task_id) as handle:
            plan, digest, events = self._load(handle, task_id, expected_plan)
            if events[-1]['state'] != 'PREPARED':
                return self._result(task_id, digest, events[-1]['state'], replayed=events[-1]['state'] == 'SUCCEEDED')
            with _source(self.context, plan['request']['project'], plan['request']['path'], lease=True) as (text, manifest, parent, _):
                if manifest != plan['source'] or text != plan['before']: raise TaskError('STALE_DOCUMENT_OR_CATALOG')
                if os.fstat(parent).st_dev != os.fstat(handle.fd).st_dev:
                    raise TaskError('DOCUMENT_WORKSPACE_REQUIRES_SAME_FILESYSTEM')
                _record(handle, events, digest, 'STARTED', transitions=TRANSITIONS)
                intent = False; verification = None; recording = False
                try:
                    stage = os.open(STAGE, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=handle.fd)
                    try:
                        info = os.fstat(stage)
                        if os.write(stage, plan['after'].encode()) != len(plan['after'].encode()): raise OSError()
                        os.fsync(stage); os.fsync(handle.fd)
                        staged, current = _read_file(stage, stage=True, mode=plan['source']['file']['mode'])
                        if staged != plan['after'] or _identity(current) != _identity(info): raise TaskError('DOCUMENT_STAGE_MISMATCH')
                        recording = True
                        _record(handle, events, digest, 'STAGED', transitions=TRANSITIONS, identity=_identity(info))
                        recording = False
                        group = plan['source']['file']['group']
                        if os.fstat(stage).st_gid != group: os.fchown(stage, -1, group)
                        os.fchmod(stage, plan['source']['file']['mode']); os.fsync(stage)
                        if os.fstat(stage).st_gid != group: raise TaskError('DOCUMENT_STAGE_GROUP_MISMATCH')
                        self._fresh(plan)
                        stage_path = os.stat(STAGE, dir_fd=handle.fd, follow_symlinks=False)
                        if _identity(stage_path) != _identity(info): raise TaskError('DOCUMENT_STAGE_REPLACED')
                        intent = True
                        recording = True
                        _record(handle, events, digest, 'WRITE_STARTED', transitions=TRANSITIONS, identity=_identity(info))
                        recording = False
                        os.replace(STAGE, PurePosixPath(plan['request']['path']).name, src_dir_fd=handle.fd, dst_dir_fd=parent)
                        os.fsync(parent); os.fsync(handle.fd)
                        verification = self._verify_result(plan, _identity(info))
                        recording = True
                        _record(handle, events, digest, 'SUCCEEDED', transitions=TRANSITIONS,
                                identity=_identity(info), sha256=sha256(plan['after'].encode()), mode=plan['source']['file']['mode'])
                        recording = False
                    finally: os.close(stage)
                except Exception:
                    # Intent uncertainty is terminal. Never restore, retry or adopt.
                    if recording:
                        # An append may already exist despite an fsync error.
                        # Never append a second event at the same sequence.
                        return {**self._result(task_id, digest, events[-1]['state']),
                                'status': 'RECOVERY_REQUIRED', 'journal_update': 'UNCONFIRMED'}
                    try:
                        _record(handle, events, digest, 'RECOVERY_REQUIRED' if intent else 'FAILED', transitions=TRANSITIONS,
                                code='DOCUMENT_WRITE_UNCONFIRMED' if intent else 'DOCUMENT_STAGE_FAILED')
                    except Exception:
                        return {**self._result(task_id, digest, events[-1]['state']),
                                'status': 'RECOVERY_REQUIRED', 'journal_update': 'UNCONFIRMED'}
                result = self._result(task_id, digest, events[-1]['state'])
                if events[-1]['state'] == 'SUCCEEDED': result['verification'] = verification
                return result

    def _verify_result(self, plan, identity, *, lease=False):
        with _source(self.context, plan['request']['project'], plan['request']['path'], lease=lease) as (text, manifest, _, _):
            expected = {**plan['source'], 'file': {**plan['source']['file'], 'identity': identity,
                        'sha256': sha256(plan['after'].encode()), 'bytes': len(plan['after'].encode())}}
            if manifest != expected or text != plan['after']: raise TaskError('DOCUMENT_RESULT_MISMATCH')
        return {'source_freshness': 'RESULT_MATCH', 'sha256': sha256(text.encode()), 'identity': identity,
                'authority': 'EXACT_LOCAL_BYTES_ONLY'}

    def verify(self, task_id):
        with self.workspace.task(task_id) as handle:
            plan, digest, events = self._load(handle, task_id)
            if events[-1]['state'] != 'SUCCEEDED': raise TaskError('DOCUMENT_SUCCESS_RECEIPT_REQUIRED')
            return {**self._result(task_id, digest, 'SUCCEEDED'), 'verification': self._verify_result(plan, events[-1]['detail']['identity'], lease=True)}

    def reconcile(self, task_id):
        with self.workspace.task(task_id) as handle:
            plan, digest, events = self._load(handle, task_id)
            observed = {'source': 'UNAVAILABLE', 'stage': 'UNAVAILABLE', 'stage_identity_attested': None,
                        'adopted': False, 'actions_replayed': 0}
            try:
                with _source(self.context, plan['request']['project'], plan['request']['path'], lease=True) as (text, manifest, _, _):
                    observed['source'] = ('BEFORE_MATCH' if manifest == plan['source'] and text == plan['before'] else
                                          'RESULT_BYTES_MATCH' if text == plan['after'] else 'CHANGED')
                    observed['catalog_match'] = manifest['catalog_hash'] == plan['source']['catalog_hash']
            except (TaskError, OSError, ValueError): pass
            try:
                stage = os.open(STAGE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=handle.fd)
                try:
                    text, info = _read_file(stage, stage=True, mode=plan['source']['file']['mode'])
                    observed['stage'] = 'EXPECTED_BYTES' if text == plan['after'] else 'OTHER_BYTES'
                    receipt = next((e['detail']['identity'] for e in events if e['state'] == 'STAGED'), None)
                    observed['stage_identity_attested'] = receipt is not None and receipt == _identity(info)
                finally: os.close(stage)
            except FileNotFoundError: observed['stage'] = 'ABSENT'
            except (TaskError, OSError, ValueError): pass
            return {**self._result(task_id, digest, events[-1]['state']), 'observations': observed,
                    'observation_status': 'PARTIAL' if 'UNAVAILABLE' in {observed['source'], observed['stage']} else 'OBSERVED',
                    'journal_hash': sha256(encoded(events)), 'effect': 'Observation only; byte matches grant no completion or retry authority.'}
