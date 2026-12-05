"""Hosted JSON over HTTPS with a caller-selected model API. No request retries."""
from importlib import metadata
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .codec import decode, encode
from .errors import HarnessError
from .model_api import ModelWire
from .messages import MESSAGES
from .hermes import HERMES_RESPONSES
from .wires import CHAT_COMPLETIONS, RESPONSES


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise HarnessError("provider_redirect_rejected", http_status=code)


class _BearerJSONHTTP:
    def _auth_headers(self):
        return {"Authorization": "Bearer " + self._key} if self._key else {}

    def __init__(self, model: str, api_key: str, endpoint=None, *, allow_unauthenticated_loopback=False):
        if endpoint is None:
            endpoint = self.default_endpoint
        parsed = urlsplit(endpoint)
        if (parsed.scheme not in {"https", "http"} or not parsed.hostname
                or parsed.username or parsed.password or parsed.query or parsed.fragment
                or (parsed.scheme == "http" and parsed.hostname not in {"127.0.0.1", "::1"})):
            raise HarnessError("invalid_provider_endpoint")
        if not isinstance(model, str) or not model.strip():
            raise HarnessError("missing_model")
        anonymous = allow_unauthenticated_loopback and parsed.hostname in {"127.0.0.1", "::1"}
        if not isinstance(api_key, str) or (not api_key and not anonymous) or "\r" in api_key or "\n" in api_key:
            raise HarnessError("missing_api_key")
        self.model, self._key, self._endpoint = model, api_key, endpoint
        self._opener = build_opener(NoRedirect())

    def generate(self, payload, timeout):
        data = encode(payload).encode("utf-8")
        req = Request(self._endpoint, data=data, headers={**self._auth_headers(),
                      "Content-Type": "application/json", "Accept": "application/json"}, method="POST")
        try:
            with self._opener.open(req, timeout=timeout) as response:
                raw = response.read(2_097_153)
        except HarnessError:
            raise
        except HTTPError as error:
            error.close()
            raise HarnessError("provider_http_error", http_status=error.code) from None
        except (URLError, TimeoutError, OSError, ValueError):
            raise HarnessError("provider_transport_error") from None
        if len(raw) > 2_097_152:
            raise HarnessError("provider_response_too_large")
        value = decode(raw)
        if not isinstance(value, dict):
            raise HarnessError("invalid_provider_response")
        return value


class ResponsesHTTP(_BearerJSONHTTP):
    wire = RESPONSES
    default_endpoint = "https://api.openai.com/v1/responses"


class ChatCompletionsHTTP(_BearerJSONHTTP):
    wire = CHAT_COMPLETIONS
    default_endpoint = "https://api.openai.com/v1/chat/completions"


class MessagesHTTP(_BearerJSONHTTP):
    wire = MESSAGES
    default_endpoint = "https://api.anthropic.com/v1/messages"

    def _auth_headers(self):
        return {"anthropic-version": "2023-06-01", **({"x-api-key": self._key} if self._key else {})}


BUILTINS = {"responses": ResponsesHTTP, "chat-completions": ChatCompletionsHTTP, "anthropic-messages": MessagesHTTP}
ENTRY_POINT_GROUP = "sarj_harness.providers"


def wire_for(provider, deployment=None):
    # Programmatic transports from 0.4 only implemented generate() and used Responses.
    wire = getattr(provider, "wire", RESPONSES)
    if deployment is not None and deployment.tool_envelope:
        if wire is not RESPONSES or provider.model != deployment.model:
            raise HarnessError("deployment_provider_mismatch")
        return HERMES_RESPONSES
    return wire


def provider_names():
    return sorted(set(BUILTINS) | {point.name for point in metadata.entry_points(group=ENTRY_POINT_GROUP)})


def create_provider(name, model, endpoint, api_key, *, allow_unauthenticated_loopback=False):
    if name in BUILTINS:
        return BUILTINS[name](model=model, endpoint=endpoint, api_key=api_key,
                              allow_unauthenticated_loopback=allow_unauthenticated_loopback)
    if allow_unauthenticated_loopback:
        raise HarnessError("unsupported_provider_capability")
    matches = list(metadata.entry_points(group=ENTRY_POINT_GROUP, name=name))
    if not matches:
        raise HarnessError("unknown_model_provider")
    if len(matches) != 1:
        raise HarnessError("ambiguous_model_provider")
    try:
        provider = matches[0].load()(model=model, endpoint=endpoint, api_key=api_key)
        if (not isinstance(getattr(provider, "wire", None), ModelWire) or not callable(getattr(provider, "generate", None))
                or not isinstance(getattr(provider, "model", None), str) or not provider.model.strip()):
            raise HarnessError("invalid_model_provider")
    except HarnessError:
        raise
    except Exception:
        raise HarnessError("provider_initialization_error") from None
    return provider
