"""R25–R28：DICOM 通信日志（关联与协商、DIMSE 操作、级别开关、导出；add-dicom-comm-log）。

网络用例走真实 TCP（E2）；命令行用例在进程内调用 pacs_server.cli.main。
日志由多个线程写入，断言前用 wait_log 等待目标行出现。
"""

import csv
import hashlib
import re
from datetime import datetime

import pytest
from pydicom.uid import CTImageStorage, DeflatedExplicitVRLittleEndian, ExplicitVRLittleEndian
from pynetdicom import AE
from pynetdicom.sop_class import StudyRootQueryRetrieveInformationModelFind, Verification

from conftest import log_lines, make_pacs, store_all, wait_log
from pacs_server import cli
from pacs_server.commlog import (LogFilter, fmt_reject, parse_lines, parse_time_bound, status_level,
                                 status_text)
from pacs_server.config import PacsConfig
from pacs_server.sim import synth
from pacs_server.sim.scu import ModalitySim, WorkstationSim, identifier

ASSOC_RE = re.compile(r"\[#(\d+) ")


def assoc_no(line: str) -> str:
    m = ASSOC_RE.search(line)
    assert m, line
    return m.group(1)


def file_sha(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_cli(pacs, *argv):
    """进程内执行 pacs 命令；返回 (退出码, 标准输出, 标准错误) 由调用方的 capsys 读取。"""
    try:
        cli.main(["--runtime", str(pacs.runtime), "--operator", "pytest", *argv])
        return 0
    except SystemExit as exc:
        return int(exc.code or 0)


@pytest.fixture
def ct5(pacs, tmp_path):
    st = synth.SynthStudy(synth.DEFAULT_PATIENTS[0], "20261105", "093000", "ACC1001", "SYNTHETIC CT CHEST")
    d = synth.ct_series(st, 5, 64, 64)
    return st, d, synth.write_datasets(d, tmp_path / "ct")


# ---------------- R25 关联建立与协商 ----------------
def test_r25_p1_accepted_association_logged(pacs, ct5, actual):
    """TC-R25-P1 | 目标: 接受的关联记录双方 AE、对端地址与协商结果 | 输入: CT_SIM_1 以 Explicit VR LE 提议 CT Image Storage，发送 1 张 CT 后释放 | 期望: Association accepted 行含 CT_SIM_1、PACS_B、127.0.0.1 与对端端口；Accepted context 行含 CT Image Storage 与 Explicit VR Little Endian；Association released 行含持续时间"""
    _, d, paths = ct5
    res = ModalitySim("CT_SIM_1").send(paths[:1], pacs.host, pacs.port,
                                       transfer_syntaxes=[ExplicitVRLittleEndian])
    rel = wait_log(pacs.svc, "Association released", "CT_SIM_1", cat="dicom")
    acc = log_lines(pacs.svc, "Association accepted", "CT_SIM_1", "PACS_B", "(127.0.0.1:", cat="dicom")
    ctx = log_lines(pacs.svc, "Accepted context", "CT Image Storage", "Explicit VR Little Endian")
    port = re.search(r"CT_SIM_1@127\.0\.0\.1:(\d+)\]", acc[0]).group(1) if acc else None
    actual(f"store={res.statuses} accepted={acc[:1]} context_lines={len(ctx)} released={rel[:1]} peer_port={port}")
    assert res.statuses == [(0, "")]
    assert acc and port and int(port) > 0 and f"(127.0.0.1:{port})" in acc[0]
    assert ctx and assoc_no(ctx[0]) == assoc_no(acc[0])
    assert rel and re.search(r"duration \d+\.\d{3} s", rel[0]) and "1 operation(s)" in rel[0]


def test_r25_n1_rejected_association_logged(pacs, actual):
    """TC-R25-N1 | 目标: 拒绝的关联记录拒绝结果与原因 | 输入: 未登记的 ROGUE 请求关联 | 期望: WARNING 的 Association rejected 行含 ROGUE、对端 IP 端口、result=1 / source=1 / reason=3 与含义，以及“未登记”"""
    res = ModalitySim("ROGUE").echo(pacs.host, pacs.port)
    lines = wait_log(pacs.svc, "Association rejected", "ROGUE", level="WARNING", cat="dicom")
    actual(f"rejected={res.rejected} rj=({res.result},{res.source},{res.reason}) line={lines[:1]}")
    assert res.rejected and (res.result, res.source, res.reason) == (1, 1, 3) and lines
    line = lines[0]
    assert re.search(r"ROGUE \(127\.0\.0\.1:\d+\)", line)
    assert fmt_reject(1, 1, 3) in line and "未登记" in line
    assert "rejected-permanent" in line and "calling-AE-title-not-recognized" in line


def test_r25_n2_transfer_syntax_not_accepted(pacs, ct5, actual):
    """TC-R25-N2 | 目标: 传输语法未获接受时记录被拒的上下文 | 输入: CT_SIM_1 只以 Deflated Explicit VR LE 提议 CT Image Storage 并尝试发送 1 张 CT | 期望: Rejected context 行含 CT Image Storage、transfer syntax(es) not supported 与 Deflated Explicit VR Little Endian；没有该实例 UID 的 C-STORE-RQ"""
    _, d, paths = ct5
    uid = d[0].SOPInstanceUID
    res = ModalitySim("CT_SIM_1").send(paths[:1], pacs.host, pacs.port,
                                       transfer_syntaxes=[DeflatedExplicitVRLittleEndian])
    rej = wait_log(pacs.svc, "Rejected context", "CT Image Storage", cat="dicom")
    rq = log_lines(pacs.svc, "C-STORE-RQ", uid)
    actual(f"store_statuses={res.statuses} rejected_context={rej[:1]} store_rq_lines={len(rq)}")
    assert res.statuses == []
    assert rej and "transfer syntax(es) not supported (4)" in rej[0]
    assert "proposed TS: Deflated Explicit VR Little Endian" in rej[0]
    assert rq == [] and pacs.svc.instance_row(uid) is None


def test_r25_n3_association_limit_logged(tmp_path, actual):
    """TC-R25-N3 | 目标: 超过关联上限的临时拒绝也被记录 | 输入: max_associations=1，第一个关联保持期间第二个关联请求建立 | 期望: 第二个关联收到 A-ASSOCIATE-RJ (2,3,2)；WARNING 的 Association rejected 行含 result=2 / source=3 / reason=2 与 local-limit-exceeded"""
    pacs = make_pacs(tmp_path, max_associations=1)
    try:
        held = None
        ae1 = AE(ae_title="WS_SIM_1")
        ae1.add_requested_context(Verification)
        held = ae1.associate(pacs.host, pacs.port, ae_title="PACS_B")
        ae2 = AE(ae_title="WS_SIM_2")
        ae2.add_requested_context(Verification)
        second = ae2.associate(pacs.host, pacs.port, ae_title="PACS_B")
        p = second.acceptor.primitive if second.is_rejected else None
        rj = (p.result, p.result_source, p.diagnostic) if p else None
        first_ok = held.is_established
        if first_ok:
            held.release()
        lines = wait_log(pacs.svc, "Association rejected", "result=2", level="WARNING", cat="dicom")
        actual(f"first_established={first_ok} second_rj={rj} line={lines[:1]}")
        assert first_ok and rj == (2, 3, 2)
        assert lines and fmt_reject(2, 3, 2) in lines[0] and "local-limit-exceeded" in lines[0]
        assert "max_associations=1" in lines[0]
    finally:
        pacs.svc.close()


# ---------------- R26 DIMSE 操作 ----------------
def test_r26_p1_echo_and_store_logged(pacs, ct5, actual):
    """TC-R26-P1 | 目标: C-ECHO 与 C-STORE 成功的请求与响应 | 输入: CT_SIM_1 先发 C-ECHO，再发送 1 张 CT | 期望: 依次出现 Received C-ECHO-RQ、Sent C-ECHO-RSP（status=0x0000 (Success) 与耗时）、Received C-STORE-RQ（CT Image Storage、实例 UID、传输语法）、Sent C-STORE-RSP（status=0x0000）"""
    _, d, paths = ct5
    uid = d[0].SOPInstanceUID
    sim = ModalitySim("CT_SIM_1")
    echo = sim.echo(pacs.host, pacs.port)
    res = sim.send(paths[:1], pacs.host, pacs.port)
    wait_log(pacs.svc, "Sent C-STORE-RSP", cat="dicom")
    lines = log_lines(pacs.svc, cat="dicom")

    def idx(*needles):
        return next((i for i, x in enumerate(lines) if all(n in x for n in needles)), None)
    order = [idx("Received C-ECHO-RQ"), idx("Sent C-ECHO-RSP", "status=0x0000 (Success)", "elapsed "),
             idx("Received C-STORE-RQ", "SOP Class=CT Image Storage", f"SOP Instance UID={uid}",
                 "Transfer Syntax=Explicit VR Little Endian"),
             idx("Sent C-STORE-RSP", "status=0x0000")]
    actual(f"echo={echo.statuses} store={res.statuses} line_index={order}")
    assert echo.statuses == [0] and res.statuses == [(0, "")]
    assert None not in order and order == sorted(order)
    assert re.search(r"elapsed \d+ ms", lines[order[1]])


def test_r26_n1_store_failure_logged(pacs, ct5, actual):
    """TC-R26-N1 | 目标: 接收端存储失败时记录请求、状态码与错误 | 输入: 故障注入 fail_write，CT_SIM_1 发送 1 张 CT | 期望: 有该实例 UID 的 Received C-STORE-RQ；ERROR 的 Sent C-STORE-RSP 含 status=0xA700 与 ErrorComment；同一关联号下有 store 类别的落盘失败记录"""
    _, d, paths = ct5
    uid = d[0].SOPInstanceUID
    pacs.svc.config.fault_injection["fail_write"] = True
    res = ModalitySim("CT_SIM_1").send(paths[:1], pacs.host, pacs.port)
    rsp = wait_log(pacs.svc, "Sent C-STORE-RSP", "status=0xA700", level="ERROR", cat="dicom")
    rq = log_lines(pacs.svc, "Received C-STORE-RQ", uid, cat="dicom")
    n = assoc_no(rq[0]) if rq else "?"
    store_fail = log_lines(pacs.svc, f"[#{n} ", "Storage write failed", uid, cat="store", level="ERROR")
    actual(f"store={res.statuses} rq={len(rq)} rsp={rsp[:1]} store_fail_same_assoc={len(store_fail)}")
    assert res.statuses and res.statuses[0][0] == 0xA700
    assert rq and rsp and 'ErrorComment="' in rsp[0] and assoc_no(rsp[0]) == n
    assert store_fail


def test_r26_p2_find_no_match_logged(pacs, ct5, actual):
    """TC-R26-P2 | 目标: 查询成功但无匹配 | 输入: WS_SIM_1 以 PatientID=NOBODY 发起 STUDY 级 C-FIND | 期望: Received C-FIND-RQ 行含 level=STUDY 与 PatientID=NOBODY；Sent C-FIND-RSP 行含 status=0x0000 (Success) 与 matches=0"""
    _, _, paths = ct5
    store_all(pacs, "CT_SIM_1", paths)
    _, m, final = WorkstationSim("WS_SIM_1", 0).find(pacs.host, pacs.port, identifier(
        "STUDY", PatientID="NOBODY", StudyInstanceUID=""))
    rsp = wait_log(pacs.svc, "Sent C-FIND-RSP", level="INFO", cat="dicom")
    rq = log_lines(pacs.svc, "Received C-FIND-RQ", "level=STUDY", "PatientID=NOBODY", cat="dicom")
    actual(f"matches={len(m)} final=0x{final:04X} rq={rq[:1]} rsp={rsp[:1]}")
    assert final == 0 and m == []
    assert rq and rsp and "status=0x0000 (Success)" in rsp[0] and "matches=0" in rsp[0]


def test_r26_n2_find_failure_logged(pacs, ct5, actual):
    """TC-R26-N2 | 目标: 查询失败时记录状态码与错误原因 | 输入: WS_SIM_1 发起 SERIES 级 C-FIND，不给 StudyInstanceUID | 期望: 对端收到 0xA900 与 ErrorComment；WARNING 的 Sent C-FIND-RSP 行含 status=0xA900 与失败原因，不含 matches=0"""
    ae = AE(ae_title="WS_SIM_1")
    ae.add_requested_context(StudyRootQueryRetrieveInformationModelFind)
    assoc = ae.associate(pacs.host, pacs.port, ae_title="PACS_B")
    assert assoc.is_established
    finals = [s for s, _ in assoc.send_c_find(identifier("SERIES", SeriesInstanceUID="", Modality=""),
                                               StudyRootQueryRetrieveInformationModelFind)
              if s is not None and int(s.Status) not in (0xFF00, 0xFF01)]
    assoc.release()
    final = finals[-1]
    comment = str(final.get("ErrorComment", ""))
    rsp = wait_log(pacs.svc, "Sent C-FIND-RSP", "status=0xA900", level="WARNING", cat="dicom")
    actual(f"peer_status=0x{int(final.Status):04X} peer_ErrorComment={comment!r} log={rsp[:1]}")
    assert int(final.Status) == 0xA900 and "StudyInstanceUID" in comment
    assert rsp and "matches=" not in rsp[0] and 'ErrorComment="' in rsp[0] and "reason: " in rsp[0]


def test_r26_p3_move_and_get_logged(pacs, ct5, ws1, actual):
    """TC-R26-P3 | 目标: C-MOVE 与 C-GET 记录目的地、出站关联与子操作计数 | 输入: WS_SIM_1 把 5 张的检查 C-MOVE 到 WS_SIM_1，再以 C-GET 取回同一检查 | 期望: C-MOVE 请求行含 destination=WS_SIM_1；出站关联已建立行含 WS_SIM_1 的登记地址与端口；Sent C-MOVE-RSP 含 status=0x0000、completed=5、failed=0；Sent C-GET-RSP 含 completed=5"""
    st, _, paths = ct5
    store_all(pacs, "CT_SIM_1", paths)
    _, mv = ws1.move(pacs.host, pacs.port, identifier("STUDY", StudyInstanceUID=st.study_uid), "WS_SIM_1")
    _, gt = WorkstationSim("WS_SIM_2", 0).get(pacs.host, pacs.port,
                                              identifier("STUDY", StudyInstanceUID=st.study_uid),
                                              [CTImageStorage])
    mv_rsp = wait_log(pacs.svc, "Sent C-MOVE-RSP", cat="dicom")
    gt_rsp = wait_log(pacs.svc, "Sent C-GET-RSP", cat="dicom")
    rq = log_lines(pacs.svc, "Received C-MOVE-RQ", "destination=WS_SIM_1", cat="dicom")
    out = log_lines(pacs.svc, "Outbound association accepted", f"WS_SIM_1 (127.0.0.1:{pacs.ws1_port})")
    actual(f"move=0x{mv['final']:04X}/{mv['completed']} get=0x{gt['final']:04X}/{gt['completed']} "
           f"rq={len(rq)} outbound={out[:1]} move_rsp={mv_rsp[:1]} get_rsp={gt_rsp[:1]}")
    assert mv["final"] == 0 and gt["final"] == 0
    assert rq and out and ">out " in out[0] and f"of #{assoc_no(rq[0])}" in out[0]
    assert mv_rsp and all(k in mv_rsp[0] for k in ("status=0x0000", "completed=5", "failed=0",
                                                    "destination=WS_SIM_1"))
    assert gt_rsp and "completed=5" in gt_rsp[0] and "status=0x0000" in gt_rsp[0]


def test_r26_n3_get_all_failed_logged(pacs, ct5, actual):
    """TC-R26-N3 | 目标: C-GET 子操作全部失败时记录失败实例 | 输入: WS_SIM_2 发起 C-GET，但不为 CT Image Storage 协商 SCP 角色 | 期望: WARNING 的 Sent C-GET-RSP 行含 status=0xA702、failed=5 与至少一个失败实例 UID"""
    st, d, paths = ct5
    store_all(pacs, "CT_SIM_1", paths)
    _, out = WorkstationSim("WS_SIM_2", 0).get(pacs.host, pacs.port,
                                               identifier("STUDY", StudyInstanceUID=st.study_uid),
                                               [CTImageStorage], role_for=[])
    rsp = wait_log(pacs.svc, "Sent C-GET-RSP", "status=0xA702", level="WARNING", cat="dicom")
    actual(f"final=0x{out['final']:04X} failed={out['failed']} log={rsp[:1]}")
    assert out["final"] == 0xA702 and rsp and "failed=5" in rsp[0]
    assert any(x.SOPInstanceUID in rsp[0] for x in d)


# ---------------- R27 级别开关与查看 ----------------
def _section(svc, start: int) -> list[str]:
    return svc.log.read_text().splitlines()[start:]


def _wait_section(svc, start: int, *needles: str, timeout: float = 5.0) -> list[str]:
    """等到 start 之后的日志里每个 needle 都出现过（释放事件由服务器线程稍后写入）。"""
    import time
    end = time.time() + timeout
    while True:
        sec = _section(svc, start)
        if all(any(n in x for x in sec) for n in needles) or time.time() > end:
            return sec
        time.sleep(0.05)


def test_r27_p1_trace_adds_detail(pacs, tmp_path, actual):
    """TC-R27-P1 | 目标: TRACE 级别记录更细的内容 | 输入: INFO 与 TRACE 两种级别下各做一次相同的 C-FIND（2 个匹配）和 C-GET | 期望: TRACE 下含 Proposed context、Sent C-FIND-RSP (Pending、C-STORE-RQ (sub-operation)；INFO 下不含这三类，但仍含请求行和最终响应行"""
    p = synth.DEFAULT_PATIENTS[0]
    a = synth.SynthStudy(p, "20261105", description="SYNTHETIC CT CHEST")
    b = synth.SynthStudy(p, "20261108", description="SYNTHETIC CT ABDOMEN")
    store_all(pacs, "CT_SIM_1", synth.write_datasets(synth.ct_series(a, 3, 64, 64), tmp_path / "a"))
    store_all(pacs, "CT_SIM_1", synth.write_datasets(synth.ct_series(b, 2, 64, 64), tmp_path / "b"))
    wait_log(pacs.svc, "Association released", "CT_SIM_1")

    def round_trip():
        start = len(pacs.svc.log.read_text().splitlines())
        _, m, f = WorkstationSim("WS_SIM_1", 0).find(pacs.host, pacs.port, identifier(
            "STUDY", PatientID=p.patient_id, StudyInstanceUID=""))
        _, g = WorkstationSim("WS_SIM_2", 0).get(pacs.host, pacs.port, identifier(
            "STUDY", StudyInstanceUID=a.study_uid), [CTImageStorage])
        sec = _wait_section(pacs.svc, start, "Association released: WS_SIM_1",
                            "Association released: WS_SIM_2")
        return (len(m), f, g["completed"]), sec

    info_res, info = round_trip()
    pacs.svc.set_dicom_log_level("TRACE", operator="pytest")
    trace_res, trace = round_trip()
    kinds = ("Proposed context", "Sent C-FIND-RSP (Pending", "C-STORE-RQ (sub-operation)")
    basic = ("Received C-FIND-RQ", "Sent C-FIND-RSP: ", "Received C-GET-RQ", "Sent C-GET-RSP: ")
    count = {lv: {k: sum(k in x for x in sec) for k in kinds + basic}
             for lv, sec in (("INFO", info), ("TRACE", trace))}
    actual(f"INFO(matches,final,completed)={info_res} TRACE={trace_res} counts={count}")
    assert info_res == trace_res == (2, 0, 3)
    assert all(count["TRACE"][k] > 0 for k in kinds) and all(count["INFO"][k] == 0 for k in kinds)
    assert count["TRACE"]["Sent C-FIND-RSP (Pending"] == 2 and count["TRACE"]["C-STORE-RQ (sub-operation)"] == 3
    assert all(count[lv][k] == 1 for lv in ("INFO", "TRACE") for k in basic)


def test_r27_p2_switch_level_at_runtime(pacs, actual):
    """TC-R27-P2 | 目标: 运行中切换级别立即生效并写回配置 | 输入: 服务以 INFO 运行时切换为 TRACE，随后 WS_SIM_1 发起 C-FIND | 期望: 切换之后出现 TRACE 行；配置文件 dicom_log_level=TRACE；日志有级别变更记录"""
    before = PacsConfig.load(pacs.runtime).dicom_log_level
    n0 = len(pacs.svc.log.read_text().splitlines())
    pacs.svc.set_dicom_log_level("TRACE", operator="pytest")
    WorkstationSim("WS_SIM_1", 0).find(pacs.host, pacs.port, identifier("STUDY", PatientID="NOBODY"))
    after = _wait_section(pacs.svc, n0, "Association released: WS_SIM_1")
    traces = [x for x in after if " TRACE " in x[:40]]
    change = log_lines(pacs.svc, "DICOM log level changed by pytest: INFO -> TRACE", cat="service")
    saved = PacsConfig.load(pacs.runtime).dicom_log_level
    actual(f"config {before} -> {saved} trace_lines_after={len(traces)} change_line={change[:1]}")
    assert before == "INFO" and saved == "TRACE" and traces and change


def test_r27_n1_invalid_level_rejected(pacs, capsys, actual):
    """TC-R27-N1 | 目标: 非法级别被拒绝 | 输入: pacs log level VERBOSE | 期望: 退出码 2 并提示可选值，配置文件中的 dicom_log_level 不变"""
    cfg_path = PacsConfig.load(pacs.runtime).config_path
    before = file_sha(cfg_path)
    rc = run_cli(pacs, "log", "level", "VERBOSE")
    err = capsys.readouterr().err
    actual(f"rc={rc} stderr={err.strip()!r} config_unchanged={before == file_sha(cfg_path)}")
    assert rc == 2 and "INFO" in err and "TRACE" in err
    assert before == file_sha(cfg_path) and PacsConfig.load(pacs.runtime).dicom_log_level == "INFO"


def test_u_log_show_cli(pacs, capsys, actual):
    """TC-U-LOG-1 | 目标: pacs log show 在终端显示最近的通信日志 | 输入: WS_SIM_1 C-ECHO 后执行 pacs log show -n 3 与 pacs log level | 期望: 退出码 0，标准输出恰好 3 行且都是 dicom 类别；log level 显示当前级别"""
    WorkstationSim("WS_SIM_1", 0).echo(pacs.host, pacs.port)
    wait_log(pacs.svc, "Association released", "WS_SIM_1")
    rc = run_cli(pacs, "log", "show", "-n", "3")
    out = capsys.readouterr().out.splitlines()
    rc2 = run_cli(pacs, "log", "level")
    lvl = capsys.readouterr().out
    actual(f"rc={rc} lines={out} level_rc={rc2} level_out={lvl.strip()!r}")
    assert rc == 0 and len(out) == 3 and all("[dicom]" in x for x in out)
    assert rc2 == 0 and "INFO" in lvl


# ---------------- R28 导出 ----------------
def _traffic(pacs, paths):
    ModalitySim("CT_SIM_1").send(paths, pacs.host, pacs.port)
    WorkstationSim("WS_SIM_1", 0).find(pacs.host, pacs.port, identifier("STUDY", PatientID="SYN0001"))
    wait_log(pacs.svc, "Association released", "CT_SIM_1")
    wait_log(pacs.svc, "Association released", "WS_SIM_1")
    pacs.svc.log.flush()


def test_r28_p1_export_by_ae(pacs, ct5, tmp_path, capsys, actual):
    """TC-R28-P1 | 目标: 按对端 AE 导出原格式日志 | 输入: CT_SIM_1 与 WS_SIM_1 都与服务器通信后执行 pacs log export --out a.log --ae CT_SIM_1 | 期望: 退出码 0 并报告行数；文件头写明 ae=CT_SIM_1；记录行都是 CT_SIM_1，没有 WS_SIM_1；导出前后 pacs.log 哈希不变"""
    _traffic(pacs, ct5[2][:2])
    log_path = pacs.svc.config.log_path
    before = file_sha(log_path)
    out = tmp_path / "a.log"
    rc = run_cli(pacs, "log", "export", "--out", str(out), "--ae", "CT_SIM_1")
    msg = capsys.readouterr().out
    after = file_sha(log_path)
    lines = out.read_text(encoding="utf-8").splitlines()
    head = [x for x in lines if x.startswith("#")]
    body = [x for x in lines if x and not x.startswith("#")]
    n = int(re.search(r"已导出 (\d+) 行", msg).group(1))
    actual(f"rc={rc} msg={msg.strip()!r} header={head} body={len(body)} log_unchanged={before == after}")
    assert rc == 0 and n == len(body) > 0
    assert any("ae=CT_SIM_1" in h for h in head)
    assert all("CT_SIM_1@127.0.0.1:" in x for x in body) and not any("WS_SIM_1" in x for x in body)
    assert before == after


def test_r28_p2_export_csv(pacs, ct5, tmp_path, capsys, actual):
    """TC-R28-P2 | 目标: 导出 CSV 并按字段分列 | 输入: TRACE 级别下产生通信后执行 pacs log export --out a.csv --format csv --level INFO | 期望: UTF-8 BOM 开头；表头为 日期,时间,级别,类别,关联号,对端AE,对端地址,消息；行数等于报告的导出行数；没有 TRACE 行"""
    pacs.svc.set_dicom_log_level("TRACE", operator="pytest")
    _traffic(pacs, ct5[2][:2])
    assert log_lines(pacs.svc, level="TRACE"), "前置：日志中应有 TRACE 行"
    out = tmp_path / "a.csv"
    rc = run_cli(pacs, "log", "export", "--out", str(out), "--format", "csv", "--level", "INFO")
    msg = capsys.readouterr().out
    raw = out.read_bytes()
    rows = list(csv.reader(raw.decode("utf-8-sig").splitlines()))
    n = int(re.search(r"已导出 (\d+) 行", msg).group(1))
    levels = sorted({r[2] for r in rows[1:]})
    actual(f"rc={rc} bom={raw[:3] == b'\\xef\\xbb\\xbf'} header={rows[0]} rows={len(rows) - 1} reported={n} levels={levels}")
    assert rc == 0 and raw[:3] == b"\xef\xbb\xbf"
    assert rows[0] == ["日期", "时间", "级别", "类别", "关联号", "对端AE", "对端地址", "消息"]
    assert len(rows) - 1 == n > 0 and "TRACE" not in levels


def test_r28_n1_export_no_match(pacs, ct5, tmp_path, capsys, actual):
    """TC-R28-N1 | 目标: 没有匹配记录时导出空结果 | 输入: pacs log export --out none.log --ae NOBODY | 期望: 退出码 0，提示导出 0 行；none.log 只有以 # 开头的文件头"""
    _traffic(pacs, ct5[2][:1])
    out = tmp_path / "none.log"
    rc = run_cli(pacs, "log", "export", "--out", str(out), "--ae", "NOBODY")
    msg = capsys.readouterr().out
    lines = [x for x in out.read_text(encoding="utf-8").splitlines() if x]
    actual(f"rc={rc} msg={msg.strip()!r} lines={lines}")
    assert rc == 0 and "已导出 0 行" in msg
    assert lines and all(x.startswith("#") for x in lines)


def test_r28_n2_invalid_time_rejected(pacs, tmp_path, capsys, actual):
    """TC-R28-N2 | 目标: 非法时间条件被拒绝 | 输入: pacs log export --out bad.log --since yesterday | 期望: 退出码 2，提示时间格式，bad.log 没有生成"""
    out = tmp_path / "bad.log"
    rc = run_cli(pacs, "log", "export", "--out", str(out), "--since", "yesterday")
    err = capsys.readouterr().err
    actual(f"rc={rc} stderr={err.strip()!r} file_exists={out.exists()}")
    assert rc == 2 and "YYYY-MM-DD" in err and not out.exists()


# ---------------- commlog 单元 ----------------
def test_u_log_status_text_and_level(actual):
    """TC-U-LOG-2 | 目标: 状态码含义与级别映射 | 输入: C-STORE 0x0000 / 0xA700 / 0xC010；C-FIND 0xA900 / 0xFF00；C-GET 0xA702 / 0xFE00；表中没有的 C-STORE 0xC123 | 期望: 成功→INFO，0xA700→ERROR，0xA900、0xA702、0xFE00、0xC010→WARNING，待定→TRACE；含义文字非空；未知码按 DICOM 状态类别回退为 Failure"""
    cases = [("C-STORE", 0x0000), ("C-STORE", 0xA700), ("C-STORE", 0xC010), ("C-FIND", 0xA900),
             ("C-FIND", 0xFF00), ("C-GET", 0xA702), ("C-GET", 0xFE00)]
    got = {f"{s}:0x{c:04X}": (status_level(s, c), status_text(s, c)) for s, c in cases}
    import logging
    lv = {k: logging.getLevelName(v[0]) if isinstance(v[0], int) else v[0] for k, v in got.items()}
    actual(f"levels={lv} texts={ {k: v[1] for k, v in got.items()} }")
    assert all(t for _, t in got.values())
    assert lv["C-STORE:0x0000"] == "INFO" and lv["C-STORE:0xA700"] == "ERROR"
    assert all(lv[k] == "WARNING" for k in ("C-STORE:0xC010", "C-FIND:0xA900", "C-GET:0xA702", "C-GET:0xFE00"))
    assert lv["C-FIND:0xFF00"] in ("TRACE", "Level 5")
    unknown = status_text("C-STORE", 0xC123)
    actual(f"unknown C-STORE 0xC123 -> {unknown!r} level={logging.getLevelName(status_level('C-STORE', 0xC123))}")
    assert unknown == "Failure" and status_level("C-STORE", 0xC123) == logging.WARNING


LONG_UID = "1.2.826.0.1.3680043.8.498." + "1" * 38   # 64 个字符


def test_u_log_parse_and_filter(actual):
    """TC-U-LOG-3 | 目标: 日志行解析、时间条件与筛选 | 输入: 三行样例日志（dicom INFO CT_SIM_1 / dicom TRACE WS_SIM_1 / store ERROR CT_SIM_1，含中文与 64 字符长 UID）；--since 10:00、--until 10:00:01、2026-13-01 | 期望: 解析出关联号 / AE / 地址与完整消息；按 AE、级别、类别、时间筛选结果正确；非法时间抛 ValueError"""
    sample = [
        "2026-12-16 10:00:00.120 INFO    [dicom] [#3 CT_SIM_1@127.0.0.1:50001] Association accepted: CT_SIM_1",
        "2026-12-16 10:00:01.500 TRACE   [dicom] [#4 WS_SIM_1@127.0.0.1:50002] Proposed context #1: X",
        "2026-12-16 10:00:02.000 ERROR   [store] [#3 CT_SIM_1@127.0.0.1:50001] Storage write failed for "
        + LONG_UID + ": 磁盘已满; nothing was kept",
    ]
    recs = list(parse_lines(sample))
    today = datetime(2026, 12, 16)
    t10 = parse_time_bound("10:00", today=today)
    u = parse_time_bound("10:00:01", upper=True, today=today)
    by_ae = [r.assoc for r in recs if LogFilter(ae="CT_SIM_1", categories=None).match(r)]
    info_up = [r.level for r in recs if LogFilter(min_level="INFO", categories=None).match(r)]
    dicom_only = [r.cat for r in recs if LogFilter().match(r)]
    in_window = [r.time for r in recs if LogFilter(since=t10, until=u, categories=None).match(r)]
    with pytest.raises(ValueError):
        parse_time_bound("2026-13-01")
    actual(f"parsed={[(r.assoc, r.ae, r.addr, r.level, r.cat) for r in recs]} by_ae={by_ae} info_up={info_up} "
           f"dicom_only={dicom_only} window={in_window}")
    assert [(r.assoc, r.ae, r.addr) for r in recs][0] == ("3", "CT_SIM_1", "127.0.0.1:50001")
    assert by_ae == ["3", "3"] and info_up == ["INFO", "ERROR"] and dicom_only == ["dicom", "dicom"]
    assert in_window == ["10:00:00.120", "10:00:01.500"]
    assert recs[2].msg.endswith("磁盘已满; nothing was kept") and LONG_UID in recs[2].msg
