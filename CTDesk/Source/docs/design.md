# CTDesk 2.0 工作站设计与验收说明

项目 C　｜　二维 CT　｜　Windows x64 单用户教学版

本项目将 PACS 和 DICOMDIR 两个入口统一到一个 ViewerSession。使用合成检查在本机独立 Orthanc 1.12.11 上完成调阅，普通检查有 13 个 SOP 实例和 18 帧，压缩检查有 9 个实例和 9 帧。两个入口的帧键、像素与验签结论一致。当前结果适用于课程演示和工程复核，未做临床验证。

## 1　升级内容与需求范围

本版保留 CTDesk 的双入口会话和按实例核对。CTHub 提供了签名校验模块、灰度曲线与正交重建算法，C 组提供了 CTWS 单帧签名处理与压缩解码的选型依据。为适配 Qt 工作站，日志、显示交互及 ROI 坐标计算在主项目内统一实现。

| 新入口 | 操作 | 可观察结果 |
|---|---|---|
| 压缩与验签样本 | 在左栏分别选择三个序列，每组翻完三层 | 第 1 层通过，第 2 层定位左上像素改动，第 3 层提示定量或元数据字段改动 |
| 通信日志与导出 | 完成教学 PACS 查询和调阅后，导出新 ZIP | 日志按批次显示 FIND、MOVE、STORE 与完整性结果，可核对状态和收图数 |
| ROI 形状 | 圆形从圆心向外拖，矩形和椭圆拖对角线 | 每层独立显示 n、均值、总体标准差，切层返回后恢复 |
| 播放与曲线 | 设定目标帧率，播放后暂停，再打开曲线 | 循环播放本组。曲线只改变显示灰度，点值保持不变 |
| 三平面 | 在完整的等距序列点击冠状位或矢状位后定位到源层 | 轴位、冠状位和矢状位同步定位，测量和标注回到源图操作 |

### 原始验收约束

| 需求依据 | 本版处理 | 验收入口 |
|---|---|---|
| 查询与调阅分离 | C-FIND 返回患者、日期、检查号、描述、部位、序列及可选计数。通过 C-MOVE 请求回传 | 教学 PACS → 查询检查 → 查看 CT 序列 |
| 两个入口共享结构 | 选一项检查得到同类型对象，路径指向接收缓存或光盘根目录内的文件 | 会话与验签明细 |
| CT 显示与定量 | 支持传统单帧、增强多帧、逐层浏览、窗预设、测量、ROI、箭头和文字 | 层号框及阅片工具栏 |
| 签名仅展示结果 | 打开时检查每一帧，显示失败类别与位置。生成样本的工具和阅片程序分离 | 当前帧验签、分组统计与明细 |
| 老师删减范围 | 取消单个文件及普通文件夹入口、C-ECHO 测试、专门的超时界面与重试策略、标注持久化、GSPS/SR 写回和恢复 | 界面只提供两个业务入口与相应教学入口 |

“本地读取不做”按老师同时列出的外院 DICOMDIR 要求，解释为取消任意文件和文件夹导入。新增条件要求切走再返回仍能看到标注，因此图形按源帧暂存，换检查或退出即清除。保留原始题目要求的手动视口 PNG，图形会烧录在截图中，不能从截图恢复可编辑标注。底层网络库沿用默认行为。

需求依据为教师改动汇总及其两张截图、九页初版汇报和新增三项验收说明。飞书原页访问转到登录，未据该页额外引入要求。

![实测界面，合成体模上的长度、点值与 ROI](viewer.png)

## 2　架构与数据流

![系统架构图](architecture.svg)

查询、调阅、目录索引与验签由后台任务执行，主线程更新界面。PACS 端先取得清单，再开启临时接收器。序列调阅结束即停止监听。光盘端保留实际文件位置，不复制整盘。两端都在会话构建时实际解码，无法解码的文件计入异常。

![数据流图](dataflow.svg)

### 完整性判定

