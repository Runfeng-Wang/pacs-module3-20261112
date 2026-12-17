# PACS B（实验原型）DICOM 一致性声明 / 互联接口文档

> 目的：让 A 组（采集）与 C 组（阅片）的对端只看本文档就能对接。
> 版本：pacs-b-prototype 0.1.0（2026-11-12）；本文 2026-12-16 按 week11 需求评审精简范围后修订，并新增第 10 节“DICOM 通信日志”。实现：Python 3.12 + pynetdicom 3.0.4 + pydicom 3.0.2。
> Implementation Class UID：`2.25.168856098296771086472905059958299090808`；Implementation Version Name：`PACS_B_0_1_0`。
> 结构参照 DICOM PS3.2，但这**不是**正式的产品一致性声明。所有参数都是“实验基线假设，未经医院客户确认”。
> **跨组真实联调尚未执行**（见 `cross-group-integration-plan.md`）。

证据级别：E0 = 仅声明；E1 = 单元测试；E2 = pynetdicom 真实 TCP 回环；E3 = DCMTK 3.7.1 独立实现回环；H = 真人；X = 跨组跨主机（**未执行**）。

## 1. 网络与关联参数

| 项 | 默认值 | 说明 |
|---|---|---|
| AE Title | `PACS_B` | 可在 `runtime/pacs.json` 修改；被叫 AE 必须与之一致，否则 RJ(1,1,7) |
| 监听地址 / 端口 | `127.0.0.1:11112` | 跨组联调时改为局域网地址（`pacs init --host <IP>`），并由用户自行放行 Windows 防火墙。本原型不修改系统设置 |
| 最大关联数 | 20 | 超过时 A-ASSOCIATE-RJ（result=2 transient，source=3，reason=2 local-limit-exceeded），稍后重试即可（E2：TC-CC3-N1） |
| 最大 PDU（接收） | 16384 字节 | 可配置 |
| ACSE / DIMSE / 网络超时 | 30 s / 60 s / 60 s | 可配置 |
| 安全 | 无 TLS、无 User Identity | 准入基于 AE Title + IP（不是认证） |
| 异步操作窗口 | 不支持（1,1） | |

## 2. 准入登记（对接前必须完成）

对端向 B 的管理员提供以下信息，由管理员用 `pacs peer add` 或控制台“白名单”页登记。变更对新关联**立即生效**，无需重启。

| 字段 | 要求 |
|---|---|
| AE Title | 1–16 个可打印 ASCII 字符，不含反斜杠，不能全为空格；区分大小写；去掉首尾空格后精确匹配 |
| IP | 对端发起连接时的源 IP（精确匹配，IPv4 / IPv6） |
| 角色 | `STORE`（向 B 发 C-STORE）、`QUERY`（C-FIND）、`RETRIEVE`（C-MOVE / C-GET）、`MOVE_DEST`（作为 C-MOVE 目的地） |
| 端口 | 角色含 `MOVE_DEST` 时必填：对端存储 SCP 的监听端口 |

关联拒绝（E2：TC-R1-N1、TC-R2-*、TC-R25-N1 / N3；E3：DCMTK 未登记 AE）。每次拒绝都在 B 的通信日志中记一行 WARNING（第 10 节），含拒绝码及其含义和下表的原因代码：

| 情形 | A-ASSOCIATE-RJ | 日志中的原因代码 |
|---|---|---|
| Calling AE 未登记 | result=1, source=1, reason=3 | UNREGISTERED_PEER（“未登记”） |
| AE 已登记但源 IP 不符 | 1, 1, 3 | PEER_ADDRESS_MISMATCH |
| 条目已停用 | 1, 1, 3 | PEER_DISABLED |
| 被叫 AE 不是 `PACS_B` | 1, 1, 7 | WRONG_CALLED_AE |
| 关联数达到上限 | 2, 3, 2 | local-limit-exceeded（附当前 max_associations） |

表示上下文按角色授权（E2：TC-R3-*）：不具备相应角色的上下文在协商时被拒（result=3 abstract-syntax-not-supported），通信日志中逐个记录被拒的上下文，并注明“not allowed for the peer's whitelist roles”。

