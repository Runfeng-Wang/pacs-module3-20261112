"""R24：白名单状态徽章（离屏渲染，证据级别 E4）。

数据层断言单元格里的徽章种类与文字；渲染层对 grab() 截图抽样像素，
判断是否落在配色表色值的容差范围内（抗锯齿 / DPI 会有细微偏差，容差 ±12）。
"""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt":
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))

from PyQt5.QtGui import QColor  # noqa: E402
from PyQt5.QtWidgets import QApplication  # noqa: E402

from pacs_server.gui.app import ConsoleWindow, apply_theme  # noqa: E402
from pacs_server.gui.badges import KIND_ROLE, PALETTE, BadgeDelegate, contrast_ratio  # noqa: E402

pytestmark = pytest.mark.gui
TOL = 12


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    apply_theme(app)
    yield app


@pytest.fixture
def bare(qapp, pacs):
    win = ConsoleWindow(pacs.svc, operator="badge-test")
    win.resize(1280, 800)
    win.show()
    qapp.processEvents()
    yield win, pacs
    win.timer.stop()
    win.close()


def near(c: QColor, hex_color: str, tol: int = TOL) -> bool:
    ref = QColor(hex_color)
    return all(abs(a - b) <= tol for a, b in ((c.red(), ref.red()), (c.green(), ref.green()),
                                               (c.blue(), ref.blue())))


def badge_pixels(qapp, table, row, col):
    """返回 (圆点中心像素, 胶囊底色像素)。按 BadgeDelegate 的几何参数取点。"""
    qapp.processEvents()
    rect = table.visualItemRect(table.item(row, col))
    img = table.viewport().grab().toImage()
    off = BadgeDelegate.STRIP + 4 if col == 0 else 4
    cy = rect.center().y()
    dot = img.pixelColor(rect.x() + off + BadgeDelegate.PAD_X + BadgeDelegate.DOT // 2, cy)
    bg = img.pixelColor(rect.x() + off + BadgeDelegate.PAD_X + BadgeDelegate.DOT + 2, cy)
    return dot, bg


def test_r24_p1_enabled_disabled_badges(bare, qapp, actual):
    """TC-R24-P1 | 目标: 启用与停用按状态着色 | 输入: 白名单中 CT_SIM_1 启用、CT_SIM_2 停用后打开白名单页 | 期望: 启用条目为绿色“启用”胶囊，停用条目为灰色“停用”胶囊，单元格文字与状态一致，两种徽章文字对比度 ≥ 4.5:1"""
    win, pacs = bare
    pacs.svc.whitelist.set_enabled("CT_SIM_2", False, operator="badge-test")
    win.refresh_peers()
    win.tabs.setCurrentIndex(1)
    pt = win.peer_table
    rows = {pt.item(r, 0).text(): r for r in range(pt.rowCount())}
    states = {ae: (pt.item(rows[ae], 4).text(), pt.item(rows[ae], 4).data(KIND_ROLE))
              for ae in ("CT_SIM_1", "CT_SIM_2")}
    en_dot, en_bg = badge_pixels(qapp, pt, rows["CT_SIM_1"], 4)
    dis_dot, dis_bg = badge_pixels(qapp, pt, rows["CT_SIM_2"], 4)
    ratios = {k: round(contrast_ratio(PALETTE[k].fg, PALETTE[k].bg), 2) for k in ("success", "neutral")}
    actual(f"states={states} enabled_green={near(en_dot, PALETTE['success'].dot)}/{near(en_bg, PALETTE['success'].bg)} "
           f"disabled_grey={near(dis_dot, PALETTE['neutral'].dot)}/{near(dis_bg, PALETTE['neutral'].bg)} contrast={ratios}")
    assert states == {"CT_SIM_1": ("启用", "success"), "CT_SIM_2": ("停用", "neutral")}
    assert near(en_dot, PALETTE["success"].dot) and near(en_bg, PALETTE["success"].bg)
    assert near(dis_dot, PALETTE["neutral"].dot) and near(dis_bg, PALETTE["neutral"].bg)
    assert all(r >= 4.5 for r in ratios.values())


def test_r24_n1_unknown_kind_neutral(bare, qapp, actual):
    """TC-R24-N1 | 目标: 未知取值显示中性徽章 | 输入: 把白名单表一个单元格的徽章种类设为配色表之外的 “unexpected” 后渲染 | 期望: 该单元格画成中性灰徽章，文字保持原值，渲染不抛异常"""
    win, _ = bare
    win.refresh_peers()
    win.tabs.setCurrentIndex(1)
    pt = win.peer_table
    item = pt.item(0, 4)
    text = item.text()
    item.setData(KIND_ROLE, "unexpected")
    dot, bg = badge_pixels(qapp, pt, 0, 4)
    actual(f"text={item.text()!r} kind={item.data(KIND_ROLE)} dot_neutral={near(dot, PALETTE['neutral'].dot)} bg_neutral={near(bg, PALETTE['neutral'].bg)}")
    assert item.text() == text and item.data(KIND_ROLE) == "unexpected"
    assert near(dot, PALETTE["neutral"].dot) and near(bg, PALETTE["neutral"].bg)
