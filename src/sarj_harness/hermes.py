"""Automatic Hermes tool framing on a vLLM Responses deployment."""
import re

from .codec import encode
from .wires import ResponsesWire


# xgrammar allows ordinary text until the server sees the reserved opening tag.
# The object describes only the transport. The real tool schemas stay in the catalog.
_SPACE = {"type": "regex", "pattern": "[ \\t\\r\\n]*"}
_FIELDS = {"name": {"type": "string"}, "arguments": {"type": "object", "additionalProperties": True}}
# XGrammar emits declared property order. Hermes accepts either JSON member order.
_CALL = {"anyOf": [
    {"type": "object", "properties": {key: _FIELDS[key] for key in order},
     "required": list(order), "additionalProperties": False}
    for order in (("name", "arguments"), ("arguments", "name"))]}
_TAG = {"type": "tag", "begin": "<tool_call>",
        "content": {"type": "sequence", "elements": [_SPACE, {"type": "json_schema", "json_schema": _CALL}, _SPACE]},
        "end": "</tool_call>"}
HERMES_ENVELOPE = encode({"type": "structural_tag", "format": {
    "type": "triggered_tags", "triggers": ["<tool_call>"], "tags": [_TAG]}})

_ACTION_LINE = re.compile(r'(?m)^[ \t]*<tool_call>\s*\{')


class HermesResponsesWire(ResponsesWire):
    def request(self, turn):
        packet = super().request(turn)
        if turn.tools:
            packet["tool_choice"] = "auto"
            # vLLM 0.30 applies its own per-tool grammar when any tool opts in to strict mode.
            if not any(tool["strict"] for tool in turn.tools):
                packet["structured_outputs"] = {"structural_tag": HERMES_ENVELOPE}
        return packet

    def text_dispatch_error(self, items):
        if any(item["kind"] != "text" for item in items):
            return None
        text = "\n".join(item["text"] for item in items)
        for match in _ACTION_LINE.finditer(text):
            if text.count("```", 0, match.start()) % 2 == 0:
                return "native_tool_call_returned_as_text"
        return None


HERMES_RESPONSES = HermesResponsesWire()
