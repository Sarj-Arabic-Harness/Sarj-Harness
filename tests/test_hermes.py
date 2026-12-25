import json
import unittest

from sarj_harness.agent import Agent
from sarj_harness.deployment import load_deployment
from sarj_harness.errors import HarnessError
from sarj_harness.hermes import HERMES_ENVELOPE
from sarj_harness.provider import wire_for
from sarj_harness.wires import RESPONSES
from test_agent import FakeProvider, PublicGateway, final, public, tool


class FanarWireTests(unittest.TestCase):
    def setUp(self):
        self.config = load_deployment("fanar")

    def run_replies(self, replies, request=None):
        self.provider = FakeProvider(replies)
        self.provider.model = self.config.model
        self.gateway = PublicGateway()
        self.events = []
        return Agent(self.provider, deployment=self.config, record=self.events.append).run(
            request or public(), self.gateway)

    def test_automatic_call_preserves_schema_arguments_id_and_reply(self):
        self.run_replies([tool(), final()])
        first, second = self.provider.requests
        self.assertEqual(first["structured_outputs"], {"structural_tag": HERMES_ENVELOPE})
        self.assertEqual(first["tool_choice"], "auto")
        self.assertEqual(first["tools"][0], {"type": "function", **public().tools[0]})
        self.assertEqual(self.gateway.calls, [("read_record", {"record": "٠٠١٥"}, "call-1")])
        self.assertFalse(json.loads(second["input"][-1]["output"])["saved"])
        self.assertEqual(self.events[0]["model_api"]["deployment"]["tool_envelope"], "vllm-hermes-json")

    def test_spilled_action_is_an_evidenced_protocol_stop(self):
        text = 'سأطلب الإذن.\n<tool_call>\n{"name":"sarj_ask_user","arguments":{"proposal":{}}\n</tool_call>'
        with self.assertRaisesRegex(HarnessError, "native_tool_call_returned_as_text"):
            self.run_replies([final(text)])
        self.assertEqual(self.gateway.calls + self.gateway.questions, [])
        self.assertEqual(self.events[-2]["items"], [{"kind": "text", "text": text}])
        self.assertEqual(self.events[-1]["external_calls"], 0)
        self.assertEqual(len(self.provider.requests), 1)

    def test_plain_questions_and_quoted_examples_can_finish(self):
        for text in ["هل توافق على النشر؟", 'مثال:\n```xml\n<tool_call>{"name":"x"}</tool_call>\n```']:
            with self.subTest(text=text):
                self.assertEqual(self.run_replies([final(text)])["answer"], text)
                self.assertFalse(self.gateway.calls or self.gateway.questions)

    def test_native_call_can_still_be_rejected_by_the_task(self):
        with self.assertRaisesRegex(HarnessError, "unoffered_tool"):
            self.run_replies([tool(name="invented")])
        self.assertEqual(self.gateway.calls, [])

    def test_strict_tool_and_tool_free_requests_leave_grammar_to_provider(self):
        spec = dict(public().tools[0], strict=True)
        for tools in [[], [spec]]:
            self.run_replies([final()], public(tools=tools))
            first = self.provider.requests[0]
            self.assertNotIn("structured_outputs", first)
            self.assertEqual(first.get("tool_choice"), "auto" if tools else None)

    def test_other_deployments_use_their_original_wire(self):
        provider = FakeProvider([])
        self.assertIs(wire_for(provider), RESPONSES)
        self.assertIs(wire_for(provider, load_deployment("qwen")), RESPONSES)
        with self.assertRaisesRegex(HarnessError, "deployment_provider_mismatch"):
            wire_for(provider, self.config)
