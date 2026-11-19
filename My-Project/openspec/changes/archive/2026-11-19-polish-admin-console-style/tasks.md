# Tasks

## 1. 样式表与加载

- [x] 1.1 新增 `src/pacs_server/gui/style.qss`，按 design 第 2 节的配色覆盖 QTabWidget / QTabBar、QGroupBox、QPushButton（默认 / `[role="primary"]` / `[role="danger"]` / 悬停 / 禁用）、QLineEdit、QTableWidget / QHeaderView、QTreeWidget、QTextEdit、QScrollBar；验证：文件存在且能被 Qt 解析（`app.setStyleSheet` 不报错）
- [x] 1.2 在 `gui/app.py` 中实现 `apply_theme(app)`：读取 style.qss 并应用，读取失败时记日志并保持默认外观；`run_gui` 调用它；确认构建出的 wheel 中包含 style.qss（`uv build` 后检查，或在包内用 `importlib.resources` 读取并验证）

## 2. 控件层面的配合

- [x] 2.1 给主按钮设 `role=primary`（启动服务、新增、保存修改、全量核查、确认选中告警、校验审计链），给警示按钮设 `role=danger`（停止服务、停用、移除条目）；按钮文字与信号连接不变；验证：TC-R20-N2 仍通过
- [x] 2.2 `_table()` 开启斑马纹、统一行高、表头加粗，并设置 `ElideMiddle`；`_fill()` 为单元格设置 tooltip（全文），UID 列限制最大宽度；验证：TC-R20-P1 中各表行数断言不变
- [x] 2.3 告警 / 核查行底色与红 / 绿提示文字改用 design 第 2 节的新色值（只改颜色常量）
- [x] 2.4 服务状态页键值区：标签右对齐、次要色，数值左对齐、加粗，第三列吸收拉伸；不增删行；验证：状态页 14 个字段（含复核修复新增的“审计锚点正常”）仍全部显示

## 3. 测试、截图与文档

- [x] 3.1 `tests/test_gui_smoke.py` 的 qapp 夹具调用 `apply_theme`，新增断言“应用样式表非空且含主色 #1f6feb”；TC-R20-P1 / N1 / N2 原有断言不放宽，全部通过
- [x] 3.2 重新生成 `docs/evidence/screenshots/` 的六张截图并逐张目视核对（文字可见、主次按钮可分、告警行着色正确、无布局错位）
- [x] 3.3 运行全套测试（`scripts/run-tests.ps1`）并重新生成测试报告；在 `docs/process/workflow-record.md` 记录本次改动与证据；README 截图说明视需要更新；真窗口外观的目视确认如未由用户完成，在记录中如实标注为“未执行（H）”
- [x] 3.4 运行 `openspec validate polish-admin-console-style --strict` 并确认通过

## Workflow follow-up

- 本 change 与 `add-pacs-image-server` 都保持未归档，归档由用户决定。
- 如果以后要做 explore 中的 B 档（首页状态卡片、彩色级别标签），应另开一个 change，并为 `admin-console` 写 spec delta。
