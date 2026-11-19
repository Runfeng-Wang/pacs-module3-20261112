"""R22–R24：告警级别徽章、概览筛选与标签页徽标、类别 / 结果 / 状态徽章（add-console-severity-badges）。

离屏渲染（证据级别 E4）：数据层断言单元格里的徽章种类与文字；渲染层对 grab() 截图抽样像素，
判断是否落在配色表色值的容差范围内（抗锯齿 / DPI 会有细微偏差，容差 ±12）。
"""

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt":
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))

from PyQt5.QtGui import QColor  # noqa: E402
from PyQt5.QtWidgets import QApplication  # noqa: E402

from conftest import store_all  # noqa: E402
from pacs_server.gui.app import ConsoleWindow, apply_theme  # noqa: E402
from pacs_server.gui.badges import KIND_ROLE, PALETTE, STRIP_ROLE, BadgeDelegate  # noqa: E402
from pacs_server.sim import synth, tamper  # noqa: E402
from pacs_server.sim.scu import ModalitySim  # noqa: E402

pytestmark = pytest.mark.gui
SHOTS = Path(__file__).resolve().parents[1] / "docs" / "evidence" / "screenshots"
TOL = 12


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    apply_theme(app)
    yield app


@pytest.fixture
def bare(qapp, pacs):
    """没有任何业务数据的控制台（用来精确控制告警）。"""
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
    """返回 (圆点中心像素, 胶囊底色像素, 行首色条像素)。按 BadgeDelegate 的几何参数取点。"""
    qapp.processEvents()
    item = table.item(row, col)
    rect = table.visualItemRect(item)
    img = table.viewport().grab().toImage()
    off = BadgeDelegate.STRIP + 4 if col == 0 else 4
    cy = rect.center().y()
    dot = img.pixelColor(rect.x() + off + BadgeDelegate.PAD_X + BadgeDelegate.DOT // 2, cy)
    bg = img.pixelColor(rect.x() + off + BadgeDelegate.PAD_X + BadgeDelegate.DOT + 2, cy)
    first = table.visualItemRect(table.item(row, 0))
    strip = img.pixelColor(first.x() + 1, first.center().y())
    return dot, bg, strip


def _show_alerts(win, qapp):
    win.refresh_alerts()
    win.refresh_status()
    win.tabs.setCurrentIndex(4)
    qapp.processEvents()


def test_r22_p1_severity_badges_colors(bare, qapp, actual):
    """TC-R22-P1 | 目标: 三种级别显示为对应颜色的中文徽章并带行首色条 | 输入: 各产生一条未处理的高（PIXEL_CHANGED）、中（UNREGISTERED_PEER）、低（WRONG_CALLED_AE）告警后打开告警页 | 期望: 级别单元格文字为高 / 中 / 低；截图中圆点、底色、行首色条像素分别落在红 / 琥珀 / 蓝灰配色的容差内"""
    win, pacs = bare
    for t in ("WRONG_CALLED_AE", "UNREGISTERED_PEER", "PIXEL_CHANGED"):
        pacs.svc.alerts.raise_alert(t, f"test:{t}", {"note": "pytest"})
    _show_alerts(win, qapp)
    got = {}
    for r in range(win.alert_table.rowCount()):
        item = win.alert_table.item(r, 2)
        dot, bg, strip = badge_pixels(qapp, win.alert_table, r, 2)
        kind = item.data(KIND_ROLE)
        sw = PALETTE[kind]
        got[item.text()] = (kind, near(dot, sw.dot), near(bg, sw.bg), near(strip, sw.dot),
                            win.alert_table.item(r, 0).data(STRIP_ROLE))
    win.grab().save(str(SHOTS / "05-告警.png"))
    actual(f"badges={got}")
    assert got == {"高": ("high", True, True, True, "high"), "中": ("medium", True, True, True, "medium"),
                   "低": ("low", True, True, True, "low")}


def test_r22_n1_acknowledged_badge_not_alarm_colored(bare, qapp, actual):
    """TC-R22-N1 | 目标: 已确认的告警不再显示为警示色 | 输入: 一条高级别与一条中级别告警，管理员确认高级别那条 | 期望: 该行显示灰色“已确认”徽章，像素不在红色容差内，行首色条消失；中级别那条徽章不变"""
    win, pacs = bare
    hid = pacs.svc.alerts.raise_alert("PIXEL_CHANGED", "test:high", {})
    pacs.svc.alerts.raise_alert("UNREGISTERED_PEER", "test:medium", {})
    pacs.svc.alerts.ack(hid, "badge-test")
    _show_alerts(win, qapp)
    rows = {int(win.alert_table.item(r, 0).text()): r for r in range(win.alert_table.rowCount())}
    r_ack = rows[hid]
    r_med = next(r for i, r in rows.items() if i != hid)
    item = win.alert_table.item(r_ack, 2)
    dot, bg, strip = badge_pixels(qapp, win.alert_table, r_ack, 2)
    mdot, _, mstrip = badge_pixels(qapp, win.alert_table, r_med, 2)
    actual(f"acked text={item.text()} kind={item.data(KIND_ROLE)} dot_red={near(dot, PALETTE['high'].dot)} "
           f"dot_neutral={near(dot, PALETTE['neutral'].dot)} strip_role={win.alert_table.item(r_ack, 0).data(STRIP_ROLE)} "
           f"medium_dot_ok={near(mdot, PALETTE['medium'].dot)} medium_strip_ok={near(mstrip, PALETTE['medium'].dot)}")
    assert item.text() == "已确认" and item.data(KIND_ROLE) == "neutral"
    assert not near(dot, PALETTE["high"].dot) and near(dot, PALETTE["neutral"].dot)
    assert not near(bg, PALETTE["high"].bg) and near(bg, PALETTE["neutral"].bg)
    assert win.alert_table.item(r_ack, 0).data(STRIP_ROLE) is None
    assert not near(strip, PALETTE["high"].dot) and not near(strip, PALETTE["neutral"].dot)
    assert near(mdot, PALETTE["medium"].dot) and near(mstrip, PALETTE["medium"].dot)


def test_r23_p1_overview_counts_filter_and_tab_badge(bare, qapp, actual):
    """TC-R23-P1 | 目标: 概览计数与库一致，可按级别筛选，标签页徽标正确 | 输入: 2 条未处理高级别、1 条中级别、1 条已确认告警；点击“高”胶囊，再点一次 | 期望: 胶囊显示 高 2 / 中 1 / 低 0 / 已确认 1；点击后只剩 2 行高级别；再点恢复 4 行；标签页徽标 3 且为红"""
    win, pacs = bare
    pacs.svc.alerts.raise_alert("PIXEL_CHANGED", "test:h1", {})
    pacs.svc.alerts.raise_alert("FILE_MISSING", "test:h2", {})
    pacs.svc.alerts.raise_alert("UNREGISTERED_PEER", "test:m1", {})
    a4 = pacs.svc.alerts.raise_alert("UID_CONFLICT", "test:ack", {})
    pacs.svc.alerts.ack(a4, "badge-test")
    _show_alerts(win, qapp)
    chips = {k: b.text() for k, b in win.alert_chips.items()}
    win.alert_chips["high"].click()
    qapp.processEvents()
    after = win.visible_alert_rows()
    after_kinds = {win.alert_table.item(r, 2).data(KIND_ROLE) for r in after}
    checked = win.alert_chips["high"].isChecked()
    win.grab().save(str(SHOTS / "07-告警-仅高级别.png"))
    win.alert_chips["high"].click()
    qapp.processEvents()
    restored = win.visible_alert_rows()
    icon_ok = not win.tabs.tabIcon(4).isNull()
    actual(f"chips={chips} filtered_rows={len(after)} kinds={after_kinds} chip_checked={checked} "
           f"restored_rows={len(restored)} tab_badge={win._tab_badge} icon={icon_ok} tab_text={win.tabs.tabText(4)}")
    assert chips == {"high": "高 2", "medium": "中 1", "low": "低 0", "ack": "已确认 1"}
    assert len(after) == 2 and after_kinds == {"high"} and checked
    assert len(restored) == 4 and not win.alert_chips["high"].isChecked()
    assert win._tab_badge == (3, "high") and icon_ok and win.tabs.tabText(4) == "告警"


def test_r23_n1_empty_state_no_badge(bare, qapp, actual):
    """TC-R23-N1 | 目标: 没有告警时显示空状态且无标签页徽标 | 输入: 告警表为空时打开告警页 | 期望: 显示“当前没有告警”；四个胶囊计数均为 0；标签页没有计数徽标"""
    win, _ = bare
    _show_alerts(win, qapp)
    chips = {k: b.text() for k, b in win.alert_chips.items()}
    actual(f"empty_visible={win.alert_empty.isVisible()} text={win.alert_empty.text()} chips={chips} "
           f"tab_badge={win._tab_badge} icon_null={win.tabs.tabIcon(4).isNull()}")
    assert win.alert_empty.isVisible() and win.alert_empty.text() == "当前没有告警"
    assert chips == {"high": "高 0", "medium": "中 0", "low": "低 0", "ack": "已确认 0"}
    assert win._tab_badge == (0, None) and win.tabs.tabIcon(4).isNull()


def test_r24_p1_category_outcome_state_badges(bare, qapp, tmp_path, actual):
    """TC-R24-P1 | 目标: 核查类别、审计结果与白名单状态按取值着色 | 输入: 核查结果含 PIXEL_CHANGED 与 STRUCTURE_CHANGED；审计含 success 与 failure；白名单一条启用、一条停用 | 期望: PIXEL_CHANGED 红、STRUCTURE_CHANGED 琥珀；success 绿、failure 红；“启用”绿、“停用”灰；单元格文字与原值一致"""
    from pydicom import dcmread
    win, pacs = bare
    svc = pacs.svc
    d = synth.ct_series(synth.SynthStudy(synth.DEFAULT_PATIENTS[0]), 2, 64, 64)
    store_all(pacs, "CT_SIM_1", synth.write_datasets(d, tmp_path / "ct"))
    tamper.flip_pixel_byte(svc, d[0].SOPInstanceUID)                    # -> PIXEL_CHANGED
    path = svc.config.store_dir / svc.verifier.instance_row(d[1].SOPInstanceUID)["rel_path"]
    ds = dcmread(path)
    ds.file_meta.ImplementationVersionName = "TAMPERED_META"            # 只改 File Meta -> STRUCTURE_CHANGED
    ds.save_as(path)
    ModalitySim("ROGUE").echo(pacs.host, pacs.port)                     # 审计出现 failure
    svc.whitelist.set_enabled("CT_SIM_2", False, operator="badge-test")
    win.refresh_all()
    win.run_verify(None)
    win.refresh_audit()
    vt, at, pt = win.verify_table, win.audit_table, win.peer_table
    cats = {vt.item(r, 0).text(): vt.item(r, 0).data(KIND_ROLE) for r in range(vt.rowCount())}
    outs = {}
    for r in range(at.rowCount()):
        outs.setdefault(at.item(r, 6).text(), at.item(r, 6).data(KIND_ROLE))
    states = {pt.item(r, 0).text(): (pt.item(r, 4).text(), pt.item(r, 4).data(KIND_ROLE)) for r in range(pt.rowCount())}
    win.tabs.setCurrentIndex(3)
    r_pix = next(r for r in range(vt.rowCount()) if vt.item(r, 0).text() == "PIXEL_CHANGED")
    pdot, _, _ = badge_pixels(qapp, vt, r_pix, 0)
    win.tabs.setCurrentIndex(1)
    r_dis = next(r for r in range(pt.rowCount()) if pt.item(r, 0).text() == "CT_SIM_2")
    sdot, _, _ = badge_pixels(qapp, pt, r_dis, 4)
    actual(f"categories={cats} outcomes={outs} CT_SIM_1={states['CT_SIM_1']} CT_SIM_2={states['CT_SIM_2']} "
           f"pixel_dot_red={near(pdot, PALETTE['high'].dot)} disabled_dot_grey={near(sdot, PALETTE['neutral'].dot)}")
    assert cats.get("PIXEL_CHANGED") == "high" and cats.get("STRUCTURE_CHANGED") == "medium"
    assert outs.get("success") == "success" and outs.get("failure") == "high"
    assert states["CT_SIM_1"] == ("启用", "success") and states["CT_SIM_2"] == ("停用", "neutral")
    assert near(pdot, PALETTE["high"].dot) and near(sdot, PALETTE["neutral"].dot)


def test_r24_n1_unknown_outcome_neutral(bare, qapp, actual):
    """TC-R24-N1 | 目标: 未知取值显示中性徽章 | 输入: 追加一条结果为 “unexpected” 的审计记录后刷新审计页并渲染 | 期望: 该单元格为中性灰徽章，文字为 “unexpected”，渲染不抛异常"""
    win, pacs = bare
    pacs.svc.audit.append("TEST_EVENT", outcome="unexpected", details={"note": "pytest"})
    win.refresh_audit()
    win.tabs.setCurrentIndex(5)
    at = win.audit_table
    r = next(i for i in range(at.rowCount()) if at.item(i, 6).text() == "unexpected")
    dot, bg, _ = badge_pixels(qapp, at, r, 6)
    actual(f"text={at.item(r, 6).text()} kind={at.item(r, 6).data(KIND_ROLE)} dot_neutral={near(dot, PALETTE['neutral'].dot)} bg_neutral={near(bg, PALETTE['neutral'].bg)}")
    assert at.item(r, 6).data(KIND_ROLE) == "neutral"
    assert near(dot, PALETTE["neutral"].dot) and near(bg, PALETTE["neutral"].bg)
