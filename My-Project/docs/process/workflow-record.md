# 工作流程记录（Claude Code 实际执行情况）

- 执行者：Claude Code（模型 claude-opus-5-5），由 Codex 调度，两轮会话：第 1 轮只做需求评审，第 2 轮完成实现。
- 本文件如实记录：实际收到并读过的来源、执行过的关键命令、对项目以外产生的影响、遇到的问题及处理方式。
- 没有调用任何子 agent；没有联系任何人；没有执行真实跨组联调。

## 1. 实际收到并读过的来源

| 来源 | 何时读 | 怎么读 | 备注 |
|---|---|---|---|
| `work/context/user-request.md` | 第 1 轮 | 全文 | Codex 的摘要（第 2 轮确认：其中的“默认假设”是 Codex 的执行建议，不是用户确认） |
| `work/context/module3.txt`（3 页） | 第 1 轮 | 全文 | 第 2 轮没有改动（文件大小、时间戳不变），与 PDF 逐页对照过 |
| `work/context/module2.txt`（6 页） | 第 1 轮 | 全文 | 同上 |
| `work/claude_round1.md` | 第 1 轮 | 全文 | 第 1 轮任务提示（已复制到 `docs/requirements-discussion/00-…`） |
| `work/context/user-verbatim.md` | 第 2 轮 | 全文 | 用户三轮消息原文，以及 Codex 附加的执行说明（已区分） |
| `work/context/transfer-manifest.json` | 第 2 轮 | 全文 | 用 `sha256sum` 复核两份 PDF：e8a5df28…（模块三）、d00fce56…（练习 2-3），与 manifest 一致 |
| `work/context/模块三-项目要求指南书.pdf` | 第 2 轮 | Read 工具逐页读取 3 页（文本 + 页面图像） | 内容与 module3.txt 一致 |
| `work/context/练习2-3 医学影像篡改验证-需求梳理学生任务书.pdf` | 第 2 轮 | Read 工具逐页读取 6 页（文本 + 页面图像） | 内容与 module2.txt 一致（表格为空白模板） |
| `work/claude_round2.md` | 第 2 轮 | 全文（作为用户消息接收） | Codex 第二轮回复，原样复制到 `docs/requirements-discussion/02-…` |

**没有读过**：`work/run_claude.py`、`prepare_context.py`、`package_submission.py`、`claude_status.py`、`work/claude/*.jsonl`（Codex 的调度脚本与运行日志）。

## 2. 关键过程（按时间）

1. **第 1 轮**：只读核查环境（Python 版本、包是否存在、PyPI 是否可达、DCMTK 是否存在、端口是否占用）；写出 `work/context/claude-round1-review.md`。
2. **第 2 轮**：
   1. 读取原话、两份 PDF 与 manifest，并复核哈希。
   2. 写第二轮决策与差异记录（`03-claude-round2-decisions.md`）。
   3. **调用 `openspec-explore` skill** 做针对性查漏（Skill 工具），结果见 `04-openspec-explore-gap-check.md`。**没有运行 `/clarify`**（本环境没有该 skill）。
   4. 建立依赖环境：`uv sync`（详见第 3 节）。
   5. 在 pynetdicom 3.0.4 源码中核实了以下 API：`Event.encoded_dataset`、`file_meta`、`ACSE._negotiate_as_acceptor` 的拒绝路径、C-MOVE / C-GET 子操作失败计数、状态码表。
   6. OpenSpec（真实 CLI，1.15.0；日志见 `docs/process/logs/`）：
      - `openspec init --tools claude --language zh-CN --no-animation .`
      - `openspec new change add-pacs-image-server`
      - `openspec status` / `openspec instructions {proposal,specs,design,tasks} --change …`：按返回的模板写 proposal、7 个 spec、design、tasks
      - `openspec validate add-pacs-image-server --strict` 通过
      - `openspec instructions apply --change …`，随后实现并逐项勾选 tasks
      - **没有执行 archive**；没有以斜杠命令形式调用 `/opsx:*`（使用的是 CLI 与 skill）。
   7. 实现 `src/pacs_server/`，编写测试，并迭代修复（第 5 节）。
   8. 下载 DCMTK 3.7.1 便携版做独立实现互操作（第 3 节）。
   9. 运行全部测试、演示、CLI 冒烟、GUI 离屏冒烟；生成测试报告。

