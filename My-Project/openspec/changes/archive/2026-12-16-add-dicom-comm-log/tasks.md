# Tasks

## 1. 日志基础：级别、状态码含义、解析

- [x] 1.1 `runlog.py` 增加 TRACE 级别（数值 5）和 `set_dicom_level()`；`config.py` 新增 `dicom_log_level`（默认 INFO，只接受 INFO / TRACE）。
  验证：`test_comm_log.py` 中 TC-R27-P2 通过，运行中切换后立即出现 TRACE 行，配置写回。
- [x] 1.2 新增 `commlog.py`，包含三部分：
  - `status_text()` 与 `status_level()`（E4）；
  - 表示上下文与传输语法的可读描述；
  - 日志行解析 `parse_lines()`。
  验证：`test_comm_log.py` 的单元用例覆盖三点：状态码含义查表、未知码按类别回退、解析含中文与长 UID 的行后字段正确。

## 2. 关联与协商（R25）

- [x] 2.1 `netserver.py`：
  - 创建关联时分配递增关联号（E3）；
  - `PacsACSE` 在协商前记下对端提议的上下文（TRACE），拒绝时写 WARNING 的 “Association rejected”，含 result / source / reason 的数值与含义；
  - `on_accepted` 逐个写 “Accepted context” 和 “Rejected context”，原因含角色不允许；
  - `on_rejected` 记录关联上限拒绝；
  - `on_released` / `on_aborted` 写持续时间和操作数。
  验证：TC-R25-P1、TC-R25-N1、TC-R25-N2、TC-R25-N3 通过。

## 3. DIMSE 操作（R26）

- [x] 3.1 `netserver.py` 绑定 `EVT_DIMSE_RECV` / `EVT_DIMSE_SENT`，按 MessageID 跟踪操作（E2）：
  - 请求行写服务、Message ID、SOP Class、传输语法、实例 UID 或查询键、目的地；
  - 最终响应行写状态码与含义、耗时、ErrorComment、匹配数、子操作计数、失败 UID；
  - 待定响应和子操作写 TRACE。
  C-FIND / C-MOVE / C-GET 的失败响应带 ErrorComment。
  验证：TC-R26-P1、TC-R26-N1、TC-R26-P2、TC-R26-N2、TC-R26-N3 通过。
- [x] 3.2 C-MOVE 出站关联：首次 yield 时传入 `evt_handlers`，记录出站关联的建立、拒绝、释放和子操作。
  验证：TC-R26-P3 通过。

## 4. 级别开关与查看（R27）

- [x] 4.1 `service.py` 新增 `set_dicom_log_level()`（E5）；`cli.py` 新增 `pacs log level [INFO|TRACE]` 与 `pacs log show [-n N] [筛选条件]`。
  验证：TC-R27-P1、TC-R27-P2、TC-R27-N1 通过。
- [x] 4.2 `gui/app.py` 新增"通信日志"页（E7）：级别下拉框、筛选条件、只读表格、刷新与导出按钮。
  验证：`test_gui_smoke.py` 中 TC-R27-P3 通过并保存截图。

## 5. 导出（R28）

- [x] 5.1 `commlog.py` 新增 `export_log()`：时间、AE、级别、类别、文字筛选，输出 log / csv 两种格式（E6）；`cli.py` 新增 `pacs log export`。
  验证：TC-R28-P1、TC-R28-P2、TC-R28-N1、TC-R28-N2 通过。
- [x] 5.2 控制台"导出"按钮调用同一函数。
  验证：`test_gui_smoke.py` 中 TC-R28-P3 通过。

## 6. 文档与场景日志

- [x] 6.1 `docs/interface/dicom-conformance-statement.md` 新增"通信日志"一节，写明以下内容：
  - 位置、行格式、字段、级别、耗时口径；
  - 导出命令；
  - 查询键可能含个人信息的提示。

  `README.md` 增加 `pacs log` 命令说明。
  验证：`test_docs_consistency.py` 通过；README 中的命令都能在 `pacs --help` 中找到。
- [x] 6.2 新增 `scripts/run_comm_scenarios.py`（E8）：可用时用 DCMTK 作对端（`-v`），否则用模拟器。覆盖下列场景：
  - ECHO；
  - 被叫 AE 错误；
  - 未登记 AE；
  - IP 不符；
  - 已停用；
  - STORE 成功；
  - 传输语法未获接受；
  - 存储失败；
  - 重复与冲突；
  - FIND 有匹配、无匹配、失败；
  - MOVE 成功、目的地未知；
  - GET 成功、未协商 SCP 角色；
  - 取消；
  - 中途中止；
  - 关联上限；
  - TRACE 级别。

  每个场景导出服务器日志、保存客户端输出，并生成 `场景索引.md`。
  验证：脚本在新 runtime 中跑完；场景索引中每个场景的"实际"与"预期"一致，不一致的如实标注。

## 7. 集成验证

- [x] 7.1 `scripts/run-tests.ps1` 全量通过，测试报告重新生成并包含 R25–R28；`openspec validate --all` 通过。
