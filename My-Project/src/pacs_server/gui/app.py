"""PyQt5 管理控制台：三个基础页面（R20：服务状态、白名单、影像库）+ 通信日志页（R27 / R28）。

操作员姓名只记录、不认证（本期无登录 / RBAC）。所有表格只读，白名单只能经校验过的表单修改。
"""

from __future__ import annotations

import logging
import sys
from importlib import resources
from pathlib import Path

import numpy as np
from PyQt5.QtCore import QEvent, QObject, Qt, QTimer
from PyQt5.QtGui import QColor, QImage, QPixmap
from PyQt5.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QFileDialog,
                             QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
                             QLineEdit, QMainWindow, QPushButton, QSplitter, QTableWidget,
                             QTableWidgetItem, QTabWidget, QTextEdit, QTreeWidget, QTreeWidgetItem,
                             QVBoxLayout, QWidget)

from ..config import PacsConfig
from .badges import KIND_ROLE, STRIP_ROLE, BadgeDelegate, kind_for_enabled

LOG_VIEW_LIMIT = 500
LEVEL_TEXT_COLOR = {"WARNING": "#8a4b00", "ERROR": "#b42318", "CRITICAL": "#b42318"}


class _ViewportResize(QObject):
    """让空状态提示始终铺满表格视口。"""

    def __init__(self, label):
        super().__init__(label)
        self.label = label

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Resize:
            self.label.setGeometry(obj.rect())
        return False
from ..whitelist import ROLES, WhitelistError

PRIMARY_BUTTONS = {"启动服务", "新增", "保存修改", "导出"}
DANGER_BUTTONS = {"停止服务", "停用", "移除条目"}
UID_COLUMN_WIDTH = 240

# 色值（polish-admin-console-style design 第 2 节）
COLOR_ERROR_TEXT = "#c62828"
COLOR_OK_TEXT = "#1a7f37"

TABS = ["服务状态", "白名单", "影像库", "通信日志"]
LOG = logging.getLogger("pacs.gui")


def load_stylesheet() -> str:
    """读取随包分发的 style.qss；读取失败返回空串（保持 Qt 默认外观）。"""
    try:
        return resources.files("pacs_server.gui").joinpath("style.qss").read_text(encoding="utf-8")
    except Exception:  # noqa: BLE001
        LOG.exception("无法读取 style.qss，使用 Qt 默认外观")
        return ""


def apply_theme(app: QApplication) -> bool:
    """应用控制台主题：字体 + 全局样式表。返回样式表是否成功加载。"""
    if sys.platform == "win32":
        from PyQt5.QtGui import QFont
        app.setFont(QFont("Microsoft YaHei", 9))
    qss = load_stylesheet()
    if qss:
        app.setStyleSheet(qss)
    return bool(qss)


def _button(text: str) -> QPushButton:
    """按钮只多一个样式属性 role（primary / danger），文字与信号连接不变。"""
    b = QPushButton(text)
    if text in PRIMARY_BUTTONS:
        b.setProperty("role", "primary")
    elif text in DANGER_BUTTONS:
        b.setProperty("role", "danger")
    return b


