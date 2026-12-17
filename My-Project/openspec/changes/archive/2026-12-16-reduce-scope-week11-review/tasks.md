# Tasks

## 1. 运行日志、数据层与服务组装

- [x] 1.1 `db.py`：SCHEMA 删除 baselines / alerts / audit / verifications / findings 五张表，instances 新增 `dataset_sha256`、`pixel_sha256`、`meta_sha256` 三列；打开缺少这三列的旧库时抛出带"请重新初始化 runtime"提示的错误（D5）。验证：`test_unit_core.py` 新增用例，新库有三列、无五张旧表，旧结构库打开时报出该提示。
- [x] 1.2 `config.py` 删除 `retrieve_policy`、`periodic_scan_minutes`、`alert_aggregate_window_s`、`key_dir`、`anchor_path`，新增 `log_path`（`<runtime>/logs/pacs.log`）；`util.py` 删除 HMAC 与密钥函数。验证：配置保存后重新加载能得到同样的值（`test_unit_core.py`）。
- [x] 1.3 `service.py`：
  - 不再组装 AuditLog、AlertManager、Verifier、密钥和周期扫描线程；
  - 启动时给 `pacs` 日志器加 UTF-8 文件处理器（D1）；
  - `retrieval_dataset` 改为 `load_dataset`：读不到文件时记 ERROR 日志并返回占位数据集（D4）；
  - `status()` 只保留 AE、地址、端口、运行状态、关联数、关联上限和四个计数。

  验证：`test_unit_core.py` 用例覆盖三点：`status()` 的键集合；服务启动后日志文件存在并含服务启动记录；文件缺失时 `load_dataset` 返回只含两个 UID 的数据集。

## 2. 准入与连通（R1–R4）

- [x] 2.1 `whitelist.py`：增删改不再写审计，改为 INFO 日志并记录变更前后值；校验规则与准入判定不变。验证：`test_unit_core.py` 中 TC-R4-N1 照常通过；TC-R4-P1、TC-R4-N2 读取运行日志文件，断言其中有新增 ENDO_SIM_3 的记录，以及 CT_SIM_1 的 enabled 前后值。
- [x] 2.2 `netserver.py` 准入部分：`whitelist_admit`、`on_contexts_denied`、关联事件和 C-ECHO 改为写日志：
  - 拒绝和越权记 WARNING；
  - 接受、释放、中断、ECHO 记 INFO。

  验证：`test_net_access.py` 的 TC-R1、TC-R2、TC-R3 改为断言日志内容（含 ROGUE、"未登记"、登记 IP 与来源 IP、"已停用"、被拒的 FIND），全部通过。

## 3. 接收入库（R5–R8、R12、R13、R19）

- [x] 3.1 `store.py`：
  - 入库流程改为：解析校验 → 按 UID 加锁 → 与库中哈希比较判重 → 落盘（临时文件、fsync、读回、改名）→ 一个事务写层级与实例（含三个哈希）；
  - 删除锚点预检、补偿事务、`STORED_COPY_DAMAGED` 和 `AUDIT_UNAVAILABLE`；
  - 失败与冲突写日志（D2、D3）。

  验证：`test_net_store.py` 的 TC-R5-P1/P2/N1/N2、TC-R6-*、TC-R7-P1/P2/N1、TC-R8-* 通过。其中 dataset_sha256 改为读 instances 表；TC-R5-N1 断言 ERROR 日志；TC-R7-N1 断言隔离记录和冲突日志。
- [x] 3.2 `store.py` 的 `reconcile()`：孤儿文件移入隔离区并记 WARNING；索引存在但文件缺失记 WARNING；不调用核查，不删除文件。验证：TC-R19-P1、TC-R19-N1 通过；新增 TC-R19-N2（删文件后重启，日志里有文件缺失的 WARNING）通过。
- [x] 3.3 断连只记 INFO 日志（`on_aborted`），删除 TC-R7-N2、TC-R5-N3、TC-R5-N4 等已删场景的测试。验证：TC-R13-P1/N1 通过；`test_concurrency.py` 的 TC-CC1-P1、TC-CC3-N1、TC-CC4-N1 通过，哈希比对对象改为 instances.dataset_sha256。

## 4. 查询与调阅（R9–R11）

- [x] 4.1 `query.py` 不再依赖 `integrity.py`：实例行查询 SQL 移到 query / db 模块，去掉对 baselines 的连接。验证：`test_net_query_retrieve.py` 的 TC-R9-* 全部通过。
- [x] 4.2 `netserver.py` 的 `handle_move` / `handle_get`：
  - 逐张调用 `load_dataset`，不再校验和阻断；
  - C-MOVE 目的地不合格时仍返回 0xA801、不外连，改记 WARNING；
  - MOVE / GET 结果记 INFO（D6：两者都保留）。

  验证：TC-R10-P1/N1/N2、TC-R11-P1/N1/N2 通过，其中 N1 断言含 UNKNOWN_WS 的 WARNING；原 TC-R16-P2 迁为 TC-R11-P2，Implicit 工作站 C-GET 时像素哈希与 instances.pixel_sha256 一致，测试通过。

