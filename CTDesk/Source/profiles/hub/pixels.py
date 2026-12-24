"""Pixel canonicalization primitives for CTHUB-STORED-INT32LE-1."""

from __future__ import annotations

import operator
import struct
from collections.abc import Iterable


INT32_MIN = -(1 << 31)
INT32_MAX = (1 << 31) - 1


class PixelNormalizationError(ValueError):
    """Raised when Stored Values cannot be normalized without information loss."""


def normalize_stored_values(
    values: Iterable[int],
    *,
    bits_stored: int,
    high_bit: int,
    pixel_representation: int,
) -> tuple[int, ...]:
    """Decode DICOM Stored Values into signed Python integers.

    The input may contain raw unsigned container values or already sign-extended
    values. Bits outside the Bits Stored field are ignored as required by the
    DICOM pixel representation. Padding values are deliberately not filtered.
    """

    if not isinstance(bits_stored, int) or not 1 <= bits_stored <= 32:
        raise PixelNormalizationError("Bits Stored must be in 1..32")
    if not isinstance(high_bit, int) or not bits_stored - 1 <= high_bit <= 31:
        raise PixelNormalizationError("High Bit is inconsistent with Bits Stored")
    if pixel_representation not in (0, 1):
        raise PixelNormalizationError("Pixel Representation must be 0 or 1")

    shift = high_bit - bits_stored + 1
    mask = (1 << bits_stored) - 1
    sign_bit = 1 << (bits_stored - 1)
    modulus = 1 << bits_stored
    normalized: list[int] = []
    for position, value in enumerate(values):
        try:
            integer = operator.index(value)
        except TypeError as exc:
            raise PixelNormalizationError(
                f"Stored Value at index {position} is not an integer"
            ) from exc
        stored = (integer >> shift) & mask
        if pixel_representation == 1 and stored & sign_bit:
            stored -= modulus
        if not INT32_MIN <= stored <= INT32_MAX:
            raise PixelNormalizationError(
                f"Stored Value at index {position} cannot be represented as int32"
            )
        normalized.append(stored)
    return tuple(normalized)


def stored_values_int32le(
    values: Iterable[int],
    *,
    bits_stored: int,
    high_bit: int,
    pixel_representation: int,
) -> bytes:
    """Return canonical consecutive two's-complement int32 little-endian bytes."""

    normalized = normalize_stored_values(
        values,
        bits_stored=bits_stored,
        high_bit=high_bit,
        pixel_representation=pixel_representation,
    )
    return b"".join(struct.pack("<i", value) for value in normalized)
