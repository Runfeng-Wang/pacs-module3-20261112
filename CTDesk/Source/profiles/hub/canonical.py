"""RFC 8785 JCS and canonical unpadded Base64URL protocol primitives."""

from __future__ import annotations

import base64
import json
import math
import re
from typing import Any


_BASE64URL = re.compile(r"^[A-Za-z0-9_-]*$")
_MAX_SAFE_INTEGER = (1 << 53) - 1


class DuplicateJsonKeyError(ValueError):
    """Raised when strict JSON input repeats an object member name."""


class CanonicalizationError(ValueError):
    """Raised when a value is outside the RFC 8785 / I-JSON domain."""


class Base64UrlError(ValueError):
    """Raised for padded, malformed, non-canonical or wrong-sized Base64URL."""


def _object_without_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise DuplicateJsonKeyError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_non_finite(value: str) -> None:
    raise CanonicalizationError(f"non-finite JSON number is forbidden: {value}")


def parse_json_strict(payload: bytes | str) -> Any:
    """Parse UTF-8 JSON without silently losing duplicate members."""

    if isinstance(payload, bytes):
        try:
            text = payload.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise CanonicalizationError("JSON is not valid UTF-8") from exc
    elif isinstance(payload, str):
        text = payload
    else:
        raise TypeError("payload must be bytes or str")
    try:
        return json.loads(
            text,
            object_pairs_hook=_object_without_duplicates,
            parse_constant=_reject_non_finite,
        )
    except (DuplicateJsonKeyError, CanonicalizationError):
        raise
    except json.JSONDecodeError as exc:
        raise CanonicalizationError(f"invalid JSON: {exc.msg}") from exc


def _check_unicode(value: str) -> None:
    if any(0xD800 <= ord(character) <= 0xDFFF for character in value):
        raise CanonicalizationError("lone Unicode surrogate is forbidden by I-JSON")


def _quote(value: str) -> str:
    _check_unicode(value)
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _serialize_float(value: float) -> str:
    if not math.isfinite(value):
        raise CanonicalizationError("NaN and Infinity are forbidden by I-JSON")
    if value == 0:
        return "0"

    negative = value < 0
    text = repr(abs(value)).lower()
    if "e" in text:
        mantissa, exponent_text = text.split("e")
        exponent = int(exponent_text)
    else:
        mantissa, exponent = text, 0

    digits = mantissa.replace(".", "")
    if digits.endswith("0") and "." in mantissa:
        digits = digits.rstrip("0")
    decimal_exponent = exponent
    if "." in mantissa:
        decimal_exponent += mantissa.index(".") - 1

    if -6 <= decimal_exponent < 21:
        decimal_position = decimal_exponent + 1
        if decimal_position <= 0:
            rendered = "0." + ("0" * -decimal_position) + digits
        elif decimal_position >= len(digits):
            rendered = digits + ("0" * (decimal_position - len(digits)))
        else:
            rendered = digits[:decimal_position] + "." + digits[decimal_position:]
    else:
        rendered = digits[0]
        if len(digits) > 1:
            rendered += "." + digits[1:]
        rendered += f"e{'+' if decimal_exponent >= 0 else ''}{decimal_exponent}"
    return ("-" if negative else "") + rendered


def _serialize(value: Any) -> str:
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, int):
        if abs(value) > _MAX_SAFE_INTEGER:
            raise CanonicalizationError("integer is not exactly representable as IEEE-754")
        return str(value)
    if isinstance(value, float):
        return _serialize_float(value)
    if isinstance(value, str):
        return _quote(value)
    if isinstance(value, list):
        return "[" + ",".join(_serialize(item) for item in value) + "]"
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise CanonicalizationError("JSON object keys must be strings")
        for key in value:
            _check_unicode(key)
        keys = sorted(value, key=lambda key: key.encode("utf-16-be"))
        return "{" + ",".join(_quote(key) + ":" + _serialize(value[key]) for key in keys) + "}"
    raise CanonicalizationError(f"unsupported JSON value type: {type(value).__name__}")


def canonicalize(value: Any) -> bytes:
    """Return RFC 8785 JSON Canonicalization Scheme UTF-8 bytes."""

    return _serialize(value).encode("utf-8")


def encode_base64url(value: bytes) -> str:
    if not isinstance(value, bytes):
        raise TypeError("value must be bytes")
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def decode_base64url(value: str, *, expected_length: int | None = None) -> bytes:
    """Decode canonical unpadded Base64URL and optionally enforce byte length."""

    if not isinstance(value, str):
        raise TypeError("value must be a string")
    if "=" in value:
        raise Base64UrlError("Base64URL padding is forbidden")
    if not _BASE64URL.fullmatch(value):
        raise Base64UrlError("invalid Base64URL alphabet")
    if len(value) % 4 == 1:
        raise Base64UrlError("invalid Base64URL length")
    try:
        decoded = base64.b64decode(
            value + ("=" * (-len(value) % 4)), altchars=b"-_", validate=True
        )
    except ValueError as exc:
        raise Base64UrlError("invalid Base64URL encoding") from exc
    if encode_base64url(decoded) != value:
        raise Base64UrlError("non-canonical Base64URL encoding")
    if expected_length is not None and len(decoded) != expected_length:
        raise Base64UrlError(
            f"decoded length must be {expected_length} bytes, got {len(decoded)}"
        )
    return decoded