def _table(headers: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setSelectionMode(QAbstractItemView.SingleSelection)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    t.horizontalHeader().setStretchLastSection(True)
    t.verticalHeader().setVisible(False)
    t.verticalHeader().setDefaultSectionSize(26)
    t.setAlternatingRowColors(True)
    t.setTextElideMode(Qt.ElideMiddle)
    t.setWordWrap(False)
    t.setShowGrid(False)
    t.setItemDelegate(BadgeDelegate(t))   # 有徽章数据的单元格画成胶囊，其余照常绘制
    hdr_font = t.horizontalHeader().font()
    hdr_font.setBold(True)
    t.horizontalHeader().setFont(hdr_font)
    # 长 UID 列（含装实例 UID 的“对象”列）：固定可拖动宽度 + 中间省略，避免撑宽表格（全文见 tooltip）
    for c, h in enumerate(headers):
        if ("UID" in h or h == "对象") and c != len(headers) - 1:
            t.horizontalHeader().setSectionResizeMode(c, QHeaderView.Interactive)
            t.horizontalHeader().resizeSection(c, UID_COLUMN_WIDTH)
    return t


def _fill(t: QTableWidget, rows: list[list], colors: list | None = None,
          kinds: dict[int, list] | None = None, strips: list | None = None):
    """填表。kinds = {列: [每行徽章种类]} 写入 KIND_ROLE；strips = [每行色条种类] 写入第 0 列 STRIP_ROLE。

    某一行一旦有徽章或色条，就不再设整行底色（级别由徽章与色条表达，表格沿用斑马纹）。
    """
    t.setRowCount(len(rows))
    for r, row in enumerate(rows):
        badge_row = bool(strips and strips[r]) or any(
            col_kinds[r] for col_kinds in (kinds or {}).values())
        for c, v in enumerate(row):
            text = "" if v is None else str(v)
            item = QTableWidgetItem(text)
            item.setToolTip(text)
            if kinds and c in kinds and kinds[c][r]:
                item.setData(KIND_ROLE, kinds[c][r])
            if c == 0 and strips and strips[r]:
                item.setData(STRIP_ROLE, strips[r])
            if colors and colors[r] and not badge_row:
                item.setBackground(QColor(colors[r]))
            t.setItem(r, c, item)


def _first(v, default: float) -> float:
    if v is None:
        return default
    try:
        from pydicom.multival import MultiValue
        if isinstance(v, (MultiValue, list, tuple)):
            v = v[0]
        return float(v)
    except (TypeError, ValueError, IndexError):
        return default


def render_preview(ds, size: int = 256) -> QImage | None:
    """未压缩 CT（按窗宽窗位）、灰度或 RGB 的预览；压缩数据不预览。"""
    try:
        if ds.file_meta.TransferSyntaxUID.is_compressed:
            return None
        rows, cols = int(ds.Rows), int(ds.Columns)
        spp = int(getattr(ds, "SamplesPerPixel", 1))
        bits = int(ds.BitsAllocated)
        raw = bytes(ds.PixelData)
        if spp == 3 and bits == 8:
            arr = np.frombuffer(raw, np.uint8)[: rows * cols * 3].reshape(rows, cols, 3).copy()
            img = QImage(arr.data, cols, rows, cols * 3, QImage.Format_RGB888).copy()
        else:
            dtype = {8: np.uint8, 16: np.int16 if int(ds.PixelRepresentation) else np.uint16}[bits]
            arr = np.frombuffer(raw, dtype)[: rows * cols].reshape(rows, cols).astype(np.float32)
            arr = arr * float(getattr(ds, "RescaleSlope", 1) or 1) + float(
                getattr(ds, "RescaleIntercept", 0) or 0)
            wc = _first(getattr(ds, "WindowCenter", None), float(arr.mean()))
            ww = _first(getattr(ds, "WindowWidth", None), float(np.ptp(arr) or 1))
            g = np.clip((arr - (wc - ww / 2)) / max(ww, 1) * 255, 0, 255).astype(np.uint8)
            g = np.ascontiguousarray(g)
            img = QImage(g.data, cols, rows, cols, QImage.Format_Grayscale8).copy()
        return img.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    except Exception:  # noqa: BLE001
        return None


class ConsoleWindow(QMainWindow):
    def __init__(self, svc, operator: str = "gui-operator"):
        super().__init__()
        self.svc = svc
        self.setWindowTitle(f"PACS B 管理控制台（实验原型）— {svc.config.runtime_dir}")
        self.resize(1200, 760)
        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)
        self.operator = QLineEdit(operator)
        self._build_status()
        self._build_peers()
        self._build_library()
        self._build_comm_log()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh_live)
        self.timer.start(2000)
        self.refresh_all()

    def op(self) -> str:
        return self.operator.text().strip() or "gui-operator"

    # ---------------- 服务状态 ----------------
    def _build_status(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        box = QGroupBox("服务")
        grid = QGridLayout(box)
        self.status_labels: dict[str, QLabel] = {}
        keys = [("ae_title", "AE Title"), ("host", "监听地址"), ("port", "端口"), ("running", "运行中"),
                ("active_associations", "活动关联"), ("max_associations", "关联上限"),
                ("patients", "患者"), ("studies", "检查"), ("series", "序列"), ("instances", "实例")]
        for i, (k, label) in enumerate(keys):
            key = QLabel(label)
            key.setProperty("role", "key")
            key.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            grid.addWidget(key, i, 0)
            lab = QLabel("-")
            lab.setProperty("role", "value")
            lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
            grid.addWidget(lab, i, 1)
            self.status_labels[k] = lab
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(0, 0)
        grid.setColumnStretch(1, 0)
        grid.setColumnStretch(2, 1)   # 第三列吸收拉伸，键值紧凑靠左
        lay.addWidget(box)
        row = QHBoxLayout()
        row.addWidget(QLabel("操作员（只记录、不认证）："))
        row.addWidget(self.operator)
        self.btn_start = _button("启动服务")
        self.btn_stop = _button("停止服务")
        self.btn_start.clicked.connect(self.start_service)
        self.btn_stop.clicked.connect(self.stop_service)
        row.addWidget(self.btn_start)
        row.addWidget(self.btn_stop)
        lay.addLayout(row)
        note = QLabel("说明：本控制台为实验原型，所有数据均为合成数据。运行日志与 DICOM 通信日志写在"
                      f" {self.svc.config.log_path.name}（runtime/logs/），可在“通信日志”页查看与导出。")
        note.setWordWrap(True)
        lay.addWidget(note)
        lay.addStretch(1)
        self.tabs.addTab(w, TABS[0])

    def start_service(self):
        self.svc.start(operator=self.op())
        self.refresh_all()

    def stop_service(self):
        self.svc.stop(operator=self.op())
        self.refresh_all()

    def refresh_status(self):
        st = self.svc.status()
        for k, lab in self.status_labels.items():
            v = st.get(k)
            lab.setText("是" if v is True else "否" if v is False else str(v))

    # ---------------- 白名单 ----------------
    def _build_peers(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.peer_table = _table(["AE Title", "IP", "端口", "角色", "启用", "说明"])
        self.peer_table.itemSelectionChanged.connect(self._peer_selected)
        lay.addWidget(self.peer_table)
        form_box = QGroupBox("新增 / 修改条目")
        form = QFormLayout(form_box)
        self.f_ae, self.f_ip, self.f_port, self.f_desc = QLineEdit(), QLineEdit(), QLineEdit(), QLineEdit()
        form.addRow("AE Title", self.f_ae)
        form.addRow("IP", self.f_ip)
        form.addRow("端口（MOVE_DEST 必填）", self.f_port)
        roles_row = QHBoxLayout()
        self.f_roles = {r: QCheckBox(r) for r in ROLES}
        for cb in self.f_roles.values():
            roles_row.addWidget(cb)
        rw = QWidget()
        rw.setLayout(roles_row)
        form.addRow("角色", rw)
        form.addRow("说明", self.f_desc)
        lay.addWidget(form_box)
        btns = QHBoxLayout()
        for text, fn in (("新增", self.peer_add), ("保存修改", self.peer_update),
                         ("启用", lambda: self.peer_enable(True)),
                         ("停用", lambda: self.peer_enable(False)), ("移除条目", self.peer_remove)):
            b = _button(text)
            b.clicked.connect(fn)
            btns.addWidget(b)
        lay.addLayout(btns)
        self.peer_msg = QLabel("")
        self.peer_msg.setWordWrap(True)
        lay.addWidget(self.peer_msg)
        self.tabs.addTab(w, TABS[1])

    def _peer_form(self) -> dict:
        port = self.f_port.text().strip()
        return {"ae_title": self.f_ae.text(), "host": self.f_ip.text().strip(),
                "port": int(port) if port.isdigit() else (port or None),
                "roles": [r for r, cb in self.f_roles.items() if cb.isChecked()],
                "description": self.f_desc.text()}

    def _peer_msg(self, text: str, ok: bool):
        self.peer_msg.setText(text)
        self.peer_msg.setStyleSheet(f"color: {COLOR_OK_TEXT}" if ok else f"color: {COLOR_ERROR_TEXT}; font-weight: bold")

    def peer_add(self):
        f = self._peer_form()
        try:
            self.svc.whitelist.add(f["ae_title"], f["host"], f["roles"], port=f["port"],
                                   description=f["description"], operator=self.op())
            self._peer_msg(f"已新增 {f['ae_title'].strip()}（新关联立即生效）", True)
        except WhitelistError as exc:
            self._peer_msg(f"未保存：{exc}", False)
        self.refresh_peers()

    def peer_update(self):
        f = self._peer_form()
        try:
            self.svc.whitelist.update(f["ae_title"], operator=self.op(), host=f["host"] or None,
                                      port=f["port"], roles=f["roles"] or None,
                                      description=f["description"])
            self._peer_msg(f"已修改 {f['ae_title'].strip()}", True)
        except WhitelistError as exc:
            self._peer_msg(f"未保存：{exc}", False)
        self.refresh_peers()

    def peer_enable(self, enabled: bool):
        try:
            self.svc.whitelist.set_enabled(self.f_ae.text(), enabled, operator=self.op())
            self._peer_msg(("已启用 " if enabled else "已停用 ") + self.f_ae.text().strip(), True)
        except WhitelistError as exc:
            self._peer_msg(f"失败：{exc}", False)
        self.refresh_peers()

    def peer_remove(self):
        try:
            self.svc.whitelist.remove(self.f_ae.text(), operator=self.op())
            self._peer_msg("已移除 " + self.f_ae.text().strip(), True)
        except WhitelistError as exc:
            self._peer_msg(f"失败：{exc}", False)
        self.refresh_peers()

    def _peer_selected(self):
        r = self.peer_table.currentRow()
        if r < 0 or self.peer_table.item(r, 0) is None:
            return
        self.f_ae.setText(self.peer_table.item(r, 0).text())
        self.f_ip.setText(self.peer_table.item(r, 1).text())
        self.f_port.setText(self.peer_table.item(r, 2).text())
        roles = self.peer_table.item(r, 3).text().split(",")
        for role, cb in self.f_roles.items():
            cb.setChecked(role in roles)
        self.f_desc.setText(self.peer_table.item(r, 5).text())

    def refresh_peers(self):
        peers = self.svc.whitelist.list()
        states = [kind_for_enabled(p.enabled) for p in peers]
        _fill(self.peer_table, [[p.ae_title, p.host, p.port or "", ",".join(p.roles),
                                 text, p.description] for p, (_, text) in zip(peers, states)],
              kinds={4: [k for k, _ in states]})

    # ---------------- 影像库 ----------------
    def _build_library(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        row = QHBoxLayout()
        self.lib_filter = QLineEdit()
        self.lib_filter.setPlaceholderText("按 PatientID 或姓名过滤")
        b = QPushButton("刷新")
        b.clicked.connect(self.refresh_library)
        row.addWidget(self.lib_filter)
        row.addWidget(b)
        lay.addLayout(row)
        split = QSplitter()
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["患者 / 检查 / 序列 / 实例", "信息"])
        self.tree.setColumnWidth(0, 330)
        self.tree.itemSelectionChanged.connect(self._tree_selected)
        split.addWidget(self.tree)
        right = QWidget()
        rl = QVBoxLayout(right)
        self.preview = QLabel("选择实例以预览（管理用途，非诊断显示）")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(280, 280)
        self.preview_info = QTextEdit()
        self.preview_info.setReadOnly(True)
        rl.addWidget(self.preview)
        rl.addWidget(self.preview_info)
        split.addWidget(right)
        split.setSizes([700, 400])
        lay.addWidget(split)
        self.tabs.addTab(w, TABS[2])

    def refresh_library(self):
        self.tree.clear()
        flt = self.lib_filter.text().strip().lower()
        db = self.svc.db
        for p in db.query("SELECT * FROM patients ORDER BY patient_id"):
            if flt and flt not in p["patient_id"].lower() and flt not in p["patient_name"].lower():
                continue
            label = f"{p['patient_id'] or '(空 ID)'}  {p['patient_name']}"
            info = f"{p['birth_date']} {p['sex']}" + ("  ⚠人口学不一致" if p["demographics_conflict"] else "")
            pi = QTreeWidgetItem([label, info])
            self.tree.addTopLevelItem(pi)
            for st in db.query("SELECT * FROM studies WHERE patient_pk=? ORDER BY study_date", (p["id"],)):
                si = QTreeWidgetItem([f"检查 {st['study_date']} {st['description']}",
                                      f"Acc={st['accession']} UID={st['study_uid']}"])
                pi.addChild(si)
                for se in db.query("SELECT * FROM series WHERE study_pk=?", (st["id"],)):
                    n = db.scalar("SELECT COUNT(*) FROM instances WHERE series_pk=?", (se["id"],))
                    sei = QTreeWidgetItem([f"序列 {se['series_number']} {se['modality']} {se['description']}",
                                           f"{n} 张"])
                    si.addChild(sei)
                    for ins in db.query("SELECT sop_uid, instance_number FROM instances WHERE series_pk=?"
                                        " ORDER BY CAST(instance_number AS INTEGER)", (se["id"],)):
                        it = QTreeWidgetItem([f"实例 {ins['instance_number']}", ins["sop_uid"]])
                        it.setData(0, Qt.UserRole, ins["sop_uid"])
                        sei.addChild(it)
            pi.setExpanded(True)

    def _tree_selected(self):
        items = self.tree.selectedItems()
        if not items:
            return
        uid = items[0].data(0, Qt.UserRole)
        if uid:
            self.show_instance(uid)

    def show_instance(self, uid: str):
        from ..dicomutil import parse_file_bytes
        row = self.svc.instance_row(uid)
        if row is None:
            return
        path = self.svc.config.store_dir / row["rel_path"]
        try:
            ds = parse_file_bytes(path.read_bytes())
            img = render_preview(ds)
        except Exception as exc:  # noqa: BLE001
            ds, img = None, None
            self.preview_info.setPlainText(f"无法读取：{exc}")
        if img is not None:
            self.preview.setPixmap(QPixmap.fromImage(img))
        else:
            self.preview.setText("压缩数据或无法预览")
        if ds is not None:
            self.preview_info.setPlainText(
                f"SOP Instance UID: {uid}\n模态: {row['modality']}  传输语法: {row['transfer_syntax']}\n"
                f"来源: {row['source_ae']}@{row['source_ip']}  接收: {row['received_at']}\n"
                f"dataset_sha256: {row['dataset_sha256']}\npixel_sha256: {row['pixel_sha256']}\n"
                f"关联号: #{row['assoc_id']}（可在“通信日志”页按此号查找接收记录）")

    # ---------------- 通信日志（R27 / R28） ----------------
    def _build_comm_log(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        top = QHBoxLayout()
        top.addWidget(QLabel("DICOM 日志级别："))
        self.log_level = QComboBox()
        self.log_level.addItems(["INFO", "TRACE"])
        self.log_level.setCurrentText(self.svc.log.dicom_level)
        self.log_level.currentTextChanged.connect(self.set_log_level)
        top.addWidget(self.log_level)
        hint = QLabel("INFO：关联、协商结果、每个请求与最终响应；TRACE：另含提议的上下文、"
                      "待定响应与子操作。切换立即生效并写回配置。")
        hint.setWordWrap(True)
        top.addWidget(hint, 1)
        lay.addLayout(top)
        flt = QHBoxLayout()
        self.log_ae = QLineEdit()
        self.log_ae.setPlaceholderText("对端 AE（精确匹配，可空）")
        self.log_min = QComboBox()
        self.log_min.addItems(["TRACE", "INFO", "WARNING", "ERROR"])
        self.log_cat = QComboBox()
        self.log_cat.addItems(["dicom", "all"])
        self.log_text = QLineEdit()
        self.log_text.setPlaceholderText("包含文字（可空），如 0xA700、实例 UID、#12")
        for label, wid in (("对端 AE", self.log_ae), ("最低级别", self.log_min),
                           ("类别", self.log_cat), ("包含", self.log_text)):
            flt.addWidget(QLabel(label))
            flt.addWidget(wid)
        b_refresh = _button("刷新")
        b_refresh.clicked.connect(self.refresh_comm_log)
        b_export = _button("导出")
        b_export.clicked.connect(lambda: self.export_comm_log())
        flt.addWidget(b_refresh)
        flt.addWidget(b_export)
        lay.addLayout(flt)
        self.log_msg = QLabel("")
        self.log_msg.setWordWrap(True)
        lay.addWidget(self.log_msg)
        self.log_table = _table(["时间", "级别", "类别", "关联", "对端", "消息"])
        self.log_table.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        self.log_empty = QLabel("没有符合条件的日志", self.log_table.viewport())
        self.log_empty.setAlignment(Qt.AlignCenter)
        self.log_empty.setProperty("role", "empty")
        self.log_table.viewport().installEventFilter(_ViewportResize(self.log_empty))
        lay.addWidget(self.log_table)
        self.tabs.addTab(w, TABS[3])

    def _log_filter(self):
        from ..commlog import LogFilter, parse_categories
        return LogFilter(ae=self.log_ae.text() or None, min_level=self.log_min.currentText(),
                         categories=parse_categories(self.log_cat.currentText()),
                         contains=self.log_text.text() or None)

    def set_log_level(self, level: str):
        try:
            new = self.svc.set_dicom_log_level(level, operator=self.op())
            self._log_msg(f"DICOM 日志级别已切换为 {new}（立即生效，已写回配置）", True)
        except ValueError as exc:
            self._log_msg(f"未切换：{exc}", False)
        self.refresh_comm_log()

    def _log_msg(self, text: str, ok: bool):
        self.log_msg.setText(text)
        self.log_msg.setStyleSheet(f"color: {COLOR_OK_TEXT}" if ok else
                                   f"color: {COLOR_ERROR_TEXT}; font-weight: bold")

    def refresh_comm_log(self):
        from ..commlog import select
        try:
            recs = select(self.svc.log.files(), self._log_filter())
        except ValueError as exc:
            self._log_msg(f"筛选条件无效：{exc}", False)
            return []
        shown = recs[-LOG_VIEW_LIMIT:]
        _fill(self.log_table, [[f"{r.date} {r.time}", r.level, r.cat,
                                f"#{r.assoc}" if r.assoc else "", f"{r.ae}@{r.addr}" if r.ae else "",
                                r.msg] for r in shown])
        for i, r in enumerate(shown):
            color = LEVEL_TEXT_COLOR.get(r.level)
            if color:
                for c in (1, 5):
                    self.log_table.item(i, c).setForeground(QColor(color))
        if shown:
            self.log_table.scrollToBottom()
        self.log_empty.setGeometry(self.log_table.viewport().rect())
        self.log_empty.setVisible(not shown)
        self._log_count = (len(shown), len(recs))
        return shown

    def export_comm_log(self, path: str | None = None):
        from ..commlog import SOURCE_LABEL, export_log
        if not path:
            path, _ = QFileDialog.getSaveFileName(self, "导出通信日志", "dicom-comm-log.log",
                                                  "日志 (*.log);;CSV (*.csv)")
        if not path:
            return None
        fmt = "csv" if str(path).lower().endswith(".csv") else "log"
        try:
            flt = self._log_filter()
            n = export_log(self.svc.log.files(), Path(path), flt, fmt=fmt,
                           source=SOURCE_LABEL, ae_title=self.svc.config.ae_title)
        except (ValueError, OSError) as exc:
            self._log_msg(f"导出失败：{exc}", False)
            return None
        self._log_msg(f"已导出 {n} 行到 {path}（{flt.describe()}，格式 {fmt}）", True)
        return n

    # ---------------- 刷新 ----------------
    def refresh_live(self):
        self.refresh_status()   # 通信日志页不自动轮询（E7），点“刷新”时重新读取

    def refresh_all(self):
        self.refresh_status()
        self.refresh_peers()
        self.refresh_library()
        self.refresh_comm_log()


def run_gui(runtime: Path, autostart: bool = False) -> int:
    from ..service import PacsService
    app = QApplication.instance() or QApplication(sys.argv)
    apply_theme(app)
    svc = PacsService(PacsConfig.load(runtime))
    win = ConsoleWindow(svc)
    if autostart:
        win.start_service()
    win.show()
    code = app.exec_()
    svc.stop(operator=win.op())
    svc.close()
    return code
