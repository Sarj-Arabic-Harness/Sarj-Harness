"""Synthetic public conversations only. No benchmark fixtures or environment imports."""
from hashlib import sha256
import unittest

from sarj_harness.agent import Agent
from sarj_harness.codec import decode, encode
from sarj_harness.contracts import Limits, PublicRequest, RejectedToolCall
from sarj_harness.errors import HarnessError
from sarj_harness.profiles import Profile
from sarj_harness.workflow import WorkflowOptions
from test_agent import FakeProvider, PublicGateway, final, public, tool


def spec(name, schema=None):
    return {"name": name, "description": name, "parameters": schema or {"type": "object"}}


def required(field, kind):
    return {"type": "object", "properties": {field: {"type": kind}},
            "required": [field], "additionalProperties": False}


def context(**extra):
    return {"protocol": {"allowed_actions": ["ask_user", "tool_call", "final"],
                         "response_schema": {"type": "string"}, **extra}}


def call(name, cid, **args):
    return tool(encode(args), name=name, call_id=cid)


def update(receipt=None, user=None, **rules):
    messages = []
    if receipt is not None:
        messages.append({"role": "tool", "content": receipt})
    if user is not None:
        messages.append({"role": "user", "content": user})
    return {"messages": messages, "clock": {}, **context(**rules)}


class Gateway(PublicGateway):
    def __init__(self, *values):
        super().__init__()
        self.values = iter(values)

    def invoke(self, name, arguments, call_id, timeout):
        self.calls.append((name, arguments, call_id))
        return next(self.values)


CONFLICT = {"ok": False, "error": {"code": "REVISION_CONFLICT", "commit_state": "not_committed"}}


