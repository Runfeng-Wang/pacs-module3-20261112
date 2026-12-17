"""DICOM 网络层（B 作为 SCP）：准入、表示上下文授权、ECHO/STORE/FIND/MOVE/GET 处理器、通信日志。

准入实现：用 PacsRequestHandler 把每个新关联的 ACSE 换成 PacsACSE。
PacsACSE 在 pynetdicom 原有协商之前做白名单判定，不通过时发送真实的 A-ASSOCIATE-RJ；
通过后按角色裁剪 supported_contexts，再交给父类协商（父类负责关联上限检查 RJ 2,3,2）。
依赖 pynetdicom 3.0.4 内部方法 ACSE._negotiate_as_acceptor，版本已锁定。

通信日志（add-dicom-comm-log）：
- 关联层：PacsACSE（请求、白名单拒绝）+ EVT_ACCEPTED / EVT_REJECTED / EVT_RELEASED / EVT_ABORTED；
- DIMSE 层：EVT_DIMSE_RECV（收到的请求）+ EVT_DIMSE_SENT（发出的响应），按 MessageID 跟踪耗时；
  处理器只往操作状态里补充匹配数、目的地、失败原因等业务信息；
- C-MOVE 出站关联：首次 yield 的 kwargs 里带 evt_handlers，记录出站关联与子操作。
"""

from __future__ import annotations

import itertools
import logging
import threading
import time
from dataclasses import dataclass, field

from pydicom.dataset import Dataset
from pydicom.uid import (ExplicitVRBigEndian, ExplicitVRLittleEndian, ImplicitVRLittleEndian,
                         JPEG2000, JPEG2000Lossless, JPEGBaseline8Bit, JPEGLosslessSV1,
                         JPEGLSLossless, RLELossless)
from pynetdicom import AE, StoragePresentationContexts, build_context, evt
from pynetdicom.acse import ACSE
from pynetdicom.sop_class import (PatientRootQueryRetrieveInformationModelFind,
                                  PatientRootQueryRetrieveInformationModelGet,
                                  PatientRootQueryRetrieveInformationModelMove,
                                  StudyRootQueryRetrieveInformationModelFind,
                                  StudyRootQueryRetrieveInformationModelGet,
                                  StudyRootQueryRetrieveInformationModelMove, Verification)
from pynetdicom.transport import RequestHandler, ThreadedAssociationServer

from .commlog import (CONTEXT_RESULT, fmt_elapsed, fmt_reject, fmt_status, status_level,
                      ts_name, uid_name)
from .dicomutil import IMPLEMENTATION_CLASS_UID, IMPLEMENTATION_VERSION_NAME
from .query import QueryError
from .runlog import TRACE, PeerInfo

# 接受方按此顺序选择传输语法（pynetdicom 以接受方顺序为准）；一律原样保存、不转码
STORAGE_TRANSFER_SYNTAXES = [
    ExplicitVRLittleEndian, ImplicitVRLittleEndian, JPEGLosslessSV1, JPEGLSLossless,
    JPEG2000Lossless, RLELossless, JPEGBaseline8Bit, JPEG2000, ExplicitVRBigEndian,
]
QR_TRANSFER_SYNTAXES = [ExplicitVRLittleEndian, ImplicitVRLittleEndian]

FIND_MODELS = {str(PatientRootQueryRetrieveInformationModelFind): "P",
               str(StudyRootQueryRetrieveInformationModelFind): "S"}
MOVE_MODELS = {str(PatientRootQueryRetrieveInformationModelMove): "P",
               str(StudyRootQueryRetrieveInformationModelMove): "S"}
GET_MODELS = {str(PatientRootQueryRetrieveInformationModelGet): "P",
              str(StudyRootQueryRetrieveInformationModelGet): "S"}
STORAGE_UIDS = {str(cx.abstract_syntax) for cx in StoragePresentationContexts}

STATUS_NOT_AUTHORIZED = 0x0124   # PS3.7 Annex C 通用失败码 Refused: Not Authorized（纵深防御）
STATUS_PENDING = 0xFF00
STATUS_CANCEL = 0xFE00
PENDING = (0xFF00, 0xFF01)
MAX_UIDS_IN_LOG = 10


def allowed_abstract_syntaxes(peer) -> set[str]:
    allowed = {str(Verification)}
    if peer.has("STORE") or peer.has("RETRIEVE"):
        # RETRIEVE 需要存储上下文供 C-GET 子操作使用（对端以 SCP 角色接收）
        allowed |= STORAGE_UIDS
    if peer.has("QUERY"):
        allowed |= set(FIND_MODELS)
    if peer.has("RETRIEVE"):
        allowed |= set(MOVE_MODELS) | set(GET_MODELS)
    return allowed


