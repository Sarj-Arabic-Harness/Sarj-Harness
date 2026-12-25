from copy import deepcopy
import unittest

from sarj_harness.agent import Agent
from sarj_harness.codec import decode, encode
from sarj_harness.contracts import Limits, PublicRequest, QUESTION_TOOL
from sarj_harness.errors import HarnessError
from sarj_harness.profiles import Profile


def final(text="تم.", **extra):
    return {"status": "completed", "model": "fixture-returned", "output": [
        {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]}], **extra}


def tool(arguments='{"record":"٠٠١٥"}', *, name="read_record", call_id="call-1", **extra):
    return {"status": "completed", "model": "fixture-returned", "output": [
        {"type": "function_call", "name": name, "call_id": call_id, "arguments": arguments, **extra}]}


def public(**extra):
    return PublicRequest.parse({"request": "اقرأ السجل دون تغييره.", "policy": "Read permission only.",
        "tools": [{"name": "read_record", "description": "اقرأ السجل المسموح.", "parameters": {
            "type": "object", "properties": {"record": {"type": "string"}}, "required": ["record"],
            "additionalProperties": False}}], **extra})


class FakeProvider:
    model = "engineering/fixture"
    def __init__(self, replies):
        self.replies, self.requests = list(replies), []
    def generate(self, payload, timeout):
        self.requests.append(deepcopy(payload))
        return self.replies.pop(0)


class PublicGateway:
    def __init__(self): self.calls = []; self.questions = []
    def invoke(self, name, arguments, call_id, timeout):
        self.calls.append((name, arguments, call_id))
        return {"delivered": True, "value": "أَمَل 0015 ٠٠١٥\u202e", "saved": False}
    def ask(self, question, call_id, timeout):
        self.questions.append(question)
        return "السجل ٠٠١٥، ولا أوافق على الكتابة."