## 3. B 作为 SCP 支持的服务

| 服务 | SOP Class UID | 证据 |
|---|---|---|
| Verification | 1.2.840.10008.1.1 | E2 + E3 |
| Storage（120 个存储类，见附录 A `storage-sop-classes.md`） | 例：CT 1.2.840.10008.5.1.4.1.1.2；VL Endoscopic 1.2.840.10008.5.1.4.1.1.77.1.1；SC 1.2.840.10008.5.1.4.1.1.7 | CT：E2 + E3；内镜、SC：E2；其余：E0 |
| Patient Root Q/R FIND | 1.2.840.10008.5.1.4.1.2.1.1 | E2（TC-R8-*） |
| Study Root Q/R FIND | 1.2.840.10008.5.1.4.1.2.2.1 | E2 + E3 |
| Patient Root Q/R MOVE | 1.2.840.10008.5.1.4.1.2.1.2 | E0（与 Study Root 共用实现） |
| Study Root Q/R MOVE | 1.2.840.10008.5.1.4.1.2.2.2 | E2 + E3 |
| Patient Root Q/R GET | 1.2.840.10008.5.1.4.1.2.1.3 | E0（与 Study Root 共用实现） |
| Study Root Q/R GET | 1.2.840.10008.5.1.4.1.2.2.3 | E2 + E3 |

**不支持**（协商时拒绝，result=3）：**Storage Commitment Push Model 1.2.840.10008.1.20.1**（E2：TC-R21-N1），以及 MWL、MPPS、N-服务、DICOMweb / WADO、HL7。

### 3.1 传输语法（存储类，按 B 的优先顺序选择）

| 顺序 | 传输语法 | UID |
|---|---|---|
| 1 | Explicit VR Little Endian | 1.2.840.10008.1.2.1 |
| 2 | Implicit VR Little Endian | 1.2.840.10008.1.2 |
| 3 | JPEG Lossless SV1 | 1.2.840.10008.1.2.4.70 |
| 4 | JPEG-LS Lossless | 1.2.840.10008.1.2.4.80 |
| 5 | JPEG 2000 Lossless | 1.2.840.10008.1.2.4.90 |
| 6 | RLE Lossless | 1.2.840.10008.1.2.5 |
| 7 | JPEG Baseline (8-bit) | 1.2.840.10008.1.2.4.50 |
| 8 | JPEG 2000 | 1.2.840.10008.1.2.4.91 |
| 9 | Explicit VR Big Endian（已退役，兼容用） | 1.2.840.10008.1.2.2 |

- 对一个提议了多个传输语法的上下文，B 按上表顺序选第一个匹配项（pynetdicom 的接受方规则）。
- 压缩数据**原样保存、不解码**；未列出的语法（例如 Deflated 1.2.840.10008.1.2.1.99）会被拒（result=4，E2：TC-R21-N2）。
- Q/R 上下文只接受 Explicit / Implicit VR LE。
- 证据：未压缩语法为 E2 / E3；压缩语法为 E0（本期没有压缩样本）。

## 4. C-STORE（A 组 → B）

**成功语义**：B 返回 `0x0000`，表示该实例已原样写盘并 fsync、读回校验，并在同一个数据库事务中提交了索引（含该实例的 dataset / pixel / meta 哈希，用于识别重发）。
**这不是 Storage Commitment**：B 不发送 N-EVENT-REPORT，也不承诺长期保管。需要存储承诺的对端，本期无法获得。

B 保存的是 C-STORE 中**收到的网络数据集字节**；文件的 File Meta 由 B 生成（ImplementationClassUID 为 B 的，SourceApplicationEntityTitle 为发送方 AE）。B 不保存设备源文件的 File Meta 与前导。

