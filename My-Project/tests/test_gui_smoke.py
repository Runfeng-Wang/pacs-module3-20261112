"""R20 / R27 / R28：PyQt5 管理控制台离屏冒烟（证据级别 E4：自动化冒烟，不等同于真人验收 H）。"""

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# offscreen 平台默认没有字体库：指向 Windows 字体目录，否则截图中文字为空白
if os.name == "nt":
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))

from PyQt5.QtWidgets import QApplication, QTableWidget  # noqa: E402

from conftest import store_all, wait_log  # noqa: E402
from pacs_server.config import PacsConfig  # noqa: E402
from pacs_server.gui.app import TABS, ConsoleWindow, apply_theme  # noqa: E402
from pacs_server.sim import synth  # noqa: E402
from pacs_server.sim.scu import ModalitySim, WorkstationSim, identifier  # noqa: E402

pytestmark = pytest.mark.gui
SHOTS = Path(__file__).resolve().parents[1] / "docs" / "evidence" / "screenshots"


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    app._pacs_theme_loaded = apply_theme(app)   # 与 run_gui 相同的主题入口
    yield app


@pytest.fixture
def console(qapp, pacs, tmp_path):
    p1, p2 = synth.DEFAULT_PATIENTS[0], synth.DEFAULT_PATIENTS[1]
    st = synth.SynthStudy(p1, "20261105", "093000", "ACC1001", "SYNTHETIC CT CHEST")
    ct = synth.ct_series(st, 4, 256, 256)
    store_all(pacs, "CT_SIM_1", synth.write_datasets(ct, tmp_path / "ct"))
    store_all(pacs, "ENDO_SIM_1", synth.write_datasets(
        synth.endo_series(synth.SynthStudy(p1, "20261108", description="SYNTHETIC ENDOSCOPY"), 2),
        tmp_path / "es"))
    store_all(pacs, "CT_SIM_2", synth.write_datasets(
        synth.ct_series(synth.SynthStudy(p2, "20261110", description="SYNTHETIC CT HEAD"), 2, 128, 128),
        tmp_path / "ct2"))
    ModalitySim("ROGUE").echo(pacs.host, pacs.port)          # 通信日志里出现一条被拒的关联
    WorkstationSim("WS_SIM_1", 0).find(pacs.host, pacs.port, identifier(
        "STUDY", PatientID="SYN0001", StudyInstanceUID=""))
    wait_log(pacs.svc, "Association rejected", "ROGUE")
    win = ConsoleWindow(pacs.svc, operator="smoke-test")
    win.resize(1280, 800)
    yield win, ct
    win.timer.stop()
    win.close()


def _shot(win, qapp, index: int) -> str:
    SHOTS.mkdir(parents=True, exist_ok=True)
    win.tabs.setCurrentIndex(index)
    qapp.processEvents()
    path = SHOTS / f"{index + 1:02d}-{TABS[index]}.png"
    assert win.grab().save(str(path)), f"截图失败 {path}"
    return path.name


def test_r20_p1_base_tabs_render_with_data(console, qapp, actual):
    """TC-R20-P1 | 目标: 离屏冒烟：三个基础页面都显示测试数据并截图 | 输入: QT_QPA_PLATFORM=offscreen，有测试数据的 runtime，依次切换服务状态 / 白名单 / 影像库，在影像库选中一张 CT | 期望: 服务状态实例数、白名单行数、患者树节点均 > 0，影像预览出现；每页保存截图"""
    win, ct = console
    win.refresh_all()
    root = win.tree.topLevelItem(0)
    inst = root.child(0).child(0).child(0)
    win.tree.setCurrentItem(inst)
    win.show_instance(inst.data(0, 0x0100))
    counts = {
        "instances": int(win.svc.status()["instances"]),
        "peers": win.peer_table.rowCount(), "patients": win.tree.topLevelItemCount(),
    }
    saved = [_shot(win, qapp, i) for i in range(3)]
    has_preview = win.preview.pixmap() is not None and not win.preview.pixmap().isNull()
    actual(f"tabs={TABS} counts={counts} preview={has_preview} screenshots={saved}")
    assert TABS[:3] == ["服务状态", "白名单", "影像库"]
    assert all(v > 0 for v in counts.values()), counts
    assert has_preview


def test_r20_n1_gui_rejects_invalid_peer(console, actual):
    """TC-R20-N1 | 目标: 界面拒绝非法白名单输入 | 输入: 在白名单表单提交 17 个字符的 AE Title | 期望: 显示错误信息，白名单行数不变"""
    win, _ = console
    before = win.peer_table.rowCount()
    win.f_ae.setText("A" * 17)
    win.f_ip.setText("127.0.0.1")
    win.f_roles["STORE"].setChecked(True)
    win.peer_add()
    actual(f"message={win.peer_msg.text()!r} rows_before={before} rows_after={win.peer_table.rowCount()}")
    assert "16" in win.peer_msg.text() and win.peer_table.rowCount() == before


