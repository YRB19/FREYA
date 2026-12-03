"""Fixed task tools: confined create-only artifacts and independent verification."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from .reasoning import prepare
from .classifier import redact_for_extraction


class TaskError(ValueError):
    pass


MAX_PLAN_BYTES = 256000
MAX_ARTIFACT_BYTES = 64000
ARTIFACT = "brief.md"
TOOLS = (
    {"name": "project_evidence", "effect": "read_only", "max_calls_per_run": 2,
     "input_schema": {"type": "object", "additionalProperties": False,
        "properties": {"project": {"type": "string", "maxLength": 80},
                       "goal": {"type": "string", "maxLength": 2000},
                       "query": {"type": "string", "maxLength": 200},
                       "limit": {"type": "integer", "minimum": 1, "maximum": 50}},
        "required": ["project", "goal", "query", "limit"]}},
    {"name": "create_brief", "effect": "create_one_file", "max_calls_per_run": 1,
     "input_schema": {"type": "object", "additionalProperties": False,
        "properties": {"filename": {"type": "string", "enum": [ARTIFACT]},
                       "content": {"type": "string", "maxLength": MAX_ARTIFACT_BYTES}},
        "required": ["filename", "content"]}},
    {"name": "verify_brief", "effect": "read_only", "max_calls_per_run": 1,
     "input_schema": {"type": "object", "additionalProperties": False,
        "properties": {"filename": {"type": "string", "enum": [ARTIFACT]},
                       "sha256": {"type": "string", "pattern": "^[a-f0-9]{64}$"}},
        "required": ["filename", "sha256"]}},
)


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def decode(data):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise TaskError("INVALID_TASK_RECORD")
            result[key] = value
        return result
    def invalid(value):
        raise TaskError("INVALID_TASK_RECORD")
    try:
        return json.loads(data, object_pairs_hook=unique, parse_constant=invalid)
    except (ValueError, UnicodeError, RecursionError):
        raise TaskError("INVALID_TASK_RECORD") from None


def verify_evidence(context, plan):
    request = plan["request"]
    current = prepare(context, request["project"], request["goal"], request["query"], limit=request["limit"])
    if encoded(current) != encoded(plan["packet"]):
        raise TaskError("STALE_EVIDENCE_OR_CATALOG")
    return {"packet_id": current["packet_id"], "source_freshness": "SOURCE_MATCH",
            "canonical_freshness": "NOT_CHECKED", "review_freshness": "NOT_CHECKED"}


def _private(info, *, directory=False):
    valid_type = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if (not valid_type or stat.S_IMODE(info.st_mode) & 0o077 or info.st_uid != os.getuid() or
            (not directory and info.st_nlink != 1)):
        raise TaskError("UNSAFE_TASK_WORKSPACE_ENTRY")


class TaskHandle:
    def __init__(self, fd, lease_fd=None):
        self.fd = fd
        self.lease_fd = lease_fd

    def read(self, name, ceiling):
        if name not in {"plan.json", "events.jsonl", "cancel.json", "retry.json", "replacement.json", "continuation.json", ARTIFACT, "check.json", "service.json"}:
            raise TaskError("UNKNOWN_TASK_FILE")
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.fd)
        except FileNotFoundError:
            return None, None
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            _private(info)
            data = stream.read(ceiling + 1)
            if len(data) > ceiling:
                raise TaskError("TASK_RECORD_BYTE_BUDGET_EXCEEDED")
            return data, {"device": info.st_dev, "inode": info.st_ino}

    def create(self, name, data):
        ceilings = {"plan.json": MAX_PLAN_BYTES, "cancel.json": 4096, "retry.json": 4096, "replacement.json": 4096, "continuation.json": 4096, ARTIFACT: MAX_ARTIFACT_BYTES,
                    "check.json": MAX_ARTIFACT_BYTES, "service.json": MAX_ARTIFACT_BYTES}
        if name not in ceilings or not isinstance(data, bytes) or len(data) > ceilings[name]:
            raise TaskError("INVALID_TASK_FILE_OR_BYTE_BUDGET")
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=self.fd)
        with os.fdopen(fd, "wb") as stream:
            _private(os.fstat(stream.fileno()))
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            info = os.fstat(stream.fileno())
        os.fsync(self.fd)
        return {"device": info.st_dev, "inode": info.st_ino}

    def append_event(self, event):
        data = encoded(event) + b"\n"
        if len(data) > 4000:
            raise TaskError("TASK_EVENT_BYTE_BUDGET_EXCEEDED")
        fd = os.open("events.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
                     0o600, dir_fd=self.fd)
        with os.fdopen(fd, "ab") as stream:
            _private(os.fstat(stream.fileno()))
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.fsync(self.fd)

    def verify_artifact(self, plan, ownership):
        data, identity = self.read(ARTIFACT, MAX_ARTIFACT_BYTES)
        expected = plan["artifact"]
        if (data is None or identity != ownership or data != expected["content"].encode() or
                sha256(data) != expected["sha256"]):
            raise TaskError("ARTIFACT_VERIFICATION_FAILED")
        return {"sha256": sha256(data), "bytes": len(data), "read_back": "MATCH"}

    def remove_owned(self, plan, ownership):
        self.verify_artifact(plan, ownership)
        # Confined descriptor and exact ownership/content checks. Other writers
        # must not modify this private workspace concurrently with recovery.
        os.unlink(ARTIFACT, dir_fd=self.fd)
        os.fsync(self.fd)


class TaskWorkspace:
    def __init__(self, root, vault_root, *, create=True):
        requested = Path(root).expanduser().absolute()
        if requested.name in {"", ".."}:
            raise TaskError("INVALID_TASK_WORKSPACE_PATH")
        if requested.is_symlink():
            raise TaskError("TASK_WORKSPACE_SYMLINK_REFUSED")
        self.root = requested.parent.resolve(strict=True) / requested.name
        vault = Path(vault_root).expanduser().resolve()
        if any(redact_for_extraction(str(p)) != str(p) for p in (self.root, vault)):
            raise TaskError("SECRET_SHAPED_WORKSPACE_PATH_REFUSED")
        if self.root.is_relative_to(vault) or vault.is_relative_to(self.root):
            raise TaskError("TASK_WORKSPACE_MUST_BE_SEPARATE_FROM_VAULT")
        # Textual paths alone do not establish disjoint roots on a
        # case-insensitive filesystem or through an existing directory alias.
        def identity(path):
            info = path.stat()
            if not stat.S_ISDIR(info.st_mode):
                raise TaskError("TASK_ROOT_MUST_BE_DIRECTORY")
            return info.st_dev, info.st_ino
        vault_identity = identity(vault)
        existing = self.root if self.root.exists() else self.root.parent
        if vault_identity in {identity(p) for p in (existing, *existing.parents)}:
            raise TaskError("TASK_WORKSPACE_MUST_BE_SEPARATE_FROM_VAULT")
        if self.root.exists() and identity(self.root) in {identity(p) for p in (vault, *vault.parents)}:
            raise TaskError("TASK_WORKSPACE_MUST_BE_SEPARATE_FROM_VAULT")
        if create:
            self.root.mkdir(mode=0o700, exist_ok=True)
        with self._root() as fd:
            info = os.fstat(fd)
            self._identity = (info.st_dev, info.st_ino)

    @contextmanager
    def _root(self):
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            info = os.fstat(fd)
            _private(info, directory=True)
            if hasattr(self, "_identity") and self._identity != (info.st_dev, info.st_ino):
                raise TaskError("TASK_WORKSPACE_REPLACED")
            yield fd
        finally:
            os.close(fd)

    def new(self, task_id):
        self._id(task_id)
        with self._root() as fd:
            os.mkdir(task_id, mode=0o700, dir_fd=fd)
            os.fsync(fd)

    @staticmethod
    def _id(task_id):
        if not isinstance(task_id, str) or not re.fullmatch(r"task-[a-f0-9]{32}", task_id):
            raise TaskError("INVALID_TASK_ID")

    @contextmanager
    def task(self, task_id, *, control=False):
        self._id(task_id)
        with self._root() as root_fd:
            fd = os.open(task_id, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root_fd)
            lock_fd = None
            try:
                _private(os.fstat(fd), directory=True)
                lock_fd = os.open(".control.lock" if control else ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=fd)
                _private(os.fstat(lock_fd))
                try:
                    fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise TaskError("TASK_BUSY") from None
                yield TaskHandle(fd, lock_fd)
            finally:
                if lock_fd is not None:
                    os.close(lock_fd)
                os.close(fd)