## 3. 对项目以外产生的影响（如实列出）

| 动作 | 位置 | 说明 |
|---|---|---|
| uv 下载 Python 3.12.14 | `%APPDATA%\uv\python\cpython-3.12.14-windows-x86_64-none` | `uv sync` 首次尝试时自动下载，但创建次版本链接失败（`Missing expected target directory…`），留下未完成的安装。随后改用已有的 Codex 自带 Python 3.12.14 建 `.venv`。该目录可由用户自行删除，不影响项目 |
| uv 包缓存 | `%LOCALAPPDATA%\uv\cache` | 从 PyPI 下载 pydicom、pynetdicom、numpy、PyQt5、PyQt5-Qt5、pytest 等 wheel |
| 网络访问 | pypi.org、dicom.offis.de | 只用于下载依赖与 DCMTK、列出 DCMTK 下载目录；没有发送任何用户或项目信息 |
| DCMTK 3.7.1 便携版 | `work/tools/dcmtk/`（项目之外） | 来源 `https://dicom.offis.de/download/dcmtk/current/bin/dcmtk-3.7.1-win64-dynamic.zip`，SHA-256 `a94ebcf1bff8bf62b29da867df8a9c903f8ec2fb7284aebb976b68c1369a192c`；解压前检查过压缩包内没有不安全路径。没有安装系统服务，没有修改 PATH 或其他全局设置 |
| 本机端口 | 127.0.0.1:11112–11121 及随机端口 | 测试和演示时临时监听；结束后进程退出 |

没有修改全局设置、注册表或防火墙；没有读取凭证；没有启用付费额度；没有外发消息。

## 4. 依赖与版本（`uv.lock` 锁定）

Python 3.12.14；pydicom 3.0.2；pynetdicom 3.0.4；numpy 2.5.4；PyQt5 5.15.11；PyQt5-Qt5 5.15.2（PyQt5-Qt5 5.15.19 没有 Windows wheel，所以锁定在 5.15.2）；pytest 9.2.0。

## 5. 实施中遇到的问题与处理（未通过删测试或降低断言来解决）

| 问题 | 原因 | 处理 |
|---|---|---|
| 模拟设备按原样字节发送时报 “No presentation context … for the SCU role” | pynetdicom 的接受方按自身的传输语法顺序选择（当时 Implicit 排在前），而分块发送不允许转换语法 | 服务器改为优先接受 Explicit VR LE；模拟设备为每种传输语法各提议一个上下文 |
| TC-R6-N2 无法构造“请求 UID 与数据集 UID 不一致”的文件 | `pydicom.save_as(enforce_file_format=True)` 会把 File Meta 改回与数据集一致 | 测试改为直接拼接 File Meta 与原数据集字节 |
| TC-R21-N1 / N2 一开始失败 | 测试在 `release()` 之后才读 `is_established` | 改为释放前先记录（产品代码没有改动） |
| 全套测试出现 83 条警告 | junit `xunit2` 格式与 `record_property` 不兼容 | 配置 `junit_family = "xunit1"` |
| GUI 离屏截图没有文字 | Qt offscreen 平台默认没有字体库 | 测试中设置 `QT_QPA_FONTDIR` 指向 Windows 字体目录，界面字体设为微软雅黑；修复后逐张查看截图核对 |
| 追溯测试发现 TC-R13-N1 只有 spec、没有独立测试 | 断言当时合并在 TC-R13-P1 中 | 拆成两个独立用例 |
| CLI `status` 显示 `"running": false` 容易误读 | 服务运行在另一个进程里 | 改为探测端口是否在监听；`cli-smoke.log` 中保留修复前的输出并加了注释 |
| 审计中空查询键被记成 `"None"` | `str(None)` | 改为记空字符串 |
| 演示日志混入 PowerShell 错误记录；`pytest-full.log` 被写成 UTF-16 | 告警日志写到了 stderr；PowerShell 5.1 的 Tee-Object 默认 UTF-16 | 演示时关闭重复的告警日志；脚本改为通过 cmd 重定向写 UTF-8 |

