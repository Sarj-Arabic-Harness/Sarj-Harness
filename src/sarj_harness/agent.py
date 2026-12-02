"""The independent agent loop. External systems alone execute offered tools."""
from dataclasses import asdict
import time

from . import __version__
from .catalogs import prepare_request
from .codec import decode, detached, encode
from .contracts import Limits, PublicRequest, QUESTION_TOOL
from .errors import HarnessError
from .profiles import Profile


def _trace_packet(packet, field):
    snapshot = detached(packet)
    if isinstance(snapshot, dict) and isinstance(snapshot.get(field), list):
        snapshot[field] = [
            {"type": "reasoning", "replay_redacted": True}
            if isinstance(item, dict) and item.get("type") == "reasoning" else item
            for item in snapshot[field]
        ]
    return snapshot


def _has_reasoning_replay(item):
    encrypted = item.get("encrypted_content")
    if isinstance(encrypted, str) and encrypted:
        return True
    parts = item.get("content")
    return isinstance(parts, list) and bool(parts) and all(
        isinstance(part, dict) and part.get("type") == "reasoning_text"
        and isinstance(part.get("text"), str) and bool(part["text"]) for part in parts
    )


class Agent:
    def __init__(self, provider, *, profile=None, limits=None, catalog_language=None, temperature=None,
                 reasoning_effort=None, record=None, clock=time.monotonic):
        if temperature is not None and (type(temperature) not in {int, float} or not 0 <= temperature <= 2):
            raise HarnessError("invalid_temperature")
        self.temperature = temperature
        if reasoning_effort not in (None, "low", "medium", "high"):
            raise HarnessError("invalid_reasoning_effort")
        self.reasoning_effort = reasoning_effort
        self.provider = provider
        self.profile = profile or Profile()
        self.limits = limits or Limits()
        self.catalog_language = catalog_language
        self.record = record or (lambda event: None)
        self.clock = clock
        self._used = False

    def run(self, public: PublicRequest | dict, gateway):
        if self._used:
            raise HarnessError("agent_instance_already_used")
        self._used = True
        public, catalog = prepare_request(public, self.catalog_language)
        deadline = self.clock() + self.limits.max_wall_seconds
        calls = external = 0
        seen = set()
        measured_usage = []
        tools = [{"type": "function", **tool} for tool in public.tools]
        if public.interactive:
            tools.append({"type": "function", "name": QUESTION_TOOL,
                          "description": "Ask the user for missing information. This does not grant domain permission.",
                          "parameters": {"type": "object", "properties": {"question": {"type": "string", "minLength": 1}},
                                         "required": ["question"], "additionalProperties": False}, "strict": True})
        allowed = {tool["name"] for tool in tools}
        history = [{"role": "user", "content": encode({"request": public.request, "context": public.context})}]
        instructions = self.profile.instructions + "\nPublic policy / السياسة المعلنة:\n" + public.policy
        sampling = {} if self.temperature is None else {"temperature": self.temperature}
        reasoning = {} if self.reasoning_effort is None else {"effort": self.reasoning_effort}
        self.record({"event": "started", "version": __version__, "requested_model": self.provider.model,
                     "profile": self.profile.metadata(), "catalog": detached(catalog), "limits": asdict(self.limits),
                     "sampling": sampling.copy(), "reasoning": reasoning.copy()})

        def remaining():
            left = deadline - self.clock()
            if left <= 0:
                raise HarnessError("wall_budget_exhausted")
            return left

        try:
            while True:
                remaining()
                if calls >= self.limits.max_model_calls:
                    raise HarnessError("model_call_budget_exhausted")
                packet = {"model": self.provider.model, "instructions": instructions, "input": detached(history),
                          "tools": detached(tools), "parallel_tool_calls": False, "store": False,
                          "include": ["reasoning.encrypted_content"], "max_output_tokens": self.limits.max_output_tokens,
                          **sampling}
                if reasoning:
                    packet["reasoning"] = reasoning.copy()
                request_bytes = len(encode(packet).encode("utf-8"))
                if request_bytes > self.limits.max_request_bytes:
                    self.record({"event": "request_size_limit", "request_bytes": request_bytes,
                                 "limit_bytes": self.limits.max_request_bytes})
                    raise HarnessError("context_byte_limit_exceeded")
                calls += 1
                self.record({"event": "model_request", "call_index": calls, "request_bytes": request_bytes,
                             "payload": _trace_packet(packet, "input")})
                reply = detached(self.provider.generate(packet, min(remaining(), self.limits.request_timeout)))
                self.record({"event": "model_response", "call_index": calls, "payload": _trace_packet(reply, "output")})
                remaining()
                if isinstance(reply, dict) and reply.get("status") == "incomplete":
                    details = reply.get("incomplete_details")
                    if isinstance(details, dict) and details.get("reason") == "max_output_tokens":
                        raise HarnessError("model_output_token_limit")
                if not isinstance(reply, dict) or reply.get("status") != "completed" or not isinstance(reply.get("output"), list):
                    raise HarnessError("model_response_not_completed")
                measured_usage.append(self._usage(reply.get("usage")))
                tool_calls, prose, refusals = [], [], []
                for item in reply["output"]:
                    if not isinstance(item, dict):
                        raise HarnessError("unsupported_model_output")
                    kind = item.get("type")
                    if kind == "function_call":
                        tool_calls.append(item)
                    elif kind == "message":
                        if item.get("role") != "assistant" or not isinstance(item.get("content"), list):
                            raise HarnessError("unsupported_model_output")
                        for part in item["content"]:
                            if not isinstance(part, dict):
                                raise HarnessError("unsupported_model_output")
                            if part.get("type") == "output_text" and isinstance(part.get("text"), str):
                                prose.append(part["text"])
                            elif part.get("type") == "refusal" and isinstance(part.get("refusal"), str):
                                refusals.append(part["refusal"])
                            else:
                                raise HarnessError("unsupported_model_output")
                    elif kind == "reasoning":
                        if not _has_reasoning_replay(item):
                            raise HarnessError("reasoning_replay_unavailable")
                    else:
                        raise HarnessError("unsupported_model_output")
                if not tool_calls:
                    answer = "\n".join(refusals if refusals else prose)
                    if not answer.strip():
                        raise HarnessError("empty_model_answer")
                    result = {"termination": "refused" if refusals else "finished", "answer": answer,
                              "model_calls": calls, "external_calls": external, "usage_by_call": measured_usage,
                              "returned_model": reply.get("model"), "profile": self.profile.metadata(), "catalog": catalog,
                              "sampling": sampling.copy(), "reasoning": reasoning.copy()}
                    self.record({"event": "finished", "result": detached(result)})
                    return result
                if len(tool_calls) != 1 or refusals:
                    raise HarnessError("unsupported_parallel_or_refused_call")
                call = tool_calls[0]
                call_id, name = call.get("call_id"), call.get("name")
                if not isinstance(call_id, str) or not call_id or call_id in seen:
                    raise HarnessError("invalid_or_reused_call_id")
                if not isinstance(name, str) or name not in allowed:
                    raise HarnessError("unoffered_tool")
                if not isinstance(call.get("arguments"), str):
                    raise HarnessError("invalid_tool_arguments")
                arguments = decode(call["arguments"])
                if not isinstance(arguments, dict):
                    raise HarnessError("invalid_tool_arguments")
                if name == QUESTION_TOOL and (set(arguments) != {"question"}
                        or not isinstance(arguments["question"], str) or not arguments["question"].strip()):
                    raise HarnessError("invalid_user_question")
                if external >= self.limits.max_external_calls:
                    raise HarnessError("external_call_budget_exhausted")
                seen.add(call_id)
                # Only absent optional transport fields are omitted. Argument JSON stays untouched.
                history.extend([{key: value for key, value in item.items() if value is not None}
                                for item in detached(reply["output"])])
                remaining()
                external += 1
                self.record({"event": "external_request", "call_id": call_id, "tool": name, "arguments": detached(arguments)})
                if name == QUESTION_TOOL:
                    output = gateway.ask(arguments["question"], call_id, remaining())
                    if not isinstance(output, str):
                        raise HarnessError("invalid_user_reply")
                else:
                    output = gateway.invoke(name, detached(arguments), call_id, remaining())
                output = detached(output)
                self.record({"event": "external_response", "call_id": call_id, "value": detached(output)})
                history.append({"type": "function_call_output", "call_id": call_id, "output": encode(output)})
                remaining()
        except HarnessError as error:
            self.record({"event": "stopped", "code": error.code, "model_calls": calls, "external_calls": external})
            raise
        except Exception as error:
            self.record({"event": "stopped", "code": "controller_runtime_error", "exception_type": type(error).__name__,
                         "model_calls": calls, "external_calls": external})
            raise HarnessError("controller_runtime_error") from None

    @staticmethod
    def _usage(value):
        fields = ("input_tokens", "output_tokens", "total_tokens")
        if not isinstance(value, dict):
            return None
        return {field: value[field] if type(value.get(field)) is int and value[field] >= 0 else None for field in fields}