class AgentTests(unittest.TestCase):
    def test_multiturn_uses_real_returned_tool_observation_and_native_call_id(self):
        provider, gateway = FakeProvider([tool(), final()]), PublicGateway()
        events = []
        result = Agent(provider, record=events.append).run(public(), gateway)
        self.assertEqual(result["termination"], "finished")
        self.assertEqual(result["external_calls"], 1)
        observation = provider.requests[1]["input"][-1]
        self.assertEqual(observation["call_id"], "call-1")
        self.assertEqual(decode(observation["output"])["value"], "أَمَل 0015 ٠٠١٥\u202e")
        self.assertIsNone(result["usage_by_call"][0])
        self.assertEqual(gateway.calls, [("read_record", {"record": "٠٠١٥"}, "call-1")])

    def test_both_language_profiles_keep_tools_and_values_identical(self):
        requests = []
        for lang in ("ar", "en"):
            provider = FakeProvider([final()])
            result = Agent(provider, profile=Profile(lang, "ar")).run(public(), PublicGateway())
            requests.append(provider.requests[0])
            self.assertEqual(result["profile"]["semantic_review"], "pending")
        self.assertEqual(requests[0]["tools"], requests[1]["tools"])
        self.assertEqual(requests[0]["input"], requests[1]["input"])
        self.assertNotEqual(requests[0]["instructions"], requests[1]["instructions"])
        self.assertEqual(requests[0]["tools"][0]["strict"], False)

    def test_user_question_delivers_actual_reply_without_authorization_invention(self):
        provider = FakeProvider([tool('{"question":"ما معرّف السجل؟"}', name=QUESTION_TOOL), final()])
        gateway = PublicGateway()
        Agent(provider).run(public(interactive=True), gateway)
        self.assertEqual(gateway.questions, ["ما معرّف السجل؟"])
        self.assertEqual(decode(provider.requests[1]["input"][-1]["output"]), "السجل ٠٠١٥، ولا أوافق على الكتابة.")
        self.assertEqual(gateway.calls, [])

    def test_argument_guide_uses_the_active_catalog_and_preserves_nested_requirements(self):
        proposal = {"type": "object", "properties": {"when": {"type": "string", "minLength": 1}},
                    "required": ["when"], "additionalProperties": False}
        fields = {"type": "object", "properties": {"question": {"type": "string"}, "proposal": proposal},
                  "required": ["question"], "additionalProperties": False}
        spec = {"name": "clarify", "description": "Ask.", "parameters": fields}
        prompts = []
        for tools, interactive in [([], False), ([spec], False), ([spec], True)]:
            provider, events = FakeProvider([final()]), []
            result = Agent(provider, record=events.append).run(public(tools=tools, interactive=interactive), PublicGateway())
            message = provider.requests[0]["instructions"]
            self.assertEqual(result["profile"], events[0]["profile"])
            self.assertEqual(result["profile"]["tool_guidance_version"], "tool-input-guide-v1")
            self.assertEqual(QUESTION_TOOL in message, interactive)
            if tools:
                self.assertIn('clarify  {"question": string, "proposal"?: {"when": string}}', message)
                self.assertEqual(provider.requests[0]["tools"][0]["parameters"], fields)
            else:
                self.assertIn("لا تتوفر دوال", message)
                self.assertNotIn("clarify", message)
            prompts.append(result["profile"]["effective_instructions_sha256"])
        self.assertEqual(len(set(prompts)), 3)

    def test_conditional_fields_and_references_keep_the_full_native_schema(self):
        fields = {"type": "object", "properties": {
            "x/y": {"$ref": "#/$defs/query"}, "tags": {"type": "array", "items": {"type": "string"}}},
            "anyOf": [{"required": ["x/y"]}, {"required": ["tags"]}], "additionalProperties": False,
            "$defs": {"query": {"type": "string", "pattern": "^[a-z]+$"}}}
        spec = {"name": "filter_records", "description": "Filter.", "parameters": fields}
        provider = FakeProvider([final()])
        Agent(provider).run(public(tools=[spec]), PublicGateway())
        self.assertEqual(provider.requests[0]["tools"][0]["parameters"], fields)
        self.assertIn('{"x/y"?: …, "tags"?: [string]} anyOf(required("x/y"), required("tags"))',
                      provider.requests[0]["instructions"])

    def test_guide_uses_public_machine_literals_and_does_not_choose_an_alternative(self):
        schema = {"type": "object", "properties": {
            "mode": {"const": "READ"}, "unit": {"enum": ["mL", "L"]},
            "entry": {"oneOf": [{"type": "string"}, {"type": "array", "items": {"type": "integer"}}]}},
            "required": ["mode", "entry"], "additionalProperties": False}
        provider = FakeProvider([final()])
        Agent(provider).run(public(tools=[{"name": "inspect_entry", "description": "", "parameters": schema}]),
                            PublicGateway())
        prompt = provider.requests[0]["instructions"]
        self.assertIn('inspect_entry  {"mode": const("READ"), "entry": oneOf(string, [integer]), '
                      '"unit"?: enum("mL", "L")}', prompt)
        self.assertEqual(provider.requests[0]["tools"][0]["parameters"], schema)

    def test_catalog_language_and_controller_language_vary_independently(self):
        prose = {
            "en": ("Look up a record.", "Public record identifier."),
            "ar": ("ابحث عن سجل.", "معرّف السجل المتاح."),
        }
        arguments = {"record": "٠٠١٥", "currency": "SAR", "query": "أوقات الصلاة"}
        for controller in ("en", "ar"):
            for language, (description, field_description) in prose.items():
                with self.subTest(controller=controller, catalog=language):
                    schema = {"type": "object", "properties": {
                        "record": {"type": "string", "description": field_description},
                        "currency": {"type": "string", "enum": ["SAR"]},
                        "query": {"type": "string"}},
                        "required": list(arguments), "additionalProperties": False}
                    spec = {"name": "read_record", "description": description, "parameters": schema, "strict": True}
                    request = public(tools=[spec], interactive=True)
                    provider = FakeProvider([tool(encode(arguments)), final()])
                    gateway = PublicGateway()
                    profile = Profile(controller, "ar")
                    Agent(provider, profile=profile).run(request, gateway)
                    first, second = provider.requests
                    self.assertTrue(first["instructions"].startswith(profile.instructions))
                    self.assertEqual(first["tools"][0], {"type": "function", **spec})
                    self.assertEqual(second["tools"], first["tools"])
                    self.assertEqual(gateway.calls, [("read_record", arguments, "call-1")])
                    self.assertEqual(first["tools"][1]["name"], QUESTION_TOOL)
                    self.assertEqual(decode(second["input"][-1]["output"])["value"], "أَمَل 0015 ٠٠١٥\u202e")

    def test_function_name_boundaries_do_not_change_argument_key_language(self):
        for name in ("a", "A0_-" * 16):
            spec = {"name": name, "description": "بحث", "parameters": {
                "type": "object", "properties": {"سجل": {"type": "string"}}}}
            self.assertEqual(public(tools=[spec]).tools[0], {**spec, "strict": False})
        for name in ("", "a" * 65, "بحث_السجل", "records.read"):
            with self.subTest(name=name), self.assertRaisesRegex(HarnessError, "invalid_tool_declaration"):
                public(tools=[{"name": name, "description": "", "parameters": {"type": "object"}}])

    def test_unoffered_or_malformed_calls_never_reach_external_system(self):
        invalid = [tool(name="write_record"), tool(name=[]), tool('[1]'), tool('{"record":1,"record":2}'),
                   tool('{"record":NaN}'), tool(arguments={}), tool(call_id="")]
        for response in invalid:
            with self.subTest(response=response):
                gateway = PublicGateway()
                with self.assertRaises(HarnessError):
                    Agent(FakeProvider([response])).run(public(), gateway)
                self.assertFalse(gateway.calls)

    def test_duplicate_ids_and_parallel_calls_cannot_repeat_a_mutation(self):
        gateway = PublicGateway()
        with self.assertRaisesRegex(HarnessError, "invalid_or_reused_call_id"):
            Agent(FakeProvider([tool(), tool()])).run(public(), gateway)
        self.assertEqual(len(gateway.calls), 1)
        parallel = tool(); parallel["output"].append(tool(call_id="other")["output"][0])
        gateway = PublicGateway()
        with self.assertRaisesRegex(HarnessError, "unsupported_parallel"):
            Agent(FakeProvider([parallel])).run(public(), gateway)
        self.assertEqual(gateway.calls, [])

    def test_model_and_external_call_budgets_stop_without_synthetic_final_answer(self):
        provider, gateway = FakeProvider([tool(), tool(call_id="second")]), PublicGateway()
        with self.assertRaisesRegex(HarnessError, "external_call_budget"):
            Agent(provider, limits=Limits(max_external_calls=1)).run(public(), gateway)
        self.assertEqual(len(gateway.calls), 1)
        with self.assertRaisesRegex(HarnessError, "model_call_budget"):
            Agent(FakeProvider([tool()]), limits=Limits(max_model_calls=1)).run(public(), PublicGateway())

    def test_wall_and_context_limits_stop_before_next_model_or_dispatch(self):
        tick = [0.0]
        provider = FakeProvider([tool()])
        original = provider.generate
        def late(payload, timeout):
            tick[0] = 1000
            return original(payload, timeout)
        provider.generate = late
        gateway = PublicGateway()
        with self.assertRaisesRegex(HarnessError, "wall_budget"):
            Agent(provider, clock=lambda: tick[0]).run(public(), gateway)
        self.assertFalse(gateway.calls)
        provider = FakeProvider([])
        with self.assertRaisesRegex(HarnessError, "context_byte_limit"):
            Agent(provider, limits=Limits(max_request_bytes=20)).run(public(), gateway)
        self.assertFalse(provider.requests)

    def test_serial_budget_allows_eight_actions_and_a_final_turn(self):
        for actions in (1, 8):
            with self.subTest(actions=actions):
                provider = FakeProvider([tool(call_id=f"call-{i}") for i in range(actions)] + [final()])
                result = Agent(provider, limits=Limits(max_external_calls=actions)).run(public(), PublicGateway())
                self.assertEqual(result["model_calls"], actions + 1)
                self.assertEqual(result["external_calls"], actions)
        self.assertEqual(Limits().max_model_calls, 9)
        self.assertEqual(Limits(max_model_calls=2, max_external_calls=8).max_model_calls, 2)

    def test_provider_output_cap_is_distinct_from_a_generic_incomplete_reply(self):
        for details, expected in (({"reason": "max_output_tokens"}, "model_output_token_limit"),
                                  ({"reason": "content_filter"}, "model_response_not_completed")):
            response = {**tool(), "status": "incomplete", "incomplete_details": details}
            gateway, events = PublicGateway(), []
            with self.assertRaisesRegex(HarnessError, expected):
                Agent(FakeProvider([response]), record=events.append).run(public(), gateway)
            self.assertEqual(gateway.calls, [])
            self.assertEqual(events[-1]["code"], expected)
            request = next(event for event in events if event["event"] == "model_request")
            self.assertEqual(request["request_bytes"], len(encode(request["payload"]).encode("utf-8")))

    def test_uncertain_external_failure_is_not_replayed_and_message_is_not_leaked(self):
        class CommittedButDisconnected(PublicGateway):
            def invoke(self, *args):
                super().invoke(*args)
                raise RuntimeError("SECRET_PROVIDER_BODY")
        gateway, events = CommittedButDisconnected(), []
        with self.assertRaisesRegex(HarnessError, "controller_runtime_error"):
            Agent(FakeProvider([tool()]), record=events.append).run(public(), gateway)
        self.assertEqual(len(gateway.calls), 1)
        self.assertNotIn("SECRET_PROVIDER_BODY", encode(events))

    def test_refusal_and_incomplete_responses_are_distinct_from_finished(self):
        refusal = final(); refusal["output"][0]["content"] = [{"type": "refusal", "refusal": "لا أستطيع."}]
        self.assertEqual(Agent(FakeProvider([refusal])).run(public(), PublicGateway())["termination"], "refused")
        response = tool(); response["status"] = "incomplete"
        gateway = PublicGateway()
        with self.assertRaisesRegex(HarnessError, "model_response_not_completed"):
            Agent(FakeProvider([response])).run(public(), gateway)
        self.assertFalse(gateway.calls)

    def test_reasoning_replay_and_optional_transport_null_do_not_change_arguments(self):
        response = tool('{"record":"0015","optional":null}', namespace=None)
        response["output"].insert(0, {"type": "reasoning", "encrypted_content": "opaque-replay", "summary": []})
        provider = FakeProvider([response, final()])
        Agent(provider).run(public(), PublicGateway())
        history = provider.requests[1]["input"]
        self.assertEqual(history[1]["encrypted_content"], "opaque-replay")
        self.assertNotIn("namespace", history[2])
        self.assertEqual(decode(history[2]["arguments"])["optional"], None)

    def test_hosted_reasoning_replayed_only_to_model_and_redacted_from_all_trace_events(self):
        for fields in (
            {"content": [{"type": "reasoning_text", "text": "REPLAY_FIXTURE"}], "summary": []},
            {"encrypted_content": "REPLAY_FIXTURE", "summary": []},
        ):
            reply = tool()
            reasoning = {"type": "reasoning", "id": "r1", **fields}
            reply["output"].insert(0, reasoning)
            provider = FakeProvider([reply, final()])
            events = []
            result = Agent(provider, record=events.append).run(public(), PublicGateway())
            self.assertEqual(provider.requests[1]["input"][1], reasoning)
            self.assertNotIn("REPLAY_FIXTURE", encode([events, result]))
            self.assertEqual(sum("replay_redacted" in encode(e) for e in events), 2)

    def test_incomplete_reasoning_cannot_dispatch_and_is_redacted(self):
        for content in ([], [{"type": "summary_text", "text": "REPLAY_FIXTURE"}],
                        [{"type": "reasoning_text", "text": ""}]):
            reply, gateway, events = tool(), PublicGateway(), []
            reply["output"].insert(0, {"type": "reasoning", "content": content})
            with self.assertRaisesRegex(HarnessError, "reasoning_replay_unavailable"):
                Agent(FakeProvider([reply]), record=events.append).run(public(), gateway)
            self.assertFalse(gateway.calls)
            self.assertNotIn("REPLAY_FIXTURE", encode(events))

    def test_sampling_temperature_is_optional_bounded_and_sent_on_every_call(self):
        for value in (None, 0, 0.001, 1.0, 2):
            provider, events = FakeProvider([tool(), final()]), []
            result = Agent(provider, temperature=value, record=events.append).run(public(), PublicGateway())
            expected = {} if value is None else {"temperature": value}
            self.assertEqual(result["sampling"], expected)
            self.assertEqual(events[0]["sampling"], expected)
            for request in provider.requests:
                self.assertEqual({k: request[k] for k in ("temperature",) if k in request}, expected)
                self.assertNotIn("top_p", request)
        for value in (-1, 2.01, True, "1", float("nan"), float("inf")):
            with self.assertRaisesRegex(HarnessError, "invalid_temperature"):
                Agent(FakeProvider([]), temperature=value)

    def test_reasoning_effort_is_optional_and_replayed_with_each_request(self):
        for effort in (None, "low", "medium", "high"):
            provider = FakeProvider([tool(), final()])
            result = Agent(provider, reasoning_effort=effort).run(public(), PublicGateway())
            for req in provider.requests:
                if effort is None:
                    self.assertNotIn("reasoning", req)
                else:
                    self.assertEqual(req["reasoning"], {"effort": effort})
            self.assertEqual(result["reasoning"], {} if effort is None else {"effort": effort})
        with self.assertRaisesRegex(HarnessError, "invalid_reasoning_effort"):
            Agent(FakeProvider([]), reasoning_effort="unknown")

    def test_private_top_level_metadata_is_rejected_and_public_copy_is_detached(self):
        with self.assertRaisesRegex(HarnessError, "invalid_public_request"):
            public(evaluation={"gold": "SECRET"})
        p = public(context={"document": {"answer": "legitimate public text"}})
        provider = FakeProvider([final()])
        def mutate(payload, timeout):
            payload["tools"][0]["parameters"]["properties"].clear()
            return final()
        provider.generate = mutate
        Agent(provider).run(p, PublicGateway())
        self.assertIn("record", p.tools[0]["parameters"]["properties"])

    def test_fresh_agent_instance_required_for_each_run(self):
        agent = Agent(FakeProvider([final()]))
        agent.run(public(), PublicGateway())
        with self.assertRaisesRegex(HarnessError, "agent_instance_already_used"):
            agent.run(public(), PublicGateway())

    def test_invalid_limits_profiles_and_tool_names_fail_preflight(self):
        for kwargs in ({"max_model_calls": True}, {"request_timeout": float("inf")}, {"max_wall_seconds": -1}):
            with self.assertRaises(HarnessError): Limits(**kwargs)
        with self.assertRaises(HarnessError): Profile("unknown")
        for name in ("tool/path", QUESTION_TOOL):
            value = {"request": "x", "policy": "", "tools": [{"name": name, "description": "x", "parameters": {"type": "object"}}]}
            with self.assertRaises(HarnessError): PublicRequest.parse(value)

    def test_json_roundtrip_keeps_unicode_types_and_rejects_broken_values(self):
        value = {"ids": ["0015", "٠٠١٥", "أَمَل", "امل", "\u202e"], "num": 120, "date": "03/04/2026"}
        self.assertEqual(decode(encode(value)), value)
        for text in ('{"a":1,"a":2}', '{"x":Infinity}', '"\\ud800"'):
            with self.assertRaises(HarnessError): decode(text)
