"""Harness-owned public wire types. No imports from another project."""
from dataclasses import asdict, dataclass
import math
import re
from typing import Protocol

from .codec import detached
from .errors import HarnessError
from .model_api import ModelWire

QUESTION_TOOL = "harness_request_user_input"


@dataclass(frozen=True)
class RejectedToolCall:
    """The executor rejected this attempt without effects and permits correction."""
    error: dict


@dataclass(frozen=True)
class Limits:
    max_model_calls: int | None = None
    max_external_calls: int = 8
    max_output_tokens: int = 1024
    max_wall_seconds: float = 120
    request_timeout: float = 30
    max_request_bytes: int = 1_048_576

    def __post_init__(self):
        for name in ("max_external_calls", "max_output_tokens", "max_request_bytes"):
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise HarnessError("invalid_limits")
        if self.max_model_calls is None:
            # Each serial tool or clarification needs one model call, followed by a final-answer call.
            object.__setattr__(self, "max_model_calls", self.max_external_calls + 1)
        elif type(self.max_model_calls) is not int or self.max_model_calls < 1:
            raise HarnessError("invalid_limits")
        for name in ("max_wall_seconds", "request_timeout"):
            value = getattr(self, name)
            if type(value) not in {int, float} or not math.isfinite(value) or value <= 0:
                raise HarnessError("invalid_limits")


@dataclass(frozen=True)
class PublicRequest:
    request: str
    policy: str
    tools: list
    context: object = None
    interactive: bool = False
    final_tool: str | None = None
    commit_verification: dict | None = None

    def as_packet(self):
        packet = asdict(self)
        if self.final_tool is None:
            del packet["final_tool"]
        if self.commit_verification is None:
            del packet["commit_verification"]
        return packet

    @classmethod
    def parse(cls, payload):
        value = detached(payload)
        if not isinstance(value, dict) or set(value) - {
                "request", "policy", "tools", "context", "interactive", "final_tool", "commit_verification"}:
            raise HarnessError("invalid_public_request")
        if not isinstance(value.get("request"), str) or not value["request"].strip():
            raise HarnessError("invalid_public_request")
        if not isinstance(value.get("policy"), str) or not isinstance(value.get("tools"), list):
            raise HarnessError("invalid_public_request")
        if type(value.get("interactive", False)) is not bool:
            raise HarnessError("invalid_public_request")
        seen = {QUESTION_TOOL}
        tools = []
        for tool in value["tools"]:
            if (not isinstance(tool, dict) or set(tool) - {"name", "description", "parameters", "strict"}
                    or not isinstance(tool.get("name"), str)
                    or re.fullmatch(r"[A-Za-z0-9_-]{1,64}", tool["name"]) is None
                    or tool["name"] in seen or not isinstance(tool.get("description"), str)
                    or not isinstance(tool.get("parameters"), dict)
                    or tool["parameters"].get("type") != "object"
                    or type(tool.get("strict", False)) is not bool):
                raise HarnessError("invalid_tool_declaration")
            seen.add(tool["name"])
            # Explicit false prevents Responses from silently choosing strict-schema normalization.
            tools.append({**tool, "strict": tool.get("strict", False)})
        terminal = value.get("final_tool")
        if "final_tool" in value:
            schema = next((t["parameters"] for t in tools if t["name"] == terminal), {})
            fields = schema.get("properties")
            if (not isinstance(fields, dict) or set(fields) != {"content"}
                    or not isinstance(fields["content"], (dict, bool)) or schema.get("required") != ["content"]):
                raise HarnessError("invalid_final_tool_declaration")
        verification = value.get("commit_verification")
        if "commit_verification" in value:
            eligible = {t["name"] for t in tools} - {terminal, "sarj_ask_user", "sarj_assistant_message"}
            if not isinstance(verification, dict) or not verification or not set(verification) <= eligible:
                raise HarnessError("invalid_commit_verification")
            for rule in verification.values():
                if not isinstance(rule, dict) or set(rule) != {"read_tool", "identifier_path"}:
                    raise HarnessError("invalid_commit_verification")
                reader, path = rule["read_tool"], rule["identifier_path"]
                if (not isinstance(reader, str) or reader not in eligible - verification.keys()
                        or not isinstance(path, list) or not path
                        or any(not isinstance(key, str) or not key for key in path)):
                    raise HarnessError("invalid_commit_verification")
        return cls(value["request"], value["policy"], tools, value.get("context"),
                   value.get("interactive", False), terminal, verification)


class ExternalGateway(Protocol):
    def invoke(self, tool: str, arguments: dict, call_id: str, timeout: float): ...
    def ask(self, question: str, call_id: str, timeout: float) -> str: ...


class Provider(Protocol):
    model: str
    wire: ModelWire
    def generate(self, payload: dict, timeout: float) -> dict: ...
