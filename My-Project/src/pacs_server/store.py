"""C-STORE 入库流水线（R5–R8、R12、R13、R19）。

成功语义（reduce-scope D3）：只有在 (1) 原样数据集字节 + 服务器生成的 File Meta 写入临时文件并 fsync、
(2) 读回比对哈希、(3) 原子改名、(4) 同一事务提交层级与索引（含三个哈希）都完成后，才返回 0x0000。
失败一律不留索引和文件，并写运行日志（store 类别，带关联上下文）。
"""

from __future__ import annotations

import logging
import os
import shutil
import threading
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .db import INSTANCE_ROW_SQL
from .dicomutil import (PATIENT_FIELDS, SERIES_FIELDS, STUDY_FIELDS, build_file_bytes,
                        compute_hashes, parse_file_bytes, snap_value)
from .runlog import PeerInfo
from .util import canonical_json, fsync_write, now_utc, sha256_hex

__all__ = ["ImageStore", "PeerInfo", "IngestResult", "STATUS_TEXT"]

# ---- C-STORE 状态码（与 docs/interface/dicom-conformance-statement.md 一致）----
SUCCESS = 0x0000
OUT_OF_RESOURCES = 0xA700          # 落盘失败
SOP_CLASS_MISMATCH = 0xA900        # 数据集 SOP Class 与请求不符
MISSING_ATTRIBUTE = 0xC001
UID_MISMATCH = 0xC002
HIERARCHY_CONFLICT = 0xC003
UNPARSEABLE = 0xC004
UID_CONFLICT = 0xC010
INTERNAL_FAILURE = 0xC0FF          # 数据库事务失败

STATUS_TEXT = {
    SUCCESS: "Success：已原样落盘、读回校验并提交索引（不是 Storage Commitment）",
    OUT_OF_RESOURCES: "Refused: Out of Resources（落盘失败）",
    SOP_CLASS_MISMATCH: "Data Set does not match SOP Class",
    MISSING_ATTRIBUTE: "Cannot understand：缺少必需属性",
    UID_MISMATCH: "Cannot understand：SOP Instance UID 与请求不一致",
    HIERARCHY_CONFLICT: "Cannot understand：层级归属冲突",
    UNPARSEABLE: "Cannot understand：数据集无法解析",
    UID_CONFLICT: "Cannot understand：同 UID 不同内容（冲突，已隔离）",
    INTERNAL_FAILURE: "Cannot understand：内部事务失败",
}


class HierarchyConflict(Exception):
    pass


@dataclass
class IngestResult:
    status: int
    comment: str
    outcome: str
    instance_id: int | None = None