## 6. 证据清单

| 证据 | 位置 |
|---|---|
| 测试报告 | `docs/testing/test-report.md` |
| 原始日志 | `docs/testing/logs/`（pytest-full.log、junit.xml、demo-run.log、cli-help.log、dcmtk-interop.log；2026-11-12 的 cli-smoke.log 等旧日志已移到 `docs/testing/history/run2-before-scope-cut-20261112/`） |
| OpenSpec CLI 日志 | `docs/process/logs/` |
| GUI 截图 | `docs/evidence/screenshots/`（离屏，E4） |
| 讨论记录 | `docs/requirements-discussion/` |

## 7. 需要用户本人完成的事项

- 复核需求定义文档与核心代码，确认能够现场解释。
- 填写学员号、姓名、组员、个人贡献、项目小结。
- 完成其余页面的真人 GUI 验收（服务状态页已于 2026-12-16 由用户核对，见第 16 节），以及与 A / C 组的真实联调（如课程安排）。
- 决定是否接受 D1–D22 等实验基线假设，并向信息科 / 影像科确认待确认问题。

## 8. 第 3 轮：独立复核后修复（2026-11-12）

### 8.1 收到的输入（实际读过）
| 来源 | 说明 |
|---|---|
| Codex 第 3 轮消息 | 告知独立复核实际复现了 2 个核心异常处理问题，要求集中修复；并附用户的补充原话（下面原样记录） |
| `work/independent-repro/results.json` | Codex 的复现结果（已原样复制到 `independent-review/codex-results-before-fix.json`；原件未改动） |
| `work/repro_integrity_edges.py` | Codex 的复现脚本（已原样复制到 `independent-review/codex-repro_integrity_edges.py`） |

用户补充原话（只作为协作偏好记录，**不改变项目需求**）：
> “你在这里是不是检查，问它话，会不会给它带来过多的开销？你要不然就单纯的去观察结果，实在不行再弱弱问一句。你现在是怎么做的？它进行一点你就对话问它到哪了吗？”
>
> “再确认一下，你让opus5.5用的是max下面一档的extra对吧？为啥这么慢”

Codex 说明：全程固定 `claude-opus-5-5` / xhigh；只向 Claude 发过前两轮正式任务，本轮是因实际复现的问题才补充的唯一一次集中修复请求。

### 8.2 两个问题与根因
1. **malformed_baseline_json**：`verify_instance` 对 `meta_json` / `tiles_json` 直接 `json.loads`，基线不可解析时抛 JSONDecodeError，整个 `verifier.run` 中断，BASELINE_TAMPERED 告警为 0；基线行缺失时，还会用 None 去做比对，产生误导性的结果。
2. **audit_anchor_write_failure**：入库事务 COMMIT 之后 `audit.anchor` 抛 OSError，被通用 `except` 捕获后删除了已提交实例的文件；接着失败审计又调用 anchor 再次抛异常，处理器异常使 pynetdicom 返回 0xC211。结果是“索引 1 行、文件 0 个”，违反 R5。

### 8.3 修复（设计见 design D-L、D-M）
- 锚点：
  - 新增 `anchor_safely`，任何锚点写入异常都不再向调用方抛出；首次失败进入降级并告警 AUDIT_ANCHOR_FAILURE。
  - 新增 `recover_anchors` 补写所有未锚定 seq；入库预检先尝试恢复，失败则返回 0xA701。
  - COMMIT 是唯一提交点；提交后锚点失败时，用补偿事务撤销本次入库并写 STORE_ROLLED_BACK，然后再删文件、返回 0xA701。
  - 失败路径上的审计和告警改为尽力而为；`handle_store` 增加安全网。
  - 成功语义明确为“已持久化 + 已建立基线 + 审计已锚定”。
- 基线：
  - `load_baseline_meta` / `load_baseline_tiles` 做格式与结构校验；基线缺失、JSON 无效时报告 BASELINE_TAMPERED，其余比对降级进行；
  - `verify_instance` 做单实例隔离，残余异常记为 VERIFY_ERROR。

