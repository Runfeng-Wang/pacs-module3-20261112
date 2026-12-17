"""DICOM 通信日志：状态码含义、协商结果描述、日志解析与导出（add-dicom-comm-log E4 / E6）。

日志行格式见 runlog.py。导出只以只读方式打开日志文件，绝不修改、截断或轮转它。
"""

from __future__ import annotations

import csv
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable, Iterator

from pydicom.uid import UID
from pynetdicom.status import code_to_category

from .runlog import CATEGORIES, TRACE

# ---------------- 状态码含义（E4） ----------------
_COMMON = {
    0x0000: "Success",
    0x0122: "Refused: SOP Class not supported",
    0x0124: "Refused: Not authorized",
    0x0110: "Failure: Processing failure",
    0x0211: "Failure: Unrecognized operation",
    0xFE00: "Cancel: Operation terminated by C-CANCEL",
}
_QR = {
    0xA700: "Refused: Out of resources",
    0xA702: "Refused: Out of resources - unable to perform sub-operations",
    0xA900: "Error: Identifier does not match SOP Class",
    0xB000: "Warning: Sub-operations complete - one or more failures or warnings",
    0xC000: "Failure: Unable to process",
}
SERVICE_STATUS: dict[str, dict[int, str]] = {
    "C-ECHO": {},
    # 与 store.py / 一致性声明的 C-STORE 状态码一一对应（TC-DOC-1 会核对 store.STATUS_TEXT）
    "C-STORE": {
        0xA700: "Refused: Out of resources - storage write failed",
        0xA900: "Error: Data set does not match SOP Class",
        0xC001: "Error: Cannot understand - missing required attribute",
        0xC002: "Error: Cannot understand - SOP Instance UID differs from request",
        0xC003: "Error: Cannot understand - patient/study/series hierarchy conflict",
        0xC004: "Error: Cannot understand - data set not parseable",
        0xC010: "Error: Cannot understand - SOP Instance UID exists with different content"
                " (new data quarantined)",
        0xC0FF: "Error: Cannot understand - internal database transaction failed",
    },
    "C-FIND": {0xFF00: "Pending: Match returned",
               0xFF01: "Pending: Match returned, optional keys not supported", **_QR},
    "C-MOVE": {0xFF00: "Pending: Sub-operations continuing",
               0xA801: "Refused: Move destination unknown", **_QR},
    "C-GET": {0xFF00: "Pending: Sub-operations continuing", **_QR},
}
# 服务器自身原因的失败：落盘失败、内部事务失败、pynetdicom 处理器异常（0xC2xx–0xC5xx）
_INTERNAL = {0xA700, 0xC0FF, 0x0110}


def status_text(service: str, code: int) -> str:
    table = SERVICE_STATUS.get(service, {})
    if code in table:
        return table[code]
    if code in _COMMON:
        return _COMMON[code]
    try:
        return code_to_category(code)
    except Exception:  # noqa: BLE001
        return "Unknown"


def status_level(service: str, code: int) -> int:
    if code in (0xFF00, 0xFF01):
        return TRACE
    if code == 0x0000:
        return logging.INFO
    if code in _INTERNAL or 0xC200 <= code <= 0xC5FF:
        return logging.ERROR
    return logging.WARNING


def fmt_status(service: str, code: int) -> str:
    return f"status=0x{code:04X} ({status_text(service, code)})"


# ---------------- 协商结果描述 ----------------
def uid_name(uid) -> str:
    """'CT Image Storage (1.2.840.10008.5.1.4.1.1.2)'；未知 UID 只写 UID。"""
    try:
        u = UID(str(uid))
        name = u.name
        return f"{name} ({u})" if name and name != str(u) else str(u)
    except Exception:  # noqa: BLE001
        return str(uid)


def ts_name(uid) -> str:
    try:
        u = UID(str(uid))
        return u.name if u.name and u.name != str(u) else str(u)
    except Exception:  # noqa: BLE001
        return str(uid)


CONTEXT_RESULT = {
    0: "acceptance",
    1: "user rejection",
    2: "no reason (provider rejection)",
    3: "abstract syntax not supported",
    4: "transfer syntax(es) not supported",
}
RJ_RESULT = {1: "rejected-permanent", 2: "rejected-transient"}
RJ_SOURCE = {1: "service-user", 2: "service-provider (ACSE)", 3: "service-provider (presentation)"}
RJ_REASON = {
    1: {1: "no-reason-given", 2: "application-context-name-not-supported",
        3: "calling-AE-title-not-recognized", 7: "called-AE-title-not-recognized"},
    2: {1: "no-reason-given", 2: "protocol-version-not-supported"},
    3: {1: "temporary-congestion", 2: "local-limit-exceeded"},
}


