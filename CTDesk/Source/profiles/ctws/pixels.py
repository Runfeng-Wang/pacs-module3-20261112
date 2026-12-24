"""像素规范化（FR-24）：解码后有效整数值 → 32 位有符号小端，区内逐行序列化。"""

from __future__ import annotations

import hashlib

import numpy as np


def normalize_region(pixels, bounds, bits_stored: int, pixel_representation: int) -> bytes:
    """返回给定区域像素的 32 位有符号小端字节。

    pixels: 解码后的原始存储值（2D 数组）；按有效位（bits_stored）掩码，
    并按符号（pixel_representation）解释后统一为 32 位有符号小端整数。
    """
    arr = np.asarray(pixels, dtype=np.int64)
    (r0, r1), (c0, c1) = bounds
    region = arr[r0:r1, c0:c1]
    mask = (1 << bits_stored) - 1
    vals = region & mask
    if pixel_representation == 1:  # 有符号：从 bits_stored 位符号扩展
        sign_bit = 1 << (bits_stored - 1)
        vals = np.where((vals & sign_bit) != 0, vals - (1 << bits_stored), vals)
    return vals.astype("<i4").tobytes()


def region_pixels_hash(pixels, bounds, bits_stored: int, pixel_representation: int) -> str:
    """给定区域像素的 SHA-256（hex）。"""
    return hashlib.sha256(
        normalize_region(pixels, bounds, bits_stored, pixel_representation)
    ).hexdigest()
