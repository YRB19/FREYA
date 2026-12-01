"""Preview structured conversation evidence without DB, MCP or model calls."""
import argparse
import hashlib
import json
from pathlib import Path

from .conversations import parse_conversation, ConversationError, MAX_BYTES, ROLES, explicit_statement


def main(argv=None):
    parser = argparse.ArgumentParser(description="Preview redacted structured chat evidence; never imports or approves it")
    parser.add_argument("chat_file")
    parser.add_argument("--role", choices=sorted(ROLES))
    parser.add_argument("--message-id")
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--offset", type=int, default=0)
    args = parser.parse_args(argv)
    try:
        if not 1 <= args.limit <= 200 or args.offset < 0:
            raise ConversationError("limit must be 1..200 and offset nonnegative")
        try:
            with Path(args.chat_file).open("rb") as f:
                data = f.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise ValueError()
            content = data.decode("utf-8")
        except (OSError, ValueError, UnicodeError):
            raise ConversationError("chat must be readable UTF-8 JSON of at most 500000 bytes") from None
        model = parse_conversation(content, Path(args.chat_file).name, hashlib.sha256(data).hexdigest())
        messages = [dict(m, confirmation_eligible=any(explicit_statement(m, b) for b in m["blocks"]))
                    for m in model["messages"] if (not args.role or m["role"] == args.role)
                    and (not args.message_id or m["id"] == args.message_id)]
        result = {**model, "messages": messages[args.offset:args.offset + args.limit],
                  "total": len(messages), "limit": args.limit, "offset": args.offset,
                  "effect": "Preview only; role metadata is not authenticated and no decision is approved."}
        print(json.dumps(result, indent=2))
        return 0
    except ConversationError as exc:
        print(json.dumps({"error": str(exc)}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