def fmt_reject(result: int, source: int, reason: int) -> str:
    return (f"result={result} ({RJ_RESULT.get(result, '?')}) "
            f"source={source} ({RJ_SOURCE.get(source, '?')}) "
            f"reason={reason} ({RJ_REASON.get(source, {}).get(reason, '?')})")


def fmt_elapsed(seconds: float) -> str:
    ms = seconds * 1000
    return f"elapsed {ms:.0f} ms" if ms < 10000 else f"elapsed {seconds:.1f} s"


# ---------------- 解析（E6） ----------------
LINE_RE = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2}) (?P<time>\d{2}:\d{2}:\d{2}\.\d{3}) (?P<level>[A-Z]+)\s+"
    r"\[(?P<cat>[a-z]+)\] \[(?P<ctx>[^\]]*)\] (?P<msg>.*)$")
CTX_RE = re.compile(r"^#(?P<assoc>\S+) (?P<ae>.*)@(?P<addr>[^@]*)$")
LEVEL_ORDER = {"TRACE": TRACE, "DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40,
               "CRITICAL": 50}


@dataclass
class Record:
    date: str
    time: str
    level: str
    cat: str
    assoc: str
    ae: str
    addr: str
    msg: str
    lines: list[str] = field(default_factory=list)

    @property
    def when(self) -> datetime:
        return datetime.strptime(f"{self.date} {self.time}", "%Y-%m-%d %H:%M:%S.%f")

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


def parse_lines(lines: Iterable[str]) -> Iterator[Record]:
    """逐行解析；不符合格式的行并入上一条记录（文件开头的孤行忽略）。"""
    cur: Record | None = None
    for raw in lines:
        line = raw.rstrip("\r\n")
        m = LINE_RE.match(line)
        if not m:
            if cur is not None and line:
                cur.lines.append(line)
                cur.msg += " | " + line.strip()
            continue
        if cur is not None:
            yield cur
        ctx = m["ctx"]
        cm = CTX_RE.match(ctx) if ctx != "-" else None
        cur = Record(m["date"], m["time"], m["level"], m["cat"],
                     cm["assoc"] if cm else "", cm["ae"] if cm else "", cm["addr"] if cm else "",
                     m["msg"], [line])
    if cur is not None:
        yield cur


def read_records(files: Iterable[Path]) -> Iterator[Record]:
    for f in files:
        with open(f, "r", encoding="utf-8", errors="replace") as fh:   # 只读
            yield from parse_lines(fh)


# ---------------- 筛选与导出（E6） ----------------
_TIME_FORMATS = (("%Y-%m-%d %H:%M:%S", timedelta(seconds=1)),
                 ("%Y-%m-%dT%H:%M:%S", timedelta(seconds=1)),
                 ("%Y-%m-%d %H:%M", timedelta(minutes=1)),
                 ("%Y-%m-%d", timedelta(days=1)))
_TIME_ONLY = (("%H:%M:%S", timedelta(seconds=1)), ("%H:%M", timedelta(minutes=1)))
TIME_HINT = "时间格式应为 YYYY-MM-DD HH:MM[:SS]、YYYY-MM-DD，或只写 HH:MM[:SS]（表示当天）"


def parse_time_bound(text: str | None, *, upper: bool = False,
                     today: datetime | None = None) -> datetime | None:
    """解析 --since / --until。upper=True 时取所给精度的末尾（--until 15:10 含 15:10:59.999）。"""
    if text is None or str(text).strip() == "":
        return None
    s = str(text).strip()
    for fmt, step in _TIME_FORMATS:
        try:
            t = datetime.strptime(s, fmt)
            return t + step - timedelta(microseconds=1) if upper else t
        except ValueError:
            pass
    base = (today or datetime.now()).replace(hour=0, minute=0, second=0, microsecond=0)
    for fmt, step in _TIME_ONLY:
        try:
            t = datetime.strptime(s, fmt)
            t = base.replace(hour=t.hour, minute=t.minute, second=t.second)
            return t + step - timedelta(microseconds=1) if upper else t
        except ValueError:
            pass
    raise ValueError(f"{TIME_HINT}：{text!r}")


