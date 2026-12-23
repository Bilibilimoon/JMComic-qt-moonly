# 禁漫天堂

[![GitHub](https://img.shields.io/github/license/tonquer/JMComic-qt)](https://raw.githubusercontent.com/tonquer/picacg-windows/master/LICENSE.txt)
![Relese](https://img.shields.io/badge/Python-3.11%2B-brightgreen)
[![Relese](https://img.shields.io/github/v/release/tonquer/JMComic-qt)](https://github.com/tonquer/JMComic-qt/releases)
[![Relese](https://img.shields.io/github/downloads/tonquer/JMComic-qt/total.svg)](https://github.com/tonquer/JMComic-qt/releases)

- 禁漫天堂PC客户端（支持window、Linux和macOS），界面使用QT
- 该项目仅供技术研究使用，请勿用于其他用途
- 如果觉得本项目对你有所帮助，请点个star关注，感谢支持
- 如有使用中遇到问题，欢迎提ISSUE
- 本仓库是 `Bilibilimoon/JMComic-qt-moonly` 个性化 fork（默认分支 `moonly`，含 R1–R11 个性化改动）；开发/构建/验证见 [docs/moonly/DEVELOPMENT.md](docs/moonly/DEVELOPMENT.md)。

## 功能
- 已实现禁漫天堂大部分功能
- 支持看图和下载

## 如何使用
  ### Windows（本 fork：JMComic-qt-moonly）
  - 本 fork 的 Windows 安装包（v1.3.12 完整超分版，含 R1–R11 + 下载页表头列宽自适应 + 下载页 EPUB 批量导出/进度/暂停）：`dist\installer\JMComic-qt-moonly-Setup-1.3.12.exe`（192,691,183 B / 183.76 MB，SHA256 `82EC38D9AF4E113D6729A067161F77A06F2D4D3263180D0CC690CCAAFE9C88BE`，2026-12-24 构建 111.2s，exit 0；full smoke PASS 9.3s）。**尚未实装/未做真实 GUI 手测（待用户安装）**；上一版 `dist\installer\JMComic-qt-moonly-Setup-1.3.11.exe`（192,655,240 B）仍保留在同目录。**安装包是本地构建产物，不入库**；构建方法、升级行为、数据目录与验证记录见 [开发文档 §4.5–§4.13](docs/moonly/DEVELOPMENT.md)。
  - 双击安装：安装向导里可手动选择安装目录（默认 `%LOCALAPPDATA%\Programs\JMComic-qt-moonly`）；装完可从开始菜单/桌面快捷方式或安装目录 exe 启动；首次启动按提示选下载目录（原有行为，选完 MCP 才自动启动）。
  - 关闭主窗口（X / Alt+F4）时默认会弹出“关闭确认”：默认选中“最小化到系统托盘”，也可选“退出”或勾选“不再询问（可在设置中重新开启）”；点取消/Esc 留在主界面。选最小化后主窗口隐藏、托盘图标保留，单击/双击托盘或菜单“显示主界面”恢复；托盘菜单“退出”直接退出。设置页“关闭窗口时先询问”可开关（不询问时按既有“关闭后退出 / 关闭后最小化到托盘”执行）；阅读器页点关闭仍只关阅读器。
  - 更新：直接运行新版 Setup，会自动沿用上次安装目录；数据在 `%LOCALAPPDATA%\JMComic-qt-moonly`，升级/卸载不删除。当前未做代码签名，首启 SmartScreen 提示选“更多信息→仍要运行”。
  - v1.3.10 起**彻底禁用检查更新**：启动不再请求版本接口，帮助页的“检测更新 / 前往更新 / 接受 Beta 更新”入口已移除（仅保留接口配置 `config.txt` 拉取）；旧配置里的 `IsUpdate`/`IsPreUpdate` 键会被忽略。
  - 本包是**完整超分版**：随包 `sr_vulkan 2.2.1` 与 waifu2x / realcugan / realesrgan 三族模型（41 个）。`sr.init`/`sr.add` 三族与 frozen 构建、full smoke 已实测（本机 RTX 5080）；完整 GUI 点“开始转换”与阅读器 `_超分.epub` 待安装后手测（需 Vulkan 显卡）。1.3.10 / 1.3.11 与无超分的 nosr 1.3.9 旧包仍留在 `dist\installer\` 可按需回退。
  - R1 自动重试、R2 JM 号命名、R3 原图 EPUB、R4 MCP、R6 关闭到托盘、R7 禁更新、R8 nosr 降级守卫都在；1.3.11 另含下载页表头列宽自适应（不改字体，按 QFontMetrics + header.sectionSizeFromContents 计算所需列宽；§4.12）。**1.3.12（R11）**：下载页顶部新增「全部导出 EPUB」「暂停导出 EPUB」两个按钮；下载表 11→15 列，新增 EPUB 进度 / EPUB 章节 / EPUB 耗时 / EPUB 状态 4 列并支持表头数值排序（状态优先级：导出中→导出失败→部分失败→未导出→部分完成→已完成→—）；「全部导出 EPUB」按表行顺序只补缺、不覆盖已有 EPUB（已有跳过），右键「导出 EPUB（每章）」保留且仍强制覆盖；「暂停导出 EPUB」取消所有已排队 EPUB 任务、正在写的章在下一页检查点停下（不写半成品、旧 EPUB 保留），暂停期间不自动导出，再次点「全部导出 EPUB」或右键导出即恢复；并修复批量覆盖已有 EPUB 时统计读取与写入的竞态（`src/tools/epub_export.py` 模块级 `RLock`，新增 `tests/test_epub_io_lock.py` 3 测）；离线全套 425 用例 OK（359 既有 + R11 63 + 竞态回归 3）；1.3.12 安装包已构建（192,691,183 B，SHA256 `82EC38D9AF4E113D6729A067161F77A06F2D4D3263180D0CC690CCAAFE9C88BE`）且 full smoke PASS、verify-r11 独立验证 PASS（修复后），待用户安装手测；详见 §4.13。旧版 1.3.0 的 365 条完整下载已迁入本机新版库（download 366 行，含原 1500742；详见 §4.10）；DSH MCP skill 位于 `integrations/dsh/jmcomic-mcp/skills/`（§4.11）。源码运行/构建见 [开发文档](docs/moonly/DEVELOPMENT.md) §2、§4.5–§4.13。

  ### Windows 上游原版（测试使用win10）
  1. 下载 [最新的版本](https://github.com/tonquer/JMComic-qt/releases)
  2. 解压zip
  3. 打开start.exe
  4. 后续有更新，只需要下载最新版本覆盖原目录即可
  5. 如果无法初始化Waifu2x, DLL错误, 请安装 [Vs运行库](https://download.visualstudio.microsoft.com/download/pr/366c0fb9-fe05-4b58-949a-5bc36e50e370/015EDD4E5D36E053B23A01ADB77A2B12444D3FB6ECCEFE23E3A8CD6388616A16/VC_redist.x64.exe), [Vulkan运行库](https://sdk.lunarg.com/sdk/download/1.3.239.0/windows/VulkanRT-1.3.239.0-Installer.exe)

  ### macOS (测试使用 macOS 10.15.7)
  1. 下载 [最新的版本](https://github.com/tonquer/JMComic-qt/releases)
  2. 加载dmg文件
  3. 将 JMComic 拖入访达 (Finder) 左侧侧栏的应用程序 (Applications) 文件夹中
  4. 从启动台 (Launchpad) 中找到并打开 JMComic
  5. 如果出现文件损坏提示，请在控制台运行 
  ```
  sudo xattr -r -d com.apple.quarantine /Applications/JMComic.app
  ```
  
  ### Linux (测试使用deepin 20.2)
  1. Deepin或Uos系统请下载安装qt依赖， 
  ```
  wget http://ftp.br.debian.org/debian/pool/main/x/xcb-util/libxcb-util1_0.4.0-1+b1_amd64.deb
  sudo dpkg -i ./libxcb-util1_0.4.0-1+b1_amd64.deb
  ```
  2. 下载 [最新的版本](https://github.com/tonquer/JMComic-qt/releases)
  3. 运行

## 如何编译
  ### Windows（本 fork）
  - 无超分（nosr）：`.venv\Scripts\python.exe script\build_windows_installer.py`
  - 完整超分（--full）：`build\venv-sr\Scripts\python.exe script\build_windows_installer.py --full`（专用 venv 与依赖初始化见[开发文档 §4.9](docs/moonly/DEVELOPMENT.md)）
  - 冒烟：`.venv\Scripts\python.exe script\smoke_windows_installer.py --full --exe dist\app\JMComic-qt-moonly\JMComic-qt-moonly.exe`
  ### 使用Git Actions编译
  运行script/build_qrc.py生成qrc文件
  1. 查看编译结果[Git Actions编译](https://github.com/tonquer/JMComic-qt/actions) 
 
## 界面

* 登录

* 搜索

* 漫画详情

* 下载

* 看图

## 我的其他项目
 [![Readme Card](https://github-readme-stats.vercel.app/api/pin/?username=tonquer&repo=picacg-qt)](https://github.com/tonquer/picacg-qt)  
 [![Readme Card](https://github-readme-stats.vercel.app/api/pin/?username=tonquer&repo=ehentai-qt)](https://github.com/tonquer/ehentai-qt) 
 
## 感谢以下项目
  ### 禁漫
   [![Readme Card](https://github-readme-stats.vercel.app/api/pin/?username=hect0x7&repo=JMComic-Crawler-Python)](https://github.com/hect0x7/JMComic-Crawler-Python)  
  ### 超分功能
   [![Readme Card](https://github-readme-stats.vercel.app/api/pin/?username=nihui&repo=waifu2x-ncnn-vulkan)](https://github.com/nihui/waifu2x-ncnn-vulkan)  
   [![Readme Card](https://github-readme-stats.vercel.app/api/pin/?username=xinntao&repo=Real-ESRGAN)](https://github.com/xinntao/Real-ESRGAN) 
   [![Readme Card](https://github-readme-stats.vercel.app/api/pin/?username=nihui&repo=realcugan-ncnn-vulkan)](https://github.com/nihui/realcugan-ncnn-vulkan) 
   [![Readme Card](https://github-readme-stats.vercel.app/api/pin/?username=tonquer&repo=sr-vulkan)](https://github.com/tonquer/sr-vulkan)  
