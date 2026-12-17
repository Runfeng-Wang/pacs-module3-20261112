"""运行日志与通信日志（reduce-scope D1；add-dicom-comm-log E1/E3/E5）。

一个 runtime 一个日志文件：<runtime>/logs/pacs.log（UTF-8，10 MB × 5 轮转）。
行格式参照 Orthanc 的 DICOM 日志，人读顺手、程序也能可靠解析（导出时要用）：

    2026-12-16 15:07:21.102 INFO    [dicom] [#3 CT_SIM_1@127.0.0.1:53211] Association accepted: ...
    日期        时间.毫秒    级别     [类别]  [关联号 对端AE@IP:端口]       消息

- 类别：dicom（DICOM 通信）、store（入库与对账）、admin（白名单维护）、service（服务启停与设置）。
- 没有关联上下文的行写 [-]。消息中的换行一律折成 " | "，保证一条记录一行。
- dicom 类别的级别可在 INFO / TRACE 之间切换；其余类别固定 INFO。
"""

from __future__ import annotations

import itertools
import logging
from dataclasses import dataclass
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

TRACE = 5
logging.addLevelName(TRACE, "TRACE")

CATEGORIES = ("dicom", "store", "admin", "service")
DICOM_LEVELS = ("INFO", "TRACE")
LOG_MAX_BYTES = 10 * 1024 * 1024
LOG_BACKUPS = 5

_instances = itertools.count(1)


@dataclass
class PeerInfo:
    """一条关联的对端信息，也是日志行里的关联上下文标签。"""
    ae_title: str
    ip: str
    assoc_id: str = ""
    port: int = 0

    @property
    def label(self) -> str:
        return f"#{self.assoc_id or '?'} {self.ae_title or '?'}@{self.ip}:{self.port}"

    def __str__(self) -> str:  # 供日志 ctx 使用
        return self.label


class LineFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created)
        ctx = getattr(record, "ctx", None) or "-"
        cat = getattr(record, "cat", None) or record.name.rsplit(".", 1)[-1]
        msg = record.getMessage()
        if record.exc_info:
            msg += " | " + self.formatException(record.exc_info)
        msg = msg.replace("\r", "").replace("\n", " | ")
        return (f"{ts:%Y-%m-%d %H:%M:%S}.{ts.microsecond // 1000:03d} "
                f"{record.levelname:<7} [{cat}] [{ctx}] {msg}")


def validate_dicom_level(level: str) -> str:
    v = str(level or "").strip().upper()
    if v not in DICOM_LEVELS:
        raise ValueError(f"dicom 日志级别只能是 {' / '.join(DICOM_LEVELS)}：{level!r}")
    return v


class RuntimeLog:
    """每个 PacsService 一个实例；各自的 logger 名互不相同，同一进程里多个服务不会串日志。"""

    def __init__(self, path: Path, dicom_level: str = "INFO"):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._base = logging.getLogger(f"pacs.rt{next(_instances)}")
        self._base.setLevel(TRACE)
        self.handler = RotatingFileHandler(self.path, maxBytes=LOG_MAX_BYTES,
                                           backupCount=LOG_BACKUPS, encoding="utf-8")
        self.handler.setFormatter(LineFormatter())
        self.handler.setLevel(TRACE)
        self._base.addHandler(self.handler)
        self._loggers = {c: self._base.getChild(c) for c in CATEGORIES}
        for lg in self._loggers.values():
            lg.setLevel(logging.INFO)
        self.dicom_level = "INFO"
        self.set_dicom_level(dicom_level)

    # ---------- 级别 ----------
    def set_dicom_level(self, level: str) -> str:
        v = validate_dicom_level(level)
        self._loggers["dicom"].setLevel(TRACE if v == "TRACE" else logging.INFO)
        self.dicom_level = v
        return v

    def trace_enabled(self) -> bool:
        return self._loggers["dicom"].isEnabledFor(TRACE)

    # ---------- 写日志 ----------
    def log(self, cat: str, level: int, msg: str, *args, ctx=None, exc_info=None) -> None:
        self._loggers[cat].log(level, msg, *args, exc_info=exc_info,
                               extra={"ctx": str(ctx) if ctx else "-", "cat": cat})

    def dicom(self, level: int, msg: str, *args, ctx=None) -> None:
        self.log("dicom", level, msg, *args, ctx=ctx)

    def trace(self, msg: str, *args, ctx=None) -> None:
        lg = self._loggers["dicom"]
        if lg.isEnabledFor(TRACE):
            self.log("dicom", TRACE, msg, *args, ctx=ctx)

    def store(self, level: int, msg: str, *args, ctx=None, exc_info=None) -> None:
        self.log("store", level, msg, *args, ctx=ctx, exc_info=exc_info)

    def admin(self, level: int, msg: str, *args) -> None:
        self.log("admin", level, msg, *args)

    def service(self, level: int, msg: str, *args) -> None:
        self.log("service", level, msg, *args)

    # ---------- 读取与关闭 ----------
    def flush(self) -> None:
        self.handler.flush()

    def read_text(self) -> str:
        self.flush()
        return self.path.read_text(encoding="utf-8") if self.path.exists() else ""

    def files(self) -> list[Path]:
        """按时间从旧到新：pacs.log.5 … pacs.log.1, pacs.log。"""
        self.flush()
        out = [self.path.with_name(f"{self.path.name}.{i}") for i in range(LOG_BACKUPS, 0, -1)]
        return [p for p in out if p.exists()] + ([self.path] if self.path.exists() else [])

    def close(self) -> None:
        self._base.removeHandler(self.handler)
        self.handler.close()
