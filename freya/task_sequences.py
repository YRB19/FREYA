"""Operator-ordered fixed tasks; no model planning or automatic resume."""
from contextlib import ExitStack, contextmanager
import re
import uuid

from .task_selection import _text
from .task_tools import TaskError, MAX_PLAN_BYTES, decode, encoded, sha256
from .tasks import _events, _record
from . import sequence_ordering
from .sequence_continuation import Continuation
from .repeated_continuation import RepeatedContinuation
from .child_replacement import ChildReplacement, SCHEMA as REPLACEMENT_SCHEMA
from .repeated_replacement import RepeatedReplacement, SCHEMA as REPEATED_REPLACEMENT_SCHEMA
from .replacement_continuation import ReplacementContinuation, SCHEMA as REPLACEMENT_CONTINUATION_SCHEMA
from .continued_replacement import ContinuedReplacement, SCHEMA as CONTINUED_REPLACEMENT_SCHEMA
from .post_replacement_continuation import PostReplacementContinuation, SCHEMA as POST_REPLACEMENT_CONTINUATION_SCHEMA
from .claimed_continuation import ClaimedContinuation, SCHEMA as CLAIMED_CONTINUATION_SCHEMA


SCHEMA = "freya.sequence-task.v1"
MODEL_SCHEMA = "freya.sequence-task.v2"
CANCELLABLE_SCHEMA = "freya.sequence-task.v3"
CANCELLABLE_MODEL_SCHEMA = "freya.sequence-task.v4"
CONTINUATION_SCHEMA = "freya.sequence-task.v5"
REPEATED_SCHEMA = "freya.sequence-task.v6"
REPLACEMENT_SCHEMAS = (REPLACEMENT_SCHEMA, REPEATED_REPLACEMENT_SCHEMA)
ALL_REPLACEMENT_SCHEMAS = (*REPLACEMENT_SCHEMAS, CONTINUED_REPLACEMENT_SCHEMA)
CANCELLABLE_SCHEMAS = (CANCELLABLE_SCHEMA, CANCELLABLE_MODEL_SCHEMA, CONTINUATION_SCHEMA, REPEATED_SCHEMA, *ALL_REPLACEMENT_SCHEMAS, REPLACEMENT_CONTINUATION_SCHEMA, POST_REPLACEMENT_CONTINUATION_SCHEMA, CLAIMED_CONTINUATION_SCHEMA)
CONTINUED_SCHEMAS = (CONTINUATION_SCHEMA, REPEATED_SCHEMA, REPLACEMENT_CONTINUATION_SCHEMA, POST_REPLACEMENT_CONTINUATION_SCHEMA, CLAIMED_CONTINUATION_SCHEMA)
CHILDREN = {
    **{f"freya.brief-task.v{v}": "brief" for v in (1, 2, 3)},
    **{f"freya.json-check-task.v{v}": "check" for v in (1, 2, 3)},
    **{f"freya.github-check-task.v{v}": "github" for v in (1, 2, 3)},
}
PROFILE = {"min_steps": 2, "max_steps": 3, "max_child_runs": 3,
           "max_new_artifacts": 3, "max_artifact_bytes": 192000,
           "max_service_reads_per_run": 6, "max_subprocesses_per_run": 3,
           "max_model_calls": 0, "remote_writes": 0,
           "failure_policy": "STOP", "interruption_policy": "INSPECT_NO_RESUME",
           "output_passing": False, "automatic_rollback": False}
