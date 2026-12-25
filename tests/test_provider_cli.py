import json
from hashlib import sha256
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import unittest

from sarj_harness.codec import decode, encode
from sarj_harness.provider import ResponsesHTTP
from sarj_harness.errors import HarnessError
from test_agent import final, tool


class HTTPFixture:
    def __init__(self, replies, status=200, redirect=None):
        self.replies, self.requests, self.status, self.redirect = list(replies), [], status, redirect
    def __enter__(self):
        owner = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                owner.requests.append(decode(raw))
                self.send_response(owner.status)
                if owner.redirect: self.send_header("Location", owner.redirect)
                self.end_headers()
                value = owner.replies.pop(0) if owner.replies else {"secret": "SENSITIVE_ERROR_BODY"}
                self.wfile.write(value if isinstance(value, bytes) else encode(value).encode("utf-8"))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.endpoint = f"http://127.0.0.1:{self.server.server_port}/v1/responses"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return self
    def __exit__(self, *args):
        self.server.shutdown(); self.server.server_close(); self.thread.join()


class ProviderTests(unittest.TestCase):
    def test_direct_responses_wire_has_no_secret_in_payload(self):
        with HTTPFixture([final()]) as fixture:
            value = ResponsesHTTP("fixture", "DUMMY_FIXTURE_KEY", fixture.endpoint).generate({"model": "fixture"}, 2)
            self.assertEqual(value["status"], "completed")
            self.assertNotIn("DUMMY_FIXTURE_KEY", encode(fixture.requests))

    def test_provider_http_error_no_body_leak_or_retry(self):
        with HTTPFixture([], status=401) as fixture:
            with self.assertRaises(HarnessError) as caught:
                ResponsesHTTP("fixture", "DUMMY_FIXTURE_KEY", fixture.endpoint).generate({}, 2)
            self.assertEqual(caught.exception.http_status, 401)
            self.assertNotIn("SENSITIVE_ERROR_BODY", str(caught.exception))
            self.assertEqual(len(fixture.requests), 1)

    def test_redirect_cannot_forward_credentials(self):
        with HTTPFixture([final()]) as destination:
            with HTTPFixture([], status=307, redirect=destination.endpoint) as origin:
                with self.assertRaisesRegex(HarnessError, "redirect_rejected"):
                    ResponsesHTTP("fixture", "DUMMY_FIXTURE_KEY", origin.endpoint).generate({}, 2)
                self.assertEqual(destination.requests, [])

    def test_non_https_remote_and_credential_urls_rejected(self):
        for endpoint in ("http://example.com/v1/responses", "file:///tmp/input", "https://user:pass@example.com/a", "https://x/a?key=secret"):
            with self.subTest(endpoint=endpoint), self.assertRaises(HarnessError):
                ResponsesHTTP("fixture", "DUMMY_FIXTURE_KEY", endpoint)

    def test_invalid_and_oversized_responses_stop_without_retry(self):
        for body, expected in [(b'{"broken":', "invalid_json"), (b'x'*2_097_153, "provider_response_too_large")]:
            with self.subTest(expected=expected), HTTPFixture([body]) as fixture:
                with self.assertRaisesRegex(HarnessError, expected):
                    ResponsesHTTP("fixture", "DUMMY_FIXTURE_KEY", fixture.endpoint).generate({}, 2)
                self.assertEqual(len(fixture.requests), 1)


