"""Direct hosted Responses HTTP client. No Inspect, SDK, shared adapter or retries."""
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .codec import decode, encode
from .errors import HarnessError


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise HarnessError("provider_redirect_rejected", http_status=code)


class ResponsesHTTP:
    def __init__(self, model: str, api_key: str, endpoint="https://api.openai.com/v1/responses"):
        parsed = urlsplit(endpoint)
        if (parsed.scheme not in {"https", "http"} or not parsed.hostname
                or parsed.username or parsed.password or parsed.query or parsed.fragment
                or (parsed.scheme == "http" and parsed.hostname not in {"127.0.0.1", "::1"})):
            raise HarnessError("invalid_provider_endpoint")
        if not isinstance(model, str) or not model.strip():
            raise HarnessError("missing_model")
        if not isinstance(api_key, str) or not api_key or "\r" in api_key or "\n" in api_key:
            raise HarnessError("missing_api_key")
        self.model, self._key, self._endpoint = model, api_key, endpoint
        self._opener = build_opener(NoRedirect())

    def generate(self, payload, timeout):
        data = encode(payload).encode("utf-8")
        req = Request(self._endpoint, data=data, headers={"Authorization": "Bearer " + self._key,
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
