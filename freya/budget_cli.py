"""Initialize or inspect an explicit shared model planning budget."""
import argparse
import json
from pathlib import Path

from .config import vault_root
from .planning_budget import PlanningBudget, BudgetError


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--budget-dir', type=Path, required=True, help='Private ledger outside the source vault')
    parser.add_argument('--vault-root', default=str(vault_root()))
    commands = parser.add_subparsers(dest='command', required=True)
    init = commands.add_parser('init', help='Create an immutable USD/request policy; never resets existing state')
    init.add_argument('--max-cost-usd', required=True, help='Exact decimal USD with at most nine decimal places')
    init.add_argument('--max-requests', type=int, required=True, help='1..256 reservations, including failed requests')
    commands.add_parser('show', help='Validate and inspect local reservations; no model request')
    args = parser.parse_args(argv)
    try:
        budget = PlanningBudget(args.budget_dir, args.vault_root, **(
            {'create': True, 'max_cost_usd': args.max_cost_usd, 'max_requests': args.max_requests}
            if args.command == 'init' else {}))
        print(json.dumps(budget.inspect(), indent=2))
        return 0
    except BudgetError as exc:
        print(json.dumps({'error': str(exc)}))
    except (OSError, ValueError, TypeError, RecursionError):
        print(json.dumps({'error': 'PLANNING_BUDGET_UNAVAILABLE_DETAILS_WITHHELD'}))
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
