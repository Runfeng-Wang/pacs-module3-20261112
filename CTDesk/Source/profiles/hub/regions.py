"""CTHUB-Q4-FLOOR-BR-1 partitioning and region-bound pixel preimages."""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass
from typing import Sequence

from .canonical import encode_base64url
from .pixels import INT32_MAX, INT32_MIN


_DOMAIN = b"CTHUB-Q4-PIXEL-V1\x00"


@dataclass(frozen=True, slots=True)
class Q4Region:
    label: str
    region_id: int
    row_start: int
    row_end: int
    column_start: int
    column_end: int


def partition_q4(rows: int, columns: int) -> tuple[Q4Region, ...]:
    """Partition a frame with odd remainders assigned bottom and right."""

    if not isinstance(rows, int) or not isinstance(columns, int):
        raise TypeError("rows and columns must be integers")
    if rows < 2 or columns < 2:
        raise ValueError("CTHUB-Q4 requires rows and columns of at least 2")
    row_middle = rows // 2
    column_middle = columns // 2
    return (
        Q4Region("tl", 0, 0, row_middle, 0, column_middle),
        Q4Region("tr", 1, 0, row_middle, column_middle, columns),
        Q4Region("bl", 2, row_middle, rows, 0, column_middle),
        Q4Region("br", 3, row_middle, rows, column_middle, columns),
    )


def region_samples(
    stored_values: Sequence[int], rows: int, columns: int, region: Q4Region
) -> tuple[int, ...]:
    if len(stored_values) != rows * columns:
        raise ValueError(
            f"frame has {len(stored_values)} values, expected {rows * columns}"
        )
    samples = tuple(
        stored_values[row * columns + column]
        for row in range(region.row_start, region.row_end)
        for column in range(region.column_start, region.column_end)
    )
    if any(not isinstance(value, int) for value in samples):
        raise TypeError("normalized Stored Values must be integers")
    if any(not INT32_MIN <= value <= INT32_MAX for value in samples):
        raise ValueError("normalized Stored Values must fit int32")
    return samples


def region_preimage(
    *,
    frame_no: int,
    rows: int,
    columns: int,
    region: Q4Region,
    stored_values: Sequence[int],
) -> bytes:
    """Build the exact v1 SHA-256 preimage for one frame region."""

    if not isinstance(frame_no, int) or frame_no < 1:
        raise ValueError("frame_no must be a 1-based positive integer")
    samples = region_samples(stored_values, rows, columns, region)
    header = struct.pack(
        "<IBIIIIII",
        frame_no,
        region.region_id,
        rows,
        columns,
        region.row_start,
        region.row_end,
        region.column_start,
        region.column_end,
    )
    return _DOMAIN + header + b"".join(struct.pack("<i", value) for value in samples)


def frame_region_digests(
    stored_values: Sequence[int], *, frame_no: int, rows: int, columns: int
) -> dict[str, str]:
    """Return canonical Base64URL SHA-256 digests in TL/TR/BL/BR order."""

    return {
        region.label: encode_base64url(
            hashlib.sha256(
                region_preimage(
                    frame_no=frame_no,
                    rows=rows,
                    columns=columns,
                    region=region,
                    stored_values=stored_values,
                )
            ).digest()
        )
        for region in partition_q4(rows, columns)
    }
