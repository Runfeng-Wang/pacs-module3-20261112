# dicom-comm-log Specification

## Purpose
规定 PACS B 的 DICOM 通信日志：记录每个关联的建立、协商、拒绝与结束，以及每个 DIMSE 请求和最终响应（通信时间、双方 AE Title、对端 IP 与端口、协商的 SOP Class 与传输语法、状态码、耗时和错误信息），提供 INFO / TRACE 两级开关、查看和导出，供跨组联调时定位问题。来源：2026-12-10 模块三作业要求（change add-dicom-comm-log）。

## Requirements

### Requirement: R25 关联建立与协商的通信日志
系统 SHALL 在运行日志文件中以 `dicom` 类别记录每个 DICOM 关联的建立过程。每行 SHALL 带有日期、精确到毫秒的时间、级别、关联号，以及对端 AE Title、IP 和端口。

需要记录的内容：
- 关联被接受时：记录主叫 AE、被叫 AE、对端 IP 端口、接受与提议的上下文个数，并逐个记录接受的表示上下文（SOP Class 名称与 UID、选中的传输语法）。
- 表示上下文被拒时：逐个记录被拒的上下文、拒绝原因（抽象语法不支持 / 传输语法不支持 / 对端角色不允许），以及对端提议的传输语法。
- 关联被拒绝时：以 WARNING 记录 result、source、reason 的数值与含义，白名单拒绝时还要写明拒绝原因。超过关联上限的临时拒绝（2,3,2）同样记录。
- 关联释放或中止时：记录持续时间和已处理的操作数。

#### Scenario: TC-R25-P1 接受的关联记录双方 AE、对端地址与协商结果
- **WHEN** CT_SIM_1 以 Explicit VR Little Endian 提议 CT Image Storage，关联建立后发送 1 张 CT 再释放
- **THEN** 日志中有一行 “Association accepted”，含 CT_SIM_1、PACS_B、127.0.0.1 与对端端口；有一行 “Accepted context”，含 “CT Image Storage” 与 “Explicit VR Little Endian”；有一行 “Association released”，含持续时间

#### Scenario: TC-R25-N1 拒绝的关联记录拒绝结果与原因
- **WHEN** 未登记的 ROGUE 请求关联
- **THEN** 日志中有一行 WARNING 的 “Association rejected”，含 ROGUE、对端 IP 端口、“result=1”“source=1”“reason=3” 与其含义，以及“未登记”

#### Scenario: TC-R25-N2 传输语法未获接受时记录被拒的上下文
- **WHEN** 已登记的 CT_SIM_1 只以 Deflated Explicit VR Little Endian 提议 CT Image Storage，并尝试发送 1 张 CT
- **THEN** 日志中有一行 “Rejected context”，含 “CT Image Storage”、“transfer syntax(es) not supported” 与 “Deflated Explicit VR Little Endian”；日志中没有该实例 UID 的 C-STORE-RQ 记录

#### Scenario: TC-R25-N3 超过关联上限的临时拒绝也被记录
- **WHEN** max_associations=1 时，第二个关联在第一个关联保持期间请求建立
- **THEN** 第二个关联收到 A-ASSOCIATE-RJ（2,3,2），日志中有一行 WARNING 的 “Association rejected”，含 “result=2”“source=3”“reason=2” 与 “local-limit-exceeded”

### Requirement: R26 DIMSE 操作的通信日志
系统 SHALL 以 `dicom` 类别记录每个收到的 DIMSE 请求和发出的最终响应。

请求行 SHALL 包含：服务类型、Message ID、SOP Class、所用表示上下文的传输语法。C-STORE 还要记录实例 UID；C-FIND / C-MOVE / C-GET 还要记录信息模型、查询级别和查询键；C-MOVE 还要记录目的地 AE。

最终响应行 SHALL 包含：状态码（十六进制）与含义、从收到请求到发出响应的耗时（毫秒），以及 ErrorComment（如有）。C-FIND 还要记录匹配数；C-MOVE / C-GET 还要记录完成、失败、警告计数和失败实例 UID。

