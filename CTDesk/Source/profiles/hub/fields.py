"""VR-specific canonical field values for CTHUB-CT-FIELDS-1."""

from __future__ import annotations

import operator
import re
from collections.abc import Sequence
from decimal import Decimal, InvalidOperation
from typing import Any


_INTEGER_VRS = {"US", "SS", "UL", "SL", "IS"}
_TEXT_VRS = {"CS", "SH", "LO", "DA"}
_INTEGER_TEXT = re.compile(r"^[+-]?[0-9]+$")
_HEX_TAG = re.compile(r"^(?:\()?([0-9A-Fa-f]{4})[,]?([0-9A-Fa-f]{4})(?:\))?$")


class FieldNormalizationError(ValueError):
    """Raised when a protected field cannot be normalized without ambiguity."""


def _as_values(value: Any) -> list[Any]:
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return list(value)
    return [value]


def _normalize_integer(value: Any) -> str:
    if isinstance(value, bool):
        raise FieldNormalizationError("boolean is not an integer field value")
    if isinstance(value, int):
        return str(value)
    if not isinstance(value, str):
        try:
            return str(operator.index(value))
        except TypeError as exc:
            raise FieldNormalizationError("integer VR requires an integer value") from exc
    text = value.strip()
    if not _INTEGER_TEXT.fullmatch(text):
        raise FieldNormalizationError(f"invalid integer value: {value!r}")
    return str(int(text, 10))


def _normalize_decimal(value: Any) -> str:
    if hasattr(value, "original_string"):
        value = value.original_string
    if isinstance(value, float):
        raise FieldNormalizationError("DS must not be normalized through binary float")
    if isinstance(value, Decimal):
        decimal = value
    elif isinstance(value, (str, int)) and not isinstance(value, bool):
        text = str(value).strip()
        if not text:
            return ""
        try:
            decimal = Decimal(text)
        except InvalidOperation as exc:
            raise FieldNormalizationError(f"invalid DS value: {value!r}") from exc
    else:
        raise FieldNormalizationError("DS requires a decimal string or Decimal")
    if not decimal.is_finite():
        raise FieldNormalizationError("DS must be finite")
    if decimal == 0:
        return "0"
    rendered = format(decimal, "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    if rendered.startswith("+"):
        rendered = rendered[1:]
    return rendered


def _normalize_at(value: Any) -> str:
    if isinstance(value, str):
        compact = value.replace(" ", "")
        match = _HEX_TAG.fullmatch(compact)
        if not match:
            raise FieldNormalizationError(f"invalid AT value: {value!r}")
        return (match.group(1) + match.group(2)).upper()
    if isinstance(value, tuple) and len(value) == 2:
        try:
            group, element = (operator.index(part) for part in value)
        except TypeError as exc:
            raise FieldNormalizationError("AT tuple must contain integers") from exc
        if not 0 <= group <= 0xFFFF or not 0 <= element <= 0xFFFF:
            raise FieldNormalizationError("AT group and element must fit uint16")
        return f"{group:04X}{element:04X}"
    try:
        integer = operator.index(value)
    except TypeError as exc:
        raise FieldNormalizationError("AT requires a tag string, tuple or integer") from exc
    if not 0 <= integer <= 0xFFFFFFFF:
        raise FieldNormalizationError("AT value must fit uint32")
    return f"{integer:08X}"


def _normalize_one(vr: str, value: Any) -> str:
    if value is None:
        return ""
    if vr == "UI":
        if not isinstance(value, str):
            value = str(value)
        return value.rstrip("\x00 ")
    if vr in _TEXT_VRS:
        if not isinstance(value, str):
            value = str(value)
        return value.rstrip(" ")
    if vr in _INTEGER_VRS:
        return _normalize_integer(value)
    if vr == "DS":
        return _normalize_decimal(value)
    if vr == "AT":
        return _normalize_at(value)
    raise FieldNormalizationError(f"unsupported protected VR: {vr}")


def normalize_field(vr: str, value: Any = None, *, present: bool) -> dict[str, Any]:
    """Return the profile state/values object for one DICOM field occurrence."""

    if not isinstance(vr, str):
        raise TypeError("vr must be a string")
    normalized_vr = vr.upper()
    if not present:
        return {"state": "absent"}
    if normalized_vr == "AT" and isinstance(value, tuple) and len(value) == 2:
        values = [value]
    else:
        values = _as_values(value)
    return {
        "state": "present",
        "values": [_normalize_one(normalized_vr, item) for item in values],
    }
