"""逐个运行联调场景，导出每个场景的 DICOM 通信日志（2026-12-10 作业：不同联调场景的通信日志）。

用法（在 My-Project 目录下）：
    .venv\\Scripts\\python.exe scripts\\run_comm_scenarios.py --out <输出目录> [--dcmtk <DCMTK bin 目录>]
        [--orthanc <Orthanc.exe> | --no-orthanc]

做法：
- 在临时目录新建 runtime，进程内启动 PACS_B（127.0.0.1，随机端口），只用合成 DICOM；
- 对端优先用 DCMTK 3.7.1（独立实现，加 -v 输出它自己的通信日志）；DCMTK 做不到的场景
  （只提议 Deflated、C-GET 不协商 SCP 角色、占住关联）用本项目的 pynetdicom 模拟器，并记录其 pynetdicom 日志；
- 若有 Orthanc（默认找 work/tools/orthanc/1.13.1/Orthanc.exe），在临时目录以命令行启动一个 Orthanc
  （不安装为服务；HTTP 只绑定 127.0.0.1；打开日志开关 --verbose --trace-dicom --logfile=orthanc.log），
  通过它的 REST 接口让它作为对端发起 C-ECHO / C-STORE / C-FIND / C-MOVE / C-GET，并作为 C-MOVE 目的地接收；
  每个 Orthanc 场景同时保存 Orthanc 自己的日志片段与 REST 调用记录；
- 每个场景结束后等日志静止，再用 `pacs log export` 的同一函数按时间窗口导出服务器端日志；
- 期望写在脚本里（下表 SCENARIOS），“实际”与“结论”只来自本次运行的输出，自动判定；
- 生成 `场景索引.md`。全部对端都是本机运行，不是跨组联调。

不会写入任何本机绝对路径：DCMTK 与 Orthanc 都在临时工作目录内运行、只用相对文件名；
导出文件头的来源写作 runtime/logs/pacs.log；Orthanc 日志再做一次路径脱敏（临时目录、用户目录）。
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pydicom import dcmread  # noqa: E402
from pydicom.uid import CTImageStorage, DeflatedExplicitVRLittleEndian  # noqa: E402
from pynetdicom import AE  # noqa: E402
from pynetdicom.sop_class import Verification  # noqa: E402

from pacs_server.commlog import LogFilter, export_log, select  # noqa: E402
from pacs_server.config import PacsConfig  # noqa: E402
from pacs_server.service import PacsService  # noqa: E402
from pacs_server.sim import synth  # noqa: E402
from pacs_server.sim.scu import ModalitySim, WorkstationSim, identifier  # noqa: E402

DEFAULT_DCMTK = ROOT.parents[1] / "tools" / "dcmtk" / "dcmtk-3.7.1-win64-dynamic" / "bin"
DEFAULT_ORTHANC = ROOT.parents[1] / "tools" / "orthanc" / "1.13.1" / "Orthanc.exe"
OPERATOR = "scenario-script"
LOG_SOURCE = "<runtime>/logs/pacs.log"
ORTHANC_ARGS = ["--verbose", "--trace-dicom", "--logfile=orthanc.log", "orthanc.json"]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def redact_paths(text: str, *extra: Path) -> str:
    """去掉临时目录、用户目录与用户名（Orthanc 日志 / REST 记录写入提交目录前调用）。"""
    pairs = [(p, "<orthanc-work>") for p in extra]
    home = Path.home()
    pairs.append((home, "%USERPROFILE%"))
    for base, label in pairs:
        for form in {str(base), str(base).replace("\\", "/"), str(base).replace("\\", "\\\\")}:
            text = text.replace(form, label)
    user = os.environ.get("USERNAME") or home.name
    if user and len(user) >= 3:
        text = text.replace(f"pytest-of-{user}", "pytest-of-%USERNAME%")
    return text


class OrthancPeer:
    """在临时目录以命令行启动的 Orthanc（对端）。只做本机回环；HTTP 只绑定 127.0.0.1，不开远程访问。"""

    def __init__(self, exe: Path, workdir: Path):
        self.exe = exe
        self.dir = workdir
        self.dir.mkdir(parents=True)
        self.dicom_port, self.http_port = free_port(), free_port()
        self.log = self.dir / "orthanc.log"
        self.proc = None
        self.version = ""
        self.config: dict = {}

    def write_config(self, pacs_port: int):
        pacs = {"AET": "PACS_B", "Host": "127.0.0.1", "Port": pacs_port}
        self.config = {
            "Name": "ORTHANC_LOCAL_TEST",
            "StorageDirectory": "storage",
            "IndexDirectory": "storage",
            "HttpServerEnabled": True,
            "HttpPort": self.http_port,
            "HttpBindAddresses": ["127.0.0.1"],
            "RemoteAccessAllowed": False,
            "AuthenticationEnabled": False,
            "DicomServerEnabled": True,
            "DicomAet": "ORTHANC",
            "DicomPort": self.dicom_port,
            "Plugins": [],
            "StableAge": 600,
            "DicomModalities": {
                "pacs_b": pacs,
                "pacs_b_rogue": dict(pacs, LocalAet="ORTHANC_ROGUE"),
                "pacs_b_wrong_called": dict(pacs, AET="WRONG_AE"),
            },
        }
        (self.dir / "orthanc.json").write_text(json.dumps(self.config, indent=2, ensure_ascii=False),
                                               encoding="utf-8")

    def start(self, pacs_port: int, timeout=40.0):
        self.write_config(pacs_port)
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.proc = subprocess.Popen([str(self.exe), *ORTHANC_ARGS], cwd=self.dir, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, creationflags=flags)
        end = time.time() + timeout
        while time.time() < end:
            if self.proc.poll() is not None:
                raise RuntimeError(f"Orthanc 进程提前退出，退出码 {self.proc.returncode}")
            try:
                st, body = self._http("GET", "/system")
                if st == 200:
                    info = json.loads(body)
                    self.version = info.get("Version", "")
                    return info
            except OSError:
                pass
            time.sleep(0.2)
        raise RuntimeError("Orthanc 在超时时间内没有响应 /system")

    def _http(self, method, path, data=None, timeout=60):
        req = urllib.request.Request(f"http://127.0.0.1:{self.http_port}{path}", data=data, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")

    def call(self, log: list, method: str, path: str, body=None, raw: bytes | None = None, shown: str = ""):
        """调用 REST 并把请求/响应原样记入 log（列表），返回 (HTTP 状态码, 响应文本)。"""
        data = raw if raw is not None else (json.dumps(body).encode("utf-8") if body is not None else None)
        t0 = datetime.now()
        st, text = self._http(method, path, data)
        ms = (datetime.now() - t0).total_seconds() * 1000
        req = shown or (json.dumps(body, ensure_ascii=False) if body is not None else "")
        log.append(f"[{t0:%H:%M:%S.%f}"[:-3] + f"] >>> {method} {path}" + (f"\n{req}" if req else ""))
        log.append(f"<<< HTTP {st}（耗时 {ms:.0f} ms）\n{text.strip()}\n")
        return st, text

    def size(self) -> int:
        return self.log.stat().st_size if self.log.exists() else 0

    def segment(self, a: int, b: int) -> str:
        with open(self.log, "rb") as f:
            f.seek(a)
            data = f.read(max(0, b - a))
        return redact_paths(data.decode("utf-8", errors="replace"), self.dir)

    def stop(self):
        if not self.proc or self.proc.poll() is not None:
            return
        try:
            self._http("POST", "/tools/shutdown", b"{}", timeout=10)
            self.proc.wait(30)
        except Exception:  # noqa: BLE001
            self.proc.kill()
            self.proc.wait(10)


ORTHANC_SEG_HEADER = (
    "# Orthanc {ver} 通信日志片段（对端 Orthanc 自己写的日志，未改写）\n"
    "# 启动参数：Orthanc.exe " + " ".join(ORTHANC_ARGS) + "\n"
    "# 截取范围：本场景开始到结束时 orthanc.log 新增的内容（按文件字节位置截取）；仅把临时目录/用户目录替换为占位符\n"
    "# 行首格式：级别 I=INFO W=WARNING E=ERROR T=TRACE，月日 时:分:秒.微秒，线程名，源文件:行号]；"
    "T 行后的多行块是 --trace-dicom 输出的 A-ASSOCIATE 等 PDU 内容\n"
    "# ------------------------------------------------------------------\n"
)


@dataclass
class Scenario:
    key: str
    title: str
    peer: str                 # 对端工具
    action: str               # 操作说明
    expect: str               # 期望（人读）
    server_needles: list      # 每项是一组必须同时出现在同一行的文字
    run: callable = None
    client_needles: list = field(default_factory=list)   # 对端输出中应出现的文字（不区分大小写）
    absent: list = field(default_factory=list)            # 服务器日志中不应出现的文字组
    note: str = ""
    orthanc_needles: list = field(default_factory=list)   # Orthanc 日志片段中应出现的行（每组同一行）
    orthanc_absent: list = field(default_factory=list)    # Orthanc 日志片段中不应出现的文字组


class Runner:
    def __init__(self, out: Path, dcmtk: Path | None, orthanc: Path | None = None):
        self.out = out
        self.dcmtk = dcmtk if dcmtk and (dcmtk / "echoscu.exe").exists() else None
        self.tmp = Path(tempfile.mkdtemp(prefix="pacs-comm-scenarios-"))
        self.runtime = self.tmp / "runtime"
        self.work = self.tmp / "work"
        self.work.mkdir(parents=True)
        self.orthanc = OrthancPeer(orthanc, self.tmp / "orthanc") if orthanc and orthanc.exists() else None
        self.orthanc_error = ""
        self.ws_port, self.dcmtk_port = free_port(), free_port()
        cfg = PacsConfig(runtime_dir=self.runtime, port=free_port())
        cfg.dicom_log_level = "INFO"
        cfg.save()
        self.svc = PacsService(cfg)
        wl = self.svc.whitelist
        wl.add("DCMTK_CT", "127.0.0.1", ["STORE"], operator=OPERATOR, description="DCMTK storescu")
        wl.add("CT_SIM_1", "127.0.0.1", ["STORE"], operator=OPERATOR, description="pynetdicom 模拟 CT")
        wl.add("CT_SPOOF", "10.0.0.5", ["STORE"], operator=OPERATOR, description="登记地址与实际来源不符")
        wl.add("DISABLED_WS", "127.0.0.1", ["QUERY"], operator=OPERATOR, description="将被停用")
        wl.add("DCMTK_WS", "127.0.0.1", ["QUERY", "RETRIEVE", "MOVE_DEST"], port=self.dcmtk_port,
               operator=OPERATOR, description="DCMTK findscu/movescu/getscu")
        wl.add("WS_SIM_1", "127.0.0.1", ["QUERY", "RETRIEVE", "MOVE_DEST"], port=self.ws_port,
               operator=OPERATOR, description="pynetdicom 模拟工作站")
        wl.add("WS_SIM_2", "127.0.0.1", ["QUERY", "RETRIEVE"], operator=OPERATOR,
               description="pynetdicom 模拟工作站（C-GET）")
        if self.orthanc:
            wl.add("ORTHANC", "127.0.0.1", ["STORE", "QUERY", "RETRIEVE", "MOVE_DEST"],
                   port=self.orthanc.dicom_port, operator=OPERATOR, description="本机 Orthanc 1.13.1（命令行启动）")
        self.svc.start(operator=OPERATOR)
        self.host, self.port = "127.0.0.1", cfg.port
        self._make_data()
        self.results = []

    # ---------- 数据 ----------
    def _make_data(self):
        p1, p2 = synth.DEFAULT_PATIENTS[0], synth.DEFAULT_PATIENTS[1]
        self.study_ct = synth.SynthStudy(p1, "20261105", "093000", "ACC1001", "SYNTHETIC CT CHEST")
        self.study_ct2 = synth.SynthStudy(p1, "20261108", "141500", "ACC1002", "SYNTHETIC CT ABDOMEN")
        self.study_p2 = synth.SynthStudy(p2, "20261110", "101000", "ACC2001", "SYNTHETIC CT HEAD")
        self.ct = synth.ct_series(self.study_ct, 5, 64, 64)
        self.ct2 = synth.ct_series(self.study_ct2, 3, 64, 64)
        self.ct_p2 = synth.ct_series(self.study_p2, 2, 64, 64)
        self.in_ct = self.work / "in_ct"
        synth.write_datasets(self.ct, self.in_ct)
        synth.write_datasets(self.ct2, self.work / "in_ct2")
        synth.write_datasets(self.ct_p2, self.work / "in_p2")
        self.extra = synth.ct_series(synth.SynthStudy(p2, "20261111", description="SYNTHETIC CT EXTRA"), 3, 64, 64)
        synth.write_datasets(self.extra, self.work / "in_extra")
        # 同 UID、像素改动 1 个字节的冲突文件
        src = sorted((self.work / "in_extra").rglob("*.dcm"))[0]
        ds = dcmread(src)
        px = bytearray(ds.PixelData)
        px[0] ^= 0xFF
        ds.PixelData = bytes(px)
        (self.work / "in_conflict").mkdir()
        ds.save_as(self.work / "in_conflict" / "conflict.dcm", enforce_file_format=True)
        self.conflict_uid = str(ds.SOPInstanceUID)
        # 写盘失败场景用的文件（按文件名排序的第 3 个，UID 从文件读取）
        self.fail_file = self.files("in_extra")[2]
        self.fail_uid = str(dcmread(self.work / self.fail_file, stop_before_pixels=True).SOPInstanceUID)
        # Orthanc 场景专用：另一位合成患者的 4 张 CT（前 3 张正常存储，第 4 张用于写盘失败）
        self.study_orth = synth.SynthStudy(synth.DEFAULT_PATIENTS[2], "20261115", "083000", "ACC3001",
                                           "SYNTHETIC CT ORTHANC")
        synth.write_datasets(synth.ct_series(self.study_orth, 4, 64, 64), self.work / "in_orthanc")
        self.orth_files = self.files("in_orthanc")
        self.orth_uids = [str(dcmread(self.work / f, stop_before_pixels=True).SOPInstanceUID)
                          for f in self.orth_files]

    def files(self, sub: str) -> list[str]:
        """相对 work 目录的文件名（DCMTK 在 work 目录运行，日志里不出现绝对路径）。"""
        return [p.relative_to(self.work).as_posix() for p in sorted((self.work / sub).rglob("*.dcm"))]

    # ---------- 对端 ----------
    def dcmtk_run(self, tool: str, *args, timeout=120) -> tuple[int, str]:
        if not self.dcmtk:
            raise RuntimeError("DCMTK 不可用")
        cmd = [str(self.dcmtk / tool), *map(str, args)]
        shown = " ".join([tool, *map(str, args)])
        p = subprocess.run(cmd, cwd=self.work, capture_output=True, timeout=timeout)
        text = (p.stdout + p.stderr).decode("utf-8", errors="replace")
        return p.returncode, f"$ {shown}\n{text}\n[退出码 {p.returncode}]\n"

    def pynetdicom_client(self, fn) -> str:
        """运行模拟器操作，收集请求方线程的 pynetdicom 日志作为对端日志。"""
        lines: list[str] = []

        class H(logging.Handler):
            def emit(self, rec):
                if rec.threadName.startswith("RequestorThread") or rec.threadName == "MainThread":
                    lines.append(f"{datetime.fromtimestamp(rec.created):%H:%M:%S.%f}"[:-3]
                                 + f" {rec.levelname:<7} {rec.getMessage()}")
        lg = logging.getLogger("pynetdicom")
        old = lg.level
        h = H()
        lg.addHandler(h)
        lg.setLevel(logging.INFO)
        try:
            summary = fn()
        finally:
            lg.removeHandler(h)
            lg.setLevel(old)
        return "（pynetdicom 3.0.4 请求方日志，INFO 级）\n" + "\n".join(lines) + f"\n\n结果：{summary}\n"

    def settle(self, quiet=0.5, limit=8.0):
        """等 PACS_B 日志（以及运行中的 Orthanc 日志）都静止下来。"""
        paths = [self.svc.config.log_path]
        if self.orthanc and self.orthanc.proc and self.orthanc.proc.poll() is None:
            paths.append(self.orthanc.log)
        end = time.time() + limit
        last, stable = -1, time.time()
        while time.time() < end:
            size = sum(p.stat().st_size if p.exists() else 0 for p in paths)
            if size != last:
                last, stable = size, time.time()
            elif time.time() - stable >= quiet:
                return
            time.sleep(0.05)

    # ---------- 执行 ----------
    def run(self, idx: int, sc: Scenario):
        d = self.out / f"{idx:02d}-{sc.key}"
        d.mkdir(parents=True, exist_ok=True)
        is_orth = sc.peer.startswith("Orthanc")
        self.settle()
        o0 = self.orthanc.size() if is_orth else 0
        t0 = datetime.now()
        time.sleep(0.01)
        try:
            if is_orth and (not self.orthanc or self.orthanc_error):
                raise RuntimeError(self.orthanc_error or "Orthanc 不可用")
            client = sc.run(self)
        except Exception as exc:  # noqa: BLE001
            client = f"脚本执行异常：{type(exc).__name__}: {exc}\n"
        self.settle()
        t1 = datetime.now()
        flt = LogFilter(since=t0, until=t1, categories=None)
        server_file = d / "PACS_B-服务端通信日志.log"
        n = export_log(self.svc.log.files(), server_file, flt, fmt="log", source=LOG_SOURCE,
                       ae_title=self.svc.config.ae_title)
        if is_orth:
            client_name = "对端-Orthanc-REST调用.txt"
            client = redact_paths(client, self.orthanc.dir) if self.orthanc else client
        elif sc.peer.startswith("DCMTK"):
            client_name = "对端-DCMTK输出.txt"
        else:
            client_name = "对端-pynetdicom模拟器日志.txt"
        (d / client_name).write_text(client, encoding="utf-8")
        recs = [r.text for r in select(self.svc.log.files(), flt)]
        found, missing = [], []
        for group in sc.server_needles:
            hit = next((x for x in recs if all(g in x for g in group)), None)
            (found if hit else missing).append(hit or " + ".join(group))
        bad = [" + ".join(g) for g in sc.absent if any(all(s in x for s in g) for x in recs)]
        client_missing = [c for c in sc.client_needles if c.lower() not in client.lower()]
        o_found, o_missing, o_lines = [], [], 0
        if is_orth:
            seg = self.orthanc.segment(o0, self.orthanc.size()) if self.orthanc else ""
            o_lines = len(seg.splitlines())
            (d / "对端-Orthanc通信日志.log").write_text(
                ORTHANC_SEG_HEADER.format(ver=self.orthanc.version if self.orthanc else "?") + seg,
                encoding="utf-8")
            lines = seg.splitlines()
            for group in sc.orthanc_needles:
                hit = next((x for x in lines if all(g in x for g in group)), None)
                (o_found if hit else o_missing).append(hit or " + ".join(group))
            bad += ["Orthanc 日志：" + " + ".join(g) for g in sc.orthanc_absent
                    if any(all(s in x for s in g) for x in lines)]
        ok = not missing and not bad and not client_missing and not o_missing
        self.results.append(dict(idx=idx, sc=sc, dir=d.name, n=n, found=found, missing=missing,
                                 bad=bad, client_missing=client_missing, ok=ok,
                                 client_file=client_name, o_found=o_found, o_missing=o_missing,
                                 o_lines=o_lines))
        extra = f"，Orthanc 日志 {o_lines} 行" if is_orth else ""
        print(f"[{idx:02d}] {sc.title}: {'符合' if ok else '不符合'}（{n} 行{extra}）")


# ---------------- 场景 ----------------
def s_echo(r):
    return r.dcmtk_run("echoscu.exe", "-v", "-aet", "DCMTK_WS", "-aec", "PACS_B", r.host, r.port)[1]


def s_wrong_called(r):
    return r.dcmtk_run("echoscu.exe", "-v", "-aet", "DCMTK_WS", "-aec", "WRONG_AE", r.host, r.port)[1]


def s_unregistered(r):
    return r.dcmtk_run("echoscu.exe", "-v", "-aet", "ROGUE", "-aec", "PACS_B", r.host, r.port)[1]


def s_ip_mismatch(r):
    return r.dcmtk_run("echoscu.exe", "-v", "-aet", "CT_SPOOF", "-aec", "PACS_B", r.host, r.port)[1]


def s_disabled(r):
    r.svc.whitelist.set_enabled("DISABLED_WS", False, operator=OPERATOR)
    return r.dcmtk_run("echoscu.exe", "-v", "-aet", "DISABLED_WS", "-aec", "PACS_B", r.host, r.port)[1]


def s_store_ok(r):
    out = ""
    for sub in ("in_ct", "in_ct2", "in_p2"):
        out += r.dcmtk_run("storescu.exe", "-v", "-aet", "DCMTK_CT", "-aec", "PACS_B", r.host, r.port,
                           *r.files(sub))[1]
    return out


def s_store_ts_rejected(r):
    path = r.work / r.files("in_extra")[1]

    def go():
        res = ModalitySim("CT_SIM_1").send([path], r.host, r.port,
                                           transfer_syntaxes=[DeflatedExplicitVRLittleEndian])
        return (f"established={res.established} 发送状态={res.statuses}"
                f"（只提议 Deflated Explicit VR LE；SOP Instance UID={dcmread(path).SOPInstanceUID}）")
    return r.pynetdicom_client(go)


def s_store_write_fail(r):
    r.svc.config.fault_injection["fail_write"] = True
    try:
        return ("说明：本场景在服务器端开启故障注入 fail_write（模拟磁盘写失败），仅用于演示日志。\n"
                + r.dcmtk_run("storescu.exe", "-v", "-aet", "DCMTK_CT", "-aec", "PACS_B", r.host, r.port,
                              r.fail_file)[1])
    finally:
        r.svc.config.fault_injection.pop("fail_write", None)


def s_duplicate_conflict(r):
    first = r.files("in_extra")[0]
    out = r.dcmtk_run("storescu.exe", "-v", "-aet", "DCMTK_CT", "-aec", "PACS_B", r.host, r.port, first)[1]
    out += r.dcmtk_run("storescu.exe", "-v", "-aet", "DCMTK_CT", "-aec", "PACS_B", r.host, r.port, first)[1]
    out += r.dcmtk_run("storescu.exe", "-v", "-aet", "DCMTK_CT", "-aec", "PACS_B", r.host, r.port,
                       "in_conflict/conflict.dcm")[1]
    return out


def s_find_match(r):
    return r.dcmtk_run("findscu.exe", "-v", "-S", "-aet", "DCMTK_WS", "-aec", "PACS_B",
                       "-k", "QueryRetrieveLevel=STUDY", "-k", "PatientID=SYN0001", "-k", "StudyInstanceUID",
                       "-k", "StudyDate", "-k", "NumberOfStudyRelatedInstances", r.host, r.port)[1]


def s_find_zero(r):
    return r.dcmtk_run("findscu.exe", "-v", "-S", "-aet", "DCMTK_WS", "-aec", "PACS_B",
                       "-k", "QueryRetrieveLevel=STUDY", "-k", "PatientID=NOBODY", "-k", "StudyInstanceUID",
                       r.host, r.port)[1]


def s_find_invalid(r):
    return r.dcmtk_run("findscu.exe", "-v", "-S", "-aet", "DCMTK_WS", "-aec", "PACS_B",
                       "-k", "QueryRetrieveLevel=SERIES", "-k", "SeriesInstanceUID", "-k", "Modality",
                       r.host, r.port)[1]


def s_move_ok(r):
    (r.work / "recv_move").mkdir()
    return r.dcmtk_run("movescu.exe", "-v", "-S", "-aet", "DCMTK_WS", "-aem", "DCMTK_WS", "-aec", "PACS_B",
                       "+P", r.dcmtk_port, "-od", "recv_move", "-k", "QueryRetrieveLevel=STUDY",
                       "-k", f"StudyInstanceUID={r.study_ct.study_uid}", r.host, r.port, timeout=180)[1]


def s_move_unknown(r):
    return r.dcmtk_run("movescu.exe", "-v", "-S", "-aet", "DCMTK_WS", "-aem", "UNKNOWN_WS", "-aec", "PACS_B",
                       "-k", "QueryRetrieveLevel=STUDY", "-k", f"StudyInstanceUID={r.study_ct.study_uid}",
                       r.host, r.port)[1]


def s_get_ok(r):
    (r.work / "recv_get").mkdir()
    return r.dcmtk_run("getscu.exe", "-v", "-S", "-aet", "DCMTK_WS", "-aec", "PACS_B", "-od", "recv_get",
                       "-k", "QueryRetrieveLevel=STUDY", "-k", f"StudyInstanceUID={r.study_ct.study_uid}",
                       r.host, r.port, timeout=180)[1]


def s_get_no_role(r):
    def go():
        _, out = WorkstationSim("WS_SIM_2", 0).get(r.host, r.port, identifier(
            "STUDY", StudyInstanceUID=r.study_ct.study_uid), [CTImageStorage], role_for=[])
        return (f"final=0x{out['final']:04X} completed={out['completed']} failed={out['failed']} "
                f"failed_uids={len(out['failed_uids'])}（提议 CT Image Storage，但不协商 SCP 角色）")
    return r.pynetdicom_client(go)


def s_cancel(r):
    r.svc.config.test_pending_delay_s = 0.3
    try:
        return ("说明：为使取消可观察，脚本临时把测试节流参数 test_pending_delay_s 设为 0.3 s/条（生产为 0）。\n"
                + r.dcmtk_run("findscu.exe", "-v", "-S", "-aet", "DCMTK_WS", "-aec", "PACS_B", "--cancel", "1",
                              "-k", "QueryRetrieveLevel=IMAGE", "-k", f"StudyInstanceUID={r.study_ct.study_uid}",
                              "-k", f"SeriesInstanceUID={r.ct[0].SeriesInstanceUID}", "-k", "SOPInstanceUID",
                              r.host, r.port)[1])
    finally:
        r.svc.config.test_pending_delay_s = 0


def s_abort(r):
    return r.dcmtk_run("storescu.exe", "-v", "--abort", "-aet", "DCMTK_CT", "-aec", "PACS_B", r.host, r.port,
                       r.files("in_ct")[0])[1]


def s_limit(r):
    old_cfg, old_ae = r.svc.config.max_associations, r.svc.dicom.ae.maximum_associations
    r.svc.config.max_associations = 1
    r.svc.dicom.ae.maximum_associations = 1
    holder = None
    try:
        ae = AE(ae_title="WS_SIM_1")
        ae.add_requested_context(Verification)
        holder = ae.associate(r.host, r.port, ae_title="PACS_B")
        text = ("说明：脚本临时把 max_associations 设为 1，用 pynetdicom 的 WS_SIM_1 占住一个关联，"
                f"再用 DCMTK echoscu 请求第二个关联（占位关联已建立：{holder.is_established}）。\n")
        text += r.dcmtk_run("echoscu.exe", "-v", "-aet", "DCMTK_WS", "-aec", "PACS_B", r.host, r.port)[1]
        return text
    finally:
        if holder is not None and holder.is_established:
            holder.release()
        r.svc.config.max_associations = old_cfg
        r.svc.dicom.ae.maximum_associations = old_ae


def s_trace(r):
    r.svc.set_dicom_log_level("TRACE", operator=OPERATOR)
    try:
        out = r.dcmtk_run("findscu.exe", "-v", "-S", "-aet", "DCMTK_WS", "-aec", "PACS_B",
                          "-k", "QueryRetrieveLevel=STUDY", "-k", "PatientID=SYN0001", "-k", "StudyInstanceUID",
                          r.host, r.port)[1]
        (r.work / "recv_trace").mkdir()
        out += r.dcmtk_run("getscu.exe", "-v", "-S", "-aet", "DCMTK_WS", "-aec", "PACS_B", "-od", "recv_trace",
                           "-k", "QueryRetrieveLevel=STUDY", "-k", f"StudyInstanceUID={r.study_ct2.study_uid}",
                           r.host, r.port, timeout=180)[1]
        return out
    finally:
        r.svc.set_dicom_log_level("INFO", operator=OPERATOR)


# ---------------- Orthanc 场景：Orthanc 经自己的 REST 接口发起 DICOM 操作，PACS_B 为 SCP ----------------
def _rest_text(r, log: list, summary: str) -> str:
    head = (f"（对端 Orthanc {r.orthanc.version} 的 REST 调用记录：请求与响应原样记录；"
            "Orthanc 作为 DICOM 对端的每个动作都由这里的 REST 调用触发，DICOM 层面的细节见 对端-Orthanc通信日志.log）\n")
    return head + "\n".join(log) + f"\n结果：{summary}\n"


def _upload(r, log: list, files: list[str]) -> list[str]:
    ids = []
    for f in files:
        raw = (r.work / f).read_bytes()
        st, text = r.orthanc.call(log, "POST", "/instances", raw=raw,
                                  shown=f"<合成 DICOM 文件 {f}，{len(raw)} 字节，经 HTTP 上传到 Orthanc（不是 DICOM 通信）>")
        if st != 200:
            raise RuntimeError(f"上传到 Orthanc 失败：HTTP {st}")
        ids.append(json.loads(text)["ID"])
    return ids


def o_echo(r):
    log = []
    st, _ = r.orthanc.call(log, "POST", "/modalities/pacs_b/echo", {})
    return _rest_text(r, log, f"HTTP {st}")


def o_rogue(r):
    log = []
    st, _ = r.orthanc.call(log, "POST", "/modalities/pacs_b_rogue/echo", {})
    return _rest_text(r, log, f"HTTP {st}（该 modality 条目配置 LocalAet=ORTHANC_ROGUE，即 Orthanc 以未登记的 AE 发起关联）")


def o_wrong_called(r):
    log = []
    st, _ = r.orthanc.call(log, "POST", "/modalities/pacs_b_wrong_called/echo", {})
    return _rest_text(r, log, f"HTTP {st}（该 modality 条目把对端 AET 配成 WRONG_AE，即被叫 AE 错误）")


def o_store(r):
    log = []
    ids = _upload(r, log, r.orth_files[:3])
    st, text = r.orthanc.call(log, "POST", "/modalities/pacs_b/store", {"Resources": ids, "Synchronous": True})
    return _rest_text(r, log, f"HTTP {st}")


def o_store_fail(r):
    log = []
    ids = _upload(r, log, r.orth_files[3:4])
    r.svc.config.fault_injection["fail_write"] = True
    try:
        st, _ = r.orthanc.call(log, "POST", "/modalities/pacs_b/store", {"Resources": ids, "Synchronous": True})
    finally:
        r.svc.config.fault_injection.pop("fail_write", None)
    return ("说明：本场景在 PACS_B 端开启故障注入 fail_write（模拟磁盘写失败），仅用于演示日志。\n"
            + _rest_text(r, log, f"HTTP {st}"))


def _o_find(r, level: str, query: dict) -> str:
    log = []
    st, text = r.orthanc.call(log, "POST", "/modalities/pacs_b/query", {"Level": level, "Query": query})
    if st != 200:
        return _rest_text(r, log, f"HTTP {st}（Orthanc 报告 C-FIND 失败，没有生成查询结果）")
    qid = json.loads(text)["ID"]
    st2, ans = r.orthanc.call(log, "GET", f"/queries/{qid}/answers?expand&simplify")
    n = len(json.loads(ans)) if st2 == 200 else -1
    return _rest_text(r, log, f"HTTP {st}；应答数={n}")


def o_find_match(r):
    return _o_find(r, "Study", {"PatientID": "SYN0001"})


def o_find_zero(r):
    return _o_find(r, "Study", {"PatientID": "NOBODY"})


def o_find_invalid(r):
    return _o_find(r, "Series", {"Modality": "CT"})


def _o_move(r, target: str, study_uid: str) -> tuple[int, list]:
    log = []
    st, _ = r.orthanc.call(log, "POST", "/modalities/pacs_b/move",
                           {"Level": "Study", "Resources": [{"StudyInstanceUID": study_uid}],
                            "TargetAet": target, "Synchronous": True})
    return st, log


def o_move_ok(r):
    uid = r.study_ct2.study_uid
    st, log = _o_move(r, "ORTHANC", uid)
    time.sleep(0.5)
    st2, text = r.orthanc.call(log, "POST", "/tools/find", {"Level": "Study", "Query": {"StudyInstanceUID": uid}})
    ids = json.loads(text) if st2 == 200 else []
    count = 0
    if ids:
        _, inst = r.orthanc.call(log, "GET", f"/studies/{ids[0]}/instances")
        count = len(json.loads(inst))
    return _rest_text(r, log, f"C-MOVE 请求 HTTP {st}；Orthanc 中该检查的实例数={count}"
                              "（移动前 Orthanc 没有这个检查，实例是 PACS_B 外连推送过来的）")


def o_move_unknown(r):
    st, log = _o_move(r, "UNKNOWN_WS", r.study_ct2.study_uid)
    return _rest_text(r, log, f"HTTP {st}")


def o_get(r):
    log = []
    st, text = r.orthanc.call(log, "POST", "/modalities/pacs_b/get",
                              {"Level": "Study", "Resources": [{"StudyInstanceUID": r.study_p2.study_uid}],
                               "Synchronous": True})
    n = -1
    if st == 200:
        n = sum(len(d.get("ReceivedInstancesIds", [])) for d in json.loads(text).get("Details", []))
    return _rest_text(r, log, f"HTTP {st}；取回实例数={n}")


def orthanc_scenarios(r: Runner) -> list[Scenario]:
    U = r.orth_uids
    big = ("Orthanc 作为存储 SCU 时为约 120 种存储类各提议一个表示上下文，PACS_B 在 INFO 级逐个记录接受结果，"
           "Orthanc 的 --trace-dicom 也会把整个 A-ASSOCIATE-RQ/AC 打印出来，所以两边日志都较长；下面只摘录与期望对应的行。")
    P = "Orthanc 1.13.1（REST 触发）"
    return [
        Scenario("Orthanc-C-ECHO成功", "Orthanc → PACS_B：C-ECHO 连通", P,
                 "POST /modalities/pacs_b/echo（Orthanc 以 AE ORTHANC 呼叫 PACS_B）",
                 "PACS_B 接受关联、C-ECHO 0x0000；Orthanc 日志有 A-ASSOCIATE-RQ/AC 与接受的传输语法", [
                     ("Association accepted", "ORTHANC (127.0.0.1", "-> PACS_B"),
                     ("Received C-ECHO-RQ", "ORTHANC@"),
                     ("Sent C-ECHO-RSP", "ORTHANC@", "status=0x0000 (Success)", "elapsed"),
                     ("Association released", "ORTHANC", "duration")], o_echo,
                 client_needles=["HTTP 200"],
                 orthanc_needles=[("Opening a DICOM SCU connection", 'from AET "ORTHANC" to AET "PACS_B"'),
                                  ("BEGIN A-ASSOCIATE-AC",), ("Responding Application Name: PACS_B",),
                                  ("Accepted Transfer Syntax:",), ("Closing DICOM association",)]),
        Scenario("拒绝-Orthanc未登记AE", "Orthanc 以未登记 AE 呼叫：被拒", P,
                 "POST /modalities/pacs_b_rogue/echo（LocalAet=ORTHANC_ROGUE）",
                 "PACS_B：A-ASSOCIATE-RJ (1,1,3) UNREGISTERED_PEER；Orthanc：Association Rejected / Calling AE Title Not Recognized", [
                     ("WARNING", "Association rejected", "ORTHANC_ROGUE", "result=1", "reason=3", "UNREGISTERED_PEER")],
                 o_rogue, client_needles=["HTTP 500", "DUL Association Rejected"],
                 orthanc_needles=[('from AET "ORTHANC_ROGUE" to AET "PACS_B"',),
                                  ("Result: Rejected Permanent, Source: Service User",),
                                  ("Reason: Calling AE Title Not Recognized",), ("OrthancException", "DUL Association Rejected")]),
        Scenario("拒绝-Orthanc被叫AE错误", "Orthanc 呼叫错误的被叫 AE：被拒", P,
                 "POST /modalities/pacs_b_wrong_called/echo（对端 AET 配成 WRONG_AE）",
                 "PACS_B：A-ASSOCIATE-RJ (1,1,7) WRONG_CALLED_AE；Orthanc：Called AE Title Not Recognized", [
                     ("WARNING", "Association rejected", "ORTHANC", "WRONG_AE", "reason=7", "WRONG_CALLED_AE")],
                 o_wrong_called, client_needles=["HTTP 500", "DUL Association Rejected"],
                 orthanc_needles=[('to AET "WRONG_AE"',), ("Reason: Called AE Title Not Recognized",),
                                  ("OrthancException", "DUL Association Rejected")]),
        Scenario("存储-Orthanc-C-STORE成功", "Orthanc → PACS_B：C-STORE 入库", P,
                 "把 3 张合成 CT 经 HTTP 上传到 Orthanc，再 POST /modalities/pacs_b/store",
                 "每张 C-STORE-RQ 带 SOP Class / 实例 UID / 传输语法，RSP 0x0000，store 类别记录落盘；Orthanc 记录 Sent instance 与 DIMSE Status 0x0000", [
                     ("Association accepted", "ORTHANC (127.0.0.1", "-> PACS_B"),
                     ("Received C-STORE-RQ", "ORTHANC@", "SOP Class=CT Image Storage",
                      f"SOP Instance UID={U[0]}", "Transfer Syntax="),
                     ("Sent C-STORE-RSP", "ORTHANC@", "status=0x0000"),
                     ("[store]", "Stored", U[0]),
                     ("Association released", "ORTHANC", "3 operation(s)")], o_store,
                 client_needles=['"InstancesCount" : 3', '"FailedInstancesCount" : 0'],
                 orthanc_needles=[("Negotiating DICOM association with PACS_B",), ("Performing C-Store",),
                                  ("Found an accepted presentation context",), ("Message Type", "C-STORE RSP"),
                                  ("DIMSE Status", "0x0000: Success"), ("Sent instance",)], note=big),
        Scenario("存储失败-Orthanc收到存储失败", "Orthanc → PACS_B：C-STORE 失败（接收端返回存储失败）", P,
                 "PACS_B 开启故障注入 fail_write 后，Orthanc 发送第 4 张合成 CT",
                 "PACS_B：ERROR 的 C-STORE-RSP 0xA700 + ErrorComment，store 类别给出原因；Orthanc：DIMSE Status 0xa700，REST 返回 500", [
                     ("Received C-STORE-RQ", "ORTHANC@", f"SOP Instance UID={U[3]}"),
                     ("ERROR", "Sent C-STORE-RSP", "status=0xA700", "ErrorComment="),
                     ("ERROR", "[store]", "Storage write failed", U[3])], o_store_fail,
                 client_needles=["HTTP 500", "DIMSE status 0xA700"],
                 orthanc_needles=[("DIMSE Status", "0xa700: Refused: Out of resources"),
                                  ("OrthancException", 'C-STORE SCU to AET "PACS_B" has failed with DIMSE status 0xA700')],
                 note="写盘失败由 PACS_B 端故障注入 fail_write 模拟，不是真实磁盘故障。" + big),
        Scenario("查询-Orthanc有匹配", "Orthanc → PACS_B：C-FIND 有匹配", P,
                 "POST /modalities/pacs_b/query（Study 级，PatientID=SYN0001）",
                 "PACS_B：最终 0x0000 matches=2；Orthanc：Pending 0xff00 与最终 0x0000，REST 应答数 2", [
                     ("Rejected context", "ORTHANC@", "Modality Worklist Information Model - FIND",
                      "abstract syntax not supported (3)"),
                     ("Received C-FIND-RQ", "ORTHANC@", "level=STUDY", "PatientID=SYN0001"),
                     ("Sent C-FIND-RSP", "ORTHANC@", "status=0x0000 (Success)", "matches=2")], o_find_match,
                 client_needles=["应答数=2"],
                 orthanc_needles=[("Message Type", "C-FIND RQ"),
                                  ("DIMSE Status", "0xff00: Pending: Matches are continuing"),
                                  ("DIMSE Status", "0x0000: Success: Matching is complete")],
                 note="Orthanc 查询时会同时提议 Modality Worklist FIND，PACS_B 不支持工作列表，所以逐条记录了该上下文被拒（不影响 Study Root FIND）。"),
        Scenario("查询-Orthanc成功但无匹配", "Orthanc → PACS_B：C-FIND 无结果 ①：成功但无匹配", P,
                 "POST /modalities/pacs_b/query（Study 级，PatientID=NOBODY）",
                 "PACS_B：INFO 最终 0x0000 matches=0；Orthanc：只有最终 0x0000、没有 Pending，REST 200 且应答数 0", [
                     ("Received C-FIND-RQ", "ORTHANC@", "level=STUDY", "PatientID=NOBODY"),
                     ("INFO", "Sent C-FIND-RSP", "ORTHANC@", "status=0x0000 (Success)", "matches=0")], o_find_zero,
                 client_needles=["HTTP 200", "应答数=0"],
                 orthanc_needles=[("DIMSE Status", "0x0000: Success: Matching is complete")],
                 orthanc_absent=[("Pending: Matches are continuing",), ("failed with DIMSE status",)]),
        Scenario("查询失败-Orthanc缺上层唯一键", "Orthanc → PACS_B：C-FIND 无结果 ②：查询失败", P,
                 "POST /modalities/pacs_b/query（Series 级，只给 Modality=CT，不给 StudyInstanceUID）",
                 "PACS_B：WARNING 0xA900 + ErrorComment + reason，无 matches；Orthanc：DIMSE Status 0xa900，REST 500", [
                     ("Received C-FIND-RQ", "ORTHANC@", "level=SERIES"),
                     ("WARNING", "Sent C-FIND-RSP", "ORTHANC@", "status=0xA900", "ErrorComment=", "reason:")],
                 o_find_invalid, absent=[("Sent C-FIND-RSP", "matches=")],
                 client_needles=["HTTP 500", "0xA900"],
                 orthanc_needles=[("DIMSE Status", "0xa900: Error: Data Set does not match SOP Class"),
                                  ("OrthancException", 'C-FIND SCU to AET "PACS_B" has failed with DIMSE status 0xA900')]),
        Scenario("调阅-Orthanc-C-MOVE到ORTHANC", "Orthanc 发起 C-MOVE，PACS_B 外连推送给 Orthanc", P,
                 "POST /modalities/pacs_b/move（Study 级，TargetAet=ORTHANC，3 张的检查）",
                 "PACS_B：请求行含目的地，出站关联到 Orthanc 的登记端口，最终 0x0000 completed=3；"
                 "Orthanc：作为存储 SCP 收到 PACS_B 的关联与 3 次 Incoming Store", [
                     ("Received C-MOVE-RQ", "ORTHANC@", "destination=ORTHANC"),
                     ("Outbound association accepted", f"PACS_B -> ORTHANC (127.0.0.1:{r.orthanc.dicom_port})"),
                     ("Sent C-MOVE-RSP", "ORTHANC@", "status=0x0000", "completed=3", "failed=0"),
                     ("Outbound association released", "ORTHANC")], o_move_ok,
                 client_needles=["Orthanc 中该检查的实例数=3"],
                 orthanc_needles=[("New DicomMoveScu job",),
                                  ("Association Received from AET PACS_B on IP 127.0.0.1",),
                                  ("Incoming Store request from AET PACS_B on IP 127.0.0.1",),
                                  ("Association Release with AET PACS_B",),
                                  ("DIMSE Status", "0x0000: Success: Sub-operations complete - No failures or warnings")]),
        Scenario("调阅失败-Orthanc-C-MOVE目的地未登记", "Orthanc 发起 C-MOVE 到未登记目的地", P,
                 "POST /modalities/pacs_b/move（TargetAet=UNKNOWN_WS）",
                 "PACS_B：WARNING 目的地被拒且未外连，最终 0xA801；Orthanc：DIMSE Status 0xa801，没有收到任何关联", [
                     ("WARNING", "C-MOVE destination UNKNOWN_WS refused", "requested by ORTHANC",
                      "no outbound association was made"),
                     ("Sent C-MOVE-RSP", "ORTHANC@", "status=0xA801")], o_move_unknown,
                 absent=[("Outbound association",)], client_needles=["HTTP 500", "0xA801"],
                 orthanc_needles=[("DIMSE Status", "0xa801: Refused: Move Destination unknown"),
                                  ("OrthancException", 'C-MOVE SCU to AET "PACS_B" has failed with DIMSE status 0xA801')],
                 orthanc_absent=[("Association Received from AET PACS_B",)]),
        Scenario("调阅-Orthanc-C-GET", "Orthanc 发起 C-GET（同一关联取回）", P,
                 "POST /modalities/pacs_b/get（Study 级，2 张的检查）",
                 "PACS_B：最终 0x0000 completed=2；Orthanc：在同一关联内收到并保存 2 个实例，REST 取回实例数 2", [
                     ("Received C-GET-RQ", "ORTHANC@", "level=STUDY"),
                     ("Sent C-GET-RSP", "ORTHANC@", "status=0x0000", "completed=2", "failed=0")], o_get,
                 client_needles=["HTTP 200", "取回实例数=2"],
                 orthanc_needles=[("New DicomGetScu job",), ("Message Type", "C-GET RSP"),
                                  ("New instance stored",), ("Job has completed with success",)],
                 note="Orthanc 的 C-GET 为各存储类提议上下文并请求 SCP 角色，PACS_B 逐个记录协商结果，所以导出行数较多。"),
    ]


def scenarios(r: Runner) -> list[Scenario]:
    U = r.conflict_uid
    return [
        Scenario("连通-C-ECHO成功", "C-ECHO 连通", "DCMTK echoscu", "DCMTK_WS 向 PACS_B 发 C-ECHO",
                 "关联接受并记录协商结果；C-ECHO 状态 0x0000", [
                     ("Association accepted", "DCMTK_WS", "-> PACS_B"),
                     ("Accepted context", "Verification SOP Class"),
                     ("Received C-ECHO-RQ",), ("Sent C-ECHO-RSP", "status=0x0000 (Success)", "elapsed"),
                     ("Association released", "duration")], s_echo),
        Scenario("拒绝-被叫AE错误", "被叫 AE 错误", "DCMTK echoscu", "DCMTK_WS 以被叫 AE WRONG_AE 请求关联",
                 "A-ASSOCIATE-RJ (1,1,7)；WARNING 记录拒绝码与 WRONG_CALLED_AE", [
                     ("Association rejected", "DCMTK_WS", "WRONG_AE", "result=1", "reason=7", "WRONG_CALLED_AE")],
                 s_wrong_called, client_needles=["Rejected"]),
        Scenario("拒绝-未登记AE", "未登记设备", "DCMTK echoscu", "未登记的 ROGUE 请求关联",
                 "A-ASSOCIATE-RJ (1,1,3)；WARNING 记录“未登记”", [
                     ("Association rejected", "ROGUE", "result=1", "source=1", "reason=3", "UNREGISTERED_PEER",
                      "未登记")], s_unregistered, client_needles=["Rejected"]),
        Scenario("拒绝-来源IP不符", "来源 IP 与登记不符", "DCMTK echoscu",
                 "CT_SPOOF 登记地址为 10.0.0.5，实际从 127.0.0.1 连接",
                 "A-ASSOCIATE-RJ (1,1,3)；WARNING 记录 PEER_ADDRESS_MISMATCH", [
                     ("Association rejected", "CT_SPOOF", "reason=3", "PEER_ADDRESS_MISMATCH")],
                 s_ip_mismatch, client_needles=["Rejected"]),
        Scenario("拒绝-条目已停用", "白名单条目已停用", "DCMTK echoscu", "停用 DISABLED_WS 后它请求关联",
                 "admin 日志记录停用；A-ASSOCIATE-RJ (1,1,3)，WARNING 记录 PEER_DISABLED", [
                     ("Whitelist entry updated", "DISABLED_WS", "enabled: True -> False"),
                     ("Association rejected", "DISABLED_WS", "PEER_DISABLED")], s_disabled,
                 client_needles=["Rejected"]),
        Scenario("存储-C-STORE成功", "C-STORE 入库成功", "DCMTK storescu",
                 "DCMTK_CT 发送 3 个检查共 10 张合成 CT（3 个关联）",
                 "每张 C-STORE-RQ 记录 SOP Class、实例 UID、传输语法；C-STORE-RSP 0x0000；store 类别记录落盘", [
                     ("Accepted context", "CT Image Storage", "TS="),
                     ("Received C-STORE-RQ", "SOP Class=CT Image Storage", f"SOP Instance UID={r.ct[0].SOPInstanceUID}",
                      "Transfer Syntax="),
                     ("Sent C-STORE-RSP", "status=0x0000"),
                     ("[store]", "Stored", r.ct[0].SOPInstanceUID)], s_store_ok,
                 note="DCMTK storescu 默认为约 128 种存储类各提议一个表示上下文，PACS_B 在 INFO 级逐个记录接受结果，所以导出行数较多；下面只摘录与期望对应的行。"),
        Scenario("存储失败-传输语法未获接受", "C-STORE 失败 ①：传输语法未获接受", "pynetdicom 模拟器",
                 "CT_SIM_1 只以 Deflated Explicit VR LE 提议 CT Image Storage，再尝试发送 1 张",
                 "Rejected context 记录 transfer syntax(es) not supported 与提议的语法；没有 C-STORE-RQ", [
                     ("Association accepted", "CT_SIM_1", "contexts accepted 0/1"),
                     ("Rejected context", "CT Image Storage", "transfer syntax(es) not supported (4)",
                      "Deflated Explicit VR Little Endian"),
                     ("No presentation context accepted", "CT_SIM_1")], s_store_ts_rejected,
                 absent=[("C-STORE-RQ",)]),
        Scenario("存储失败-接收端写盘失败", "C-STORE 失败 ②：接收端返回存储失败", "DCMTK storescu",
                 "服务器开启故障注入 fail_write 后，DCMTK_CT 发送 1 张 CT",
                 "C-STORE-RQ 带实例 UID；ERROR 的 C-STORE-RSP 带 0xA700 与 ErrorComment；同关联号有 store 类别的失败原因", [
                     ("Received C-STORE-RQ", f"SOP Instance UID={r.fail_uid}"),
                     ("ERROR", "Sent C-STORE-RSP", "status=0xA700", "ErrorComment="),
                     ("ERROR", "[store]", "Storage write failed", r.fail_uid)],
                 s_store_write_fail, note="写盘失败由服务器端故障注入 fail_write 模拟（日志中注明 fault injection），不是真实磁盘故障。" + "DCMTK storescu 默认为约 128 种存储类各提议一个表示上下文，PACS_B 在 INFO 级逐个记录接受结果，所以导出行数较多；下面只摘录与期望对应的行。"),
        Scenario("存储-重复发送与同UID冲突", "重复发送与同 UID 内容冲突", "DCMTK storescu",
                 "同一文件发送两次，再发送同 UID、像素改动 1 字节的文件",
                 "重复发送 0x0000（store 记 Duplicate）；冲突 0xC010（WARNING，含 ErrorComment，新数据隔离）", [
                     ("[store]", "Duplicate of stored instance", U),
                     ("WARNING", "Sent C-STORE-RSP", "status=0xC010", "ErrorComment="),
                     ("[store]", U, "quarantined")], s_duplicate_conflict,
                 note="DCMTK storescu 默认为约 128 种存储类各提议一个表示上下文，PACS_B 在 INFO 级逐个记录接受结果，所以导出行数较多；下面只摘录与期望对应的行。"),
        Scenario("查询-有匹配", "C-FIND 有匹配", "DCMTK findscu", "STUDY 级 PatientID=SYN0001",
                 "请求行记录级别与查询键；最终 0x0000，matches=2", [
                     ("Received C-FIND-RQ", "level=STUDY", "PatientID=SYN0001"),
                     ("Sent C-FIND-RSP", "status=0x0000 (Success)", "matches=2")], s_find_match),
        Scenario("查询-成功但无匹配", "C-FIND 无结果 ①：查询成功但无匹配", "DCMTK findscu",
                 "STUDY 级 PatientID=NOBODY", "最终 0x0000 (Success)，matches=0", [
                     ("Received C-FIND-RQ", "level=STUDY", "PatientID=NOBODY"),
                     ("INFO", "Sent C-FIND-RSP", "status=0x0000 (Success)", "matches=0")], s_find_zero),
        Scenario("查询失败-缺上层唯一键", "C-FIND 无结果 ②：查询失败", "DCMTK findscu",
                 "SERIES 级查询，不给 StudyInstanceUID",
                 "WARNING 的 C-FIND-RSP：0xA900、ErrorComment 与失败原因，不含 matches", [
                     ("Received C-FIND-RQ", "level=SERIES"),
                     ("WARNING", "Sent C-FIND-RSP", "status=0xA900", "ErrorComment=", "reason:")],
                 s_find_invalid, absent=[("Sent C-FIND-RSP", "matches=")]),
        Scenario("调阅-C-MOVE成功", "C-MOVE 推送成功", "DCMTK movescu",
                 "DCMTK_WS 请求把 5 张的检查 C-MOVE 到 DCMTK_WS（movescu 自带存储 SCP）",
                 "请求行含目的地；出站关联已建立（含登记的地址端口）；最终 0x0000，completed=5 failed=0", [
                     ("Received C-MOVE-RQ", "destination=DCMTK_WS"),
                     ("Outbound association accepted", f"DCMTK_WS (127.0.0.1:{r.dcmtk_port})"),
                     ("Sent C-MOVE-RSP", "status=0x0000", "completed=5", "failed=0"),
                     ("Outbound association released",)], s_move_ok),
        Scenario("调阅失败-C-MOVE目的地未登记", "C-MOVE 目的地未登记", "DCMTK movescu",
                 "DCMTK_WS 请求 C-MOVE 到未登记的 UNKNOWN_WS",
                 "WARNING 记录目的地被拒且未外连；最终 0xA801", [
                     ("WARNING", "C-MOVE destination UNKNOWN_WS refused", "no outbound association was made"),
                     ("Sent C-MOVE-RSP", "status=0xA801")], s_move_unknown,
                 absent=[("Outbound association",)]),
        Scenario("调阅-C-GET成功", "C-GET 同关联取回成功", "DCMTK getscu",
                 "DCMTK_WS 以 C-GET 取回 5 张的检查", "最终 0x0000，completed=5", [
                     ("Received C-GET-RQ", "level=STUDY"),
                     ("Sent C-GET-RSP", "status=0x0000", "completed=5", "failed=0")], s_get_ok,
                 note="getscu 为各存储类提议上下文并协商 SCP 角色，PACS_B 逐个记录协商结果，所以导出行数较多。"),
        Scenario("调阅失败-C-GET未协商SCP角色", "C-GET 子操作全部失败", "pynetdicom 模拟器",
                 "WS_SIM_2 C-GET，提议 CT Image Storage 但不协商 SCP 角色",
                 "WARNING 的 C-GET-RSP：0xA702，failed=5，列出失败实例 UID", [
                     ("WARNING", "Sent C-GET-RSP", "status=0xA702", "failed=5", "failed SOP Instance UIDs=")],
                 s_get_no_role),
        Scenario("查询取消-C-CANCEL", "C-FIND 中途取消", "DCMTK findscu",
                 "IMAGE 级查询 5 个实例，收到第 1 个响应后发 C-CANCEL",
                 "记录 C-CANCEL-RQ；最终 0xFE00（WARNING）", [
                     ("Received C-CANCEL-RQ",), ("WARNING", "Sent C-FIND-RSP", "status=0xFE00")], s_cancel),
        Scenario("关联中止-A-ABORT", "对端发送后中止关联", "DCMTK storescu",
                 "DCMTK_CT 发送 1 张已入库的 CT 后以 A-ABORT 结束（--abort）",
                 "C-STORE 0x0000（重复发送）；INFO 记录 Association aborted 与持续时间", [
                     ("Sent C-STORE-RSP", "status=0x0000"),
                     ("INFO", "Association aborted", "DCMTK_CT", "duration")], s_abort,
                 note="DCMTK storescu 默认为约 128 种存储类各提议一个表示上下文，PACS_B 在 INFO 级逐个记录接受结果，所以导出行数较多；下面只摘录与期望对应的行。"),
        Scenario("拒绝-超过关联上限", "超过关联上限（临时拒绝）", "DCMTK echoscu + pynetdicom",
                 "max_associations=1，占住一个关联后再请求第二个",
                 "A-ASSOCIATE-RJ (2,3,2)；WARNING 记录 local-limit-exceeded 与 max_associations=1", [
                     ("WARNING", "Association rejected", "DCMTK_WS", "result=2", "source=3",
                      "reason=2 (local-limit-exceeded)", "max_associations=1")], s_limit,
                 client_needles=["Rejected"]),
        Scenario("TRACE级别-查询与取回细节", "TRACE 级别的细节记录", "DCMTK findscu + getscu",
                 "运行中把 dicom 日志级别切到 TRACE，做一次 C-FIND（2 个匹配）和 C-GET（3 张），再切回 INFO",
                 "级别变更记录；TRACE 行含提议的上下文、C-FIND 待定响应、C-GET 子操作", [
                     ("[service]", "DICOM log level changed by scenario-script: INFO -> TRACE"),
                     ("TRACE", "Proposed context"),
                     ("TRACE", "Sent C-FIND-RSP (Pending #2)"),
                     ("TRACE", "Sent C-STORE-RQ (sub-operation)"),
                     ("TRACE", "Received C-STORE-RSP (sub-operation)", "status=0x0000"),
                     ("[service]", "DICOM log level changed by scenario-script: TRACE -> INFO")], s_trace),
    ]


def versions(r: Runner) -> str:
    import pydicom
    import pynetdicom
    v = [f"Python {sys.version.split()[0]}", f"pydicom {pydicom.__version__}", f"pynetdicom {pynetdicom.__version__}"]
    if r.dcmtk:
        p = subprocess.run([str(r.dcmtk / "echoscu.exe"), "--version"], capture_output=True)
        first = (p.stdout or b"").decode("utf-8", errors="replace").splitlines()
        v.append(first[0].strip("$ ").strip() if first else "DCMTK")
    if r.orthanc and r.orthanc.version:
        v.append(f"Orthanc {r.orthanc.version}")
    return "；".join(v)


def esc(s: str) -> str:
    return (s or "").replace("|", "\\|").replace("\n", " ")


def write_index(r: Runner, started: datetime):
    ok = sum(1 for x in r.results if x["ok"])
    num = {x["sc"].key: f"{x['idx']:02d}" for x in r.results}
    orth_res = [x for x in r.results if x["sc"].peer.startswith("Orthanc")]
    orth_ok = r.orthanc is not None and not r.orthanc_error and bool(orth_res)
    if orth_ok:
        orth_note = (f"Orthanc 场景（{orth_res[0]['idx']:02d}–{orth_res[-1]['idx']:02d}）的对端是本机真实运行的 Orthanc {r.orthanc.version}"
                     "（官方 Windows 64 位程序，未安装为服务，只在临时目录以命令行启动，结束后退出），"
                     "按作业要求打开了它的日志开关 `--verbose --trace-dicom --logfile=orthanc.log`，"
                     "每个 Orthanc 场景都附上 Orthanc 自己写的日志片段。")
    elif r.orthanc_error:
        orth_note = f"本次尝试启动 Orthanc 但失败（{r.orthanc_error}），Orthanc 场景如实记为不符合。"
    else:
        orth_note = "本次运行没有使用 Orthanc（未找到 Orthanc.exe 或指定了 --no-orthanc）。"
    L = [
        "# DICOM 通信日志：联调场景索引",
        "",
        f"- 生成时间：{datetime.now():%Y-%m-%d %H:%M:%S}（场景开始于 {started:%H:%M:%S}）",
        "- 生成方式：`My-Project/scripts/run_comm_scenarios.py` 自动运行；期望写在脚本中，"
        "“实际”是从本次日志中自动摘录的匹配行，“结论”由脚本自动判定（PACS_B 日志、对端输出、Orthanc 日志三处的期望都满足才算符合）。",
        f"- 环境：{versions(r)}",
        f"- 被测端：PACS_B（本项目），127.0.0.1，随机端口；运行日志级别默认 INFO（场景 {num.get('TRACE级别-查询与取回细节', '20')} 临时切到 TRACE）。",
        f"- 结果：{len(r.results)} 个场景，符合 {ok} 个，不符合 {len(r.results) - ok} 个。",
        "",
        "> **重要说明**：所有通信都在本机 127.0.0.1 上进行，全部使用合成 DICOM 数据，"
        "**不是与 A 组 / C 组的真实跨组联调**。对端是 DCMTK 3.7.1 命令行工具（`-v` 输出）、本项目的 pynetdicom 模拟器（请求方日志）"
        "以及 Orthanc。" + orth_note,
        "",
        "每个场景目录包含：`PACS_B-服务端通信日志.log`（用 `pacs log export` 的同一函数按时间窗口导出，含 # 文件头）"
        "和对端输出（`对端-DCMTK输出.txt` / `对端-pynetdicom模拟器日志.txt`；Orthanc 场景是 `对端-Orthanc通信日志.log` 与 `对端-Orthanc-REST调用.txt`）。"
        "`00-完整会话/` 是整次运行的完整日志与 CSV 导出" + ("，以及 Orthanc 的完整日志和本次使用的 Orthanc 配置" if orth_ok else "") + "。",
        "",
        "## 1. 场景一览",
        "",
        "| 编号 | 场景 | 对端 | 操作 | 期望 | 结论 | 导出行数（PACS_B / Orthanc） | 目录 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for x in r.results:
        sc = x["sc"]
        cnt = f"{x['n']} / {x['o_lines']}" if sc.peer.startswith("Orthanc") else f"{x['n']}"
        L.append(f"| {x['idx']:02d} | {esc(sc.title)} | {esc(sc.peer)} | {esc(sc.action)} | {esc(sc.expect)} | "
                 f"{'符合' if x['ok'] else '**不符合**'} | {cnt} | `{x['dir']}/` |")
    L += ["", "## 2. 每个场景的实际日志摘录（自动摘录，未改写）", ""]
    for x in r.results:
        sc = x["sc"]
        L += [f"### {x['idx']:02d} {sc.title}", "", f"- 期望：{sc.expect}"]
        if sc.note:
            L.append(f"- 说明：{sc.note}")
        if x["missing"]:
            L.append(f"- **PACS_B 日志中缺少的期望行**：{'；'.join(x['missing'])}")
        if x["o_missing"]:
            L.append(f"- **Orthanc 日志中缺少的期望行**：{'；'.join(x['o_missing'])}")
        if x["bad"]:
            L.append(f"- **不应出现但出现了**：{'；'.join(x['bad'])}")
        if x["client_missing"]:
            L.append(f"- **对端输出中缺少**：{'；'.join(x['client_missing'])}")
        if sc.absent and not x["bad"]:
            L.append("- 已确认 PACS_B 日志中没有：" + "；".join(" + ".join(g) for g in sc.absent))
        if sc.orthanc_absent and not x["bad"]:
            L.append("- 已确认 Orthanc 日志中没有：" + "；".join(" + ".join(g) for g in sc.orthanc_absent))
        L += ["", "PACS_B：", ""] if sc.peer.startswith("Orthanc") else [""]
        L += ["```"] + list(x["found"]) + ["```", ""]
        if x["o_found"]:
            L += ["Orthanc：", "", "```"] + list(x["o_found"]) + ["```", ""]
    L += [
        "## 3. 作业要求的两组诊断用例对照",
        "",
        f"**C-STORE 失败：区分“传输语法未获接受”与“接收端返回存储失败”**（场景 {num.get('存储失败-传输语法未获接受')} 与 "
        f"{num.get('存储失败-接收端写盘失败')}" + (f"，Orthanc 侧对照场景 {num.get('存储失败-Orthanc收到存储失败')}" if orth_ok else "") + "）",
        "",
        f"- {num.get('存储失败-传输语法未获接受')}：协商阶段该上下文就被拒（`Rejected context … transfer syntax(es) not supported (4) … proposed TS: Deflated …`），"
        "日志中**没有** C-STORE-RQ，说明请求根本没有发出；处置是对端改用 PACS_B 支持的传输语法。",
        f"- {num.get('存储失败-接收端写盘失败')}：协商成功，日志中有带实例 UID 的 `Received C-STORE-RQ`，随后 ERROR 的 `Sent C-STORE-RSP … status=0xA700 … ErrorComment=…`，"
        "同一关联号下 `[store]` 给出落盘失败原因；处置是接收端排查存储，对端可稍后重试。",
    ]
    if orth_ok:
        L += [
            f"- {num.get('存储失败-Orthanc收到存储失败')}（Orthanc 作为发送方）：PACS_B 日志同样是 ERROR `status=0xA700` + `[store]` 原因；"
            "Orthanc 自己的日志里是 `DIMSE Status : 0xa700: Refused: Out of resources` 和 "
            "`C-STORE SCU to AET \"PACS_B\" has failed with DIMSE status 0xA700`，REST 返回 HTTP 500。"
            "两边日志用时间和 SOP Instance UID 可以一一对上。",
            "- 说明：从 Orthanc 日志的 A-ASSOCIATE-RQ 可见，它发送 CT 时为 CT Image Storage 同时提议实例本身的传输语法"
            "（本例 Explicit VR Little Endian）和备选的 Implicit VR Little Endian / Big Endian，PACS_B 总能接受其中之一，"
            "所以“传输语法未获接受”无法用 Orthanc 复现，仍以 pynetdicom 只提议 Deflated 的场景演示。",
        ]
    L += [
        "",
        f"**C-FIND 无结果：区分“查询成功但无匹配”与“查询失败”**（场景 {num.get('查询-成功但无匹配')} 与 {num.get('查询失败-缺上层唯一键')}"
        + (f"，Orthanc 侧对照场景 {num.get('查询-Orthanc成功但无匹配')} 与 {num.get('查询失败-Orthanc缺上层唯一键')}" if orth_ok else "") + "）",
        "",
        f"- {num.get('查询-成功但无匹配')}：请求行记录了级别与查询键（`level=STUDY | keys: PatientID=NOBODY`），最终响应 INFO `status=0x0000 (Success) … matches=0`。",
        f"- {num.get('查询失败-缺上层唯一键')}：最终响应为 WARNING `status=0xA900 …`，附 ErrorComment 与 `reason:`，并且**没有** matches 计数。",
    ]
    if orth_ok:
        L += [
            f"- {num.get('查询-Orthanc成功但无匹配')}（Orthanc 作为查询方）：Orthanc 日志只有一条最终响应 "
            "`DIMSE Status : 0x0000: Success: Matching is complete`、没有 Pending 响应，REST 返回 HTTP 200、应答数 0。",
            f"- {num.get('查询失败-Orthanc缺上层唯一键')}：Orthanc 日志是 `DIMSE Status : 0xa900: Error: Data Set does not match SOP Class` 与 "
            "`C-FIND SCU to AET \"PACS_B\" has failed with DIMSE status 0xA900`，REST 返回 HTTP 500，不生成查询结果。",
        ]
    if orth_ok:
        c = r.orthanc.config
        L += [
            "",
            "## 4. Orthanc 的运行方式（便于复现）",
            "",
            f"- 程序：Orthanc {r.orthanc.version}，官方 Windows 64 位版本（`work/tools/orthanc/1.13.1/Orthanc.exe`，不在提交包内）；"
            "没有安装为 Windows 服务，脚本在临时目录启动、场景结束后通过 `POST /tools/shutdown` 正常退出，临时目录随后删除。",
            "- 日志开关：`Orthanc.exe " + " ".join(ORTHANC_ARGS) + "`。`--verbose` 打开 INFO 级，`--trace-dicom` 打开 DICOM 模块的 TRACE 级"
            "（会打印 A-ASSOCIATE-RQ/AC/RJ 与 DIMSE 消息），`--logfile` 把日志写到文件。",
            f"- 网络：DicomAet `{c.get('DicomAet')}`，DICOM 端口与 HTTP 端口都是随机空闲端口；HTTP 只绑定 127.0.0.1（`HttpBindAddresses`），"
            "`RemoteAccessAllowed=false`；在 1.13.1 的配置样例中没有找到 DICOM 端口的绑定地址选项（DICOM 端口监听本机所有网卡），"
            "但本次所有 DICOM 通信都只连 127.0.0.1。",
            "- Orthanc 侧登记的对端（`DicomModalities`）：`pacs_b`（PACS_B@127.0.0.1）、`pacs_b_rogue`（同一对端，但本端 AE 改成未登记的 ORTHANC_ROGUE）、"
            "`pacs_b_wrong_called`（对端 AET 故意写成 WRONG_AE）。",
            "- PACS_B 侧：白名单登记 `ORTHANC`（127.0.0.1，角色 STORE / QUERY / RETRIEVE / MOVE_DEST，端口为 Orthanc 的 DICOM 端口）。",
            "- Orthanc 发起的动作全部通过它自己的 REST 接口触发（`/modalities/{id}/echo|store|query|move|get`），请求与响应原样记在 `对端-Orthanc-REST调用.txt`。",
            "- Orthanc 日志的时间与 PACS_B 日志同为本机时间，可按时间与 UID 对照；日志中只把临时目录、用户目录替换成占位符，其余未改动。",
        ]
    L.append("")
    (r.out / "场景索引.md").write_text("\n".join(L), encoding="utf-8")


ORTHANC_FULL_HEADER = (
    "# Orthanc {ver} 完整日志（从启动到退出，未改写；仅把临时目录/用户目录替换为占位符）\n"
    "# 启动参数：Orthanc.exe " + " ".join(ORTHANC_ARGS) + "\n"
    "# ------------------------------------------------------------------\n"
)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", required=True, help="输出目录（会新建；已存在时需为空）")
    ap.add_argument("--dcmtk", default=str(DEFAULT_DCMTK), help="DCMTK bin 目录")
    ap.add_argument("--orthanc", default=str(DEFAULT_ORTHANC), help="Orthanc.exe 路径（找不到则跳过 Orthanc 场景）")
    ap.add_argument("--no-orthanc", action="store_true", help="不运行 Orthanc 场景")
    ap.add_argument("--keep-runtime", action="store_true", help="保留临时 runtime（默认删除）")
    a = ap.parse_args(argv)
    out = Path(a.out).resolve()
    if out.exists() and any(out.iterdir()):
        print(f"输出目录非空：{out}", file=sys.stderr)
        return 2
    out.mkdir(parents=True, exist_ok=True)
    r = Runner(out, Path(a.dcmtk), None if a.no_orthanc else Path(a.orthanc))
    if not r.dcmtk:
        print("找不到 DCMTK（--dcmtk）；本脚本的大多数场景需要 DCMTK。", file=sys.stderr)
        return 2
    started = datetime.now()
    try:
        for i, sc in enumerate(scenarios(r), 1):
            r.run(i, sc)
        if r.orthanc:
            try:
                r.orthanc.start(r.port)
                print(f"Orthanc {r.orthanc.version} 已启动（DICOM 127.0.0.1:{r.orthanc.dicom_port}）")
            except Exception as exc:  # noqa: BLE001
                r.orthanc_error = f"Orthanc 启动失败：{exc}"
                print(r.orthanc_error, file=sys.stderr)
            base = len(r.results)
            for j, sc in enumerate(orthanc_scenarios(r), base + 1):
                r.run(j, sc)
            r.settle()
            r.orthanc.stop()
        r.settle()
        full = out / "00-完整会话"
        full.mkdir()
        allf = LogFilter(categories=None)
        export_log(r.svc.log.files(), full / "PACS_B-完整运行日志.log", allf, fmt="log", source=LOG_SOURCE,
                   ae_title=r.svc.config.ae_title)
        export_log(r.svc.log.files(), full / "PACS_B-通信日志-dicom类别.csv", LogFilter(), fmt="csv",
                   source=LOG_SOURCE, ae_title=r.svc.config.ae_title)
        if r.orthanc and r.orthanc.log.exists():
            (full / "Orthanc-完整日志.log").write_text(
                ORTHANC_FULL_HEADER.format(ver=r.orthanc.version)
                + r.orthanc.segment(0, r.orthanc.size()), encoding="utf-8")
            (full / "Orthanc-配置.json").write_text(
                json.dumps(r.orthanc.config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        write_index(r, started)
    finally:
        if r.orthanc:
            r.orthanc.stop()
        r.svc.close()
        if not a.keep_runtime:
            shutil.rmtree(r.tmp, ignore_errors=True)
    bad = [x for x in r.results if not x["ok"]]
    print(f"完成：{len(r.results)} 个场景，不符合 {len(bad)} 个；索引：{out / '场景索引.md'}")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
