# Design

## Context

动机见 proposal.md 的 Why。现状中，完整性、告警、审计与主链耦合很深：

- `store.py` 的成功语义依赖 `audit.ensure_anchor_available()`、审计记录与 `anchor_safely()`。锚点失败时走补偿事务（0xA701）。查重依赖 `Verifier.quick_check()` 和 baselines 表。
- `netserver.py` 的准入拒绝、越权上下文、C-MOVE 目的地校验、关联事件，都直接调用 `audit.append()` 和 `alerts.raise_alert()`。C-MOVE / C-GET 逐张调用 `PacsService.retrieval_dataset()` 做完整性校验。
- `whitelist.py` 的增删改在同一事务里写审计。
- `service.py` 组装 AuditLog、AlertManager、Verifier、HMAC 密钥、周期扫描线程。
- `query.py` 从 `integrity.py` 借用 `INSTANCE_ROW_SQL`，这条 SQL 左连接 baselines 表。
- 控制台六页中三页、命令行 13 个子命令中 4 个，属于被删的能力。
- 数据库 11 张表中 5 张随之失效：baselines、alerts、audit、verifications、findings。

## Goals / Non-Goals

**Goals:**
- 删掉完整性、告警、审计三块代码和数据结构，不留"关掉但还在"的死代码。
- 主链行为（准入、ECHO、STORE、FIND、MOVE、GET 的协议结果）对 A 组和 C 组保持不变；只是不再出现 0xA701、0xC011，以及因完整性失败导致的 0xB000。
- 每条保留或新写的需求都有通过的自动化测试，测试报告重新生成。

**Non-Goals:**
- 不删除 C-MOVE 或 C-GET：老师要求能把影像"给 C"，两种方式都保留（D6）。
- 不改项目之外的课程交付物：`work/submission/模块三_需求定义文档.md`、`outputs/` 下的 PRD、子系统图和录音。学员要求这次只改项目。
- 不为旧 runtime 目录写数据迁移。

## Decisions

### D1 审计 / 告警一律改为标准运行日志
- 用 Python `logging` 记录：
  - 关联拒绝、越权上下文、C-MOVE 目的地不合格、UID 冲突、存储失败、孤儿文件、文件缺失，记 WARNING 或 ERROR；
  - 白名单变更（含前后值）、C-ECHO、关联中断、服务启停，记 INFO。
- `PacsService` 启动时为 `pacs` 日志器加一个 UTF-8 文件处理器，写到 `<runtime>/logs/pacs.log`；控制台输出沿用现有配置。
- 备选方案：保留一张简化的"操作记录"表。否决理由：这本质上就是审计，与老师"不用做审计"的意见相悖，也会让控制台继续需要一个审计页。

### D2 去重用的哈希作为实例的普通字段
- instances 表新增 `dataset_sha256`、`pixel_sha256`、`meta_sha256` 三列，入库时一次算好（沿用 `dicomutil` 中的 `pixel_bytes` / `meta_snapshot` / `meta_hash`）。
- 判定规则：数据集哈希相同，或像素与快照哈希都相同，即为"相同或等价"；其他情况为冲突。
- 删除 HMAC、分块哈希、元数据快照的存储以及密钥文件。
- 备选方案：重复到达时重读库内文件逐字节比较。否决理由：慢，而且又回到了"校验已存副本"，即被删除的完整性能力。

### D3 入库成功语义
- 流程：写临时文件 → fsync → 读回比对 → 原子改名 → 一个事务提交层级与实例（含哈希），成功即返回 0x0000。
- 失败处理：
  - 落盘失败：删临时文件，返回 0xA700；
  - 事务失败或层级冲突：删已改名的文件，返回 0xC0FF / 0xC003。
- 锚点预检、补偿事务和 `_compensate_unanchored` 整体删除。按 UID 加锁保持不变，它是 R12 / CC4 的基础。

### D4 取回直接读文件；读不到就记为失败子操作
- `PacsService.retrieval_dataset()` 改名为 `load_dataset()`：读库内文件并解析后返回。
- 文件缺失或无法解析时记 ERROR 日志，返回只含 SOP 类和实例 UID 的占位数据集。pynetdicom 会在发送前把它计为失败子操作，UID 进入 Failed SOP Instance UID List。
- 这是普通的 I/O 错误处理，不做任何完整性比对。
- 备选方案：让异常直接抛出。否决理由：会中断整个取回，其余实例也发不出去。

