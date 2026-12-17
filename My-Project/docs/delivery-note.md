# 交付说明

- `My-Project/` 是**完整的源项目**：源码、测试、脚本、OpenSpec 规格（`openspec/`）、文档、测试日志与截图，以及锁定依赖的 `pyproject.toml` 与 `uv.lock`。
- **不需要打包**（可再生成、或属于本机运行状态）：
  - `.venv/`：运行 `uv sync` 即可重建
  - `runtime/`：演示与运行时生成的数据库、影像、运行日志、导出文件，全部是合成数据
  - `__pycache__/`、`.pytest_cache/`
  - pytest 临时目录
- `.claude/` 是 `openspec init --tools claude` 生成的项目级 OpenSpec skill 与命令，属于 OpenSpec 工作流的一部分，可以保留。
- DCMTK 便携版放在 `work/tools/dcmtk`（项目之外），只用于本机互操作测试，**不随项目交付**。来源：
  `https://dicom.offis.de/download/dcmtk/current/bin/dcmtk-3.7.1-win64-dynamic.zip`，
  SHA-256 `a94ebcf1bff8bf62b29da867df8a9c903f8ec2fb7284aebb976b68c1369a192c`。
- Orthanc 1.13.1（官方 Windows 64 位版本，2026-12-16 经用户同意下载）放在 `work/tools/orthanc/1.13.1/`（项目之外），只用于本机回环联调场景（`scripts/run_comm_scenarios.py` 场景 21–31），**不随项目交付**，未安装为服务。来源：
  `https://orthanc.uclouvain.be/downloads/windows-64/orthanc/1.13.1/Orthanc.exe`，29,054,976 字节，
  SHA-256 `34cec0bb4eadacb47938b0c7c89c934b241e67b66998869c0bb52821b819e384`（文件无 Authenticode 签名）。
- 2026-11-19 应用户要求，三个 change 已归档到 `openspec/changes/archive/`，其 spec delta 已合并进正式规格库 `openspec/specs/`（当时为 R1–R24）。
- 2026-12-16 应用户要求（week11 需求评审意见 + 2026-12-10 作业），新增并归档两个 change：
  `reduce-scope-week11-review`（删除完整性核查、告警、审计及相关界面与命令；R14–R18、R22、R23 删除，R2、R5、R7、R8、R13、R20、R24 改写）
  与 `add-dicom-comm-log`（DICOM 通信日志、级别开关与导出，R25–R28）。当前正式规格库为 R1–R13、R19–R21、R24–R28。
  两个 change 的代码与测试均由 Claude（AI）在 OpenSpec 流程中生成。
- 精简前的完整项目在本机 `work/submission/My-Project.bak-20261210-before-scope-cut/`，不随本次提交。
- **项目外未同步修改**：`../模块三_需求定义文档.md`、PRD、子系统图、录音仍是精简前的版本（含完整性 / 告警 / 审计），与本项目当前范围不一致；是否修改由用户决定。
- 2026-11 的模块三 ZIP 由 Codex 独立核验后打包；2026-12-10 作业的 ZIP 由 Claude 按作业要求打包（含 `通信日志/` 与本项目）。
- 学员号、姓名、组员、个人贡献没有填写，需要用户本人补全（见 `templates/`）。