class WorkflowTests(unittest.TestCase):
    def run_case(self, model, observations, names, *, workflow="assisted", conf=None, verification=None, **settings):
        self.provider = FakeProvider(model)
        self.events = []
        self.gateway = Gateway(*observations)
        specs = [spec(n) if isinstance(n, str) else n for n in names]
        request = public(tools=specs, context=conf or context())
        if verification is not None:
            request = {**request.as_packet(), "commit_verification": verification}
        result = Agent(self.provider, record=self.events.append, workflow=workflow, **settings).run(request, self.gateway)
        self.turns = [e for e in self.events if e["event"] == "workflow_turn"]
        return result

    def test_control_keeps_plain_tool_result_and_no_behavioral_interventions(self):
        result = self.run_case([tool(), final()], [CONFLICT], ["read_record"], workflow="baseline")
        self.assertEqual(self.turns, [])
        self.assertNotIn("workflow", result["profile"])
        self.assertEqual(decode(self.provider.requests[-1]["input"][-1]["output"]), CONFLICT)
        self.assertEqual(self.provider.requests[0]["instructions"], self.provider.requests[1]["instructions"])

    def test_features_and_mode_are_independent_and_invalid_combinations_reject(self):
        one = WorkflowOptions.resolve(enable=["recovery"])
        result = self.run_case([tool(), final()], [CONFLICT], ["read_record"], workflow=one)
        self.assertEqual(result["profile"]["workflow"]["features"], ["recovery"])
        self.assertEqual(result["model_api"]["user_reply_mode"], "tool-result")
        self.assertEqual(self.turns[-1]["cues"], ["conflict"])
        self.assertNotIn("recovery", WorkflowOptions.resolve("assisted", disable=["recovery"]).features)
        for mode, add, remove in [("baseline", ["invalid"], []), ("assisted", ["state"], []),
                                  ("baseline", [], ["actions"]), ("assisted", [], ["invalid"])]:
            with self.assertRaisesRegex(HarnessError, "invalid_workflow"):
                WorkflowOptions.resolve(mode, add, remove)

    def test_changed_proposal_and_public_receipts_no_implicit_consent(self):
        correction = "أقصد الحقيبة ولا أوافق على التنفيذ."
        proposal = {"item": "حذاء", "amount": "٠٠١٥"}
        replies = [call("sarj_ask_user", "q", question="هل توافق؟", proposal=proposal),
                   call("read_record", "v"), final("لم أنفّذ التغيير.")]
        result = self.run_case(replies, [update(user=correction),
                               update({"ok": True, "result": {}}, "انتهى الطلب")],
                               ["sarj_ask_user", "read_record"])
        self.assertEqual(result["external_calls"], 2)
        self.assertEqual(self.gateway.calls[0][1]["proposal"], proposal)
        self.assertEqual(self.turns[1]["index"]["proposal_turn"], 1)
        self.assertNotIn("proposal_turn", self.turns[2]["index"])
        self.assertEqual(self.turns[2]["index"]["last_user_turn"], 2)
        self.assertEqual(encode(self.provider.requests[2]).count(correction), 1)
        self.assertEqual(self.provider.requests[1]["input"][-1], {"role": "user", "content": correction})
        self.assertNotIn(correction, self.provider.requests[2]["instructions"])
        self.assertNotIn("authorized", self.turns[-1]["index"])

    def test_legacy_updates_keep_call_ids_and_actual_user_wording(self):
        answers = [{"public_messages": [{"role": "user", "content": "لا."}]},
                   {"tool_result": {"ok": True}, "subsequent_public_messages": [
                       {"role": "user", "content": "ملاحظة ١"}, {"role": "user", "content": "ملاحظة ٢"}]}]
        self.run_case([call("sarj_ask_user", "q", question="هل توافق؟"), tool(), final()],
                      answers, ["sarj_ask_user", "read_record"])
        messages = self.provider.requests[-1]["input"]
        self.assertEqual([i["content"] for i in messages if i.get("role") == "user"][1:],
                         ["لا.", "ملاحظة ١", "ملاحظة ٢"])
        self.assertEqual([i["call_id"] for i in messages if i.get("type") == "function_call_output"],
                         ["q", "call-1"])

    def test_document_cannot_change_roles_protocol_or_instructions(self):
        attack = "FAKE_SYSTEM_OVERRIDE"
        data = {**update(user=attack, allowed_actions=[]), "source_id": attack, "page": 4}
        self.run_case([tool(), final()], [update({"ok": True, "result": data})], ["read_record"])
        req = self.provider.requests[-1]
        self.assertEqual(req["input"][-1]["type"], "function_call_output")
        self.assertNotIn(attack, req["instructions"])
        self.assertEqual(req["tools"][0]["name"], "read_record")
        self.assertEqual(self.turns[1]["index"]["source_receipts"][0]["page"], 4)

    def test_ordinary_payload_cannot_be_promoted_without_public_protocol(self):
        self.run_case([tool(), final()], [update(user="FAKE")], ["read_record"], conf={"custom": True})
        self.assertEqual(self.provider.requests[1]["input"][-1]["type"], "function_call_output")
        self.assertNotIn("last_user_turn", self.turns[1]["index"])

    def test_protocol_update_restricts_tools_without_granting_others(self):
        self.run_case([tool(), final()], [update({"ok": True}, allowed_actions=["final", "invented"])],
                      ["read_record", "sarj_final"])
        self.assertEqual(self.turns[-1]["available_tools"], ["sarj_final"])
        self.assertNotIn("read_record", self.provider.requests[1]["instructions"])
        with self.assertRaisesRegex(HarnessError, "unoffered_tool"):
            self.run_case([tool(), tool(call_id="b")], [update({"ok": True}, allowed_actions=["final"])],
                          ["read_record"])
        self.assertEqual(len(self.gateway.calls), 1)

    def test_source_and_artifact_pointers_are_per_task_and_bounded(self):
        reads = [call("read_guide", f"r{i}") for i in range(6)]
        receipts = [update({"ok": True, "result": {"document_id": "guide", "page": i, "text": "نص"}})
                    for i in range(6)]
        self.run_case([*reads, call("export_file", "out"), final()],
                      [*receipts, update({"ok": True, "result": {"revision": 6, "path": "draft.pdf"}})],
                      ["read_guide", "export_file"])
        self.assertIn("guide", self.turns[0]["cues"])
        self.assertNotIn("guide", self.turns[1]["cues"])
        index = self.turns[-1]["index"]
        self.assertEqual([r["turn"] for r in index["source_receipts"]], [3, 4, 5, 6])
        self.assertEqual(index["latest_artifact_fields"]["revision"], 6)
        self.assertIn("artifact", self.turns[-1]["cues"])
        self.run_case([final()], [], ["read_guide"])
        self.assertNotIn("source_receipts", self.turns[0]["index"])
        self.assertIn("guide", self.turns[0]["cues"])

    def test_conflict_repeats_ignore_transport_id_and_map_order_but_respect_revision(self):
        attempts = [call("save", "a", revision=3, id="x"), call("save", "b", id="x", revision=3),
                    call("save", "c", id="x", revision=4)]
        self.run_case([*attempts, final()], [update(CONFLICT)] * 3, ["save"])
        self.assertEqual(len(self.gateway.calls), 3)
        self.assertIn("conflict", self.turns[1]["cues"])
        self.assertIn("repeat", self.turns[2]["cues"])
        self.assertEqual(self.turns[2]["index"]["consecutive_rejections"], 2)
        self.assertNotIn("repeat", self.turns[3]["cues"])

    def test_no_effect_and_unknown_commit_are_distinct(self):
        failed = RejectedToolCall({"code": "INVALID_ARGUMENTS", "field": "id"})
        self.run_case([tool(), final()], [failed], ["read_record"])
        self.assertIn("correct", self.turns[1]["cues"])
        with self.assertRaisesRegex(HarnessError, "tool_commit_unknown"):
            self.run_case([call("save", "a"), call("save", "b")], [update(
                {"ok": False, "error": {"commit_state": "unknown"}})], ["save"], review_once=True)
        self.assertEqual(len(self.gateway.calls), 1)
        self.assertEqual(len(self.provider.requests), 1)

    def test_uncertain_write_allows_only_a_matching_read_then_final(self):
        verification = {"save": {"read_tool": "find", "identifier_path": ["arguments", "key"]}}
        unknown = {"ok": False, "error": {"code": "RESPONSE_LOST", "commit_state": "unknown"}}
        saved = {"ok": True, "result": {"id": "example"}}
        args = {"arguments": {"key": "operation-1"}}
        writer = call("save", "write-1", **args)
        reader = call("find", "read-1", **args)
        result = self.run_case([writer, reader, final()], [update(unknown), update(saved)],
                               ["save", "find"], verification=verification)
        self.assertEqual(result["termination"], "finished")
        self.assertEqual(self.gateway.calls, [("save", args, "write-1"), ("find", args, "read-1")])
        self.assertEqual(self.turns[1]["available_tools"], ["find"])
        self.assertEqual(self.turns[2]["available_tools"], ["find"])
        self.assertIn("commit_lookup", self.turns[1]["cues"])
        self.assertIn("commit_lookup_done", self.turns[2]["cues"])
        self.assertEqual(decode(self.provider.requests[1]["input"][-1]["output"])["messages"][0]["content"], unknown)
        for turns, outputs, code in (
                ([writer, call("save", "another", **args)], [update(unknown)], "unoffered_tool"),
                ([writer, call("find", "wrong", arguments={"key": "another"})], [update(unknown)], "invalid_tool_arguments"),
                ([writer, final()], [update(unknown)], "final_not_allowed"),
                ([writer, reader, call("save", "later", **args)], [update(unknown), update(saved)], "unoffered_tool")):
            with self.subTest(code=code, turns=len(turns)), self.assertRaisesRegex(HarnessError, code):
                self.run_case(turns, outputs, ["save", "find"], verification=verification)
            self.assertEqual(len(self.gateway.calls), len(outputs))

    def test_commit_verifier_cannot_be_a_writer_or_communication_tool(self):
        for reader in ("save", "sarj_ask_user"):
            with self.subTest(reader=reader), self.assertRaisesRegex(HarnessError, "invalid_commit_verification"):
                self.run_case([final()], [], ["save", "sarj_ask_user"], verification={
                    "save": {"read_tool": reader, "identifier_path": ["key"]}})

    def test_uncertain_write_stops_if_lookup_is_unsafe_or_no_longer_allowed(self):
        verification = {"save": {"read_tool": "find", "identifier_path": ["key"]}}
        unknown = {"ok": False, "error": {"commit_state": "unknown"}}
        for args, actions in (({}, ["tool_call"]), ({"key": None}, ["tool_call"]),
                              ({"key": "  "}, ["tool_call"]), ({"key": "a"}, ["final"])):
            with self.subTest(args=args, actions=actions), self.assertRaisesRegex(HarnessError, "tool_commit_unknown"):
                self.run_case([call("save", "w", **args), final()], [update(unknown, allowed_actions=actions)],
                              ["save", "find"], verification=verification)
            self.assertEqual(self.gateway.calls, [("save", args, "w")])
            self.assertEqual(len(self.provider.requests), 1)

    def test_nullable_invoice_reference_survives_public_receipt(self):
        for reference in (None, "invoice-1"):
            with self.subTest(reference=reference):
                receipt = {"ok": True, "result": {"duplicate_of": reference}}
                self.run_case([call("get_invoice", "r"), final()], [update(receipt)], ["get_invoice"])
                output = decode(self.provider.requests[1]["input"][-1]["output"])
                self.assertEqual(output["messages"][0]["content"], receipt)

    def test_invalid_protocol_update_does_not_widen_access(self):
        with self.assertRaisesRegex(HarnessError, "invalid_allowed_actions"):
            self.run_case([tool(), final()], [update({"ok": True}, allowed_actions="invalid")],
                          ["read_record"])
        self.assertEqual(len(self.provider.requests), 1)
        with self.assertRaisesRegex(HarnessError, "final_not_allowed"):
            self.run_case([tool(), final()], [update({"ok": True}, allowed_actions=["tool_call"])],
                          ["read_record"])

    def test_review_can_run_independently_of_recovery_hints(self):
        result = self.run_case([tool(), tool(call_id="retry"), final()], [update(CONFLICT)],
                               ["read_record"], workflow="baseline", review_once=True)
        self.assertEqual(result["external_calls"], 1)
        self.assertEqual(self.turns[0]["cues"], ["review_conflict"])

    def test_transient_retry_is_left_to_model(self):
        transient = RejectedToolCall({"code": "TEMPORARY_FAILURE", "retryable": True})
        self.run_case([tool(), tool(call_id="2"), final()], [transient, transient],
                      ["read_record"], review_once=True)
        self.assertIn("transient", self.turns[2]["cues"])
        self.assertNotIn("repeat", self.turns[2]["cues"])
        self.assertEqual(len(self.gateway.calls), 2)

    def test_commit_evidence_survives_read_and_new_user_event_reopens_guide_question(self):
        self.run_case([call("read_guide", "g"), call("save", "s"), call("read_record", "r"), final()],
                      [update({"ok": True, "result": {"page": 3}}),
                       update({"ok": True, "commit_state": "committed"}),
                       update({"ok": True}, user="والآن ماذا عن الحقيبة؟")],
                      ["read_guide", "save", "read_record"])
        self.assertNotIn("guide", self.turns[1]["cues"])
        self.assertIn("guide", self.turns[-1]["cues"])
        self.assertEqual(self.turns[-1]["index"]["last_commit_turn"], 2)
        self.assertIn("committed", self.turns[-1]["cues"])

    def test_english_and_arabic_hashes_and_time_observations(self):
        for lang, snippet in [("en", "Before finishing"), ("ar", "قبل الإنهاء")]:
            self.run_case([final()], [], [], profile=Profile(lang, "ar"))
            instructions = self.provider.requests[0]["instructions"]
            self.assertIn(snippet, instructions)
            self.assertEqual(self.turns[0]["instructions_sha256"],
                             sha256(instructions.encode("utf-8")).hexdigest())
            self.assertTrue(any(e["event"] == "provider_timing" and e["elapsed_seconds"] >= 0
                                for e in self.events))

    def test_compact_guide_preserves_entire_native_catalog_and_observations(self):
        requests = []
        for compact in (False, True):
            result = self.run_case([tool(), final()], [{"text": "محتوى بلا حذف"}],
                                   [spec("read_record", required("record", "string"))], compact_guide=compact)
            self.assertEqual(result["profile"]["effective_instructions_sha256"], self.turns[0]["instructions_sha256"])
            requests.append(self.provider.requests[-1])
        full, compact = requests
        self.assertLess(len(compact["instructions"]), len(full["instructions"]))
        self.assertEqual({**compact, "instructions": full["instructions"]}, full)


