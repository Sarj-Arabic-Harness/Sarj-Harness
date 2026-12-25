"""Public-only JSONL exchange with a separately running environment/user service."""
import os
import select
import time

from .codec import decode, encode
from .contracts import RejectedToolCall
from .errors import HarnessError


class JsonlChannel:
    def __init__(self, incoming_fd, outgoing, *, max_line_bytes=1_048_576):
        self.fd, self.outgoing = incoming_fd, outgoing
        self.max_line_bytes = max_line_bytes
        self.pending = b""
        self.record = lambda event: None

    def send(self, message):
        self.outgoing.write(encode(message) + "\n")
        self.outgoing.flush()
        self.record({"event": "wire_sent", "packet": message})

    def read(self, timeout):
        deadline = time.monotonic() + timeout
        while b"\n" not in self.pending:
            if len(self.pending) > self.max_line_bytes:
                raise HarnessError("wire_packet_too_large")
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([self.fd], [], [], left)[0]:
                raise HarnessError("external_reply_timeout")
            part = os.read(self.fd, min(65536, self.max_line_bytes + 1))
            if not part:
                raise HarnessError("external_channel_closed")
            self.pending += part
        line, self.pending = self.pending.split(b"\n", 1)
        if len(line) > self.max_line_bytes:
            raise HarnessError("wire_packet_too_large")
        return decode(line)

    def invoke(self, tool, arguments, call_id, timeout):
        self.send({"kind": "tool_request", "call_id": call_id, "tool": tool, "arguments": arguments})
        value = self.read(timeout)
        if isinstance(value, dict) and value.get("kind") == "tool_error":
            if (set(value) != {"kind", "call_id", "disposition", "error"} or value["call_id"] != call_id
                    or not isinstance(value["error"], dict) or not isinstance(value["error"].get("code"), str)
                    or not value["error"]["code"] or value["disposition"] not in ("correctable", "terminal", "unknown_commit")):
                raise HarnessError("invalid_tool_error")
            self.record({"event": "wire_received", "packet": value})
            if value["disposition"] == "correctable":
                return RejectedToolCall(value["error"])
            raise HarnessError("tool_commit_unknown" if value["disposition"] == "unknown_commit" else "external_tool_error")
        if not isinstance(value, dict) or set(value) != {"kind", "call_id", "value"} or value["kind"] != "tool_response" or value["call_id"] != call_id:
            raise HarnessError("mismatched_tool_response")
        self.record({"event": "wire_received", "packet": value})
        return value["value"]

    def ask(self, question, call_id, timeout):
        self.send({"kind": "user_request", "call_id": call_id, "question": question})
        value = self.read(timeout)
        if (not isinstance(value, dict) or set(value) != {"kind", "call_id", "text"}
                or value["kind"] != "user_response" or value["call_id"] != call_id or not isinstance(value["text"], str)):
            raise HarnessError("mismatched_user_response")
        self.record({"event": "wire_received", "packet": value})
        return value["text"]
