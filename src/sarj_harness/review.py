"""Optional single draft review. This is deliberately smaller than JSON Schema.

Identify a definite structural mismatch without changing the draft. Unknown
keywords and semantic requirements stay with the external caller.
"""
from .codec import decode
from .errors import HarnessError


_TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "boolean": lambda v: type(v) is bool,
    "null": lambda v: v is None,
    "number": lambda v: type(v) in (float, int),
    "integer": lambda v: type(v) is int or (type(v) is float and v.is_integer()),
}


def mismatch(value, schema, depth=0):
    if not isinstance(schema, dict) or depth > 8:
        return False
    declared = schema.get("type")
    types = declared if isinstance(declared, list) else [declared]
    if types and all(isinstance(t, str) and t in _TYPES for t in types):
        if not any(_TYPES[t](value) for t in types):
            return True
    if isinstance(value, dict):
        required = schema.get("required")
        if isinstance(required, list) and any(isinstance(k, str) and k not in value for k in required):
            return True
        props = schema.get("properties", {})
        if isinstance(props, dict):
            if (schema.get("additionalProperties") is False and "patternProperties" not in schema
                    and value.keys() - props.keys()):
                return True
            return any(mismatch(value[k], props[k], depth + 1) for k in value.keys() & props.keys())
    if isinstance(value, list) and "prefixItems" not in schema:
        return any(mismatch(v, schema.get("items"), depth + 1) for v in value)
    if isinstance(value, str) and type(schema.get("minLength")) is int:
        return len(value) < schema["minLength"]
    return False


def communication_mismatch(name, content, tools, protocol, terminal):
    """Only inspect communication, never reinterpret a business tool or refusal."""
    if name is not None:
        if name not in ("sarj_ask_user", "sarj_assistant_message", "sarj_final", terminal):
            return False
        return any(t["name"] == name and mismatch(content, t["parameters"]) for t in tools)
    schema = protocol.get("response_schema")
    if not isinstance(schema, dict) or not mismatch(content, schema):
        return False
    # Some callers also accept an exact JSON value transmitted in a text answer.
    try:
        return mismatch(decode(content), schema)
    except HarnessError:
        return True
