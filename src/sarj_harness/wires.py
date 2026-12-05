"""Native model APIs for a serial text and externally executed tool loop."""
from .codec import detached
from .errors import HarnessError
from .model_api import ModelTurn, TurnRequest


class ResponsesWire:
    name = "responses"
    capabilities = frozenset({"tools", "strict_tools", "temperature", "reasoning_effort"})

    def user_input(self, content):
        return {"role": "user", "content": content}

    def request(self, turn: TurnRequest):
        packet = {"model": turn.model, "instructions": turn.instructions, "input": turn.history,
                  "tools": [{"type": "function", **tool} for tool in turn.tools],
                  "parallel_tool_calls": False, "store": False, "include": ["reasoning.encrypted_content"],
                  "max_output_tokens": turn.max_output_tokens}
        if turn.temperature is not None:
            packet["temperature"] = turn.temperature
        if turn.reasoning_effort is not None:
            packet["reasoning"] = {"effort": turn.reasoning_effort}
        return packet

    def response(self, raw):
        if isinstance(raw, dict) and raw.get("status") == "incomplete":
            details = raw.get("incomplete_details")
            if isinstance(details, dict) and details.get("reason") == "max_output_tokens":
                raise HarnessError("model_output_token_limit")
        if not isinstance(raw, dict) or raw.get("status") != "completed" or not isinstance(raw.get("output"), list):
            raise HarnessError("model_response_not_completed")
        events, replay = [], []
        for item in raw["output"]:
            if not isinstance(item, dict):
                raise HarnessError("unsupported_model_output")
            kind = item.get("type")
            if kind == "function_call":
                events.append({"kind": "call", "call_id": item.get("call_id"), "name": item.get("name"),
                               "arguments": item.get("arguments")})
            elif kind == "message":
                if item.get("role") != "assistant" or not isinstance(item.get("content"), list):
                    raise HarnessError("unsupported_model_output")
                for part in item["content"]:
                    if not isinstance(part, dict):
                        raise HarnessError("unsupported_model_output")
                    if part.get("type") == "output_text" and isinstance(part.get("text"), str):
                        events.append({"kind": "text", "text": part["text"]})
                    elif part.get("type") == "refusal" and isinstance(part.get("refusal"), str):
                        events.append({"kind": "refusal", "text": part["refusal"]})
                    else:
                        raise HarnessError("unsupported_model_output")
            elif kind == "reasoning":
                if not self._can_replay(item):
                    raise HarnessError("reasoning_replay_unavailable")
            else:
                raise HarnessError("unsupported_model_output")
            replay.append({key: value for key, value in item.items() if value is not None})
        return ModelTurn(raw.get("model"), raw.get("usage"), events, replay, raw["status"])

    @staticmethod
    def _can_replay(item):
        encrypted = item.get("encrypted_content")
        if isinstance(encrypted, str) and encrypted:
            return True
        parts = item.get("content")
        return isinstance(parts, list) and bool(parts) and all(
            isinstance(part, dict) and part.get("type") == "reasoning_text"
            and isinstance(part.get("text"), str) and bool(part["text"]) for part in parts
        )

    def tool_result(self, call_id, content, *, is_error=False):
        return {"type": "function_call_output", "call_id": call_id, "output": content}

    @staticmethod
    def _trace(packet, field):
        snapshot = detached(packet)
        if isinstance(snapshot, dict) and isinstance(snapshot.get(field), list):
            snapshot[field] = [
                {"type": "reasoning", "replay_redacted": True}
                if isinstance(item, dict) and item.get("type") == "reasoning" else item
                for item in snapshot[field]
            ]
        return snapshot

    def trace_request(self, packet):
        return self._trace(packet, "input")

    def trace_response(self, packet):
        snapshot = self._trace(packet, "output")
        # Some servers duplicate unredacted model history in optional debugging extensions.
        if isinstance(snapshot, dict):
            snapshot.pop("input_messages", None)
            snapshot.pop("output_messages", None)
        return snapshot