日志级别规则：成功的响应记 INFO；警告、取消和对端原因的失败记 WARNING；服务器内部原因的失败（0xA700、0xC0FF）记 ERROR。C-MOVE 向目的地发起出站关联时，系统 SHALL 记录出站关联的目的地地址和建立结果。

#### Scenario: TC-R26-P1 C-ECHO 与 C-STORE 成功的请求与响应
- **WHEN** CT_SIM_1 先发 C-ECHO，再发送 1 张 CT
- **THEN** 日志依次出现：“Received C-ECHO-RQ”、“Sent C-ECHO-RSP” 含 “status=0x0000 (Success)” 与耗时、“Received C-STORE-RQ” 含 “CT Image Storage” 与该实例 UID 及传输语法、“Sent C-STORE-RSP” 含 “status=0x0000”

#### Scenario: TC-R26-N1 接收端存储失败时记录请求、状态码与错误
- **WHEN** 通过故障注入让写文件失败，CT_SIM_1 发送 1 张 CT
- **THEN** 日志中有该实例 UID 的 “Received C-STORE-RQ”，以及一行 ERROR 的 “Sent C-STORE-RSP”，含 “status=0xA700” 与 ErrorComment；同一关联号下还有 `store` 类别的落盘失败记录

#### Scenario: TC-R26-P2 查询成功但无匹配记录
- **WHEN** WS_SIM_1 以 PatientID=NOBODY 发起 STUDY 级 C-FIND
- **THEN** 日志中 “Received C-FIND-RQ” 一行含 “level=STUDY” 与 “PatientID=NOBODY”；“Sent C-FIND-RSP” 一行含 “status=0x0000 (Success)” 与 “matches=0”

#### Scenario: TC-R26-N2 查询失败时记录状态码与错误原因
- **WHEN** WS_SIM_1 发起 SERIES 级 C-FIND，但没有给出上层唯一键 StudyInstanceUID
- **THEN** 对端收到 0xA900 和 ErrorComment；日志中 “Sent C-FIND-RSP” 一行为 WARNING，含 “status=0xA900”、查询失败原因，并且不含 “matches=0”

#### Scenario: TC-R26-P3 C-MOVE 与 C-GET 记录目的地、出站关联与子操作计数
- **WHEN** WS_SIM_1 把 5 张的检查 C-MOVE 到 WS_SIM_1，再以 C-GET 取回同一检查
- **THEN** 日志中 C-MOVE 请求行含 “destination=WS_SIM_1”；有一行出站关联已建立的记录，含 WS_SIM_1 的登记地址与端口；“Sent C-MOVE-RSP” 一行含 “status=0x0000”“completed=5”“failed=0”；“Sent C-GET-RSP” 一行含 “completed=5”

#### Scenario: TC-R26-N3 C-GET 子操作全部失败时记录失败实例
- **WHEN** WS_SIM_2 发起 C-GET，但没有为 CT Image Storage 协商 SCP 角色
- **THEN** 日志中 “Sent C-GET-RSP” 一行为 WARNING，含 “status=0xA702”、“failed=5” 和至少一个失败实例 UID

### Requirement: R27 日志级别开关与查看
`dicom` 类别的日志级别 SHALL 可在 `INFO`（默认）与 `TRACE` 之间切换，切换方式有三种：配置项 `dicom_log_level`、命令 `pacs log level <INFO|TRACE>`、控制台"通信日志"页的级别选择。

切换规则：
- 服务运行中切换 SHALL 对之后的日志立即生效，并写回配置文件。
- 非法级别 SHALL 被拒绝，配置保持不变。

TRACE 级别 SHALL 额外记录：对端提议的每个表示上下文、每个 C-FIND 待定响应、每个 C-MOVE / C-GET 的 C-STORE 子操作及其状态。

系统 SHALL 提供查看方式：
- 命令 `pacs log show` 显示最近的日志；
- 控制台"通信日志"页以表格显示最近的日志，表格 MUST NOT 允许编辑。