### 8.4 验证
- 修复前，用包装脚本原样重跑 Codex 脚本，结果与 Codex 一致（`claude-rerun-before-fix.json`）。
- 修复后重跑（`claude-rerun-after-fix.json`）：
  - `malformed_baseline_json`：completed = true，BASELINE_TAMPERED，告警 1；
  - `audit_anchor_write_failure`：0xA701，索引 0，文件 0。
- 新增 6 个回归用例（`tests/test_independent_review_fixes.py`）：
  - TC-R14-N2、TC-R15-N5、TC-R16-N2（基线不可信）；
  - TC-R5-N3（只让 STORE_ACCEPTED 的锚点失败，专门覆盖“提交后补偿撤销”路径，并验证恢复后重发与已有序列）；
  - TC-R5-N4（锚点持续失败与恢复）；
  - TC-R18-N4（非入库操作不抛异常、恢复后补锚）。
- 原有用例和断言没有删除或放宽。上一轮的测试记录保留在 `docs/testing/history/run1-before-independent-review/`。
- 全套测试与 `openspec validate --strict` 的结果见 8.5。

### 8.5 本轮结束时的结果（实测）
- 全套测试：**91 passed**（修复前 85 个；新增 6 个回归用例，原有用例与断言未删、未放宽）。
  - 报告：`docs/testing/test-report.md`（重新生成，R1–R21 仍是每条至少一正一反）
  - 日志：`docs/testing/logs/pytest-full.log`、`junit.xml`
  - 复核前的记录：`docs/testing/history/run1-before-independent-review/`
- `openspec validate add-pacs-image-server --strict`：valid；tasks 32/32；change 未归档（日志 `logs/openspec-04-after-review-validate.log`）。
- 演示脚本：重跑后自检 10/10 通过（`docs/testing/logs/demo-run.log`；旧日志移到 history）。
- 修复后原样重跑 Codex 复现脚本：两个场景均已修复（`independent-review/claude-rerun-after-fix.json`）。
- **性能观察（如实记录）**：TC-CC1-P1 的实测耗时在复核前为 7.9 s，本轮全套运行为 35.2 s；单独重跑两次分别为 32.6 s、55.1 s（同一份代码），R10-P1 也在 6.4–11.1 s 之间波动。
  - cProfile 剖析：50 张 512×512 CT 入库，每张约 60 ms，其中新增的锚点相关调用每张约 4 ms，正常路径上没有新的热点（新增的只是一次降级标志判断）；
  - 本机纯 fsync 基准正常（50 × 512 KB 共 0.17 s），剖析时前台有其他桌面程序占用 CPU；
  - 因此判断耗时变化主要来自运行环境，但**没有完全证实**；
  - 不论哪种情况，都仍在 300 s 的实验阈值之内。

## 9. 界面换皮：change `polish-admin-console-style`（2026-11-19）

- 来源：用户在 `/opsx:explore`（“我想让界面更好看一点”）后选择 A 档“只换皮”，随后 `/opsx:propose` 建立本 change（`skip_specs: true`，没有改变 R20 的可观察行为），`/opsx:apply` 逐条实现。
- 实现：
  - 新增 `src/pacs_server/gui/style.qss`；
  - `gui/app.py` 新增 `apply_theme()`、`_button()`（主次按钮靠 `role` 属性区分，文字与信号不变）；
  - 表格开启斑马纹、中间省略、tooltip，UID 列与“对象”列限宽；
  - 色值统一，状态页键值区紧凑排布。
- 实施中目视核对截图发现并修复两个问题：①全局背景规则让复选框的勾选框不可见 → 补上 `QCheckBox::indicator` 样式；②告警页 / 审计页的“对象”列装的是实例 UID，但表头不含“UID”，没被限宽，把“结果”“详情”挤出可视区域 → 限宽规则覆盖“对象”列。
- 验证：
  - Qt 解析样式表时无告警，wheel 中包含 style.qss；
  - 新增 TC-UI-THEME-1，TC-R20-P1 / N1 / N2 原有断言不变；
  - 全套 **92 passed**；
  - 六张截图重拍并逐张目视核对。
- 未执行：真实窗口（非离屏）外观的真人目视确认（H），需用户运行 `scripts\start-gui.ps1` 查看。

## 10. 告警级别彩色徽章：change `add-console-severity-badges`（2026-11-19）

