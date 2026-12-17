# 模块三 · 项目 B：PACS 图像服务器原型

这是一个围绕 PACS（医学影像归档与通信系统）需求构建的实验性原型。项目通过可运行的软件验证需求定义是否清楚、可实现、可验收；它用于课程验证，不是可部署到医院的临床系统。后续可根据需求变化重做或迭代。

> **2026-12-16 更新**：按 week11 需求评审意见精简了范围，删除完整性核查、告警、审计（R14–R18、R22、R23），并新增 DICOM 通信日志（R25–R28）。两项修改都通过 OpenSpec change 完成并已归档（`reduce-scope-week11-review`、`add-dicom-comm-log`）。

## 项目内容

- [`模块三_需求定义文档.md`](模块三_需求定义文档.md)：多轮需求讨论形成的需求定义 v1.2。这是 week11 评审**之前**的版本，仍包含已删除的完整性 / 告警 / 审计需求；当前范围以 `My-Project/openspec/specs/` 为准。
- [`My-Project/`](My-Project/)：按 OpenSpec 工作流生成的完整 Python 项目，包含需求规格、设计、任务、源代码、测试和验证记录。

## 原型能做什么

- **白名单准入**：按 AE Title、来源 IP 和角色维护白名单，可在线增改、启用、停用；未登记、IP 不符或已停用的连接在关联协商阶段就被拒绝。
- **接收影像（A 采集端 → B）**：支持 C-ECHO 和 C-STORE。B 保存收到的原始数据集字节，落盘、fsync、读回并提交索引之后才返回 0x0000；同一实例重发不重复写入，同 UID 不同内容返回 0xC010 并隔离。
- **存储**：按患者—检查—序列—实例组织，SQLite 索引加文件库，重启后数据仍在。
- **查找与给 C（B → C 阅片端）**：C-FIND（Study Root / Patient Root），C-MOVE 和 C-GET 两种取回方式都支持。
- **DICOM 通信日志**：记录关联协商、每个请求与最终响应、状态码和耗时，分 INFO / TRACE 两级，可按条件导出为 log 或 CSV。
- **操作入口**：PyQt5 管理控制台（服务状态、白名单、影像库、通信日志 4 页）和 `pacs` 命令行，两者共用同一套服务逻辑。

## 技术与项目结构

- Python 3.12+、pydicom、pynetdicom 3.0.4、NumPy、PyQt5、SQLite、uv。
- OpenSpec 项目位于 `My-Project/openspec/`：`specs/` 是正式规格库（6 项能力、21 条需求：R1–R13、R19–R21、R24–R28），作为下一次修改的基线；`changes/archive/` 保存已归档的 5 个变更及其设计与任务记录（共 84 项任务）。
- 代码由 AI 编码助手（Claude Code）在 OpenSpec 流程中按任务清单逐项实现，每项附测试验证。
- 实现、接口声明和测试报告位于 `My-Project/src/`、`My-Project/docs/` 与 `My-Project/tests/`。

## 快速体验（Windows）

安装 [uv](https://docs.astral.sh/uv/)，在 `My-Project` 目录的 PowerShell 中运行：

```powershell
uv sync
powershell -ExecutionPolicy Bypass -File scripts\demo.ps1
powershell -ExecutionPolicy Bypass -File scripts\start-gui.ps1 -Runtime runtime\demo
```

演示会生成合成 DICOM，依次执行并发入库、查找、C-MOVE、C-GET、未登记设备被拒、重发与冲突，最后导出本次的通信日志。之后可以在控制台的“影像库”和“通信日志”等页面查看结果。更完整的服务端、模拟设备和 DCMTK 操作方式见 [`My-Project/README.md`](My-Project/README.md)。

## 验证情况

- 98 项自动化测试通过（2026-12-16），`openspec validate --all --strict` 通过。测试范围和结果见 `My-Project/docs/testing/test-report.md`。
- 31 个通信日志场景与预期一致：场景 01–20 用 DCMTK 3.7.1 和模拟器作对端，场景 21–31 用本机 Orthanc 1.13.1 作对端。
- 250 张影像并发入库，同时 2 个工作站取回，用时 7.2 s（实验阈值 300 s）。
- 真人界面检查：2026-12-16 在真实窗口核对了控制台的服务状态页，记录见 `My-Project/docs/testing/human-gui-acceptance.md`；其余页面只做了离屏自动化冒烟测试。

以上结果都来自本机合成数据和本机回环，不代表医院现场验收。真实医院系统未连接；与 A 采集端、C 阅片端的跨组联调尚未执行。默认参数仍是待确认的实验假设。操作员字段只记录、不认证；没有 TLS，白名单准入不等于身份认证。

## 使用边界

本项目只处理本机回环连接与合成 DICOM，不含真实患者数据，不用于诊断或临床决策。它用于检查需求与实现是否一致，并为后续需求评审和接口联调提供可验证的原型。
