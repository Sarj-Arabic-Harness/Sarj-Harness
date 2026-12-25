"""Anthropic Messages wire format for external client tools."""
from .codec import detached, encode
from .errors import HarnessError
from .model_api import ModelTurn, TurnRequest


class MessagesWire:
    name = "anthropic-messages"
    capabilities = frozenset({"tools", "strict_tools", "temperature", "reasoning_effort"})

    def user_input(self, content):
        return {"role": "user", "content": [{"type": "text", "text": content}]}

    def request(self, turn: TurnRequest):
        if turn.temperature is not None and turn.temperature > 1:
            raise HarnessError("unsupported_provider_capability")
        messages = []
        for message in turn.history:
            if messages and messages[-1]["role"] == message["role"]:
                messages[-1]["content"].extend(message["content"])
            else:
                messages.append({"role": message["role"], "content": list(message["content"])})
        packet = {"model": turn.model, "system": turn.instructions, "messages": messages,
                  "max_tokens": turn.max_output_tokens}
        if turn.tools:
            decls = []
            for tool in turn.tools:
                spec = {"name": tool["name"], "description": tool["description"], "input_schema": tool["parameters"]}
                if tool["strict"]:
                    spec["strict"] = True
                decls.append(spec)
            packet.update(tools=decls, tool_choice={"type": "auto", "disable_parallel_tool_use": True})
        if turn.temperature is not None:
            packet["temperature"] = turn.temperature
        if turn.reasoning_effort is not None:
            packet["output_config"] = {"effort": turn.reasoning_effort}
        return packet

    def response(self, raw):
        if not isinstance(raw, dict) or raw.get("type") != "message" or raw.get("role") != "assistant":
            raise HarnessError("model_response_not_completed")
        reason = raw.get("stop_reason")
        if reason == "max_tokens":
            raise HarnessError("model_output_token_limit")
        if reason not in ("end_turn", "tool_use", "stop_sequence", "refusal"):
            raise HarnessError("model_response_not_completed")
        content = raw.get("content")
        if not isinstance(content, list):
            raise HarnessError("unsupported_model_output")
        items = []
        for part in content:
            if not isinstance(part, dict):
                raise HarnessError("unsupported_model_output")
            kind = part.get("type")
            if kind == "text" and isinstance(part.get("text"), str):
                items.append({"kind": "refusal" if reason == "refusal" else "text", "text": part["text"]})
            elif kind == "tool_use":
                if not isinstance(part.get("input"), dict):
                    raise HarnessError("invalid_tool_arguments")
                items.append({"kind": "call", "name": part.get("name"), "call_id": part.get("id"),
                              "arguments": encode(part["input"])})
            elif kind == "thinking":
                if not isinstance(part.get("signature"), str) or not part["signature"]:
                    raise HarnessError("reasoning_replay_unavailable")
            elif kind == "redacted_thinking":
                if not isinstance(part.get("data"), str) or not part["data"]:
                    raise HarnessError("reasoning_replay_unavailable")
            else:
                raise HarnessError("unsupported_model_output")
        if any(i["kind"] == "call" for i in items) != (reason == "tool_use"):
            raise HarnessError("unsupported_model_output")
        usage = raw.get("usage")
        if isinstance(usage, dict):
            counts = [usage.get("input_tokens"), usage.get("cache_read_input_tokens", 0),
                      usage.get("cache_creation_input_tokens", 0)]
            inp = sum(counts) if all(type(n) is int and n >= 0 for n in counts) else None
            out = usage.get("output_tokens")
            total = inp + out if inp is not None and type(out) is int and out >= 0 else None
            usage = {"input_tokens": inp, "output_tokens": out, "total_tokens": total}
        return ModelTurn(raw.get("model"), usage, items, [{"role": "assistant", "content": content}], reason)

    def tool_result(self, call_id, content, *, is_error=False):
        part = {"type": "tool_result", "tool_use_id": call_id, "content": content}
        if is_error:
            part["is_error"] = True
        return {"role": "user", "content": [part]}

    @staticmethod
    def _redact(message):
        if isinstance(message, dict) and isinstance(message.get("content"), list):
            for i, block in enumerate(message["content"]):
                if isinstance(block, dict) and block.get("type") in ("thinking", "redacted_thinking"):
                    message["content"][i] = {"type": block["type"], "replay_redacted": True}

    def trace_request(self, packet):
        value = detached(packet)
        for message in value["messages"]:
            if message["role"] == "assistant":
                self._redact(message)
        return value

    def trace_response(self, packet):
        value = detached(packet)
        self._redact(value)
        return value


MESSAGES = MessagesWire()