TRANSITIONS = {
    "PREPARED": {"STARTED"}, "STARTED": {"STEP_STARTED", "RECOVERY_REQUIRED"},
    "STEP_STARTED": {"STEP_SUCCEEDED", "FAILED", "RECOVERY_REQUIRED"},
    "STEP_SUCCEEDED": {"STEP_STARTED", "SUCCEEDED", "RECOVERY_REQUIRED"},
    "SUCCEEDED": {"RECOVERY_REQUIRED"}, "FAILED": set(), "RECOVERY_REQUIRED": set(),
}
CODES = {"INTERRUPTED_NO_AUTOMATIC_RESUME", "CHILD_ACTION_UNCERTAIN", "COMPLETED_CHILD_CHANGED"}
CANCEL_PROFILE = {**PROFILE, "cancellation": "BETWEEN_STEP_ADMISSIONS"}
CONTINUATION_PROFILE = {**CANCEL_PROFILE, "min_steps":1, "continuation":"VERIFY_PREFIX_NO_RETRY", "max_prefix_verifications":2}
REPLACEMENT_PROFILE = {**CONTINUATION_PROFILE, "continuation":"VERIFY_PREFIX_REPLACE_ONE_LOCAL", "max_replacements":1}
REPEATED_REPLACEMENT_PROFILE = {**REPLACEMENT_PROFILE, "max_replacements":2, "lineage":"VERIFY_FLAT_REPLACEMENT_SOURCES"}
CONTINUED_REPLACEMENT_PROFILE = {**REPEATED_REPLACEMENT_PROFILE, "lineage":"VERIFY_CONTINUATION_FAILURE_REMAINING_REPLACEMENT"}
REPLACEMENT_CONTINUATION_PROFILE = {**CONTINUATION_PROFILE, "continuation":"VERIFY_REPLACEMENT_LINEAGE_NO_RETRY", "max_source_sequences":4}
POST_REPLACEMENT_CONTINUATION_PROFILE = {**REPLACEMENT_CONTINUATION_PROFILE, "continuation":"VERIFY_CONTINUED_REPLACEMENT_LINEAGE_NO_RETRY", "max_replacements":2}
REPEATED_PROFILE = {**CONTINUATION_PROFILE, "continuation":"VERIFY_BOUNDED_LINEAGE_NO_RETRY", "max_source_sequences":4}
CLAIMED_CONTINUATION_PROFILE = {**REPEATED_PROFILE, "continuation":"VERIFY_CLAIMED_BOUNDED_LINEAGE_NO_RETRY", "successor_claim":"REQUIRED"}
CANCEL_TRANSITIONS = {k: set(v) for k, v in TRANSITIONS.items()}
for _state in ("PREPARED", "STARTED", "STEP_SUCCEEDED"):
    CANCEL_TRANSITIONS[_state].add("CANCELLED")
CANCEL_TRANSITIONS["CANCELLED"] = set()


def _hash(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value)


def _step(index, child):
    return {"index": index, "task_id": child["task_id"], "child_plan_hash": child["plan_hash"]}


def _journal(handle, digest, children, *, cancellable=False):
    try:
        events = _events(handle, digest, CANCEL_TRANSITIONS if cancellable else TRANSITIONS)
    except (KeyError, TypeError):
        raise TaskError("INVALID_SEQUENCE_JOURNAL") from None
    completed, active = 0, None
    for event in events:
        state, detail = event["state"], event["detail"]
        if type(event["seq"]) is not int or not isinstance(event["time"], str) or len(event["time"]) > 80:
            raise TaskError("INVALID_SEQUENCE_JOURNAL")
        if state == "STEP_STARTED":
            if active is not None or completed >= len(children) or encoded(detail) != encoded(_step(completed, children[completed])):
                raise TaskError("INVALID_SEQUENCE_STEP_RECEIPT")
            active = completed
        elif state == "STEP_SUCCEEDED":
            if active != completed or encoded(detail) != encoded(_step(completed, children[completed])):
                raise TaskError("INVALID_SEQUENCE_STEP_RECEIPT")
            completed, active = completed + 1, None
        elif state == "FAILED":
            if active != completed or encoded(detail) != encoded({**_step(completed, children[completed]), "child_status": "FAILED"}):
                raise TaskError("INVALID_SEQUENCE_STEP_RECEIPT")
        elif state == "RECOVERY_REQUIRED":
            if set(detail) != {"code"} or not isinstance(detail["code"], str) or detail["code"] not in CODES:
                raise TaskError("INVALID_SEQUENCE_JOURNAL")
        elif detail or (state == "SUCCEEDED" and (active is not None or completed != len(children))):
            raise TaskError("INVALID_SEQUENCE_JOURNAL")
    return events


def _record_sequence(handle, events, digest, state, **detail):
    _record(handle, events, digest, state, transitions=CANCEL_TRANSITIONS if state == "CANCELLED" else TRANSITIONS, **detail)