| 状态 | 含义 | SCU 处置建议 |
|---|---|---|
| 0x0000 | 已持久化并提交索引；或同一实例重复发送（字节相同或内容等价），B 保留已存副本 | 视为已送达 |
| 0xA700 | Out of Resources：落盘失败（磁盘满或权限问题） | 可稍后重试；同时通知 B 管理员 |
| 0xA900 | 数据集 SOP Class UID 与请求不符 | 不要重试，修正数据 |
| 0xC001 | 缺少必需属性（SOPClassUID / SOPInstanceUID / StudyInstanceUID / SeriesInstanceUID），ErrorComment 列出缺失项 | 不要重试，修正数据 |
| 0xC002 | 数据集 SOPInstanceUID 与请求的 Affected SOP Instance UID 不一致 | 不要重试，修正数据 |
| 0xC003 | 层级冲突：Series 已属于另一个 Study，或 Study 已属于另一个 PatientID | 不要重试，联系 B 管理员核对 UID |
| 0xC004 | 数据集无法解析 | 不要重试 |
| 0xC010 | 同一 SOP Instance UID 已存在但内容不同（像素或元数据）；新数据已隔离 | 不要用同一 UID 重发改动后的数据（DICOM 规定内容变化必须用新 UID） |
| 0xC0FF | 内部事务失败（数据库） | 可稍后重试；同时通知 B 管理员 |
| 0x0124 | Refused: Not Authorized（纵深防御：对端没有 STORE 角色） | 申请 STORE 角色 |

说明：PS3.4 没有为“同 UID 内容冲突”等情形定义专用码，因此 B 使用 C-STORE 失败类的 Cxxx（Cannot Understand）区段，并附 ErrorComment（ASCII，不超过 64 字符）。SCU 按“失败”类别处理即可。

传输中断（A-ABORT 或 TCP 断开）：未完成的实例不入库，B 只在通信日志中记一行 INFO 的 “Association aborted”；重连后重发即可，不会产生重复（E2：TC-R13-P1）。

失败时 B 的通信日志里有该实例 UID 的 “Received C-STORE-RQ” 和带状态码与 ErrorComment 的 “Sent C-STORE-RSP”；0xA700 / 0xC0FF 记为 ERROR，并在同一关联号下有 `store` 类别的原因记录（TC-R26-N1）。

## 5. C-FIND（C 组 → B）

- 信息模型：Patient Root（PATIENT / STUDY / SERIES / IMAGE）、Study Root（STUDY / SERIES / IMAGE）。
- 只支持分层查询。必须给出上层唯一键，否则返回 `0xA900`：
  - Patient Root：STUDY 级需要 PatientID；SERIES 级需要 PatientID + StudyInstanceUID；IMAGE 级再加 SeriesInstanceUID。
  - Study Root：SERIES 级需要 StudyInstanceUID；IMAGE 级需要 StudyInstanceUID + SeriesInstanceUID。
- 支持的键（既可作匹配键，也可作返回键）：
  - PATIENT：PatientName、PatientID、IssuerOfPatientID、PatientBirthDate、PatientSex、NumberOfPatientRelatedStudies / Series / Instances
  - STUDY：StudyInstanceUID、StudyDate、StudyTime、AccessionNumber、StudyID、StudyDescription、ReferringPhysicianName、ModalitiesInStudy、NumberOfStudyRelatedSeries、NumberOfStudyRelatedInstances
  - SERIES：SeriesInstanceUID、Modality、SeriesNumber、SeriesDescription、NumberOfSeriesRelatedInstances
  - IMAGE：SOPInstanceUID、SOPClassUID、InstanceNumber
  - 不支持的键原样返回为空值；序列（SQ）键返回空序列。
- 匹配规则：
  - 空值 = 通用匹配
  - 单值精确匹配（PN 不区分大小写，其他区分）
  - 通配符 `*`、`?`
  - DA / TM 范围 `A-B`、`-B`、`A-`
  - UI 用反斜杠分隔的 UID 列表
  - 多值查询（如 `ModalitiesInStudy=CT\ES`）任一匹配即可
