"""R1–R4：连通、白名单准入、角色授权、白名单在线维护（真实 TCP 回环，证据级别 E2）。

审计与告警已删除（reduce-scope-week11-review），拒绝原因与白名单变更改为断言运行日志的内容。
"""

from pynetdicom.sop_class import (StudyRootQueryRetrieveInformationModelFind,
                                  StudyRootQueryRetrieveInformationModelMove, Verification)

from conftest import log_lines, store_all, wait_log
from pacs_server.sim.scu import ModalitySim, WorkstationSim, identifier, propose_only


def test_r1_p1_echo_ok(pacs, actual):
    """TC-R1-P1 | 目标: 已登记工作站 C-ECHO 成功 | 输入: WS_SIM_1@127.0.0.1 以被叫 AE PACS_B 发 C-ECHO | 期望: 状态 0x0000，日志有 WS_SIM_1 的 C-ECHO 记录（INFO，含 IP）"""
    res = WorkstationSim("WS_SIM_1", 0).echo(pacs.host, pacs.port)
    actual(f"established={res.established} statuses={[hex(s) for s in res.statuses]}")
    assert res.established and res.statuses == [0x0000]
    lines = wait_log(pacs.svc, "WS_SIM_1@127.0.0.1", "Sent C-ECHO-RSP", "status=0x0000",
                     level="INFO")
    actual(lines[0][24:180] if lines else "无 C-ECHO 日志")
    assert lines


def test_r1_n1_wrong_called_ae(pacs, actual):
    """TC-R1-N1 | 目标: 被叫 AE 错误被拒 | 输入: WS_SIM_1 以被叫 AE WRONG_AE 请求关联 | 期望: A-ASSOCIATE-RJ (1,1,7)，日志有含 WS_SIM_1 的拒绝记录"""
    res = WorkstationSim("WS_SIM_1", 0).echo(pacs.host, pacs.port, called_ae="WRONG_AE")
    actual(f"rejected={res.rejected} rj=({res.result},{res.source},{res.reason})")
    assert res.rejected and (res.result, res.source, res.reason) == (1, 1, 7)
    lines = log_lines(pacs.svc, "Association rejected", "WS_SIM_1", "reason=7", level="WARNING")
    actual(lines[0][60:260] if lines else "无拒绝日志")
    assert lines


def test_r2_p1_registered_accepted(pacs, actual):
    """TC-R2-P1 | 目标: 登记设备被接受 | 输入: CT_SIM_1@127.0.0.1（已登记）请求关联 | 期望: 关联建立"""
    res = ModalitySim("CT_SIM_1").echo(pacs.host, pacs.port)
    actual(f"established={res.established}")
    assert res.established


def test_r2_n1_unregistered_rejected_logged(pacs, actual):
    """TC-R2-N1 | 目标: 未登记 AE 被拒并记日志 | 输入: ROGUE 请求关联 | 期望: RJ(1,1,3)，日志有一条含 ROGUE 与“未登记”的 WARNING"""
    res = ModalitySim("ROGUE").echo(pacs.host, pacs.port)
    actual(f"rj=({res.result},{res.source},{res.reason})")
    assert res.rejected and (res.result, res.source, res.reason) == (1, 1, 3)
    lines = log_lines(pacs.svc, "ROGUE", "未登记", level="WARNING")
    actual(lines[0][60:300] if lines else "无日志")
    assert len(lines) == 1


def test_r2_n2_ip_mismatch(pacs, actual):
    """TC-R2-N2 | 目标: AE 已登记但 IP 不符被拒 | 输入: 登记为 10.0.0.5 的 CT_SPOOF 从 127.0.0.1 请求关联 | 期望: RJ(1,1,3)，日志注明登记 IP 10.0.0.5 与实际来源 127.0.0.1"""
    res = ModalitySim("CT_SPOOF").echo(pacs.host, pacs.port)
    actual(f"rj=({res.result},{res.source},{res.reason})")
    assert res.rejected and (res.result, res.source, res.reason) == (1, 1, 3)
    lines = log_lines(pacs.svc, "CT_SPOOF", "登记 IP 为 10.0.0.5", "实际来源 127.0.0.1",
                      level="WARNING")
    actual(lines[0][60:320] if lines else "无日志")
    assert lines


def test_r2_n3_disabled_rejected(pacs, actual):
    """TC-R2-N3 | 目标: 停用条目被拒 | 输入: 停用 CT_SIM_2 后请求关联 | 期望: RJ(1,1,3)，日志注明该条目已停用"""
    pacs.svc.whitelist.set_enabled("CT_SIM_2", False, operator="pytest")
    res = ModalitySim("CT_SIM_2").echo(pacs.host, pacs.port)
    actual(f"rj=({res.result},{res.source},{res.reason})")
    assert res.rejected and (res.result, res.source, res.reason) == (1, 1, 3)
    lines = log_lines(pacs.svc, "Association rejected", "CT_SIM_2", "已停用", level="WARNING")
    actual(lines[0][60:300] if lines else "无日志")
    assert lines


