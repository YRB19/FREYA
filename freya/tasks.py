"""A fixed, bounded project-brief controller; separate from canonical execution."""
from datetime import datetime, timezone
import html
import re
import time
from urllib.parse import quote
import uuid

from .project_context import ProjectContext
from .reasoning import prepare, answer
from .review import _redact
from .task_tools import (ARTIFACT, MAX_ARTIFACT_BYTES, MAX_PLAN_BYTES, TOOLS,
                         TaskError, TaskWorkspace, decode, encoded, sha256, verify_evidence)
from .task_selection import validate_selection


STATES = {"PREPARED", "STARTED", "CREATED", "SUCCEEDED", "FAILED", "RECOVERY_REQUIRED", "ROLLED_BACK"}
TRANSITIONS = {"PREPARED": {"STARTED"}, "STARTED": {"CREATED", "FAILED", "RECOVERY_REQUIRED", "ROLLED_BACK"},
               "CREATED": {"SUCCEEDED", "RECOVERY_REQUIRED", "ROLLED_BACK"},
               "SUCCEEDED": {"RECOVERY_REQUIRED"}, "RECOVERY_REQUIRED": {"ROLLED_BACK"},
               "FAILED": set(), "ROLLED_BACK": set()}


def _text(value):
    value = html.escape(value, quote=False)
    return "".join("\\" + c if c in "\\`*_{}[]()#+!|>" else c for c in value)


def _render(packet, response, root, model_called):
    lines = ["# Project brief: " + _text(packet["project"]), "", "Goal: " + _text(packet["question"]), "",
             "Authority: " + ("UNVERIFIED_MODEL_REASONING" if model_called else "QUOTED_SOURCE_EVIDENCE"),
             "Source hashes were checked for this task. Canonical state and review freshness are NOT_CHECKED.",
             "This artifact grants no approval or execution authority.", "",
             "## " + ("Unverified findings" if model_called else "Retrieved source excerpts"), ""]
    indexed = {item["evidence_id"]: item for item in packet["evidence"]}
    for finding in response["findings"]:
        lines.extend(["> " + line for line in _text(finding["text"]).splitlines()])
        for eid in dict.fromkeys(finding["evidence_ids"]):
            item = indexed[eid]
            citation = item["citation"]
            link = quote(str(root / citation["source_file"]), safe="/")
            lines.extend(["", f"Source: [{_text(citation['source_file'])}]({link})",
                          "Evidence: `" + eid + "`; authority: " + _text(item["authority"]),
                          "SHA-256: `" + citation["source_hash"] + "`"])
            if citation.get("json_pointer"):
                lines.append("JSON pointer: `" + citation["json_pointer"] + "`")
        lines.append("")
    for heading in ("unknowns", "suggestions"):
        lines.extend(["## " + heading.capitalize(), ""])
        lines.extend("- " + _text(item).replace("\n", "\n  ") for item in response[heading])
        if not response[heading]:
            lines.append("None supplied.")
        lines.append("")
    return "\n".join(lines)


def _plan(handle, task_id, expected=None):
    raw, _ = handle.read("plan.json", MAX_PLAN_BYTES)
    record = decode(raw) if raw is not None else None
    if not isinstance(record, dict) or set(record) != {"plan", "plan_hash"}:
        raise TaskError("INVALID_TASK_PLAN")
    plan, digest = record["plan"], record["plan_hash"]
    if not isinstance(plan, dict) or sha256(encoded(plan)) != digest or (expected is not None and expected != digest):
        raise TaskError("TASK_PLAN_HASH_MISMATCH")
    if not isinstance(plan.get("schema"), str):
        raise TaskError("UNSUPPORTED_TASK_PLAN")
    selected = plan["schema"] in {"freya.brief-task.v2", "freya.brief-task.v3"}
    fields = {"schema", "task_id", "vault_root", "request", "packet", "response", "model_metrics",
              "model_called", "tools", "artifact"} | ({"selection"} if selected else set())
    if (set(plan) != fields or plan["schema"] not in {"freya.brief-task.v1", "freya.brief-task.v2", "freya.brief-task.v3"} or
            plan["task_id"] != task_id or plan["tools"] != list(TOOLS)):
        raise TaskError("UNSUPPORTED_TASK_PLAN")
    if not isinstance(plan["request"], dict) or set(plan["request"]) != {"project", "goal", "query", "limit"}:
        raise TaskError("INVALID_EVIDENCE_TOOL_INPUT")
    if selected:
        validate_selection(plan["selection"], tool="brief", snapshot=sha256(encoded(plan["packet"])), binding=plan["request"],
                           schema="freya.task-selection.v2" if plan["schema"] == "freya.brief-task.v3" else "freya.task-selection.v1")
        if plan["model_called"] is not False or plan["model_metrics"] is not None:
            raise TaskError("SELECTION_DRAFTING_MUST_BE_OFFLINE")
    artifact = plan["artifact"]
    if (not isinstance(artifact, dict) or set(artifact) != {"filename", "content", "sha256", "bytes"} or
            artifact["filename"] != ARTIFACT or not isinstance(artifact["content"], str) or
            not 1 <= len(artifact["content"].encode()) <= MAX_ARTIFACT_BYTES or
            artifact["bytes"] != len(artifact["content"].encode()) or
            sha256(artifact["content"].encode()) != artifact["sha256"]):
        raise TaskError("INVALID_ARTIFACT_CONTRACT")
    return plan, digest