- 响应：每个匹配一个 `0xFF00`，最后 `0x0000`；无匹配时直接 `0x0000`（TC-R9-N1）。响应中 SpecificCharacterSet = `ISO_IR 192`（UTF-8），RetrieveAETitle = `PACS_B`。查询请求可以使用 ISO_IR 192 编码中文姓名（TC-R9-P2）。
- 查询失败（`0xA900` 等）时，最终响应附 ErrorComment（ASCII，不超过 64 字符），例如 `Missing unique key StudyInstanceUID for SERIES level`（TC-R26-N2）。
- C-CANCEL：以 `0xFE00` 结束（TC-R9-N3）。
- **调阅的“期望张数”**：请用 STUDY / SERIES 级返回的 `NumberOfStudyRelatedInstances` / `NumberOfSeriesRelatedInstances`。

## 6. C-MOVE（C 组 → B → C 组的存储 SCP）

- 目的地地址**只从 B 的白名单取**：条目必须已启用、具有 `MOVE_DEST` 角色并登记了端口。请求中的其他地址信息一概不用。
- 取回级别：PATIENT（Patient Root）、STUDY、SERIES、IMAGE，使用该级别的唯一键（可以是 UID 列表）。
- 子操作：B 作为存储 SCU 连接目的地，为每个涉及的 SOP 类提议“原存储语法 + Explicit VR LE + Implicit VR LE”。未压缩语法之间的转换是无损的，像素字节不变，库内文件也不变（TC-R11-P2）。
- 状态：

| 状态 | 含义 |
|---|---|
| 0xFF00 | 进行中（带剩余 / 完成 / 失败 / 警告计数） |
| 0x0000 | 全部子操作成功 |
| 0xB000 | 部分子操作失败；Identifier 中的 Failed SOP Instance UID List (0008,0058) 列出失败实例 |
| 0xA702 | 全部子操作失败 |
| 0xA801 | **两种原因**：① 目的地未登记 / 已停用 / 不具备 MOVE_DEST（B 不发起任何外连，通信日志记 WARNING “C-MOVE destination … refused … no outbound association was made”）；② 目的地已登记但连不上（pynetdicom 行为，通信日志有出站关联被拒 / 中止的记录，最终响应行注明 “outbound association to the destination could not be established”） |
| 0xA900 | 取回标识符缺少该级别唯一键（B 会先与已登记目的地建立关联，再返回此状态） |
| 0xFE00 | 已取消 |

- **调阅成功判据（C 组请照此实现）**：最终状态 `0x0000`，并且“完成数 = C-FIND 给出的期望张数”、失败数为 0。
- B 读取库内文件后直接发送，不做内容比对。库内文件缺失或无法解析时，该实例的子操作失败并列入 Failed SOP Instance UID List，其余实例照常发送，B 的运行日志记一行 ERROR（TC-U-SVC-2）。
- **C-MOVE 与 C-GET 本期都提供**，C 组按自己的实现任选其一：C-MOVE 需要 C 组在 B 登记 `MOVE_DEST` 和存储端口，由 B 另开关联推送；C-GET 在同一关联中取回，不需要 C 组开放端口，但要协商 SCP 角色（第 7 节）。

## 7. C-GET（C 组 ← B，同一关联）

- 对端必须为希望接收的存储类提议表示上下文，并通过 SCP/SCU Role Selection 协商 **SCP 角色**；否则这些子操作失败，最终 `0xA702` / `0xB000`（TC-R11-N1）。
- 状态与计数同 C-MOVE（没有 0xA801）。支持 C-CANCEL（`0xFE00`，TC-R11-N2）。库内文件读取失败的处理同上。

## 8. 对接示例命令

A 组（采集端）发送图像，以 DCMTK 为例（E3 已在本机回环中验证）：

```
echoscu  -aet <你的AE> -aec PACS_B <B的IP> 11112
storescu -aet <你的AE> -aec PACS_B <B的IP> 11112 image1.dcm image2.dcm
```

C 组（阅片端）：