class CLITests(unittest.TestCase):
    def test_workflow_guidance_changes_only_instructions_and_records_the_condition(self):
        from sarj_harness.profiles import WORKFLOW_GUIDANCE

        opening = {"kind": "begin", "public": {"request": "تحقّق من السجل.", "policy": "Public policy",
                   "tools": [{"name": "read_record", "description": "Read", "parameters": {"type": "object"}}]}}
        denied = {"ok": False, "error": {"code": "CONFLICT", "commit_state": "not_committed"}}
        for language in ("ar", "en"):
            observations = {}
            for mode in ("baseline", *WORKFLOW_GUIDANCE):
                with self.subTest(language=language, mode=mode), HTTPFixture([tool(), final()]) as fixture:
                    with self.process(fixture.endpoint, arguments=["--controller-language", language,
                                      "--workflow-guidance", mode]) as child:
                        child.stdin.write(encode(opening) + "\n")
                        child.stdin.flush()
                        event = decode(child.stdout.readline())
                        self.assertEqual((event["tool"], event["call_id"]), ("read_record", "call-1"))
                        result, err = child.communicate(encode({"kind": "tool_response", "call_id": "call-1",
                                                               "value": denied}) + "\n", timeout=5)
                        self.assertEqual(child.returncode, 0, err)
                    self.assertEqual(decode(result)["profile"].get("workflow_guidance", "baseline"), mode)
                    self.assertEqual(len(fixture.requests), 2)
                    self.assertEqual(decode(fixture.requests[1]["input"][-1]["output"]), denied)
                    observations[mode] = fixture.requests
            for mode, hints in WORKFLOW_GUIDANCE.items():
                for base, changed in zip(observations["baseline"], observations[mode], strict=True):
                    self.assertNotIn(hints[language], base["instructions"])
                    self.assertIn(hints[language], changed["instructions"])
                    self.assertEqual({**changed, "instructions": base["instructions"]}, base)

    def process(self, endpoint, trace=None, arguments=(), **env_overrides):
        args = [sys.executable, "-m", "sarj_harness", "--model", "fixture", "--endpoint", endpoint,
                "--max-wall-seconds", "5", "--request-timeout", "2"]
        if trace: args += ["--trace", str(trace)]
        args.extend(arguments)
        env = {**os.environ, "OPENAI_API_KEY": "DUMMY_FIXTURE_KEY", **env_overrides}
        return subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, encoding="utf-8", env=env)

    def test_actual_cli_multiturn_uses_only_separate_wire_observations(self):
        with tempfile.TemporaryDirectory() as tmp, HTTPFixture([tool(), final("تمت القراءة.")]) as fixture:
            trace = Path(tmp)/"trace.jsonl"
            child = self.process(fixture.endpoint, trace)
            try:
                opening = {"kind": "begin", "public": {"request": "اقرأ فقط.", "policy": "Read only", "tools": [
                    {"name": "read_record", "description": "Read public record", "parameters": {"type": "object"}}]}}
                child.stdin.write(encode(opening)+"\n"); child.stdin.flush()
                self.assertTrue(select.select([child.stdout], [], [], 5)[0])
                event = decode(child.stdout.readline())
                self.assertEqual(event, {"kind": "tool_request", "call_id": "call-1", "tool": "read_record", "arguments": {"record": "٠٠١٥"}})
                child.stdin.write(encode({"kind": "tool_response", "call_id": "call-1", "value": {"visible": "أَمَل 0015"}})+"\n"); child.stdin.flush()
                output, error = child.communicate(timeout=5)
                self.assertEqual(child.returncode, 0, error)
                self.assertEqual(decode(output)["answer"], "تمت القراءة.")
                self.assertEqual(len(fixture.requests), 2)
                self.assertNotIn("DUMMY_FIXTURE_KEY", trace.read_text())
                self.assertIn("أَمَل 0015", fixture.requests[1]["input"][-1]["output"])
            finally:
                if child.poll() is None: child.kill(); child.communicate()

    def test_cli_teaches_the_same_tool_name_with_each_callers_actual_layout(self):
        fields = {"type": "object", "properties": {"query": {"type": "string"}},
                  "required": ["query"], "additionalProperties": False}
        for language, schema, args, layout in [
            ("ar", fields, {"query": "مدرسة"}, '{"query": string}'),
            ("en", {"type": "object", "properties": {"input": fields}, "required": ["input"],
                    "additionalProperties": False}, {"input": {"query": "مدرسة"}}, '{"input": {"query": string}}'),
        ]:
            spec = {"name": "search", "description": "بحث", "parameters": schema, "strict": False}
            public = {"request": "ابحث عن مدرسة", "policy": "Public read access", "tools": [spec]}
            with self.subTest(language=language), HTTPFixture([tool(encode(args), name="search"), final()]) as fixture:
                child = self.process(fixture.endpoint, arguments=["--controller-language", language])
                try:
                    child.stdin.write(encode({"kind": "begin", "public": public}) + "\n")
                    child.stdin.flush()
                    self.assertTrue(select.select([child.stdout], [], [], 5)[0])
                    event = decode(child.stdout.readline())
                    self.assertEqual(event["arguments"], args)
                    output, err = child.communicate(encode({"kind": "tool_response", "call_id": event["call_id"],
                                                           "value": {"matches": []}}) + "\n", timeout=5)
                    self.assertEqual(child.returncode, 0, err)
                    self.assertEqual(len(fixture.requests), 2)
                    instructions = fixture.requests[0]["instructions"]
                    self.assertIn("search  " + layout, instructions)
                    self.assertIn("دالة واحدة" if language == "ar" else "at most one function call", instructions)
                    for packet in fixture.requests:
                        self.assertEqual(packet["instructions"], instructions)
                        self.assertEqual(packet["tools"], [{"type": "function", **spec}])
                        self.assertFalse(packet["parallel_tool_calls"])
                    self.assertEqual(decode(output)["profile"]["effective_instructions_sha256"],
                                     sha256(instructions.encode()).hexdigest())
                finally:
                    if child.poll() is None: child.kill(); child.communicate()

    def test_bedrock_argfile_uses_dedicated_credential_and_calibrated_settings(self):
        root = Path(__file__).resolve().parents[1]
        args = [sys.executable, "-m", "sarj_harness", "@" + str(root / "configs/bedrock-gpt-oss-20b-ar.args")]
        packet = (root / "examples/paired-catalog.jsonl").read_text()
        env = {**os.environ, "OPENAI_API_KEY": "UNRELATED_FIXTURE_KEY"}
        env.pop("AWS_BEARER_TOKEN_BEDROCK", None)
        with HTTPFixture([final()]) as fixture:
            args.extend(["--endpoint", fixture.endpoint])
            missing = subprocess.run(args, input=packet, env=env, capture_output=True, text=True, timeout=5)
            self.assertEqual(decode(missing.stdout)["code"], "missing_api_key")
            self.assertEqual(fixture.requests, [])
            env["AWS_BEARER_TOKEN_BEDROCK"] = "BEDROCK_FIXTURE_KEY"
            ran = subprocess.run(args, input=packet, env=env, capture_output=True, text=True, timeout=5)
            self.assertEqual(ran.returncode, 0, ran.stdout)
            result = decode(ran.stdout)
            self.assertEqual(result["catalog"]["language"], "en")
            self.assertEqual(result["profile"]["controller_language"], "en")
            self.assertEqual(result["profile"]["response_language"], "ar")
            self.assertEqual(fixture.requests[0]["temperature"], 0.001)
            self.assertEqual(fixture.requests[0]["model"], "openai.gpt-oss-20b")
            self.assertNotIn("FIXTURE_KEY", encode(fixture.requests))

    def test_wrong_correlation_stops_and_never_replays_the_external_request(self):
        with HTTPFixture([tool()]) as fixture:
            child = self.process(fixture.endpoint)
            opening = {"kind": "begin", "public": {"request": "Read", "policy": "", "tools": [
                {"name": "read_record", "description": "read", "parameters": {"type": "object"}}]}}
            wire = encode(opening)+"\n"+encode({"kind": "tool_response", "call_id": "wrong", "value": {}})+"\n"
            output, error = child.communicate(wire, timeout=5)
            events = [decode(line) for line in output.splitlines()]
            self.assertEqual(events[-1]["code"], "mismatched_tool_response")
            self.assertEqual(child.returncode, 2)
            self.assertEqual(len(fixture.requests), 1)

    def test_cli_writes_utf8_arabic_even_with_ascii_process_encoding(self):
        with HTTPFixture([final("السجل ٠٠١٥")]) as fixture:
            child = self.process(fixture.endpoint, PYTHONIOENCODING="ascii")
            opening = {"kind": "begin", "public": {"request": "اقرأ", "policy": "", "tools": []}}
            output, error = child.communicate(encode(opening) + "\n", timeout=5)
            self.assertEqual(child.returncode, 0, error)
            self.assertIn("السجل ٠٠١٥", output)
            self.assertEqual(decode(output)["answer"], "السجل ٠٠١٥")

    def test_published_packet_preflight_and_four_cli_tool_round_trips(self):
        packet = (Path(__file__).resolve().parents[1] / "examples/paired-catalog.jsonl").read_text(encoding="utf-8")
        env = dict(os.environ)
        env.pop("OPENAI_API_KEY", None)
        check = subprocess.run([sys.executable, "-m", "sarj_harness", "--check-catalogs"], input=packet,
                               capture_output=True, text=True, encoding="utf-8", env=env, timeout=5)
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        catalogs = {item["language"]: item for item in decode(check.stdout)["catalogs"]}
        self.assertEqual(catalogs["ar"]["comparison_input_sha256"], catalogs["en"]["comparison_input_sha256"])
        reply = {"kind": "tool_response", "call_id": "call-1", "value": {"title": "أَمَل"}}
        for controller in ("en", "ar"):
            for language in ("en", "ar"):
                with self.subTest(controller=controller, catalog=language), HTTPFixture([tool(), final("أَمَل")]) as fixture:
                    child = self.process(fixture.endpoint, arguments=["--controller-language", controller,
                                                                      "--catalog-language", language])
                    output, error = child.communicate(packet + encode(reply) + "\n", timeout=5)
                    self.assertEqual(child.returncode, 0, error + output)
                    call, result = [decode(line) for line in output.splitlines()]
                    self.assertEqual((call["tool"], call["arguments"]), ("read_record", {"record": "٠٠١٥"}))
                    self.assertEqual(result["catalog"], catalogs[language])
                    self.assertEqual(result["profile"]["controller_language"], controller)
                    self.assertEqual(result["profile"]["response_language"], "ar")
                    self.assertEqual(result["answer"], "أَمَل")
                    spec = fixture.requests[0]["tools"][0]
                    expected = ("المعرّف كما ورد." if language == "ar" else "Identifier exactly as supplied.")
                    self.assertEqual(spec["parameters"]["properties"]["record"]["description"], expected)
                    self.assertEqual(len(fixture.requests), 2)

    def test_missing_key_is_public_error_not_a_traceback(self):
        env = dict(os.environ); env.pop("OPENAI_API_KEY", None)
        child = subprocess.run([sys.executable, "-m", "sarj_harness", "--model", "fixture"],
                               input="", text=True, capture_output=True, env=env, timeout=5)
        self.assertEqual(child.returncode, 2)
        self.assertEqual(decode(child.stdout)["code"], "missing_api_key")
        self.assertEqual(child.stderr, "")
