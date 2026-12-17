"""核心函数单元测试：配置、数据库结构、白名单校验、匹配函数、元数据哈希、服务状态与取回读文件。"""

import sqlite3

import pytest

from pacs_server.config import PacsConfig
from pacs_server.db import Database, SchemaError
from pacs_server.dicomutil import meta_hash
from pacs_server.query import match_value
from pacs_server.runlog import RuntimeLog
from pacs_server.service import PacsService
from pacs_server.whitelist import Whitelist, WhitelistError, validate_ae_title


@pytest.fixture
def core(tmp_path):
    db = Database(tmp_path / "t.db")
    log = RuntimeLog(tmp_path / "logs" / "pacs.log")
    yield db, log, Whitelist(db, log)
    db.close()
    log.close()


def test_config_roundtrip(tmp_path, actual):
    """TC-U-CFG-1 | 目标: 配置保存与加载一致 | 输入: 修改 port、dicom_log_level 后 save 再 load；旧配置含已删除字段；非法级别 | 期望: 值一致，旧字段被忽略，非法级别被拒"""
    c = PacsConfig(runtime_dir=tmp_path, port=12345, dicom_log_level="TRACE")
    c.save()
    c2 = PacsConfig.load(tmp_path)
    actual(f"port={c2.port} dicom_log_level={c2.dicom_log_level}")
    assert (c2.port, c2.dicom_log_level) == (12345, "TRACE")
    (tmp_path / "pacs.json").write_text('{"retrieve_policy": "block", "port": 1}', encoding="utf-8")
    c3 = PacsConfig.load(tmp_path)
    assert c3.port == 1 and not hasattr(c3, "retrieve_policy")
    (tmp_path / "pacs.json").write_text('{"dicom_log_level": "VERBOSE"}', encoding="utf-8")
    with pytest.raises(ValueError):
        PacsConfig.load(tmp_path)
    actual("旧字段 retrieve_policy 被忽略；VERBOSE 被拒")


def test_schema_created(core, actual):
    """TC-U-DB-1 | 目标: 数据库表结构 | 输入: 新建 Database | 期望: 有 peers/patients/studies/series/instances/quarantine，没有 baselines/alerts/audit/verifications/findings，instances 含三个哈希列"""
    db = core[0]
    names = {r["name"] for r in db.query("SELECT name FROM sqlite_master WHERE type='table'")}
    cols = {r[1] for r in db.query("PRAGMA table_info(instances)")}
    actual(f"tables={sorted(names)} hash_cols={sorted(c for c in cols if c.endswith('sha256'))}")
    assert {"peers", "patients", "studies", "series", "instances", "quarantine"} <= names
    assert not names & {"baselines", "alerts", "audit", "verifications", "findings"}
    assert {"dataset_sha256", "pixel_sha256", "meta_sha256"} <= cols


def test_old_runtime_schema_rejected(tmp_path, actual):
    """TC-U-DB-2 | 目标: 旧版 runtime 给出明确提示 | 输入: instances 表没有哈希列的旧库 | 期望: 抛出 SchemaError，提示重新初始化"""
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE instances (id INTEGER PRIMARY KEY, sop_uid TEXT)")
    con.commit()
    con.close()
    with pytest.raises(SchemaError) as ei:
        Database(path)
    actual(str(ei.value))
    assert "重新初始化" in str(ei.value)


@pytest.mark.parametrize("bad", ["A" * 17, "BAD\\AE", "", "   ", "TAB\tAE", "中文AE"])
def test_r4_n1_invalid_ae_title(bad, actual):
    """TC-R4-N1 | 目标: 非法 AE Title 被拒绝 | 输入: 17 字符 / 含反斜杠 / 空 / 全空格 / 控制字符 / 非 ASCII | 期望: 抛出 WhitelistError"""
    with pytest.raises(WhitelistError) as ei:
        validate_ae_title(bad)
    actual(f"{bad!r} -> {ei.value}")


