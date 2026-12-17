"""白名单状态徽章配色与映射的单元测试（R24，证据级别 E1）。"""

import pytest

from pacs_server.gui.badges import PALETTE, contrast_ratio, kind_for_enabled, swatch_for


def test_badge_palette_contrast(actual):
    """TC-U-BADGE-1 | 目标: 徽章配色的文字对比度满足 WCAG AA | 输入: PALETTE 中 success / neutral 的文字色与底色 | 期望: 每种对比度 ≥ 4.5:1"""
    ratios = {k: round(contrast_ratio(s.fg, s.bg), 2) for k, s in PALETTE.items()}
    actual(f"contrast={ratios}")
    assert set(ratios) == {"success", "neutral"}
    assert all(r >= 4.5 for r in ratios.values()), ratios


def test_contrast_ratio_reference_values(actual):
    """TC-U-BADGE-2 | 目标: 对比度函数与 WCAG 参考值一致 | 输入: 黑 / 白、同色 | 期望: 黑白 21:1，同色 1:1"""
    bw, same = contrast_ratio("#000000", "#ffffff"), contrast_ratio("#777777", "#777777")
    actual(f"black/white={bw:.2f} same={same:.2f}")
    assert bw == pytest.approx(21.0, abs=0.01) and same == pytest.approx(1.0)


def test_badge_kind_mappings(actual):
    """TC-U-BADGE-3 | 目标: 启停映射与未知种类回退 | 输入: 启用 / 停用；种类 success、neutral、配色表外的 high、None | 期望: 启用→(success, 启用)，停用→(neutral, 停用)；配色表外的种类回退为 neutral 配色"""
    en, dis = kind_for_enabled(True), kind_for_enabled(False)
    fallback = {k: swatch_for(k) == PALETTE["neutral"] for k in ("high", None, "NOT_A_KIND")}
    actual(f"enabled={en} disabled={dis} fallback_neutral={fallback}")
    assert en == ("success", "启用") and dis == ("neutral", "停用")
    assert swatch_for("success") == PALETTE["success"] and all(fallback.values())
