"""徽章配色与映射的单元测试（add-console-severity-badges，证据级别 E1）。"""

import pytest

from pacs_server.alerts import ALERT_TYPES
from pacs_server.gui.badges import (PALETTE, contrast_ratio, kind_for_category, kind_for_enabled,
                                    kind_for_outcome, kind_for_severity, severity_label)


def test_badge_palette_contrast(actual):
    """TC-U-BADGE-1 | 目标: 五种徽章配色的文字对比度都满足 WCAG AA | 输入: PALETTE 中 high / medium / low / success / neutral 的文字色与底色 | 期望: 每种对比度 ≥ 4.5:1"""
    ratios = {k: round(contrast_ratio(s.fg, s.bg), 2) for k, s in PALETTE.items()}
    actual(f"contrast={ratios}")
    assert set(ratios) == {"high", "medium", "low", "success", "neutral"}
    assert all(r >= 4.5 for r in ratios.values()), ratios


def test_contrast_ratio_reference_values(actual):
    """TC-U-BADGE-2 | 目标: 对比度函数与 WCAG 参考值一致 | 输入: 黑 / 白、同色 | 期望: 黑白 21:1，同色 1:1"""
    bw, same = contrast_ratio("#000000", "#ffffff"), contrast_ratio("#777777", "#777777")
    actual(f"black/white={bw:.2f} same={same:.2f}")
    assert bw == pytest.approx(21.0, abs=0.01) and same == pytest.approx(1.0)


def test_badge_kind_mappings(actual):
    """TC-U-BADGE-3 | 目标: 级别 / 结果 / 类别 / 启停映射，未知取值归为中性 | 输入: high、medium、low、已确认、未知级别；success / failure / warning / info / cancelled / unexpected；PIXEL_CHANGED / STRUCTURE_CHANGED / 未知类别；启用 / 停用 | 期望: 与 design 第 2 节一致，未知取值→neutral"""
    sev = [(kind_for_severity(s), severity_label(s)) for s in ("high", "medium", "low")]
    ack = (kind_for_severity("high", True), severity_label("high", True))
    out = {o: kind_for_outcome(o) for o in ("success", "failure", "warning", "info", "cancelled", "unexpected")}
    cat = {c: kind_for_category(c) for c in ("PIXEL_CHANGED", "STRUCTURE_CHANGED", "NOT_A_TYPE")}
    actual(f"sev={sev} ack={ack} outcome={out} category={cat} enabled={kind_for_enabled(True)}/{kind_for_enabled(False)}")
    assert sev == [("high", "高"), ("medium", "中"), ("low", "低")]
    assert ack == ("neutral", "已确认") and kind_for_severity("weird") == "neutral"
    assert out == {"success": "success", "failure": "high", "warning": "medium", "info": "low",
                   "cancelled": "low", "unexpected": "neutral"}
    assert cat == {"PIXEL_CHANGED": "high", "STRUCTURE_CHANGED": "medium", "NOT_A_TYPE": "neutral"}
    assert kind_for_enabled(True) == ("success", "启用") and kind_for_enabled(False) == ("neutral", "停用")
    # 告警类型表中每个类别都能映射到一个已定义的配色
    assert all(kind_for_category(t) in PALETTE for t in ALERT_TYPES)
