# image-ingest Specification

## Purpose

规定影像设备通过 DICOM C-STORE 向服务器传输图像时，服务器如何校验、持久保存、组织图像，以及如何向设备给出可信的成功或失败结果。覆盖客户原话中的“集中存储、按患者检查组织、并发接收处理”。

## Requirements

### Requirement: R5 落盘并提交索引后才确认成功
当已授权设备通过 C-STORE 发送受支持的存储类实例时，系统 SHALL 原样保存收到的网络数据集字节（File Meta 由服务器生成），依次完成写临时文件并 fsync、读回校验、原子改名、在同一数据库事务中提交层级与索引（含数据集、像素、元数据快照的哈希），全部完成后才返回 0x0000。落盘失败 SHALL 返回 0xA700，事务失败 SHALL 返回 0xC0FF。所有失败都 MUST NOT 留下索引记录或残留文件，并 SHALL 在运行日志中记录错误。

#### Scenario: TC-R5-P1 成功入库且数据集字节与发送端一致
- **WHEN** CT_SIM_1 以 Explicit VR Little Endian 发送一张合成 CT
- **THEN** 返回 0x0000，库中有且只有 1 条该实例记录；记录的 dataset_sha256 等于发送端文件中 File Meta 之后字节的 SHA-256；库内文件 File Meta 中的 ImplementationClassUID 是服务器的而不是发送端的

#### Scenario: TC-R5-P2 内镜与二次捕获入库
- **WHEN** ENDO_SIM_1 发送 2 张 RGB 内镜（VL Endoscopic）与 2 张二次捕获（SC）
- **THEN** 全部返回 0x0000，SOP 类与模态记录正确，dataset_sha256 与发送端字节一致

#### Scenario: TC-R5-N1 落盘失败返回 0xA700
- **WHEN** 通过故障注入让写文件失败，CT_SIM_1 发送一张 CT
- **THEN** 返回 0xA700，库中没有该实例，存储目录没有残留文件，运行日志中有落盘失败的错误记录

#### Scenario: TC-R5-N2 事务失败返回 0xC0FF 并清理文件
- **WHEN** 通过故障注入让数据库提交失败，CT_SIM_1 发送一张 CT
- **THEN** 返回 0xC0FF，库中没有该实例，已写入的文件被删除

### Requirement: R6 入库校验与层级一致性
系统 SHALL 拒绝以下 C-STORE 实例，并在 ErrorComment 中写明原因：缺少 Study / Series / SOP Instance UID（0xC001）；数据集中的 SOP Instance UID 与请求不一致（0xC002）；数据集中的 SOP Class UID 与请求不一致（0xA900）；Series 已归属其他 Study，或 Study 已归属其他 PatientID（0xC003）；数据集无法解析（0xC004）。被拒实例 MUST NOT 入库。

#### Scenario: TC-R6-P1 完整的数据集入库
- **WHEN** CT_SIM_1 发送属性完整的合成 CT
- **THEN** 返回 0x0000

#### Scenario: TC-R6-N1 缺少 SeriesInstanceUID 被拒
- **WHEN** 发送删除了 SeriesInstanceUID 的数据集
- **THEN** 返回 0xC001，ErrorComment 中含 “SeriesInstanceUID”，该实例不入库

#### Scenario: TC-R6-N2 SOP Instance UID 与请求不一致被拒
- **WHEN** C-STORE 请求的 Affected SOP Instance UID 与数据集中的 SOPInstanceUID 不同
- **THEN** 返回 0xC002，该实例不入库

#### Scenario: TC-R6-N3 Series 归属冲突被拒
- **WHEN** 发送一个实例，其 SeriesInstanceUID 已属于另一个 StudyInstanceUID
- **THEN** 返回 0xC003，原有层级不变

### Requirement: R7 重复实例按哈希判定与 UID 冲突隔离
当收到的 SOP Instance UID 已经在库中时，系统 SHALL 把新数据与库中记录的哈希比较：数据集字节哈希相同，或像素哈希与元数据快照哈希都相同（内容等价，例如只是传输语法不同）→ 返回 0x0000，不重复入库，已存文件不变；否则 → 返回 0xC010，新数据移入隔离区，已存文件与索引不变，并在运行日志中记录冲突。

#### Scenario: TC-R7-P1 相同实例重发幂等成功
- **WHEN** CT_SIM_1 把同一实例的同一份字节发送两次
- **THEN** 两次都返回 0x0000，库中仍只有 1 条记录

#### Scenario: TC-R7-P2 不同编码的同内容重发视为等价
- **WHEN** 同一实例先以 Explicit VR LE 入库，再以 Implicit VR LE 重发
- **THEN** 返回 0x0000，库中仍为 1 条记录，已存文件不变

#### Scenario: TC-R7-N1 同 UID 不同像素被拒并隔离
- **WHEN** 发送与已存实例同 UID、但像素不同的数据集
- **THEN** 返回 0xC010，已存文件与索引不变，隔离区新增 1 条记录，运行日志中有 UID 冲突记录

