"""One fixed parser subprocess, bounded pipes and process-group cleanup (POSIX)."""
import hashlib
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import time

from .task_tools import TaskError, sha256


LIMITS = {"files": 25, "file_bytes": 64000, "input_bytes": 256000,
          "output_bytes": 32000, "cpu_seconds": 2, "wall_seconds": 5, "nesting": 128}
ENV = {"LANG": "C", "LC_ALL": "C", "TZ": "UTC"}


class TerminalCleanupError(TaskError):
    pass


# Deliberately self-contained: -I -S excludes project code, site hooks and env.
# No source path is opened, no shell is invoked, and no source value is emitted.
WORKER = r'''
import signal
signal.alarm(5)
import resource
resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
import base64, hashlib, json, sys
class Invalid(Exception):
    pass
def pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise Invalid("DUPLICATE_KEY")
        result[key] = value
    return result
def constant(value):
    raise Invalid("NONSTANDARD_NUMBER")
def integer(value):
    if len(value.lstrip("-")) > 1000:
        raise Invalid("NUMBER_LIMIT")
    return int(value)
def check(data):
    try:
        text = data.decode("utf-8")
    except UnicodeError:
        return "INVALID_UTF8"
    depth, quoted, escaped = 0, False, False
    for char in text:
        if quoted:
            if escaped: escaped = False
            elif char == "\\": escaped = True
            elif char == '"': quoted = False
        elif char == '"': quoted = True
        elif char in "[{":
            depth += 1
            if depth > 128: return "NESTING_LIMIT"
        elif char in "]}": depth -= 1
    try:
        json.loads(text, object_pairs_hook=pairs, parse_constant=constant, parse_int=integer)
        return "VALID"
    except Invalid as exc:
        return str(exc)
    except (ValueError, RecursionError):
        return "INVALID_JSON"
raw = sys.stdin.buffer.read(400001)
if len(raw) > 400000: sys.exit(2)
items = json.loads(raw)
results = []
for item in items:
    data = base64.b64decode(item["data"], validate=True)
    code = check(data)
    results.append({"path": item["path"], "sha256": hashlib.sha256(data).hexdigest(), "code": code})
sys.stdout.write(json.dumps({"schema": "freya.json-check-result.v1", "files": results}, separators=(",", ":")))
sys.exit(0 if all(item["code"] == "VALID" for item in results) else 1)
'''


def profile():
    executable = Path(sys.executable).resolve(strict=True)
    digest = hashlib.sha256()
    with executable.open("rb") as stream:
        # An unexpectedly large executable fails rather than allocating it.
        total = 0
        while chunk := stream.read(65536):
            total += len(chunk)
            if total > 64000000:
                raise TaskError("INTERPRETER_BYTE_BUDGET_EXCEEDED")
            digest.update(chunk)
    return {"name": "json-validate", "executable": str(executable),
            "executable_sha256": digest.hexdigest(), "version": sys.version,
            "flags": ["-I", "-S", "-B"], "worker_sha256": sha256(WORKER.encode()), "limits": dict(LIMITS)}


def execute(payload, lease_fd, on_start):
    """Bound every pipe; on any exit path kill/reap our own process group.

    The inherited task lease also blocks another controller if this parent dies.
    A worker alarm is the fallback when no parent remains to enforce the deadline.
    """
    if len(payload) > 400000 or lease_fd is None:
        raise TaskError("INVALID_TERMINAL_INPUT")
    started = time.monotonic()
    process = subprocess.Popen([str(Path(sys.executable).resolve()), "-I", "-S", "-B", "-c", WORKER],
                               cwd="/", env=dict(ENV), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, start_new_session=True, close_fds=True,
                               pass_fds=(lease_fd,))
    output, errors = bytearray(), bytearray()
    try:
        on_start(process.pid)
        with selectors.DefaultSelector() as selector:
            for pipe, mode in ((process.stdin, selectors.EVENT_WRITE), (process.stdout, selectors.EVENT_READ),
                               (process.stderr, selectors.EVENT_READ)):
                os.set_blocking(pipe.fileno(), False)
                selector.register(pipe, mode)
            offset = 0
            while selector.get_map() or process.poll() is None:
                remaining = LIMITS["wall_seconds"] - (time.monotonic() - started)
                if remaining <= 0:
                    raise TaskError("TERMINAL_WALL_TIME_EXCEEDED")
                for key, _ in selector.select(min(remaining, .05)):
                    pipe = key.fileobj
                    if pipe is process.stdin:
                        try:
                            offset += os.write(pipe.fileno(), payload[offset:offset + 8192])
                        except BrokenPipeError:
                            offset = len(payload)
                        if offset == len(payload):
                            selector.unregister(pipe)
                            pipe.close()
                    else:
                        target = output if pipe is process.stdout else errors
                        chunk = os.read(pipe.fileno(), 8192)
                        if not chunk:
                            selector.unregister(pipe)
                            pipe.close()
                        else:
                            target.extend(chunk)
                            if len(output) + len(errors) > LIMITS["output_bytes"]:
                                raise TaskError("TERMINAL_OUTPUT_BUDGET_EXCEEDED")
        code = process.wait()
        if code not in {0, 1} or errors:
            raise TaskError("TERMINAL_WORKER_FAILED_DETAILS_WITHHELD")
        return bytes(output), {"exit_code": code, "elapsed_ms": round((time.monotonic() - started) * 1000),
                               "stdout_sha256": sha256(output), "stdout_bytes": len(output),
                               "stderr_bytes": len(errors), "process_reaped": True}
    finally:
        # A group may outlive its leader; terminate it even when poll() is done.
        cleanup_failed = False
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except OSError:
            cleanup_failed = True
        finally:
            try:
                process.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                cleanup_failed = True
            for pipe in (process.stdin, process.stdout, process.stderr):
                pipe.close()
        if cleanup_failed:
            raise TerminalCleanupError("TERMINAL_CLEANUP_UNCONFIRMED")
