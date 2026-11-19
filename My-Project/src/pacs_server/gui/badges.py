"""级别 / 结果 / 状态徽章：配色表、取值映射、WCAG 对比度与绘制委托（add-console-severity-badges）。

所有徽章颜色只定义在 PALETTE 一处；style.qss 中的胶囊按钮颜色与此保持一致。
颜色从不单独承载信息：徽章始终显示文字，圆点与行首色条只是额外线索。
"""

from __future__ import annotations

from dataclasses import dataclass

from PyQt5.QtCore import QRectF, QSize, Qt
from PyQt5.QtGui import QColor, QFontMetrics, QPainter, QPalette, QPen
from PyQt5.QtWidgets import QApplication, QStyle, QStyledItemDelegate, QStyleOptionViewItem

from ..alerts import ALERT_TYPES

KIND_ROLE = Qt.UserRole + 1      # 单元格徽章种类（high / medium / low / success / neutral）
STRIP_ROLE = Qt.UserRole + 2     # 行首色条种类（只在第 0 列读取）


@dataclass(frozen=True)
class Swatch:
    bg: str      # 徽章底色
    fg: str      # 文字
    dot: str     # 圆点 / 行首色条


PALETTE: dict[str, Swatch] = {
    "high": Swatch("#fde8e8", "#b42318", "#d92d20"),
    "medium": Swatch("#fff1cc", "#8a4b00", "#f79009"),
    "low": Swatch("#e8eef7", "#344e74", "#5b7db1"),
    "success": Swatch("#e6f4ea", "#146c2e", "#2da44e"),
    "neutral": Swatch("#eef0f2", "#57606a", "#8c959f"),
}

SEVERITY_TEXT = {"high": "高", "medium": "中", "low": "低"}
ACK_TEXT = "已确认"
OUTCOME_KIND = {"success": "success", "failure": "high", "warning": "medium",
                "info": "low", "cancelled": "low"}


def kind_for_severity(severity: str | None, acknowledged: bool = False) -> str:
    if acknowledged:
        return "neutral"
    return severity if severity in SEVERITY_TEXT else "neutral"


def severity_label(severity: str | None, acknowledged: bool = False) -> str:
    if acknowledged:
        return ACK_TEXT
    return SEVERITY_TEXT.get(severity or "", severity or "")


def kind_for_outcome(outcome: str | None) -> str:
    return OUTCOME_KIND.get(outcome or "", "neutral")


def kind_for_category(category: str | None) -> str:
    entry = ALERT_TYPES.get(category or "")
    return kind_for_severity(entry[0]) if entry else "neutral"


def kind_for_enabled(enabled: bool) -> tuple[str, str]:
    return ("success", "启用") if enabled else ("neutral", "停用")


# ---------- WCAG 2.x 对比度 ----------
def _luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    chans = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in chans]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast_ratio(fg: str, bg: str) -> float:
    a, b = sorted((_luminance(fg), _luminance(bg)), reverse=True)
    return (a + 0.05) / (b + 0.05)


# ---------- 绘制委托 ----------
class BadgeDelegate(QStyledItemDelegate):
    """有 KIND_ROLE 的单元格画成圆角胶囊（圆点 + 文字）；第 0 列有 STRIP_ROLE 时在左缘画 4 px 色条。

    只负责绘制：数据仍在 item 中，选择、复制、筛选、排序不受影响。
    """

    PAD_X = 9
    DOT = 6
    GAP = 6
    STRIP = 4

    def _strip(self, painter, option, index):
        if index.column() != 0:
            return
        kind = index.sibling(index.row(), 0).data(STRIP_ROLE)
        if kind in PALETTE:
            r = option.rect
            painter.fillRect(r.x(), r.y(), self.STRIP, r.height(), QColor(PALETTE[kind].dot))

    def paint(self, painter: QPainter, option, index):
        kind = index.data(KIND_ROLE)
        if kind not in PALETTE:
            strip = index.column() == 0 and index.data(STRIP_ROLE) in PALETTE
            if not strip:
                super().paint(painter, option, index)
                return
            # 有行首色条的普通单元格：先画整格背景，再画色条，文字右移避开色条
            opt = QStyleOptionViewItem(option)
            self.initStyleOption(opt, index)
            text, opt.text = opt.text, ""
            style = opt.widget.style() if opt.widget else QApplication.style()
            style.drawControl(QStyle.CE_ItemViewItem, opt, painter, opt.widget)
            painter.save()
            self._strip(painter, option, index)
            r = option.rect.adjusted(self.STRIP + 6, 0, -4, 0)
            painter.setPen(opt.palette.color(QPalette.HighlightedText if option.state & QStyle.State_Selected
                                             else QPalette.Text))
            painter.drawText(r, Qt.AlignVCenter | Qt.AlignLeft,
                             QFontMetrics(opt.font).elidedText(text, Qt.ElideRight, r.width()))
            painter.restore()
            return
        sw = PALETTE[kind]
        text = str(index.data(Qt.DisplayRole) or "")
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        # 背景：选中行沿用选中色，其余沿用斑马纹 / 白底
        self.initStyleOption(option, index)
        if option.state & QStyle.State_Selected:
            painter.fillRect(option.rect, option.palette.highlight())
        self._strip(painter, option, index)
        fm = QFontMetrics(option.font)
        h = min(option.rect.height() - 6, fm.height() + 6)
        w = self.PAD_X * 2 + self.DOT + self.GAP + fm.horizontalAdvance(text)
        w = min(w, option.rect.width() - 8)
        x = option.rect.x() + (self.STRIP + 4 if index.column() == 0 else 4)
        y = option.rect.y() + (option.rect.height() - h) / 2
        pill = QRectF(x, y, w, h)
        painter.setPen(QPen(QColor("#ffffff"), 1.2) if option.state & QStyle.State_Selected
                       else QPen(QColor(sw.dot).lighter(160), 1))
        painter.setBrush(QColor(sw.bg))
        painter.drawRoundedRect(pill, h / 2, h / 2)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(sw.dot))
        painter.drawEllipse(QRectF(x + self.PAD_X, y + (h - self.DOT) / 2, self.DOT, self.DOT))
        painter.setPen(QColor(sw.fg))
        f = option.font
        f.setBold(True)
        painter.setFont(f)
        tx = x + self.PAD_X + self.DOT + self.GAP
        painter.drawText(QRectF(tx, y, w - (tx - x) - self.PAD_X / 2, h),
                         Qt.AlignVCenter | Qt.AlignLeft,
                         QFontMetrics(f).elidedText(text, Qt.ElideRight, int(w - (tx - x))))
        painter.restore()

    def sizeHint(self, option, index):
        base = super().sizeHint(option, index)
        if index.data(KIND_ROLE) not in PALETTE:
            return base
        f = option.font
        f.setBold(True)
        text = str(index.data(Qt.DisplayRole) or "")
        w = self.PAD_X * 2 + self.DOT + self.GAP + QFontMetrics(f).horizontalAdvance(text) + 12
        if index.column() == 0:
            w += self.STRIP + 4
        return QSize(max(base.width(), w), max(base.height(), QFontMetrics(f).height() + 10))
