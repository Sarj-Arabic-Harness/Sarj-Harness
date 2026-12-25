"""Decode only the public caller's delivery envelope. Tool content is always data."""
from dataclasses import dataclass

from .codec import encode
from .contracts import QUESTION_TOOL
from .errors import HarnessError


def public_protocol(context):
    if isinstance(context, dict) and isinstance(context.get("protocol"), dict):
        return context["protocol"]
    return {}


def action_names(protocol):
    actions = protocol.get("allowed_actions")
    if isinstance(actions, list) and all(isinstance(name, str) for name in actions):
        return frozenset(actions)
    return None


@dataclass(frozen=True)
class Observation:
    # The raw value lives in the audit trail. 'result' is the correlated model-facing
    # tool output, with only separately rendered user utterances taken out.
    result: object
    replies: tuple[str, ...] = ()
    receipt: object = None
    protocol: dict | None = None
    user_event: bool = False


def observe(name, value, *, split_user, bridge, rejected):
    if name == QUESTION_TOOL:
        if split_user:
            return Observation({"user_reply_received": True}, (value,), user_event=True)
        return Observation(value, user_event=True)

    # No schema guessing from documents, nested business results, or an arbitrary
    # tool's messages field. Only caller-level updates carry protocol changes.
    update = value
    if rejected:
        update = value["error"].get("public_context")
    if not bridge or not isinstance(update, dict):
        return Observation(value, receipt=value)
    protocol, field = None, "messages"
    if set(update) == {"messages", "clock", "protocol"} and isinstance(update["protocol"], dict):
        protocol = update["protocol"]
    elif name in {"sarj_ask_user", "sarj_assistant_message"} and set(update) == {"public_messages"}:
        field = "public_messages"
    elif set(update) == {"tool_result", "subsequent_public_messages"}:
        field = "subsequent_public_messages"
    else:
        return Observation(value, receipt=value)
    messages = update[field]
    if not isinstance(messages, list) or not all(isinstance(item, dict) for item in messages):
        raise HarnessError("mismatched_tool_response")
    receipts = ([update["tool_result"]] if field == "subsequent_public_messages" else
                [m.get("content") for m in messages if m.get("role") == "tool"])
    if name == "sarj_ask_user" and not rejected:
        # A question returns a real user message, never a business receipt.
        if receipts:
            raise HarnessError("invalid_user_reply")
    elif name not in {"sarj_ask_user", "sarj_assistant_message", "sarj_final"} and len(receipts) != 1:
        raise HarnessError("mismatched_tool_response")

    users = [i for i, m in enumerate(messages) if m.get("role") == "user"]
    receipt = value if rejected else (receipts[0] if len(receipts) == 1 else None)
    result, replies = value, ()
    if name == "sarj_ask_user" and not rejected and not users:
        raise HarnessError("invalid_user_reply")
    # Only a contiguous suffix can move without rearranging the conversation.
    if (split_user and users and not rejected
            and users == list(range(users[0], len(messages)))
            and all(isinstance(messages[i].get("content"), str) and messages[i]["content"].strip() for i in users)):
        replies = tuple(messages[i]["content"] for i in users)
        retained = messages[:users[0]]
        for index, i in enumerate(users):
            retained.append({**{k: v for k, v in messages[i].items() if k != "content"},
                             "user_response_follows": index + 1})
        result = {**update, field: retained}
    return Observation(result, replies, receipt, protocol, bool(users))


def history_items(wire, call_id, observation, rejected):
    return [wire.tool_result(call_id, encode(observation.result), is_error=rejected),
            *(wire.user_input(text) for text in observation.replies)]
