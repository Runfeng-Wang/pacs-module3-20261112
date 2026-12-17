# Design

## Context

- reduce-scope-week11-review 删除审计后，`runlog.py` 是唯一的日志出口：
  - 每个 runtime 一个 `logs/pacs.log`（UTF-8）；
  - 类别有 `dicom` / `store` / `admin` / `service`；
  - 行格式：`日期 时间.毫秒 级别 [类别] [#关联号 AE@IP:端口] 消息`。
- 现在 `dicom` 类别只记录关联接受 / 拒绝 / 释放 / 中止和少量操作结果，没有逐个记录表示上下文，也没有 DIMSE 请求 / 响应的状态码、耗时、ErrorComment。
- 作业给出的参考是 Orthanc 的 DICOM 日志，例如 `Association accepted`、`Received C-STORE-RQ`、`Sent C-STORE-RSP: status=0x0000 (Success)`。Orthanc 用 `--verbose` / `--trace` 开关控制详细程度。
- pynetdicom 3.0.4 提供的钩子：
  - 通知事件 `EVT_DIMSE_RECV` / `EVT_DIMSE_SENT`：消息解码完成后、发出后各触发一次，携带完整的命令集；
  - `EVT_ACCEPTED` / `EVT_REJECTED` / `EVT_RELEASED` / `EVT_ABORTED`；
  - C-MOVE 处理器首次 yield 的第三项 kwargs 会原样传给 `AE.associate()`，可以借此为出站关联绑定事件处理器。

## Goals / Non-Goals

**Goals:**
- 一份日志能回答作业中的两类诊断问题（C-STORE 失败、C-FIND 无结果），并覆盖作业列出的全部字段。
- 行格式接近 Orthanc，人读起来顺手，程序解析也可靠，导出要用到解析。
- 有级别开关，并且有命令和界面两个导出入口。

**Non-Goals:**
- 不做 PDU 级（字节级）抓包日志。需要时用 Wireshark 或 DCMTK 的 `-d` 调试输出。
- 不做集中式日志、远程推送或日志防篡改：后者属于已删除的"审计"。
- 不记录患者姓名等人口学信息的取值。C-FIND 查询键按对端发送的原样记录，可能含 PatientName 等查询条件；联调只用合成数据，这一点在一致性声明中写明。

## Decisions

### E1 通信日志并入运行日志的 `dicom` 类别，不另开文件
- 一个时间轴上同时看到协商、操作、入库细节（`store` 类别），排查 C-STORE 失败时不用对照两份文件。导出时默认只取 `dicom` 类别，需要时用 `--category all`。
- 备选方案：单独的 `dicom-comm.log`。否决理由：同一次失败的协议记录和入库记录会被拆开；Orthanc 也是一个日志文件、按类别区分。

### E2 请求 / 响应用 DIMSE 收发事件记录，处理器只补充业务信息
- 绑定 `EVT_DIMSE_RECV` 与 `EVT_DIMSE_SENT`，记录的是线上真实收发的消息：状态码就是实际发出的状态码，pynetdicom 自己生成的响应（例如 0xA702、0xC511）也不会漏记。
- 每个关联维护 `{MessageID: 操作状态}`：
  - 收到请求时记下开始时间；
  - 处理器写入匹配数、目的地、失败原因等；
  - 发出最终响应时取出，计算耗时并写一行完整记录。
- 耗时指"请求完整收到 → 最终响应发出"，即服务器处理时间（含 C-MOVE / C-GET 的全部子操作），不含请求数据在网络上的传输时间。这一点在一致性声明中写明。
- C-GET 的子操作在同一关联中：B 发出 C-STORE-RQ、收到 C-STORE-RSP，按方向区分并记为 TRACE。
- C-MOVE 的子操作在出站关联中：首次 yield 时传入 `evt_handlers`，记录出站关联的建立 / 拒绝 / 释放（INFO），子操作记为 TRACE。

### E3 关联号与上下文标签
- 服务进程内用递增序号作为关联号，出站关联用 `#<入站号>>out`，例如 `#7>out`。
- 每行的标签为 `[#7 CT_SIM_1@127.0.0.1:53211]`，没有关联时写 `[-]`。这样同时进行的多个关联交错写入时，也能按关联号过滤。
- instances 表的 `assoc_id` 存同一个关联号，用于从库内实例反查日志。

