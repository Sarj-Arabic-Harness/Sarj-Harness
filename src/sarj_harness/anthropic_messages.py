"""Bedrock Messages transport for a single sequential harness conversation."""
from .codec import encode
from .errors import HarnessError
from .provider import JsonHTTP


class AnthropicMessagesHTTP(JsonHTTP):
    def __init__(self, model, api_key, endpoint, *, max_request_bytes):
        super().__init__(model, api_key, endpoint)
        self.max_request_bytes = max_request_bytes
        self.messages = []
        self.pending_tool_id = None

    def generate(self, payload, timeout):
        last = payload["input"][-1]
        if not self.messages:
            if len(payload["input"]) != 1 or last.get("role") != "user":
                raise HarnessError("invalid_messages_history")
            user = last
        else:
            if (not self.pending_tool_id or last.get("type") != "function_call_output"
                    or last.get("call_id") != self.pending_tool_id):
                raise HarnessError("mismatched_tool_response")
            user = {"role": "user", "content": [{"type": "tool_result", "tool_use_id": self.pending_tool_id,
                                                  "content": last["output"]}]}
        messages = [*self.messages, user]
        body = {"model": self.model, "system": payload["instructions"], "messages": messages,
                "max_tokens": payload["max_output_tokens"]}
        if payload["tools"]:
            body["tools"] = [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"],
                              **({"strict": True} if t.get("strict") else {})} for t in payload["tools"]]
            body["tool_choice"] = {"type": "auto", "disable_parallel_tool_use": True}
        if "temperature" in payload:
            body["temperature"] = payload["temperature"]
        if "reasoning" in payload:
            body["output_config"] = {"effort": payload["reasoning"]["effort"]}
        data = encode(body).encode("utf-8")
        if len(data) > self.max_request_bytes:
            raise HarnessError("context_byte_limit_exceeded")
        reply = self._post(data, timeout, {"x-api-key": self._key, "anthropic-version": "2023-06-01"})
        if reply.get("type") != "message" or reply.get("role") != "assistant":
            raise HarnessError("invalid_provider_response")
        stop = reply.get("stop_reason")
        result = {"model": reply.get("model"), "usage": _usage(reply.get("usage")), "output": []}
        if stop not in {"end_turn", "stop_sequence", "refusal", "tool_use"}:
            return {**result, "status": "incomplete", "incomplete_details": {
                "reason": "max_output_tokens" if stop == "max_tokens" else stop}}
        blocks = reply.get("content")
        if not isinstance(blocks, list):
            raise HarnessError("invalid_provider_response")
        ids = []
        for block in blocks:
            kind = block.get("type") if isinstance(block, dict) else None
            if kind == "text" and isinstance(block.get("text"), str):
                part = ({"type": "refusal", "refusal": block["text"]} if stop == "refusal" else
                        {"type": "output_text", "text": block["text"]})
                result["output"].append({"type": "message", "role": "assistant", "content": [part]})
            elif kind == "tool_use":
                ids.append(block.get("id"))
                result["output"].append({"type": "function_call", "name": block.get("name"),
                                         "call_id": block.get("id"), "arguments": encode(block.get("input"))})
            elif kind not in {"thinking", "redacted_thinking"}:
                raise HarnessError("unsupported_model_output")
        if bool(ids) != (stop == "tool_use"):
            raise HarnessError("invalid_provider_response")
        # Preserve the exact signed native assistant blocks only in memory for tool replay.
        self.messages = [*messages, {"role": "assistant", "content": blocks}]
        self.pending_tool_id = ids[0] if len(ids) == 1 else None
        return {**result, "status": "completed"}


def _usage(raw):
    if not isinstance(raw, dict):
        return None
    counts = [raw.get("input_tokens"), raw.get("cache_creation_input_tokens", 0),
              raw.get("cache_read_input_tokens", 0), raw.get("output_tokens")]
    if any(type(n) is not int or n < 0 for n in counts):
        return None
    return {"input_tokens": sum(counts[:3]), "output_tokens": counts[3], "total_tokens": sum(counts)}
