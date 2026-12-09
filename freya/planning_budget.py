"""Durable conservative reservations, independent of task execution authority."""
from contextlib import contextmanager
from dataclasses import asdict, fields
from fractions import Fraction
import fcntl
import os
from pathlib import Path
import re
import uuid

from .model_client import ModelConfig, ReasoningError
from .task_tools import TaskWorkspace, TaskError, _private, decode, encoded, sha256

MAX_BYTES = 256000
MAX_REQUESTS = 256
NANO = 1_000_000_000
SCHEMA = 'freya.planning-budget.v1'
CONFIG_KEYS = {field.name for field in fields(ModelConfig)}


class BudgetError(ReasoningError):
    pass


def limit_nano(value):
    # Policy values are exact decimal USD, not rounded-up spending authority.
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]{1,7}(\.[0-9]{1,9})?', value):
        raise BudgetError('INVALID_PLANNING_BUDGET_LIMIT')
    whole, _, fraction = value.partition('.')
    amount = int(whole) * NANO + int(fraction.ljust(9, '0'))
    if not 0 < amount <= 1_000_000 * NANO:
        raise BudgetError('INVALID_PLANNING_BUDGET_LIMIT')
    return amount


def reservation_nano(config):
    amount = ((Fraction(str(config.input_usd_per_million)) * config.max_input_tokens +
               Fraction(str(config.output_usd_per_million)) * config.max_output_tokens) *
              (1 + config.retries) * 1000)
    return (amount.numerator + amount.denominator - 1) // amount.denominator


def _config(value, provider):
    from .openai_provider import OpenAIConfig
    from .claude import ClaudeConfig
    if not isinstance(value, dict) or set(value) != CONFIG_KEYS or provider not in {'OPENAI', 'ANTHROPIC'}:
        raise BudgetError('INVALID_PLANNING_BUDGET_HISTORY')
    try:
        return (OpenAIConfig if provider == 'OPENAI' else ClaudeConfig)(**value)
    except (ValueError, TypeError):
        raise BudgetError('INVALID_PLANNING_BUDGET_HISTORY') from None


