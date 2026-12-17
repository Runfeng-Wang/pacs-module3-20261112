"""由 pytest junit XML 生成测试报告：编号 / 目标 / 输入 / 期望 / 实际 / 结论（课程 Week15 用例表格式）。

用法：python scripts/make_test_report.py docs/testing/logs/junit.xml docs/testing/test-report.md
“实际”一列只来自测试运行时用 record_property 记录的观测值，不是人工填写。
"""

from __future__ import annotations

import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

EVIDENCE = {
    "test_conformance": "E2", "test_gui_smoke": "E4", "test_gui_badges": "E4",
    "test_unit_badges": "E1", "test_unit_core": "E1",
    "test_docs_consistency": "E1",
}
# 当前生效的需求（2026-12-16：reduce-scope-week11-review 删除 R14–R18、R22、R23；add-dicom-comm-log 新增 R25–R28）
REQ_NAMES = {
    "R1": "已登记对端的连通性验证", "R2": "白名单准入与拒绝日志", "R3": "按角色授权服务",
    "R4": "白名单在线维护", "R5": "落盘并提交索引后才确认成功", "R6": "入库校验与层级一致性",
    "R7": "重复实例按哈希判定与 UID 冲突隔离", "R8": "患者—检查—序列—实例层级组织",
    "R9": "C-FIND 分层查询", "R10": "C-MOVE 推送到已登记目的地", "R11": "C-GET 在同一关联内取回",
    "R12": "并发接收与并发调阅", "R13": "传输中断只记日志", "R19": "重启持久化与启动对账",
    "R20": "精简后的管理控制台与命令行", "R21": "按成文接口文档可对接", "R24": "白名单状态徽章",
    "R25": "关联建立与协商的通信日志", "R26": "DIMSE 操作的通信日志", "R27": "日志级别开关与查看",
    "R28": "通信日志导出",
}


def esc(s: str) -> str:
    return (s or "").replace("|", "\\|").replace("\n", " ")


def parse_doc(doc: str) -> dict:
    parts = [p.strip() for p in doc.split("|")]
    out = {"id": parts[0] if parts else "", "goal": "", "input": "", "expect": ""}
    for p in parts[1:]:
        for key, label in (("goal", "目标"), ("input", "输入"), ("expect", "期望")):
            if p.startswith(label):
                out[key] = p.split(":", 1)[-1].split("：", 1)[-1].strip()
    return out


def req_of(tc: str) -> str:
    m = re.match(r"TC-(R\d+)", tc)
    if m:
        return m.group(1)
    if tc.startswith("TC-CC"):
        return "R12"
    return ""


def tool_versions() -> dict:
    v = {}
    try:
        import numpy, pydicom, pynetdicom  # noqa: E401
        from PyQt5.QtCore import PYQT_VERSION_STR, QT_VERSION_STR
        v.update(python=sys.version.split()[0], pydicom=pydicom.__version__,
                 pynetdicom=pynetdicom.__version__, numpy=numpy.__version__,
                 PyQt5=f"{PYQT_VERSION_STR} (Qt {QT_VERSION_STR})")
    except Exception as exc:  # noqa: BLE001
        v["error"] = str(exc)
    dcmtk = ROOT.parents[1] / "tools" / "dcmtk" / "dcmtk-3.7.1-win64-dynamic" / "bin" / "echoscu.exe"
    if dcmtk.exists():
        try:
            out = subprocess.run([str(dcmtk), "--version"], capture_output=True, text=True, timeout=20)
            v["DCMTK"] = out.stdout.splitlines()[0].strip("$ ")
        except Exception:  # noqa: BLE001
            v["DCMTK"] = "present"
    else:
        v["DCMTK"] = "不存在（E3 用例将被跳过）"
    return v