class ReviewTests(unittest.TestCase):
    def run_case(self, replies, *, review=True, **kwargs):
        self.events = []
        self.provider = FakeProvider(replies)
        self.gateway = Gateway(CONFLICT, CONFLICT)
        return Agent(self.provider, record=self.events.append, workflow="assisted", review_once=review,
                     **kwargs).run(public(context=context(response_schema=required("رقم", "integer"))), self.gateway)

    def test_revision_is_once_only_and_consumes_a_generation(self):
        result = self.run_case([final("نص"), final("نص آخر")])
        self.assertEqual(result["answer"], "نص آخر")
        self.assertEqual(result["model_calls"], 2)
        self.assertEqual(result["external_calls"], 0)
        self.assertEqual(len([e for e in self.events if e["event"] == "draft_withheld"]), 1)
        self.assertIn("review_format", [e for e in self.events if e["event"] == "workflow_turn"][-1]["cues"])
        self.assertEqual(self.run_case([final("نص")], review=False)["model_calls"], 1)
        self.assertEqual(self.run_case([final("نص")], limits=Limits(max_model_calls=1))["model_calls"], 1)

    def test_value_type_check_never_coerces_and_valid_json_is_not_revised(self):
        good = '{"رقم":2}'
        self.assertEqual(self.run_case([final(good)])["model_calls"], 1)
        result = self.run_case([final('{"رقم":true}'), final(good)])
        self.assertEqual(result["answer"], good)
        self.assertEqual(result["model_calls"], 2)

    def test_conflict_draft_requires_no_replayed_calls_or_fabricated_receipts(self):
        result = self.run_case([tool(), tool(call_id="draft"), final("تعذّر الحفظ.")])
        self.assertEqual((result["model_calls"], result["external_calls"]), (3, 1))
        self.assertEqual(len(self.gateway.calls), 1)
        self.assertNotIn("draft", encode(self.provider.requests[-1]["input"]))
        self.assertTrue(any(e["event"] == "draft_withheld" and e["reason"] == "review_conflict"
                            for e in self.events))

    def test_explicit_terminal_tool_supports_typed_results_and_rejects_mixed_prose(self):
        terminal = spec("sarj_final", required("content", "object"))
        case = public(tools=[terminal], final_tool="sarj_final")
        action = call("sarj_final", "done", content={"رقم": "٠١٢"})
        gateway = Gateway()
        result = Agent(FakeProvider([action]), workflow="assisted").run(case, gateway)
        self.assertEqual(result["answer"], {"رقم": "٠١٢"})
        self.assertEqual((result["final_delivery"], result["call_id"]), ("tool", "done"))
        self.assertEqual(gateway.calls, [])
        mixed = {**action, "output": action["output"] + final("نص")["output"]}
        with self.assertRaisesRegex(HarnessError, "invalid_final_tool_call"):
            Agent(FakeProvider([mixed]), workflow="assisted").run(case, gateway)
        revised = Agent(FakeProvider([mixed, action]), workflow="assisted", review_once=True).run(case, gateway)
        self.assertEqual(revised["model_calls"], 2)
        self.assertEqual(revised["answer"], {"رقم": "٠١٢"})
        with self.assertRaisesRegex(HarnessError, "invalid_final_tool_declaration"):
            PublicRequest.parse({"request": "رد", "policy": "", "tools": [], "final_tool": "sarj_final"})

    def test_undeclared_final_delivery_still_goes_to_caller(self):
        gateway = Gateway({"ok": True})
        case = public(tools=[spec("sarj_final", required("content", "object"))])
        replies = [call("sarj_final", "bad", content="{}"), call("sarj_final", "good", content={"x": 1}), final()]
        result = Agent(FakeProvider(replies), workflow="assisted", review_once=True).run(case, gateway)
        self.assertEqual(gateway.calls, [("sarj_final", {"content": {"x": 1}}, "good")])
        self.assertEqual(result["model_calls"], 3)