class SequenceService:
    def __init__(self, runner):
        self.runner = runner
        self.workspace = runner.brief.workspace
        self.context = runner.brief.context
        self.continuation = Continuation(self)
        self.repeated = RepeatedContinuation(self)
        self.replacement = ChildReplacement(self)
        self.repeated_replacement = RepeatedReplacement(self)
        self.replacement_continuation = ReplacementContinuation(self)
        self.continued_replacement = ContinuedReplacement(self)
        self.post_replacement_continuation = PostReplacementContinuation(self)
        self.claimed_continuation = ClaimedContinuation(self)

    def _continuation(self, plan):
        if plan["schema"] == CLAIMED_CONTINUATION_SCHEMA:
            return self.claimed_continuation
        if plan["schema"] == POST_REPLACEMENT_CONTINUATION_SCHEMA:
            return self.post_replacement_continuation
        if plan["schema"] == CONTINUED_REPLACEMENT_SCHEMA:
            return self.continued_replacement
        if plan["schema"] == REPLACEMENT_CONTINUATION_SCHEMA:
            return self.replacement_continuation
        if plan["schema"] == REPEATED_REPLACEMENT_SCHEMA:
            return self.repeated_replacement
        if plan["schema"] == REPLACEMENT_SCHEMA:
            return self.replacement
        return self.repeated if plan["schema"] == REPEATED_SCHEMA else self.continuation

    def _binding(self, backend, plan, digest):
        schema = plan["schema"]
        if CHILDREN.get(schema) == "brief":
            project = plan["request"]["project"]
        elif CHILDREN.get(schema) == "check":
            project = plan["manifest"]["project"]
        elif CHILDREN.get(schema) == "github":
            project = plan["catalog"]["project"]
        else:
            raise TaskError("SEQUENCE_CHILD_SCHEMA_REFUSED")
        if backend is not getattr(self.runner, CHILDREN[schema]) or not _text(project, 80):
            raise TaskError("SEQUENCE_CHILD_SCHEMA_REFUSED")
        return {"task_id": plan["task_id"], "plan_hash": digest, "schema": schema, "project": project}

    @contextmanager
    def _members(self, children, *, preparing=False):
        # Nonblocking leases, acquired in stable order, stay held across every
        # child action and parent receipt. No child can concurrently run/recover.
        with ExitStack() as stack:
            members = {}
            for child in sorted(children, key=lambda c: c["task_id"]):
                handle = stack.enter_context(self.workspace.task(child["task_id"]))
                if preparing:
                    raw, _ = handle.read("plan.json", MAX_PLAN_BYTES)
                    record = decode(raw) if raw is not None else None
                    schema = record.get("plan", {}).get("schema") if isinstance(record, dict) and isinstance(record.get("plan"), dict) else None
                else:
                    schema = child["schema"]
                if not isinstance(schema, str) or schema not in CHILDREN:
                    raise TaskError("SEQUENCE_CHILD_SCHEMA_REFUSED")
                backend = getattr(self.runner, CHILDREN[schema])
                plan, digest, events = backend._load(handle, child["task_id"], child["plan_hash"])
                binding = self._binding(backend, plan, digest)
                if not preparing and encoded(binding) != encoded(child):
                    raise TaskError("SEQUENCE_CHILD_BINDING_MISMATCH")
                members[child["task_id"]] = (backend, handle, binding, events[-1]["state"])
            yield [members[c["task_id"]] for c in children]

    def prepare(self, project, goal, steps, *, client=None, client_factory=None, cancellable=False):
        if type(cancellable) is not bool:
            raise TaskError("INVALID_CANCELLATION_POLICY")
        if client is not None and client_factory is not None:
            raise TaskError("INVALID_SEQUENCE_MODEL_CONFIGURATION")
        if not _text(project, 80) or not _text(goal, 2000):
            raise TaskError("INVALID_SEQUENCE_REQUEST")
        if not isinstance(steps, list) or not 2 <= len(steps) <= 3:
            raise TaskError("INVALID_SEQUENCE_STEPS")
        for step in steps:
            if not isinstance(step, dict) or set(step) != {"task_id", "plan_hash"} or not _hash(step["plan_hash"]):
                raise TaskError("INVALID_SEQUENCE_STEPS")
            self.workspace._id(step["task_id"])
        if len({c["task_id"] for c in steps}) != len(steps):
            raise TaskError("DUPLICATE_SEQUENCE_CHILD")
        with self._members(steps, preparing=True) as members:
            children = [m[2] for m in members]
            if any(m[3] != "PREPARED" for m in members):
                raise TaskError("SEQUENCE_REQUIRES_PREPARED_CHILDREN")
            canonical = children[0]["project"]
            if project.casefold() != canonical.casefold() or any(c["project"] != canonical for c in children):
                raise TaskError("SEQUENCE_PROJECT_MISMATCH")
            proposal = None
            if client is not None or client_factory is not None:
                if client is None:
                    client = client_factory()
                proposal = sequence_ordering.suggest(canonical, goal.strip(), children, client)
                for backend, child_handle, binding, _ in members:
                    current, current_hash, journal = backend._load(child_handle, binding["task_id"], binding["plan_hash"])
                    if self._binding(backend, current, current_hash) != binding or journal[-1]["state"] != "PREPARED":
                        raise TaskError("STALE_SEQUENCE_ORDER_CANDIDATES")
                if not proposal["response"]["order"]:
                    return {"status":"NEEDS_CLARIFICATION", "proposal":proposal, "model_called":True,
                            "effect":"Unverified model clarification; no sequence or action created."}
                children = [children[int(alias[4:])-1] for alias in proposal["response"]["order"]]
                sequence_ordering.validate(proposal, canonical, goal.strip(), children)
            task_id = "task-" + uuid.uuid4().hex
            plan = {"schema": SCHEMA, "task_id": task_id, "vault_root": str(self.context.root),
                    "project": canonical, "goal": goal.strip(), "children": children, "profile": dict(PROFILE)}
            if proposal is not None:
                plan.update(schema=MODEL_SCHEMA, proposal=proposal)
            if cancellable:
                plan.update(schema=CANCELLABLE_MODEL_SCHEMA if proposal is not None else CANCELLABLE_SCHEMA,
                            profile=dict(CANCEL_PROFILE))
            digest = sha256(encoded(plan))
            self.workspace.new(task_id)
            with self.workspace.task(task_id) as handle:
                handle.create("plan.json", encoded({"plan": plan, "plan_hash": digest}))
                _record_sequence(handle, [], digest, "PREPARED")
        return self._result(task_id, digest, [{"state": "PREPARED"}], plan=plan,
                            model_called=proposal is not None,
                            effect="Prepared an ordered fixed sequence; inspect the parent hash before running. No action performed.")

    def _load(self, handle, task_id, expected=None):
        plan, digest = self._load_plan(handle, task_id, expected)
        return plan, digest, _journal(handle, digest, plan["children"], cancellable=plan["schema"] in CANCELLABLE_SCHEMAS)

    def _load_plan(self, handle, task_id, expected=None):
        if expected is not None and not _hash(expected):
            raise TaskError("EXPECTED_PLAN_HASH_REQUIRED")
        raw, _ = handle.read("plan.json", MAX_PLAN_BYTES)
        record = decode(raw) if raw is not None else None
        if not isinstance(record, dict) or set(record) != {"plan", "plan_hash"}:
            raise TaskError("INVALID_TASK_PLAN")
        plan, digest = record["plan"], record["plan_hash"]
        if not isinstance(plan, dict) or not _hash(digest) or sha256(encoded(plan)) != digest or (expected is not None and expected != digest):
            raise TaskError("TASK_PLAN_HASH_MISMATCH")
        self._validate_plan(plan, task_id)
        return plan, digest

    def _validate_plan(self, plan, task_id):
        modeled = plan.get("schema") in (MODEL_SCHEMA, CANCELLABLE_MODEL_SCHEMA)
        cancellable = plan.get("schema") in CANCELLABLE_SCHEMAS
        continued = plan.get("schema") in CONTINUED_SCHEMAS
        replaced = plan.get("schema") in ALL_REPLACEMENT_SCHEMAS
        profile = CLAIMED_CONTINUATION_PROFILE if plan.get("schema") == CLAIMED_CONTINUATION_SCHEMA else POST_REPLACEMENT_CONTINUATION_PROFILE if plan.get("schema") == POST_REPLACEMENT_CONTINUATION_SCHEMA else CONTINUED_REPLACEMENT_PROFILE if plan.get("schema") == CONTINUED_REPLACEMENT_SCHEMA else REPLACEMENT_CONTINUATION_PROFILE if plan.get("schema") == REPLACEMENT_CONTINUATION_SCHEMA else REPEATED_REPLACEMENT_PROFILE if plan.get("schema") == REPEATED_REPLACEMENT_SCHEMA else REPLACEMENT_PROFILE if replaced else REPEATED_PROFILE if plan.get("schema") == REPEATED_SCHEMA else CONTINUATION_PROFILE if continued else CANCEL_PROFILE if cancellable else PROFILE
        if (set(plan) != {"schema", "task_id", "vault_root", "project", "goal", "children", "profile"} | ({"proposal"} if modeled else set()) | ({"continuation"} if continued else set()) | ({"replacement"} if replaced else set()) or
                plan["schema"] not in (SCHEMA, MODEL_SCHEMA, *CANCELLABLE_SCHEMAS) or plan["task_id"] != task_id or
                plan["vault_root"] != str(self.context.root) or encoded(plan["profile"]) != encoded(profile) or
                not _text(plan["project"], 80) or not _text(plan["goal"], 2000) or plan["goal"] != plan["goal"].strip()):
            raise TaskError("INVALID_SEQUENCE_PLAN")
        children = plan["children"]
        if not isinstance(children, list) or not (1 if continued or replaced else 2) <= len(children) <= 3:
            raise TaskError("INVALID_SEQUENCE_STEPS")
        for child in children:
            if (not isinstance(child, dict) or set(child) != {"task_id", "plan_hash", "schema", "project"} or
                    not _hash(child["plan_hash"]) or not isinstance(child["schema"], str) or child["schema"] not in CHILDREN or
                    child["project"] != plan["project"] or child["task_id"] == task_id):
                raise TaskError("INVALID_SEQUENCE_CHILD")
            self.workspace._id(child["task_id"])
        if len({c["task_id"] for c in children}) != len(children):
            raise TaskError("DUPLICATE_SEQUENCE_CHILD")
        if modeled:
            sequence_ordering.validate(plan["proposal"], plan["project"], plan["goal"], children)
        if continued or replaced:
            self._continuation(plan).validate(plan)
        return plan

    @contextmanager
    def _execution_members(self, plan):
        if plan["schema"] in (*CONTINUED_SCHEMAS, *ALL_REPLACEMENT_SCHEMAS):
            with self._continuation(plan).members(plan) as (members, _):
                yield members
        else:
            with self._members(plan["children"]) as members:
                yield members

    def _replay_members(self, plan):
        receipt = plan.get("replacement") if plan["schema"] in ALL_REPLACEMENT_SCHEMAS else plan.get("continuation")
        prefix = [p["child"] for p in receipt["prefix"]] if receipt is not None else []
        return self._members(prefix + plan["children"])

    def _cancel_request(self, handle, task_id, digest):
        raw, _ = handle.read("cancel.json", 4096)
        expected = {"schema": "freya.sequence-cancel.v1", "task_id": task_id, "plan_hash": digest}
        if raw is not None and encoded(decode(raw)) != encoded(expected):
            raise TaskError("INVALID_SEQUENCE_CANCEL_REQUEST")
        return raw is not None

    def cancel(self, task_id, expected_plan):
        if expected_plan is None:
            raise TaskError("EXPECTED_PLAN_HASH_REQUIRED")
        with self.workspace.task(task_id, control=True) as handle:
            plan, digest = self._load_plan(handle, task_id, expected_plan)
            if plan["schema"] not in CANCELLABLE_SCHEMAS:
                raise TaskError("SEQUENCE_NOT_CANCELLABLE")
            existed = self._cancel_request(handle, task_id, digest)
            if not existed:
                handle.create("cancel.json", encoded({"schema":"freya.sequence-cancel.v1", "task_id":task_id, "plan_hash":digest}))
            return {"task_id":task_id, "plan_hash":digest, "status":"CANCEL_REQUESTED", "replayed":existed,
                    "effect":"Request recorded; an admitted child may finish. Inspect the sequence for its outcome.",
                    "canonical_operations":0, "model_called":False}

    def _admit(self, handle, plan, digest, events, index=None, child=None):
        if plan["schema"] not in CANCELLABLE_SCHEMAS:
            if child is not None:
                _record_sequence(handle, events, digest, "STEP_STARTED", **_step(index, child))
            return True
        with self.workspace.task(plan["task_id"], control=True) as control:
            if self._cancel_request(control, plan["task_id"], digest):
                _record_sequence(handle, events, digest, "CANCELLED")
                return False
            if child is not None:
                _record_sequence(handle, events, digest, "STEP_STARTED", **_step(index, child))
            return True

    def _result(self, task_id, digest, journal, **extra):
        return {"task_id": task_id, "plan_hash": digest, "status": journal[-1]["state"],
                "authority": "ORDERED_FIXED_TASK_RESULTS_ONLY", "canonical_operations": 0,
                "remote_writes": 0, "model_called": False,
                "completed_steps": sum(e["state"] == "STEP_SUCCEEDED" for e in journal),
                "receipt": journal[-1].get("detail", {}), **extra}

    def _continuation_claim(self, control, snapshot, schema):
        legacy = (SCHEMA, MODEL_SCHEMA, CANCELLABLE_SCHEMA, CANCELLABLE_MODEL_SCHEMA, CONTINUATION_SCHEMA, REPEATED_SCHEMA, CLAIMED_CONTINUATION_SCHEMA)
        guard = self.claimed_continuation if schema in legacy else self.replacement_continuation
        return guard.claim(control, snapshot)

    def inspect(self, task_id):
        with self.workspace.task(task_id) as handle:
            plan, digest, events = self._load(handle, task_id)
            cancellation = None
            with self.workspace.task(task_id, control=True) as control:
                if plan["schema"] in CANCELLABLE_SCHEMAS:
                    cancellation = self._cancel_request(control, task_id, digest)
                raw, _ = control.read("cancel.json", 4096)
                snapshot = {"task_id": task_id, "plan_hash": digest, "journal_hash": sha256(encoded(events)),
                            "cancel_sha256": sha256(raw) if raw is not None else None}
                successor = self.replacement.claim(control, snapshot, plan["project"])
                continued_successor = self._continuation_claim(control, snapshot, plan["schema"])
            return self._result(task_id, digest, events, plan=plan, events=events,
                                journal_hash=sha256(encoded(events)),
                                cancellation_requested=cancellation, replacement_successor=successor, continuation_successor=continued_successor,
                                child_freshness="NOT_CHECKED",
                                recovery="Inspect children individually; parent recovery cannot remove outputs or resume work.")

    def reconcile(self, task_id):
        """Inspect durable restart state without actions, freshness reads or writes."""
        with self.workspace.task(task_id) as handle, ExitStack() as stack:
            plan, digest, events = self._load(handle, task_id)
            cancellation = None
            if plan["schema"] in CANCELLABLE_SCHEMAS:
                control = stack.enter_context(self.workspace.task(task_id, control=True))
                cancellation = self._cancel_request(control, task_id, digest)
            members = stack.enter_context(self._replay_members(plan))
            states = [m[3] for m in members]
            count = 0
            while count < len(states) and states[count] == "SUCCEEDED":
                count += 1
            certain = all(s == "PREPARED" for s in states[count:])
            state = events[-1]["state"]
            if state == "SUCCEEDED":
                next_step = "HISTORICAL_SUCCESS_NOT_REVERIFIED"
            elif state in {"STARTED", "STEP_STARTED", "STEP_SUCCEEDED"}:
                next_step = "INTERRUPTED_PARENT_NEEDS_RECORDING"
            elif plan["schema"] in ALL_REPLACEMENT_SCHEMAS and state in {"FAILED", "RECOVERY_REQUIRED", "CANCELLED"}:
                next_step = "REPLACEMENT_REVIEW_REQUIRED"
            elif state == "CANCELLED" or (state == "RECOVERY_REQUIRED" and
                    events[-1]["detail"].get("code") == "INTERRUPTED_NO_AUTOMATIC_RESUME"):
                next_step = ("CHILD_RECOVERY_REVIEW_REQUIRED" if not certain else
                             "NO_UNTOUCHED_WORK" if count == len(states) else "CONTINUATION_PREVIEW_AVAILABLE")
            elif state == "PREPARED":
                next_step = "CANCEL_REQUEST_PENDING" if cancellation else "PREPARED_NOT_STARTED"
            else:
                next_step = "MANUAL_RECOVERY_REVIEW"
            replacement_continuation = None
            if plan["schema"] in (*REPLACEMENT_SCHEMAS, REPLACEMENT_CONTINUATION_SCHEMA):
                safely_stopped = (state == "CANCELLED" and cancellation) or (state == "RECOVERY_REQUIRED" and
                    events[-1]["detail"].get("code") == "INTERRUPTED_NO_AUTOMATIC_RESUME")
                prefix = plan["replacement"]["prefix"] if plan["schema"] in REPLACEMENT_SCHEMAS else plan["continuation"]["prefix"]
                completed = sum(e["state"] == "STEP_SUCCEEDED" for e in events)
                admitted = sum(e["state"] == "STEP_STARTED" for e in events) > completed
                attested = count - len(prefix) in ({completed, completed + 1} if admitted else {completed})
                depth_available = plan["schema"] != REPLACEMENT_CONTINUATION_SCHEMA or len(plan["continuation"]["sources"]) < 4
                replacement_continuation = ("NO_UNTOUCHED_WORK" if safely_stopped and count == len(states) else
                    "DEPTH_LIMIT_REACHED" if safely_stopped and not depth_available else
                    "PREVIEW_AVAILABLE_NOT_VERIFIED" if safely_stopped and certain and attested else "REVIEW_REQUIRED")
                if plan["schema"] == REPLACEMENT_CONTINUATION_SCHEMA and safely_stopped:
                    if replacement_continuation == "PREVIEW_AVAILABLE_NOT_VERIFIED":
                        next_step = "REPLACEMENT_CONTINUATION_PREVIEW_AVAILABLE"
                    elif replacement_continuation == "DEPTH_LIMIT_REACHED":
                        next_step = "CONTINUATION_DEPTH_LIMIT_REACHED"
            post_replacement_continuation = None
            if plan["schema"] in (CONTINUED_REPLACEMENT_SCHEMA, POST_REPLACEMENT_CONTINUATION_SCHEMA):
                safely_stopped = (state == "CANCELLED" and cancellation) or (state == "RECOVERY_REQUIRED" and
                    events[-1]["detail"].get("code") == "INTERRUPTED_NO_AUTOMATIC_RESUME")
                receipt = plan["replacement"] if plan["schema"] == CONTINUED_REPLACEMENT_SCHEMA else plan["continuation"]
                completed = sum(e["state"] == "STEP_SUCCEEDED" for e in events)
                admitted = sum(e["state"] == "STEP_STARTED" for e in events) > completed
                attested = count - len(receipt["prefix"]) in ({completed, completed + 1} if admitted else {completed})
                depth = (len(receipt["continuation_sources"]) if plan["schema"] == CONTINUED_REPLACEMENT_SCHEMA else
                         len(receipt["prior_sources"]) + len(receipt["sources"]))
                post_replacement_continuation = ("NO_UNTOUCHED_WORK" if safely_stopped and count == len(states) else
                    "DEPTH_LIMIT_REACHED" if safely_stopped and depth >= 4 else
                    "PREVIEW_AVAILABLE_NOT_VERIFIED" if safely_stopped and certain and attested else "REVIEW_REQUIRED")
                if safely_stopped:
                    next_step = ("POST_REPLACEMENT_CONTINUATION_PREVIEW_AVAILABLE" if post_replacement_continuation == "PREVIEW_AVAILABLE_NOT_VERIFIED" else
                                 "CONTINUATION_DEPTH_LIMIT_REACHED" if post_replacement_continuation == "DEPTH_LIMIT_REACHED" else
                                 "NO_UNTOUCHED_WORK" if post_replacement_continuation == "NO_UNTOUCHED_WORK" else "CHILD_RECOVERY_REVIEW_REQUIRED")
            claimed_continuation = None
            if plan["schema"] in (SCHEMA, MODEL_SCHEMA, CANCELLABLE_SCHEMA, CANCELLABLE_MODEL_SCHEMA, CONTINUATION_SCHEMA, REPEATED_SCHEMA, CLAIMED_CONTINUATION_SCHEMA):
                if plan["schema"] not in CANCELLABLE_SCHEMAS:
                    control = stack.enter_context(self.workspace.task(task_id, control=True))
                raw,_ = control.read("cancel.json",4096)
                snapshot = {"task_id":task_id,"plan_hash":digest,"journal_hash":sha256(encoded(events)),
                            "cancel_sha256":sha256(raw) if raw is not None else None}
                claim = self.claimed_continuation.claim(control,snapshot)
                prefix = plan.get("continuation",{}).get("prefix",[])
                completed = sum(e["state"] == "STEP_SUCCEEDED" for e in events)
                admitted = sum(e["state"] == "STEP_STARTED" for e in events) > completed
                attested = count - len(prefix) in ({completed,completed + 1} if admitted else {completed})
                safely_stopped = (state == "CANCELLED" and cancellation) or (state == "RECOVERY_REQUIRED" and
                    events[-1]["detail"].get("code") == "INTERRUPTED_NO_AUTOMATIC_RESUME")
                if plan["schema"] not in CANCELLABLE_SCHEMAS and raw is not None:
                    safely_stopped = False
                depth = len(self.claimed_continuation._previous(plan))
                claimed_continuation = ("SUCCESSOR_ALREADY_PUBLISHED" if claim is not None else
                    "NO_UNTOUCHED_WORK" if safely_stopped and count == len(states) else
                    "DEPTH_LIMIT_REACHED" if safely_stopped and depth >= 4 else
                    "PREVIEW_AVAILABLE_NOT_VERIFIED" if safely_stopped and certain and attested else "REVIEW_REQUIRED")
                if plan["schema"] == CLAIMED_CONTINUATION_SCHEMA and safely_stopped:
                    next_step = ("CLAIMED_SUCCESSOR_INSPECTION_REQUIRED" if claim is not None else
                                 "CLAIMED_CONTINUATION_PREVIEW_AVAILABLE" if claimed_continuation == "PREVIEW_AVAILABLE_NOT_VERIFIED" else
                                 "CONTINUATION_DEPTH_LIMIT_REACHED" if claimed_continuation == "DEPTH_LIMIT_REACHED" else
                                 "NO_UNTOUCHED_WORK" if claimed_continuation == "NO_UNTOUCHED_WORK" else "CHILD_RECOVERY_REVIEW_REQUIRED")
            return self._result(task_id, digest, events, authority="INSPECTION_ONLY",
                journal_hash=sha256(encoded(events)), cancellation_requested=cancellation,
                children=[{**m[2], "status": m[3]} for m in members], next_step=next_step,
                replacement_continuation=replacement_continuation, post_replacement_continuation=post_replacement_continuation, claimed_continuation=claimed_continuation,
                source_freshness="NOT_CHECKED", lineage_validation="NOT_CHECKED", artifact_integrity="NOT_CHECKED",
                effect="Read-only restart inspection; preview and verification are required before new work.")

    def run(self, task_id, expected_plan):
        if expected_plan is None:
            raise TaskError("EXPECTED_PLAN_HASH_REQUIRED")
        with self.workspace.task(task_id) as handle:
            return self._run_locked(handle, task_id, expected_plan)

    def _run_locked(self, handle, task_id, expected_plan):
        if expected_plan is None:
            raise TaskError("EXPECTED_PLAN_HASH_REQUIRED")
        plan, digest, events = self._load(handle, task_id, expected_plan)
        state = events[-1]["state"]
        if state in {"STARTED", "STEP_STARTED", "STEP_SUCCEEDED"}:
            _record_sequence(handle, events, digest, "RECOVERY_REQUIRED", code="INTERRUPTED_NO_AUTOMATIC_RESUME")
            return self._result(task_id, digest, events)
        if state in {"FAILED", "RECOVERY_REQUIRED", "CANCELLED"}:
            return self._result(task_id, digest, events, replayed=True, child_freshness="NOT_RECHECKED")
        if state == "SUCCEEDED":
            try:
                with self._replay_members(plan) as members:
                    if any(m[3] != "SUCCEEDED" for m in members):
                        raise TaskError("SEQUENCE_CHILD_NOT_SUCCEEDED")
                    for backend, child_handle, child, _ in members:
                        result = backend._run_locked(child_handle, child["task_id"], child["plan_hash"])
                        if result["status"] != "SUCCEEDED" or not result.get("replayed"):
                            raise TaskError("SEQUENCE_CHILD_CHANGED")
            except Exception as exc:
                if isinstance(exc, TaskError) and str(exc) == "TASK_BUSY":
                    raise
                _record_sequence(handle, events, digest, "RECOVERY_REQUIRED", code="COMPLETED_CHILD_CHANGED")
            return self._result(task_id, digest, events, replayed=True, child_freshness="NOT_RECHECKED")
        if not self._admit(handle, plan, digest, events):
            return self._result(task_id, digest, events, replayed=False)
        with self._execution_members(plan) as members:
            if any(m[3] != "PREPARED" for m in members):
                raise TaskError("SEQUENCE_REQUIRES_PREPARED_CHILDREN")
            _record_sequence(handle, events, digest, "STARTED")
            for index, (backend, child_handle, child, _) in enumerate(members):
                if not self._admit(handle, plan, digest, events, index, child):
                    break
                try:
                    result = backend._run_locked(child_handle, child["task_id"], child["plan_hash"])
                    if result["status"] == "FAILED":
                        _record_sequence(handle, events, digest, "FAILED", **_step(index, child), child_status="FAILED")
                        break
                    if result["status"] != "SUCCEEDED" or result.get("replayed") is not False:
                        raise TaskError("SEQUENCE_CHILD_UNCERTAIN")
                except Exception:
                    _record_sequence(handle, events, digest, "RECOVERY_REQUIRED", code="CHILD_ACTION_UNCERTAIN")
                    break
                _record_sequence(handle, events, digest, "STEP_SUCCEEDED", **_step(index, child))
            else:
                _record_sequence(handle, events, digest, "SUCCEEDED")
        return self._result(task_id, digest, events, replayed=False)

    def verify(self, task_id):
        with self.workspace.task(task_id) as handle:
            return self._verify_locked(handle, task_id)

    def _verify_locked(self, handle, task_id):
        plan, digest, events = self._load(handle, task_id)
        if events[-1]["state"] != "SUCCEEDED":
            raise TaskError("SEQUENCE_NOT_SUCCEEDED")
        if plan["schema"] in (*CONTINUED_SCHEMAS, *ALL_REPLACEMENT_SCHEMAS):
            return self._result(task_id, digest, events, verification=self._continuation(plan).verify(plan),
                                effect="Read-only prefix and suffix verification; all journals unchanged.")
        checks = []
        with self._members(plan["children"]) as members:
            if any(m[3] != "SUCCEEDED" for m in members):
                raise TaskError("SEQUENCE_CHILD_NOT_SUCCEEDED")
            for backend, child_handle, child, _ in members:
                result = backend._verify_locked(child_handle, child["task_id"])
                if result["status"] != "SUCCEEDED" or result["plan_hash"] != child["plan_hash"] or result["task_id"] != child["task_id"]:
                    raise TaskError("SEQUENCE_CHILD_NOT_SUCCEEDED")
                checks.append({"task_id": child["task_id"], "plan_hash": child["plan_hash"], "verification": result["verification"]})
        return self._result(task_id, digest, events, verification=checks,
                            effect="Read-only child verification; sequence journal unchanged.")

    def recover(self, task_id, expected_plan):
        if expected_plan is None:
            raise TaskError("EXPECTED_PLAN_HASH_REQUIRED")
        with self.workspace.task(task_id) as handle:
            self._load(handle, task_id, expected_plan)
        raise TaskError("SEQUENCE_INSPECT_AND_RECOVER_CHILDREN_INDIVIDUALLY_NO_RESUME")
