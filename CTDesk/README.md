# CTDesk 2.0　CT 医学图像显示工作站

适用 Windows 10/11 x64 的课程演示版。启动后显示随附的几何体模。随附影像使用合成数据，禁止用于临床诊断。

## 三分钟演示

1. 解压完整版，打开 Windows 文件夹，双击 CTDesk.exe。保留旁边的 _internal 文件夹。首次启动直接显示示例检查，状态应为 13 / 13 实例、18 帧、两个分组。
2. 点击“教学 PACS”。系统在本机回环地址启动教学服务并查询。选中检查，点“查看 CT 序列”，再点“调阅整个检查”。打开“会话与验签明细”，核对 C-MOVE 终态、SOP UID、当前路径与缺失数。可另选增强序列单独调阅，预期 1 个实例、6 帧。
3. 点击“示例光盘”，展开患者、检查、序列和实例，选检查后打开。也可以从“打开 DICOMDIR”选取源码目录 demo/DICOMDIR。核对相同的 UID 及帧数，路径改为光盘引用文件。外院光盘应选择盘根 DICOMDIR，不能只复制索引。
4. 第一个分组从第 1 层滚到第 12 层后再返回。用“点值”点击中心附近 X=256、Y=256，读数 40 HU。拖出长度和 ROI，再切到下一层并返回，验证图形恢复。窗预设与拖动调窗只改变显示。第二个分组首层为原始第 6 帧，中心 45 HU。
5. 检查普通序列的第 3 至 6 层，依次观察右下像素不符、检查字段不符、无签名和未知密钥。接收完整的检查仍可能存在验签失败。
6. 截图写入新的 PNG，只含视口及可见叠加，不包含侧栏。换检查或退出清空会话标注，未实现报告、GSPS 或 SR 写回。

## 升级功能演示

- 点击“压缩与验签样本”。三组分别使用 JPEG-LS 无损、JPEG 2000 无损与 RLE。依次打开每组的第 1、2、3 层，应显示通过、左上像素不符、定量或其他元数据字段不符。这里故意放入异常帧。
- 点击“通信日志与导出”，可查看本次运行的事件，选择一个新文件名保存 ZIP。正常退出时临时日志和入站缓存一并清理。事件文件不包含患者姓名、患者 ID、原 UID、路径、IP、AE 或像素。截屏和会话明细不适用该规则。
- 在 ROI 按钮旁选择椭圆、矩形或圆形。椭圆和矩形以拖动起止点为对角，圆形以按下处为圆心，根据行列间距计算半径。结果为有效像素数、均值和总体标准差。对于可能有损的图像，点值、ROI 和 MPR 被禁用。
- 点击“播放”并选择 3、6、10、15 fps 中的目标速度。点击“曲线”可改变暗部、中间调和亮部。点击“复位”清除曲线，恢复窗和视图。
- 在普通检查选中第一个序列，点击“三平面”。可在重建图上单击定位，从“定位到源层”返回二维阅片。只支持完整、轴对齐、等距的 HU 序列。合成检查仅覆盖 12 层，冠状和矢状位按物理比例呈窄带。
- 工作站默认使用 CT4/v1 的主示例。兼容校验器按私有创建者识别另两种课程协议。CTWS 当前限单帧。多重签名声明、无签名和陌生密钥均不能确认真实性。此版本不再信任 C 组原包中暴露的私钥所对应的公钥。原压缩包仍含旧私钥，请停止转发，并在其他使用方撤销该信任。

## 控制

- 鼠标滚轮切层，Ctrl + 滚轮缩放，层号框可直接输入。浏览模式上下拖动可快速翻页。
- 调窗模式左右拖动改窗宽，上下拖动改窗位。复位恢复初始窗和视图。
- 长度、箭头和 ROI 使用拖动。点值和文字使用单击。撤销只影响当前源帧。
- 本机预置信任配置为 trusted.json 和 profiles.json。不要从光盘自动导入密钥。改动公钥配置后重启并重新打开检查。

## 接入隔离测试 PACS