- 来源：用户在 `/opsx:propose` 中提出“彩色级别也想做，要 fancy 一点”。本 change 新增 R22–R24（`admin-console` 的 spec delta），需求定义文档升到 v1.2。
- 实现：
  - 新增 `gui/badges.py`：一处配色表、取值映射、WCAG 对比度函数、`BadgeDelegate`（圆角胶囊 + 圆点 + 文字，第 0 列行首色条）；
  - `gui/app.py`：`_fill` 写入徽章数据；告警页加计数胶囊与单选筛选、空状态，标签页加计数徽标；核查类别、审计结果、白名单启停改为徽章；
  - `style.qss` 加胶囊样式。
- 实施中目视发现并修复：①标签页徽标被 Qt 默认的 16 px 图标尺寸压缩 → 设置 `iconSize(28×18)`；②第 0 列文字压在行首色条上 → 有色条的单元格自绘背景后再右移绘制文字。告警行的整行底色（polish 任务 2.3 设定）按本 change 的 design 改为色条，未使用的常量已删除。
- 验证：
  - 新增 TC-R22-P1 / N1、TC-R23-P1 / N1、TC-R24-P1 / N1（数据层 + 截图像素抽样，容差 ±12），以及 TC-U-BADGE-1..3（五种配色对比度为 5.59–7.24:1，均 ≥ 4.5）；
  - TC-DOC-4 扩展为纳入全部未归档 change 的 spec 场景、R1–R24；
  - 全套 **101 passed**；
  - 截图重拍并逐张目视核对，新增 `07-告警-仅高级别.png`。
- 未执行：真实窗口外观的真人目视确认（H）。

## 11. 归档与规格库合并（2026-11-19）

- 来源：用户 `/opsx:archive`：“把这次的规格合并进正式规格库 openspec/specs/，作为下一次修改的基线”。
- 按 archive 流程检查：三个 change 的 artifacts 都已完成（polish 的 specs 按 `skip_specs` 跳过），任务 32/32、12/12、10/10；所有 delta 都只有 ADDED，没有阻塞同步的情况。
- 同步：
  - `add-pacs-image-server` 新建 7 份主规格（R1–R21）；
  - `add-console-severity-badges` 向 admin-console 追加 R22–R24，保留原有 Purpose；
  - 共 24 条需求、80 个场景；
  - `openspec validate --specs --strict` 7/7 通过。
- 归档：移动到 `openspec/changes/archive/2026-11-19-{add-pacs-image-server, add-console-severity-badges, polish-admin-console-style}`。
- 连带修改：
  - TC-DOC-4 改为以 `openspec/specs/`（加进行中的 change）为来源；
  - README、需求定义文档、交付说明等文档中的路径改为指向规格库或归档目录；
  - 历史讨论记录与日志不改写。

## 12. 按 week11 需求评审精简范围：change `reduce-scope-week11-review`（2026-12-10 起草，2026-12-16 实施并归档）

- 来源：用户转述 week11 需求评审时老师的意见（老师原话没有书面记录）。用户 2026-12-10 的消息说老师表示“只需要完成白名单准入，接受入库，连通，查阅调阅。不用做完整性、告警、审计”；
  2026-12-16 用户更正：老师看过汇报 PPT 后说“不需要审计，只需要可以接受A来的，存储，查找，给C，还有白名单准入的功能就可以”，并说明“并不是说MOVE和GET二选一”。
  用户明确要求“只对项目进行改动”“把冗余的功能删掉”。
- 决定：C-ECHO / C-STORE / C-FIND / C-MOVE / C-GET 五种服务全部保留（“给 C”两种方式都可，C 组任选其一）；删除完整性基线与核查、篡改注入、告警、审计日志链及其界面、命令、配置和测试。
- 规格：R14–R18、R22、R23 删除（integrity-verification、alert-audit 两个 capability 退役）；R2、R5、R7、R8、R13、R20、R24 以同编号新标题重写（OpenSpec 的 MODIFIED 不能删除场景，因此用 REMOVED + ADDED）；R1、R3、R4、R10、R11、R12、R19、R21 修改（审计 / 告警断言改为运行日志断言，新增 TC-R11-P2、TC-R19-N2、TC-R21-N3）。
- 实现（Claude 生成）：
  - 删除 `integrity.py`、`alerts.py`、`audit.py`、`sim/tamper.py` 与对应测试文件；`db.py` 删除五张表，instances 表增加三列哈希（旧 runtime 打开时报 SchemaError，提示重新初始化）；
  - 新增 `runlog.py`（运行日志，dicom / store / admin / service 四个类别），原来写审计 / 告警的地方改为写日志；操作员默认记为 `local-operator`，不再读取 Windows 用户名；
  - 控制台只保留服务状态、白名单、影像库三个基础页面；命令行删除 verify / alerts / audit / tamper；演示改为 10 步、自检 9 项。
