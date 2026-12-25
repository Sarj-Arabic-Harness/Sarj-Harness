"""Read a declared deployment configuration without importing or starting its server."""
from dataclasses import dataclass
from hashlib import sha256
from importlib.resources import files
from pathlib import Path
import re
import tomllib

from .catalogs import schema_nodes
from .errors import HarnessError


@dataclass(frozen=True)
class Deployment:
    name: str
    provider: str
    model: str
    revision: str
    endpoint_env: str
    api_key_env: str
    context_tokens: int
    sha256: str
    capabilities: frozenset[str] | None
    unsupported_schema_keywords: frozenset[str]
    tool_envelope: str | None = None

    def receipt(self):
        receipt = {"name": self.name, "declared_revision": self.revision, "config_sha256": self.sha256}
        if self.tool_envelope:
            receipt["tool_envelope"] = self.tool_envelope
        return receipt

    def check_tools(self, tools):
        if self.unsupported_schema_keywords and any(
                self.unsupported_schema_keywords.intersection(node)
                for tool in tools for _, node in schema_nodes(tool["parameters"])):
            raise HarnessError("unsupported_deployment_schema")


def load_deployment(selection):
    if re.fullmatch(r"[a-z][a-z0-9_-]*", selection):
        source = files("sarj_harness").joinpath("deployments", selection + ".toml")
    else:
        source = Path(selection)
    try:
        data = source.read_bytes()
        table = tomllib.loads(data.decode("utf-8"))
        fields = ("name", "provider", "model", "revision", "endpoint_env", "api_key_env")
        if any(not isinstance(table[k], str) or not table[k].strip() for k in fields):
            raise ValueError
        if any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", table[k]) for k in ("endpoint_env", "api_key_env")):
            raise ValueError
        context = table["serving"]["context_tokens"]
        envelope = table["serving"].get("tool_envelope")
        if envelope is not None and (envelope != "vllm-hermes-json" or table["provider"] != "responses"
                                     or table["serving"].get("tool_parser") != "hermes"):
            raise ValueError
        if type(context) is not int or context < 1:
            raise ValueError
        caps = table.get("capabilities")
        unsupported = table.get("unsupported_schema_keywords", [])
        for values in (caps, unsupported):
            if values is not None and (not isinstance(values, list) or any(not isinstance(c, str) or not c for c in values)):
                raise ValueError
        return Deployment(*(table[k] for k in fields), context, sha256(data).hexdigest(),
                          None if caps is None else frozenset(caps), frozenset(unsupported), envelope)
    except FileNotFoundError:
        raise HarnessError("unknown_deployment") from None
    except (KeyError, TypeError, OSError, ValueError):
        raise HarnessError("invalid_deployment") from None
