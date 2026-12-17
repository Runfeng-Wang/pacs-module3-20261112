"""命令行入口：pacs <子命令>。runtime 目录默认 ./runtime，可用 --runtime 或环境变量 PACS_RUNTIME 指定。"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path

from .config import PacsConfig


def _runtime(args) -> Path:
    return Path(args.runtime or os.environ.get("PACS_RUNTIME") or "runtime").resolve()


def _svc(args):
    from .service import PacsService
    return PacsService(PacsConfig.load(_runtime(args)))


def _print(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


# ---------------- 子命令 ----------------
def cmd_init(args):
    cfg = PacsConfig.load(_runtime(args))
    if args.ae:
        cfg.ae_title = args.ae
    if args.port:
        cfg.port = args.port
    if args.host:
        cfg.host = args.host
    cfg.save()
    print(f"runtime 已初始化：{cfg.runtime_dir}")
    _print(cfg.to_json())


def _console_log():
    """serve：运行日志同时打印到终端，格式与日志文件相同（runlog.LineFormatter）。"""
    from .runlog import TRACE, LineFormatter
    h = logging.StreamHandler()
    h.setFormatter(LineFormatter())
    h.setLevel(TRACE)
    lg = logging.getLogger("pacs")
    lg.addHandler(h)
    lg.propagate = False
    logging.getLogger("pynetdicom").setLevel(logging.WARNING)


def cmd_serve(args):
    _console_log()
    svc = _svc(args)
    summary = svc.start(operator=args.operator)
    print(f"PACS {svc.config.ae_title} 正在 {svc.config.host}:{svc.config.port} 监听（Ctrl+C 停止）")
    print(f"启动对账：{summary}")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        svc.close()
        print("已停止")


def cmd_status(args):
    import socket
    svc = _svc(args)
    st = svc.status()
    # CLI 不运行服务：running / active_associations 只反映本进程，改为探测端口是否在监听
    st.pop("running", None)
    st.pop("active_associations", None)
    with socket.socket() as s:
        s.settimeout(1.0)
        st["port_listening"] = s.connect_ex((svc.config.host, svc.config.port)) == 0
    _print(st)


def cmd_peer(args):
    svc = _svc(args)
    wl = svc.whitelist
    op = args.operator
    from .whitelist import WhitelistError
    try:
        if args.action == "list":
            _print([p.to_dict() for p in wl.list()])
        elif args.action == "add":
            _print(wl.add(args.ae, args.ip, args.roles, port=args.port,
                          description=args.description or "", operator=op).to_dict())
        elif args.action == "update":
            fields = {}
            if args.ip:
                fields["host"] = args.ip
            if args.port is not None:
                fields["port"] = args.port
            if args.roles:
                fields["roles"] = args.roles
            if args.description is not None:
                fields["description"] = args.description
            _print(wl.update(args.ae, operator=op, **fields).to_dict())
        elif args.action in ("enable", "disable"):
            _print(wl.set_enabled(args.ae, args.action == "enable", operator=op).to_dict())
        elif args.action == "remove":
            wl.remove(args.ae, operator=op)
            print(f"已删除 {args.ae}")
    except WhitelistError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        sys.exit(2)


def cmd_synth(args):
    from .sim import synth
    out = synth.demo_dataset(Path(args.out), ct_slices=args.ct, endo_frames=args.endo,
                             ct_size=args.size)
    for k, v in out.items():
        print(f"{k}: {len(v)} 个文件 -> {v[0].parent}")


def cmd_sim(args):
    from .sim.scu import ModalitySim, WorkstationSim, identifier
    host, port = args.host, args.port
    if args.action == "echo":
        print(ModalitySim(args.ae, args.called).echo(host, port))
    elif args.action == "store":
        files = []
        for f in args.files:
            p = Path(f)
            files += sorted(p.rglob("*.dcm")) if p.is_dir() else [p]
        res = ModalitySim(args.ae, args.called).send(files, host, port)
        print(f"established={res.established} rejected={res.rejected} rj=({res.result},{res.source},{res.reason})")
        for f, (st, c) in zip(files, res.statuses):
            print(f"  {f.name}: 0x{(st if st is not None else 0xFFFF):04X} {c}")
    elif args.action == "find":
        keys = dict(k.split("=", 1) for k in args.key)
        res, matches, final = WorkstationSim(args.ae, 0, args.called).find(
            host, port, identifier(args.level, **keys), model=args.model)
        print(f"established={res.established} final={final if final is None else hex(final)} matches={len(matches)}")
        for m in matches:
            print("  " + " | ".join(f"{e.keyword}={e.value}" for e in m if e.keyword))
    elif args.action in ("move", "get"):
        keys = dict(k.split("=", 1) for k in args.key)
        ws = WorkstationSim(args.ae, args.listen or 0, args.called)
        if args.action == "move":
            if args.listen:
                ws.start_scp()
            res, out = ws.move(host, port, identifier(args.level, **keys), args.dest or args.ae,
                               model=args.model)
            time.sleep(0.5)
            if args.listen:
                ws.stop_scp()
                out["received_by_local_scp"] = len(ws.received)
        else:
            from pydicom.uid import CTImageStorage, SecondaryCaptureImageStorage, VLEndoscopicImageStorage
            res, out = ws.get(host, port, identifier(args.level, **keys),
                              [CTImageStorage, VLEndoscopicImageStorage, SecondaryCaptureImageStorage],
                              model=args.model)
            out["received"] = len(out["received"])
        print(f"established={res.established}")
        _print({k: (hex(v) if k == "final" and v is not None else v) for k, v in out.items()})


def _log_filter(args):
    from .commlog import LogFilter, parse_categories, parse_time_bound
    return LogFilter(since=parse_time_bound(args.since), until=parse_time_bound(args.until, upper=True),
                     ae=args.ae, min_level=args.level or "TRACE",
                     categories=parse_categories(args.category), contains=args.contains)


def cmd_log(args):
    """通信日志：level（查看 / 切换 dicom 级别）、show（终端查看）、export（导出）。"""
    from .commlog import SOURCE_LABEL, export_log, select
    from .runlog import DICOM_LEVELS, validate_dicom_level
    cfg = PacsConfig.load(_runtime(args))
    if args.action == "level":
        if not args.value:
            print(f"dicom 日志级别：{cfg.dicom_log_level}（可选：{' / '.join(DICOM_LEVELS)}）")
            return
        try:
            new = validate_dicom_level(args.value)
        except ValueError as exc:
            print(f"错误：{exc}", file=sys.stderr)
            sys.exit(2)
        svc = _svc(args)
        try:
            svc.set_dicom_log_level(new, operator=args.operator)
        finally:
            svc.close()
        print(f"dicom 日志级别已设为 {new}（已写入 {cfg.config_path.name}）。"
              "若服务正在另一个进程中运行，重启后生效；控制台内嵌服务可在“通信日志”页即时切换。")
        return
    try:
        flt = _log_filter(args)
    except ValueError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        sys.exit(2)
    from .runlog import LOG_BACKUPS
    files = [cfg.log_path.with_name(f"{cfg.log_path.name}.{i}") for i in range(LOG_BACKUPS, 0, -1)]
    files = [f for f in files if f.exists()] + ([cfg.log_path] if cfg.log_path.exists() else [])
    if args.action == "show":
        recs = select(files, flt)[-args.n:]
        for r in recs:
            print(r.text)
        print(f"-- 显示 {len(recs)} 条（{flt.describe()}；日志文件 {cfg.log_path}）", file=sys.stderr)
        return
    if not args.out:
        print("错误：export 需要 --out <文件>", file=sys.stderr)
        sys.exit(2)
    try:
        n = export_log(files, Path(args.out), flt, fmt=args.format, source=SOURCE_LABEL,
                       ae_title=cfg.ae_title)
    except ValueError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        sys.exit(2)
    print(f"已导出 {n} 行到 {args.out}（{flt.describe()}，格式 {args.format}）")


def cmd_gui(args):
    from .gui.app import run_gui
    sys.exit(run_gui(_runtime(args), autostart=args.autostart))


def cmd_demo(args):
    from .demo import run_demo
    sys.exit(run_demo(_runtime(args), keep=args.keep))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pacs", description="实验性 PACS 图像服务器原型（模块三项目 B）")
    p.add_argument("--runtime", help="runtime 目录（默认 ./runtime 或环境变量 PACS_RUNTIME）")
    p.add_argument("--operator", default=os.environ.get("PACS_OPERATOR") or "cli-operator",
                   help="操作员名（只记录、不认证）")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init", help="初始化 runtime 与配置")
    s.add_argument("--ae"); s.add_argument("--port", type=int); s.add_argument("--host")
    s.set_defaults(func=cmd_init)
    sub.add_parser("serve", help="前台运行 DICOM SCP").set_defaults(func=cmd_serve)
    sub.add_parser("status", help="显示状态与计数").set_defaults(func=cmd_status)

    s = sub.add_parser("peer", help="白名单维护")
    s.add_argument("action", choices=["list", "add", "update", "enable", "disable", "remove"])
    s.add_argument("--ae"); s.add_argument("--ip"); s.add_argument("--port", type=int)
    s.add_argument("--roles", nargs="*", help="STORE QUERY RETRIEVE MOVE_DEST")
    s.add_argument("--description")
    s.set_defaults(func=cmd_peer)

    s = sub.add_parser("synth", help="生成合成 DICOM（不含真实患者数据）")
    s.add_argument("out"); s.add_argument("--ct", type=int, default=20)
    s.add_argument("--endo", type=int, default=5); s.add_argument("--size", type=int, default=512)
    s.set_defaults(func=cmd_synth)

    s = sub.add_parser("sim", help="本机回环模拟对端（真实 DICOM）")
    s.add_argument("action", choices=["echo", "store", "find", "move", "get"])
    s.add_argument("--ae", required=True); s.add_argument("--called", default="PACS_B")
    s.add_argument("--host", default="127.0.0.1"); s.add_argument("--port", type=int, default=11112)
    s.add_argument("--level", default="STUDY"); s.add_argument("--model", default="S", choices=["S", "P"])
    s.add_argument("--key", action="append", default=[], help="K=V，可重复")
    s.add_argument("--dest", help="C-MOVE 目的地 AE"); s.add_argument("--listen", type=int,
                                                                  help="本地存储 SCP 端口（move 时）")
    s.add_argument("files", nargs="*")
    s.set_defaults(func=cmd_sim)

    s = sub.add_parser("log", help="DICOM 通信日志：查看 / 切换级别 / 导出")
    s.add_argument("action", choices=["level", "show", "export"],
                   help="level [INFO|TRACE]：查看或切换 dicom 级别；show：终端查看；export：导出到文件")
    s.add_argument("value", nargs="?", help="level 的取值：INFO 或 TRACE")
    s.add_argument("--out", help="export 的目标文件")
    s.add_argument("--format", choices=["log", "csv"], default="log", help="导出格式（默认 log）")
    s.add_argument("--since", help="起始时间：YYYY-MM-DD HH:MM[:SS] 或 HH:MM[:SS]（当天）")
    s.add_argument("--until", help="截止时间（含），格式同 --since")
    s.add_argument("--ae", help="只要该对端 AE 的记录（精确匹配）")
    s.add_argument("--level", choices=["TRACE", "INFO", "WARNING", "ERROR"],
                   help="最低级别（默认 TRACE，即全部）")
    s.add_argument("--category", help="dicom（默认）、all，或逗号分隔：dicom,store,admin,service")
    s.add_argument("--contains", help="只要包含该文字的记录（不区分大小写）")
    s.add_argument("-n", type=int, default=50, help="show 显示的最近条数（默认 50）")
    s.set_defaults(func=cmd_log)

    s = sub.add_parser("gui", help="PyQt5 管理控制台")
    s.add_argument("--autostart", action="store_true", help="打开后立即启动内嵌服务")
    s.set_defaults(func=cmd_gui)

    s = sub.add_parser("demo", help="端到端演示脚本（新建 runtime，打印每一步证据）")
    s.add_argument("--keep", action="store_true", help="保留已有 runtime（默认清空后重建）")
    s.set_defaults(func=cmd_demo)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