- 精简前的完整项目备份在 `work/submission/My-Project.bak-20261210-before-scope-cut/`（不随提交）。

## 13. DICOM 通信日志：change `add-dicom-comm-log`（2026-12-16 实施并归档）

- 来源：2026-12-10 模块三作业（用户以图片发送）：在 DICOM 网络通信中记录通信时间、双方 AE Title、对端 IP 端口、关联建立或拒绝结果、协商的 SOP Class 与传输语法、操作的状态码、耗时与错误信息；能区分“传输语法未获接受”与“接收端返回存储失败”、“查询成功但无匹配”与“查询失败”；在软件中加入通信日志导出；提交不同联调场景的通信日志和最新 `/My-Project`（含 openspec）。
- 规格：新 capability `dicom-comm-log`，R25 关联与协商、R26 DIMSE 操作、R27 级别开关与查看、R28 导出，共 19 个场景。
- 实现（Claude 生成）：
  - `netserver.py` 用 pynetdicom 的 EVT_DIMSE_RECV / EVT_DIMSE_SENT 与关联事件记录每个请求和最终响应，按 Message ID 计时；关联号 `#N`、出站 `#N>out`；所有日志代码包在 try 中，日志失败不影响协议；
  - `commlog.py`：状态码含义与级别、日志解析、筛选、导出（log / CSV）；命令 `pacs log level|show|export`；控制台新增“通信日志”页；
  - 实施中发现：pynetdicom 的 A_ASSOCIATE 原语没有 `implementation_version_name` 属性，TRACE 级别记录提议时会抛异常导致协商挂起 → 改为从 `assoc.requestor` 读取并加 try。
  - `scripts/run_comm_scenarios.py` 生成联调场景的通信日志与 `场景索引.md`（本机回环，不是跨组联调）：最初 20 个场景，对端为 DCMTK 3.7.1 与 pynetdicom 模拟器；Orthanc 场景 21–31 见第 15 节。
- Orthanc：作业建议打开 Orthanc 等测试软件的日志开关。最初本机没有 Orthanc，下载需用户许可，所以第一版提交包没有 Orthanc 日志；用户同意下载后补上（第 15 节）。

## 14. 两个 change 的验证与归档（2026-12-16）

- 测试：`scripts/run-tests.ps1` 全量通过（用例数见 `docs/testing/test-report.md`）；TC-DOC-4 改为按“主规格 + 进行中 change 的 delta”计算生效需求，并核对生效需求恰为 R1–R13、R19–R21、R24–R28，不再读取项目外的需求定义文档。
- 隐私：测试记录、原始日志与导出文件头不再写本机用户目录（替换为 `%USERPROFILE%` / `<runtime>`）；历史日志做了同样的替换（见 `docs/testing/history/run2-before-scope-cut-20261112/README.md`）。
- 归档（日志见 `logs/openspec-05-archive-20261216.log`）：
  - 计划先归档 reduce-scope 再归档 add-dicom-comm-log；第一次归档 reduce-scope 时 CLI 拒绝（alert-audit 的需求被全部删除，需要在 `.openspec.yaml` 中声明 `retire_capabilities: true`），未改任何文件；
  - add-dicom-comm-log 随后归档成功（两个 change 没有重叠的需求，顺序不影响结果），之后把 dicom-comm-log 主规格中 CLI 生成的占位 Purpose 改为正式说明；
  - 加上 `retire_capabilities: true` 后 reduce-scope 归档成功，integrity-verification 与 alert-audit 两份主规格退役；
  - 归档后按编号重排 dicom-access-control 与 image-ingest 主规格中的需求顺序，更新 admin-console 的 Purpose；`openspec validate --all --strict` 6/6 通过。