def redact_file(path: Path) -> None:
    """原始日志不保留本机用户目录、用户名与主机名（隐私）：替换为 %USERPROFILE% / %USERNAME% / (redacted)。"""
    if not path.exists():
        return
    text = path.read_text(encoding="utf-8", errors="replace")
    home = str(Path.home())
    for form in (home.replace("\\", "\\\\"), home, home.replace("\\", "/")):
        text = text.replace(form, "%USERPROFILE%")
    text = text.replace(f"pytest-of-{Path.home().name}", "pytest-of-%USERNAME%")
    text = re.sub(r'hostname="[^"]*"', 'hostname="(redacted)"', text)
    path.write_text(text, encoding="utf-8")


def main(junit: Path, out: Path) -> int:
    redact_file(junit)
    redact_file(junit.with_name("pytest-full.log"))
    tree = ET.parse(junit)
    cases = []
    for tc in tree.iter("testcase"):
        props = {p.get("name"): p.get("value") for p in tc.iter("property")}
        mod = tc.get("classname", "").split(".")[-1]
        status = "通过"
        detail = ""
        for tag, label in (("failure", "失败"), ("error", "错误"), ("skipped", "跳过")):
            el = tc.find(tag)
            if el is not None:
                status = label
                detail = (el.get("message") or "")[:200]
        d = parse_doc(props.get("doc", ""))
        name = tc.get("name", "")
        param = re.search(r"\[(.*)\]$", name)
        tcid = d["id"] + (f"[{param.group(1)}]" if param else "")
        ev = EVIDENCE.get(mod, "E2")
        if mod == "test_conformance" and "dcmtk" in name:
            ev = "E3"
        if mod == "test_comm_log" and d["id"].startswith("TC-U-LOG-") and d["id"] != "TC-U-LOG-1":
            ev = "E1"      # 解析 / 状态码映射的纯函数用例；TC-U-LOG-1 走真实 TCP + 命令行
        cases.append({"id": tcid, "goal": d["goal"], "input": d["input"], "expect": d["expect"],
                      "actual": props.get("actual", "") + (f"（{detail}）" if detail else ""),
                      "status": status, "time": float(tc.get("time", 0)), "module": mod,
                      "evidence": ev, "req": req_of(d["id"])})
    total = len(cases)
    by = defaultdict(int)
    for c in cases:
        by[c["status"]] += 1
    vers = tool_versions()
    L = [
        "# 测试报告（自动生成）",
        "",
        f"- 生成时间：{datetime.now().astimezone().isoformat(timespec='seconds')}",
        f"- 来源：`{junit.relative_to(ROOT).as_posix()}`（pytest junit XML），原始日志见 `docs/testing/logs/`",
        "- 环境：" + "；".join(f"{k} {v}" for k, v in vers.items()),
        f"- 结果：共 {total} 个用例；" + "，".join(f"{k} {v}" for k, v in sorted(by.items())),
        "",
        "**证据级别**：E1 = 单元 / 核心函数；E2 = pynetdicom 真实 TCP 回环（同一库两端）；"
        "E3 = DCMTK 3.7.1 独立实现回环；E4 = PyQt5 离屏自动化冒烟。"
        "**H（真人操作）只做了服务状态页的目视核对（2026-12-16，见 `docs/testing/human-gui-acceptance.md`）；X（跨组跨主机联调）未执行。**本报告的用例结论全部来自自动化测试。",
        "",
        "“实际”一列是测试运行时程序记录的观测值；“结论”取自 pytest 的判定。所有数据都是合成数据，对端都运行在 127.0.0.1。"
        "日志与本报告中的本机用户目录已替换为 `%USERPROFILE%`。",
        "",
        "范围：2026-12-16 按 week11 需求评审删除完整性核查、告警、审计（R14–R18、R22、R23），"
        "并新增 DICOM 通信日志（R25–R28）。精简前的测试记录保留在 `docs/testing/history/`。",
        "",
        "## 1. 系统测试（按需求编号）",
        "",
        "| 编号 | 目标 | 输入 | 期望 | 实际 | 结论 | 证据 |",
        "|---|---|---|---|---|---|---|",
    ]
    sys_cases = sorted([c for c in cases if c["req"]],
                       key=lambda c: (int(c["req"][1:]), c["id"]))
    for c in sys_cases:
        L.append(f"| {esc(c['id'])} | {esc(c['goal'])} | {esc(c['input'])} | {esc(c['expect'])} | "
                 f"{esc(c['actual'])} | {c['status']} | {c['evidence']} |")
    L += ["", "## 2. 核心函数测试与文档一致性", "",
          "| 编号 | 目标 | 输入 | 期望 | 实际 | 结论 | 证据 |", "|---|---|---|---|---|---|---|"]
    for c in sorted([c for c in cases if not c["req"]], key=lambda c: c["id"]):
        L.append(f"| {esc(c['id'])} | {esc(c['goal'])} | {esc(c['input'])} | {esc(c['expect'])} | "
                 f"{esc(c['actual'])} | {c['status']} | {c['evidence']} |")
    L += ["", "## 3. 需求覆盖矩阵（每条需求至少一正一反）", "",
          "| 需求 | 名称 | 正向用例 | 反向用例 | 全部通过 |", "|---|---|---|---|---|"]
    for r, nm in REQ_NAMES.items():
        cs = [c for c in cases if c["req"] == r]
        pos = [c["id"] for c in cs if re.search(r"-P\d", c["id"])]
        neg = [c["id"] for c in cs if re.search(r"-N\d", c["id"])]
        ok = bool(cs) and all(c["status"] == "通过" for c in cs) and pos and neg
        L.append(f"| {r} | {nm} | {', '.join(pos) or '—'} | {', '.join(neg) or '—'} | "
                 f"{'是' if ok else '否'} |")
    L += ["", "## 4. 未执行的验证（如实列出）", "",
          "- **H 真人 GUI 检查**：只做了一部分。2026-12-16 用户在真实窗口核对了服务状态页（10 项与预期一致，并反映文字观感欠佳，本期不改），记录见 `docs/testing/human-gui-acceptance.md`。其余三页与操作流程没有真人检查；离屏截图（`docs/evidence/screenshots/`）只证明页面能渲染数据，不代表可用性验收。",
          "- **X 跨组联调**：未执行。A / C 组的真实对端不存在；协议与模板见 `docs/interface/cross-group-integration-plan.md`。",
          "- **医院真实负载**：并发阈值是实验参数（TC-CC1-P1），不是医院 SLA。",
          "",
          "- **Orthanc 互通不在 pytest 内**：自动化测试的对端独立实现是 DCMTK 3.7.1（不依赖另行下载的程序）。"
          "以 Orthanc 1.13.1 为对端的 11 个场景（C-ECHO、关联拒绝、C-STORE、C-FIND、C-MOVE、C-GET）由 "
          "`scripts/run_comm_scenarios.py` 单独在本机回环中运行，结果与两端日志见提交包 `通信日志/场景索引.md`。",
          "",
          "## 5. 历史说明",
          "",
          "2026-11-12 的 Codex 独立复核针对的是精简前版本（含完整性核查与审计锚点），复核记录在 `docs/process/independent-review/`，"
          "当时的回归用例随相关功能在 2026-12-16 一并删除。复核前的测试记录保留在 `docs/testing/history/run1-before-independent-review/`。",
          ""]
    out.write_text("\n".join(L), encoding="utf-8")
    print(f"wrote {out}: {total} cases {dict(by)}")
    return 0 if by.get("失败", 0) == 0 and by.get("错误", 0) == 0 else 1


if __name__ == "__main__":
    j = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "docs" / "testing" / "logs" / "junit.xml"
    o = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "docs" / "testing" / "test-report.md"
    sys.exit(main(j.resolve(), o.resolve()))
