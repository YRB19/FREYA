"""Prepare, run, inspect, verify or recover a fixed project task."""
import argparse
import json
from pathlib import Path
import sqlite3

from .config import state_db, vault_root
from .model_client import ReasoningError
from .openai_provider import OpenAIClient, OpenAIConfig
from .project_context import ContextError
from .projects import ProjectError
from .review import _redact
from .task_tools import TaskError
from .task_runner import TaskRunner


def _client(path, budget_dir=None, vault=None):
    if path is None:
        raise TaskError("ASK_REQUIRES_MODEL_CONFIG")
    try:
        with path.open("rb") as stream:
            raw = stream.read(8001)
        if len(raw) > 8000:
            raise ValueError()
        config = OpenAIConfig(**json.loads(raw))
    except (OSError, ValueError, TypeError, RecursionError):
        raise TaskError("INVALID_OPENAI_MODEL_CONFIG") from None
    kwargs = {}
    if budget_dir is not None:
        from .planning_budget import PlanningBudget
        kwargs['budget'] = PlanningBudget(budget_dir, vault)
    return OpenAIClient(config, **kwargs)


def _configured_client(args):
    if args.budget_dir is None:
        return _client(args.config)
    return _client(args.config, args.budget_dir, args.vault_root)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db-path", default=str(state_db()))
    parser.add_argument("--vault-root", default=str(vault_root()))
    parser.add_argument("--task-dir", type=Path, required=True, help="Private task workspace outside the source vault")
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare", help="Save an exact artifact preview; does not create the artifact")
    prepare.add_argument("project")
    prepare.add_argument("goal")
    prepare.add_argument("--query", required=True)
    prepare.add_argument("--limit", type=int, default=20)
    prepare.add_argument("--ask", action="store_true", help="Explicitly draft with OpenAI; source excerpts are the offline default")
    prepare.add_argument("--config", type=Path)
    prepare.add_argument("--budget-dir", type=Path, help="Initialized shared planning ledger; opt-in with --ask")
    check = commands.add_parser("prepare-check", help="Preview a fixed JSON check of explicitly registered repository files")
    check.add_argument("project")
    check.add_argument("--file", action="append", required=True, dest="files", help="Vault-relative JSON path (repeatable)")
    github = commands.add_parser("prepare-github", help="Offline preview of a public GitHub Actions run-attempt check")
    github.add_argument("project")
    github.add_argument("--repository", required=True, help="Explicit public owner/repository")
    github.add_argument("--run-id", required=True, type=int)
    github.add_argument("--attempt", required=True, type=int)
    github.add_argument("--head-sha", required=True, help="Exact 40-character commit SHA expected from the service")
    goal = commands.add_parser("prepare-goal", help="Select one fixed task within explicitly allowed capabilities and inputs")
    goal.add_argument("project")
    goal.add_argument("goal")
    goal.add_argument("--allow", choices=("brief", "json-check", "github-check"), action="append", required=True, dest="allowed")
    goal.add_argument("--query", help="Literal evidence query for an allowed brief")
    goal.add_argument("--limit", type=int, default=20)
    goal.add_argument("--file", action="append", dest="files", help="Explicit JSON path for an allowed check (repeatable)")
    goal.add_argument("--repository", help="Explicit public owner/repository for an allowed GitHub check")
    goal.add_argument("--run-id", type=int)
    goal.add_argument("--attempt", type=int)
    goal.add_argument("--head-sha", help="Expected commit for an allowed GitHub check")
    choice = goal.add_mutually_exclusive_group()
    choice.add_argument("--select", choices=("brief", "json-check", "github-check"), help="Choose an allowed capability without a model")
    choice.add_argument("--ask", action="store_true", help="Opt in to bounded OpenAI capability selection")
    goal.add_argument("--config", type=Path)
    goal.add_argument("--budget-dir", type=Path, help="Initialized shared planning ledger; opt-in with --ask")
    sequence = commands.add_parser("prepare-sequence", help="Preview two or three ordered prepared tasks at their exact inspected hashes")
    sequence.add_argument("project")
    sequence.add_argument("goal")
    sequence.add_argument("--step", nargs=2, action="append", required=True, metavar=("TASK_ID", "PLAN_HASH"))
    sequence.add_argument("--ask", action="store_true", help="Opt into one bounded OpenAI proposal of candidate order")
    sequence.add_argument("--config", type=Path)
    sequence.add_argument("--budget-dir", type=Path, help="Initialized shared planning ledger; opt-in with --ask")
    sequence.add_argument("--cancellable", action="store_true", help="Enable cooperative cancellation between child admissions")
    continuation = commands.add_parser("prepare-continuation", help="Verify stopped sequence prefix and preview untouched suffix")
    continuation.add_argument("task_id")
    continuation.add_argument("--expected-plan", required=True)
    continuation.add_argument("--expected-journal", required=True, help="Journal hash from source sequence inspection")
    continuation_policy = continuation.add_mutually_exclusive_group()
    continuation_policy.add_argument("--claimed", action="store_true", help="Bind one immutable successor for original/v5/v6/v12 sources within four total sources")
    continuation_policy.add_argument("--continued-replacement", action="store_true", help="Continue a safely stopped continued replacement within the original four-source allowance")
    continuation_policy.add_argument("--replacement-aware", action="store_true", help="Continue a safely stopped v7/v8/v9 chain with full replacement history")
    continuation_policy.add_argument("--repeatable", action="store_true", help="Bind up to four stopped source sequences in a new continuation")
    retry = commands.add_parser("prepare-retry", help="Offline preview of one bounded eligible GitHub check retry")
    retry.add_argument("task_id")
    retry.add_argument("--expected-plan", required=True)
    retry.add_argument("--expected-journal", required=True, help="Journal hash from source service inspection")
    replacement = commands.add_parser("prepare-replacement", help="Preview one inspected local replacement in an original stopped sequence")
    replacement_policy = replacement.add_mutually_exclusive_group()
    replacement_policy.add_argument("--continued", action="store_true", help="Use the remaining replacement after an admitted failed v9 child")
    replacement_policy.add_argument("--repeatable", action="store_true", help="Bind at most two local replacement hops, including prior v7 work")
    replacement.add_argument("task_id")
    replacement.add_argument("--expected-plan", required=True)
    replacement.add_argument("--expected-journal", required=True)
    replacement.add_argument("--replacement", nargs=2, required=True, metavar=("TASK_ID", "PLAN_HASH"))
    restart = commands.add_parser("prepare-restart", help="Preview up to three explicit stopped chains; run publishes continuations only")
    restart.add_argument("--source", nargs=3, action="append", required=True, metavar=("TASK_ID", "PLAN_HASH", "JOURNAL_HASH"))
    execution = commands.add_parser("prepare-execution", help="Preview execution of up to three inspected continuation successors; interruptions require inspection")
    execution.add_argument("--target", nargs=3, action="append", required=True, metavar=("TASK_ID", "PLAN_HASH", "JOURNAL_HASH"))
    execution.add_argument("--max-seconds", type=int, help="Opt into a 1–3600 second monotonic budget for new target admissions; admitted targets may finish")
    execution.add_argument("--priority", type=int, action="append", help="0–9, higher first; repeat once per target in input order, requires --max-seconds; omitted priorities default to zero")
    report = commands.add_parser("report-queues", help="Read historical status of 1–10 explicit execution queues; does not verify or run targets")
    report.add_argument("--queue", action="append", required=True, dest="queues", help="Explicit execution-queue ID (repeatable, unique)")
    for command in ("show", "verify", "run", "recover", "cancel", "reconcile"):
        child = commands.add_parser(command)
        child.add_argument("task_id")
        if command in {"run", "recover", "cancel"}:
            child.add_argument("--expected-plan", required=True, help="Plan hash from the inspected preview")
    args = parser.parse_args(argv)
    try:
        service = TaskRunner(args.db_path, args.vault_root, args.task_dir,
                             create_workspace=args.command in {"prepare", "prepare-check", "prepare-goal", "prepare-github", "prepare-sequence", "prepare-continuation", "prepare-retry", "prepare-replacement", "prepare-restart", "prepare-execution"})
        if args.command == "prepare":
            result = service.prepare(args.project, args.goal, args.query, limit=args.limit,
                                     client_factory=(lambda: _configured_client(args)) if args.ask else None)
        elif args.command == "prepare-check":
            result = service.prepare_check(args.project, args.files)
        elif args.command == "prepare-github":
            result = service.prepare_github(args.project, args.repository, args.run_id, args.attempt, args.head_sha)
        elif args.command == "prepare-sequence":
            result = service.prepare_sequence(args.project, args.goal,
                [{"task_id": child, "plan_hash": digest} for child, digest in args.step],
                client_factory=(lambda: _configured_client(args)) if args.ask else None, cancellable=args.cancellable)
        elif args.command == "prepare-continuation":
            result = service.prepare_continuation(args.task_id, args.expected_plan, args.expected_journal, repeatable=args.repeatable, replacement_aware=args.replacement_aware, continued_replacement=args.continued_replacement, claimed=args.claimed)
        elif args.command == "prepare-replacement":
            result = service.prepare_replacement(args.task_id, args.expected_plan, args.expected_journal,
                dict(zip(("task_id", "plan_hash"), args.replacement)), repeatable=args.repeatable, continued=args.continued)
        elif args.command == "prepare-restart":
            result = service.prepare_restart([dict(zip(("task_id","plan_hash","journal_hash"),source)) for source in args.source])
        elif args.command == "prepare-execution":
            result = service.prepare_execution([dict(zip(("task_id","plan_hash","journal_hash"),target)) for target in args.target],priorities=args.priority,max_seconds=args.max_seconds)
        elif args.command == "prepare-retry":
            result = service.prepare_retry(args.task_id, args.expected_plan, args.expected_journal)
        elif args.command == "prepare-goal":
            github_scope = {"repository": args.repository, "run_id": args.run_id, "attempt": args.attempt, "head_sha": args.head_sha}
            result = service.prepare_goal(args.project, args.goal, args.allowed, query=args.query, paths=args.files,
                                         github=github_scope if any(v is not None for v in github_scope.values()) else None,
                                         limit=args.limit, select=args.select,
                                         client_factory=(lambda: _configured_client(args)) if args.ask else None)
        elif args.command == "report-queues":
            result = service.report_queues(args.queues)
        elif args.command == "show":
            result = service.inspect(args.task_id)
        elif args.command == "reconcile":
            result = service.reconcile(args.task_id)
        elif args.command == "verify":
            result = service.verify(args.task_id)
        elif args.command == "run":
            result = service.run(args.task_id, args.expected_plan)
        elif args.command == "cancel":
            result = service.cancel(args.task_id, args.expected_plan)
        else:
            result = service.recover(args.task_id, args.expected_plan)
        print(json.dumps(_redact(result), indent=2))
        if args.command == "report-queues" and result["status"] != "REPORTED":
            return 2
        if args.command in {"prepare-goal", "prepare-sequence", "prepare-retry", "prepare-replacement", "prepare-continuation", "prepare-restart", "prepare-execution"} and result["status"] != "PREPARED":
            return 2
        if args.command in {"run", "verify"} and result["status"] != "SUCCEEDED":
            return 2
        return 0
    except (TaskError, ReasoningError, ContextError, ProjectError) as exc:
        print(json.dumps({"error": str(exc)}))
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, AttributeError, RuntimeError, RecursionError):
        print(json.dumps({"error": "task unavailable; inspect the private task workspace; no automatic replay; details withheld"}))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
