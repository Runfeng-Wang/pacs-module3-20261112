# 测试报告（自动生成）

- 生成时间：2026-12-16T13:21:43-08:00
- 来源：`docs/testing/logs/junit.xml`（pytest junit XML），原始日志见 `docs/testing/logs/`
- 环境：python 3.12.14；pydicom 3.0.2；pynetdicom 3.0.4；numpy 2.5.4；PyQt5 5.15.11 (Qt 5.15.2)；DCMTK dcmtk: echoscu v3.7.1 2026-10-15
- 结果：共 98 个用例；通过 98

**证据级别**：E1 = 单元 / 核心函数；E2 = pynetdicom 真实 TCP 回环（同一库两端）；E3 = DCMTK 3.7.1 独立实现回环；E4 = PyQt5 离屏自动化冒烟。**H（真人操作）只做了服务状态页的目视核对（2026-12-16，见 `docs/testing/human-gui-acceptance.md`）；X（跨组跨主机联调）未执行。**本报告的用例结论全部来自自动化测试。

“实际”一列是测试运行时程序记录的观测值；“结论”取自 pytest 的判定。所有数据都是合成数据，对端都运行在 127.0.0.1。日志与本报告中的本机用户目录已替换为 `%USERPROFILE%`。

范围：2026-12-16 按 week11 需求评审删除完整性核查、告警、审计（R14–R18、R22、R23），并新增 DICOM 通信日志（R25–R28）。精简前的测试记录保留在 `docs/testing/history/`。

## 1. 系统测试（按需求编号）