1. 分母取选中范围内的预期 SOP UID 去重集合。整项调阅覆盖检查中的 CT 序列。选择部分序列时，分母限定在这些序列。混合检查的总对象数可能包括报告或其他模态。
2. 分子取已读取、校验身份并成功解码的 SOP UID 集合。增强对象的帧数单独累计。示例中 12 个单帧文件加 1 个六帧文件得到 13 个实例和 18 帧。
3. 存在可读帧、两个集合相等、无接收或读取异常，才显示完整。PACS 还要求各序列 C-MOVE 终态成功且无失败或警告子操作。无图时提示错误，不覆盖旧会话。整项为空或没有可用清单时不推测完整。
4. 验签结论与接收完整性互不替代。示例中两个被修改的文件都能完整接收，仍须显示验签失败。光盘中的非目标对象计为跳过，完整仅指支持的 CT 范围。

## 3　IOD、服务类与技术取舍

IOD 定义一类信息对象应描述什么。SOP Class 规定对象或信息模型与服务的组合。下表将存储对象、目录对象和查询模型分别列出。

| 对象或信息模型 | SOP Class UID | 工作站角色与理由 |
|---|---|---|
| CT Image IOD | 1.2.840.10008.5.1.4.1.1.2 | CT Image Storage SCP。传统 CT 通常按实例组织切片 |
| Enhanced CT Image IOD | 1.2.840.10008.5.1.4.1.1.2.1 | Enhanced CT Image Storage SCP。允许同一实例携带多个帧和逐帧参数 |
| Basic Directory IOD | 1.2.840.10008.1.3.10 | Media Storage Directory Storage。作为文件集读取者 FSR 打开 DICOMDIR，不对目录发起网络调阅 |
| Study Root FIND | 1.2.840.10008.5.1.4.1.2.2.1 | Query/Retrieve SCU。依次查询 STUDY、SERIES、IMAGE |
| Study Root MOVE | 1.2.840.10008.5.1.4.1.2.2.2 | Query/Retrieve SCU。向 PACS 指定目标 AE，回传通过另一关联的 C-STORE 到达 |