def _dimse_name(msg) -> str:
    """C_STORE_RQ -> C-STORE-RQ"""
    return type(msg).__name__.replace("_", "-")


def _service(msg) -> str:
    """C_STORE_RQ -> C-STORE"""
    return "-".join(type(msg).__name__.split("_")[:2])


def _context(assoc, context_id):
    return next((c for c in assoc.accepted_contexts if c.context_id == context_id), None)


def _decode(msg, assoc) -> Dataset | None:
    """解码消息携带的数据集（查询键、待定响应、失败 UID 列表）；失败返回 None。"""
    ds = getattr(msg, "data_set", None)
    if ds is None:
        return None
    try:
        from pynetdicom.dsutils import decode
        cx = _context(assoc, msg.context_id)
        tsu = cx.transfer_syntax[0] if cx else ImplicitVRLittleEndian
        return decode(ds, tsu.is_implicit_VR, tsu.is_little_endian)
    except Exception:  # noqa: BLE001
        return None


def _query_keys(ident: Dataset | None) -> str:
    if ident is None:
        return "identifier=<undecodable>"
    level = str(ident.get("QueryRetrieveLevel", "") or "")
    match, ret = [], []
    for e in ident:
        kw = e.keyword
        if not kw or kw in ("QueryRetrieveLevel", "SpecificCharacterSet"):
            continue
        val = "" if e.value is None else ("<sequence>" if e.VR == "SQ" else str(e.value))
        if val == "":
            ret.append(kw)
        else:
            match.append(f"{kw}={val[:80]}")
    return (f"level={level or '<missing>'} | keys: {', '.join(match) or '(none)'}"
            f" | return keys: {', '.join(ret) or '(none)'}")


def _uid_list(uids) -> str:
    uids = list(uids)
    more = f" … (+{len(uids) - MAX_UIDS_IN_LOG} more)" if len(uids) > MAX_UIDS_IN_LOG else ""
    return "[" + ", ".join(uids[:MAX_UIDS_IN_LOG]) + more + "]"


@dataclass
class OpState:
    """一个 DIMSE 操作（按 MessageID）从收到请求到发出最终响应的跟踪信息。"""
    service: str
    msg_id: int
    start: float = field(default_factory=time.perf_counter)
    detail: dict = field(default_factory=dict)
    pending: int = 0


class PacsACSE(ACSE):
    def send_reject(self, result, source, diagnostic):  # noqa: D401
        # 记下实际发出的 RJ 三元组，EVT_REJECTED 里据此写日志（含 pynetdicom 自己的 2,3,2）
        self.assoc._pacs_reject = (int(result), int(source), int(diagnostic))
        super().send_reject(result, source, diagnostic)

    def _negotiate_as_acceptor(self) -> None:  # noqa: D401
        server: "DicomServer" = self.assoc._pacs_server
        rq = self.requestor.primitive
        calling = str(rq.calling_ae_title or "").strip()
        called = str(rq.called_ae_title or "").strip()
        info = PeerInfo(calling, self.assoc.requestor.address, self.assoc._pacs_seq,
                        self.assoc.requestor.port)
        self.assoc._pacs_info = info
        self.assoc._pacs_called = called
        server.log_request(self.assoc, rq, info, called)
        decision = server.whitelist_admit(self.assoc, calling, called, info.ip)
        if not decision.accepted:
            self.requestor.ae_title = calling
            self.assoc._pacs_rejected = True
            self.send_reject(0x01, 0x01, decision.reason)
            server.log.dicom(logging.WARNING, "Association rejected: %s (%s:%s) -> %s | %s | %s: %s",
                             calling or "?", info.ip, info.port, called or "?",
                             fmt_reject(1, 1, decision.reason), decision.code, decision.message,
                             ctx=info)
            evt.trigger(self.assoc, evt.EVT_REJECTED, {})
            self.assoc.kill()
            return
        allowed = allowed_abstract_syntaxes(decision.peer)
        proposed = {str(cx.abstract_syntax) for cx in rq.presentation_context_definition_list}
        denied = sorted((proposed & server.supported_uids) - allowed)
        self.acceptor.supported_contexts = [cx for cx in self.acceptor.supported_contexts
                                            if str(cx.abstract_syntax) in allowed]
        self.assoc._pacs_role_denied = set(denied)
        if denied:
            server.log.dicom(logging.WARNING,
                             "Presentation context(s) denied by role (peer roles: %s): %s",
                             ",".join(decision.peer.roles), "; ".join(uid_name(u) for u in denied),
                             ctx=info)
        super()._negotiate_as_acceptor()


