# Design

## Context

- 动机见 proposal.md 的 Why。本 change 建立在 `polish-admin-console-style` 之上（共用 `gui/style.qss`、主色 `#1f6feb` 与中性色板），实现时先 apply 那个 change。
- 现状（`gui/app.py`）：
  - 所有表格都由 `_table()` 创建，`_fill(table, rows, colors)` 逐格写 `QTableWidgetItem`，并用 `setBackground` 给整行着色；
  - 告警行颜色在 `refresh_alerts()` 中按 `severity` 选，核查行固定为浅红；
  - 标签页标题通过 `setTabText(4, "告警 (n)")` 显示计数。
- 严重度来源：`alerts.ALERT_TYPES` 中每个类型都有 `(severity, suggestion)`，核查类别（PIXEL_CHANGED 等）与告警类型同名，可以直接查到严重度。
- 测试环境：离屏 Qt（`QT_QPA_PLATFORM=offscreen` + `QT_QPA_FONTDIR`），可以 `grab()` 成图片后抽样像素。

## Goals / Non-Goals

**Goals:**
- 级别一眼可辨：彩色徽章 + 中文文字 + 圆点 + 行首色条，四重线索，色弱用户也能分辨。
- 精致但克制：圆角胶囊、统一的色阶、细边框，不用渐变和阴影堆砌。
- 所有颜色只定义在一处（`badges.py` 的配色表），QSS 与绘制委托共用。
- 可测试：颜色映射、对比度、筛选、空状态都能自动化验证。

**Non-Goals:**
- 不做首页状态卡片、左侧导航、深色主题（explore 中的 B / C 档其余部分）。
- 不改变告警的生成、聚合、确认逻辑和数据结构。
- 不加动画（QSS 不支持过渡；用 QPropertyAnimation 收益太小）。

## Decisions

### 1. 用 `QStyledItemDelegate` 绘制徽章，不用单元格内嵌 QLabel
- 做法：`BadgeDelegate.paint()` 读取单元格的 `Qt.UserRole + 1`（徽章种类，例如 `"high"`）和显示文字，用 `QPainter` 画圆角矩形（半径为高度的一半）、6 px 圆点和文字；`sizeHint()` 按文字宽度返回。
- 理由：`setCellWidget(QLabel)` 每格一个控件，几百行就会卡顿，而且会破坏选择高亮与排序；委托只负责绘制，数据仍在 item 中，选择、复制、筛选都不受影响。
- 选中行时，徽章保持原色，外圈加 1 px 白边，与选中底色区分开。
- 行首色条：同一个委托在第 0 列绘制时，如果整行的 `Qt.UserRole + 2` 有值，就在单元格左缘画 4 px 竖条。原来 `_fill` 的整行底色只在不提供该角色时才使用（核查、审计表沿用斑马纹）。

### 2. 配色表（`gui/badges.py`，文字与底色对比度 ≥ 4.5:1）

| 种类 | 底色 | 文字 | 圆点 / 色条 | 用于 |
|---|---|---|---|---|
| high | `#fde8e8` | `#b42318` | `#d92d20` | 高级别告警、高严重度类别、failure |
| medium | `#fff1cc` | `#8a4b00` | `#f79009` | 中级别告警、中严重度类别、warning |
| low | `#e8eef7` | `#344e74` | `#5b7db1` | 低级别告警、info、cancelled |
| success | `#e6f4ea` | `#146c2e` | `#2da44e` | success、白名单“启用” |
| neutral | `#eef0f2` | `#57606a` | `#8c959f` | 已确认、白名单“停用”、未知取值 |

- 文字映射：high→“高”，medium→“中”，low→“低”，已确认→“已确认”；类别与审计结果保持原文（如 PIXEL_CHANGED、success），只着色。
- 该表取代 `polish-admin-console-style` design 第 2 节中“告警行浅色底”的设定：polish 的任务 2.3 只改提示文字颜色，告警行由本 change 改为色条。实现 polish 时按此处理。
- 对比度在单元测试中按 WCAG 相对亮度公式计算并断言，而不是靠目测。

### 3. 筛选用 `setRowHidden`，不重建表格
- 胶囊是 4 个可选中的 `QPushButton`（`role="chip"`，`severity="high|medium|low|ack"`，样式写在 QSS），放在独占的 `QButtonGroup` 中，并允许全部不选（`setExclusive(False)`，手动保证最多选中一个）。
- 点击后遍历行：按每行的徽章种类 `setRowHidden`；计数每次 `refresh_alerts()` 时从数据库结果重新算出。
- 理由：保留选中行和详情面板，不改变 `_alert_rows` 的下标对应关系；`ack_selected()` 仍按 `currentRow()` 取数据（隐藏的行不能被选中）。
- 空状态：表格上叠一个居中的 QLabel（`表格.viewport()` 的子控件），行数为 0 时显示“当前没有告警”。

### 4. 标签页徽标用 `setTabIcon` 生成的圆形图
- 每次 `refresh_status()` 时，根据未处理数和最高级别，用 `QPainter` 画一个 16×16 的圆，中间写数字（大于 99 显示“99+”），生成 `QIcon` 设给标签页；未处理数为 0 时设空图标。
- 标题文字统一为“告警”，不再拼接 “(n)”，避免信息重复。
- 备选：在 QTabBar 上用 `setTabButton` 放 QLabel。可以做，但会影响标签宽度计算，在 offscreen 下的布局也更不稳定。

### 5. 白名单与审计着色
- `refresh_peers()`：“启用”列写入种类 `success` 或 `neutral`，文字为“启用”或“停用”（代替原来的“是 / 否”）。TC-R20 的白名单行数断言不受影响。
- `refresh_audit()`：“结果”列写入 `outcome` 对应的种类，映射表外的取值归为 neutral。
- 核查表：“类别”列种类 = `ALERT_TYPES[category][0]`，查不到时为 neutral。

### 6. 测试方法
- 数据层：直接读取 item 的 `UserRole + 1`，断言种类与文字。
- 渲染层：`grab()` 截图后，在徽章单元格的中心偏左（圆点位置）和背景位置抽样像素，与配色表比较（每通道容差 ±12，抗锯齿和 DPI 会带来细微偏差）。
- 对比度：纯函数单测，覆盖配色表中全部五种。
- 截图：重拍六张，并新增 `07-告警-仅高级别.png`（筛选后的状态）。

## Risks / Trade-offs

- [离屏渲染的抗锯齿 / DPI 与真窗口不同，像素抽样不稳定] → 抽样点取圆点中心与底色大块区域，留出容差；只验证“落在某个色系”，不比较精确像素。
- [委托绘制在高 DPI 下文字被截断] → `sizeHint` 按 `QFontMetrics` 计算宽度并加内边距；表头列宽仍为 ResizeToContents。
- [颜色信息对色弱用户不友好] → 文字始终显示，色条与圆点只是额外线索；对比度有测试保证。
- [与 polish change 的设定重叠] → 已在上文第 2 节写明以本 change 为准；两个 change 都未归档，实现顺序是先 polish、后本 change。
