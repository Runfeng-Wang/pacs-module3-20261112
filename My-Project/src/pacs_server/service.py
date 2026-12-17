"""PacsService：组装各组件，负责启停、启动对账、取回时读取库内文件、日志级别切换。"""

from __future__ import annotations

import logging
from pathlib import Path

from pydicom.dataset import Dataset

from .config import PacsConfig
from .db import Database
from .dicomutil import parse_file_bytes
from .query import QueryEngine
from .runlog import PeerInfo, RuntimeLog, validate_dicom_level
from .store import ImageStore
from .whitelist import Whitelist


DEFAULT_OPERATOR = "local-operator"   # 不读取操作系统用户名，避免把个人信息写进日志


class PacsService:
    def __init__(self, config: PacsConfig):
        config.ensure_dirs()
        self.config = config
        self.log = RuntimeLog(config.log_path, config.dicom_log_level)
        try:
            self.db = Database(config.db_path)
        except Exception:
            self.log.close()
            raise
        self.whitelist = Whitelist(self.db, self.log)
        self.store = ImageStore(self)
        self.query = QueryEngine(self)
        self.dicom = None
        self.running = False

    @classmethod
    def open(cls, runtime_dir: Path | str) -> "PacsService":
        return cls(PacsConfig.load(runtime_dir))

    # ---------- 启停 ----------
    def start(self, operator: str | None = None) -> dict:
        from .netserver import DicomServer

        if self.running:
            return {}
        summary = self.store.reconcile()
        self.dicom = DicomServer(self)
        self.dicom.start()
        self.running = True
        self.log.service(logging.INFO, "Service started by %s: %s on %s:%s | reconcile: %d"
                         " orphan(s), %d missing file(s)", operator or DEFAULT_OPERATOR,
                         self.config.ae_title, self.config.host, self.config.port,
                         len(summary["orphans"]), len(summary["missing"]))
        return summary

    def stop(self, operator: str | None = None) -> None:
        if not self.running:
            return
        if self.dicom:
            self.dicom.stop()
        self.running = False
        self.log.service(logging.INFO, "Service stopped by %s", operator or DEFAULT_OPERATOR)

    def close(self) -> None:
        self.stop()
        self.db.close()
        self.log.close()

    def status(self) -> dict:
        db = self.db
        return {
            "ae_title": self.config.ae_title, "host": self.config.host, "port": self.config.port,
            "running": self.running,
            "active_associations": self.dicom.active_associations() if self.dicom else 0,
            "max_associations": self.config.max_associations,
            "patients": db.scalar("SELECT COUNT(*) FROM patients"),
            "studies": db.scalar("SELECT COUNT(*) FROM studies"),
            "series": db.scalar("SELECT COUNT(*) FROM series"),
            "instances": db.scalar("SELECT COUNT(*) FROM instances"),
        }

    # ---------- 通信日志级别（add-dicom-comm-log E5） ----------
    def set_dicom_log_level(self, level: str, operator: str | None = None) -> str:
        """校验 -> 立即生效 -> 写回配置 -> 记一行 service 日志。非法取值抛 ValueError，不改任何状态。"""
        new = validate_dicom_level(level)
        old = self.log.dicom_level
        self.log.set_dicom_level(new)
        self.config.dicom_log_level = new
        self.config.save()
        self.log.service(logging.INFO, "DICOM log level changed by %s: %s -> %s",
                         operator or DEFAULT_OPERATOR, old, new)
        return new

    # ---------- 取回（reduce-scope D4） ----------
    def instance_row(self, sop_uid: str):
        return self.store.instance_row(sop_uid)

    def load_dataset(self, row, peer_info: PeerInfo | None = None) -> Dataset:
        """读取库内文件并解析后返回，不做任何完整性比对。

        文件缺失或无法解析时记 ERROR，返回只含 SOP Class / Instance UID 的占位数据集：pynetdicom 的
        send_c_store 在发出任何字节之前因缺少 TransferSyntaxUID 抛异常 -> 计为失败子操作，
        UID 进入 Failed SOP Instance UID List（已在 pynetdicom 3.0.4 源码中核实），其余实例照常发送。
        """
        path = self.config.store_dir / row["rel_path"]
        try:
            return parse_file_bytes(path.read_bytes())
        except Exception as exc:  # noqa: BLE001
            self.log.store(logging.ERROR, "Cannot read stored file for %s (%s): %s; this"
                           " sub-operation will fail", row["sop_uid"], row["rel_path"], exc,
                           ctx=peer_info)
            placeholder = Dataset()
            placeholder.SOPClassUID = row["sop_class_uid"]
            placeholder.SOPInstanceUID = row["sop_uid"]
            return placeholder
