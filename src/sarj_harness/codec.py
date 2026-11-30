"""UTF-8 JSON boundaries, with no language, spelling or value normalization."""
import json

from .errors import HarnessError


def encode(value) -> str:
    try:
        text = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        text.encode("utf-8", errors="strict")
        return text
    except (TypeError, ValueError, UnicodeError, RecursionError):
        raise HarnessError("invalid_json_value") from None


def decode(text: str | bytes):
    def object_from_pairs(pairs):
        names = [name for name, _ in pairs]
        if len(names) != len(set(names)):
            raise ValueError("duplicate member")
        return dict(pairs)

    def invalid_number(_):
        raise ValueError("nonfinite number")

    try:
        if isinstance(text, bytes):
            text = text.decode("utf-8")
        value = json.loads(text, object_pairs_hook=object_from_pairs, parse_constant=invalid_number)
        encode(value)
        return value
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise HarnessError("invalid_json") from None


def detached(value):
    return decode(encode(value))