def _events(handle, digest, transitions=TRANSITIONS):
    raw, _ = handle.read("events.jsonl", 64000)
    events = [] if raw is None else [decode(line) for line in raw.splitlines()]
    if not 1 <= len(events) <= 64:
        raise TaskError("INVALID_TASK_JOURNAL")
    for index, event in enumerate(events):
        if (not isinstance(event, dict) or set(event) != {"seq", "state", "plan_hash", "time", "detail"} or
                event["seq"] != index or event["state"] not in transitions or event["plan_hash"] != digest or
                not isinstance(event["detail"], dict)):
            raise TaskError("INVALID_TASK_JOURNAL")
    if events[0]["state"] != "PREPARED":
        raise TaskError("INVALID_TASK_JOURNAL")
    if any(b["state"] not in transitions[a["state"]] for a, b in zip(events, events[1:])):
        raise TaskError("INVALID_TASK_JOURNAL_TRANSITION")
    return events


def _record(handle, events, digest, state, *, transitions=TRANSITIONS, **detail):
    if len(events) >= 64:
        raise TaskError("TASK_JOURNAL_EVENT_LIMIT")
    if events and state not in transitions[events[-1]["state"]]:
        raise TaskError("INVALID_TASK_JOURNAL_TRANSITION")
    event = {"seq": len(events), "state": state, "plan_hash": digest,
             "time": datetime.now(timezone.utc).isoformat(), "detail": detail}
    handle.append_event(event)
    events.append(event)


def _ownership(events):
    return next((e["detail"]["ownership"] for e in reversed(events) if e["state"] == "CREATED"), None)