- 未执行：真实跨组联调（X）、真人 GUI 验收（H）。项目外的需求定义文档、PRD、子系统图与录音未改。（Orthanc 日志已在第 15 节补上；服务状态页的真人检查见第 16 节。）

## 15. Orthanc 对端场景（2026-12-16，用户同意下载后）

- 用户指令：“可以，你下载 Orthanc 补上日志吧”。
- 下载：`Orthanc.exe` 1.13.1（官方 Windows 64 位版本，来源 `https://orthanc.uclouvain.be/downloads/windows-64/orthanc/1.13.1/Orthanc.exe`），29,054,976 字节，SHA-256 `34cec0bb4eadacb47938b0c7c89c934b241e67b66998869c0bb52821b819e384`；文件没有 Authenticode 签名（版本信息为 The Orthanc project 1.13）。放在 `work/tools/orthanc/1.13.1/`，不随提交包；没有安装为 Windows 服务，也没有改系统设置。
- 摸底：先用最小配置在本机启动，确认 `--verbose --trace-dicom --logfile=…` 的日志内容，并逐个试探 REST 接口 `/modalities/{id}/echo|store|query|move|get` 与 PACS_B 的交互；`--openapi` 与 `--cheatsheet` 两个导出接口文档的参数在本机都异常退出（退出码 139），未使用。
- 实现（Claude 生成）：`run_comm_scenarios.py` 增加 `OrthancPeer`：在临时目录写配置（HTTP 只绑定 127.0.0.1、`RemoteAccessAllowed=false`、随机端口、登记 `pacs_b` / `pacs_b_rogue`（本端 AE 改为未登记的 ORTHANC_ROGUE）/ `pacs_b_wrong_called`（对端 AET 写成 WRONG_AE））后以命令行启动，PACS_B 白名单登记 `ORTHANC`；新增场景 21–31；每个场景按 orthanc.log 的字节位置截取片段，与 REST 请求 / 响应一起保存，并对 Orthanc 日志也做自动判定；Orthanc 日志与 REST 记录写入前把临时目录、用户目录替换为占位符。`src/` 未改动。
- 结果：31 个场景全部符合（含 Orthanc 的 11 个）。Orthanc 侧日志清楚地区分了两组诊断用例：存储失败时为 `DIMSE Status : 0xa700` 与 `C-STORE SCU … failed with DIMSE status 0xA700`；查询无匹配时只有最终 `0x0000: Success: Matching is complete`、REST 返回 200 且应答数为 0；查询失败时为 `0xa900` 与 `C-FIND SCU … failed`、REST 返回 500。
- 如实说明：Orthanc 的动作由 REST 触发，不是在它的界面上人工操作；“传输语法未获接受”无法用 Orthanc 复现（它总会附带备选传输语法），仍以 pynetdicom 演示；Orthanc 的 DICOM 端口在运行期间监听本机所有网卡（配置样例中没有找到绑定地址选项），Windows 可能弹出防火墙提示，Claude 未操作任何系统对话框。

## 16. 真人界面检查：服务状态页（2026-12-16）

- 起因：用户要求“指导我去做真人界面验收，一步一步”。Claude 拟了 8 步检查（H-01 至 H-08），并准备了专用 runtime `runtime/h-accept`：用 `pacs demo` 生成合成数据，另用 `pacs synth` 生成 11 张备用图。
- 用户操作：在 PowerShell 中启动控制台，核对服务状态页，报告“都一致，不过确实文字还是怪怪的，懒得改了”，并发来截图。
- 记录：`docs/testing/human-gui-acceptance.md`。截图存为 `docs/evidence/human/H-01-服务状态页-真实窗口-20261216.png`，存档前裁掉了显示本机用户目录的标题栏。
- 结果：服务状态页的 10 项显示与预期一致；用户反映文字观感欠佳，按用户决定本期不改。
- 未执行：H-02 至 H-08（白名单、影像库、通信日志三页，以及启停、导出等操作），用户在 H-01 之后结束了检查。这些项目仍只有离屏自动化冒烟（E4）。