依据 [DICOM PS3.4 B.5 存储类](https://dicom.nema.org/medical/dicom/current/output/chtml/part04/sect_B.5.html)、[PS3.3 F 目录 IOD](https://dicom.nema.org/medical/dicom/current/output/chtml/part03/chapter_F.html)、[PS3.10 文件服务](https://dicom.nema.org/medical/dicom/current/output/chtml/part10/chapter_8.html) 和 [PS3.6 A UID 注册表](https://dicom.nema.org/medical/dicom/current/output/chtml/part06/chapter_A.html)。

### 为什么选 Study Root

工作入口是检查，主键是 Study Instance UID。Study Root 的 STUDY 层允许按患者 ID、姓名、日期和检查号筛选，查询结果可以直接用于选择检查。后续两层分别取得序列和实例。Patient Root 增加 PATIENT 层，适合以患者为首层的纵向就诊史，在本题增加一次身份选取。光盘仍然按患者开始展开，最终按 Study UID 汇合。目标服务端若只开放 Patient Root，需要另加查询适配器。

详见 [PS3.4 C.6.1 Patient Root](https://dicom.nema.org/medical/dicom/current/output/chtml/part04/sect_C.6.html)、[C.6.2 Study Root 键定义](https://dicom.nema.org/medical/dicom/current/output/chtml/part04/sect_C.6.2.html) 与 [C.4.2 C-MOVE 操作](https://dicom.nema.org/medical/dicom/current/output/chtml/part04/sect_C.4.2.html)。

### 工程方案比较

| 决策 | 本次选用 | 其他方案与代价 |
|---|---|---|
| 接收 C-STORE | pynetdicom 进程内临时 Storage SCP。回调取得本批清单，校验、写入、原子改名后才回复。直接驱动进度和异常 | DCMTK storescp 独立进程便于隔离和手工排障，还要管理进程、监视写完时机、分配批次并同步错误。常驻 Orthanc 中转适合多终端，额外维护归档、访问权限和清理 |
| 调阅协议 | C-MOVE 与入站 C-STORE，满足指定任务。PACS 须能主动连接目标 AE | C-GET 可在原关联传送，减少反向路由要求，但需协商存储角色，且与指定验收协议不符 |
| 会话存储 | PACS 写临时文件，光盘保留只读引用，内存缓存最近三个实例 | 全量内存便于连续滚动，500 张 512² 的 16 位原始像素约占 250 MiB，另需显示及中间数组。逐帧重读会反复解码多帧对象 |
| 界面与计算 | Python 3.12、PySide6、pydicom、NumPy 与 cryptography。坐标、像素及验签可单独测试 | C# 与 fo-dicom 也适合 Windows 部署。该方案需要另写数值测试和 UI 实现。本版承担 Python 打包体积及大实例整包解码成本 |
| 传输语法 | 原生小端与 RLE 沿用 pydicom。增加 pylibjpeg-libjpeg、pylibjpeg-openjpeg 与 pyjpegls，按语法调用解码器 | 增加二进制依赖与包体积。协商并不保证每个文件都能解码。拒绝无法读取的对象，并将可能有损的图像限制为浏览和非 HU 操作 |
| 验签 | Ed25519 验证已签清单，SHA-256 定位像素区与字段组差异 | 只有本地文件哈希无法验证入站之前的来源。DICOM 标准数字签名需另行实现其签名编码、证书与信任策略 |

## 4　模块间接口与数据契约

### 共同对象

| 类型 | 字段及约束 |
|---|---|
| Endpoint | host、port、remote、local、bind、listen、store_ae。回传 AE 为空时取远端 AE |
| Reference | path、series、sop、cls。path 为本地路径，cls 可为空，非空时核对类型 |
| ViewerSession | source、study、patient_id、patient_name、date、description、stacks、expected、issues、log、missing、skipped、marks |
| 计算属性 | frames 为各组摊平后的帧列表，received 为可读 SOP 集合，complete 为完整性结论 |
| Frame | path、sha256、study、series、sop、number、instance、label、position、orientation、z、spacing、slope、intercept、unit、padding、photo、stack、window、verdict、detail、scheme、transfer、lossy |
| 帧身份 | key 等于 (sop, number)，number 从 1 开始。组内层号独立计算。路径与哈希用于检查源文件变化 |
| 标注 | marks[(sop, number)] 保存 Mark(mode, p, q, text, shape) 列表。p、q 是以像素中心为基准、从 0 起算的 (x,y) |

### 公共调用

下列签名省略了个别默认回调的实现。progress 只接收进度文本。网络查询返回 pydicom Dataset，路径使用 pathlib.Path。

```python
pacs.search(cfg, patient='', name='', date='', accession='') -> list[Dataset]
pacs.series_list(cfg, study) -> list[Dataset]
pacs.inventory(cfg, study, selected) -> tuple[dict[str, str], list[str]]
pacs.retrieve(cfg, study, cache, selected=None, progress=...) -> ViewerSession
pacs.Receiver.store(self, event) -> int
media.index_disc(path) -> list[Study]
media.safe_path(root, file_id) -> Path
media.open_disc(path, study, progress=...) -> ViewerSession
ct.build(source, study, refs, expected, progress=...) -> ViewerSession
ct.pixels(f) -> ndarray
ct.values(f, raw) -> ndarray
ct.linear(a, width, center, photo='MONOCHROME2') -> ndarray
ct.length(f, p, q) -> float
ct.roi(f, a, p, q, shape='椭圆') -> tuple[int, float, float]
integrity.check(ds, frame, pixels, keys) -> tuple[str, str]
compatibility.verify_external(scheme, ds, frame, pixels) -> tuple[str, str]
audit.Journal.snapshot(self) -> tuple[list[dict], int]
audit.Journal.export(self, destination) -> dict
extras.volume(group, complete, progress=...) -> mpr.Volume
tonecurve.build_lut(points) -> ndarray | None
Desk.install(self, s) -> None
Canvas.show_frame(self, f, marks, w, c) -> None
```

调用方传入 study 的含义依模块而定。PACS 使用 Study Instance UID 字符串，光盘使用 index_disc 返回的 Study 记录。selected 为指定检查的序列 Dataset 列表，留空表示重新查询该检查全部 CT 序列。异常分三类处理。

- 关联或查询失败、目录结构损坏时抛出异常，界面提示原因。零命中返回空列表。
- 部分文件损坏、缺失、被拒收或 C-MOVE 警告时保留可读帧，issues 与 log 分别记录问题与过程。若一帧也不能读取，界面不替换已有检查。
- 缺少量化条件时禁用依赖按钮。length 或 roi 在参数不满足时抛出 ValueError，界面保留图像。

## 5　DIMSE 报文与光盘边界

| 方向与操作 | 请求键或报文 | 响应与处理 |
|---|---|---|
| 工作站 → PACS，C-FIND STUDY | (0008,0052)=STUDY，(0010,0020) ID、(0010,0010) 姓名、(0008,0020) 日期、(0008,0050) 检查号 | 零长度请求 (0020,000D) Study UID、(0008,1030) 描述、(0008,0061) 模态、(0020,1208) 计数 |
| 工作站 → PACS，C-FIND SERIES | (0020,000D) 精确匹配，(0008,0060)=CT | 返回 (0020,000E) Series UID、(0008,103E) 序列描述、(0018,0015) 部位、(0020,0011) 序号、(0020,1209) 计数 |
| 工作站 → PACS，C-FIND IMAGE | Study UID 和 Series UID 逐层指定 | 请求 (0008,0018) SOP Instance UID 和 (0008,0016) SOP Class UID，按实例去重 |
| 工作站 → PACS，C-MOVE | (0000,0600) Move Destination 为本机 AE，Identifier 为 SERIES 加 Study UID 与 Series UID | Pending 后记录终态及 (0000,1021)、(0000,1022)、(0000,1023) 完成、失败和警告计数。0x0000 成功，0xB000 警告，0xA801 表示目标未知 |
| PACS → 工作站，C-STORE | 新关联，命令中的 (0000,0002) 类 UID、(0000,1000) 实例 UID 与数据集及清单核对 | 先写 .part 再刷新并同目录改名。成功或同内容重复回复 0x0000，身份冲突 0xA900，存储异常 0xA700，其他处理失败 0xC210 |

C-FIND 的 0xFF00、0xFF01 均处理为中间结果，等待最终 0x0000。部分键为可选，远端未返回时显示空值。序列级调阅便于排除混合检查中的非 CT 序列。如果同一 CT 序列内含不受支持对象，保留异常，不自动降低分母。

光盘解析按 (0004,1200) 根记录、(0004,1400) 同级和 (0004,1420) 下级偏移遍历。用 (0004,1500) Referenced File ID 逐段定位文件，在读取前拒绝非法分段、设备名、符号链接、目录联接及越界。核对引用与实际 Study、Series、SOP 及类 UID。原始路径不再可用时停止显示相应帧，要求重新打开。当前版本面向常规 PATIENT / STUDY / SERIES 目录和标准 File ID。

### 通信记录与导出边界

工作站启动时在本次临时缓存建 SQLite WAL 库。按操作批次记录 UTC 时间、操作、阶段、DIMSE 状态和限定的整数计数。入站接收回调沿用对应调阅的批次号。日志写入失败计入 dropped，不回滚已成功完成的接收。

导出格式为 manifest.json、events.jsonl、events.log。清单包括事件数量、丢失数量、分类统计和两份事件文件的 SHA-256。导出仅创建新文件。未记录患者字段、UID、影像、文件路径、查询条件、IP 或 AE。界面上的会话明细和用户手动截取的 PNG 不适用此过滤规则。正常退出后清理临时库。

## 6　CT 显示与量化规则

### 几何与帧次序

优先按 Per-frame Functional Groups、Shared Functional Groups、顶层标签的顺序取值。用方向余弦的叉积得到层法向量，以 Image Position Patient 在法向量上的投影排序。方向无效则退回实例号与帧号并记录降级。排序只决定显示顺序，不覆盖原始帧号。

分组考虑序列、参考坐标系、方向、间距、尺寸、Stack ID、时间、管电压、图像类型和显式非空间维度。多能量缺乏可用维度或同组存在重复投影时保守拆分。未覆盖厂商特有的隐式维度编码。依据 [PS3.3 C.7.6.2 图像平面](https://dicom.nema.org/medical/dicom/current/output/chtml/part03/sect_C.7.6.2.html) 及 [C.7.6.16 多帧功能组](https://dicom.nema.org/medical/dicom/current/output/chtml/part03/sect_C.7.6.16.html)。

### 数值与显示管线

- 解码得到只读有效像素 SV。HU = SV × Rescale Slope + Rescale Intercept。单位明确为 HU，或满足支持的原始非定位、非多能量 CT 条件时开放读值。缺少斜率、截距或单位不确定时保留显示并停用 HU 工具。参见 [普通 CT 模块](https://dicom.nema.org/medical/dicom/current/output/chtml/part03/sect_C.8.2.html) 与 [增强 CT 值变换](https://dicom.nema.org/medical/dicom/current/output/chtml/part03/sect_C.8.15.3.10.html)。
- 行列间距依次为 Δr、Δc。长度 L = √((Δx·Δc)² + (Δy·Δr)²)。图像按物理纵横比绘制，测量使用反变换后的像素坐标。点击端点受像素间距及屏幕采样影响，声明精度需限定到具体样本。参见 [PS3.3 10.7 间距定义](https://dicom.nema.org/medical/dicom/current/output/chtml/part03/sect_10.7.html)。
- 椭圆 ROI 以拖动矩形为外接框，像素中心落在边界或内部才计入。排除 Pixel Padding Value 及对应范围，输出有效数 n、均值和总体标准差，分母为 n。空区域不给出数值。
- 对输入 x、窗宽 w、窗位 c，w > 1 时的 LINEAR 灰度为 round(255 × clamp((x − c + 0.5)/(w − 1) + 0.5, 0, 1))。w = 1 时 x > c − 0.5 取白，其余取黑。MONOCHROME1 反相，填充值取黑。参见 [PS3.3 C.11.2 VOI LUT](https://dicom.nema.org/medical/dicom/current/output/chtml/part03/sect_C.11.2.html)。
- 原窗使用首个可用窗值，缺省回退 400/40。教学预设按窗宽/窗位分别为肺窗 1500/−400、骨窗 2000/500、软组织 400/40、脑窗 80/40，可继续调节。当前只实现 LINEAR，未解释任意 VOI LUT、SIGMOID 和呈现状态。

### ROI 与可选显示功能

矩形包括端点和边界。圆形用起点为圆心，半径为按行列间距计算的拖动距离，每个像素中心到圆心的物理距离与此半径比较。没有可靠像素间距时不能绘制圆形。三种形状都排除无效和填充像素。

曲线在 LINEAR 输出后按 256 级查找表映射。暗部、中间调、亮部控制点使用单调三次插值。调窗、曲线和播放均不写回原图。播放目标为 3、6、10 或 15 帧每秒，实际速度受解码和设备影响。

MPR 只接受会话完整、至少 3 层、尺寸和间距一致、轴对齐且无倾斜位移的等距 HU 数据。体数据上限为 512 MiB。原序列跨度短时冠状位和矢状位呈窄带，按实际纵横比显示。仅在重建窗口中联动定位，不对衍生切面单独验签。

![三平面重建与联动定位](mpr.png)

## 7　四分区签名约定

**CT4/v1 为本项目主签名格式。** 两个兼容适配器将可信校验结果统一到 Frame.scheme、verdict、detail，不改写原文件。trusted.json 管理 CT4 教学公钥，profiles.json 管理另外两种格式的公钥。仅使用本机配置，不从光盘自动导入公钥。存在多重签名声明时保守标记未验证。
 
| 课程格式 | 私有创建者与范围 | 验证行为 |
|---|---|---|
| CT4/v1 | (0011,xx01) CTDESK_4Q_V1 | 按帧校验签名、绑定、四区与四组字段 |
| CTHUB-Q4 | (0099,xx01) CTHUB_Q4_SIG | 严格校验 JSON 结构、密钥指纹、签名和各层级摘要，支持单帧与增强帧 |
| CTWS-Q4 | (7777,xx01) CTWS_Q4_V1 | 按 C 组协议核对清单、四个区域签名与字段签名。限定单帧。旧私钥不再信任 |

CTHub 的检查号并不在其保护字段内。三套格式的保护范围不同，不把某一项通过解释为所有数据均未改变。新样本在签名后修改左上像素或重缩放截距来演示差异。CTWS 示例由新生成的密钥签署，旧签名对象会显示未知密钥。

![压缩检查中定位到左上分区的像素改动](compression.png)

以下为主签名的载荷规范。外部影像只含标准 Digital Signatures Sequence 时返回“未验证”。未发现支持的签名时显示“无签名”，两者均不能推断影像未被修改。

| 项目 | 编码与验证规则 |
|---|---|
| 载体 | 私有创建者 (0011,0010) 为 CTDESK_4Q_V1，(0011,1001) 为 OB。内容是按原始帧号顺序排列的 UTF-8 JSON 数组，每项含 body 和 signature，尾部允许 DICOM 填充 |
| 控制信息 | body 含 profile、kid、bind、zones、fields。bind 依次为类 UID、Study UID、Series UID、SOP UID、原始帧号、总帧数、行数、列数 |
| 像素四区 | 按行列整数除 2 切成左上、右上、左下、右下。奇数时额外一行和一列归下方及右方。有效存储值按小端有符号 int32、行优先编码，各区计算 SHA-256 十六进制摘要 |
| 字段四组 | 患者 ID/姓名/生日/性别。检查日期/检查号/检查与序列描述。位置/方向/间距/参考坐标系。斜率/截距/单位/填充范围/灰度模式/Bits Stored/Pixel Representation。逐组按 integrity.evidence 的数组顺序摘要 |
| 签名 | 使用 Python json.dumps 的 sort_keys=True、ensure_ascii=False、allow_nan=False 和紧凑分隔符序列化 body，再 UTF-8 编码。Ed25519 签名和 32 字节原始公钥分别使用 Base64。跨语言实现应核对浮点数字节表达 |
| 结论 | 先验证可信公钥和签名，再核对身份绑定和分项摘要。区分通过、失败、无签名、未知密钥、结构损坏、未验证。签名本身失败时不根据不可信清单推断修改位置 |

公钥仅用于教学验证。独立生成器在内存中生成私钥，工作站和交付包不含签名私钥。文件 SHA-256 用于检查打开后的源变化。CT4 只限制清单覆盖的内容，不能证明病历真实性、识别修改者、确定修改时间或识别签名被完全移除的原因。

## 8　验证结果与剩余条件

| 测试 | 实际结果 | 判据与限制 |
|---|---|---|
| 独立 Orthanc 1.12.11 | 1 项检查，2 个序列，13 个实例。两次 C-MOVE 终态均 0x0000，完成数分别 1 和 12 | 按路径逐帧读取，18 帧的键、像素和验签结果与光盘一致。服务为本机独立进程 |
| 回传缺失 | 受控回环端声明 12 个 UID，仅回传 11 个，C-MOVE 仍返回 0x0000 | 会话正确判为部分，列明 1 个缺失 UID，已收 11 个文件均能读取 |
| 目录与异常 | 全缺时 0 个可读、缺 13 个。只保留 1 个时可读 1 个、缺 12 个 | 非法路径被拒，源文件被换后重新读取失败。测试基于目录副本 |
| 已知量值 | 普通中心 SV 532，斜率 2，截距 −1024，得到 40 HU。增强第 1 层原始帧 6 截距 −1019，得到 45 HU | Δx=6、Δy=5、行距 0.8 mm、列距 0.5 mm，计算为 5.00 mm |
| ROI 与窗变换 | 排除中心填充值，n=4，均值 −1014 HU，总体标准差 √5 HU。窗宽 1、反相及边界断言通过 | 数值以合成矩阵核对，未进行临床显示校准 |
| 分区验签 | 普通第 3 层右下像素变更，第 4 层检查字段变更，第 5 层无签名，第 6 层未知密钥 | 合计 14 帧通过、2 帧失败、1 帧无签名和 1 帧未知密钥。另有四区逐一修改、身份冲突和结构损坏断言 |
| 交互及源保护 | 隐藏 Qt 窗口完成双向浏览、量值、图形、撤销、调窗复位及网络调阅。源文件摘要一致 | 原 9 组测试与新增 6 组测试通过。另测 500 帧增强对象和 500 个单帧文件 |

### 新增协议和编码验证

| 输入或场景 | 实测结果 |
|---|---|
| 两组 DICOMDIR 经独立 Orthanc 调阅 | 共 22 实例、27 帧。分别核对帧键、像素和验签状态，全部匹配 |
| 压缩检查 | 3 个序列各 3 个对象。接收的传输语法分别为 JPEG-LS 无损 .4.80、JPEG 2000 无损 .4.90、RLE .5，状态均为 0x0000 |
| 压缩检查的事件 ZIP | 导出 48 条事件，丢失 0 条。附 docs/evidence/example-events.zip，内含两份事件文件与校验清单 |
| 其他样本与限制 | 测试了隐式小端、JPEG 2000 有损和 JPEG-LS 近无损。标为有损或语法可能有损的对象停用 HU、ROI 和 MPR。JPEG 基线、扩展和传统无损的完整 CT 用例仍待实测 |
| CTHub 随包输入 | 8 层示例全部通过。另一个 7 帧示例含 5 帧通过、1 帧无签名、1 帧左上像素校验失败。只保留汇总结果 |
| C 组随包输入 | 读取 JPEG 2000 无损和有损示例及增强 CT。原 CT_small_signed 显示未知密钥，异常 bad_sequence 未作为有效图像接收 |
| 新版 Qt 验收 | 实际触发三种 ROI、定时播放与暂停、曲线回滚、重建定位和日志导出。隐藏窗口重建测试通过冠状位中点定位到第 6 层 |

### 性能样本

本机 Windows x64、Python 3.12、隐藏 Qt 窗口。使用 500 个不同 SOP UID 的 512×512、16 位、未签名、Explicit VR Little Endian 本地文件。先生成样本，计时从会话构建开始，首个进度回调 0.0674 秒，首次隐藏绘制完成 4.634 秒。逐层 1 → 500 → 1 的实例与层号均匹配。

| 操作 | P50 | P95 | 最大值 |
|---|---:|---:|---:|
| 两层缓存往返 | 30.11 ms | 41.66 ms | 49.55 ms |
| 连续顺序切层 | 34.23 ms | 48.49 ms | 55.37 ms |
| 窗宽窗位重绘 | 18.77 ms | 28.43 ms | 39.75 ms |

首次串行打开文件的复测耗时 18.997 秒，当时另有打包工作在运行。现对至少 16 个引用的批次使用 6 个线程预开文件，队列最多 8 个句柄，按原顺序读取、核对和解码。两次实测系统负载不同。每组预热 10 次，统计随后 100 次。计时覆盖程序调用、重绘和事件处理，排除网络、介质挂载及显示器扫描。初版的 10 秒首图、100 毫秒缓存 P95 和 150 毫秒调窗目标在这个测试条件下达到。可见窗口端到端延迟、实际外院介质、指定院方 PACS、正式签名方及 30 分钟稳定性仍需独立验收。

源码 docs/evidence 目录保留 test.txt、orthtest.txt、partial.txt、uitest.txt、benchmark.txt。演示数据为几何体模，用于功能核对，不具备临床解剖或病理含义。当前 DIMSE 未配置 TLS、用户认证或审计。仅在隔离的教学环境使用合成或获准的匿名数据。正常退出时清理本次临时缓存，异常中止可能留下缓存，截图也可能含敏感文字。
