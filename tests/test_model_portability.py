import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from sarj_harness.agent import Agent
from sarj_harness.codec import decode, encode
from sarj_harness.errors import HarnessError
from sarj_harness.provider import create_provider
from sarj_harness.wires import CHAT_COMPLETIONS
from test_agent import FakeProvider, PublicGateway, public
from test_provider_cli import HTTPFixture


def chat_choice(message, finish):
    return {"model": "fixture-returned", "choices": [{"finish_reason": finish, "message": message}],
            "usage": {"prompt_tokens": 21, "completion_tokens": 7, "total_tokens": 28}}


def request_tool(call_id="call-fixture", name="read_record", arguments='{"record":"٠٠١٥"}'):
    return chat_choice({"role": "assistant", "content": None, "tool_calls": [
        {"type": "function", "id": call_id, "function": {"name": name, "arguments": arguments}}]}, "tool_calls")


def chat_final(text="تم."):
    return chat_choice({"role": "assistant", "content": text}, "stop")


def transport(replies):
    result = FakeProvider(replies)
    result.wire = CHAT_COMPLETIONS
    return result


class PortabilityTests(unittest.TestCase):
    def test_cli_executes_native_chat_round_trip_with_identical_arguments_and_usage(self):
        root = Path(__file__).resolve().parents[1]
        packet = (root / "examples/paired-catalog.jsonl").read_text()
        reply = {"kind": "tool_response", "call_id": "call-fixture", "value": {"title": "المعجم الصغير"}}
        with HTTPFixture([request_tool(), chat_final("المعجم الصغير")]) as http:
            cmd = [sys.executable, "-m", "sarj_harness", "--provider", "chat-completions",
                   "--model", "different-family", "--endpoint", http.endpoint, "--api-key-env", "TEST_MODEL_CREDENTIAL",
                   "--catalog-language", "en", "--temperature", "0.3", "--reasoning-effort", "low"]
            proc = subprocess.run(cmd, input=packet + encode(reply) + "\n", capture_output=True, text=True,
                                  env={**os.environ, "TEST_MODEL_CREDENTIAL": "DUMMY_TEST_KEY"}, timeout=6)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            call, result = map(decode, proc.stdout.splitlines())
            self.assertEqual(call["arguments"], {"record": "٠٠١٥"})
            self.assertEqual(result["answer"], "المعجم الصغير")
            self.assertEqual(result["model_api"]["format"], "chat-completions")
            self.assertEqual(result["usage_by_call"][1], {"input_tokens": 21, "output_tokens": 7, "total_tokens": 28})
            first, second = http.requests
            for req in http.requests:
                self.assertTrue({"input", "instructions", "include", "max_output_tokens"}.isdisjoint(req))
                self.assertEqual((req["model"], req["max_completion_tokens"], req["reasoning_effort"], req["temperature"]),
                                 ("different-family", 1024, "low", 0.3))
                self.assertFalse(req["parallel_tool_calls"])
            self.assertEqual(first["messages"][0]["role"], "system")
            self.assertEqual(first["tools"][0]["function"], json.loads(packet)["public"]["tools"][0])
            self.assertEqual(second["messages"][-2]["tool_calls"][0]["id"], "call-fixture")
            self.assertEqual(second["messages"][-1], {"role": "tool", "tool_call_id": "call-fixture",
                                                     "content": encode(reply["value"])})

    def test_chat_replay_preserves_private_fields_without_recording_them(self):
        r = request_tool(arguments='{"record":"٠٠١٥","optional":null}')
        message = r["choices"][0]["message"]
        message.update(reasoning_content="PRIVATE_REPLAY", reasoning_details=[{"text": "PRIVATE_REPLAY"}])
        provider = transport([r, chat_final()])
        events = []
        Agent(provider, record=events.append).run(public(), PublicGateway())
        replay = provider.requests[1]["messages"][-2]
        self.assertEqual(replay, message)
        self.assertNotIn("PRIVATE_REPLAY", encode(events))
        self.assertIn("replay_redacted", encode(events))

    def test_invalid_or_truncated_chat_can_never_dispatch_an_action(self):
        parallel = request_tool()
        parallel["choices"][0]["message"]["tool_calls"] *= 2
        incomplete = request_tool()
        incomplete["choices"][0]["finish_reason"] = "length"
        for r, code in [(incomplete, "model_output_token_limit"), (parallel, "unsupported_parallel_or_refused_call"),
                        (request_tool(name="write_record"), "unoffered_tool"),
                        (request_tool(arguments='{"x":1,"x":2}'), "invalid_json"),
                        (request_tool(arguments="[]"), "invalid_tool_arguments"),
                        (chat_choice({"role": "assistant", "content": None}, "tool_calls"), "unsupported_model_output")]:
            gateway = PublicGateway()
            with self.subTest(code=code), self.assertRaisesRegex(HarnessError, code):
                Agent(transport([r])).run(public(), gateway)
            self.assertEqual(gateway.calls, [])
        provider = transport([request_tool(), request_tool()])
        gateway = PublicGateway()
        with self.assertRaisesRegex(HarnessError, "invalid_or_reused_call_id"):
            Agent(provider).run(public(), gateway)
        self.assertEqual(len(gateway.calls), 1)

    def test_refusals_and_plain_text_runs_do_not_require_tools(self):
        result = transport([chat_choice({"role": "assistant", "content": None, "refusal": "تعذّر التنفيذ."}, "stop")])
        out = Agent(result).run(public(tools=[]), PublicGateway())
        self.assertEqual(out["termination"], "refused")
        self.assertNotIn("tools", result.requests[0])
        self.assertNotIn("parallel_tool_calls", result.requests[0])
        self.assertNotIn("temperature", result.requests[0])
        self.assertNotIn("reasoning_effort", result.requests[0])

    def test_capability_mismatch_stops_before_provider_or_tool_use(self):
        for case, kwargs, capabilities in ((public(), {}, set()), (public(interactive=True), {}, {"tools"}),
                                           (public(), {"reasoning_effort": "high"}, {"tools"}),
                                           (public(), {"temperature": 1}, {"tools"})):
            provider, gateway = transport([]), PublicGateway()
            provider.capabilities = capabilities
            with self.assertRaisesRegex(HarnessError, "unsupported_provider_capability"):
                Agent(provider, **kwargs).run(case, gateway)
            self.assertFalse(provider.requests or gateway.calls)

    def test_cli_discovers_an_installed_provider_and_uses_only_an_explicit_credential(self):
        with tempfile.TemporaryDirectory() as directory, HTTPFixture([chat_final("مرحبًا")]) as http:
            root = Path(directory)
            dist = root / "example_provider-1.0.dist-info"
            dist.mkdir()
            (dist / "METADATA").write_text("Metadata-Version: 2.1\nName: example-provider\nVersion: 1.0\n")
            (dist / "entry_points.txt").write_text("[sarj_harness.providers]\nexample = example_provider:make\n")
            (root / "example_provider.py").write_text(
                "from sarj_harness.provider import ChatCompletionsHTTP\n"
                "def make(*, model, endpoint, api_key):\n"
                "    return ChatCompletionsHTTP(model, api_key, endpoint)\n")
            env = {**os.environ, "PYTHONPATH": directory + os.pathsep + os.environ.get("PYTHONPATH", ""),
                   "OPENAI_API_KEY": "UNRELATED_FIXTURE_KEY", "CUSTOM_MODEL_KEY": "FIXTURE_KEY"}
            prefix = [sys.executable, "-m", "sarj_harness"]
            listed = subprocess.run([*prefix, "--list-providers"], capture_output=True, text=True, env=env, timeout=5)
            self.assertIn("example", decode(listed.stdout)["providers"])
            args = [*prefix, "--provider", "example", "--model", "fixture", "--endpoint", http.endpoint]
            opening = encode({"kind": "begin", "public": {"request": "مرحبًا", "tools": [], "policy": ""}}) + "\n"
            missing = subprocess.run(args, input=opening, capture_output=True, text=True, env=env, timeout=5)
            self.assertEqual(decode(missing.stdout)["code"], "missing_api_key")
            self.assertEqual(http.requests, [])
            used = subprocess.run([*args, "--api-key-env", "CUSTOM_MODEL_KEY"], input=opening, capture_output=True,
                                  text=True, env=env, timeout=5)
            self.assertEqual(used.returncode, 0, used.stdout)
            self.assertEqual(decode(used.stdout)["answer"], "مرحبًا")
            self.assertEqual(len(http.requests), 1)

    def test_ambiguous_and_unknown_plugins_fail_closed(self):
        with patch("sarj_harness.provider.metadata.entry_points", return_value=[]), self.assertRaisesRegex(HarnessError, "unknown_model_provider"):
            create_provider("missing", "model", None, "")
        with patch("sarj_harness.provider.metadata.entry_points", return_value=[object(), object()]), self.assertRaisesRegex(HarnessError, "ambiguous_model_provider"):
            create_provider("duplicate", "model", None, "")
