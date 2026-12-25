"""JSON HTTP transport for hosted and loopback model APIs. No request retries."""
from http.client import HTTPException
from importlib import metadata
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .codec import decode, encode
from .errors import HarnessError
from .model_api import ModelWire
from .messages import MESSAGES
from .hermes import HERMES_RESPONSES
from .wires import CHAT_COMPLETIONS, RESPONSES


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        fp.close()
        raise HarnessError("provider_redirect_rejected", http_status=code)


def is_loopback_endpoint(endpoint):
    """Validate an explicit provider URL. Only exact loopback hosts permit HTTP."""
    if not isinstance(endpoint, str) or any(c.isspace() or ord(c) < 32 for c in endpoint):
        raise HarnessError("invalid_provider_endpoint")
    try:
        parsed = urlsplit(endpoint)
        host, port = parsed.hostname, parsed.port
    except ValueError:
        raise HarnessError("invalid_provider_endpoint") from None
    if (parsed.scheme not in {"https", "http"} or not host or parsed.username is not None
            or parsed.query or parsed.fragment or "\\" in parsed.netloc or port == 0):
        raise HarnessError("invalid_provider_endpoint")
    # Reject stray authority text after a bracketed IPv6 address.
    authority = parsed.netloc.rsplit(":", 1)[0] if port is not None else parsed.netloc
    if authority.lower() != (f"[{host}]" if ":" in host else host):
        raise HarnessError("invalid_provider_endpoint")
    loopback = host in {"localhost", "127.0.0.1", "::1"}
    if parsed.scheme == "http" and not loopback:
        raise HarnessError("invalid_provider_endpoint")
    return loopback


class JsonHTTP:
    default_endpoint = None

    def __init__(self, model: str, api_key: str, endpoint=None, *, allow_unauthenticated_loopback=False):
        if endpoint is None:
            endpoint = self.default_endpoint
        loopback = is_loopback_endpoint(endpoint)
        if not isinstance(model, str) or not model.strip():
            raise HarnessError("missing_model")
        anonymous = allow_unauthenticated_loopback is True and loopback
        if (not isinstance(api_key, str) or (not api_key and not anonymous)
                or api_key != api_key.strip() or "\r" in api_key or "\n" in api_key):
            raise HarnessError("missing_api_key")
        self.model, self._key, self._endpoint = model, api_key, endpoint
        # A local model must never receive its traffic through a configured proxy.
        self._opener = build_opener(ProxyHandler({}), NoRedirect()) if loopback else build_opener(NoRedirect())

    def _post(self, data, timeout, headers):
        try:
            req = Request(self._endpoint, data=data, headers={**headers, "Content-Type": "application/json",
                          "Accept": "application/json"}, method="POST")
            with self._opener.open(req, timeout=timeout) as response:
                raw = response.read(2_097_153)
        except HarnessError:
            raise
        except HTTPError as error:
            error.close()
            raise HarnessError("provider_http_error", http_status=error.code) from None
        except TimeoutError:
            raise HarnessError("provider_timeout") from None
        except URLError as error:
            code = "provider_timeout" if isinstance(error.reason, TimeoutError) else "provider_transport_error"
            raise HarnessError(code) from None
        except (HTTPException, OSError, ValueError):
            raise HarnessError("provider_transport_error") from None
        if len(raw) > 2_097_152:
            raise HarnessError("provider_response_too_large")
        value = decode(raw)
        if not isinstance(value, dict):
            raise HarnessError("invalid_provider_response")
        return value


class _BearerJSONHTTP(JsonHTTP):
    def _auth_headers(self):
        return {"Authorization": "Bearer " + self._key} if self._key else {}

    def generate(self, payload, timeout):
        return self._post(encode(payload).encode("utf-8"), timeout, self._auth_headers())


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
