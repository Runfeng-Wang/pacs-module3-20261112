# Tasks

## 1. 前置

- [x] 1.1 确认 `polish-admin-console-style` 已 apply（`style.qss` 已存在且由 `apply_theme` 加载）；如未完成，先完成那个 change 的任务。按本 change design 第 2 节，polish 的任务 2.3 不再给告警行着整行底色。验证：`openspec instructions apply --change polish-admin-console-style` 显示全部完成

## 2. 配色与徽章绘制

- [x] 2.1 新增 `src/pacs_server/gui/badges.py`：配色表（high / medium / low / success / neutral）、文字映射、`kind_for_severity / kind_for_outcome / kind_for_category`（未知取值→neutral）、WCAG 对比度函数；单元测试断言五种配色的文字对比度都 ≥ 4.5:1、未知取值返回 neutral
- [x] 2.2 实现 `BadgeDelegate`（圆角胶囊 + 圆点 + 文字，选中态白边，第 0 列可选 4 px 行首色条，`sizeHint` 按字体度量计算）；`_fill()` 支持为指定列写入 `UserRole+1` 种类、为整行写入 `UserRole+2` 色条种类，并在这两种情况下不再设整行底色

## 3. 各页面接入

- [x] 3.1 告警页：“级别”列徽章（高 / 中 / 低 / 已确认）+ 行首色条；验证 TC-R22-P1、TC-R22-N1
- [x] 3.2 告警页顶部胶囊栏（高 / 中 / 低 / 已确认 计数 + 单选筛选，可全部取消）与空状态“当前没有告警”；“告警”标签页改为 `setTabIcon` 圆形计数徽标（颜色取最高级别，0 时不显示，>99 显示 99+）；验证 TC-R23-P1、TC-R23-N1
- [x] 3.3 核查页“类别”列、审计页“结果”列、白名单“启用”列徽章；验证 TC-R24-P1、TC-R24-N1
- [x] 3.4 `style.qss` 增加胶囊按钮样式（`QPushButton[role="chip"]`，按 `severity` 属性显示选中 / 未选中两态），颜色取自配色表

## 4. 测试、截图与文档

- [x] 4.1 在 `tests/test_gui_smoke.py` 新增 TC-R22-P1 / N1、TC-R23-P1 / N1、TC-R24-P1 / N1：数据层断言种类与文字，渲染层抽样像素（每通道容差 ±12）；TC-R20-P1 / N1 / N2 原有断言不放宽，全部通过
- [x] 4.2 重拍 `docs/evidence/screenshots/` 的六张截图，新增 `07-告警-仅高级别.png`；逐张目视核对（徽章文字清晰、颜色正确、无截断与错位）
- [x] 4.3 需求定义文档升到 v1.2：§9 增加 R22–R24，§10 增加对应验收行，§13 追溯表补充；`tests/test_docs_consistency.py` 中 TC-DOC-4 的需求范围从 R1–R21 扩到 R1–R24，并纳入本 change 的 spec 场景；验证 TC-DOC-4 通过
- [x] 4.4 运行全套测试（`scripts/run-tests.ps1`）并重新生成报告（覆盖矩阵应出现 R22–R24）；在 `docs/process/workflow-record.md` 记录本次改动；真窗口外观的目视确认如未由用户完成，标为“未执行（H）”
- [x] 4.5 运行 `openspec validate add-console-severity-badges --strict` 与 `openspec validate polish-admin-console-style --strict`，确认都通过

## Workflow follow-up

- 本 change、`polish-admin-console-style` 与 `add-pacs-image-server` 都保持未归档。归档顺序建议：先 `add-pacs-image-server`（建立 admin-console 主规格），再本 change（合并 R22–R24）；polish 不含 spec delta，顺序不限。
