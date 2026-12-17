# Proposal

## Why

课程 2026-12-10 布置的作业要求系统能输出 **DICOM 通信日志**，并且"在你的软件中，加入通信日志导出的功能"。日志用于跨组联调时定位问题，至少要能回答两类诊断问题：

- C-STORE 失败时，分清是"传输语法未获接受"（协商阶段被拒），还是"接收端返回存储失败"（收到了请求但存储失败）。依据是实例 UID、协商结果和状态码。
- C-FIND 没有结果时，分清是"查询成功但无匹配记录"，还是"查询失败"。依据是查询键、匹配数和最终状态。

作业要求每条日志记录这些内容：通信时间、双方 AE Title、对端 IP 和端口、关联建立或拒绝的结果、协商出的 SOP Class 与传输语法，以及每个操作的状态码、耗时和错误信息。作业给出的参考格式是 Orthanc 的 DICOM 日志。

现有的运行日志（reduce-scope-week11-review 的 D1）只零散记录拒绝和异常，没有逐个记录协商出的表示上下文和 DIMSE 请求 / 响应，也没有耗时、日志级别开关和导出功能，达不到上面的诊断要求。

## What Changes

- 新增 `dicom` 类别的**通信日志**，写入运行日志文件 `runtime/<名称>/logs/pacs.log`。行格式参照 Orthanc：
  `日期 时间.毫秒 级别 [类别] [#关联号 对端AE@IP:端口] 消息`
  - **关联层**：
    - 收到请求（双方 AE、对端 IP 端口、提议的上下文个数）；
    - 接受（逐个列出接受的表示上下文：SOP Class 与选中的传输语法）；
    - 逐个列出被拒的上下文与原因（抽象语法不支持 / 传输语法不支持 / 角色不允许）；
    - 拒绝（result / source / reason 的数值和含义，以及白名单拒绝原因）；
    - 释放、中止（持续时间、操作数）。
  - **DIMSE 层**：
    - 每个收到的请求（服务类型、Message ID、SOP Class、实例 UID、所用传输语法；C-FIND 的查询键；C-MOVE 的目的地）；
    - 每个最终响应（状态码及含义、耗时毫秒、ErrorComment；C-FIND 的匹配数；C-MOVE / C-GET 的完成 / 失败 / 警告计数和失败实例 UID）；
    - C-MOVE 向目的地发起的出站关联：建立或失败。
- **日志级别开关**：`dicom` 类别可选 `INFO`（默认）或 `TRACE`。
  - TRACE 额外记录：提议的每个上下文、每个 C-FIND 待定响应、每个 C-MOVE / C-GET 子操作。
  - 可通过配置项 `dicom_log_level`、命令 `pacs log level` 或控制台切换。服务运行中切换立即生效。
- **通信日志导出**：
  - 命令 `pacs log export`：按时间范围、对端 AE、最低级别、类别、包含文字筛选，导出为 `.log`（原格式，文件头写明导出条件）或 `.csv`（按字段分列）；
  - 命令 `pacs log show`：在终端查看最近的日志；
  - 控制台新增"通信日志"页：查看、筛选、切换级别、导出。
  - 导出只读取日志，MUST NOT 修改日志文件。
- 附带调整：C-FIND / C-MOVE / C-GET 的失败响应带上 ErrorComment，日志与对端看到的错误原因一致。

## Capabilities

### New Capabilities

- `dicom-comm-log`：DICOM 通信日志的内容（关联与协商、DIMSE 操作）、日志级别开关与查看、日志导出。需求编号接续现有编号，为 R25–R28。

### Modified Capabilities

（无。控制台新增的"通信日志"页写在 `dicom-comm-log` 的 R27 / R28 中。R20 的三个基础页面不变，见 reduce-scope-week11-review。）

## Impact

- **前置**：依赖 reduce-scope-week11-review 先实施。审计删除后，运行日志是唯一的日志出口，本 change 在其上扩展 `dicom` 类别。
- **代码**：
  - 新增 `src/pacs_server/commlog.py`：状态码含义、上下文描述、日志解析与导出；
  - 修改 `runlog.py`（TRACE 级别、级别切换）、`netserver.py`（绑定 DIMSE 收发事件、记录协商与操作）、`config.py`（`dicom_log_level`）、`service.py`、`cli.py`（`pacs log`）、`gui/app.py`（通信日志页）。
- **测试**：新增 `tests/test_comm_log.py`，覆盖 R25–R28 的全部场景；GUI 部分在 `test_gui_smoke.py`。
- **文档**：
  - `docs/interface/dicom-conformance-statement.md` 增加"通信日志"一节（位置、格式、级别、导出方法）；
  - `README.md` 增加命令说明；
  - 提交包的 `通信日志/` 目录收录各联调场景的日志，由 `scripts/run_comm_scenarios.py` 在本机回环中生成。
- **外部对接**：协议行为不变。新增的 ErrorComment 是标准可选字段，对端可以忽略。