### E4 状态码含义表
- `commlog.status_text(service, code)` 先查本项目定义的状态码（C-STORE 的 0xA700 / 0xC010 等，与一致性声明一致），再查 DIMSE 通用码和 Q/R 码（0xA801、0xA900、0xB000、0xA702、0xFE00 等）；都查不到时，用 pynetdicom 的 `code_to_category` 给出类别。
- 级别规则：
  - 成功：INFO；
  - 警告、取消、对端原因的失败：WARNING；
  - 0xA700、0xC0FF 及 0xC5xx（处理器异常）：ERROR。

### E5 级别开关
- `dicom` 类别的 logger 级别取 `config.dicom_log_level`，其他类别固定为 INFO。
- `PacsService.set_dicom_log_level()` 依次做三件事：校验取值、修改 logger 级别、保存配置并写一行 `service` 类别的记录。它是命令和界面共用的入口。
- `pacs log level` 在服务未运行时只改配置。服务运行在另一个进程时，下次启动生效；命令会提示这一点。

### E6 导出 = 解析 + 过滤 + 原样写出
- 解析：
  - 每行用固定正则拆成字段；
  - 不匹配的行（例如异常堆栈被格式化器折成同一行后极少数的残余）并入上一条记录；
  - 读取顺序：先按编号从大到小读轮转出的旧文件 `pacs.log.N`，最后读 `pacs.log`。
- 过滤后：
  - `log` 格式原样写出，并加 `#` 文件头；
  - `csv` 格式按字段写出，带 UTF-8 BOM。
- 导出只以只读方式打开日志文件。
- 时间条件只接受固定格式，不做模糊解析，避免"yesterday"一类输入被静默当成别的时间。

### E7 控制台"通信日志"页
- 第四个标签页，放在 R20 的三个基础页面之后。页面包含：
  - 级别下拉框：改动即调用 E5 的入口；
  - 筛选条件：对端 AE、最低级别、类别、包含文字；
  - 表格：显示最近 500 条，列为时间、级别、类别、关联、对端、消息。WARNING 用琥珀色文字，ERROR 用红色文字。不用徽章，R24 的徽章只给白名单用；
  - "刷新"和"导出"按钮：导出时弹出保存对话框，测试时可直接传入路径。
- 页面不自动轮询，避免日志很大时卡界面；用户点"刷新"时重新读取。

### E8 联调场景日志的生成
- `scripts/run_comm_scenarios.py` 在临时 runtime 中启动服务，按场景依次运行：
  - 可用时用 DCMTK 命令行工具，带 `-v` 输出详细日志；
  - 不可用时用本项目的 pynetdicom 模拟器。
- 每个场景执行完都会用导出功能，把该时间段的服务器日志导出到 `通信日志/<序号>-<场景>/`，同时保存客户端输出，并生成 `场景索引.md`：写明每个场景的预期和实际，以及判定要点。
- 所有对端都是本机模拟，不是真实的跨组联调，场景索引中写明这一点。

## Risks / Trade-offs

- [日志量：TRACE 下 100 张的 C-MOVE 约多出 200 行] → 默认 INFO；文件轮转 10 MB × 5。
- [`EVT_DIMSE_RECV` 在 DUL 线程触发，与处理器线程并行写日志] → logging 自带锁，单行写入是原子的；同一关联的行序由 DIMSE 的收发顺序决定，测试中按关联号断言顺序。
- [C-FIND 查询键可能含 PatientName 等个人信息] → 本期只用合成数据；一致性声明写明，生产环境需要考虑日志脱敏。这一点列入已知限制。
- [依赖 pynetdicom 内部的 kwargs 透传（C-MOVE 出站关联绑定处理器）] → pynetdicom 版本已锁定为 3.0.4，TC-R26-P3 覆盖。

## Migration Plan

1. 在 reduce-scope-week11-review 完成实施、测试通过之后实施本 change。
2. 旧 runtime 的配置文件没有 `dicom_log_level`，加载时取默认值 INFO，无需迁移。
3. 回滚：撤掉本 change 的代码即可，运行日志的其他类别不受影响。

## Open Questions

- 课程要求"打开你测试用的 DICOM 软件（Orthanc）的日志开关，查看它的通信日志"。本机没有安装 Orthanc，下载需要学员许可。本 change 不依赖 Orthanc：项目自己的日志格式参照 Orthanc，场景日志用 DCMTK 作对端。Orthanc 侧的日志是否补充，由学员决定。