class ImageStore:
    def __init__(self, svc):
        self.svc = svc
        self.cfg = svc.config
        self.db = svc.db
        self.log = svc.log
        self._guard = threading.Lock()
        self._locks: dict[str, list] = {}  # uid -> [lock, refcount]

    # ---------- 按 UID 串行化 ----------
    @contextmanager
    def _uid_lock(self, uid: str):
        with self._guard:
            entry = self._locks.setdefault(uid, [threading.Lock(), 0])
            entry[1] += 1
        entry[0].acquire()
        try:
            yield
        finally:
            entry[0].release()
            with self._guard:
                entry[1] -= 1
                if entry[1] == 0:
                    self._locks.pop(uid, None)

    def instance_row(self, sop_uid: str):
        return self.db.query_one(INSTANCE_ROW_SQL + " WHERE i.sop_uid=?", (sop_uid,))

    # ---------- 入口 ----------
    def ingest(self, raw: bytes, transfer_syntax: str, req_sop_class: str, req_sop_uid: str,
               peer: PeerInfo) -> IngestResult:
        with self._uid_lock(req_sop_uid):
            return self._ingest(raw, transfer_syntax, req_sop_class, req_sop_uid, peer)

    def _reject(self, status: int, comment: str, peer: PeerInfo, uid: str, outcome: str,
                detail: str = "") -> IngestResult:
        self.log.store(logging.WARNING, "Instance %s not stored (%s, status 0x%04X): %s%s", uid,
                       outcome, status, comment, f" | {detail}" if detail else "", ctx=peer)
        return IngestResult(status, comment[:64], outcome)

    def _ingest(self, raw, ts, req_class, req_uid, peer) -> IngestResult:
        file_bytes, _offset = build_file_bytes(raw, req_class, req_uid, ts, peer.ae_title)
        # 1) 解析与校验
        try:
            ds = parse_file_bytes(file_bytes)
            missing = [kw for kw in ("SOPClassUID", "SOPInstanceUID", "StudyInstanceUID",
                                     "SeriesInstanceUID") if not str(ds.get(kw, "") or "")]
            sop_uid = str(ds.get("SOPInstanceUID", "") or "")
            sop_class = str(ds.get("SOPClassUID", "") or "")
            hashes = compute_hashes(raw, ds, file_bytes)
        except Exception as exc:  # noqa: BLE001
            return self._reject(UNPARSEABLE, f"dataset not parseable: {type(exc).__name__}",
                                peer, req_uid, "unparseable", str(exc)[:200])
        if missing:
            return self._reject(MISSING_ATTRIBUTE, "missing " + ",".join(missing), peer, req_uid,
                                "missing-attribute")
        if sop_uid != req_uid:
            return self._reject(UID_MISMATCH, "SOPInstanceUID differs from request", peer,
                                req_uid, "uid-mismatch", f"dataset UID={sop_uid}")
        if sop_class != req_class:
            return self._reject(SOP_CLASS_MISMATCH, "SOPClassUID differs from request", peer,
                                req_uid, "sop-class-mismatch", f"dataset class={sop_class}")
        snap = hashes.snapshot

        # 2) 重复 / 冲突：只与库中记录的哈希比较
        existing = self.instance_row(req_uid)
        if existing is not None:
            return self._duplicate(existing, hashes, file_bytes, peer, req_uid)

        # 3) 原样落盘：tmp -> fsync -> 读回比对 -> 原子改名
        today = datetime.now()
        rel = f"{today:%Y}/{today:%m}/{today:%d}/{uuid.uuid4().hex}.dcm"
        final = self.cfg.store_dir / rel
        tmp = self.cfg.tmp_dir / (uuid.uuid4().hex + ".tmp")
        try:
            if self.cfg.fault_injection.get("fail_write"):
                raise OSError(28, "No space left on device (fault injection)")
            fsync_write(tmp, file_bytes)
            if self.cfg.read_back_verify and sha256_hex(tmp.read_bytes()) != hashes.file_sha256:
                raise OSError("read-back verification mismatch")
            final.parent.mkdir(parents=True, exist_ok=True)
            os.replace(tmp, final)
        except OSError as exc:
            tmp.unlink(missing_ok=True)
            final.unlink(missing_ok=True)
            self.log.store(logging.ERROR, "Storage write failed for %s: %s; nothing was kept",
                           req_uid, exc, ctx=peer)
            return IngestResult(OUT_OF_RESOURCES, "storage write failed", "write-failed")

        # 4) 一个事务：层级 + 实例（含哈希）。COMMIT 是唯一的提交点：提交前任何失败 -> 删除已写文件。
        try:
            if self.cfg.fault_injection.get("fail_db"):
                self.db.fail_next_commit = True
            with self.db.write() as conn:
                notes, created = self._upsert_hierarchy_and_insert(
                    conn, snap, hashes, rel, len(file_bytes), ts, peer, req_uid)
        except HierarchyConflict as exc:
            final.unlink(missing_ok=True)
            return self._reject(HIERARCHY_CONFLICT, str(exc), peer, req_uid, "hierarchy-conflict")
        except Exception as exc:  # noqa: BLE001
            final.unlink(missing_ok=True)
            self.log.store(logging.ERROR, "Database transaction failed for %s: %s; file removed",
                           req_uid, exc, ctx=peer)
            return IngestResult(INTERNAL_FAILURE, "database transaction failed", "db-failed")

        for note in notes:
            self.log.store(note[0], "%s", note[1], ctx=peer)
        self.log.store(logging.INFO, "Stored %s -> %s (%d bytes, PatientID=%r, dataset_sha256=%s)",
                       req_uid, rel, len(file_bytes), snap_value(snap, "00100020"),
                       hashes.dataset_sha256[:16], ctx=peer)
        return IngestResult(SUCCESS, "", "stored", created["instance"])

    def _upsert_hierarchy_and_insert(self, conn, snap, hashes, rel, size, ts, peer,
                                     uid) -> tuple[dict, dict]:
        notes: list[tuple[int, str]] = []
        pid = snap_value(snap, "00100020")
        issuer = snap_value(snap, "00100021")
        if not pid:
            notes.append((logging.INFO, f"Instance {uid}: PatientID 为空，归入空 ID 患者"))
        p = conn.execute("SELECT * FROM patients WHERE patient_id=? AND issuer=?",
                         (pid, issuer)).fetchone()
        new_patient = p is None
        demo = {f: snap_value(snap, t) for f, t in PATIENT_FIELDS.items()}
        if new_patient:
            patient_pk = conn.execute(
                "INSERT INTO patients(patient_id, issuer, patient_name, birth_date, sex)"
                " VALUES (?,?,?,?,?)",
                (pid, issuer, demo["patient_name"], demo["birth_date"], demo["sex"])).lastrowid
        else:
            patient_pk = p["id"]
            if any((p[f] or "") != demo[f] for f in demo):
                conn.execute("UPDATE patients SET demographics_conflict=1 WHERE id=?",
                             (patient_pk,))
                diff = {f: [p[f], demo[f]] for f in demo if (p[f] or "") != demo[f]}
                notes.append((logging.WARNING, f"Patient {pid!r}: 人口学信息不一致，已标记"
                              f" demographics_conflict（实例照常入库）: {diff}"))
        study_uid = snap_value(snap, "0020000D")
        st = conn.execute("SELECT * FROM studies WHERE study_uid=?", (study_uid,)).fetchone()
        new_study = st is None
        if new_study:
            sv = {f: snap_value(snap, t) for f, t in STUDY_FIELDS.items()}
            study_pk = conn.execute(
                "INSERT INTO studies(study_uid, patient_pk, study_date, study_time, accession,"
                " study_id, description, referring) VALUES (?,?,?,?,?,?,?,?)",
                (study_uid, patient_pk, sv["study_date"], sv["study_time"], sv["accession"],
                 sv["study_id"], sv["description"], sv["referring"])).lastrowid
        else:
            if st["patient_pk"] != patient_pk:
                raise HierarchyConflict("Study belongs to another PatientID")
            study_pk = st["id"]
        series_uid = snap_value(snap, "0020000E")
        se = conn.execute("SELECT * FROM series WHERE series_uid=?", (series_uid,)).fetchone()
        new_series = se is None
        if new_series:
            sv = {f: snap_value(snap, t) for f, t in SERIES_FIELDS.items()}
            series_pk = conn.execute(
                "INSERT INTO series(series_uid, study_pk, modality, series_number, description)"
                " VALUES (?,?,?,?,?)",
                (series_uid, study_pk, sv["modality"], sv["series_number"],
                 sv["description"])).lastrowid
        else:
            if se["study_pk"] != study_pk:
                raise HierarchyConflict("Series belongs to another Study")
            series_pk = se["id"]
        charset = snap_value(snap, "00080005")
        inst_id = conn.execute(
            "INSERT INTO instances(sop_uid, sop_class_uid, series_pk, instance_number,"
            " transfer_syntax, charset, rel_path, file_size, received_at, source_ae, source_ip,"
            " assoc_id, dataset_sha256, pixel_sha256, meta_sha256)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (uid, snap_value(snap, "00080016"), series_pk, snap_value(snap, "00200013"), ts,
             charset, rel, size, now_utc(), peer.ae_title, peer.ip, peer.assoc_id,
             hashes.dataset_sha256, hashes.pixel_sha256, hashes.meta_sha256)).lastrowid
        if new_patient:
            conn.execute("UPDATE patients SET origin_instance_id=? WHERE id=?", (inst_id, patient_pk))
        if new_study:
            conn.execute("UPDATE studies SET origin_instance_id=? WHERE id=?", (inst_id, study_pk))
        if new_series:
            conn.execute("UPDATE series SET origin_instance_id=? WHERE id=?", (inst_id, series_pk))
        created = {"instance": inst_id, "patient": patient_pk if new_patient else None,
                   "study": study_pk if new_study else None,
                   "series": series_pk if new_series else None}
        return notes, created

    # ---------- 重复 / 冲突（R7） ----------
    def _duplicate(self, row, hashes, file_bytes, peer, uid) -> IngestResult:
        if hashes.dataset_sha256 == row["dataset_sha256"]:
            self.log.store(logging.INFO, "Duplicate of stored instance %s (identical bytes);"
                           " kept the stored copy", uid, ctx=peer)
            return IngestResult(SUCCESS, "", "duplicate-identical", row["id"])
        if hashes.pixel_sha256 == row["pixel_sha256"] and hashes.meta_sha256 == row["meta_sha256"]:
            self.log.store(logging.INFO, "Duplicate of stored instance %s (equivalent content,"
                           " different encoding: incoming TS differs or re-encoded); kept the stored"
                           " copy", uid, ctx=peer)
            return IngestResult(SUCCESS, "", "duplicate-equivalent", row["id"])
        pixel_changed = hashes.pixel_sha256 != row["pixel_sha256"]
        meta_changed = hashes.meta_sha256 != row["meta_sha256"]
        qid = self.quarantine(file_bytes, "UID_CONFLICT", uid, peer, hashes.dataset_sha256,
                              {"pixel_changed": pixel_changed, "meta_changed": meta_changed,
                               "stored_dataset_sha256": row["dataset_sha256"]})
        return self._reject(UID_CONFLICT, "SOP Instance UID exists with different content",
                            peer, uid, "uid-conflict",
                            f"pixel_changed={pixel_changed} meta_changed={meta_changed}"
                            f" stored_dataset_sha256={row['dataset_sha256'][:16]}"
                            f" incoming={hashes.dataset_sha256[:16]}; quarantined as #{qid},"
                            " stored copy unchanged")

    def quarantine(self, file_bytes: bytes, reason: str, uid: str, peer: PeerInfo | None,
                   ds_sha: str, details: dict) -> int:
        name = f"{reason.lower()}-{uuid.uuid4().hex}.dcm"
        path = self.cfg.quarantine_dir / name
        fsync_write(path, file_bytes)
        with self.db.write() as conn:
            qid = conn.execute(
                "INSERT INTO quarantine(created_at, reason, sop_uid, rel_path, source_ae,"
                " source_ip, dataset_sha256, details_json) VALUES (?,?,?,?,?,?,?,?)",
                (now_utc(), reason, uid, name, peer.ae_title if peer else "",
                 peer.ip if peer else "", ds_sha, canonical_json(details))).lastrowid
        return qid

    # ---------- 启动对账（R19） ----------
    def reconcile(self) -> dict:
        """孤儿文件移入隔离区并记 WARNING；索引存在但文件缺失记 WARNING。不删除任何文件。"""
        cfg = self.cfg
        removed_tmp = 0
        for t in cfg.tmp_dir.glob("*.tmp"):
            t.unlink(missing_ok=True)
            removed_tmp += 1
        on_disk = {p.relative_to(cfg.store_dir).as_posix()
                   for p in cfg.store_dir.rglob("*") if p.is_file()}
        rows = self.db.query("SELECT sop_uid, rel_path FROM instances")
        indexed = {r["rel_path"]: r["sop_uid"] for r in rows}
        orphans = sorted(on_disk - set(indexed))
        missing = sorted(set(indexed) - on_disk)
        for rel in orphans:
            src = cfg.store_dir / rel
            dst_name = f"orphan-{uuid.uuid4().hex}-{Path(rel).name}"
            shutil.move(str(src), str(cfg.quarantine_dir / dst_name))
            with self.db.write() as conn:
                qid = conn.execute(
                    "INSERT INTO quarantine(created_at, reason, rel_path, details_json)"
                    " VALUES (?,?,?,?)",
                    (now_utc(), "ORPHAN_FILE", dst_name,
                     canonical_json({"original_rel_path": rel}))).lastrowid
            self.log.store(logging.WARNING, "Reconcile: orphan file %s has no index entry;"
                           " moved to quarantine as %s (#%d)", rel, dst_name, qid)
        for rel in missing:
            self.log.store(logging.WARNING, "Reconcile: file missing for indexed instance %s"
                           " (expected %s); retrieval of it will fail until restored",
                           indexed[rel], rel)
        if removed_tmp:
            self.log.store(logging.INFO, "Reconcile: removed %d leftover temporary file(s)",
                           removed_tmp)
        summary = {"orphans": orphans, "missing": [indexed[r] for r in missing],
                   "tmp_removed": removed_tmp}
        self.log.store(logging.INFO, "Reconcile finished: %d instance(s) indexed, %d orphan(s),"
                       " %d missing file(s)", len(indexed), len(orphans), len(missing))
        return summary