| 编号 | 目标 | 输入 | 期望 | 实际 | 结论 | 证据 |
|---|---|---|---|---|---|---|
| TC-R1-N1 | 被叫 AE 错误被拒 | WS_SIM_1 以被叫 AE WRONG_AE 请求关联 | A-ASSOCIATE-RJ (1,1,7)，日志有含 WS_SIM_1 的拒绝记录 | rejected=True rj=(1,1,7)；.1:56116] Association rejected: WS_SIM_1 (127.0.0.1:56116) -> WRONG_AE \| result=1 (rejected-permanent) source=1 (service-user) reason=7 (called-AE-title-not-recognized) \| WRONG_CALLED_AE: 被叫 AE 'WRONG | 通过 | E2 |
| TC-R1-P1 | 已登记工作站 C-ECHO 成功 | WS_SIM_1@127.0.0.1 以被叫 AE PACS_B 发 C-ECHO | 状态 0x0000，日志有 WS_SIM_1 的 C-ECHO 记录（INFO，含 IP） | established=True statuses=['0x0']；INFO    [dicom] [#1 WS_SIM_1@127.0.0.1:56108] Sent C-ECHO-RSP: MsgID=1 \| status=0x0000 (Success) \| elapsed 1 ms | 通过 | E2 |
| TC-R2-N1 | 未登记 AE 被拒并记日志 | ROGUE 请求关联 | RJ(1,1,3)，日志有一条含 ROGUE 与“未登记”的 WARNING | rj=(1,1,3)；56167] Association rejected: ROGUE (127.0.0.1:56167) -> PACS_B \| result=1 (rejected-permanent) source=1 (service-user) reason=3 (calling-AE-title-not-recognized) \| UNREGISTERED_PEER: 未登记的 AE 'ROGUE' | 通过 | E2 |
| TC-R2-N2 | AE 已登记但 IP 不符被拒 | 登记为 10.0.0.5 的 CT_SPOOF 从 127.0.0.1 请求关联 | RJ(1,1,3)，日志注明登记 IP 10.0.0.5 与实际来源 127.0.0.1 | rj=(1,1,3)；.1:56172] Association rejected: CT_SPOOF (127.0.0.1:56172) -> PACS_B \| result=1 (rejected-permanent) source=1 (service-user) reason=3 (calling-AE-title-not-recognized) \| PEER_ADDRESS_MISMATCH: AE 'CT_SPOOF' 登记 IP 为 10.0.0.5，实际来源 127.0.0.1 | 通过 | E2 |
| TC-R2-N3 | 停用条目被拒 | 停用 CT_SIM_2 后请求关联 | RJ(1,1,3)，日志注明该条目已停用 | rj=(1,1,3)；.1:56176] Association rejected: CT_SIM_2 (127.0.0.1:56176) -> PACS_B \| result=1 (rejected-permanent) source=1 (service-user) reason=3 (calling-AE-title-not-recognized) \| PEER_DISABLED: AE 'CT_SIM_2' 已停用 | 通过 | E2 |
| TC-R2-P1 | 登记设备被接受 | CT_SIM_1@127.0.0.1（已登记）请求关联 | 关联建立 | established=True | 通过 | E2 |
| TC-R3-N1 | 只有 STORE 角色的设备不能取回 | CT_SIM_1 提议 Study Root MOVE 上下文 | 该上下文被拒，对端无法发送 C-MOVE | established=True accepted=['1.2.840.10008.1.1'] rejected=['1.2.840.10008.5.1.4.1.2.2.2'] | 通过 | E2 |
| TC-R3-N2 | 只有 STORE 角色的设备不能查询 | CT_SIM_1 提议 Study Root FIND 上下文 | 上下文被拒，日志记录被拒的 FIND 服务 | rejected=['1.2.840.10008.5.1.4.1.2.2.1']；.1:55016] Presentation context(s) denied by role (peer roles: STORE): Study Root Query/Retrieve Information Model - FIND (1.2.840.10008.5.1.4.1.2.2.1) | 通过 | E2 |
| TC-R3-P1 | 具备 QUERY 角色的工作站可 C-FIND | WS_SIM_1 提议 Study Root FIND 并查询 STUDY 级 | 上下文被接受，最终状态 0x0000 | established=True matches=1 final=0x0000 | 通过 | E2 |
| TC-R4-N1[   ] | 非法 AE Title 被拒绝 | 17 字符 / 含反斜杠 / 空 / 全空格 / 控制字符 / 非 ASCII | 抛出 WhitelistError | '   ' -> AE Title 不能为空或全为空格 | 通过 | E1 |
| TC-R4-N1[AAAAAAAAAAAAAAAAA] | 非法 AE Title 被拒绝 | 17 字符 / 含反斜杠 / 空 / 全空格 / 控制字符 / 非 ASCII | 抛出 WhitelistError | 'AAAAAAAAAAAAAAAAA' -> AE Title 超过 16 个字符：17 | 通过 | E1 |
| TC-R4-N1[BAD\\AE] | 非法 AE Title 被拒绝 | 17 字符 / 含反斜杠 / 空 / 全空格 / 控制字符 / 非 ASCII | 抛出 WhitelistError | 'BAD\\AE' -> AE Title 不能包含反斜杠 | 通过 | E1 |
| TC-R4-N1[TAB\tAE] | 非法 AE Title 被拒绝 | 17 字符 / 含反斜杠 / 空 / 全空格 / 控制字符 / 非 ASCII | 抛出 WhitelistError | 'TAB\tAE' -> AE Title 只能包含可打印 ASCII 字符（不含控制字符） | 通过 | E1 |
| TC-R4-N1[\u4e2d\u6587AE] | 非法 AE Title 被拒绝 | 17 字符 / 含反斜杠 / 空 / 全空格 / 控制字符 / 非 ASCII | 抛出 WhitelistError | '中文AE' -> AE Title 只能包含可打印 ASCII 字符（不含控制字符） | 通过 | E1 |
| TC-R4-N1[] | 非法 AE Title 被拒绝 | 17 字符 / 含反斜杠 / 空 / 全空格 / 控制字符 / 非 ASCII | 抛出 WhitelistError | '' -> AE Title 不能为空或全为空格 | 通过 | E1 |
| TC-R4-N1b | 非法白名单条目不保存 | 重复 AE、IP 999.1.1.1、端口 70000、未知角色、MOVE_DEST 无端口 | 全部拒绝，白名单只有最初 1 条 | AE Title 已存在：WS_A；IP 地址不合法：'999.1.1.1'（本期只接受精确 IPv4/IPv6 地址）；端口超出范围 1–65535：70000；未知角色：ADMIN（可选：STORE, QUERY, RETRIEVE, MOVE_DEST）；具有 MOVE_DEST 角色的条目必须登记端口 | 通过 | E1 |
| TC-R4-N2 | 停用后新关联被拒 | 停用 CT_SIM_1 后再次请求关联 | RJ(1,1,3)，日志有修改 CT_SIM_1 的记录，含 enabled 的前后值 | rj=(1,1,3)；[-] Whitelist entry updated by pytest: CT_SIM_1 \| enabled: True -> False \| before={host=127.0.0.1, port=-, roles=STORE, enabled=True, description=''} \| after={h | 通过 | E2 |
| TC-R4-P1 | 新增条目立即生效 | 运行中新增 ENDO_SIM_3（STORE），随后发送 C-STORE | 不重启即 0x0000，日志有新增 ENDO_SIM_3 的记录 | 新增前 rejected=True；新增后 status=['0x0']；[-] Whitelist entry added by pytest: ENDO_SIM_3 {host=127.0.0.1, port=-, roles=STORE, enabled=True, description=''} | 通过 | E2 |
| TC-R5-N1 | 落盘失败返回 0xA700 | 故障注入 fail_write，CT_SIM_1 发送 1 张 CT | 0xA700，库中无记录，存储目录与 tmp 无残留，日志有落盘失败的 ERROR | status=['0xa700'] instances=0 store_files=0 tmp=0；[#1 CT_SIM_1@127.0.0.1:55169] Storage write failed for 1.2.826.0.1.3680043.8.498.28120252086364844150416683158279234760: [Errno 28] No space left on device (fault injection); nothi | 通过 | E2 |
| TC-R5-N2 | 事务失败返回 0xC0FF 并清理文件 | 故障注入 fail_db，CT_SIM_1 发送 1 张 CT | 0xC0FF，库中无记录，已写文件被删除，日志有事务失败的 ERROR | status=['0xc0ff'] instances=0 store_files=0；故障解除后重发 0x0000 | 通过 | E2 |
| TC-R5-P1 | 成功入库且数据集字节与发送端一致 | CT_SIM_1 以 Explicit VR LE 发送 1 张合成 CT（按文件原样字节） | 0x0000；库中 1 条；dataset_sha256 = 发送端文件 File Meta 之后字节的 SHA-256；库内 File Meta 的 ImplementationClassUID 是 B 的 | status=['0x0'] instances=1；sender_dataset_sha256=8c0c8318161d1555… stored dataset_sha256=8c0c8318161d1555…；stored ImplementationClassUID=2.25.168856098296771086472905059958299090808；sender=1.2.826.0.1.3680043.8.498.1 | 通过 | E2 |
| TC-R5-P2 | 内镜（VL Endoscopic）与二次捕获（SC）入库 | ENDO_SIM_1 发送 2 张 RGB 内镜与 2 张 SC | 全部 0x0000，SOP 类与模态正确，dataset_sha256 与发送端一致 | status=['0x0', '0x0', '0x0', '0x0'] classes=[('1.2.840.10008.5.1.4.1.1.7', 'OT'), ('1.2.840.10008.5.1.4.1.1.77.1.1', 'ES')] hash_equal=True | 通过 | E2 |
| TC-R6-N1 | 缺少 SeriesInstanceUID 被拒 | 删除 SeriesInstanceUID 的数据集 | 0xC001，ErrorComment 含 SeriesInstanceUID，不入库 | status=0xC001 comment='missing SeriesInstanceUID' instances=0 | 通过 | E2 |
| TC-R6-N2 | SOP Instance UID 与请求不一致被拒 | C-STORE 请求的 Affected SOP Instance UID 与数据集 SOPInstanceUID 不同 | 0xC002，不入库 | status=0xC002 comment='SOPInstanceUID differs from request' | 通过 | E2 |
| TC-R6-N3 | Series 归属冲突被拒 | 实例的 SeriesInstanceUID 已属于另一个 StudyInstanceUID | 0xC003，原有层级不变 | status=0xC003 comment='Series belongs to another Study' studies=1 | 通过 | E2 |
| TC-R6-P1 | 完整数据集入库 | CT_SIM_1 发送 5 张属性完整的合成 CT | 全部 0x0000 | status=['0x0', '0x0', '0x0', '0x0', '0x0'] | 通过 | E2 |
| TC-R7-N1 | 同 UID 不同像素被拒并隔离 | 发送与已存实例同 UID、像素不同的数据集 | 0xC010，已存文件与索引不变，隔离区 +1，日志有 UID 冲突记录 | status=0xC010 quarantine=1 file_unchanged=True index_unchanged=True log=1 | 通过 | E2 |
| TC-R7-P1 | 相同实例重发幂等成功 | 同一实例同一字节发送两次 | 两次 0x0000，库中 1 条，日志注明重复（identical） | s1=[0] s2=[0] instances=1 duplicate_log=1 | 通过 | E2 |
| TC-R7-P2 | 不同编码的同内容重发视为等价 | 先以 Explicit VR LE 入库，再以 Implicit VR LE 重发同一实例 | 0x0000，库中 1 条，已存文件不变，日志注明内容等价 | status=[(0, '')] instances=1 file_unchanged=True equivalent_log=1 | 通过 | E2 |
| TC-R8-N1 | 不同 PatientID 同姓名不合并 | SYN0003 与 SYN0004 均名为 TEST^SAME 的实例入库 | PATIENT 级查询 TEST^SAME 返回 2 个患者 | patients=['SYN0003', 'SYN0004'] | 通过 | E2 |
| TC-R8-N2 | 人口学不一致只标记、不拒绝 | PatientID=SYN0001 但姓名不同的实例入库 | 入库成功（0x0000），该患者标记 demographics_conflict | status=['0x0'] demographics_conflict=1 | 通过 | E2 |
| TC-R8-N3 | PatientID 为空时归入空 ID 患者并在日志注明 | PatientID 为空（Type 2）的 CT 入库 | 0x0000，患者表中有 patient_id='' 的记录，日志注明“PatientID 为空” | status=['0x0'] empty_id_patients=1 note='[#1 CT_SIM_1@127.0.0.1:51487] Instance 1.2.826.0.1.3680043.8.498.40306132073247350326237759391925077790: PatientID 为空，归入空 ID 患者' | 通过 | E2 |
| TC-R8-P1 | 同一患者的两个检查归在一起 | SYN0001 的 CT 检查与内镜检查入库 | PATIENT 级 C-FIND 返回 1 个患者，NumberOfPatientRelatedStudies=2 | final=0x0000 patients=1 studies=['2'] | 通过 | E2 |
| TC-R9-N1 | 无匹配时返回空结果且成功 | PatientID=NOPE | 没有 0xFF00 响应，最终 0x0000 | matches=0 final=0x0000 | 通过 | E2 |
| TC-R9-N2 | 缺少上层唯一键被拒 | Study Root SERIES 级查询不带 StudyInstanceUID | 最终 0xA900 | matches=0 final=0xA900 | 通过 | E2 |
| TC-R9-N3 | 查询中途取消 | IMAGE 级查询（5 条匹配，测试节流 0.2 s/条），收到第 1 条后发 C-CANCEL | 最终 0xFE00，收到少于 5 条 | received=1 final=0xFE00 | 通过 | E2 |
| TC-R9-P1 | 按 PatientID 查询检查 | Study Root STUDY 级 PatientID=SYN0001 | 恰好返回 SYN0001 的 2 个检查，含 StudyInstanceUID/StudyDate/ModalitiesInStudy/NumberOfStudyRelatedInstances，最终 0x0000 | final=0x0000 results=[('20261105', 'CT', 5), ('20261108', 'ES', 4)] | 通过 | E2 |
| TC-R9-P2 | 通配符、日期范围与中文姓名匹配 | PatientName=TEST*；StudyDate=20261101-20261130；PatientName=测试^患者二（ISO_IR 192） | 分别返回 SYN0001 的 2 个检查、11 月的 2 个检查、SYN0002 的 1 个检查 | TEST*=2 日期范围=2 中文=[('SYN0002', '测试^患者二')] | 通过 | E2 |
| TC-R10-N1 | 未登记目的地被拒且不外连 | WS_SIM_1 请求 C-MOVE 到未登记的 UNKNOWN_WS | 最终 0xA801，服务器未调用出站 associate，运行日志有含 UNKNOWN_WS 的 WARNING | final=0xA801 outbound_associate_calls=0 warning_lines=2 | 通过 | E2 |
| TC-R10-N2 | 目的地停用后被拒 | 停用 WS_SIM_2 后，WS_SIM_1 请求 C-MOVE 到 WS_SIM_2 | 最终 0xA801，服务器未发起出站关联，WS_SIM_2 未收到影像 | final=0xA801 ws2_received=0 outbound_lines=0 | 通过 | E2 |
| TC-R10-P1 | 推送整个检查到已登记工作站 | 100 张（128×128）CT 检查，WS_SIM_1 请求 C-MOVE 到 WS_SIM_1 | 最终 0x0000，完成 100、失败 0；收到的每个数据集哈希等于基线 dataset_sha256 | final=0x0000 completed=100 failed=0 received=100 hash_mismatch=0 | 通过 | E2 |
| TC-R11-N1 | 未协商存储 SCP 角色时子操作失败 | WS_SIM_2 C-GET SYN0001 的 CT 检查，但不为 CT Image Storage 协商 SCP 角色 | 最终 0xA702，失败数 = 5，Failed SOP Instance UID List 含这 5 个实例 | final=0xA702 failed=5 failed_uids=5 | 通过 | E2 |
| TC-R11-N2 | C-GET 取回中途取消 | 10 张 CT（测试节流 0.2 s/张），收到第 1 个子操作后发 C-CANCEL | 最终 0xFE00，完成数 < 10 | final=0xFE00 completed=1 | 通过 | E2 |
| TC-R11-P1 | C-GET 取回整个序列 | 25 张内镜序列，WS_SIM_2 SERIES 级 C-GET | 最终 0x0000，完成 25，收到的数据集哈希等于基线 | final=0x0000 completed=25 received=25 hash_mismatch=0 | 通过 | E2 |
| TC-R11-P2 | 为对端做无损传输语法转换 | 库内 Explicit VR LE 实例被只接受 Implicit VR LE 的工作站 C-GET | 成功；收到 Implicit 编码；像素字节哈希 = 库中 pixel_sha256；库内文件不变 | final=0x0000 completed=5 ts=['1.2.840.10008.1.2'] pixel_equal=True files_unchanged=True | 通过 | E2 |
| TC-CC1-P1 | 并发接收与并发取回 | CT_SIM_1/2 各 100 张 512×512 CT、ENDO_SIM_1/2 各 25 张 640×480 内镜同时发送；同时 WS_SIM_1 做 3 轮 C-FIND+C-MOVE、WS_SIM_2 做 3 轮 C-FIND+C-GET（对象为预置的 100 张检查） | 250 个 C-STORE 全 0x0000，库中新增 250；每轮取回完成 100 失败 0 且哈希一致；总耗时 ≤ 300 s 并记录实际值 | elapsed=7.2s added=250 all_store_success=True spot_hash_ok=True echo_during_load=[0] latency=0.07s；WS_SIM_1(find,n,final,completed,failed,hash_bad)=[(0, 100, 0, 100, 0, 0), (0, 100, 0, 100, 0, 0), (0, 100, 0, 100, 0, 0)]；WS_SIM_2=[(0, 100, 0, 100, 0, 0), (0, 100, 0, 100, 0, 0), (0, 100, 0, 100, 0, 0)] errors=[] error_log_lines=0 | 通过 | E2 |
| TC-CC3-N1 | 超过关联上限被临时拒绝 | max_associations=8，同时保持 9 个关联 | 至少 1 个收到 A-ASSOCIATE-RJ (2,3,2)；已建立的关联仍能 C-ECHO；释放后重试成功；运行日志记录 result=2、source=3、reason=2 (local-limit-exceeded) | held=8 rejected=[(2, 3, 2)] echo_on_held=[0] retry=[0] rj_log_lines=1 | 通过 | E2 |
| TC-CC4-N1 | 同 UID 并发竞争 | (a) 内容相同；(b) 内容不同 | (a) 两者成功、库中 1 条；(b) 恰好 1 个 0x0000、1 个 0xC010，库中 1 条 | 相同内容={'CT_SIM_1': 0, 'CT_SIM_2': 0} 库中=1；不同内容={'CT_SIM_1': 0, 'CT_SIM_2': 49168} 库中=1 | 通过 | E2 |
| TC-R13-N1 | 中断时未完成的实例不可见 | 512×512 CT 以 4 KB PDU 发送 3 个 P-DATA 后 A-ABORT | 库中无该实例、存储与 tmp 目录无半截文件、C-FIND 查不到、日志有关联中断的 INFO 记录且无 ERROR | abort=[('aborted-after-pdus', 3)] instances=0 files=0 find=0 aborted_log=1 error_lines=0 | 通过 | E2 |
| TC-R13-P1 | 传输中断后重发成功 | 同上中断后，设备重连并重发同一实例 | 重发 0x0000，库中 1 条 | 重发 status=['0x0'] instances=1 | 通过 | E2 |
| TC-R19-N1 | 孤儿文件被发现并隔离 | 服务停止期间在存储目录放入一个无索引的 DICOM 文件，再启动 | 文件移入隔离区，C-FIND 查不到，日志有孤儿文件的 WARNING | orphan_log=1 orphan_exists=False quarantine=1 find=0 | 通过 | E2 |
| TC-R19-N2 | 文件缺失时启动对账记录警告 | 服务停止期间删除一个已入库实例的库内文件，再启动 | 服务正常启动，日志有该实例文件缺失的 WARNING，索引保留 | running=True echo=[0] missing_log=1 instances=2 | 通过 | E2 |
| TC-R19-P1 | 重启后数据仍在 | 5 张 CT 入库后停止服务，再用同一 runtime 启动 | C-FIND 可查到、C-GET 可取回，收到的数据集哈希与库中记录一致 | find=1 instances=5 get_completed=5 hash_equal=True | 通过 | E2 |
| TC-R20-N1 | 界面拒绝非法白名单输入 | 在白名单表单提交 17 个字符的 AE Title | 显示错误信息，白名单行数不变 | message='未保存：AE Title 超过 16 个字符：17' rows_before=7 rows_after=7 | 通过 | E4 |
| TC-R20-N2 | 表格不可直接编辑 | 检查控制台中全部 QTableWidget 的编辑属性 | 所有表格 editTriggers = NoEditTriggers | tables=2 editTriggers={'时间': 0, 'AE Title': 0} | 通过 | E4 |
| TC-R20-P1 | 三个基础页面都显示测试数据并截图 | QT_QPA_PLATFORM=offscreen，有测试数据的 runtime，依次切换服务状态 / 白名单 / 影像库，在影像库选中一张 CT | 服务状态实例数、白名单行数、患者树节点均 > 0，影像预览出现；每页保存截图 | tabs=['服务状态', '白名单', '影像库', '通信日志'] counts={'instances': 8, 'peers': 7, 'patients': 2} preview=True screenshots=['01-服务状态.png', '02-白名单.png', '03-影像库.png'] | 通过 | E4 |
| TC-R21-N1 | Storage Commitment 上下文被拒 | 已登记 CT_SIM_1 提议 Storage Commitment Push Model（1.2.840.10008.1.20.1）与 Verification | Storage Commitment 上下文结果 0x03（abstract syntax not supported），对端无法发 N-ACTION | established=True results={'1.2.840.10008.1.20.1': 3, '1.2.840.10008.1.1': 0} | 通过 | E2 |
| TC-R21-N2 | 不支持的传输语法被拒 | CT_SIM_1 只以 Deflated Explicit VR LE 提议 CT Image Storage | 上下文结果 0x04（transfer syntaxes not supported） | established=True results={'1.2.840.10008.5.1.4.1.1.2': 4, '1.2.840.10008.1.1': 0} | 通过 | E2 |
| TC-R21-N3 | 文档与实现的状态码一致 | store.py / netserver.py 中的状态常量；一致性声明第 4 节表格；一致性声明全文 | 两者集合一致；文档中不再出现 0xA701、0xC011 以及审计、告警、完整性核查相关的说明 | doc=['0x0', '0x124', '0xa700', '0xa900', '0xc001', '0xc002', '0xc003', '0xc004', '0xc010', '0xc0ff'] code=['0x0', '0x124', '0xa700', '0xa900', '0xc001', '0xc002', '0xc003', '0xc004', '0xc010', '0xc0ff'] stale_terms=[] | 通过 | E1 |
| TC-R21-P1 | 按一致性声明用独立实现（DCMTK 3.7.1）完成五种服务 | echoscu、storescu（3 张 CT）、findscu（STUDY 级）、movescu（目的地为 movescu 自身 SCP）、getscu；另以未登记 AE 运行 echoscu | 五项均成功（退出码 0），move/get 收到 3 个文件且像素哈希与基线一致；未登记 AE 被拒 | echoscu rc=0；storescu rc=0；findscu rc=0 pending=1；movescu rc=0 files=3 pixel_ok=True；getscu rc=0 files=3 pixel_ok=True；未登记 echoscu rc=1 rejected=True | 通过 | E3 |
| TC-R24-N1 | 未知取值显示中性徽章 | 把白名单表一个单元格的徽章种类设为配色表之外的 “unexpected” 后渲染 | 该单元格画成中性灰徽章，文字保持原值，渲染不抛异常 | text='启用' kind=unexpected dot_neutral=True bg_neutral=True | 通过 | E4 |
| TC-R24-P1 | 启用与停用按状态着色 | 白名单中 CT_SIM_1 启用、CT_SIM_2 停用后打开白名单页 | 启用条目为绿色“启用”胶囊，停用条目为灰色“停用”胶囊，单元格文字与状态一致，两种徽章文字对比度 ≥ 4.5:1 | states={'CT_SIM_1': ('启用', 'success'), 'CT_SIM_2': ('停用', 'neutral')} enabled_green=True/True disabled_grey=True/True contrast={'success': 5.75, 'neutral': 5.59} | 通过 | E4 |
| TC-R25-N1 | 拒绝的关联记录拒绝结果与原因 | 未登记的 ROGUE 请求关联 | WARNING 的 Association rejected 行含 ROGUE、对端 IP 端口、result=1 / source=1 / reason=3 与含义，以及“未登记” | rejected=True rj=(1,1,3) line=["2026-12-16 13:20:19.205 WARNING [dicom] [#1 ROGUE@127.0.0.1:55589] Association rejected: ROGUE (127.0.0.1:55589) -> PACS_B \| result=1 (rejected-permanent) source=1 (service-user) reason=3 (calling-AE-title-not-recognized) \| UNREGISTERED_PEER: 未登记的 AE 'ROGUE'"] | 通过 | E2 |
| TC-R25-N2 | 传输语法未获接受时记录被拒的上下文 | CT_SIM_1 只以 Deflated Explicit VR LE 提议 CT Image Storage 并尝试发送 1 张 CT | Rejected context 行含 CT Image Storage、transfer syntax(es) not supported 与 Deflated Explicit VR Little Endian；没有该实例 UID 的 C-STORE-RQ | store_statuses=[] rejected_context=['2026-12-16 13:20:19.806 INFO    [dicom] [#1 CT_SIM_1@127.0.0.1:55598] Rejected context #1: CT Image Storage (1.2.840.10008.5.1.4.1.1.2) \| reason: transfer syntax(es) not supported (4) \| proposed TS: Deflated Explicit VR Little Endian'] store_rq_lines=0 | 通过 | E2 |
| TC-R25-N3 | 超过关联上限的临时拒绝也被记录 | max_associations=1，第一个关联保持期间第二个关联请求建立 | 第二个关联收到 A-ASSOCIATE-RJ (2,3,2)；WARNING 的 Association rejected 行含 result=2 / source=3 / reason=2 与 local-limit-exceeded | first_established=True second_rj=(2, 3, 2) line=['2026-12-16 13:20:20.396 WARNING [dicom] [#2 WS_SIM_2@127.0.0.1:55606] Association rejected: WS_SIM_2 (127.0.0.1:55606) -> PACS_B \| result=2 (rejected-transient) source=3 (service-provider (presentation)) reason=2 (local-limit-exceeded) \| active associations reached max_associations=1'] | 通过 | E2 |
| TC-R25-P1 | 接受的关联记录双方 AE、对端地址与协商结果 | CT_SIM_1 以 Explicit VR LE 提议 CT Image Storage，发送 1 张 CT 后释放 | Association accepted 行含 CT_SIM_1、PACS_B、127.0.0.1 与对端端口；Accepted context 行含 CT Image Storage 与 Explicit VR Little Endian；Association released 行含持续时间 | store=[(0, '')] accepted=['2026-12-16 13:20:18.625 INFO    [dicom] [#1 CT_SIM_1@127.0.0.1:55582] Association accepted: CT_SIM_1 (127.0.0.1:55582) -> PACS_B \| contexts accepted 1/1 \| peer max PDU 16382'] context_lines=1 released=['2026-12-16 13:20:18.662 INFO    [dicom] [#1 CT_SIM_1@127.0.0.1:55582] Association released: CT_SIM_1 \| duration 0.039 s \| 1 operation(s)'] peer_port=55582 | 通过 | E2 |
| TC-R26-N1 | 接收端存储失败时记录请求、状态码与错误 | 故障注入 fail_write，CT_SIM_1 发送 1 张 CT | 有该实例 UID 的 Received C-STORE-RQ；ERROR 的 Sent C-STORE-RSP 含 status=0xA700 与 ErrorComment；同一关联号下有 store 类别的落盘失败记录 | store=[(42752, 'storage write failed')] rq=1 rsp=['2026-12-16 13:20:21.649 ERROR   [dicom] [#1 CT_SIM_1@127.0.0.1:55617] Sent C-STORE-RSP: MsgID=1 \| status=0xA700 (Refused: Out of resources - storage write failed) \| elapsed 4 ms \| ErrorComment="storage write failed" \| reason: write-failed'] store_fail_same_assoc=1 | 通过 | E2 |
| TC-R26-N2 | 查询失败时记录状态码与错误原因 | WS_SIM_1 发起 SERIES 级 C-FIND，不给 StudyInstanceUID | 对端收到 0xA900 与 ErrorComment；WARNING 的 Sent C-FIND-RSP 行含 status=0xA900 与失败原因，不含 matches=0 | peer_status=0xA900 peer_ErrorComment='Missing unique key StudyInstanceUID for SERIES level' log=['2026-12-16 13:20:23.067 WARNING [dicom] [#1 WS_SIM_1@127.0.0.1:55626] Sent C-FIND-RSP: MsgID=1 \| status=0xA900 (Error: Identifier does not match SOP Class) \| elapsed 2 ms \| ErrorComment="Missing unique key StudyInstanceUID for SERIES level" \| reason: SERIES 级分层查询缺少上层唯一键 StudyInstanceUID'] | 通过 | E2 |
| TC-R26-N3 | C-GET 子操作全部失败时记录失败实例 | WS_SIM_2 发起 C-GET，但不为 CT Image Storage 协商 SCP 角色 | WARNING 的 Sent C-GET-RSP 行含 status=0xA702、failed=5 与至少一个失败实例 UID | final=0xA702 failed=5 log=['2026-12-16 13:20:24.785 WARNING [dicom] [#2 WS_SIM_2@127.0.0.1:55643] Sent C-GET-RSP: MsgID=7 \| status=0xA702 (Refused: Out of resources - unable to perform sub-operations) \| elapsed 8 ms \| completed=0 failed=5 warning=0 remaining=0 \| failed SOP Instance UIDs=[1.2.826.0.1.3680043.8.498.88519887029410848546140833344648095011, 1.2.826.0.1.3680043.8.498.69345015761111712899535878805181099779, 1.2.826.0.1.3680043.8.498.87381449136279212568530705563299209709, 1.2.826.0.1.3680043.8.498.51962415651506712232412045947961892969, 1.2.826.0.1.3680043.8.498.90230216469537254150666474451070079800]'] | 通过 | E2 |
| TC-R26-P1 | C-ECHO 与 C-STORE 成功的请求与响应 | CT_SIM_1 先发 C-ECHO，再发送 1 张 CT | 依次出现 Received C-ECHO-RQ、Sent C-ECHO-RSP（status=0x0000 (Success) 与耗时）、Received C-STORE-RQ（CT Image Storage、实例 UID、传输语法）、Sent C-STORE-RSP（status=0x0000） | echo=[0] store=[(0, '')] line_index=[3, 4, 9, 10] | 通过 | E2 |
| TC-R26-P2 | 查询成功但无匹配 | WS_SIM_1 以 PatientID=NOBODY 发起 STUDY 级 C-FIND | Received C-FIND-RQ 行含 level=STUDY 与 PatientID=NOBODY；Sent C-FIND-RSP 行含 status=0x0000 (Success) 与 matches=0 | matches=0 final=0x0000 rq=['2026-12-16 13:20:22.473 INFO    [dicom] [#2 WS_SIM_1@127.0.0.1:55622] Received C-FIND-RQ: MsgID=1 \| model=Study Root Query/Retrieve Information Model - FIND (1.2.840.10008.5.1.4.1.2.2.1) \| TS=Explicit VR Little Endian \| level=STUDY \| keys: PatientID=NOBODY \| return keys: StudyInstanceUID'] rsp=['2026-12-16 13:20:22.474 INFO    [dicom] [#2 WS_SIM_1@127.0.0.1:55622] Sent C-FIND-RSP: MsgID=1 \| status=0x0000 (Success) \| elapsed 1 ms \| matches=0'] | 通过 | E2 |
| TC-R26-P3 | C-MOVE 与 C-GET 记录目的地、出站关联与子操作计数 | WS_SIM_1 把 5 张的检查 C-MOVE 到 WS_SIM_1，再以 C-GET 取回同一检查 | C-MOVE 请求行含 destination=WS_SIM_1；出站关联已建立行含 WS_SIM_1 的登记地址与端口；Sent C-MOVE-RSP 含 status=0x0000、completed=5、failed=0；Sent C-GET-RSP 含 completed=5 | move=0x0000/5 get=0x0000/5 rq=1 outbound=['2026-12-16 13:20:23.891 INFO    [dicom] [#2>out WS_SIM_1@127.0.0.1:55628] Outbound association accepted: PACS_B -> WS_SIM_1 (127.0.0.1:55628) for C-MOVE MsgID=1 of #2 \| contexts accepted 1/1'] move_rsp=['2026-12-16 13:20:23.944 INFO    [dicom] [#2 WS_SIM_1@127.0.0.1:55631] Sent C-MOVE-RSP: MsgID=1 \| status=0x0000 (Success) \| elapsed 63 ms \| destination=WS_SIM_1@127.0.0.1:55628 \| completed=5 failed=0 warning=0 remaining=0'] get_rsp=['2026-12-16 13:20:24.009 INFO    [dicom] [#3 WS_SIM_2@127.0.0.1:55633] Sent C-GET-RSP: MsgID=7 \| status=0x0000 (Success) \| elapsed 29 ms \| completed=5 failed=0 warning=0 remaining=0'] | 通过 | E2 |
| TC-R27-N1 | 非法级别被拒绝 | pacs log level VERBOSE | 退出码 2 并提示可选值，配置文件中的 dicom_log_level 不变 | rc=2 stderr="错误：dicom 日志级别只能是 INFO / TRACE：'VERBOSE'" config_unchanged=True | 通过 | E2 |
| TC-R27-P1 | TRACE 级别记录更细的内容 | INFO 与 TRACE 两种级别下各做一次相同的 C-FIND（2 个匹配）和 C-GET | TRACE 下含 Proposed context、Sent C-FIND-RSP (Pending、C-STORE-RQ (sub-operation)；INFO 下不含这三类，但仍含请求行和最终响应行 | INFO(matches,final,completed)=(2, 0, 3) TRACE=(2, 0, 3) counts={'INFO': {'Proposed context': 0, 'Sent C-FIND-RSP (Pending': 0, 'C-STORE-RQ (sub-operation)': 0, 'Received C-FIND-RQ': 1, 'Sent C-FIND-RSP: ': 1, 'Received C-GET-RQ': 1, 'Sent C-GET-RSP: ': 1}, 'TRACE': {'Proposed context': 3, 'Sent C-FIND-RSP (Pending': 2, 'C-STORE-RQ (sub-operation)': 3, 'Received C-FIND-RQ': 1, 'Sent C-FIND-RSP: ': 1, 'Received C-GET-RQ': 1, 'Sent C-GET-RSP: ': 1}} | 通过 | E2 |
| TC-R27-P2 | 运行中切换级别立即生效并写回配置 | 服务以 INFO 运行时切换为 TRACE，随后 WS_SIM_1 发起 C-FIND | 切换之后出现 TRACE 行；配置文件 dicom_log_level=TRACE；日志有级别变更记录 | config INFO -> TRACE trace_lines_after=2 change_line=['2026-12-16 13:20:26.431 INFO    [service] [-] DICOM log level changed by pytest: INFO -> TRACE'] | 通过 | E2 |
| TC-R27-P3 | 控制台通信日志页显示并切换级别 | offscreen 打开有通信记录的控制台，切到“通信日志”页，级别从 INFO 改为 TRACE | 表格有含 Association accepted 的行，所有单元格不可编辑；服务 dicom 级别变为 TRACE 并写回配置；保存截图 | rows=35 accepted_rows=4 rejected_level=WARNING editTriggers=0 level INFO -> TRACE saved=TRACE msg='DICOM 日志级别已切换为 TRACE（立即生效，已写回配置）' screenshot=04-通信日志.png | 通过 | E4 |
| TC-R28-N1 | 没有匹配记录时导出空结果 | pacs log export --out none.log --ae NOBODY | 退出码 0，提示导出 0 行；none.log 只有以 # 开头的文件头 | rc=0 msg='已导出 0 行到 %USERPROFILE%\\AppData\\Local\\Temp\\pytest-of-%USERNAME%\\pytest-102\\test_r28_n1_export_no_match0\\none.log（category=dicom level>=TRACE ae=NOBODY，格式 log）' lines=['# DICOM 通信日志导出 - PACS_B', '# 导出时间: 2026-12-16 13:20:29', '# 来源: <runtime>/logs/pacs.log', '# 筛选条件: category=dicom level>=TRACE ae=NOBODY', '# 记录数: 0', '# 行格式: 日期 时间.毫秒 级别 [类别] [#关联号 对端AE@IP:端口] 消息'] | 通过 | E2 |
| TC-R28-N2 | 非法时间条件被拒绝 | pacs log export --out bad.log --since yesterday | 退出码 2，提示时间格式，bad.log 没有生成 | rc=2 stderr="错误：时间格式应为 YYYY-MM-DD HH:MM[:SS]、YYYY-MM-DD，或只写 HH:MM[:SS]（表示当天）：'yesterday'" file_exists=False | 通过 | E2 |
| TC-R28-P1 | 按对端 AE 导出原格式日志 | CT_SIM_1 与 WS_SIM_1 都与服务器通信后执行 pacs log export --out a.log --ae CT_SIM_1 | 退出码 0 并报告行数；文件头写明 ae=CT_SIM_1；记录行都是 CT_SIM_1，没有 WS_SIM_1；导出前后 pacs.log 哈希不变 | rc=0 msg='已导出 8 行到 %USERPROFILE%\\AppData\\Local\\Temp\\pytest-of-%USERNAME%\\pytest-102\\test_r28_p1_export_by_ae0\\a.log（category=dicom level>=TRACE ae=CT_SIM_1，格式 log）' header=['# DICOM 通信日志导出 - PACS_B', '# 导出时间: 2026-12-16 13:20:28', '# 来源: <runtime>/logs/pacs.log', '# 筛选条件: category=dicom level>=TRACE ae=CT_SIM_1', '# 记录数: 8', '# 行格式: 日期 时间.毫秒 级别 [类别] [#关联号 对端AE@IP:端口] 消息'] body=8 log_unchanged=True | 通过 | E2 |
| TC-R28-P2 | 导出 CSV 并按字段分列 | TRACE 级别下产生通信后执行 pacs log export --out a.csv --format csv --level INFO | UTF-8 BOM 开头；表头为 日期,时间,级别,类别,关联号,对端AE,对端地址,消息；行数等于报告的导出行数；没有 TRACE 行 | rc=0 bom=False header=['日期', '时间', '级别', '类别', '关联号', '对端AE', '对端地址', '消息'] rows=14 reported=14 levels=['INFO'] | 通过 | E2 |
| TC-R28-P3 | 控制台导出 | “通信日志”页对端 AE 筛选设为 CT_SIM_1，点击“导出”并指定文件 | 文件生成，记录行只含 CT_SIM_1，页面提示导出的行数 | n=12 header=['# DICOM 通信日志导出 - PACS_B', '# 导出时间: 2026-12-16 13:20:57', '# 来源: <runtime>/logs/pacs.log'] body=12 non_CT_SIM_1=0 msg='已导出 12 行到 %USERPROFILE%\\AppData\\Local\\Temp\\pytest-of-%USERNAME%\\pytest-102\\test_r28_p3_gui_export_filtere0\\gui-export.log（category=dicom level>=TRACE ae=CT_SIM_1，格式 log）' | 通过 | E4 |

## 2. 核心函数测试与文档一致性

| 编号 | 目标 | 输入 | 期望 | 实际 | 结论 | 证据 |
|---|---|---|---|---|---|---|
| TC-DOC-2 | 实现 UID 与存储类附录和代码一致 | dicomutil 常量、netserver.STORAGE_UIDS、附录 A | 一致性声明写明的实现 UID / 版本名与代码相同；附录 A 的 UID 集合等于 B 实际支持的存储类 | impl_uid_in_doc=True appendix=120 code=120 | 通过 | E1 |
| TC-DOC-3 | 文档中的传输语法顺序与代码一致 | 一致性声明 3.1 表格；netserver.STORAGE_TRANSFER_SYNTAXES | 顺序完全一致 | doc=['1.2.840.10008.1.2.1', '1.2.840.10008.1.2', '1.2.840.10008.1.2.4.70', '1.2.840.10008.1.2.4.80', '1.2.840.10008.1.2.4.90', '1.2.840.10008.1.2.5', '1.2.840.10008.1.2.4.50', '1.2.840.10008.1.2.4.91', '1.2.840.10008.1.2.2'] | 通过 | E1 |
| TC-DOC-4 | 当前生效的规格场景与自动化测试一一对应 | openspec/specs 主规格 + 进行中 change 的 delta（REMOVED 删除、ADDED / MODIFIED 覆盖）；tests/ 的 docstring 编号 | 每个生效场景都有同编号测试；每个 TC-R/CC 测试都对应一个生效场景；生效需求恰为 R1–R13、R19–R21、R24–R28 | requirements=21 R=[1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 19, 20, 21, 24, 25, 26, 27, 28] spec=75 tests=75 spec_only=[] test_only=[] | 通过 | E1 |
| TC-U-BADGE-1 | 徽章配色的文字对比度满足 WCAG AA | PALETTE 中 success / neutral 的文字色与底色 | 每种对比度 ≥ 4.5:1 | contrast={'success': 5.75, 'neutral': 5.59} | 通过 | E1 |
| TC-U-BADGE-2 | 对比度函数与 WCAG 参考值一致 | 黑 / 白、同色 | 黑白 21:1，同色 1:1 | black/white=21.00 same=1.00 | 通过 | E1 |
| TC-U-BADGE-3 | 启停映射与未知种类回退 | 启用 / 停用；种类 success、neutral、配色表外的 high、None | 启用→(success, 启用)，停用→(neutral, 停用)；配色表外的种类回退为 neutral 配色 | enabled=('success', '启用') disabled=('neutral', '停用') fallback_neutral={'high': True, None: True, 'NOT_A_KIND': True} | 通过 | E1 |
| TC-U-CFG-1 | 配置保存与加载一致 | 修改 port、dicom_log_level 后 save 再 load；旧配置含已删除字段；非法级别 | 值一致，旧字段被忽略，非法级别被拒 | port=12345 dicom_log_level=TRACE；旧字段 retrieve_policy 被忽略；VERBOSE 被拒 | 通过 | E1 |
| TC-U-DB-1 | 数据库表结构 | 新建 Database | 有 peers/patients/studies/series/instances/quarantine，没有 baselines/alerts/audit/verifications/findings，instances 含三个哈希列 | tables=['instances', 'patients', 'peers', 'quarantine', 'series', 'studies'] hash_cols=['dataset_sha256', 'meta_sha256', 'pixel_sha256'] | 通过 | E1 |
| TC-U-DB-2 | 旧版 runtime 给出明确提示 | instances 表没有哈希列的旧库 | 抛出 SchemaError，提示重新初始化 | %USERPROFILE%\AppData\Local\Temp\pytest-of-%USERNAME%\pytest-102\test_old_runtime_schema_reject0\old.db 是旧版 runtime 的数据库（实例表缺少 dataset_sha256 等哈希列）。请改用新的 runtime 目录，或删除该 runtime 目录后用 `pacs init` 重新初始化。 | 通过 | E1 |
| TC-U-DUP-1 | 元数据快照哈希只看取值 | 同一字段 VR 推断不同；取值不同 | 前者哈希相同（内容等价），后者不同 | same=True changed_differs=True | 通过 | E1 |
| TC-U-LOG-1 | pacs log show 在终端显示最近的通信日志 | WS_SIM_1 C-ECHO 后执行 pacs log show -n 3 与 pacs log level | 退出码 0，标准输出恰好 3 行且都是 dicom 类别；log level 显示当前级别 | rc=0 lines=['2026-12-16 13:20:27.617 INFO    [dicom] [#1 WS_SIM_1@127.0.0.1:56439] Received C-ECHO-RQ: MsgID=1 \| TS=Explicit VR Little Endian', '2026-12-16 13:20:27.618 INFO    [dicom] [#1 WS_SIM_1@127.0.0.1:56439] Sent C-ECHO-RSP: MsgID=1 \| status=0x0000 (Success) \| elapsed 1 ms', '2026-12-16 13:20:27.625 INFO    [dicom] [#1 WS_SIM_1@127.0.0.1:56439] Association released: WS_SIM_1 \| duration 0.016 s \| 1 operation(s)'] level_rc=0 level_out='dicom 日志级别：INFO（可选：INFO / TRACE）' | 通过 | E2 |
| TC-U-LOG-2 | 状态码含义与级别映射 | C-STORE 0x0000 / 0xA700 / 0xC010；C-FIND 0xA900 / 0xFF00；C-GET 0xA702 / 0xFE00；表中没有的 C-STORE 0xC123 | 成功→INFO，0xA700→ERROR，0xA900、0xA702、0xFE00、0xC010→WARNING，待定→TRACE；含义文字非空；未知码按 DICOM 状态类别回退为 Failure | levels={'C-STORE:0x0000': 'INFO', 'C-STORE:0xA700': 'ERROR', 'C-STORE:0xC010': 'WARNING', 'C-FIND:0xA900': 'WARNING', 'C-FIND:0xFF00': 'TRACE', 'C-GET:0xA702': 'WARNING', 'C-GET:0xFE00': 'WARNING'} texts={'C-STORE:0x0000': 'Success', 'C-STORE:0xA700': 'Refused: Out of resources - storage write failed', 'C-STORE:0xC010': 'Error: Cannot understand - SOP Instance UID exists with different content (new data quarantined)', 'C-FIND:0xA900': 'Error: Identifier does not match SOP Class', 'C-FIND:0xFF00': 'Pending: Match returned', 'C-GET:0xA702': 'Refused: Out of resources - unable to perform sub-operations', 'C-GET:0xFE00': 'Cancel: Operation terminated by C-CANCEL'}；unknown C-STORE 0xC123 -> 'Failure' level=WARNING | 通过 | E1 |
| TC-U-LOG-3 | 日志行解析、时间条件与筛选 | 三行样例日志（dicom INFO CT_SIM_1 / dicom TRACE WS_SIM_1 / store ERROR CT_SIM_1，含中文与 64 字符长 UID）；--since 10:00、--until 10:00:01、2026-13-01 | 解析出关联号 / AE / 地址与完整消息；按 AE、级别、类别、时间筛选结果正确；非法时间抛 ValueError | parsed=[('3', 'CT_SIM_1', '127.0.0.1:50001', 'INFO', 'dicom'), ('4', 'WS_SIM_1', '127.0.0.1:50002', 'TRACE', 'dicom'), ('3', 'CT_SIM_1', '127.0.0.1:50001', 'ERROR', 'store')] by_ae=['3', '3'] info_up=['INFO', 'ERROR'] dicom_only=['dicom', 'dicom'] window=['10:00:00.120', '10:00:01.500'] | 通过 | E1 |
| TC-U-QRY-1 | C-FIND 匹配规则 | 通配符、PN 大小写、日期范围、UID 列表、通用匹配 | 与一致性声明一致 | 8 条匹配断言全部成立 | 通过 | E1 |
| TC-U-SVC-1 | 服务状态与运行日志 | 新 runtime 启动后读 status()，再停止 | status 只含主链字段；logs/pacs.log 存在并含服务启动记录，不含操作系统用户名 | keys=['active_associations', 'ae_title', 'host', 'instances', 'max_associations', 'patients', 'port', 'running', 'series', 'studies']；log 行数=5 | 通过 | E1 |
| TC-U-SVC-2 | 取回时文件缺失按 I/O 错误处理 | 入库后删除库内文件，调用 load_dataset | 返回只含 SOP Class / Instance UID 的占位数据集，并记 ERROR 日志 | placeholder=['SOPClassUID', 'SOPInstanceUID'] error_lines=1 | 通过 | E1 |
| TC-UI-THEME-1 | 控制台主题样式表已加载 | 与 run_gui 相同的 apply_theme(app)；检查主按钮 / 警示按钮属性与表格斑马纹 | 样式表非空且含主色 #1f6feb；启动服务为 primary、停止服务为 danger；表格开启斑马纹与中间省略 | loaded=True qss_len=4373 primary_in_qss=True start=primary stop=danger alternating=True elide_middle=True | 通过 | E4 |

## 3. 需求覆盖矩阵（每条需求至少一正一反）

| 需求 | 名称 | 正向用例 | 反向用例 | 全部通过 |
|---|---|---|---|---|
| R1 | 已登记对端的连通性验证 | TC-R1-P1 | TC-R1-N1 | 是 |
| R2 | 白名单准入与拒绝日志 | TC-R2-P1 | TC-R2-N1, TC-R2-N2, TC-R2-N3 | 是 |
| R3 | 按角色授权服务 | TC-R3-P1 | TC-R3-N1, TC-R3-N2 | 是 |
| R4 | 白名单在线维护 | TC-R4-P1 | TC-R4-N2, TC-R4-N1[AAAAAAAAAAAAAAAAA], TC-R4-N1[BAD\\AE], TC-R4-N1[], TC-R4-N1[   ], TC-R4-N1[TAB\tAE], TC-R4-N1[\u4e2d\u6587AE], TC-R4-N1b | 是 |
| R5 | 落盘并提交索引后才确认成功 | TC-R5-P1, TC-R5-P2 | TC-R5-N1, TC-R5-N2 | 是 |
| R6 | 入库校验与层级一致性 | TC-R6-P1 | TC-R6-N1, TC-R6-N2, TC-R6-N3 | 是 |
| R7 | 重复实例按哈希判定与 UID 冲突隔离 | TC-R7-P1, TC-R7-P2 | TC-R7-N1 | 是 |
| R8 | 患者—检查—序列—实例层级组织 | TC-R8-P1 | TC-R8-N1, TC-R8-N2, TC-R8-N3 | 是 |
| R9 | C-FIND 分层查询 | TC-R9-P1, TC-R9-P2 | TC-R9-N1, TC-R9-N2, TC-R9-N3 | 是 |
| R10 | C-MOVE 推送到已登记目的地 | TC-R10-P1 | TC-R10-N1, TC-R10-N2 | 是 |
| R11 | C-GET 在同一关联内取回 | TC-R11-P1, TC-R11-P2 | TC-R11-N1, TC-R11-N2 | 是 |
| R12 | 并发接收与并发调阅 | TC-CC1-P1 | TC-CC3-N1, TC-CC4-N1 | 是 |
| R13 | 传输中断只记日志 | TC-R13-P1 | TC-R13-N1 | 是 |
| R19 | 重启持久化与启动对账 | TC-R19-P1 | TC-R19-N1, TC-R19-N2 | 是 |
| R20 | 精简后的管理控制台与命令行 | TC-R20-P1 | TC-R20-N1, TC-R20-N2 | 是 |
| R21 | 按成文接口文档可对接 | TC-R21-P1 | TC-R21-N1, TC-R21-N2, TC-R21-N3 | 是 |
| R24 | 白名单状态徽章 | TC-R24-P1 | TC-R24-N1 | 是 |
| R25 | 关联建立与协商的通信日志 | TC-R25-P1 | TC-R25-N1, TC-R25-N2, TC-R25-N3 | 是 |
| R26 | DIMSE 操作的通信日志 | TC-R26-P1, TC-R26-P2, TC-R26-P3 | TC-R26-N1, TC-R26-N2, TC-R26-N3 | 是 |
| R27 | 日志级别开关与查看 | TC-R27-P1, TC-R27-P2, TC-R27-P3 | TC-R27-N1 | 是 |
| R28 | 通信日志导出 | TC-R28-P1, TC-R28-P2, TC-R28-P3 | TC-R28-N1, TC-R28-N2 | 是 |

## 4. 未执行的验证（如实列出）

- **H 真人 GUI 检查**：只做了一部分。2026-12-16 用户在真实窗口核对了服务状态页（10 项与预期一致，并反映文字观感欠佳，本期不改），记录见 `docs/testing/human-gui-acceptance.md`。其余三页与操作流程没有真人检查；离屏截图（`docs/evidence/screenshots/`）只证明页面能渲染数据，不代表可用性验收。
- **X 跨组联调**：未执行。A / C 组的真实对端不存在；协议与模板见 `docs/interface/cross-group-integration-plan.md`。
- **医院真实负载**：并发阈值是实验参数（TC-CC1-P1），不是医院 SLA。

- **Orthanc 互通不在 pytest 内**：自动化测试的对端独立实现是 DCMTK 3.7.1（不依赖另行下载的程序）。以 Orthanc 1.13.1 为对端的 11 个场景（C-ECHO、关联拒绝、C-STORE、C-FIND、C-MOVE、C-GET）由 `scripts/run_comm_scenarios.py` 单独在本机回环中运行，结果与两端日志见提交包 `通信日志/场景索引.md`。

## 5. 历史说明

2026-11-12 的 Codex 独立复核针对的是精简前版本（含完整性核查与审计锚点），复核记录在 `docs/process/independent-review/`，当时的回归用例随相关功能在 2026-12-16 一并删除。复核前的测试记录保留在 `docs/testing/history/run1-before-independent-review/`。
