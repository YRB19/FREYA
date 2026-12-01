"""Read-only registered-repository inputs and independent JSON result verification."""
import base64
import json
import os
from pathlib import PurePosixPath
import stat
from types import SimpleNamespace

from .classifier import SECRET_FILE_NAMES
from .projects import ProjectCatalog, ProjectError, _path
from .task_tools import TaskError, encoded, sha256
from .terminal import LIMITS


def _identity(info):
    return {"device": info.st_dev, "inode": info.st_ino}


def _read(root, repository, rel, remaining):
    """Walk both accepted repository and file components without following links."""
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in PurePosixPath(repository).parts:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        repository_identity = _identity(os.fstat(fd))
        suffix = PurePosixPath(rel).parts[len(PurePosixPath(repository).parts):]
        if not suffix:
            raise TaskError("JSON_FILE_REQUIRED")
        for part in suffix[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        source_fd = os.open(suffix[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(source_fd, "rb") as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
                raise TaskError("REGULAR_UNLINKED_JSON_FILE_REQUIRED")
            data = stream.read(min(LIMITS["file_bytes"], remaining) + 1)
            after = os.fstat(stream.fileno())
            if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                raise TaskError("SOURCE_CHANGED_DURING_READ")
            if len(data) > LIMITS["file_bytes"]:
                raise TaskError("JSON_FILE_BYTE_BUDGET_EXCEEDED")
            if len(data) > remaining:
                raise TaskError("JSON_INPUT_BYTE_BUDGET_EXCEEDED")
            return data, {"path": rel, "repository": repository, "repository_identity": repository_identity,
                          "identity": _identity(after), "bytes": len(data), "sha256": sha256(data)}
    finally:
        os.close(fd)


def snapshot(context, project, paths):
    if not isinstance(project, str) or not isinstance(paths, list) or not 1 <= len(paths) <= LIMITS["files"]:
        raise TaskError("INVALID_JSON_CHECK_REQUEST")
    with context.view._conn_ro() as conn:
        # One consistent, read-only catalog snapshot.
        conn.execute("BEGIN")
        catalog = ProjectCatalog(SimpleNamespace(_conn=conn), context.root)
    configs = [c for c in catalog.configs if c["name"].casefold() == project.casefold()]
    if len(configs) != 1:
        raise TaskError("ACCEPTED_REPOSITORY_REQUIRED")
    name = configs[0]["name"]
    items, bodies, seen = [], [], set()
    for raw in paths:
        try:
            rel = _path(raw)
        except ProjectError:
            raise TaskError("INVALID_JSON_SOURCE_PATH") from None
        parts = PurePosixPath(rel).parts
        if (not rel.lower().endswith(".json") or parts[0].casefold() == "notion" or
                any(p.casefold() in SECRET_FILE_NAMES for p in parts)):
            raise TaskError("JSON_SOURCE_PATH_REFUSED")
        binding = catalog.binding(rel)
        if (not binding or binding[0]["name"] != name or binding[1]["kind"] != "repository" or
                binding[1]["scope"] != "tree" or catalog.resolve(rel).status != "RESOLVED"):
            raise TaskError("ACCEPTED_REPOSITORY_REQUIRED")
        repository = binding[1]["path"]
        # Use the accepted spelling for the repository, never a casefold alias
        # that could point to a different tree on a case-sensitive filesystem.
        rel = str(PurePosixPath(repository).joinpath(*parts[len(PurePosixPath(repository).parts):]))
        try:
            body, item = _read(context.root, repository, rel, LIMITS["input_bytes"] - sum(len(b) for b in bodies))
        except OSError:
            raise TaskError("JSON_SOURCE_UNAVAILABLE_OR_UNSAFE") from None
        identity = tuple(item["identity"].values())
        if identity in seen:
            raise TaskError("DUPLICATE_JSON_SOURCE")
        seen.add(identity)
        items.append(item)
        bodies.append(body)
    if sum(len(b) for b in bodies) > LIMITS["input_bytes"]:
        raise TaskError("JSON_INPUT_BYTE_BUDGET_EXCEEDED")
    return {"project": name, "catalog_hash": catalog.hash, "files": items}, bodies


def payload(manifest, bodies):
    return encoded([{"path": item["path"], "data": base64.b64encode(body).decode("ascii")}
                    for item, body in zip(manifest["files"], bodies)])


class InvalidJSON(Exception):
    pass


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InvalidJSON("DUPLICATE_KEY")
        result[key] = value
    return result


def _constant(value):
    raise InvalidJSON("NONSTANDARD_NUMBER")


def _integer(value):
    if len(value.lstrip("-")) > 1000:
        raise InvalidJSON("NUMBER_LIMIT")
    return int(value)


def _check(body):
    """Independent decoder invocation; never trust the worker's success code."""
    try:
        text = body.decode("utf-8")
    except UnicodeError:
        return "INVALID_UTF8"
    depth, in_string, escape = 0, False, False
    for char in text:
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char in "[{":
            depth += 1
            if depth > LIMITS["nesting"]:
                return "NESTING_LIMIT"
        elif char in "]}":
            depth -= 1
    try:
        decoder = json.JSONDecoder(object_pairs_hook=_pairs, parse_constant=_constant, parse_int=_integer)
        start = len(text) - len(text.lstrip(" \t\r\n"))
        _, end = decoder.raw_decode(text, start)
        if text[end:].strip(" \t\r\n"):
            return "INVALID_JSON"
        return "VALID"
    except InvalidJSON as exc:
        return str(exc)
    except (ValueError, RecursionError):
        return "INVALID_JSON"


def expected_report(manifest, bodies):
    return {"schema": "freya.json-check-result.v1", "files": [
        {"path": item["path"], "sha256": sha256(body), "code": _check(body)}
        for item, body in zip(manifest["files"], bodies)]}