### Requirement: R8 患者—检查—序列—实例层级组织
系统 SHALL 按 患者（PatientID + IssuerOfPatientID）→ 检查（StudyInstanceUID）→ 序列 → 实例 的层级组织已入库实例，并在 C-FIND 和管理界面中一致呈现。同一 PatientID 但人口学信息不一致时，系统 SHALL 只把该患者标记为“人口学不一致”，MUST NOT 因此拒绝实例。PatientID 为空的实例归入空 ID 患者，并在运行日志中注明。

#### Scenario: TC-R8-P1 同一患者的两个检查归在一起
- **WHEN** 患者 SYN0001 的两个检查（CT 与内镜）入库
- **THEN** PATIENT 级 C-FIND 返回 1 个患者，NumberOfPatientRelatedStudies 为 2

#### Scenario: TC-R8-N1 不同 PatientID 同姓名不合并
- **WHEN** PatientID 分别为 SYN0003 与 SYN0004、姓名都是 “TEST^SAME” 的实例入库
- **THEN** PATIENT 级查询 “TEST^SAME” 返回 2 个患者

#### Scenario: TC-R8-N2 人口学不一致只标记、不拒绝
- **WHEN** PatientID 为 SYN0001 但姓名不同的实例入库
- **THEN** 实例入库成功（0x0000），该患者标记 demographics_conflict

#### Scenario: TC-R8-N3 PatientID 为空时归入空 ID 患者
- **WHEN** PatientID 为空（Type 2）的 CT 入库
- **THEN** 返回 0x0000，患者表中有 patient_id 为空的记录，运行日志注明“PatientID 为空”

### Requirement: R12 并发接收与并发调阅
当多台设备同时传输、多个工作站同时查询和取回时，系统 SHALL 正确完成全部操作。实验阈值（未经客户确认）为：4 个存储 SCU 共 250 个实例与 2 个工作站各 3 轮取回同时进行，结果全部正确，总耗时不超过 300 秒；超过 max_associations 的关联 SHALL 被 A-ASSOCIATE-RJ（2,3,2）拒绝，服务 MUST NOT 崩溃。

#### Scenario: TC-CC1-P1 并发接收与并发取回
- **WHEN** CT_SIM_1/2 各发 100 张 CT、ENDO_SIM_1/2 各发 25 张内镜，与此同时 WS_SIM_1 做 3 轮 C-FIND + C-MOVE、WS_SIM_2 做 3 轮 C-FIND + C-GET，取回对象为预置的 100 张检查
- **THEN** 250 个 C-STORE 全部为 0x0000，库中恰好新增 250 个实例；每轮取回完成数为 100、失败数为 0，收到的数据集哈希与库中记录的 dataset_sha256 一致；总耗时不超过 300 秒并记录实际值

#### Scenario: TC-CC3-N1 超过关联上限被临时拒绝
- **WHEN** max_associations=8 时同时保持 9 个关联
- **THEN** 至少 1 个关联收到 A-ASSOCIATE-RJ（2,3,2），服务仍能响应 C-ECHO，释放后重试成功

#### Scenario: TC-CC4-N1 同 UID 并发竞争
- **WHEN** 两个 SCU 同时发送同一 SOP Instance UID：一组内容相同，另一组内容不同
- **THEN** 内容相同时两者都成功、库中 1 条；内容不同时恰好 1 个返回 0x0000、另 1 个返回 0xC010，库中 1 条

### Requirement: R13 传输中断只记日志
当设备在 C-STORE 数据传输中途中止关联（A-ABORT 或 TCP 断开）时，系统 SHALL 丢弃未完成的实例，只在运行日志中记录一条关联中断的 INFO，MUST NOT 把它记为错误。设备重连并重发后，系统 SHALL 正常入库，且不产生重复。

#### Scenario: TC-R13-P1 中断后重发成功
- **WHEN** 设备发送一张 CT 到一半时中止，随后重连重发同一实例
- **THEN** 重发返回 0x0000，库中 1 条记录

#### Scenario: TC-R13-N1 中断时未完成的实例不可见
- **WHEN** 设备发送到一半时中止
- **THEN** C-FIND 查不到该实例，存储目录中没有它的文件，运行日志中有关联中断的记录

### Requirement: R19 重启持久化与启动对账
系统重启后，已确认入库（0x0000）的实例 SHALL 仍可查询、取回。启动对账 SHALL 找出存储目录中没有索引的文件（孤儿文件），把它们移入隔离区，并在运行日志中记录 WARNING；索引存在但文件缺失的实例 SHALL 在运行日志中记录 WARNING。对账 MUST NOT 删除任何文件。

#### Scenario: TC-R19-P1 重启后数据仍在
- **WHEN** 实例入库后停止服务，再用同一 runtime 目录启动
- **THEN** C-FIND 能查到该实例，C-GET 能取回，收到的数据集哈希与库中记录一致

#### Scenario: TC-R19-N1 孤儿文件被发现并隔离
- **WHEN** 服务停止期间，在存储目录放入一个没有索引的 DICOM 文件，然后启动服务
- **THEN** 该文件被移入隔离区，C-FIND 查不到它，运行日志中有孤儿文件的 WARNING

#### Scenario: TC-R19-N2 文件缺失时启动对账记录警告
- **WHEN** 服务停止期间删除一个已入库实例的库内文件，然后启动服务
- **THEN** 服务正常启动，运行日志中有该实例文件缺失的 WARNING