class PlanningBudget:
    def __init__(self, root, vault_root, *, create=False, max_cost_usd=None, max_requests=None):
        if create:
            limit = limit_nano(max_cost_usd)
            if type(max_requests) is not int or not 1 <= max_requests <= MAX_REQUESTS:
                raise BudgetError('INVALID_PLANNING_BUDGET_REQUEST_LIMIT')
        elif max_cost_usd is not None or max_requests is not None:
            raise BudgetError('PLANNING_BUDGET_POLICY_IS_IMMUTABLE')
        self.vault = str(Path(vault_root).expanduser().resolve())
        try:
            self.workspace = TaskWorkspace(root, vault_root, create=create)
            if create:
                with self._lease(create=True) as fd:
                    if set(os.listdir(fd)) - {'.budget.lock'}:
                        raise BudgetError('PLANNING_BUDGET_ALREADY_EXISTS_OR_NOT_EMPTY')
                    policy = {'schema': SCHEMA, 'vault_root': self.vault, 'budget_id': uuid.uuid4().hex,
                              'max_nano_usd': limit, 'max_requests': max_requests}
                    for name, body in [('budget.json', encoded(policy)), ('reservations.jsonl', b''),
                                       ('head.json', encoded({'head_hash': sha256(encoded(policy)), 'count': 0}))]:
                        target = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                         0o600, dir_fd=fd)
                        try:
                            _private(os.fstat(target))
                            if os.write(target, body) != len(body):
                                raise BudgetError('PLANNING_BUDGET_WRITE_UNCONFIRMED')
                            os.fsync(target)
                        finally:
                            os.close(target)
                        os.fsync(fd)
            # No implicit initialization on an ask; inspect validates all state.
            self.inspect()
        except (OSError, TaskError):
            raise BudgetError('PLANNING_BUDGET_UNAVAILABLE_OR_UNSAFE') from None

    @contextmanager
    def _lease(self, *, create=False):
        try:
            with self.workspace._root() as fd:
                lock = os.open('.budget.lock', os.O_RDWR | (os.O_CREAT if create else 0) | os.O_NOFOLLOW | os.O_NONBLOCK,
                               0o600, dir_fd=fd)
                try:
                    _private(os.fstat(lock))
                    try:
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        raise BudgetError('PLANNING_BUDGET_BUSY') from None
                    current, opened = os.stat('.budget.lock', dir_fd=fd, follow_symlinks=False), os.fstat(lock)
                    if (current.st_dev, current.st_ino) != (opened.st_dev, opened.st_ino):
                        raise BudgetError('PLANNING_BUDGET_LOCK_REPLACED')
                    yield fd
                finally:
                    os.close(lock)
        except (OSError, TaskError):
            raise BudgetError('PLANNING_BUDGET_UNAVAILABLE_OR_UNSAFE') from None

    @staticmethod
    def _read(fd, name, ceiling):
        source = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(source, 'rb') as stream:
            info = os.fstat(stream.fileno())
            _private(info)
            raw = stream.read(ceiling + 1)
        if len(raw) > ceiling:
            raise BudgetError('PLANNING_BUDGET_BYTE_LIMIT')
        return raw, (info.st_dev, info.st_ino)

    def _load(self, fd):
        if '.head.next' in os.listdir(fd):
            raise BudgetError('PLANNING_BUDGET_WRITE_UNCONFIRMED')
        policy_raw, _ = self._read(fd, 'budget.json', 4096)
        checkpoint_raw, checkpoint_identity = self._read(fd, 'head.json', 4096)
        history_raw, identity = self._read(fd, 'reservations.jsonl', MAX_BYTES)
        try:
            policy = decode(policy_raw)
            if (not isinstance(policy, dict) or set(policy) != {
                    'schema', 'vault_root', 'budget_id', 'max_nano_usd', 'max_requests'} or
                    policy['schema'] != SCHEMA or policy['vault_root'] != self.vault or
                    not isinstance(policy['budget_id'], str) or not re.fullmatch(r'[a-f0-9]{32}', policy['budget_id']) or
                    type(policy['max_nano_usd']) is not int or not 1 <= policy['max_nano_usd'] <= 1_000_000 * NANO or
                    type(policy['max_requests']) is not int or not 1 <= policy['max_requests'] <= MAX_REQUESTS or
                    (history_raw and not history_raw.endswith(b'\n'))):
                raise ValueError()
            head, total, seen = sha256(encoded(policy)), 0, set()
            lines = history_raw.splitlines()
            if len(lines) > policy['max_requests']:
                raise ValueError()
            for sequence, line in enumerate(lines, 1):
                event = decode(line)
                if (not isinstance(event, dict) or set(event) != {
                        'sequence', 'request_id', 'provider', 'config', 'reserved_nano_usd', 'previous_hash', 'hash'} or
                        type(event['sequence']) is not int or event['sequence'] != sequence or
                        not isinstance(event['request_id'], str) or not re.fullmatch(r'[a-f0-9]{32}', event['request_id']) or
                        event['request_id'] in seen or event['previous_hash'] != head or
                        not isinstance(event['provider'], str) or
                        sha256(encoded({k: v for k, v in event.items() if k != 'hash'})) != event['hash']):
                    raise ValueError()
                config = _config(event['config'], event['provider'])
                if type(event['reserved_nano_usd']) is not int or event['reserved_nano_usd'] != reservation_nano(config):
                    raise ValueError()
                total += event['reserved_nano_usd']
                if total > policy['max_nano_usd']:
                    raise ValueError()
                seen.add(event['request_id'])
                head = event['hash']
            checkpoint = decode(checkpoint_raw)
            if (not isinstance(checkpoint, dict) or set(checkpoint) != {'head_hash', 'count'} or
                    type(checkpoint['count']) is not int or checkpoint != {'head_hash': head, 'count': len(lines)}):
                raise ValueError()
            return policy, head, total, len(lines), history_raw, identity, checkpoint_identity
        except (ValueError, KeyError, TypeError, RecursionError, OverflowError):
            raise BudgetError('INVALID_PLANNING_BUDGET_HISTORY') from None

    def inspect(self):
        with self._lease() as fd:
            policy, head, total, count, _, _, _ = self._load(fd)
            def usd(value):
                whole, fraction = divmod(value, NANO)
                return f'{whole}.{fraction:09d}'.rstrip('0').rstrip('.')
            return {'schema': 'freya.planning-budget-view.v1', 'budget_id': policy['budget_id'], 'head_hash': head,
                    'max_cost_usd': usd(policy['max_nano_usd']), 'reserved_cost_usd': usd(total),
                    'remaining_cost_usd': usd(policy['max_nano_usd'] - total),
                    'max_requests': policy['max_requests'], 'reserved_requests': count,
                    'remaining_requests': policy['max_requests'] - count,
                    'authority': 'LOCAL_MODEL_RESERVATIONS_ONLY', 'automatic_refunds': False,
                    'model_called': False, 'canonical_operations': 0}

    def reserve(self, config, provider):
        config = _config(asdict(config), provider)
        amount = reservation_nano(config)
        with self._lease() as fd:
            policy, head, total, count, raw, identity, checkpoint_identity = self._load(fd)
            if count >= policy['max_requests'] or total + amount > policy['max_nano_usd']:
                raise BudgetError('SHARED_PLANNING_BUDGET_EXHAUSTED')
            event = {'sequence': count + 1, 'request_id': uuid.uuid4().hex, 'provider': provider,
                     'config': asdict(config), 'reserved_nano_usd': amount, 'previous_hash': head}
            event['hash'] = sha256(encoded(event))
            body = encoded(event) + b'\n'
            if len(raw) + len(body) > MAX_BYTES:
                raise BudgetError('PLANNING_BUDGET_BYTE_LIMIT')
            target = os.open('reservations.jsonl', os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW | os.O_NONBLOCK,
                             dir_fd=fd)
            try:
                info = os.fstat(target)
                _private(info)
                if (info.st_dev, info.st_ino) != identity:
                    raise BudgetError('PLANNING_BUDGET_HISTORY_REPLACED')
                if os.write(target, body) != len(body):
                    raise BudgetError('PLANNING_BUDGET_WRITE_UNCONFIRMED')
                os.fsync(target)
                os.fsync(fd)
            finally:
                os.close(target)
            # A crash between append and checkpoint is deliberately unusable;
            # neither complete-line truncation nor a stray stage file is repaired.
            body = encoded({'head_hash': event['hash'], 'count': count + 1})
            target = os.open('.head.next', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                             0o600, dir_fd=fd)
            try:
                _private(os.fstat(target))
                if os.write(target, body) != len(body):
                    raise BudgetError('PLANNING_BUDGET_WRITE_UNCONFIRMED')
                os.fsync(target)
            finally:
                os.close(target)
            info = os.stat('head.json', dir_fd=fd, follow_symlinks=False)
            if (info.st_dev, info.st_ino) != checkpoint_identity:
                raise BudgetError('PLANNING_BUDGET_HISTORY_REPLACED')
            os.replace('.head.next', 'head.json', src_dir_fd=fd, dst_dir_fd=fd)
            os.fsync(fd)
            return {'request_id': event['request_id'], 'reservation_hash': event['hash'],
                    'reserved_nano_usd': amount}