class TaskService:
    def __init__(self, db_path, vault_root, task_dir, *, create_workspace=True):
        self.context = ProjectContext(db_path, vault_root)
        self.workspace = TaskWorkspace(task_dir, self.context.root, create=create_workspace)

    def prepare(self, project, goal, query, *, limit=20, client=None, client_factory=None, selection=None):
        if selection is not None and (client is not None or client_factory is not None):
            raise TaskError("SELECTION_DRAFTING_MUST_BE_OFFLINE")
        packet = prepare(self.context, project, goal, query, limit=limit)
        if not packet["evidence"]:
            raise TaskError("NO_VERIFIED_EVIDENCE")
        if selection is not None:
            validate_selection(selection, tool="brief", snapshot=sha256(encoded(packet)), binding={
                "project": packet["project"], "goal": packet["question"], "query": packet["query"], "limit": limit})
        if client is None and client_factory is not None:
            client = client_factory()
        if client is None:
            response = {"findings": [{"text": item["text"], "evidence_ids": [item["evidence_id"]]}
                                      for item in packet["evidence"]],
                        "unknowns": ["Source excerpts do not establish current implementation or accepted decisions."],
                        "suggestions": []}
            metrics = None
        else:
            result = answer(packet, client)
            response, metrics = result["response"], result["metrics"]
        content = _render(packet, response, self.context.root, client is not None)
        body = content.encode()
        if not 1 <= len(body) <= MAX_ARTIFACT_BYTES:
            raise TaskError("ARTIFACT_BYTE_BUDGET_EXCEEDED")
        task_id = "task-" + uuid.uuid4().hex
        plan = {"schema": "freya.brief-task.v1", "task_id": task_id,
                "vault_root": str(self.context.root),
                "request": {"project": packet["project"], "goal": packet["question"], "query": packet["query"], "limit": limit},
                "packet": packet, "response": response, "model_metrics": metrics, "model_called": client is not None,
                "tools": list(TOOLS), "artifact": {"filename": ARTIFACT, "content": content,
                    "sha256": sha256(body), "bytes": len(body)}}
        if selection is not None:
            plan.update(schema="freya.brief-task.v2" if selection["schema"] == "freya.task-selection.v1" else "freya.brief-task.v3",
                        selection=selection)
        digest = sha256(encoded(plan))
        raw = encoded({"plan": plan, "plan_hash": digest})
        if len(raw) > MAX_PLAN_BYTES:
            raise TaskError("TASK_PLAN_BYTE_BUDGET_EXCEEDED")
        self.workspace.new(task_id)
        with self.workspace.task(task_id) as handle:
            handle.create("plan.json", raw)
            _record(handle, [], digest, "PREPARED")
        return _redact({"task_id": task_id, "plan_hash": digest, "status": "PREPARED",
                        "artifact_preview": content, "artifact_sha256": sha256(body),
                        "model_called": client is not None, "model_metrics": metrics,
                        "effect": "Prepared one create-only task. No artifact created or canonical operations."})

    def _load(self, handle, task_id, expected=None):
        if expected is not None and (not isinstance(expected, str) or not re.fullmatch(r"[a-f0-9]{64}", expected)):
            raise TaskError("EXPECTED_PLAN_HASH_REQUIRED")
        plan, digest = _plan(handle, task_id, expected)
        if plan["vault_root"] != str(self.context.root):
            raise TaskError("TASK_VAULT_MISMATCH")
        return plan, digest, _events(handle, digest)

    def inspect(self, task_id):
        with self.workspace.task(task_id) as handle:
            plan, digest, events = self._load(handle, task_id)
            return _redact({"task_id": task_id, "plan_hash": digest, "plan": plan, "events": events,
                            "status": events[-1]["state"], "current_evidence_freshness": "NOT_CHECKED"})

    def _result(self, task_id, digest, events, **extra):
        return {"task_id": task_id, "plan_hash": digest, "status": events[-1]["state"],
                "artifact_path": str(self.workspace.root / task_id / ARTIFACT),
                "canonical_operations": 0, "authority": "UNVERIFIED_TASK_ARTIFACT", **extra}

    def run(self, task_id, expected_plan):
        if expected_plan is None:
            raise TaskError("EXPECTED_PLAN_HASH_REQUIRED")
        with self.workspace.task(task_id) as handle:
            return self._run_locked(handle, task_id, expected_plan)

    def _run_locked(self, handle, task_id, expected_plan):
        plan, digest, events = self._load(handle, task_id, expected_plan)
        state = events[-1]["state"]
        if state == "SUCCEEDED":
            try:
                integrity = handle.verify_artifact(plan, _ownership(events))
            except Exception:
                _record(handle, events, digest, "RECOVERY_REQUIRED", code="COMPLETED_ARTIFACT_CHANGED")
                return self._result(task_id, digest, events)
            return self._result(task_id, digest, events, replayed=True, verification=integrity,
                                current_evidence_freshness="NOT_RECHECKED")
        if state in {"STARTED", "CREATED"}:
            _record(handle, events, digest, "RECOVERY_REQUIRED", code="INTERRUPTED_NO_AUTOMATIC_REPLAY")
            return self._result(task_id, digest, events)
        if state == "RECOVERY_REQUIRED":
            return self._result(task_id, digest, events)
        if state != "PREPARED":
            raise TaskError("TASK_TERMINAL_PREPARE_NEW_TASK")
        started = time.monotonic()
        write_attempted = False
        _record(handle, events, digest, "STARTED")
        try:
            verify_evidence(self.context, plan)
            write_attempted = True
            ownership = handle.create(ARTIFACT, plan["artifact"]["content"].encode())
            _record(handle, events, digest, "CREATED", ownership=ownership)
            integrity = handle.verify_artifact(plan, ownership)
            evidence = verify_evidence(self.context, plan)
            _record(handle, events, digest, "SUCCEEDED", verification={**integrity, **evidence},
                    elapsed_ms=round((time.monotonic() - started) * 1000),
                    tool_calls={"project_evidence": 2, "create_brief": 1, "verify_brief": 1})
        except Exception as exc:
            code = ("ARTIFACT_ALREADY_EXISTS" if isinstance(exc, FileExistsError) else
                    str(exc) if isinstance(exc, TaskError) else "TASK_TOOL_FAILED_DETAILS_WITHHELD")
            _record(handle, events, digest, "RECOVERY_REQUIRED" if write_attempted else "FAILED", code=code)
        return self._result(task_id, digest, events, receipt=events[-1]["detail"], replayed=False)

    def verify(self, task_id):
        with self.workspace.task(task_id) as handle:
            return self._verify_locked(handle, task_id)

    def _verify_locked(self, handle, task_id):
        plan, digest, events = self._load(handle, task_id)
        ownership = _ownership(events)
        if ownership is None:
            raise TaskError("NO_RECORDED_ARTIFACT_OWNERSHIP")
        integrity = handle.verify_artifact(plan, ownership)
        evidence = verify_evidence(self.context, plan)
        return self._result(task_id, digest, events, verification={**integrity, **evidence},
                            effect="Read-only artifact and current evidence verification; journal unchanged.")

    def recover(self, task_id, expected_plan):
        if expected_plan is None:
            raise TaskError("EXPECTED_PLAN_HASH_REQUIRED")
        with self.workspace.task(task_id) as handle:
            plan, digest, events = self._load(handle, task_id, expected_plan)
            if events[-1]["state"] not in {"RECOVERY_REQUIRED", "STARTED", "CREATED"}:
                raise TaskError("TASK_NOT_RECOVERABLE")
            data, _ = handle.read(ARTIFACT, MAX_ARTIFACT_BYTES)
            if data is not None:
                ownership = _ownership(events)
                if ownership is None:
                    raise TaskError("OWNERSHIP_UNCONFIRMED_MANUAL_INSPECTION_REQUIRED")
                handle.remove_owned(plan, ownership)
            _record(handle, events, digest, "ROLLED_BACK", artifact="REMOVED" if data is not None else "ABSENT",
                    effect="Only this task's matching artifact removed; prepare a new task to try again.")
            return self._result(task_id, digest, events)