```
findscu -S -aet <你的AE> -aec PACS_B -k QueryRetrieveLevel=STUDY -k PatientID=SYN0001 -k StudyInstanceUID -k NumberOfStudyRelatedInstances <B的IP> 11112
movescu -S -aet <你的AE> -aem <你的AE> -aec PACS_B --port <你的存储端口> -od out -k QueryRetrieveLevel=STUDY -k StudyInstanceUID=<UID> <B的IP> 11112
getscu  -S -aet <你的AE> -aec PACS_B -od out -k QueryRetrieveLevel=STUDY -k StudyInstanceUID=<UID> <B的IP> 11112
```

## 9. 已知限制

- 没有 TLS，AE + IP 可被伪造。
- 不支持关系查询。
- 不支持 Storage Commitment。
- 不转码存储。
- 压缩传输语法和其余 117 个存储类只做了声明（E0）。
- 中文姓名只验证了 ISO_IR 192，未验证 GB18030。
- 单机部署，没有高可用。

- 通信日志中的查询键可能含患者姓名等个人信息，导出文件需按个人信息管理（第 10 节）。

完整列表见 `../known-issues.md`。

## 10. DICOM 通信日志（add-dicom-comm-log，R25–R28）

联调出问题时，双方可以各自导出本端的通信日志对照。B 的通信日志与 Orthanc 的 `--verbose` / `--trace-dicom` 日志作用相同，格式是 B 自己的（见下）。本机已用 Orthanc 1.13.1 作为对端做过回环验证（`scripts/run_comm_scenarios.py` 场景 21–31）：同一次操作在两边日志里可以按时间、AE Title、SOP Instance UID 与状态码一一对上。

### 10.1 位置、格式与级别

- 文件：`<runtime>/logs/pacs.log`，UTF-8，按 10 MB 轮转、保留 5 个旧文件（`pacs.log.1` 最新 … `pacs.log.5` 最旧）。通信记录属于 `dicom` 类别；同一文件中还有 `store`（入库）、`admin`（白名单变更）、`service`（启停、级别切换）类别。
- 行格式：`日期 时间.毫秒 级别 [类别] [#关联号 对端AE@IP:端口] 消息`，例如：

```
2026-12-16 10:00:00.120 INFO    [dicom] [#3 CT_SIM_1@127.0.0.1:50001] Association accepted: CT_SIM_1 (127.0.0.1:50001) -> PACS_B | contexts accepted 1/1 | peer max PDU 16382
```

- 关联号：B 收到的每个关联按顺序编号 `#N`；C-MOVE 时 B 向目的地发起的出站关联记为 `#N>out`（N 为发起 C-MOVE 的入站关联）。与关联无关的行写 `[-]`。
- 级别（`dicom_log_level`，默认 INFO；切换见 10.3）：

| 级别 | 记录的内容 |
|---|---|
| INFO | 关联接受 / 拒绝 / 释放 / 中止；逐个接受和被拒的表示上下文（SOP Class、传输语法、拒绝原因）；每个 DIMSE 请求与最终响应 |
| TRACE | INFO 的全部，另加：对端提议的每个表示上下文（含提议的传输语法）、每个 C-FIND 待定响应、C-MOVE / C-GET 的每个 C-STORE 子操作及其状态 |

- 最终响应的日志级别：成功记 INFO；警告、取消和对端原因的失败（0xA900、0xC0xx、0xA801、0xA702、0xB000、0xFE00 等）记 WARNING；B 内部原因的失败（0xA700、0xC0FF）记 ERROR。关联被拒一律记 WARNING。

### 10.2 每类记录包含的字段

| 记录 | 字段 |
|---|---|
| Association accepted | 主叫 AE、对端 IP 与端口、被叫 AE、接受 / 提议的上下文个数、对端最大 PDU |
| Accepted context / Rejected context | 上下文编号、SOP Class 名称与 UID、选中的传输语法（接受时）或拒绝原因与对端提议的传输语法（被拒时）、B 的角色 |
| Association rejected | 主叫 AE、对端 IP 与端口、被叫 AE、result / source / reason 的数值与含义、B 的拒绝原因代码 |
| Association released / aborted | 持续时间、处理的操作数 |
| Received C-ECHO/STORE/FIND/MOVE/GET-RQ | Message ID、SOP Class 或信息模型、所用传输语法；C-STORE 另有实例 UID 与数据集字节数；查询 / 取回另有级别、查询键与返回键；C-MOVE 另有目的地 AE |
| Sent …-RSP（最终响应） | Message ID、状态码（十六进制）与含义、耗时（从收到请求到发出最终响应，毫秒）；C-FIND 另有匹配数；C-MOVE / C-GET 另有完成 / 失败 / 警告 / 剩余计数和失败实例 UID；有 ErrorComment 时附上，B 侧原因另写 `reason:` |
| Outbound association …（C-MOVE） | 目的地 AE、登记的 IP 与端口、对应的入站关联号与 Message ID、建立结果 |