class ChatCompletionsWire:
    name = "chat-completions"
    capabilities = frozenset({"tools", "strict_tools", "temperature", "reasoning_effort"})
    # These provider-specific fields can be required for replay on open-weight deployments.
    reasoning_fields = ("reasoning", "reasoning_content", "reasoning_details")

    def user_input(self, content):
        return {"role": "user", "content": content}

    def request(self, turn: TurnRequest):
        packet = {"model": turn.model, "messages": [{"role": "system", "content": turn.instructions}, *turn.history],
                  "max_completion_tokens": turn.max_output_tokens, "store": False}
        if turn.tools:
            packet.update(tools=[{"type": "function", "function": tool} for tool in turn.tools], parallel_tool_calls=False)
        if turn.temperature is not None:
            packet["temperature"] = turn.temperature
        if turn.reasoning_effort is not None:
            packet["reasoning_effort"] = turn.reasoning_effort
        return packet

    def response(self, raw):
        choices = raw.get("choices") if isinstance(raw, dict) else None
        if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
            raise HarnessError("model_response_not_completed")
        choice = choices[0]
        finish = choice.get("finish_reason")
        if finish == "length":
            raise HarnessError("model_output_token_limit")
        if finish not in ("stop", "tool_calls"):
            raise HarnessError("model_response_not_completed")
        message = choice.get("message")
        if not isinstance(message, dict) or message.get("role") != "assistant" or message.get("function_call") is not None:
            raise HarnessError("unsupported_model_output")
        text, refusal = message.get("content"), message.get("refusal")
        if (text is not None and not isinstance(text, str)) or (refusal is not None and not isinstance(refusal, str)):
            raise HarnessError("unsupported_model_output")
        native = message.get("tool_calls")
        if native is None:
            native = []
        if not isinstance(native, list) or bool(native) != (finish == "tool_calls"):
            raise HarnessError("unsupported_model_output")
        calls = []
        for call in native:
            if not isinstance(call, dict) or call.get("type") != "function" or not isinstance(call.get("function"), dict):
                raise HarnessError("unsupported_model_output")
            function = call["function"]
            calls.append({"call_id": call.get("id"), "name": function.get("name"), "arguments": function.get("arguments")})
        replay = {"role": "assistant", "content": text}
        if native:
            # Strip output-only metadata such as streaming indexes. Preserve native IDs and argument JSON.
            replay["tool_calls"] = [{"id": c["call_id"], "type": "function",
                                     "function": {"name": c["name"], "arguments": c["arguments"]}} for c in calls]
        for field in self.reasoning_fields:
            if message.get(field) is not None:
                replay[field] = message[field]
        usage = raw.get("usage")
        if isinstance(usage, dict):
            usage = {"input_tokens": usage.get("prompt_tokens"), "output_tokens": usage.get("completion_tokens"),
                     "total_tokens": usage.get("total_tokens")}
        items = []
        if text is not None:
            items.append({"kind": "text", "text": text})
        if refusal:
            items.append({"kind": "refusal", "text": refusal})
        items.extend({"kind": "call", **call} for call in calls)
        return ModelTurn(raw.get("model"), usage, items, [replay], finish)

    def tool_result(self, call_id, content, *, is_error=False):
        return {"role": "tool", "tool_call_id": call_id, "content": content}

    def _redact(self, message):
        if not isinstance(message, dict):
            return
        for key in self.reasoning_fields:
            if key in message:
                message[key] = {"replay_redacted": True}
        if isinstance(message.get("content"), list):
            for i, part in enumerate(message["content"]):
                if isinstance(part, dict) and part.get("type") in ("reasoning", "reasoning_text", "thinking"):
                    message["content"][i] = {"type": part["type"], "replay_redacted": True}

    def trace_request(self, packet):
        snapshot = detached(packet)
        for message in snapshot["messages"]:
            if isinstance(message, dict) and message.get("role") == "assistant":
                self._redact(message)
        return snapshot

    def trace_response(self, packet):
        snapshot = detached(packet)
        if isinstance(snapshot, dict) and isinstance(snapshot.get("choices"), list):
            for choice in snapshot["choices"]:
                if isinstance(choice, dict):
                    self._redact(choice.get("message"))
        return snapshot


RESPONSES = ResponsesWire()
CHAT_COMPLETIONS = ChatCompletionsWire()