def parse_categories(text: str | None) -> tuple[str, ...] | None:
    """'dicom'（默认）、'all'（None = 全部）或逗号分隔的类别列表。"""
    if text is None or str(text).strip() == "":
        return ("dicom",)
    s = str(text).strip().lower()
    if s == "all":
        return None
    cats = tuple(c.strip() for c in s.split(",") if c.strip())
    bad = [c for c in cats if c not in CATEGORIES]
    if bad or not cats:
        raise ValueError(f"未知类别 {bad or s!r}（可选：all 或 {', '.join(CATEGORIES)}）")
    return cats


@dataclass
class LogFilter:
    since: datetime | None = None
    until: datetime | None = None
    ae: str | None = None
    min_level: str = "TRACE"
    categories: tuple[str, ...] | None = ("dicom",)
    contains: str | None = None

    def __post_init__(self):
        lv = str(self.min_level or "TRACE").strip().upper()
        if lv not in LEVEL_ORDER:
            raise ValueError(f"未知级别 {self.min_level!r}（可选：TRACE / INFO / WARNING / ERROR）")
        self.min_level = lv
        if self.ae is not None:
            self.ae = self.ae.strip() or None
        if self.contains is not None:
            self.contains = self.contains or None

    def match(self, r: Record) -> bool:
        if self.categories is not None and r.cat not in self.categories:
            return False
        if LEVEL_ORDER.get(r.level, 0) < LEVEL_ORDER[self.min_level]:
            return False
        if self.ae is not None and r.ae != self.ae:
            return False
        if self.contains and self.contains.lower() not in r.text.lower():
            return False
        if self.since or self.until:
            t = r.when
            if self.since and t < self.since:
                return False
            if self.until and t > self.until:
                return False
        return True

    def describe(self) -> str:
        parts = [f"category={'all' if self.categories is None else ','.join(self.categories)}",
                 f"level>={self.min_level}"]
        if self.ae:
            parts.append(f"ae={self.ae}")
        if self.since:
            parts.append(f"since={self.since:%Y-%m-%d %H:%M:%S}")
        if self.until:
            parts.append(f"until={self.until:%Y-%m-%d %H:%M:%S.%f}"[:-3])
        if self.contains:
            parts.append(f"contains={self.contains!r}")
        return " ".join(parts)


def select(files: Iterable[Path], flt: LogFilter) -> list[Record]:
    return [r for r in read_records(files) if flt.match(r)]


# 导出文件头里的“来源”只写 runtime 内的相对位置，不写本机绝对路径（导出文件常发给对端组，避免泄露用户目录）
SOURCE_LABEL = "<runtime>/logs/pacs.log"

CSV_HEADER = ["日期", "时间", "级别", "类别", "关联号", "对端AE", "对端地址", "消息"]


def export_log(files: list[Path], out: Path, flt: LogFilter, fmt: str = "log",
               source: str = "", ae_title: str = "") -> int:
    """按条件导出；返回导出的记录数。fmt = log（原始行 + # 文件头）或 csv（UTF-8 BOM）。"""
    fmt = (fmt or "log").lower()
    if fmt not in ("log", "csv"):
        raise ValueError(f"导出格式只能是 log 或 csv：{fmt!r}")
    out = Path(out)
    resolved = {Path(f).resolve() for f in files}
    if out.resolve() in resolved:
        raise ValueError("导出目标不能是日志文件本身")
    recs = select(files, flt)
    out.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "csv":
        with open(out, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(CSV_HEADER)
            for r in recs:
                w.writerow([r.date, r.time, r.level, r.cat, r.assoc and f"#{r.assoc}", r.ae,
                            r.addr, r.msg])
    else:
        with open(out, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(f"# DICOM 通信日志导出{(' - ' + ae_title) if ae_title else ''}\n")
            fh.write(f"# 导出时间: {datetime.now():%Y-%m-%d %H:%M:%S}\n")
            fh.write(f"# 来源: {source or ', '.join(str(f) for f in files)}\n")
            fh.write(f"# 筛选条件: {flt.describe()}\n")
            fh.write(f"# 记录数: {len(recs)}\n")
            fh.write("# 行格式: 日期 时间.毫秒 级别 [类别] [#关联号 对端AE@IP:端口] 消息\n")
            for r in recs:
                fh.write(r.text + "\n")
    return len(recs)
