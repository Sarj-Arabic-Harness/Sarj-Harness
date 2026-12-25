"""Offline checks of the shared transport used by native and legacy providers."""
from http.client import BadStatusLine
import unittest
from unittest.mock import patch
from urllib.error import URLError

from sarj_harness.anthropic_messages import AnthropicMessagesHTTP
from sarj_harness.codec import decode
from sarj_harness.errors import HarnessError
from sarj_harness.provider import ResponsesHTTP, create_provider, is_loopback_endpoint
from test_provider_cli import HTTPFixture


class TransportCompatibilityTests(unittest.TestCase):
    def test_localhost_round_trip_ignores_configured_proxy(self):
        with HTTPFixture([{"reply": "مرحبًا"}]) as fixture, patch(
                "urllib.request.getproxies", side_effect=AssertionError("proxy lookup")):
            endpoint = fixture.endpoint.replace("127.0.0.1", "localhost")
            provider = ResponsesHTTP("local", "", endpoint, allow_unauthenticated_loopback=True)
            self.assertEqual(provider.generate({"input": "أهلًا"}, 3), {"reply": "مرحبًا"})
            self.assertEqual(fixture.requests, [{"input": "أهلًا"}])

    def test_keyless_loopback_is_explicit_and_skips_system_proxies(self):
        for host in ("localhost", "127.0.0.1", "[::1]"):
            endpoint = f"http://{host}:8080/v1/responses"
            with self.subTest(host=host):
                self.assertTrue(is_loopback_endpoint(endpoint))
                with self.assertRaisesRegex(HarnessError, "missing_api_key"):
                    ResponsesHTTP("local", "", endpoint)
                with patch("urllib.request.getproxies", side_effect=AssertionError("proxy lookup")):
                    provider = ResponsesHTTP("local", "", endpoint, allow_unauthenticated_loopback=True)
                    with patch.object(provider._opener, "open") as opened:
                        opened.return_value.__enter__.return_value.read.return_value = b'{"ok":true}'
                        self.assertEqual(provider.generate({"input": "مرحبًا"}, 4), {"ok": True})
                request, = opened.call_args.args
                self.assertEqual(request.full_url, endpoint)
                self.assertEqual(decode(request.data), {"input": "مرحبًا"})
                self.assertFalse(request.has_header("Authorization"))
                self.assertEqual(opened.call_args.kwargs["timeout"], 4)

    def test_loopback_opt_in_rejects_remote_and_malformed_urls(self):
        for endpoint in ("http://localhost.example/v1", "http://127.0.0.1@example.org/v1",
                         "https://@localhost/v1", "http://[::1]suffix:8000/v1",
                         "http://[::1", "http://localhost:99999/v1", "http://local\nhost/v1"):
            with self.subTest(endpoint=endpoint), self.assertRaisesRegex(HarnessError, "invalid_provider_endpoint"):
                ResponsesHTTP("local", "test-key", endpoint, allow_unauthenticated_loopback=True)
        for endpoint in (None, "https://example.org/v1"):
            with self.subTest(endpoint=endpoint), self.assertRaisesRegex(HarnessError, "missing_api_key"):
                ResponsesHTTP("remote", "", endpoint, allow_unauthenticated_loopback=True)
        with self.assertRaisesRegex(HarnessError, "missing_api_key"):
            ResponsesHTTP("local", "", "http://localhost:8080", allow_unauthenticated_loopback="false")

    def test_native_adapters_preserve_auth_headers_and_the_shared_post_hook(self):
        for name, auth in (("responses", {"Authorization": "Bearer fixture"}),
                           ("chat-completions", {"Authorization": "Bearer fixture"}),
                           ("anthropic-messages", {"x-api-key": "fixture", "anthropic-version": "2023-06-01"})):
            with self.subTest(name=name):
                provider = create_provider(name, "model", None, "fixture")
                with patch.object(provider, "_post", return_value={"ok": True}) as post:
                    self.assertEqual(provider.generate({"model": "model"}, 3), {"ok": True})
                    post.assert_called_once_with(b'{"model":"model"}', 3, auth)
                local = create_provider(name, "model", "http://localhost:8000/v1", "",
                                        allow_unauthenticated_loopback=True)
                with patch.object(local, "_post") as post:
                    local.generate({}, 3)
                    headers = post.call_args.args[2]
                    self.assertNotIn("Authorization", headers)
                    self.assertNotIn("x-api-key", headers)

    def test_legacy_messages_uses_the_same_http_transport(self):
        provider = AnthropicMessagesHTTP("model", "fixture", "https://example.org/v1/messages",
                                         max_request_bytes=4096)
        payload = {"input": [{"role": "user", "content": "اقرأ."}], "instructions": "س",
                   "max_output_tokens": 32, "tools": []}
        with patch.object(provider._opener, "open") as opened:
            opened.return_value.__enter__.return_value.read.return_value = (
                b'{"type":"message","role":"assistant","stop_reason":"end_turn",'
                b'"content":[{"type":"text","text":"OK"}]}')
            self.assertEqual(provider.generate(payload, 3)["status"], "completed")
        request, = opened.call_args.args
        self.assertEqual(request.get_header("X-api-key"), "fixture")
        self.assertEqual(decode(request.data)["messages"], payload["input"])

    def test_transport_errors_are_redacted_and_never_retried(self):
        provider = ResponsesHTTP("model", "fixture")
        for error, code in ((TimeoutError("private"), "provider_timeout"),
                            (URLError(TimeoutError("private")), "provider_timeout"),
                            (URLError("private"), "provider_transport_error"),
                            (BadStatusLine("private"), "provider_transport_error")):
            with self.subTest(error=error), patch.object(provider._opener, "open", side_effect=error) as opened:
                with self.assertRaises(HarnessError) as caught:
                    provider.generate({}, 2)
                opened.assert_called_once()
                self.assertEqual(str(caught.exception), code)
                self.assertIsNone(caught.exception.http_status)