默认远端为 ORTHANC，地址 127.0.0.1，端口 4242。本机 CTDESK 监听 127.0.0.1 的 11112 端口。跨机器时在工作站填写本机可被访问的网卡 IP，并请 PACS 管理员把 CTDESK 映射到这一地址和端口。回传 AE 与查询 AE 不同时填写“回传 AE”。实机设置只在本次运行中保留。未配置 TLS 或登录审计，请勿连接生产网络。

Orthanc 的示例配置片段如下。只在专用测试环境合并，避免覆盖既有配置。

```json
{
  "DicomAet": "ORTHANC",
  "DicomPort": 4242,
  "DicomModalities": {
    "viewer": ["CTDESK", "127.0.0.1", 11112]
  }
}
```

空结果先核对查询条件和服务端键支持。找不到目标 AE 时核对 MOVE Destination 的映射、反向路由和防火墙。部分完成时看缺失 UID 与不支持的传输语法。重新调阅会创建独立批次。正常退出清理本次 PACS 临时目录。程序异常终止后可能残留临时文件。

## 从源码运行

使用 Windows x64 Python 3.12。在源码目录打开 PowerShell，执行以下命令。免安装版本已包含这些运行依赖。升级版的打包配置为 CTDesk.spec。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

## 复测与打包

```powershell
.\.venv\Scripts\python.exe tests/test_ct.py
.\.venv\Scripts\python.exe tests/test_upgrade.py
.\.venv\Scripts\python.exe tests/ui_upgrade.py
.\.venv\Scripts\python.exe tests/partial_test.py
.\.venv\Scripts\python.exe tests/ui_test.py
.\.venv\Scripts\python.exe tests/benchmark.py
.\.venv\Scripts\python.exe tests/orthanc_test.py "D:\test\Orthanc.exe"
.\.venv\Scripts\python.exe tests/orthanc_test.py "D:\test\Orthanc.exe" --compressed --log events.zip
.\.venv\Scripts\python.exe -m pip install pyinstaller==6.22.3
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm CTDesk.spec
```

独立联调脚本使用 [Orthanc 1.12.11 官方 Windows 目录](https://orthanc.uclouvain.be/downloads/windows-64/orthanc/1.12.11/index.html) 的 Orthanc.exe，请替换成实际路径。脚本创建独立临时库并仅写入随附样本，关闭 HTTP，退出时终止测试服务。测试中使用的二进制 SHA-256 为 6DA2D2853EEFD44AB6EFD0A6AE930AF862B751F9A2DE9F71CE7E5A1B604F72DE。该服务端程序未放入交付包，内置教学 PACS 无需外部安装。

需要单独生成体模时运行 `.venv\Scripts\python.exe tools/make_demo.py new_demo`。目录必须不存在。新公钥写在新目录，私钥仅在内存中生成。现有示例与原公钥配套，复测默认样本时不要替换。打包只导入 app.py 使用的模块和示例，无签名私钥。

重新生成兼容样本时，请运行 `.venv\Scripts\python.exe tools/make_compat.py new_interop`。生成器只在内存中使用一次性私钥。要验证新样本，请在自己的源码副本中保持 interop 目录与对应的根目录 profiles.json 成对更新。发布包中不附任何签名私钥。

## 文件导航

- docs/design.md 为设计说明，配套两张 SVG 与 UI 截图。
- docs/tasks.md 为分次实施与验收清单，docs/evidence 保存测试原始输出。
- ct.py 为公共会话与量化，media.py 为光盘，pacs.py 为网络，integrity.py 为课程验签。
- app.py、canvas.py、sources.py、style.qss 为桌面界面，demo_server.py 为隔离教学服务。
- demo 和 interop 为两套可直接打开的合成文件集。tools 与 tests 独立于正文阅片程序。

- profiles/hub 与 profiles/ctws 是由两份课程源码适配的验签模块。mpr.py 与 tonecurve.py 来自 CTHub。audit.py 提供日志记录及导出，extras.py 包含相应 Qt 视图。

完整交付包中的 Windows 目录包含 Qt for Python、Qt 及依赖库。使用动态链接，相关许可见 Windows/licenses。对应 Qt 6.9.3 及 Qt for Python 6.9.3 源码可从 [Qt 源码归档](https://download.qt.io/archive/qt/6.9/6.9.3/) 与 [PySide 源码仓库](https://code.qt.io/cgit/pyside/pyside-setup.git/) 获取。
