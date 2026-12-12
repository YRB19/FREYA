"""A private second brain session alongside one explicitly selected project."""
import argparse
import json
import os
from pathlib import Path
import stat

from .config import data_dir, vault_root
from .model_client import ReasoningError
from .reasoning import ResponseValidationError
from .second_brain import SecondBrain, BrainError, DOCUMENTATION_QUESTION, _separate
from .task_tools import TaskError, decode, encoded

DOC_QUESTION = DOCUMENTATION_QUESTION


def _client(args, brain):
    if args.config is None: raise BrainError("ASK_REQUIRES_EXPLICIT_MODEL_CONFIG")
    from .openai_provider import OpenAIClient, OpenAIConfig
    fd = os.open(args.config, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode): raise BrainError("INVALID_MODEL_CONFIG")
        raw = stream.read(8001)
    if len(raw) > 8000: raise BrainError("INVALID_MODEL_CONFIG")
    config = OpenAIConfig(**decode(raw))
    kwargs = {}
    if args.budget_dir is not None:
        from .planning_budget import PlanningBudget
        for root in (brain.root, vault_root(), data_dir(), data_dir().parent / 'recovery'):
            _separate(args.budget_dir.expanduser().absolute(), root)
        kwargs['budget'] = PlanningBudget(args.budget_dir, brain.root)
    return OpenAIClient(config, **kwargs)


def _print(value):
    body = encoded(value)
    if len(body) > 256000: raise BrainError("BRAIN_OUTPUT_BYTE_LIMIT")
    print(body.decode(), flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', type=Path, required=True,
                        help='Private session directory outside project, production vault and data')
    commands = parser.add_subparsers(dest='command', required=True)
    init = commands.add_parser('init', help='Bind a project folder; create only private session records')
    init.add_argument('--project-root', type=Path, required=True)
    init.add_argument('--name', required=True)
    init.add_argument('--purpose', default='')
    init.add_argument('--include', action='append', help='Explicit relative file/directory scope; repeat up to 32 times')
    commands.add_parser('refresh', help='Observe current source text and save changes privately')
    commands.add_parser('status', help='Compare current context without publishing a snapshot')
    note = commands.add_parser('note', help='Remember explicit supplied project context')
    note.add_argument('text')
    watch = commands.add_parser('watch', help='Finite foreground source observation; no model calls')
    watch.add_argument('--polls', type=int, default=20)
    watch.add_argument('--interval', type=int, default=3)
    watch.add_argument('--draft-doc', action='store_true', help='Refresh private offline documentation drafts as context changes')
    for name in ('ask', 'draft-doc'):
        command = commands.add_parser(name)
        if name == 'ask': command.add_argument('question')
        command.add_argument('--ask', action='store_true', help='Explicitly send selected source excerpts to OpenAI')
        command.add_argument('--config', type=Path, help='Explicit model, rates, tokens, timeout and cost ceiling')
        command.add_argument('--budget-dir', type=Path, help='Optional existing private shared planning ledger')
    show = commands.add_parser('show'); show.add_argument('record_id')
    verify = commands.add_parser('verify'); verify.add_argument('draft_id')
    args = parser.parse_args(argv)
    try:
        if args.command == 'init':
            brain = SecondBrain.initialize(args.workspace, args.project_root, args.name, args.purpose, includes=args.include)
            result = {**brain.status(), 'status': 'INITIALIZED',
                      'effect': 'Private session only; no project write, production registration or service activation.'}
        else:
            brain = SecondBrain(args.workspace)
            if args.command == 'refresh': result = brain.refresh()
            elif args.command == 'status': result = brain.status()
            elif args.command == 'note': result = brain.note(args.text)
            elif args.command == 'show': result = brain.show(args.record_id)
            elif args.command == 'verify': result = brain.verify(args.draft_id)
            elif args.command == 'watch': result = brain.watch(polls=args.polls, interval=args.interval, draft_docs=args.draft_doc, on_update=_print)
            else:
                if args.budget_dir is not None and not args.ask: raise BrainError("BUDGET_REQUIRES_EXPLICIT_ASK")
                packet = brain.prepare(args.question if args.command == 'ask' else DOC_QUESTION,
                                       documentation=args.command == 'draft-doc')
                advice = None
                if args.ask:
                    advice = brain.advise(packet, _client(args, brain) if packet['evidence'] else None)
                    if advice['status'] == 'STALE_DURING_ADVICE': _print(advice); return 2
                if args.command == 'draft-doc': result = brain.draft(packet, advice_id=advice.get('advice_id') if advice else None)
                else: result = advice or {'status': 'PREVIEW', 'packet': packet, 'model_called': False}
        _print(result)
        return 2 if result.get('status') in {'STALE', 'OBSERVATION_INCOMPLETE'} else 0
    except (BrainError, TaskError) as exc: _print({'error': str(exc)})
    except ResponseValidationError as exc:
        _print({'error': 'MODEL_RESPONSE_VALIDATION_FAILED', 'failure_kind': exc.failure_kind,
                'model_called': True,
                'effect': 'Completed model response withheld. No automatic retry or new advice/draft publication.'})
    except ReasoningError:
        _print({'error': 'MODEL_REQUEST_FAILED_DETAILS_WITHHELD', 'effect': 'No automatic retry; inspect configuration and budget.'})
    except KeyboardInterrupt:
        _print({'status': 'STOPPED', 'effect': 'Observation stopped; project files unchanged.'})
        return 130
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError, RecursionError):
        _print({'error': 'SECOND_BRAIN_UNAVAILABLE_DETAILS_WITHHELD'})
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
