# Design

## Context

- 动机见 proposal.md 的 Why。
- 现状：`gui/app.py` 中的 `ConsoleWindow` 用 QTabWidget 组织六页；表格都由 `_table()` 创建（不可编辑、整行选择）。严重级别的行底色由 `_fill(..., colors)` 设置，几条红 / 绿提示通过行内 `setStyleSheet` 实现。全局只调用了 `app.setFont(QFont("Microsoft YaHei", 9))`。
- 离屏冒烟测试（`tests/test_gui_smoke.py`）在 `QT_QPA_PLATFORM=offscreen` 下运行，靠 `QT_QPA_FONTDIR` 指向 Windows 字体目录才能渲染中文，并截图到 `docs/evidence/screenshots/`。
- 约束：只用 PyQt5 自带能力，不新增依赖；R20 的可观察行为保持不变（见 proposal）。

## Goals / Non-Goals

**Goals:**
- 统一、克制的浅色医疗系统风格：层次清楚，主次按钮可分，告警级别醒目，并且在投影上看得清。
- 样式只在一个地方定义，`run_gui` 和冒烟测试共用，截图与真实运行看起来一致。
- 改动可回退：去掉样式表就回到现在的外观。

**Non-Goals:**
- 不改页面结构，不加状态卡片，不改导航方式（这些是 explore 中的 B / C 档，本期不做）。
- 不做深色主题和主题切换，不加图标资源。
- 不改任何按钮文字、事件处理或数据展示内容。

## Decisions

### 1. 样式表放在独立文件 `gui/style.qss`，由 `apply_theme(app)` 加载
- 理由：样式与逻辑分离，便于评审和回退；QSS 本身是 Qt 的标准机制。
- 备选：直接写成 Python 字符串常量。更省事，但长 CSS 混在代码里不易读。
- 文件读取失败时只记日志、继续使用默认外观，GUI 不能因样式问题而打不开。
- `pyproject.toml` 需确保 `style.qss` 随包分发（hatch 默认会包含包目录下的非 .py 文件，实现时核实）。

### 2. 配色（浅色，单一主色）

| 角色 | 颜色 |
|---|---|
| 主色（主按钮、选中标签、焦点框） | `#1f6feb` |
| 主色悬停 | `#1a5fd0` |
| 警示色（停止、停用、移除） | `#c62828` |
| 正文 | `#1f2328` |
| 次要文字（状态页标签） | `#57606a` |
| 背景 | `#f6f8fa` |
| 卡片 / 表格 | `#ffffff` |
| 边框 | `#d0d7de` |
| 斑马纹 | `#f6f8fa` |

告警行底色改为与之协调的浅色：高 `#fde8e8`，中 `#fff4d6`，已确认 `#eef0f2`。核查异常行 `#fde8e8`。现有红 / 绿提示文字统一为 `#c62828` / `#1a7f37`。

### 3. 按钮主次用动态属性，而不是改控件类型
- 给按钮设 `setProperty("role", "primary" | "danger")`，QSS 用 `QPushButton[role="primary"]` 选择器。未设属性的按钮就是次级样式。
- 主按钮：启动服务、新增、保存修改、全量核查、确认选中告警、校验审计链。
- 警示按钮：停止服务、停用、移除条目。
- 理由：不改变按钮文字、对象树和信号连接，冒烟测试中的按钮文字断言（TC-R20-N2）完全不受影响。

### 4. 状态页键值区排版
- 继续用 QGridLayout：标签列右对齐、次要颜色；数值列左对齐、加粗；两列之间的拉伸放到第三列，消除现在左右拉开的空白。
- 只调整对齐、字体、拉伸因子，不新增或删除行。

### 5. 表格与树
- `_table()` 中开启 `setAlternatingRowColors(True)`，行高统一约 26 px，表头加粗。
- 长 UID 列：`setTextElideMode(Qt.ElideMiddle)`。`_fill()` 为每个单元格设置 `setToolTip(全文)`，复制内容不变。
- 列宽策略保持 ResizeToContents，但对 UID 列设最大宽度，以免撑宽表格（实现时按列名识别）。

### 6. 字体
- 保留微软雅黑 9pt 作为基础；标签页与分组标题稍大（10pt），数值加粗。
- 冒烟测试已设置 `QT_QPA_FONTDIR`，样式表里不写死字体文件路径。

## Risks / Trade-offs

- [QSS 覆盖了 `_fill` 设置的行底色] → 斑马纹由 `alternate-background-color` 控制，告警行底色仍由 item 的 `setBackground` 设置（item 背景优先于 alternate 色）；实现时用截图核对。
- [离屏渲染与真实窗口有差异] → 冒烟截图只证明样式已加载、页面可渲染；真实窗口外观仍需用户在 `start-gui.ps1` 中目视确认（H 级，未执行时如实注明）。
- [样式文件没有打进包] → `apply_theme` 失败时退回默认外观，并在冒烟测试中断言样式表非空。