class PacsRequestHandler(RequestHandler):
    def _create_association(self):
        assoc = super()._create_association()
        srv: DicomServer = self.server._pacs_server
        assoc.acse = PacsACSE(assoc)
        assoc._pacs_server = srv
        assoc._pacs_rejected = False
        assoc._pacs_reject = None
        assoc._pacs_peer = None
        assoc._pacs_seq = srv.next_assoc_id()
        assoc._pacs_info = None
        assoc._pacs_called = ""
        assoc._pacs_role_denied = set()
        assoc._pacs_t0 = time.perf_counter()
        assoc._pacs_ops = {}
        assoc._pacs_nops = 0
        return assoc


class DicomServer:
    def __init__(self, svc):
        self.svc = svc
        self.log = svc.log
        cfg = svc.config
        ae = AE(ae_title=cfg.ae_title)
        ae.maximum_associations = cfg.max_associations
        ae.acse_timeout = cfg.acse_timeout
        ae.dimse_timeout = cfg.dimse_timeout
        ae.network_timeout = cfg.network_timeout
        ae.maximum_pdu_size = cfg.max_pdu
        ae.implementation_class_uid = IMPLEMENTATION_CLASS_UID
        ae.implementation_version_name = IMPLEMENTATION_VERSION_NAME
        ae.require_called_aet = False   # 被叫 AE 由 PacsACSE 自己检查并返回 RJ(1,1,7)
        ae.add_supported_context(Verification, QR_TRANSFER_SYNTAXES)
        for cx in StoragePresentationContexts:
            ae.add_supported_context(cx.abstract_syntax, STORAGE_TRANSFER_SYNTAXES,
                                     scu_role=True, scp_role=True)
        for uid in list(FIND_MODELS) + list(MOVE_MODELS) + list(GET_MODELS):
            ae.add_supported_context(uid, QR_TRANSFER_SYNTAXES)
        self.supported_uids = {str(cx.abstract_syntax) for cx in ae.supported_contexts}
        self.ae = ae
        self.server = None
        self._thread = None
        self._seq = itertools.count(1)
        self._seq_lock = threading.Lock()

    def next_assoc_id(self) -> str:
        with self._seq_lock:
            return str(next(self._seq))

    # ---------- 启停 ----------
    def start(self) -> None:
        cfg = self.svc.config
        handlers = [
            (evt.EVT_C_ECHO, self.handle_echo), (evt.EVT_C_STORE, self.handle_store),
            (evt.EVT_C_FIND, self.handle_find), (evt.EVT_C_MOVE, self.handle_move),
            (evt.EVT_C_GET, self.handle_get), (evt.EVT_ACCEPTED, self.on_accepted),
            (evt.EVT_RELEASED, self.on_released), (evt.EVT_ABORTED, self.on_aborted),
            (evt.EVT_REJECTED, self.on_rejected), (evt.EVT_DIMSE_RECV, self.on_dimse_recv),
            (evt.EVT_DIMSE_SENT, self.on_dimse_sent),
        ]
        server = self.ae.make_server((cfg.host, cfg.port), evt_handlers=handlers,
                                     server_class=ThreadedAssociationServer,
                                     request_handler=PacsRequestHandler)
        server._pacs_server = self
        self.server = server
        self._thread = threading.Thread(target=server.serve_forever, name="PacsAcceptor",
                                        daemon=True)
        self._thread.start()
        self.ae._servers.append(server)
        self.log.dicom(logging.INFO, "DICOM server %s listening on %s:%s (max associations %s,"
                       " max PDU %s, dicom log level %s)", cfg.ae_title, cfg.host, cfg.port,
                       cfg.max_associations, cfg.max_pdu, self.log.dicom_level)

    def stop(self) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server = None
            self.log.dicom(logging.INFO, "DICOM server %s stopped listening",
                           self.svc.config.ae_title)
        self.ae.shutdown()

    def active_associations(self) -> int:
        return len([a for a in self.ae.active_associations if a.is_acceptor])

    # ---------- 关联：请求与准入 ----------
    def log_request(self, assoc, rq, info: PeerInfo, called: str) -> None:
        if not self.log.trace_enabled():
            return
        try:
            req = assoc.requestor
            cxs = list(rq.presentation_context_definition_list)
            self.log.trace("A-ASSOCIATE-RQ received: %s (%s:%s) -> %s | %d presentation"
                           " context(s) proposed | peer max PDU %s | peer implementation %s %s",
                           info.ae_title or "?", info.ip, info.port, called or "?", len(cxs),
                           getattr(req, "maximum_length", "?"),
                           getattr(req, "implementation_class_uid", "?"),
                           getattr(req, "implementation_version_name", "") or "", ctx=info)
            for cx in cxs:
                self.log.trace("Proposed context #%s: %s | TS: %s", cx.context_id,
                               uid_name(cx.abstract_syntax),
                               ", ".join(ts_name(t) for t in cx.transfer_syntax), ctx=info)
        except Exception:  # noqa: BLE001  日志绝不能影响协商
            self.log.dicom(logging.ERROR, "comm-log failure while logging A-ASSOCIATE-RQ", ctx=info)

    def whitelist_admit(self, assoc, calling, called, ip):
        d = self.svc.whitelist.admit(calling, called, ip, self.svc.config.ae_title)
        if d.accepted:
            assoc._pacs_peer = d.peer
        return d

    def _info(self, assoc) -> PeerInfo:
        info = getattr(assoc, "_pacs_info", None)
        if info is not None:
            return info
        try:
            ip, port = assoc.requestor.address, assoc.requestor.port
        except Exception:  # noqa: BLE001
            ip, port = "?", 0
        return PeerInfo(str(assoc.requestor.ae_title or "").strip(), ip,
                        getattr(assoc, "_pacs_seq", ""), port)

    # ---------- 关联事件 ----------
    def on_accepted(self, event):
        try:
            self._on_accepted(event)
        except Exception:  # noqa: BLE001  日志绝不能影响协议处理
            self.log.dicom(logging.ERROR, "comm-log failure in on_accepted", ctx=self._info(event.assoc))

    def _on_accepted(self, event):
        assoc = event.assoc
        info = self._info(assoc)
        proposed = {cx.context_id: cx for cx in
                    assoc.requestor.primitive.presentation_context_definition_list} \
            if assoc.requestor.primitive is not None else {}
        acc, rej = assoc.accepted_contexts, assoc.rejected_contexts
        self.log.dicom(logging.INFO, "Association accepted: %s (%s:%s) -> %s | contexts accepted"
                       " %d/%d | peer max PDU %s", info.ae_title, info.ip, info.port,
                       assoc._pacs_called or self.svc.config.ae_title, len(acc), len(acc) + len(rej),
                       assoc.requestor.maximum_length, ctx=info)
        for cx in acc:
            roles = "+".join(r for r, on in (("SCU", cx.as_scu), ("SCP", cx.as_scp)) if on)
            self.log.dicom(logging.INFO, "Accepted context #%s: %s | TS=%s | %s role: %s",
                           cx.context_id, uid_name(cx.abstract_syntax),
                           ts_name(cx.transfer_syntax[0]), self.svc.config.ae_title,
                           roles or "-", ctx=info)
        role_denied = getattr(assoc, "_pacs_role_denied", set())
        for cx in rej:
            p = proposed.get(cx.context_id)
            abstract = cx.abstract_syntax or (p.abstract_syntax if p else "?")
            tss = ", ".join(ts_name(t) for t in (p.transfer_syntax if p else []))
            why = CONTEXT_RESULT.get(int(cx.result or 0), str(cx.result))
            if str(abstract) in role_denied:
                why += "; not allowed for the peer's whitelist roles"
            self.log.dicom(logging.INFO, "Rejected context #%s: %s | reason: %s (%s) | proposed"
                           " TS: %s", cx.context_id, uid_name(abstract), why, cx.result,
                           tss or "-", ctx=info)
        if not acc:
            self.log.dicom(logging.WARNING, "No presentation context accepted for %s; the peer"
                           " cannot send any request on this association", info.ae_title, ctx=info)

    def _ops_summary(self, assoc) -> str:
        dur = time.perf_counter() - getattr(assoc, "_pacs_t0", time.perf_counter())
        unfinished = len(getattr(assoc, "_pacs_ops", {}))
        s = f"duration {dur:.3f} s | {getattr(assoc, '_pacs_nops', 0)} operation(s)"
        return s + (f" | {unfinished} unfinished" if unfinished else "")

    def on_released(self, event):
        try:
            self._on_released(event)
        except Exception:  # noqa: BLE001  日志绝不能影响协议处理
            self.log.dicom(logging.ERROR, "comm-log failure in on_released", ctx=self._info(event.assoc))

    def _on_released(self, event):
        info = self._info(event.assoc)
        self.log.dicom(logging.INFO, "Association released: %s | %s", info.ae_title,
                       self._ops_summary(event.assoc), ctx=info)

    def on_aborted(self, event):
        try:
            self._on_aborted(event)
        except Exception:  # noqa: BLE001  日志绝不能影响协议处理
            self.log.dicom(logging.ERROR, "comm-log failure in on_aborted", ctx=self._info(event.assoc))

    def _on_aborted(self, event):
        # 课程原文：设备断连重连不算事故 -> 只记 INFO；未完成的实例不入库
        info = self._info(event.assoc)
        self.log.dicom(logging.INFO, "Association aborted: %s (A-ABORT or connection lost) | %s"
                       " | unfinished instances are discarded", info.ae_title,
                       self._ops_summary(event.assoc), ctx=info)

    def on_rejected(self, event):
        try:
            self._on_rejected(event)
        except Exception:  # noqa: BLE001  日志绝不能影响协议处理
            self.log.dicom(logging.ERROR, "comm-log failure in on_rejected", ctx=self._info(event.assoc))

    def _on_rejected(self, event):
        assoc = event.assoc
        if getattr(assoc, "_pacs_rejected", False):
            return  # 白名单 / 被叫 AE 拒绝已在 PacsACSE 中记录
        info = self._info(assoc)
        rj = getattr(assoc, "_pacs_reject", None) or (2, 3, 2)
        note = (f" | active associations reached max_associations="
                f"{self.svc.config.max_associations}") if rj == (2, 3, 2) else ""
        self.log.dicom(logging.WARNING, "Association rejected: %s (%s:%s) -> %s | %s%s",
                       info.ae_title or "?", info.ip, info.port,
                       getattr(assoc, "_pacs_called", "") or self.svc.config.ae_title,
                       fmt_reject(*rj), note, ctx=info)

    # ---------- DIMSE 收发 ----------
    def on_dimse_recv(self, event):
        try:
            self._dimse_recv(event)
        except Exception:  # noqa: BLE001  日志绝不能影响协议处理
            self.log.dicom(logging.ERROR, "comm-log failure on DIMSE receive", ctx=self._info(event.assoc))

    def _dimse_recv(self, event):
        assoc, msg = event.assoc, event.message
        info = self._info(assoc)
        name, service = _dimse_name(msg), _service(msg)
        cs = msg.command_set
        cx = _context(assoc, msg.context_id)
        ts = ts_name(cx.transfer_syntax[0]) if cx else "?"
        if name == "C-STORE-RSP":     # C-GET 子操作的响应（对端作为存储 SCP）
            st = int(cs.Status)
            self.log.trace("Received C-STORE-RSP (sub-operation): MsgID=%s | SOP Instance UID=%s"
                           " | %s", cs.MessageIDBeingRespondedTo,
                           cs.get("AffectedSOPInstanceUID", ""), fmt_status("C-STORE", st), ctx=info)
            return
        if name == "C-CANCEL-RQ":
            self.log.dicom(logging.INFO, "Received C-CANCEL-RQ for MsgID=%s",
                           cs.MessageIDBeingRespondedTo, ctx=info)
            return
        if not name.endswith("-RQ"):
            self.log.trace("Received %s (MsgID=%s)", name,
                           cs.get("MessageIDBeingRespondedTo", ""), ctx=info)
            return
        msg_id = int(cs.MessageID)
        assoc._pacs_ops[msg_id] = OpState(service, msg_id)
        assoc._pacs_nops += 1
        sop_class = uid_name(cs.get("AffectedSOPClassUID", ""))
        if service == "C-ECHO":
            self.log.dicom(logging.INFO, "Received C-ECHO-RQ: MsgID=%s | TS=%s", msg_id, ts,
                           ctx=info)
        elif service == "C-STORE":
            size = ""
            try:
                size = f" | data set {len(msg.data_set.getvalue())} bytes"
            except Exception:  # noqa: BLE001
                pass
            self.log.dicom(logging.INFO, "Received C-STORE-RQ: MsgID=%s | SOP Class=%s | SOP"
                           " Instance UID=%s | Transfer Syntax=%s%s", msg_id, sop_class,
                           cs.get("AffectedSOPInstanceUID", ""), ts, size, ctx=info)
        else:
            ident = _decode(msg, assoc)
            dest = f" | destination={cs.get('MoveDestination', '')}".rstrip() \
                if service == "C-MOVE" else ""
            self.log.dicom(logging.INFO, "Received %s: MsgID=%s | model=%s | TS=%s%s | %s", name,
                           msg_id, sop_class, ts, dest, _query_keys(ident), ctx=info)

    def on_dimse_sent(self, event):
        try:
            self._dimse_sent(event)
        except Exception:  # noqa: BLE001
            self.log.dicom(logging.ERROR, "comm-log failure on DIMSE send", ctx=self._info(event.assoc))

    def _dimse_sent(self, event):
        assoc, msg = event.assoc, event.message
        info = self._info(assoc)
        name, service = _dimse_name(msg), _service(msg)
        cs = msg.command_set
        if name == "C-STORE-RQ":      # C-GET 子操作（服务器作为存储 SCU）
            cx = _context(assoc, msg.context_id)
            self.log.trace("Sent C-STORE-RQ (sub-operation): MsgID=%s | SOP Class=%s | SOP Instance"
                           " UID=%s | TS=%s", cs.MessageID, uid_name(cs.AffectedSOPClassUID),
                           cs.AffectedSOPInstanceUID,
                           ts_name(cx.transfer_syntax[0]) if cx else "?", ctx=info)
            return
        if not name.endswith("-RSP"):
            return
        status = int(cs.Status)
        msg_id = int(cs.MessageIDBeingRespondedTo)
        op = assoc._pacs_ops.get(msg_id)
        if status in PENDING:
            if op is not None:
                op.pending += 1
            if self.log.trace_enabled():
                self.log.trace("Sent %s (Pending #%s): MsgID=%s | %s | %s", name,
                               op.pending if op else "?", msg_id, fmt_status(service, status),
                               self._pending_detail(msg, assoc, service), ctx=info)
            return
        op = assoc._pacs_ops.pop(msg_id, None) or OpState(service, msg_id)
        parts = [f"MsgID={msg_id}", fmt_status(service, status),
                 fmt_elapsed(time.perf_counter() - op.start)]
        d = op.detail
        if service == "C-FIND" and "matches" in d and status in (0x0000, STATUS_CANCEL):
            parts.append(f"matches={d['matches']}")
            if status == STATUS_CANCEL:
                parts.append(f"sent before cancel={d.get('sent', 0)}")
        if service in ("C-MOVE", "C-GET"):
            if d.get("destination"):
                parts.append(f"destination={d['destination']}")
            parts.append(" ".join(
                f"{k}={int(cs.get(f'NumberOf{k.capitalize()}Suboperations', 0) or 0)}"
                for k in ("completed", "failed", "warning", "remaining")))
            failed = self._failed_uids(msg, assoc)
            if failed:
                parts.append(f"failed SOP Instance UIDs={_uid_list(failed)}")
            if service == "C-MOVE" and status == 0xA801 and d.get("destination") \
                    and d.get("outbound") != "accepted":
                parts.append("outbound association to the destination could not be established")
        comment = cs.get("ErrorComment", None)
        if comment:
            parts.append(f'ErrorComment="{comment}"')
        if d.get("error"):
            parts.append(f"reason: {d['error']}")
        self.log.dicom(status_level(service, status), "Sent %s: %s", name, " | ".join(parts),
                       ctx=info)

    def _pending_detail(self, msg, assoc, service) -> str:
        cs = msg.command_set
        if service in ("C-MOVE", "C-GET"):
            return " ".join(f"{k}={int(cs.get(f'NumberOf{k.capitalize()}Suboperations', 0) or 0)}"
                            for k in ("remaining", "completed", "failed", "warning"))
        ident = _decode(msg, assoc)
        if ident is None:
            return "identifier=<undecodable>"
        keys = [f"{kw}={ident.get(kw)}" for kw in ("QueryRetrieveLevel", "PatientID",
                                                   "StudyInstanceUID", "SeriesInstanceUID",
                                                   "SOPInstanceUID") if kw in ident]
        return ", ".join(keys)

    def _failed_uids(self, msg, assoc) -> list[str]:
        ident = _decode(msg, assoc)
        if ident is None:
            return ["<undecodable>"] if getattr(msg, "data_set", None) is not None else []
        val = ident.get("FailedSOPInstanceUIDList", None)
        if val is None:
            return []
        if isinstance(val, str):
            return [val] if val else []
        return [str(u) for u in val]

    # ---------- 处理器 ----------
    def _peer(self, event):
        return getattr(event.assoc, "_pacs_peer", None)

    def _op(self, event) -> OpState:
        ops = event.assoc._pacs_ops
        mid = int(event.request.MessageID)
        if mid not in ops:   # 理论上 EVT_DIMSE_RECV 已建好；兜底
            ops[mid] = OpState("C-?", mid)
        return ops[mid]

    @staticmethod
    def _status(code: int, comment: str) -> Dataset:
        st = Dataset()
        st.Status = code
        if comment:
            st.ErrorComment = comment[:64]
        return st

    def handle_echo(self, event):
        return 0x0000

    def handle_store(self, event):
        peer = self._peer(event)
        info = self._info(event.assoc)
        req = event.request
        op = self._op(event)
        if peer is None or not peer.has("STORE"):
            op.detail["error"] = "peer has no STORE role"
            return self._status(STATUS_NOT_AUTHORIZED, "peer has no STORE role")
        raw = event.encoded_dataset(include_meta=False)
        ts = str(event.context.transfer_syntax)
        try:
            res = self.svc.store.ingest(raw, ts, str(req.AffectedSOPClassUID),
                                        str(req.AffectedSOPInstanceUID), info)
        except Exception:  # noqa: BLE001  安全网：入库流水线已保证提交前失败不留数据
            self.log.store(logging.ERROR, "Unexpected ingest failure for %s",
                           req.AffectedSOPInstanceUID, ctx=info, exc_info=True)
            from .store import INTERNAL_FAILURE
            op.detail["error"] = "unexpected internal failure (see store log)"
            return self._status(INTERNAL_FAILURE, "internal processing failure")
        if res.status != 0:
            op.detail["error"] = res.outcome
        return self._status(res.status, res.comment)

    def _delay(self):
        d = self.svc.config.test_pending_delay_s
        if d:
            time.sleep(d)

    def handle_find(self, event):
        peer = self._peer(event)
        op = self._op(event)
        model = FIND_MODELS.get(str(event.request.AffectedSOPClassUID), "S")
        if peer is None or not peer.has("QUERY"):
            op.detail["error"] = "peer has no QUERY role"
            yield self._status(STATUS_NOT_AUTHORIZED, "peer has no QUERY role"), None
            return
        try:
            matches = list(self.svc.query.find(model, event.identifier))
        except QueryError as exc:
            op.detail["error"] = exc.message
            yield self._status(exc.status, exc.comment), None
            return
        op.detail["matches"] = len(matches)
        sent = 0
        for ds in matches:
            if event.is_cancelled:
                op.detail["sent"] = sent
                yield STATUS_CANCEL, None
                return
            yield STATUS_PENDING, ds
            sent += 1
            self._delay()

    def _retrieve_rows(self, model, identifier, op):
        try:
            return self.svc.query.resolve_retrieve(model, identifier), None
        except QueryError as exc:
            op.detail["error"] = exc.message
            return None, exc

    def _contexts_for(self, rows):
        out, seen = [], set()
        for r in rows:
            uid = r["sop_class_uid"]
            if uid in seen:
                continue
            seen.add(uid)
            tss = []
            for t in (r["transfer_syntax"], str(ExplicitVRLittleEndian), str(ImplicitVRLittleEndian)):
                if t not in tss:
                    tss.append(t)
            out.append(build_context(uid, tss))
        return out[:128]

    def _outbound_handlers(self, inbound: PeerInfo, op: OpState, dest):
        """C-MOVE 出站关联的通信日志（E2）。"""
        log = self.log
        label = PeerInfo(dest.ae_title, dest.host, f"{inbound.assoc_id}>out", dest.port)
        t0 = time.perf_counter()

        def accepted(event):
            op.detail["outbound"] = "accepted"
            a = event.assoc
            acc, rej = a.accepted_contexts, a.rejected_contexts
            log.dicom(logging.INFO, "Outbound association accepted: %s -> %s (%s:%s) for C-MOVE"
                      " MsgID=%s of #%s | contexts accepted %d/%d", self.svc.config.ae_title,
                      dest.ae_title, dest.host, dest.port, op.msg_id, inbound.assoc_id, len(acc),
                      len(acc) + len(rej), ctx=label)
            for cx in acc:
                log.dicom(logging.INFO, "Accepted context #%s: %s | TS=%s", cx.context_id,
                          uid_name(cx.abstract_syntax), ts_name(cx.transfer_syntax[0]), ctx=label)
            for cx in rej:
                log.dicom(logging.INFO, "Rejected context #%s: %s | reason: %s (%s)",
                          cx.context_id, uid_name(cx.abstract_syntax),
                          CONTEXT_RESULT.get(int(cx.result or 0), str(cx.result)), cx.result,
                          ctx=label)

        def rejected(event):
            op.detail["outbound"] = "rejected"
            prim = getattr(event.assoc.acceptor, "primitive", None)
            rj = ""
            try:
                rj = " | " + fmt_reject(int(prim.result), int(prim.result_source),
                                        int(prim.diagnostic))
            except Exception:  # noqa: BLE001
                pass
            log.dicom(logging.WARNING, "Outbound association rejected by %s (%s:%s)%s",
                      dest.ae_title, dest.host, dest.port, rj, ctx=label)

        def released(event):
            log.dicom(logging.INFO, "Outbound association released: %s | duration %.3f s",
                      dest.ae_title, time.perf_counter() - t0, ctx=label)

        def aborted(event):
            log.dicom(logging.WARNING, "Outbound association aborted: %s", dest.ae_title,
                      ctx=label)

        def sent(event):
            m = event.message
            if _dimse_name(m) == "C-STORE-RQ" and log.trace_enabled():
                cx = _context(event.assoc, m.context_id)
                log.trace("Sent C-STORE-RQ (sub-operation): MsgID=%s | SOP Class=%s | SOP Instance"
                          " UID=%s | TS=%s", m.command_set.MessageID,
                          uid_name(m.command_set.AffectedSOPClassUID),
                          m.command_set.AffectedSOPInstanceUID,
                          ts_name(cx.transfer_syntax[0]) if cx else "?", ctx=label)

        def recv(event):
            m = event.message
            if _dimse_name(m) == "C-STORE-RSP" and log.trace_enabled():
                cs = m.command_set
                log.trace("Received C-STORE-RSP (sub-operation): MsgID=%s | SOP Instance UID=%s"
                          " | %s", cs.MessageIDBeingRespondedTo,
                          cs.get("AffectedSOPInstanceUID", ""),
                          fmt_status("C-STORE", int(cs.Status)), ctx=label)

        return [(evt.EVT_ACCEPTED, accepted), (evt.EVT_REJECTED, rejected),
                (evt.EVT_RELEASED, released), (evt.EVT_ABORTED, aborted),
                (evt.EVT_DIMSE_SENT, sent), (evt.EVT_DIMSE_RECV, recv)]

    def handle_move(self, event):
        svc = self.svc
        peer = self._peer(event)
        info = self._info(event.assoc)
        op = self._op(event)
        model = MOVE_MODELS.get(str(event.request.AffectedSOPClassUID), "S")
        dest_ae = str(event.move_destination or "").strip()
        if peer is None or not peer.has("RETRIEVE"):
            op.detail["error"] = "peer has no RETRIEVE role"
            yield None, None
            return
        dest, why = svc.whitelist.move_destination(dest_ae)
        if dest is None:
            op.detail["error"] = f"move destination {dest_ae!r} refused: {why}; no outbound" \
                                 " association was made"
            self.log.dicom(logging.WARNING, "C-MOVE destination %s refused (requested by %s): %s;"
                           " no outbound association was made", dest_ae or "?", info.ae_title,
                           why, ctx=info)
            yield None, None
            return
        op.detail["destination"] = f"{dest.ae_title}@{dest.host}:{dest.port}"
        rows, err = self._retrieve_rows(model, event.identifier, op)
        if err is not None:
            # 目的地已登记：pynetdicom 会先与之建立关联，然后返回 A900
            yield dest.host, dest.port, {"evt_handlers": self._outbound_handlers(info, op, dest)}
            yield 1
            yield self._status(err.status, err.comment), None
            return
        yield dest.host, dest.port, {"contexts": self._contexts_for(rows),
                                     "evt_handlers": self._outbound_handlers(info, op, dest)}
        yield len(rows)
        for r in rows:
            if event.is_cancelled:
                yield STATUS_CANCEL, None
                return
            yield STATUS_PENDING, svc.load_dataset(r, peer_info=info)

    def handle_get(self, event):
        svc = self.svc
        peer = self._peer(event)
        info = self._info(event.assoc)
        op = self._op(event)
        model = GET_MODELS.get(str(event.request.AffectedSOPClassUID), "S")
        if peer is None or not peer.has("RETRIEVE"):
            op.detail["error"] = "peer has no RETRIEVE role"
            yield 1
            yield self._status(STATUS_NOT_AUTHORIZED, "peer has no RETRIEVE role"), None
            return
        rows, err = self._retrieve_rows(model, event.identifier, op)
        if err is not None:
            yield 1
            yield self._status(err.status, err.comment), None
            return
        yield len(rows)
        for r in rows:
            if event.is_cancelled:
                yield STATUS_CANCEL, None
                return
            yield STATUS_PENDING, svc.load_dataset(r, peer_info=info)
            self._delay()


__all__ = ["DicomServer", "STORAGE_TRANSFER_SYNTAXES", "QR_TRANSFER_SYNTAXES", "FIND_MODELS",
           "MOVE_MODELS", "GET_MODELS", "STATUS_NOT_AUTHORIZED", "TRACE"]