def test_r3_p1_query_role_can_find(pacs, ct_study, actual):
    """TC-R3-P1 | 目标: 具备 QUERY 角色的工作站可 C-FIND | 输入: WS_SIM_1 提议 Study Root FIND 并查询 STUDY 级 | 期望: 上下文被接受，最终状态 0x0000"""
    store_all(pacs, "CT_SIM_1", ct_study[2])
    res, matches, final = WorkstationSim("WS_SIM_1", 0).find(
        pacs.host, pacs.port, identifier("STUDY", StudyInstanceUID=""))
    actual(f"established={res.established} matches={len(matches)} final=0x{final:04X}")
    assert res.established and final == 0x0000 and len(matches) == 1


def test_r3_n1_store_only_cannot_move(pacs, actual):
    """TC-R3-N1 | 目标: 只有 STORE 角色的设备不能取回 | 输入: CT_SIM_1 提议 Study Root MOVE 上下文 | 期望: 该上下文被拒，对端无法发送 C-MOVE"""
    res = propose_only("CT_SIM_1", pacs.host, pacs.port,
                       [Verification, StudyRootQueryRetrieveInformationModelMove])
    move_uid = str(StudyRootQueryRetrieveInformationModelMove)
    actual(f"established={res.established} accepted={res.accepted_abstract} rejected={res.rejected_abstract}")
    assert res.established and move_uid in res.rejected_abstract
    assert move_uid not in res.accepted_abstract


def test_r3_n2_store_only_cannot_find(pacs, actual):
    """TC-R3-N2 | 目标: 只有 STORE 角色的设备不能查询 | 输入: CT_SIM_1 提议 Study Root FIND 上下文 | 期望: 上下文被拒，日志记录被拒的 FIND 服务"""
    res = propose_only("CT_SIM_1", pacs.host, pacs.port,
                       [Verification, StudyRootQueryRetrieveInformationModelFind])
    find_uid = str(StudyRootQueryRetrieveInformationModelFind)
    actual(f"rejected={res.rejected_abstract}")
    assert find_uid in res.rejected_abstract
    lines = log_lines(pacs.svc, "denied by role", "CT_SIM_1", "FIND", level="WARNING")
    actual(lines[0][60:300] if lines else "无日志")
    assert lines


def test_r4_p1_add_peer_effective_without_restart(pacs, ct_study, actual):
    """TC-R4-P1 | 目标: 新增条目立即生效 | 输入: 运行中新增 ENDO_SIM_3（STORE），随后发送 C-STORE | 期望: 不重启即 0x0000，日志有新增 ENDO_SIM_3 的记录"""
    before = ModalitySim("ENDO_SIM_3").echo(pacs.host, pacs.port)
    assert before.rejected
    pacs.svc.whitelist.add("ENDO_SIM_3", "127.0.0.1", ["STORE"], operator="pytest")
    statuses = store_all(pacs, "ENDO_SIM_3", ct_study[2][:1])
    actual(f"新增前 rejected={before.rejected}；新增后 status={[hex(s) for s in statuses]}")
    assert statuses == [0x0000]
    lines = log_lines(pacs.svc, "Whitelist entry added by pytest: ENDO_SIM_3", cat="admin")
    actual(lines[0][40:220] if lines else "无日志")
    assert lines


def test_r4_n2_disable_then_rejected(pacs, actual):
    """TC-R4-N2 | 目标: 停用后新关联被拒 | 输入: 停用 CT_SIM_1 后再次请求关联 | 期望: RJ(1,1,3)，日志有修改 CT_SIM_1 的记录，含 enabled 的前后值"""
    assert ModalitySim("CT_SIM_1").echo(pacs.host, pacs.port).established
    pacs.svc.whitelist.set_enabled("CT_SIM_1", False, operator="pytest")
    res = ModalitySim("CT_SIM_1").echo(pacs.host, pacs.port)
    lines = log_lines(pacs.svc, "Whitelist entry updated by pytest: CT_SIM_1",
                      "enabled: True -> False", cat="admin")
    actual(f"rj=({res.result},{res.source},{res.reason})；"
           + (lines[0][40:200] if lines else "无日志"))
    assert res.rejected and res.reason == 3
    assert lines and "before={" in lines[0] and "after={" in lines[0]