def test_r20_n2_tables_read_only(console, actual):
    """TC-R20-N2 | 目标: 表格不可直接编辑 | 输入: 检查控制台中全部 QTableWidget 的编辑属性 | 期望: 所有表格 editTriggers = NoEditTriggers"""
    win, _ = console
    tables = win.findChildren(QTableWidget)
    triggers = {t.horizontalHeaderItem(0).text(): int(t.editTriggers()) for t in tables}
    actual(f"tables={len(tables)} editTriggers={triggers}")
    assert len(tables) >= 2 and all(v == 0 for v in triggers.values())


def test_ui_theme_stylesheet_loaded(console, qapp, actual):
    """TC-UI-THEME-1 | 目标: 控制台主题样式表已加载 | 输入: 与 run_gui 相同的 apply_theme(app)；检查主按钮 / 警示按钮属性与表格斑马纹 | 期望: 样式表非空且含主色 #1f6feb；启动服务为 primary、停止服务为 danger；表格开启斑马纹与中间省略"""
    from PyQt5.QtCore import Qt
    win, _ = console
    qss = qapp.styleSheet()
    actual(f"loaded={qapp._pacs_theme_loaded} qss_len={len(qss)} primary_in_qss={'#1f6feb' in qss} "
           f"start={win.btn_start.property('role')} stop={win.btn_stop.property('role')} "
           f"alternating={win.peer_table.alternatingRowColors()} elide_middle={win.log_table.textElideMode() == Qt.ElideMiddle}")
    assert qapp._pacs_theme_loaded and qss and "#1f6feb" in qss
    assert win.btn_start.property("role") == "primary" and win.btn_stop.property("role") == "danger"
    assert win.peer_table.alternatingRowColors() and win.log_table.textElideMode() == Qt.ElideMiddle


def test_r27_p3_comm_log_tab_shows_and_switches_level(console, qapp, actual):
    """TC-R27-P3 | 目标: 控制台通信日志页显示并切换级别 | 输入: offscreen 打开有通信记录的控制台，切到“通信日志”页，级别从 INFO 改为 TRACE | 期望: 表格有含 Association accepted 的行，所有单元格不可编辑；服务 dicom 级别变为 TRACE 并写回配置；保存截图"""
    win, _ = console
    win.refresh_all()
    t = win.log_table
    msgs = [t.item(r, 5).text() for r in range(t.rowCount())]
    accepted = [m for m in msgs if "Association accepted" in m]
    rejected = [r for r in range(t.rowCount()) if "Association rejected" in t.item(r, 5).text()]
    before = win.svc.log.dicom_level
    win.log_level.setCurrentText("TRACE")
    qapp.processEvents()
    saved_cfg = PacsConfig.load(win.svc.config.runtime_dir).dicom_log_level
    shot = _shot(win, qapp, 3)
    rej_level = t.item(rejected[0], 1).text() if rejected else None
    actual(f"rows={t.rowCount()} accepted_rows={len(accepted)} rejected_level={rej_level} editTriggers={int(t.editTriggers())} "
           f"level {before} -> {win.svc.log.dicom_level} saved={saved_cfg} msg={win.log_msg.text()!r} screenshot={shot}")
    assert TABS[3] == "通信日志"
    assert accepted and int(t.editTriggers()) == 0 and rej_level == "WARNING"
    assert before == "INFO" and win.svc.log.dicom_level == "TRACE" and saved_cfg == "TRACE"
    assert "TRACE" in win.log_msg.text()


def test_r28_p3_gui_export_filtered_by_ae(console, tmp_path, actual):
    """TC-R28-P3 | 目标: 控制台导出 | 输入: “通信日志”页对端 AE 筛选设为 CT_SIM_1，点击“导出”并指定文件 | 期望: 文件生成，记录行只含 CT_SIM_1，页面提示导出的行数"""
    win, _ = console
    win.log_ae.setText("CT_SIM_1")
    out = tmp_path / "gui-export.log"
    n = win.export_comm_log(str(out))
    lines = out.read_text(encoding="utf-8").splitlines()
    head = [x for x in lines if x.startswith("#")]
    body = [x for x in lines if x and not x.startswith("#")]
    others = [x for x in body if " CT_SIM_1@" not in x]
    actual(f"n={n} header={head[:3]} body={len(body)} non_CT_SIM_1={len(others)} msg={win.log_msg.text()!r}")
    assert n and n == len(body) and others == []
    assert any("ae=CT_SIM_1" in h for h in head)
    assert f"已导出 {n} 行" in win.log_msg.text()
