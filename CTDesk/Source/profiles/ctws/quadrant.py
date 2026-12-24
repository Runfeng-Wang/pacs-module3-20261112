"""四区划分（FR-24）：TL/TR/BL/BR，0 起始行列，奇数余行归下、余列归右。"""

from __future__ import annotations

QUADRANTS = ("TL", "TR", "BL", "BR")


class QuadrantError(ValueError):
    """小于 2×2 无法划分四个非空区。"""


def quadrant_bounds(height: int, width: int) -> dict[str, list[list[int]]]:
    """返回 {象限: [[row_start, row_end], [col_start, col_end]]}（左闭右开）。"""
    if height < 2 or width < 2:
        raise QuadrantError(f"小于 2×2 无法划分四区（{height}×{width}）")
    rmid = height // 2  # floor(H/2)，余行归下
    cmid = width // 2  # floor(W/2)，余列归右
    return {
        "TL": [[0, rmid], [0, cmid]],
        "TR": [[0, rmid], [cmid, width]],
        "BL": [[rmid, height], [0, cmid]],
        "BR": [[rmid, height], [cmid, width]],
    }