### 10.3 切换级别、查看与导出

```
pacs log level                 # 查看当前 dicom 级别
pacs log level TRACE           # 切换为 TRACE（写回 runtime/pacs.json；非法取值退出码 2）
pacs log show -n 50            # 终端显示最近 50 条 dicom 记录
pacs log export --out a.log --ae CT_SIM_1                     # 只导出某个对端的记录（原格式，带 # 文件头）
pacs log export --out a.csv --format csv --level INFO         # CSV（UTF-8 带 BOM，可直接用 Excel 打开）
pacs log export --out b.log --since "2026-12-16 10:00" --until 10:30 --contains 0xA700 --category all
```

- 筛选可组合：`--since` / `--until`（`YYYY-MM-DD HH:MM[:SS]`、`YYYY-MM-DD`，或只写 `HH:MM[:SS]` 表示当天；`--until` 含所写精度的末尾）、`--ae`（精确匹配）、`--level`（最低级别）、`--category`（默认 dicom，可写 all 或逗号分隔）、`--contains`（不区分大小写）。
- 导出只读日志，不修改、不截断、不轮转；没有匹配时生成只含文件头的文件并报告 0 行；非法条件退出码 2，不生成文件。
- `pacs log level` 改的是配置文件；服务在另一个进程中运行时需重启生效。控制台“通信日志”页可以即时切换级别、按条件查看最近 500 条，并通过“导出”按钮按当前筛选条件导出。

### 10.4 用通信日志区分常见故障

| 现象 | 看哪几行 | 判断 |
|---|---|---|
| C-STORE 失败：传输语法未获接受 | 该关联的 “Rejected context … CT Image Storage … reason: transfer syntax(es) not supported (4) … proposed TS: …”；日志中**没有**该实例 UID 的 C-STORE-RQ | 对端只提议了 B 不支持的传输语法（例如 Deflated），请求根本没有发出；对端应改用 3.1 表中的语法（TC-R25-N2） |
| C-STORE 失败：B 返回存储失败 | 有该实例 UID 的 “Received C-STORE-RQ”，紧接着 “Sent C-STORE-RSP … status=0xA700 / 0xC0FF / 0xC0xx … ErrorComment=…” | 协商成功、请求已到达 B，失败发生在 B 的存储或校验环节；按第 4 节的状态码处置（TC-R26-N1） |
| C-FIND 无结果：查询成功但无匹配 | “Received C-FIND-RQ … level=… keys: …” 与 “Sent C-FIND-RSP … status=0x0000 (Success) … matches=0” | 查询本身正常，按所给的键确实没有匹配；检查查询键（TC-R26-P2） |
| C-FIND 无结果：查询失败 | “Sent C-FIND-RSP … status=0xA900 …”（WARNING，**没有** matches=），附 ErrorComment 与 reason | 请求不合规（例如缺上层唯一键），对端应按 ErrorComment 修正（TC-R26-N2） |
| C-MOVE 返回 0xA801 | 有 “C-MOVE destination … refused” → 目的地未登记 / 停用；有 “Outbound association rejected / aborted” → 目的地已登记但连不上 | 前者请 B 管理员登记 MOVE_DEST，后者检查目的地的端口与防火墙（TC-R10-N1、TC-R26-P3） |

查询键会原样写入日志（含 PatientName 等），导出文件请按个人信息管理；本原型只使用合成数据。