### D5 数据库结构与旧 runtime
- SCHEMA 去掉五张表，instances 加三列哈希。
- `Database` 打开时检查 instances 是否有 `dataset_sha256` 列：没有，说明是旧版 runtime，就抛出明确错误，提示"请用新的 runtime 目录或 `pacs init` 重新初始化"。
- 备选方案：自动迁移，把 baselines 的哈希拷进 instances。否决理由：旧 runtime 只有本机演示数据，迁移代码本身又要测试，收益低。

### D6 C-MOVE 与 C-GET 都保留
- "给 C"有两种标准做法：
  - C-MOVE：C 发请求，B 按白名单里登记的 MOVE_DEST 地址另开关联，用 C-STORE 子操作推送；
  - C-GET：C 发请求，B 在同一关联里用 C-STORE 子操作送回，C 需要为存储类协商 SCP 角色。
- 两者都保留，C 组按自己的实现任选其一，不必为了对接改代码。
- 两者的协议行为都不变，只去掉其中的告警和完整性校验。
- 备选方案：只保留其中一种。否决理由：老师的要求是"给 C"，没有限定方式；删掉任何一种都可能让 C 组的现有实现无法对接。

### D7 控制台与命令行
- 控制台的基础页面只保留"服务状态 / 白名单 / 影像库"三个。服务状态去掉告警数、审计链头、锚点状态、调阅策略。删除"告警"标签页徽标；影像库预览不再写审计。
- `badges.py` 只保留白名单状态所需部分：`PALETTE` 中的 success / neutral、`kind_for_enabled`、`contrast_ratio` 和 `BadgeDelegate`。
- 命令行删除 `verify`、`alerts`、`audit`、`tamper` 四个子命令，`status` 输出相应字段。`demo` 改为演示：登记 → ECHO → 入库 → 重复 / 冲突 → 查询 → MOVE / GET → 未登记被拒。

### D8 测试与证据
- 删除 `test_integrity.py`、`test_alert_audit.py`、`test_independent_review_fixes.py`：后者的两项修复（锚点补偿、基线损坏时核查不中断）随功能一起消失。
- 其余测试中对审计 / 告警 / 基线的断言改为：
  - 对运行日志的断言（pytest `caplog`）；
  - 对库中哈希的断言。
- 新增 TC-R19-N2、TC-R21-N3 两个场景的测试。原 TC-R16-P2 迁移为 TC-R11-P2。
- 全部通过后用 `scripts/run-tests.ps1` 重跑。它会重新生成 `docs/testing/` 下的日志、junit、截图和测试报告，这是预期行为：证据应当来自新代码。

## Risks / Trade-offs

- [删除面大，可能漏掉对已删模块的引用] → 删除后用 `grep` 检查 `integrity`、`alerts`、`audit`、`Verifier`、`baseline`、`anchor` 等名字。全套测试必须通过，`openspec validate --all` 也必须通过。
- [文档与代码不一致：README、接口文档、测试报告仍写着审计和完整性] → `test_docs_consistency.py` 会做对照，新增的 TC-R21-N3 也会检查一致性声明中的状态码。
- [失去"库内图像被改能发现"的能力] → 这是老师明确的范围决定，在 README 的"已知限制 / 本期不做"中写明。改动前的版本完整保留在项目外的备份目录，以后需要时可以找回。
- [旧 runtime 目录无法打开] → 给出明确报错与处理办法（D5）；`runtime/` 不进提交包。

## Migration Plan

1. 改动前已把整个项目（不含 .venv、runtime、缓存）备份到 `work/submission/My-Project.bak-20261210-before-scope-cut/`。
2. 按 tasks.md 改代码与测试，全部通过后重新生成测试报告，再归档本 change，归档会更新 `openspec/specs/`。
3. 回滚：用备份目录覆盖回来即可。代码与 openspec 一起回到改动前。

## Open Questions

（无。C-MOVE / C-GET 是否都保留已由学员澄清：老师的要求是"给 C"，两者都保留，见 D6。）
