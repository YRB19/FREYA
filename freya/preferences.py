"""Private operator presentation history, separate from project knowledge."""
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import os
from pathlib import Path
import re
import uuid

from .presentation import DEFAULTS, MAX_REVISIONS, OPTIONS, PreferenceError, digest, valid_hash, values_valid
from .task_tools import TaskWorkspace, TaskError, _private, decode, encoded
from .classifier import redact_for_extraction

MAX_BYTES = 256000
MAX_PROJECTS = 32
SCHEMA = 'freya.preference-history.v1'


def _scope(value):
    if value is None:
        return None
    if (not isinstance(value, str) or value != value.strip() or
            not re.fullmatch(r'[a-z][a-z0-9 _:-]{0,79}', value) or redact_for_extraction(value) != value):
        raise PreferenceError('INVALID_PREFERENCE_SCOPE')
    return value


class PreferenceStore:
    def __init__(self, root, vault_root, *, create=False):
        self.workspace = TaskWorkspace(root, vault_root, create=create)
        self.vault = str(Path(vault_root).expanduser().resolve())
        if create:
            with self._lease() as fd:
                record, _ = self._read(fd, missing=True)
                if record is None:
                    self._write(fd, {'schema': SCHEMA, 'vault_root': self.vault, 'events': []}, None)

    @contextmanager
    def _lease(self):
        with self.workspace._root() as fd:
            lock = os.open('.preferences.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=fd)
            try:
                _private(os.fstat(lock))
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise PreferenceError('PREFERENCES_BUSY') from None
                yield fd
            finally:
                os.close(lock)

    def _read(self, fd, *, missing=False):
        try:
            source = os.open('preferences.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        except FileNotFoundError:
            if missing:
                return None, None
            raise PreferenceError('PREFERENCES_NOT_INITIALIZED') from None
        with os.fdopen(source, 'rb') as stream:
            info = os.fstat(stream.fileno())
            _private(info)
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise PreferenceError('PREFERENCE_BYTE_LIMIT')
        try:
            record = decode(raw)
            self._validate(record)
        except (TaskError, KeyError, TypeError, ValueError, RecursionError):
            raise PreferenceError('INVALID_PREFERENCE_HISTORY') from None
        return record, (info.st_dev, info.st_ino, digest(record))

    def _validate(self, record):
        if (not isinstance(record, dict) or set(record) != {'schema', 'vault_root', 'events'} or
                record['schema'] != SCHEMA or record['vault_root'] != self.vault or
                not isinstance(record['events'], list) or len(record['events']) > MAX_REVISIONS):
            raise PreferenceError('INVALID_PREFERENCE_HISTORY')
        head = digest({**record, 'events': []})
        scopes = {None: {}}
        for revision, event in enumerate(record['events'], 1):
            if (not isinstance(event, dict) or set(event) != {'revision', 'previous_hash', 'operation', 'actor', 'time', 'hash'} or
                    type(event['revision']) is not int or event['revision'] != revision or event['previous_hash'] != head or
                    not self._actor_valid(event['actor']) or
                    not self._time_valid(event['time']) or
                    digest({k: v for k, v in event.items() if k != 'hash'}) != event['hash']):
                raise PreferenceError('INVALID_PREFERENCE_HISTORY')
            operation = event['operation']
            if not isinstance(operation, dict) or set(operation) != {'scope', 'key', 'value'}:
                raise PreferenceError('INVALID_PREFERENCE_OPERATION')
            scope = _scope(operation['scope'])
            key, value = operation['key'], operation['value']
            if not isinstance(key, str) or key not in OPTIONS or (value is not None and not values_valid({key: value}, partial=True)):
                raise PreferenceError('INVALID_PREFERENCE_OPERATION')
            values = scopes.setdefault(scope, {})
            if value is None:
                if key not in values:
                    raise PreferenceError('INVALID_PREFERENCE_NOOP_HISTORY')
                del values[key]
            else:
                if values.get(key) == value:
                    raise PreferenceError('INVALID_PREFERENCE_NOOP_HISTORY')
                values[key] = value
            if scope is not None and not values:
                del scopes[scope]
            if len(scopes) - 1 > MAX_PROJECTS:
                raise PreferenceError('PREFERENCE_SCOPE_LIMIT')
            head = event['hash']
        return head, scopes

    @staticmethod
    def _time_valid(value):
        try:
            return (isinstance(value, str) and len(value) <= 80 and
                    datetime.fromisoformat(value).tzinfo is not None)
        except ValueError:
            return False

    @staticmethod
    def _actor_valid(actor):
        return (isinstance(actor, str) and actor == actor.strip() and
                re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 _.-]{0,79}', actor) is not None and
                redact_for_extraction(actor) == actor)

    def _write(self, fd, record, expected_identity):
        data = encoded(record)
        if len(data) > MAX_BYTES:
            raise PreferenceError('PREFERENCE_BYTE_LIMIT')
        name = '.preferences-' + uuid.uuid4().hex + '.tmp'
        target = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        try:
            with os.fdopen(target, 'wb') as stream:
                _private(os.fstat(stream.fileno()))
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            # Recheck the named root and destination before atomic publication.
            with self.workspace._root():
                _, current = self._read(fd, missing=True)
                if current != expected_identity:
                    raise PreferenceError('PREFERENCE_STORE_CHANGED')
                os.replace(name, 'preferences.json', src_dir_fd=fd, dst_dir_fd=fd)
                os.fsync(fd)
        finally:
            try:
                os.unlink(name, dir_fd=fd)
            except FileNotFoundError:
                pass

    def _result(self, record, project=None, *, history=False, changed=False):
        head, scopes = self._validate(record)
        scope = _scope(project.casefold()) if isinstance(project, str) else _scope(project)
        result = {'schema': 'freya.preference-view.v1', 'revision': len(record['events']), 'head_hash': head,
                  'authority': 'PRESENTATION_ONLY', 'values': {**DEFAULTS, **scopes[None], **scopes.get(scope, {})},
                  'global': scopes[None], 'projects': {k: v for k, v in scopes.items() if k is not None},
                  'model_called': False, 'canonical_operations': 0, 'changed': changed}
        if history:
            result['events'] = record['events']
        return result

    def inspect(self, project=None, *, history=False):
        with self._lease() as fd:
            record, _ = self._read(fd)
            return self._result(record, project, history=history)

    def snapshot(self, project):
        view = self.inspect(project)
        return {'schema': 'freya.presentation-preferences.v1', 'project': project, 'revision': view['revision'],
                'head_hash': view['head_hash'], 'values': view['values'], 'authority': 'PRESENTATION_ONLY'}

    def change(self, key, value, expected_hash, *, project=None, actor):
        if not valid_hash(expected_hash):
            raise PreferenceError('EXPECTED_PREFERENCE_HASH_REQUIRED')
        scope = _scope(project.casefold()) if isinstance(project, str) else _scope(project)
        if not self._actor_valid(actor):
            raise PreferenceError('INVALID_PREFERENCE_ACTOR')
        if not isinstance(key, str) or key not in OPTIONS or (value is not None and not values_valid({key: value}, partial=True)):
            raise PreferenceError('INVALID_PREFERENCE_VALUE')
        with self._lease() as fd:
            record, identity = self._read(fd)
            head, scopes = self._validate(record)
            if expected_hash != head:
                raise PreferenceError('STALE_PREFERENCE_HEAD')
            if scopes.get(scope, {}).get(key) == value:
                return self._result(record, project)
            if len(record['events']) >= MAX_REVISIONS:
                raise PreferenceError('PREFERENCE_REVISION_LIMIT')
            event = {'revision': len(record['events']) + 1, 'previous_hash': head,
                     'operation': {'scope': scope, 'key': key, 'value': value}, 'actor': actor,
                     'time': datetime.now(timezone.utc).isoformat()}
            event['hash'] = digest(event)
            record['events'].append(event)
            self._validate(record)
            self._write(fd, record, identity)
            return self._result(record, project, changed=True)