## 5. 管理入口（R20、R24）

- [x] 5.1 `gui/app.py`：
  - 基础页面只保留服务状态、白名单、影像库三个；
  - 删除完整性核查 / 告警 / 审计三页、告警标签页徽标，以及影像预览写审计的代码；
  - 服务状态去掉已删字段。

  验证：`test_gui_smoke.py` 中 TC-R20-P1 切换三页并各保存一张截图，TC-R20-N1、新的 TC-R20-N2（所有表格不可编辑）通过；删除 `docs/evidence/screenshots/` 中 04–07 四张旧截图。
- [x] 5.2 `gui/badges.py` 只保留白名单状态徽章所需的配色、`kind_for_enabled`、`contrast_ratio` 和 `BadgeDelegate`。验证：`test_gui_badges.py` / `test_unit_badges.py` 收缩为 TC-R24-P1（启用绿、停用灰、对比度 ≥ 4.5）与 TC-R24-N1（未知种类为中性灰、不抛异常），并且通过。
- [x] 5.3 `cli.py` 删除 `verify` / `alerts` / `audit` / `tamper` 子命令，`status` 输出同步收缩；`demo.py` 改为演示登记 → ECHO → 入库 → 重复 / 冲突 → 查询 → MOVE / GET → 未登记被拒（D7）。验证：`pacs --help` 不再列出四个命令；`pacs demo` 在新 runtime 中跑完且退出码 0。

## 6. 删除已无引用的模块与测试

- [x] 6.1 删除 `src/pacs_server/integrity.py`、`alerts.py`、`audit.py`、`sim/tamper.py`，以及 `tests/test_integrity.py`、`test_alert_audit.py`、`test_independent_review_fixes.py`。验证：在 `src/` 和 `tests/` 里 grep `integrity|alerts|audit|Verifier|baseline|anchor|retrieve_policy` 无代码引用（文档字符串里的历史说明除外）；`python -m pytest -q` 全部通过。

## 7. 接口文档与项目文档（R21）

- [x] 7.1 `docs/interface/dicom-conformance-statement.md`：
  - 删除 0xA701、0xC011、调阅阻断、审计、告警、完整性核查相关内容；
  - 写明取回直接发送库内文件，以及运行日志的位置；
  - 五种服务的对接说明不变。

  验证：原 TC-DOC-1（文档状态码 = 代码状态码）并入新增的 TC-R21-N3，同时检查文档中不再出现 0xA701 / 0xC011 / 审计 / 告警 / 完整性核查，并且通过。
- [x] 7.2 `tests/test_docs_consistency.py` 的 TC-DOC-4：
  - 不再读取项目外的需求定义文档（按作业要求单独打包本项目时，该文件不在项目内），改为核对当前生效的需求编号恰为 R1–R13、R19–R21、R24–R28（实施时调整）；
  - 生效规格 = 主规格 + 进行中 change 的 delta（REMOVED 删除、ADDED / MODIFIED 覆盖），其场景与测试编号仍须一一对应。

  `scripts/make_test_report.py`：
  - REQ_NAMES 改为现有需求及新名称；
  - 删除对已删测试文件的证据级别映射和独立复核说明。

  验证：TC-DOC-4 通过；运行报告脚本生成的覆盖矩阵只含现有需求。
- [x] 7.3 `README.md`、`docs/known-issues.md`、`docs/delivery-note.md`、`docs/interface/cross-group-integration-plan.md` 按新范围改写：
  - 功能列表、命令、目录结构、"本期不做"增加完整性 / 告警 / 审计（week11 评审意见）；
  - 写明 C-MOVE 与 C-GET 都保留（老师要求"给 C"，C 组任选其一对接）；
  - `docs/process/workflow-record.md` 追加本次变更记录。

  验证：README 里列出的每条命令都能在 `pacs --help` 中找到；全文 grep 不再把审计、告警、完整性核查描述为现有功能。

## 8. 集成验证

- [x] 8.1 新建 runtime 跑通端到端，用 `scripts/run-tests.ps1` 重跑全部测试并重新生成 `docs/testing/test-report.md`、日志与截图；`openspec validate --all` 通过。验证：pytest 退出码 0，报告中"通过数 = 用例数"，覆盖矩阵中每条现有需求都有正、反向用例。

## Workflow follow-up

- 学员确认后归档本 change（`openspec archive reduce-scope-week11-review`），归档会更新 `openspec/specs/`：删除 integrity-verification 与 alert-audit 的需求，替换被取代的需求。
- 归档后检查主规格的需求顺序与 `openspec validate --all`；必要时把新 ADDED 的 R2、R5、R7、R8、R13、R20、R24 调回编号顺序。
- 项目之外的课程交付物（需求定义文档、PRD、子系统图、录音）本次不改，是否同步由学员决定。
