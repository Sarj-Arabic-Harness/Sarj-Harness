import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from sarj_harness.agent import Agent
from sarj_harness.codec import decode, encode
from sarj_harness.contracts import QUESTION_TOOL
from sarj_harness.deployment import load_deployment
from sarj_harness.errors import HarnessError
from sarj_harness.messages import MESSAGES
from sarj_harness.provider import create_provider
from test_agent import FakeProvider, PublicGateway, final, public, tool
from test_provider_cli import HTTPFixture


def message(blocks, reason):
    return {"type": "message", "role": "assistant", "model": "fixture/claude", "content": blocks, "stop_reason": reason,
            "usage": {"input_tokens": 124, "cache_read_input_tokens": 13, "cache_creation_input_tokens": 2, "output_tokens": 5}}


def call(name, arguments, cid):
    return {"type": "tool_use", "id": cid, "name": name, "input": arguments}


def text_block(text):
    return {"type": "text", "text": text}


class TurnContractTests(unittest.TestCase):
    def test_versioned_begin_and_legacy_begin_share_the_public_contract(self):
        packet = decode((Path(__file__).resolve().parents[1] / "examples" / "paired-catalog.jsonl").read_text())
        cmd = [sys.executable, "-m", "sarj_harness", "--check-catalogs"]
        outputs = []
        for version in (None, 1, 2, True):
            begin = packet if version is None else {**packet, "protocol_version": version}
            result = subprocess.run(cmd, input=encode(begin) + "\n", text=True, capture_output=True, timeout=5)
            receipt = decode(result.stdout)
            if version is None or type(version) is int and version == 1:
                outputs.append(receipt["catalogs"])
                self.assertEqual(receipt.get("protocol_version"), version)
            else:
                self.assertEqual(receipt["code"], "unsupported_public_protocol_version")
        self.assertEqual(outputs[0], outputs[1])

    def test_messages_cli_observes_arabic_consent_correction_rejection_and_one_write(self):
        question = "هل توافق على نشر النسخة ١٢؟"
        user = "لا تنشر النسخة ١٢. أوافق على نشر النسخة ١٣ فقط."
        tool_spec = {"name": "publish", "description": "انشر النسخة المسموح بها.", "strict": True,
                     "parameters": {"type": "object", "properties": {"revision": {"type": "string"}},
                                    "required": ["revision"], "additionalProperties": False}}
        opening = {"kind": "begin", "public": {"request": "اطلب إذني قبل النشر.", "policy": "اطلب موافقة محددة.",
                                               "tools": [tool_spec], "interactive": True}}
        thought = {"type": "thinking", "thinking": "PRIVATE_TEST_REPLAY", "signature": "SIGNED_TEST_REPLAY"}
        replies = [message([thought, text_block("سأستوضح أولاً."), call(QUESTION_TOOL, {"question": question}, "q")], "tool_use"),
                   message([call("publish", {}, "bad")], "tool_use"),
                   message([call("publish", {"revision": "١٣"}, "ok")], "tool_use"),
                   message([text_block("نُشرت النسخة ١٣.")], "end_turn")]
        published = []
        with tempfile.TemporaryDirectory() as tmp, HTTPFixture(replies) as http:
            trace = Path(tmp) / "trace.jsonl"
            cmd = [sys.executable, "-m", "sarj_harness", "--model", "fixture/claude", "--provider", "anthropic-messages",
                   "--endpoint", http.endpoint, "--api-key-env", "FIXTURE_AUTH", "--user-reply-mode", "user-message",
                   "--max-model-calls", "4", "--max-external-calls", "3", "--trace", str(trace)]
            with subprocess.Popen(cmd, encoding="utf-8", stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, env={**os.environ, "FIXTURE_AUTH": "DUMMY_MESSAGES_KEY"}) as child:
                def send(packet):
                    child.stdin.write(encode(packet) + "\n")
                    child.stdin.flush()
                send(opening)
                ask = decode(child.stdout.readline())
                self.assertEqual(ask, {"kind": "user_request", "call_id": "q", "question": question})
                send({"kind": "user_response", "call_id": ask["call_id"], "text": user})
                for _ in range(2):
                    event = decode(child.stdout.readline())
                    self.assertEqual((event["kind"], event["tool"]), ("tool_request", "publish"))
                    if "revision" not in event["arguments"]:
                        self.assertEqual(published, [])
                        send({"kind": "tool_error", "call_id": event["call_id"], "disposition": "correctable",
                              "error": {"code": "missing_field", "field": "revision"}})
                    else:
                        self.assertEqual(event["arguments"], {"revision": "١٣"})
                        published.append(event["arguments"]["revision"])
                        send({"kind": "tool_response", "call_id": event["call_id"], "value": {"saved": list(published)}})
                result = decode(child.stdout.readline())
                child.stdin.close()
                self.assertEqual(child.wait(timeout=5), 0)
            self.assertEqual(published, ["١٣"])
            self.assertEqual((result["answer"], result["external_calls"], result["model_calls"]), ("نُشرت النسخة ١٣.", 3, 4))
            self.assertEqual(result["usage_by_call"][0], {"input_tokens": 139, "output_tokens": 5, "total_tokens": 144})
            first, after_ask, after_error, last = http.requests
            self.assertEqual(first["tools"][0]["input_schema"], tool_spec["parameters"])
            self.assertTrue(first["tools"][0]["strict"] and first["tool_choice"]["disable_parallel_tool_use"])
            self.assertTrue("system" in first and "instructions" not in first)
            self.assertEqual(after_ask["messages"][-2]["content"][0], thought)
            self.assertEqual(after_ask["messages"][-1], {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "q", "content": encode({"user_reply_received": True})}, text_block(user)]})
            rejected = after_error["messages"][-1]["content"][0]
            self.assertTrue(rejected["is_error"])
            self.assertEqual((rejected["tool_use_id"], decode(rejected["content"])["error"]["field"]), ("bad", "revision"))
            self.assertEqual(decode(last["messages"][-1]["content"][0]["content"])["saved"], ["١٣"])
            self.assertNotIn("PRIVATE_TEST_REPLAY", trace.read_text())
            self.assertNotIn("SIGNED_TEST_REPLAY", trace.read_text())
            self.assertNotIn("DUMMY_MESSAGES_KEY", trace.read_text())
            events = [decode(line) for line in trace.read_text().splitlines()]
            generated = next(e for e in events if e["event"] == "assistant_turn")
            self.assertEqual([i["kind"] for i in generated["items"]], ["text", "call"])
            sent = [e["packet"] for e in events if e["event"] == "wire_sent"]
            self.assertEqual([p["kind"] for p in sent], ["user_request", "tool_request", "tool_request", "final"])
            self.assertNotIn("سأستوضح", encode(sent))
            self.assertEqual([e["reply"] for e in events if e["event"] == "user_reply_received"], [user])

    def test_messages_truncation_parallel_malformed_reasoning_and_plain_text(self):
        actions = [call("read_record", {"record": "٢"}, "x"), call("read_record", {"record": "٣"}, "y")]
        cases = [(message(actions[:1], "max_tokens"), "model_output_token_limit"),
                 (message(actions, "tool_use"), "unsupported_parallel_or_refused_call"),
                 (message([{"type": "thinking", "thinking": "a"}, *actions[:1]], "tool_use"), "reasoning_replay_unavailable"),
                 (message([{"type": "redacted_thinking", "data": ""}, *actions[:1]], "tool_use"), "reasoning_replay_unavailable"),
                 (message(actions[:1], "end_turn"), "unsupported_model_output")]
        for raw, code in cases:
            provider = FakeProvider([raw])
            provider.wire = MESSAGES
            gateway = PublicGateway()
            with self.subTest(code=code), self.assertRaisesRegex(HarnessError, code):
                Agent(provider).run(public(), gateway)
            self.assertEqual(gateway.calls, [])
        for looks_like_action in ('{"name":"read_record","arguments":{"record":"٠١"}}', "هل توافق على نشر هذه المسودة؟"):
            provider = FakeProvider([message([text_block(looks_like_action)], "end_turn")])
            provider.wire = MESSAGES
            gateway = PublicGateway()
            result = Agent(provider).run(public(interactive=True), gateway)
            self.assertEqual(result["answer"], looks_like_action)
            self.assertEqual((gateway.calls, gateway.questions), ([], []))

    def test_definite_rejection_and_uncertain_commit_never_retry_automatically(self):
        packet = {"kind": "begin", "public": {"request": "اقرأ.", "policy": "", "tools": [
            {"name": "read_record", "description": "اقرأ", "parameters": {"type": "object"}}]}}
        for disposition, cid, code in [("unknown_commit", "call-1", "tool_commit_unknown"),
                                      ("terminal", "call-1", "external_tool_error"),
                                      ("correctable", "another-id", "invalid_tool_error"),
                                      ("correctable", "call-1", "external_call_budget_exhausted")]:
            with self.subTest(disposition=disposition, code=code), HTTPFixture([tool(), tool(call_id="retry")]) as http:
                answer = {"kind": "tool_error", "call_id": cid, "disposition": disposition, "error": {"code": "invalid"}}
                proc = subprocess.run([sys.executable, "-m", "sarj_harness", "--model", "fixture", "--endpoint", http.endpoint,
                                       "--max-external-calls", "1", "--max-model-calls", "2"], text=True, capture_output=True,
                                      env={**os.environ, "OPENAI_API_KEY": "TEST"}, timeout=5,
                                      input=encode(packet) + "\n" + encode(answer) + "\n")
                output = [decode(s) for s in proc.stdout.splitlines()]
                self.assertEqual([p["kind"] for p in output], ["tool_request", "error"])
                self.assertEqual(output[-1]["code"], code)
                self.assertEqual(len(http.requests), 2 if code == "external_call_budget_exhausted" else 1)

    def test_debug_extensions_cannot_restore_redacted_reasoning_in_trace(self):
        reply = final("حسنًا.", input_messages=[{"reasoning_content": "TRACE_CANARY"}],
                      output_messages=[{"reasoning": "TRACE_CANARY"}])
        events = []
        Agent(FakeProvider([reply]), record=events.append).run(public(), PublicGateway())
        self.assertNotIn("TRACE_CANARY", encode(events))

    def test_named_deployments_run_and_require_an_explicit_endpoint(self):
        for name, wire in (("fanar", "responses"), ("qwen", "responses"), ("jais", "chat-completions"), ("k2", "chat-completions")):
            config = load_deployment(name)
            self.assertEqual((config.name, config.provider, len(config.revision)), (name, wire, 40))
        cfg = load_deployment("fanar")
        args = [sys.executable, "-m", "sarj_harness", "--deployment", "fanar"]
        env = dict(os.environ)
        env.pop(cfg.endpoint_env, None)
        env.pop(cfg.api_key_env, None)
        missing = subprocess.run(args, input="", text=True, capture_output=True, env=env, timeout=5)
        self.assertEqual(decode(missing.stdout)["code"], "missing_deployment_endpoint")
        with HTTPFixture([final()]) as http:
            env[cfg.endpoint_env] = http.endpoint
            opening = {"kind": "begin", "public": {"request": "مرحبًا", "tools": [], "policy": ""}}
            ran = subprocess.run([*args, "--allow-unauthenticated-loopback"], input=encode(opening) + "\n", text=True,
                                 capture_output=True, env=env, timeout=5)
            self.assertEqual(ran.returncode, 0, ran.stdout)
            self.assertEqual(http.requests[0]["model"], cfg.model)
            self.assertEqual(decode(ran.stdout)["model_api"]["deployment"], cfg.receipt())
        with self.assertRaisesRegex(HarnessError, "missing_api_key"):
            create_provider("responses", "fake", "https://example.org/v1/responses", "", allow_unauthenticated_loopback=True)

    def test_deployment_schema_limits_check_keywords_but_allow_literal_keys(self):
        from dataclasses import replace
        declared = replace(load_deployment("qwen"), unsupported_schema_keywords=frozenset({"oneOf"}))
        nested = {"type": "object", "properties": {"record": {"oneOf": [{"type": "string"}, {"type": "integer"}]}}}
        allowed = {"type": "object", "properties": {"oneOf": {"type": "string", "enum": [{"oneOf": 1}]}}}
        specs = lambda schema: [{"name": "check", "description": "افحص.", "parameters": schema}]
        provider = FakeProvider([final()])
        with self.assertRaisesRegex(HarnessError, "unsupported_deployment_schema"):
            Agent(provider, deployment=declared).run(public(tools=specs(nested)), PublicGateway())
        self.assertFalse(provider.requests)
        Agent(provider, deployment=declared).run(public(tools=specs(allowed)), PublicGateway())