#### Scenario: TC-R27-P1 TRACE 级别记录更细的内容
- **WHEN** 在 INFO 与 TRACE 两种级别下各做一次相同的 C-FIND（2 个匹配）和 C-GET
- **THEN** TRACE 下的日志含 “Proposed context”、“Sent C-FIND-RSP (Pending”、C-GET 子操作的 “C-STORE-RQ (sub-operation)” 记录；INFO 下的日志不含这三类记录，但仍含请求行和最终响应行

#### Scenario: TC-R27-P2 运行中切换级别立即生效并写回配置
- **WHEN** 服务以 INFO 运行时调用级别切换改为 TRACE，随后 WS_SIM_1 发起 C-FIND
- **THEN** 切换之后的日志出现 TRACE 行，配置文件中的 dicom_log_level 为 TRACE，日志中有一行级别变更记录

#### Scenario: TC-R27-N1 非法级别被拒绝
- **WHEN** 执行 `pacs log level VERBOSE`
- **THEN** 命令以退出码 2 结束并提示可选值，配置文件中的 dicom_log_level 不变

#### Scenario: TC-R27-P3 控制台通信日志页显示并切换级别
- **WHEN** 在 QT_QPA_PLATFORM=offscreen 下打开有通信记录的控制台，切到"通信日志"页，把级别从 INFO 改为 TRACE
- **THEN** 表格显示含 “Association accepted” 的行，所有单元格不可编辑；服务的 dicom 日志级别变为 TRACE；保存该页截图

### Requirement: R28 通信日志导出
系统 SHALL 提供通信日志导出功能，入口有两个：命令 `pacs log export --out <文件>` 和控制台"通信日志"页的"导出"按钮。

筛选条件（可组合）：
- 时间范围：`--since` / `--until`，格式 `YYYY-MM-DD HH:MM[:SS]`，或只写 `HH:MM[:SS]` 表示当天；
- 对端 AE：精确匹配关联上下文中的 AE；
- 最低级别：TRACE / INFO / WARNING / ERROR；
- 类别：默认 `dicom`，可选 `all` 或逗号分隔的类别列表；
- 包含文字。

导出格式：
- `log`（默认）：保留原始行，文件头以 `#` 开头，写明导出时间、来源文件、筛选条件和行数；
- `csv`：列为日期、时间、级别、类别、关联号、对端 AE、对端地址、消息，UTF-8 带 BOM，便于用 Excel 打开。

导出 SHALL 只读取日志，MUST NOT 修改、截断或轮转日志文件。没有匹配的记录时 SHALL 仍生成只含文件头的文件，并报告 0 行。非法筛选条件 SHALL 被拒绝，不生成文件。

#### Scenario: TC-R28-P1 按对端 AE 导出原格式日志
- **WHEN** CT_SIM_1 与 WS_SIM_1 都与服务器通信后，执行 `pacs log export --out a.log --ae CT_SIM_1`
- **THEN** 退出码 0 并报告导出行数；a.log 的文件头写明 “ae=CT_SIM_1”；所有记录行的关联上下文都是 CT_SIM_1，没有 WS_SIM_1 的记录；导出前后 pacs.log 的内容哈希不变

#### Scenario: TC-R28-P2 导出 CSV 并按字段分列
- **WHEN** 执行 `pacs log export --out a.csv --format csv --level INFO`
- **THEN** a.csv 以 UTF-8 BOM 开头，表头为 日期、时间、级别、类别、关联号、对端AE、对端地址、消息；行数等于报告的导出行数；没有 TRACE 行

#### Scenario: TC-R28-P3 控制台导出
- **WHEN** 在控制台"通信日志"页把对端 AE 筛选设为 CT_SIM_1，点击"导出"并指定文件
- **THEN** 文件生成，记录行只含 CT_SIM_1，页面提示导出的行数

#### Scenario: TC-R28-N1 没有匹配记录时导出空结果
- **WHEN** 执行 `pacs log export --out none.log --ae NOBODY`
- **THEN** 退出码 0，提示导出 0 行；none.log 只有以 # 开头的文件头

#### Scenario: TC-R28-N2 非法时间条件被拒绝
- **WHEN** 执行 `pacs log export --out bad.log --since yesterday`
- **THEN** 退出码 2，提示时间格式，bad.log 没有生成
