"""Bounded, explicit conversation records. Export roles never authorize writes."""
from datetime import datetime
import json
import re

from .classifier import redact_for_extraction


SCHEMA = "freya.conversation.v1"
PARSER_VERSION = 1
MAX_BYTES = 500_000
ROLES = {"user", "assistant", "system", "tool", "unknown"}


class ConversationError(ValueError):
    pass


def is_conversation_path(path):
    return isinstance(path, str) and path.lower().endswith(".freya-chat.json")


def plan_conversation_current(store, plan):
    snapshot = plan.get("input_snapshot", {})
    row = store._conn.execute("SELECT source_file FROM plans WHERE plan_id=?", (plan.get("plan_id"),)).fetchone()
    source = row[0] if row else snapshot.get("source_file")
    if is_conversation_path(source):
        return type(snapshot.get("conversation_parser_version")) is int and snapshot["conversation_parser_version"] == PARSER_VERSION
    return "conversation_parser_version" not in snapshot


def _id(value):
    if (not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", value) or
            redact_for_extraction(value) != value):
        raise ConversationError("INVALID_IDENTIFIER")
    return value


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ConversationError("DUPLICATE_JSON_KEY")
        result[key] = value
    return result


def _timestamp(value):
    if value is None:
        return None
    try:
        if not isinstance(value, str) or len(value) > 64 or datetime.fromisoformat(value).utcoffset() is None:
            raise ValueError()
    except (ValueError, TypeError, OverflowError):
        raise ConversationError("INVALID_TIMESTAMP") from None
    return value


def _text(value, maximum):
    if (not isinstance(value, str) or len(value) > maximum or "\0" in value or
            any(0xD800 <= ord(c) <= 0xDFFF for c in value)):
        raise ConversationError("INVALID_TEXT")
    return redact_for_extraction(value)


def _nonfinite(value):
    raise ConversationError("NONFINITE_JSON")


def explicit_statement(message, block):
    """A direct user decision only. Never inherit an assistant's reply text."""
    text = block["text"]
    statement = text.strip()
    terse = re.sub(r"[^a-z ]", "", statement.casefold()).strip()
    if (message["role"] != "user" or message["intent"] != "decision" or not message["speaker"] or
            message.get("speaker_redacted") or block["type"] != "text" or block["redacted"] or
            len(message["blocks"]) != 1 or not 1 <= len(statement) <= 2000 or
            any(ord(c) < 32 or c in "\x7f\u2028\u2029" for c in statement) or
            text.startswith(("    ", "\t")) or statement.startswith((">", "\"", "'", "“", "‘")) or
            "```" in text or "~~~" in text or
            terse in {"yes", "ok", "okay", "sure", "go ahead", "do it", "agree", "agreed", "i agree",
                      "approved", "accepted", "confirmed", "sounds good", "proceed", "continue"}):
        return None
    return statement


def parse_conversation(content, source_file, source_hash):
    try:
        readable = isinstance(content, str) and len(content.encode("utf-8")) <= MAX_BYTES
    except UnicodeError:
        readable = False
    if not readable:
        raise ConversationError("UNREADABLE_OR_OVERSIZED_CONVERSATION")
    try:
        data = json.loads(content, object_pairs_hook=_pairs, parse_constant=_nonfinite)
    except (ValueError, RecursionError):
        raise ConversationError("INVALID_CONVERSATION_JSON") from None
    if (not isinstance(data, dict) or set(data) - {"schema", "id", "title", "messages"} or
            data.get("schema") != SCHEMA or not isinstance(data.get("messages"), list) or
            not 1 <= len(data["messages"]) <= 500):
        raise ConversationError("INVALID_CONVERSATION_SCHEMA")
    cid = _id(data.get("id"))
    title = _text(data.get("title", ""), 200)
    messages, seen = [], set()
    block_count = 0
    for index, raw in enumerate(data["messages"]):
        if (not isinstance(raw, dict) or set(raw) - {"id", "role", "speaker", "timestamp", "intent", "in_reply_to", "blocks"} or
                not {"id", "role", "speaker", "timestamp", "blocks"}.issubset(raw) or
                not isinstance(raw["role"], str) or raw["role"] not in ROLES or
                raw.get("intent", "statement") not in ("statement", "decision") or
                not isinstance(raw["blocks"], list) or not 1 <= len(raw["blocks"]) <= 32):
            raise ConversationError("INVALID_MESSAGE_SCHEMA")
        mid = _id(raw["id"])
        if mid in seen:
            raise ConversationError("DUPLICATE_MESSAGE_ID")
        reply = raw.get("in_reply_to")
        if reply is not None and (not isinstance(reply, str) or reply not in seen):
            raise ConversationError("INVALID_REPLY_REFERENCE")
        speaker = None if raw["speaker"] is None else _text(raw["speaker"], 120).strip()
        message = {"id": mid, "role": raw["role"], "speaker": speaker or None,
                   "speaker_redacted": speaker is not None and speaker != raw["speaker"].strip(),
                   "timestamp": _timestamp(raw["timestamp"]), "intent": raw.get("intent", "statement"),
                   "in_reply_to": reply, "blocks": []}
        for bi, raw_block in enumerate(raw["blocks"]):
            if (not isinstance(raw_block, dict) or set(raw_block) != {"type", "text"} or
                    raw_block["type"] not in ("text", "quote", "code")):
                raise ConversationError("INVALID_BLOCK_SCHEMA")
            text = _text(raw_block["text"], 20_000)
            message["blocks"].append({"type": raw_block["type"], "text": text,
                "redacted": text != raw_block["text"], "source_location": {
                    "source_file": source_file, "source_hash": source_hash,
                    "json_pointer": f"/messages/{index}/blocks/{bi}"}})
            block_count += 1
            if block_count > 2000:
                raise ConversationError("TOO_MANY_BLOCKS")
        seen.add(mid)
        messages.append(message)
    return {"schema": SCHEMA, "parser_version": PARSER_VERSION, "status": "VALID",
            "id": cid, "title": title, "messages": messages,
            "source_file": source_file, "source_hash": source_hash}


def conversation_candidates(entity, conversation):
    candidates = []
    for message in conversation["messages"]:
        for block in message["blocks"]:
            if not block["text"].strip():
                continue
            statement = explicit_statement(message, block)
            evidence = {"conversation_id": conversation["id"], "message_id": message["id"],
                **{k: message[k] for k in ("role", "speaker", "timestamp", "intent", "in_reply_to")},
                "block_type": block["type"], "source_location": block["source_location"],
                "parser_version": PARSER_VERSION}
            candidate = {"entity": entity, "predicate": "CONVERSATION_DECISION" if statement else "CONVERSATION_MESSAGE",
                "object": block["text"].strip()[:200], "source_excerpt": block["text"].strip()[:200],
                "reason": "USER_DECISION_REQUIRES_OPERATOR_CONFIRMATION" if statement else "CONVERSATION_MESSAGE_REQUIRES_REVIEW",
                "source_authority": "UNVERIFIED_EXPORT_METADATA", "conversation_evidence": evidence,
                "confirmation_eligible": statement is not None}
            if statement:
                candidate["decision_statement"] = statement
            candidates.append(candidate)
    return candidates