def test_r4_n1_invalid_peer_entries_rejected(core, actual):
    """TC-R4-N1b | 目标: 非法白名单条目不保存 | 输入: 重复 AE、IP 999.1.1.1、端口 70000、未知角色、MOVE_DEST 无端口 | 期望: 全部拒绝，白名单只有最初 1 条"""
    wl = core[2]
    wl.add("WS_A", "127.0.0.1", ["QUERY"])
    cases = [dict(ae_title="WS_A", host="127.0.0.1", roles=["QUERY"]),
             dict(ae_title="WS_B", host="999.1.1.1", roles=["QUERY"]),
             dict(ae_title="WS_C", host="127.0.0.1", roles=["QUERY"], port=70000),
             dict(ae_title="WS_D", host="127.0.0.1", roles=["ADMIN"]),
             dict(ae_title="WS_E", host="127.0.0.1", roles=["MOVE_DEST"])]
    msgs = []
    for c in cases:
        with pytest.raises(WhitelistError) as ei:
            wl.add(**c)
        msgs.append(str(ei.value))
    actual("；".join(msgs))
    assert [p.ae_title for p in wl.list()] == ["WS_A"]


def test_match_value_rules(actual):
    """TC-U-QRY-1 | 目标: C-FIND 匹配规则 | 输入: 通配符、PN 大小写、日期范围、UID 列表、通用匹配 | 期望: 与一致性声明一致"""
    assert match_value("PatientName", ["test*"], "TEST^PATIENT01")      # PN 不区分大小写
    assert not match_value("PatientID", ["syn0001"], "SYN0001")         # LO 区分大小写
    assert match_value("StudyDate", ["20261101-20261130"], "20261105")
    assert not match_value("StudyDate", ["-20261031"], "20261105")
    assert match_value("StudyInstanceUID", ["1.2", "1.3"], "1.3")
    assert match_value("PatientID", [], "anything")
    assert match_value("ModalitiesInStudy", ["ES"], ["CT", "ES"])
    assert match_value("PatientID", ["SYN000?"], "SYN0007")
    actual("8 条匹配断言全部成立")


def test_meta_hash_ignores_vr(actual):
    """TC-U-DUP-1 | 目标: 元数据快照哈希只看取值 | 输入: 同一字段 VR 推断不同；取值不同 | 期望: 前者哈希相同（内容等价），后者不同"""
    a = {"00080020": {"kw": "StudyDate", "vr": "DA", "v": "20261105"}}
    vr_only = {"00080020": {"kw": "StudyDate", "vr": "UN", "v": "20261105"}}
    changed = {"00080020": {"kw": "StudyDate", "vr": "DA", "v": "20261106"}}
    actual(f"same={meta_hash(a) == meta_hash(vr_only)} changed_differs={meta_hash(a) != meta_hash(changed)}")
    assert meta_hash(a) == meta_hash(vr_only) and meta_hash(a) != meta_hash(changed)


def test_service_status_and_log(tmp_path, actual):
    """TC-U-SVC-1 | 目标: 服务状态与运行日志 | 输入: 新 runtime 启动后读 status()，再停止 | 期望: status 只含主链字段；logs/pacs.log 存在并含服务启动记录，不含操作系统用户名"""
    import getpass
    from conftest import free_port
    cfg = PacsConfig(runtime_dir=tmp_path / "rt", port=free_port())
    cfg.save()
    svc = PacsService(cfg)
    svc.start(operator="pytest")
    keys = set(svc.status())
    svc.close()
    text = cfg.log_path.read_text(encoding="utf-8")
    actual(f"keys={sorted(keys)}；log 行数={len(text.splitlines())}")
    assert keys == {"ae_title", "host", "port", "running", "active_associations",
                    "max_associations", "patients", "studies", "series", "instances"}
    assert "[service] [-] Service started by pytest" in text
    user = getpass.getuser()
    assert not user or user not in text.replace(str(tmp_path), "")


def test_load_dataset_missing_file(pacs, ct_study, actual):
    """TC-U-SVC-2 | 目标: 取回时文件缺失按 I/O 错误处理 | 输入: 入库后删除库内文件，调用 load_dataset | 期望: 返回只含 SOP Class / Instance UID 的占位数据集，并记 ERROR 日志"""
    from conftest import log_lines, store_all
    store_all(pacs, "CT_SIM_1", ct_study[2][:1])
    uid = str(ct_study[1][0].SOPInstanceUID)
    row = pacs.svc.instance_row(uid)
    (pacs.svc.config.store_dir / row["rel_path"]).unlink()
    ds = pacs.svc.load_dataset(row)
    kws = sorted(e.keyword for e in ds)
    errs = log_lines(pacs.svc, "Cannot read stored file", uid, cat="store", level="ERROR")
    actual(f"placeholder={kws} error_lines={len(errs)}")
    assert kws == ["SOPClassUID", "SOPInstanceUID"] and errs
