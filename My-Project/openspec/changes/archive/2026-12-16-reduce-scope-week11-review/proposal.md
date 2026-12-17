# Proposal

## Why

week11 需求评审时，课程老师明确了本项目（项目 B · PACS 图像服务器）的本期范围：只需完成白名单准入、连通、接收入库、查询调阅，不用做完整性核查、告警和审计。学员事后转述老师看完评审汇报 PPT 后的意见：不需要审计，只要能接受 A 组发来的影像、存储、查找、把影像给 C 组，再加上白名单准入。现有实现把大量工作放在了这三块上：
- 入库的"成功"绑定了基线与审计锚点；
- 调阅前要逐张校验；
- 控制台有六页里的三页、命令行有一半命令都围绕它们。

这让系统比本期需要的复杂得多，也让 week13 方案评审、week15 交付评审的讲解重心偏离老师要求的主链。现在收缩，可以在交付评审前把主链做简单、做稳。

## What Changes

- **BREAKING** 删除完整性核查与调阅阻断：
  - 不再为实例建立受 HMAC 保护的基线（R14）；
  - 去掉"完整性核查"功能和 `pacs verify` 命令（R15）；
  - C-MOVE / C-GET 发送前不再逐张校验、阻断（R16）。
- **BREAKING** 删除告警与哈希链审计：
  - 不再生成、聚合、确认告警（R17）；
  - 不再写哈希链审计、锚点文件，也没有审计校验和导出（R18）。
  - 原先写审计或告警的地方，一律改为写**普通运行日志**（Python logging，输出到控制台和 `runtime/<名称>/logs/pacs.log`）。
- 修改准入与连通（R1–R4）：拒绝关联、拒绝越权服务、白名单变更时，改为记录运行日志；白名单变更的日志保留变更前后值。准入判定本身不变。
- 修改接收入库：
  - **R5**：成功语义改为"原样落盘 + fsync + 读回比对 + 同一事务提交索引"后返回 0x0000。删除状态码 0xA701，失败仍不留索引和文件。
  - **R7**：重复判定只和库中记录的哈希比较。相同或内容等价返回 0x0000；不同返回 0xC010 并隔离新数据。删除 0xC011"已存副本损坏"（它依赖完整性子系统）。
  - **R8**：去掉"篡改类告警"和审计相关措辞。
  - **R12**：验收中的"与基线一致"改为与库中记录的 dataset_sha256 一致。
  - **R13**：传输中断只记日志。
  - **R19**：重启后不再要求通过完整性核查；孤儿文件仍移入隔离区，改为记录警告日志。
- 修改查询与调阅：
  - **R10**：目的地不合格仍返回 0xA801、不外连，改为记录日志；
  - **R10、R11**：取回时直接读取库内文件发送，验收中的"与基线一致"改为与库中记录的 dataset_sha256 一致。
  - **C-MOVE 与 C-GET 本期都保留**。老师要求的是能把影像"给 C"，两种取回方式都能做到：C-MOVE 由 B 另开关联推送到 C 登记的接收端，C-GET 在 C 发起的同一关联里取回。两者都保留，C 组按自己的实现任选其一对接。
- 修改管理入口：
  - **R20**：控制台的基础页面只保留服务状态、白名单、影像库三个，命令行去掉 verify / alerts / audit / tamper。
  - 删除告警徽章与告警页概览（R22、R23）。
  - **R24**：只保留白名单"启用 / 停用"状态徽章。
- 修改接口文档要求（R21）：一致性声明删去审计、完整性、告警相关的状态码和说明；五种服务的对接要求不变。
- 删除演示用的篡改注入（`pacs tamper`、`sim/tamper.py`），演示脚本相应简化。

## Capabilities

### New Capabilities

（无）

### Modified Capabilities

说明：场景要删掉或改名的需求，用"REMOVED 旧需求 + 用同一编号 ADDED 新需求"表达，因为 OpenSpec 不允许 MODIFIED 丢弃场景。需求编号 R1–R24 保持不变。

- `dicom-access-control`：
  - R1、R3、R4 MODIFIED：审计改为运行日志；
  - R2 以"R2 白名单准入与拒绝日志"取代：准入判定规则不变，告警改为日志。
- `image-ingest`：
  - R5 以"R5 落盘并提交索引后才确认成功"取代：去掉基线、锚点，删除 0xA701；
  - R7 以"R7 重复实例按哈希判定与 UID 冲突隔离"取代：删除 0xC011；
  - R8 以"R8 患者—检查—序列—实例层级组织"取代；
  - R13 以"R13 传输中断只记日志"取代；
  - R12、R19 MODIFIED：比对对象改为库中记录；对账改记日志，并新增"文件缺失"场景。
- `query-retrieve`：
  - R10、R11 MODIFIED：去掉告警，比对对象改为库中记录；
  - 原 R16 的"无损语法转换"场景并入 R11。
- `integrity-verification`：REMOVED R14、R15、R16，整个能力不再提供。
- `alert-audit`：REMOVED R17、R18，整个能力不再提供。
- `admin-console`：
  - R20 以"R20 精简后的管理控制台与命令行"取代；
  - REMOVED R22、R23；
  - R24 以"R24 白名单状态徽章"取代。
- `dicom-conformance`：R21 MODIFIED，文档只描述本期行为；新增"文档与实现的状态码一致"场景。

## Impact

- **代码**（`src/pacs_server/`）：
  - 删除 `integrity.py`、`alerts.py`、`audit.py`、`sim/tamper.py`；
  - 修改 `store.py`、`service.py`、`netserver.py`、`whitelist.py`、`query.py`、`db.py`（表结构）、`config.py`、`util.py`、`cli.py`、`demo.py`、`gui/app.py`、`gui/badges.py`；
  - 入库所需的哈希计算移入 `dicomutil.py` / `store.py`。
- **数据**：
  - 数据库删除 baselines / alerts / audit / verifications / findings 五张表；
  - instances 表新增 dataset_sha256、pixel_sha256、meta_sha256 三列；
  - 旧的 runtime 目录需要重新初始化，属于 **BREAKING**，但只影响本机演示数据。
- **测试**：
  - 删除 `test_integrity.py`、`test_alert_audit.py`、`test_independent_review_fixes.py` 中与基线 / 锚点相关的用例；
  - 修改其余测试中对审计、告警、基线的断言；
  - GUI 徽章测试收缩到白名单状态徽章。
- **文档**：`README.md`、`docs/interface/dicom-conformance-statement.md`、`docs/known-issues.md`、`docs/testing/test-report.md`（重新生成）。`docs/requirements-discussion/` 是历史记录，保持不动。
- **外部对接**：
  - 对 A 组：C-STORE 不再返回 0xA701、0xC011；
  - 对 C 组：C-FIND / C-MOVE / C-GET 接口不变，取回时不再因完整性失败而出现 0xB000。
