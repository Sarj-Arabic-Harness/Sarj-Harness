"""Exercise the assisted workflow through the JSONL CLI and native HTTP wires."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest

import sarj_harness
from sarj_harness.deployment import load_deployment


ENDPOINTS = {"responses": "/v1/responses", "chat-completions": "/v1/chat/completions",
             "anthropic-messages": "/v1/messages"}
PROTOCOL = {"allowed_actions": ["ask_user", "tool_call", "final"],
            "response_schema": {"type": "string", "minLength": 1}}
QUESTION = {"question": "ما رقم السجل؟"}
REPLY = "رقم السجل ٠٠١٥، أريد قراءة الحالة فقط."
LOOKUP = {"arguments": {"record": "٠٠١٥"}}
# A required nullable field must survive every provider's tool-result encoding.
RESULT = {"status": "مكتمل", "duplicate_of": None}
ANSWER = "السجل مكتمل."
CALLS = [("ask-1", "sarj_ask_user", QUESTION), ("read-2", "read_record", LOOKUP)]
AMBIENT = "dummy-ambient-credential"
EXPLICIT = "dummy-explicit-credential"


def opening():
    def required(name, schema):
        return {"type": "object", "properties": {name: schema},
                "required": [name], "additionalProperties": False}

    text = {"type": "string"}
    tools = [{"name": "sarj_ask_user", "description": "اسأل المستخدم.",
              "parameters": required("question", text)},
             {"name": "read_record", "description": "اقرأ حالة السجل.",
              "parameters": required("arguments", required("record", text))}]
    return {"kind": "begin", "public": {"request": "ما حالة سجلي؟", "policy": "القراءة فقط.",
            "tools": tools, "context": {"protocol": PROTOCOL}}}


def model_replies(provider):
    """Author the provider responses independently of the harness codecs."""
    for call_id, name, args in CALLS:
        function = {"name": name, "arguments": json.dumps(args, ensure_ascii=False)}
        if provider == "responses":
            yield {"status": "completed", "output": [
                {"type": "function_call", "call_id": call_id, **function}]}
        elif provider == "chat-completions":
            call = {"type": "function", "id": call_id, "function": function}
            yield {"choices": [{"finish_reason": "tool_calls",
                                "message": {"role": "assistant", "tool_calls": [call]}}]}
        else:
            yield {"type": "message", "role": "assistant", "stop_reason": "tool_use",
                   "content": [{"type": "tool_use", "id": call_id, "name": name, "input": args}]}
    if provider == "responses":
        yield {"status": "completed", "output": [{"type": "message", "role": "assistant",
               "content": [{"type": "output_text", "text": ANSWER}]}]}
    elif provider == "chat-completions":
        yield {"choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": ANSWER}}]}
    else:
        yield {"type": "message", "role": "assistant", "stop_reason": "end_turn",
               "content": [{"type": "text", "text": ANSWER}]}


@contextmanager
def mock_endpoint(provider, tls=None):
    requests = []
    replies = model_replies(provider)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, self.headers, body))
            reply = next(replies, None)
            data = json.dumps(reply, ensure_ascii=False).encode("utf-8")
            self.send_response(200 if reply else 500)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        if tls:
            server.socket = tls.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        try:
            scheme = "https" if tls else "http"
            yield f"{scheme}://127.0.0.1:{server.server_port}{ENDPOINTS[provider]}", requests
        finally:
            server.shutdown()
            thread.join()


class WorkflowEndpointTests(unittest.TestCase):
    def run_cli(self, provider, authenticated, tls=None, cert=None, legacy=False, deployment=None):
        user_reply = {"messages": [{"role": "user", "content": REPLY}], "clock": {}, "protocol": PROTOCOL}
        packets = [opening(), {"kind": "tool_response", "call_id": "ask-1", "value": user_reply},
                   {"kind": "tool_response", "call_id": "read-2", "value": RESULT}]
        # Supply only fixture credentials, never credentials or proxy settings from the developer's shell.
        env = {"PYTHONPATH": str(Path(sarj_harness.__file__).resolve().parents[1]), "PYTHONIOENCODING": "utf-8",
               "NO_PROXY": "*", "OPENAI_API_KEY": AMBIENT, "ANTHROPIC_API_KEY": AMBIENT}
        auth = ["--allow-unauthenticated-loopback"]
        if authenticated:
            env["TEST_API_KEY"] = EXPLICIT
            auth = ["--api-key-env", "TEST_API_KEY"]
        if cert:
            env["SSL_CERT_FILE"] = str(cert)
        with tempfile.TemporaryDirectory() as tmp, mock_endpoint(provider, tls) as (endpoint, requests):
            trace = Path(tmp) / "trace.jsonl"
            provider_flag = "--provider-api" if legacy else "--provider"
            select = ["--deployment", deployment] if deployment else ["--model", "sample", provider_flag, provider]
            command = [sys.executable, "-B", "-m", "sarj_harness", *select,
                       "--endpoint", endpoint, "--workflow", "assisted", "--user-reply-mode", "user-message",
                       "--max-external-calls", "2", "--request-timeout", "2", "--trace", str(trace), *auth]
            child = subprocess.run(command, input="".join(json.dumps(p, ensure_ascii=False) + "\n" for p in packets),
                                   env=env, cwd=tmp, text=True, encoding="utf-8", capture_output=True, timeout=10)
            self.assertEqual(child.returncode, 0, child.stdout + child.stderr)
            bodies = [body for _, _, body in requests]
            artifacts = child.stdout + child.stderr + trace.read_text(encoding="utf-8") + json.dumps(bodies)
            for key in (AMBIENT, EXPLICIT):
                self.assertNotIn(key, artifacts)
            if deployment:
                script = Path(__file__).resolve().parents[1] / "research" / "workflow_trace.py"
                output = subprocess.check_output([sys.executable, "-I", str(script), str(trace)], timeout=5)
                summary = json.loads(output)
                self.assertEqual(summary["status"], "finished")
                self.assertEqual(summary["model_requests"], 3)
                self.assertEqual(summary["provider_timing"]["measured_calls"], 3)
                self.assertEqual(summary["external_requests"], 2)
                self.assertIn("correction", summary["workflow_cues"])
        events = [json.loads(line) for line in child.stdout.splitlines()]
        self.assertEqual(events[:-1], [{"kind": "tool_request", "call_id": cid, "tool": name, "arguments": args}
                                       for cid, name, args in CALLS])
        final = events[-1]
        self.assertEqual((final["kind"], final["termination"], final["answer"]), ("final", "finished", ANSWER))
        self.assertEqual((final["model_calls"], final["external_calls"]), (3, 2))
        self.assertEqual(final["model_api"]["user_reply_mode"], "user-message")
        self.assertIn("state", final["profile"]["workflow"]["features"])
        self.assertEqual(len(requests), 3)
        for path, headers, body in requests:
            self.assertEqual(path, ENDPOINTS[provider])
            self.assertEqual(body["model"], load_deployment(deployment).model if deployment else "sample")
            self.assertNotIn(AMBIENT, str(headers))
            self.assertEqual(str(headers).count(EXPLICIT), int(authenticated))
            if provider == "anthropic-messages":
                self.assertEqual(headers.get("anthropic-version"), "2023-06-01")
                self.assertEqual(headers.get("x-api-key"), EXPLICIT if authenticated else None)
                self.assertNotIn("Authorization", headers)
                self.assertTrue(body["tool_choice"]["disable_parallel_tool_use"])
            else:
                self.assertEqual(headers.get("Authorization"), "Bearer " + EXPLICIT if authenticated else None)
                self.assertNotIn("x-api-key", headers)
                self.assertFalse(body["parallel_tool_calls"])
        return bodies

    def receipt(self, provider, item, call_id):
        if provider == "responses":
            self.assertEqual((item["type"], item["call_id"]), ("function_call_output", call_id))
        elif provider == "chat-completions":
            self.assertEqual((item["role"], item["tool_call_id"]), ("tool", call_id))
        else:
            self.assertEqual((item["type"], item["tool_use_id"]), ("tool_result", call_id))
        output = json.loads(item["output" if provider == "responses" else "content"])
        # The current observation can carry a derived index alongside the original receipt.
        return output["observation"] if "workflow_index" in output else output

    def test_loopback_clarification_and_serial_tool_call(self):
        for provider in ENDPOINTS:
            with self.subTest(provider=provider):
                first, second, third = self.run_cli(provider, authenticated=False)
                names = [tool.get("function", tool)["name"] for tool in first["tools"]]
                self.assertCountEqual(names, ["sarj_ask_user", "read_record"])
                self.assertNotIn(REPLY, json.dumps(first, ensure_ascii=False))
                for request in (second, third):
                    self.assertEqual(json.dumps(request, ensure_ascii=False).count(REPLY), 1)
                if provider == "anthropic-messages":
                    message = second["messages"][-1]
                    self.assertEqual(message["role"], "user")
                    ack, text = message["content"]
                    self.assertEqual(text, {"type": "text", "text": REPLY})
                    self.assertEqual(third["messages"][-1]["role"], "user")
                    result, = third["messages"][-1]["content"]
                else:
                    history = "input" if provider == "responses" else "messages"
                    ack, user = second[history][-2:]
                    self.assertEqual(user, {"role": "user", "content": REPLY})
                    result = third[history][-1]
                self.assertEqual(self.receipt(provider, ack, "ask-1"), {
                    "messages": [{"role": "user", "user_response_follows": 1}],
                    "clock": {}, "protocol": PROTOCOL})
                self.assertEqual(self.receipt(provider, result, "read-2"), RESULT)

    def test_explicit_api_key_only_in_provider_auth_header(self):
        for provider in ENDPOINTS:
            with self.subTest(provider=provider):
                self.run_cli(provider, authenticated=True)

    def test_named_deployment_round_trips_and_trace_summary(self):
        for profile in ("fanar", "qwen", "jais", "k2"):
            with self.subTest(profile=profile):
                wire = load_deployment(profile).provider
                requests = self.run_cli(wire, False, deployment=profile)
                self.assertEqual("structured_outputs" in requests[0], profile == "fanar")

    def test_legacy_messages_requires_explicit_endpoint(self):
        result = subprocess.run([sys.executable, "-m", "sarj_harness", "--model", "sample",
                                 "--provider-api", "anthropic-messages"], input="", capture_output=True,
                                text=True, timeout=5, env={"PYTHONPATH": str(Path(sarj_harness.__file__).resolve().parents[1])})
        self.assertEqual(result.returncode, 2)
        self.assertIn("requires --endpoint", result.stderr)

    @unittest.skipUnless(shutil.which("openssl"), "TLS fixture needs the openssl CLI")
    def test_authenticated_https_with_certificate_validation(self):
        # Only this test client trusts the temporary certificate. No system trust changes.
        with tempfile.TemporaryDirectory() as folder:
            cert, key = Path(folder) / "cert.pem", Path(folder) / "key.pem"
            subprocess.run(["openssl", "req", "-x509", "-nodes", "-newkey", "rsa:2048",
                            "-keyout", str(key), "-out", str(cert), "-days", "1", "-subj", "/CN=localhost",
                            "-addext", "subjectAltName=IP:127.0.0.1"], capture_output=True, timeout=15, check=True)
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.load_cert_chain(cert, key)
            for provider in ENDPOINTS:
                with self.subTest(provider=provider):
                    self.run_cli(provider, True, tls, cert, legacy=provider == "anthropic-messages")
