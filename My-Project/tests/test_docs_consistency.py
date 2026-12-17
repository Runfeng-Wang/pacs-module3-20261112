"""文档与代码一致性（课程 Week16 要求“文档与代码一致性检查”）。"""

import re
from pathlib import Path

from pacs_server import netserver, store
from pacs_server.dicomutil import IMPLEMENTATION_CLASS_UID, IMPLEMENTATION_VERSION_NAME

ROOT = Path(__file__).resolve().parents[1]
CS = (ROOT / "docs" / "interface" / "dicom-conformance-statement.md").read_text(encoding="utf-8")
APPX = (ROOT / "docs" / "interface" / "storage-sop-classes.md").read_text(encoding="utf-8")


def test_r21_n3_doc_status_codes_match_code(actual):
    """TC-R21-N3 | 目标: 文档与实现的状态码一致 | 输入: store.py / netserver.py 中的状态常量；一致性声明第 4 节表格；一致性声明全文 | 期望: 两者集合一致；文档中不再出现 0xA701、0xC011 以及审计、告警、完整性核查相关的说明"""
    section = CS.split("## 4. C-STORE")[1].split("## 5.")[0]
    doc_codes = {int(c, 16) for c in re.findall(r"^\| (0x[0-9A-F]{4}) \|", section, re.M)}
    code_codes = set(store.STATUS_TEXT) | {netserver.STATUS_NOT_AUTHORIZED}
    stale = [w for w in ("0xA701", "0xC011", "审计", "告警", "完整性核查") if w in CS]
    actual(f"doc={sorted(hex(c) for c in doc_codes)} code={sorted(hex(c) for c in code_codes)} stale_terms={stale}")
    assert doc_codes == code_codes
    assert stale == []


def test_doc_implementation_uid_and_storage_list(actual):
    """TC-DOC-2 | 目标: 实现 UID 与存储类附录和代码一致 | 输入: dicomutil 常量、netserver.STORAGE_UIDS、附录 A | 期望: 一致性声明写明的实现 UID / 版本名与代码相同；附录 A 的 UID 集合等于 B 实际支持的存储类"""
    appx_uids = set(re.findall(r"^\| \d+ \| ([0-9.]+) \|", APPX, re.M))
    actual(f"impl_uid_in_doc={str(IMPLEMENTATION_CLASS_UID) in CS} appendix={len(appx_uids)} code={len(netserver.STORAGE_UIDS)}")
    assert str(IMPLEMENTATION_CLASS_UID) in CS and IMPLEMENTATION_VERSION_NAME in CS
    assert appx_uids == netserver.STORAGE_UIDS


def test_doc_transfer_syntax_order(actual):
    """TC-DOC-3 | 目标: 文档中的传输语法顺序与代码一致 | 输入: 一致性声明 3.1 表格；netserver.STORAGE_TRANSFER_SYNTAXES | 期望: 顺序完全一致"""
    section = CS.split("### 3.1")[1].split("## 4.")[0]
    doc = re.findall(r"\| \d \| [^|]+ \| ([0-9.]+) \|", section)
    code = [str(t) for t in netserver.STORAGE_TRANSFER_SYNTAXES]
    actual(f"doc={doc}")
    assert doc == code


REQ_RE = re.compile(r"^### Requirement: (.+)$", re.M)
SCN_RE = re.compile(r"^#### Scenario: (TC-[A-Z0-9-]+)", re.M)


def _requirements(text: str) -> dict[str, set[str]]:
    """{需求标题: 场景编号集合}；只看 Requirement / Scenario 标题行。"""
    out, cur = {}, None
    for line in text.splitlines():
        m = REQ_RE.match(line)
        if m:
            cur = m.group(1).strip()
            out[cur] = set()
            continue
        if line.startswith("## "):
            cur = None
        m = SCN_RE.match(line)
        if m and cur is not None:
            out[cur].add(m.group(1))
    return out


def effective_requirements() -> dict[str, set[str]]:
    """主规格 + 仍在进行中的 change 的 delta（REMOVED 删除、ADDED / MODIFIED 覆盖），不含 archive/。"""
    reqs: dict[str, set[str]] = {}
    for p in sorted((ROOT / "openspec" / "specs").glob("*/spec.md")):
        reqs.update(_requirements(p.read_text(encoding="utf-8")))
    for p in sorted((ROOT / "openspec" / "changes").glob("*/specs/**/spec.md")):
        if "archive" in p.relative_to(ROOT / "openspec").parts:
            continue
        text = p.read_text(encoding="utf-8")
        for block in re.split(r"^(?=## )", text, flags=re.M):
            head = block.splitlines()[0] if block.strip() else ""
            parsed = _requirements(block)
            if head.startswith("## REMOVED"):
                for name in parsed:
                    reqs.pop(name, None)
            elif head.startswith(("## ADDED", "## MODIFIED")):
                reqs.update(parsed)
    return reqs


def test_spec_scenarios_match_tests(actual):
    """TC-DOC-4 | 目标: 当前生效的规格场景与自动化测试一一对应 | 输入: openspec/specs 主规格 + 进行中 change 的 delta（REMOVED 删除、ADDED / MODIFIED 覆盖）；tests/ 的 docstring 编号 | 期望: 每个生效场景都有同编号测试；每个 TC-R/CC 测试都对应一个生效场景；生效需求恰为 R1–R13、R19–R21、R24–R28"""
    reqs = effective_requirements()
    spec_ids = set().union(*reqs.values())
    test_ids = set()
    for p in (ROOT / "tests").glob("test_*.py"):
        test_ids |= set(re.findall(r'"""(TC-(?:R\d+|CC\d)-[PN]\d+)\b', p.read_text(encoding="utf-8")))
    r_numbers = sorted({int(m.group(1)) for name in reqs if (m := re.match(r"R(\d+) ", name))})
    expected = list(range(1, 14)) + [19, 20, 21, 24, 25, 26, 27, 28]
    actual(f"requirements={len(reqs)} R={r_numbers} spec={len(spec_ids)} tests={len(test_ids)} "
           f"spec_only={sorted(spec_ids - test_ids)} test_only={sorted(test_ids - spec_ids)}")
    assert spec_ids == test_ids
    assert r_numbers == expected
