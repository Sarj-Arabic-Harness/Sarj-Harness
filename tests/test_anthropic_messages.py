import unittest
from unittest.mock import patch

from sarj_harness.agent import Agent
from sarj_harness.anthropic_messages import AnthropicMessagesHTTP
from sarj_harness.errors import HarnessError
from test_agent import PublicGateway, public


class MessagesTests(unittest.TestCase):
    def setUp(self):
        self.provider = AnthropicMessagesHTTP("test-sonnet", "fixture", "https://example.com/anthropic/v1/messages",
                                             max_request_bytes=1_048_576)
        self.gateway = PublicGateway()

    def test_truncated_tool_call_is_not_dispatched(self):
        reply = {"type": "message", "role": "assistant", "stop_reason": "max_tokens",
                 "content": [{"type": "tool_use", "id": "t", "name": "read_record", "input": {}}]}
        with patch.object(self.provider, "_post", return_value=reply), self.assertRaisesRegex(
                HarnessError, "model_output_token_limit"):
            Agent(self.provider).run(public(), self.gateway)
        self.assertEqual(self.gateway.calls, [])

    def test_refusal_and_cache_usage(self):
        reply = {"type": "message", "role": "assistant", "model": "test-sonnet", "stop_reason": "refusal",
                 "content": [{"type": "text", "text": "لا أستطيع."}],
                 "usage": {"input_tokens": 10, "output_tokens": 3, "cache_read_input_tokens": 11,
                           "cache_creation_input_tokens": 2}}
        with patch.object(self.provider, "_post", return_value=reply):
            result = Agent(self.provider).run(public(), self.gateway)
        self.assertEqual(result["termination"], "refused")
        self.assertEqual(result["usage_by_call"], [{"input_tokens": 23, "output_tokens": 3, "total_tokens": 26}])
