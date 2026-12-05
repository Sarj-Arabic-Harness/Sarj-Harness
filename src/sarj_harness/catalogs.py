"""Select caller-supplied tool prose without changing executable schema fields."""
from dataclasses import asdict, replace
from hashlib import sha256

from .codec import detached, encode
from .contracts import PublicRequest
from .errors import HarnessError


def fingerprint(value):
    return sha256(encode(value).encode("utf-8")).hexdigest()


def _pointer_key(key):
    return key.replace("~", "~0").replace("/", "~1")


def schema_nodes(schema, path=""):
    """Visit dictionaries in JSON Schema positions, excluding literal data such as enum and const."""
    if not isinstance(schema, dict):
        return
    yield path, schema
    for key, value in schema.items():
        child = path + "/" + _pointer_key(key)
        if key in {"properties", "patternProperties", "$defs", "definitions", "dependentSchemas", "dependencies"}:
            if isinstance(value, dict):
                for name, subschema in value.items():
                    yield from schema_nodes(subschema, child + "/" + _pointer_key(name))
        elif key in {"oneOf", "anyOf", "allOf", "prefixItems", "items"} and isinstance(value, list):
            for index, subschema in enumerate(value):
                yield from schema_nodes(subschema, child + "/" + str(index))
        elif key in {"items", "additionalItems", "contains", "additionalProperties", "unevaluatedProperties",
                     "unevaluatedItems", "propertyNames", "not", "if", "then", "else", "contentSchema"}:
            yield from schema_nodes(value, child)


def _arabic_catalog(tools, translations):
    if not isinstance(translations, dict) or translations.keys() != {tool["name"] for tool in tools}:
        raise HarnessError("unmatched_catalog_descriptions")
    localized = detached(tools)
    for tool in localized:
        fields = {"/description": tool}
        fields.update((p + "/description", s) for p, s in schema_nodes(tool["parameters"], "/parameters")
                      if isinstance(s.get("description"), str))
        text = translations[tool["name"]]
        if not isinstance(text, dict) or text.keys() != fields.keys():
            raise HarnessError("unmatched_catalog_descriptions")
        for path, node in fields.items():
            candidate = text[path]
            if not isinstance(candidate, str) or bool(candidate.strip()) != bool(node["description"].strip()):
                raise HarnessError("invalid_catalog_description")
            node["description"] = candidate
    return localized


def prepare_request(payload, language=None):
    """Return only the active public request and fingerprints for the run receipt."""
    if language not in (None, "ar", "en"):
        raise HarnessError("invalid_catalog_language")
    if isinstance(payload, PublicRequest):
        payload = asdict(payload)
    if not isinstance(payload, dict) or "arabic_descriptions" not in payload:
        public = PublicRequest.parse(payload)
        if language is not None:
            raise HarnessError("paired_catalog_required")
        return public, {"language": "as_supplied", "effective_sha256": fingerprint(public.tools),
                        "comparison_input_sha256": None}

    canonical = dict(payload)
    translations = canonical.pop("arabic_descriptions")
    public = PublicRequest.parse(canonical)
    arabic = _arabic_catalog(public.tools, translations)
    # Include both alternatives and all public inputs. Map order in the overlay cannot affect this digest.
    comparison = fingerprint([asdict(public), arabic])
    if language == "ar":
        public = replace(public, tools=arabic)
    return public, {"language": language or "en", "effective_sha256": fingerprint(public.tools),
                    "comparison_input_sha256": comparison}
