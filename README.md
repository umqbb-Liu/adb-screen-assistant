# ADB 投屏调试助手

![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)
![Platform](https://img.shields.io/badge/Windows-10%2F11-0078D4.svg)
![Python](https://img.shields.io/badge/Python-3.9-3776AB.svg)
![adb](https://img.shields.io/badge/adb-37.0.3-3DDC84.svg)
![scrcpy](https://img.shields.io/badge/scrcpy-5.1-3DDC84.svg)

面向**安卓主板 / 工控设备 / 嵌入式调试**场景的 Windows 图形化 ADB 工具箱。
把设备连接、投屏、Shell、文件管理、应用管理、相机取图、串口调试、多指令循环等现场高频操作整合到一个紧凑界面，**单文件 exe、内置 adb 与 scrcpy、客户免安装**。

> 本项目为中性调试工具，仅用于你拥有或已获得合法授权的设备。

---

## 一、它解决了什么痛点

在安卓主板、工控屏、开发板的现场调试中，常见的麻烦是：

- **命令行门槛高**：`adb connect`、`adb push/pull`、`pm uninstall`、`am start` 等命令参数多、记不住，现场效率低。
- **连接方式杂**：USB、有线网络 ADB、无线调试配对码（WLAN 配对）切换繁琐，新手容易卡在“设备 offline / 未授权”。
- **工具分散、客户环境缺依赖**：投屏要用 scrcpy、传文件要用文件管理器、卸载应用要敲命令、看日志要另开工具；客户电脑还得单独安装 adb、scrcpy 并配置路径。
- **应用管理不直观**：`pm list packages` 只显示英文包名，不知道哪个是相机、哪个是设置；预装应用想卸载却没有入口；批量卸载时界面还会卡死、按钮变灰。
- **相机取证难**：远程拍照、录像后找不到存储目录，无法批量勾选拉回电脑。
- **串口调试低效**：只能单条发送，缺少预设指令、多条轮流循环、每条独立周期等能力。
- **日志与隐私**：默认不产生日志文件，需要排查时再一键开启、导出，避免在客户电脑留下多余文件。

本工具把这些操作收敛到同一个窗口，并针对“现场、批量、可交付”做了紧凑布局、后台执行与成功/失败提示。

---

## 二、功能特性

### 设备连接
- 一键启动 ADB 服务并连接，自动刷新设备列表。
- 支持 **USB**、**网络 ADB（IP + 端口）**、**断开连接**。
- 支持 **无线调试配对码**：输入配对 IP、端口与 6 位配对码完成配对，再连接调试端口。
- 首次 USB 连接自动提示在设备端允许调试。

### 投屏与控制（scrcpy）
- 基于 scrcpy 的低延迟投屏，支持鼠标键盘反向控制。
- 保持唤醒、投屏时熄屏、全屏、窗口置顶、分辨率上限、码率、自定义参数、独立窗口等选项。
- 投屏进程状态检测，异常退出时给出排查提示。

### 交互式 Shell
- 可输入命令的 ADB Shell 终端，支持命令历史、`Ctrl+C` 中断。
- 常用快捷操作：设备信息、熄屏、截图、安装 APK 等。

### 文件管理
- 浏览安卓设备目录，支持进入子目录、返回、新建文件夹、重命名、删除、文本文件编辑保存。
- 多选文件/文件夹进行**推送（电脑 → 设备）**与**拉取（设备 → 电脑）**。
- 支持设备内复制、移动，可自行选择目标目录；正确处理 `/sdcard` 符号链接与带尾斜杠目录。

### 应用管理
- 列出已安装应用与系统预装应用，显示包名、版本、安装路径。
- 通过 `aapt` 等方式解析并缓存**中文应用名称**（如相机、设置、文件管理器），支持手动刷新。
- 支持安装 APK、卸载、**强制卸载预装应用**、查看安装目录。
- 批量操作在后台线程执行，完成后恢复按钮状态，避免界面卡死、按钮长期置灰。

### 相机与媒体
- 远程打开相机，支持拍照、录像、前后摄像头切换。
- 操作后台执行并给出成功/失败提示，减少“点了没反应”的疑惑。
- 自动扫描照片/视频，支持勾选后批量拉取到电脑。
- **网络摄像头抓取**（调试工具箱 → 相机控制）：电脑侧直接拉取网络摄像头画面，无需连接安卓设备。
  - 支持 **RTSP**（TCP/UDP，安防摄像头主流）与 **HTTP 视频流**（MJPEG / HLS / HTTP-FLV）。
  - 实时预览、一键抓拍 JPG、开始/停止录像（MP4），地址历史与保存目录本地记忆。
  - 内置常见品牌取流模板（海康/大华/雄迈/宇视等），并支持 **ONVIF** 局域网发现、账号认证与自动获取 RTSP 地址。
  - **一键扫描局域网摄像头**：自动枚举本机网段，并发探测 RTSP(554/8554)、海康(8000)、大华(37777)、雄迈(34567) 等端口并叠加 ONVIF 多播发现，按品牌/类型列出设备；双击即可 ONVIF 取流或按品牌模板填入 RTSP，无需手动查 IP 和路径。扫描为只读探测，不需要摄像头密码。
  - 画面可 90° 旋转、放大/缩小/适应窗口；抓拍保存旋转后的高清图，录像按开始时的画面方向写入。
  - 连接后自动探测 ONVIF 能力：支持云台的设备可在“云台方向/变焦”面板按住方向键连续转动、松开停止；支持成像服务的可切换红外夜视（自动/白天/夜视）与抗闪烁频率。
  - 移动侦测、自动追踪、TF 卡回放因厂商私有协议差异较大，软件会先做 ONVIF 能力探测并给出明确结果；标准 ONVIF 未开放的功能需按具体品牌协议适配。
  - 摄像头地址（含账号密码）仅保存在本机 `config.json`，不会上传。

### 串口调试
- 独立串口调试窗口：接收区 / 发送区、文本与 HEX 模式、时间戳、清空、保存。
- 支持**单条发送**与**多条预设指令**：可保存常用指令、勾选若干条轮流发送。
- 每条指令可单独设置发送周期，支持循环启停。

### 日志、设置与开源合规
- **默认不写日志文件**；需要时在“运行设置”中开启，可一键导出当前运行日志、打开日志目录。
- 内置 adb / scrcpy 状态一目了然，无需手动指定路径。
- “帮助 → 关于 → 开源许可”内置完整第三方组件声明与官方链接。

### 其他
- WiFi 详情 / 密码读取、U 盘检测与挂载辅助等现场常用功能。
- 界面采用紧凑布局与自定义立体按钮，适配高 DPI 缩放。

---

## 三、界面截图

**主界面：设备连接、投屏参数、常用调试操作与交互式 Shell**

![主界面](docs/screenshots/01-main.png)

**关于窗口：版本信息与开源许可入口**

![关于](docs/screenshots/02-about.png)

**调试工具箱：外设 / 存储 / 文件、网络、相机控制**

![调试工具箱](docs/screenshots/03-toolbox.png)

> 文件管理、应用管理、串口多指令、无线配对、开源许可等界面截图将陆续补充到 `docs/screenshots/`。

📝 图文介绍（掘金）：<https://juejin.cn/post/7719405653011431458>

💬 社区讨论（V2EX · 分享创造）：<https://www.v2ex.com/t/1265037>

---

## 四、快速开始（普通用户）

1. 到 [Releases](https://github.com/umqbb-Liu/adb-screen-assistant/releases) 下载 `ADB投屏调试助手.exe`（单文件，约 55 MB，64 位 Windows 10/11）。
2. 双击运行；首次通过 USB 连接时，在安卓设备弹窗中勾选“允许 USB 调试”。
3. 无需安装 Python、adb 或 scrcpy，全部依赖已内置。

运行后会在 exe 同目录按需生成：

| 路径 | 说明 |
| --- | --- |
| `config.json` | 保存设置、串口预设、应用中文名缓存等（首次修改时生成） |
| `截图/` | 默认截图保存目录 |
| `logs/` | 仅在“运行设置”中开启日志后生成 |

> 若电脑完全识别不到 USB 设备，请安装该安卓主板厂商提供的 USB 驱动；网络 ADB / 无线配对不需要 USB 驱动。

---

## 五、从源码运行（开发者）

### 环境要求

- Windows 10/11 x64
- Python 3.9（需包含 tkinter；建议使用官方安装包）
- 内置依赖：adb 37.0.3、scrcpy 5.1（Windows x64）

### 1. 获取依赖

在项目根目录执行：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\获取依赖.ps1
```

脚本会把 adb 与 scrcpy 下载到 `tools\platform-tools` 和 `tools\scrcpy`（已存在则跳过）。
也可以手动下载官方包并放到对应目录：

- adb：<https://developer.android.com/tools/releases/platform-tools>
- scrcpy：<https://github.com/Genymobile/scrcpy/releases>

### 2. 运行

```powershell
python ADB投屏调试助手.py
```

或双击 `启动ADB投屏调试助手.bat`。

### 3. 配置（可选）

复制 `config.example.json` 为 `config.json` 后按需修改；不复制则使用内置默认值。

---

## 六、打包为单文件 exe

```powershell
python -m PyInstaller --noconfirm --onefile --windowed `
  --name "ADB投屏调试助手" `
  --icon "assets\财神.ico" `
  --distpath .\dist --workpath .\build --specpath .\build `
  --add-data "assets;assets" `
  --add-data "tools;tools" `
  "ADB投屏调试助手.py"
```

产物位于 `dist\ADB投屏调试助手.exe`。打包前请确认 `tools\` 已通过脚本下载完整。

---

## 七、目录结构

```
ADB投屏调试助手.py        主程序（tkinter GUI）
启动ADB投屏调试助手.bat    源码运行启动器
assets/                   图标等界面资源
tools/                    内置 adb / scrcpy（二进制不入库，由脚本下载）
  └─ 开源组件许可说明.txt   第三方组件许可汇总（随源码分发）
scripts/
  └─ 获取依赖.ps1          一键下载 adb / scrcpy
config.example.json       配置模板（真实 config.json 不入库）
```

---

## 八、配置项说明

| 字段 | 说明 | 默认值 |
| --- | --- | --- |
| `adb_path` / `scrcpy_path` | 手动指定可执行文件路径；留空则优先使用内置版本 | 空 |
| `enable_log_file` | 是否把运行日志写入文件（默认关闭，需要时再开） | `false` |
| `stay_awake` | 投屏时保持设备唤醒 | `true` |
| `turn_screen_off` | 投屏时关闭设备物理屏幕 | `false` |
| `fullscreen` | 投屏窗口全屏 | `false` |
| `always_on_top` | 投屏窗口置顶 | `false` |
| `max_size` | 投屏分辨率上限（原始 / 常见档位） | `原始` |
| `bitrate` | 视频码率（Mbps） | `8` |
| `window_title` | 投屏窗口标题 | `ADB投屏` |
| `extra_args` | 追加给 scrcpy 的自定义参数 | 空 |
| `auto_refresh` | 自动刷新设备列表 | `true` |
| `screenshot_dir` | 截图保存目录，留空使用 exe 同目录 `截图/` | 空 |

运行过程中还会自动保存串口多指令预设、应用中文名称缓存等数据，均位于本地 `config.json`。

---

## 九、开源许可与第三方组件

- 本项目主体采用 **GNU General Public License v3.0（GPL-3.0）**，详见 [LICENSE](LICENSE)。
- 内置的 **adb（Android Platform-Tools，Google LLC）** 与 **scrcpy（Genymobile / Romain Vimont）** 均为 **Apache License 2.0**，其运行所依赖的 FFmpeg、SDL3、libusb 等组件同样遵循各自开源许可。
- 第三方组件的版本、版权、许可链接与随附声明见 [`tools/开源组件许可说明.txt`](tools/开源组件许可说明.txt)。
- GPL-3.0 与 Apache-2.0 兼容：本项目整体按 GPL-3.0 分发，其中第三方组件仍适用其原有许可；分发本软件时请保留 LICENSE 与第三方许可声明。

---

## 十、免责声明

本软件仅用于对**你拥有所有权或已获得明确授权**的安卓设备进行调试、测试与运维。
不得用于未经授权的访问、破解、绕过权限控制或其他违法行为。因不当使用造成的任何后果由使用者自行承担。

---

## 十一、隐私说明

本软件完全在本地运行，不收集、不上传设备信息、文件、截图或运行日志。
`config.json`、截图、日志等数据均保存在程序所在目录，不会发送到任何服务器。

---

## 十二、常见问题

**Q：USB 连接后设备列表为空？**
A：确认数据线支持数据传输、设备已开启 USB 调试并在弹窗中允许本机；必要时安装主板厂商 USB 驱动，或换一个 USB 口 / 数据线。

**Q：网络 ADB 怎么连？**
A：设备与电脑处于同一局域网，先通过 USB 执行 `adb tcpip 5555`（或在设备设置中开启网络 ADB），再在软件中输入设备 IP 与端口连接。IP 可能因 DHCP 变化。

**Q：无线调试的“配对码”怎么用？**
A：在设备“无线调试”页面选择“使用配对码配对设备”，把显示的配对 IP、端口和 6 位配对码填入软件完成配对；配对成功后再用主页面的连接端口连接。

**Q：投屏卡顿、延迟高？**
A：优先使用 USB 连接；网络环境差时降低分辨率上限与码率，关闭占用带宽的下载/视频任务。

**Q：杀毒软件提示风险？**
A：PyInstaller 打包的单文件程序可能被个别杀软误报，可将程序加入信任名单；本项目源码完全公开，可自行审计与构建。

**Q：如何反馈问题？**
A：在“运行设置”中开启日志，复现问题后使用“导出当前日志”，连同设备型号、安卓版本、操作步骤一起提交 Issue。

---

## 十三、参与贡献

欢迎提交 Issue 与 Pull Request。提交代码前请注意：

- 不要把真实设备 IP、序列号、包名、个人路径、公司或联系方式写入源码、配置示例或文档。
- `config.json`、`logs/`、`截图/`、`tools/` 二进制与打包产物均不入库。
- 保持界面紧凑、操作有明确反馈；新增功能请同步更新本 README。

---

## 致谢

感谢 [Android Platform-Tools](https://developer.android.com/tools/releases/platform-tools)、[scrcpy](https://github.com/Genymobile/scrcpy)、[FFmpeg](https://ffmpeg.org/)、[SDL](https://www.libsdl.org/)、Python 与 Tkinter 等开源项目。
