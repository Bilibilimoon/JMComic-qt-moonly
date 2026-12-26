# 禁漫天堂

[![GitHub](https://img.shields.io/github/license/tonquer/JMComic-qt)](https://raw.githubusercontent.com/tonquer/picacg-windows/master/LICENSE.txt)
![Relese](https://img.shields.io/badge/Python-3.11%2B-brightgreen)
[![Relese](https://img.shields.io/github/v/release/tonquer/JMComic-qt)](https://github.com/tonquer/JMComic-qt/releases)
[![Relese](https://img.shields.io/github/downloads/tonquer/JMComic-qt/total.svg)](https://github.com/tonquer/JMComic-qt/releases)

- 禁漫天堂PC客户端（支持window、Linux和macOS），界面使用QT
- 该项目仅供技术研究使用，请勿用于其他用途
- 如果觉得本项目对你有所帮助，请点个star关注，感谢支持
- 如有使用中遇到问题，欢迎提ISSUE
- 本仓库是 `Bilibilimoon/JMComic-qt-moonly` 个性化 fork（默认分支 `moonly`，含 R1–R14 个性化改动）；开发/构建/验证见 [docs/moonly/DEVELOPMENT.md](docs/moonly/DEVELOPMENT.md)。

## 功能
- 已实现禁漫天堂大部分功能
- 支持看图和下载

## 如何使用
  ### Windows（本 fork：JMComic-qt-moonly）
  - 本 fork 的 Windows 安装包（v1.3.15 完整超分版，含 R1–R14 + 下载页表头列宽自适应 + 下载页 EPUB 批量导出/进度/暂停 + 登录线路自动回退/启动探测 + 下载页筛选/重试失败项/紧凑模式 + 英文/繁中补齐 + 主界面浏览器式访问历史/顶栏路径 + 全局超时自动切换分流）：`dist\installer\JMComic-qt-moonly-Setup-1.3.15.exe`（192,715,867 B / 183.79 MB，SHA256 `A4419680DEC3D6CD421C46BFEBA891A26833239B5FAEB42C48E54AB6A6B1DDA7`，构建 109.0s / exit 0，full smoke PASS 9.5s（临时 LOCALAPPDATA，真实数据未动），verify-r14 PASS（v2，72/72 独立探针；LOW-01 已修复关闭），AppVersion 1.3.15）。**尚未实装/未做真实 GUI 手测（待用户安装）**；上一版 `dist\installer\JMComic-qt-moonly-Setup-1.3.14.exe`（192,714,121 B / 183.79 MB，SHA256 `D7656558C141BB1A7D7FFD5812E8D5D2E1F86276A0E0151CCC96A4E4CDB4DE45`，verify-r13 PASS）及更早 1.3.13（192,702,308 B / 183.78 MB，SHA256 `993F21D098BC4775BF049D59FB648722F84B25E5DE6E7FA63464AFA671951372`）/1.3.12/1.3.11/1.3.10/1.3.9/1.3.8 仍保留在同目录。**安装包是本地构建产物，不入库**；构建方法、升级行为、数据目录与验证记录见 [开发文档 §4.5–§4.16](docs/moonly/DEVELOPMENT.md)。
  - 双击安装：安装向导里可手动选择安装目录（默认 `%LOCALAPPDATA%\Programs\JMComic-qt-moonly`）；装完可从开始菜单/桌面快捷方式或安装目录 exe 启动；首次启动按提示选下载目录（原有行为，选完 MCP 才自动启动）。
  - 关闭主窗口（X / Alt+F4）时默认会弹出“关闭确认”：默认选中“最小化到系统托盘”，也可选“退出”或勾选“不再询问（可在设置中重新开启）”；点取消/Esc 留在主界面。选最小化后主窗口隐藏、托盘图标保留，单击/双击托盘或菜单“显示主界面”恢复；托盘菜单“退出”直接退出。设置页“关闭窗口时先询问”可开关（不询问时按既有“关闭后退出 / 关闭后最小化到托盘”执行）；阅读器页点关闭仍只关阅读器。
  - 更新：直接运行新版 Setup，会自动沿用上次安装目录；数据在 `%LOCALAPPDATA%\JMComic-qt-moonly`，升级/卸载不删除。当前未做代码签名，首启 SmartScreen 提示选“更多信息→仍要运行”。
  - v1.3.10 起**彻底禁用检查更新**：启动不再请求版本接口，帮助页的“检测更新 / 前往更新 / 接受 Beta 更新”入口已移除（仅保留接口配置 `config.txt` 拉取）；旧配置里的 `IsUpdate`/`IsPreUpdate` 键会被忽略。
  - 本包是**完整超分版**：随包 `sr_vulkan 2.2.1` 与 waifu2x / realcugan / realesrgan 三族模型（41 个）。`sr.init`/`sr.add` 三族与 frozen 构建、full smoke 已实测（本机 RTX 5080）；完整 GUI 点“开始转换”与阅读器 `_超分.epub` 待安装后手测（需 Vulkan 显卡）。1.3.10 / 1.3.11 / 1.3.12 / 1.3.13 / 1.3.14 与无超分的 nosr 1.3.9 旧包仍留在 `dist\installer\` 可按需回退。
  - R1 自动重试、R2 JM 号命名、R3 原图 EPUB、R4 MCP、R6 关闭到托盘、R7 禁更新、R8 nosr 降级守卫都在；1.3.11 另含下载页表头列宽自适应（不改字体，按 QFontMetrics + header.sectionSizeFromContents 计算所需列宽；§4.12）。**1.3.12（R11）**：下载页顶部新增「全部导出 EPUB」「暂停导出 EPUB」两个按钮；下载表 11→15 列，新增 EPUB 进度 / EPUB 章节 / EPUB 耗时 / EPUB 状态 4 列并支持表头数值排序（状态优先级：导出中→导出失败→部分失败→未导出→部分完成→已完成→—）；「全部导出 EPUB」按表行顺序只补缺、不覆盖已有 EPUB（已有跳过），右键「导出 EPUB（每章）」保留且仍强制覆盖；「暂停导出 EPUB」取消所有已排队 EPUB 任务、正在写的章在下一页检查点停下（不写半成品、旧 EPUB 保留），暂停期间不自动导出，再次点「全部导出 EPUB」或右键导出即恢复；并修复批量覆盖已有 EPUB 时统计读取与写入的竞态（`src/tools/epub_export.py` 模块级 `RLock`，新增 `tests/test_epub_io_lock.py` 3 测）；离线全套 425 用例 OK（359 既有 + R11 63 + 竞态回归 3）；1.3.12 安装包已构建（192,691,183 B，SHA256 `82EC38D9AF4E113D6729A067161F77A06F2D4D3263180D0CC690CCAAFE9C88BE`）且 full smoke PASS、verify-r11 独立验证 PASS（修复后），待用户安装手测；详见 §4.13。**1.3.13（R12）**：登录失败自动回退 + 启动探测——登录→分流页新增「登录失败时自动切换线路」「启动时检测登录线路」两开关（默认开、即时生效；`ProxySetting/LoginRouteAutoFallback`、`ProxySetting/LoginRouteHealthCheck`）；登录仅在线路类失败（超时/网络/DNS/TLS/代理/解析错误、HTTP 403/408/425/429/5xx）时按内置 `Url2List` 当前线路优先、其余按 1..4 升序自动重试（5 CDN/6 US 反代保留当前项再列 1..4，不按 URL 去重），密码错/业务错与 401 不重试；全程只显示一次 Loading、只对最终结果弹错，回退成功自动保存线路并提示「已自动切换至分流N」；启动时（仅分流 1–4）并发 GET 各线路 `/login`（不带账号/凭据、3s 超时），当前线路不可达则切到第一条可达线路（全不可达不改；选 5/6/7 不探测；登录开始即作废未完成探测）；下载页新增第 4 项筛选「只看未完成/失败」（`totalItems>0` 且未导出/导出中/部分完成/部分失败/导出失败；与搜索叠加，状态刷新只更新该行）、「重试失败项」按钮（仅重试本次运行失败且仍可导出的项，`overwrite=True` 手动 job、跳过 active、暂停中先恢复；成功才清失败标记）、「紧凑模式」复选（隐藏时间/下载章节/下载速度/转换章节/转换耗时/EPUB 耗时 6 列、行高 34→28，并使 1020 宽暗青主题无横向滚动条：紧凑期间标题列设计宽暂 220→140，退出恢复原列宽；`DownloadSetting/DownloadCompactMode` 默认关并记住）；补齐英文/繁中：`build_translate.py` 把 `download_view.py`/`login_new_widget.py`/`login_new_view.py` 加入 lupdate，`str_{en,hk}.ts` 289 条 + `ui_{en,hk}.ts` 761 条 = 1050 条/语言全部完成（`unfinished`=0；补齐/锁定 42 条历史缺口 + 13 条 R12 新增文案）并重生成 `tr_{en,hk}.qm`；离线全套 510 用例 OK（425 既有 + 85 新测：登录 57 + 下载 21 + 翻译 7）；verify-r12 最终工作树 510 用例 99.016s OK + 8 独立探针 1469 pass / 0 fail，结论 **PASS**（blocker/high/medium=0；low 2 项：L1 `AddEpubTask` 异常返回 0 且非 active 时「重试失败项」误报无失败项、L2 `LoginBack` 旧响应防护依赖 `TaskHttp` generation 校验；均非正常可达路径/结构性观察，详见 §4.14）；1.3.13 安装包已构建（144.5s / exit 0，192,702,308 B / 183.78 MB，SHA256 `993F21D098BC4775BF049D59FB648722F84B25E5DE6E7FA63464AFA671951372`，AppVersion 1.3.13）且 full smoke PASS 9.8s（临时 LOCALAPPDATA，真实数据未动）；**已推送到 `origin/moonly`（代码提交 `3a9542b0` 31 文件 +5605/−1575，含本 README；文档回填提交 `9092536`；本推送状态回填提交见 `git log`）；待用户安装手测**；详见 §4.14。**1.3.14（R13）**：主界面改为浏览器式访问历史——每次打开按真实顺序新增一条（同一页面可重复；同 widget 异参 push 新层）；后退/前进按访问顺序，后退后再打开新页丢弃 Forward；顶栏按 entry.id 显示真实路径（>6 条时折叠为 根 › … › 最近 4 项，标题过长 elide + tooltip，省略号菜单列出全部历史项可跳），点旧面包屑/菜单项 = 多步后退且保留 Forward，点当前项 no-op；18 个侧栏按钮统一为 root 新起点（清空历史）；登出以当前页为新起点；搜索 root 首次输入关键词直接替换这一格并截断旧 Forward（root 吸收），之后换词才按顺序新增；同参数再次打开 force 重放不新增、同 widget 异参 push、状态未变的页面 skip 不重调 SwitchCurrent；历史仅本次运行（上限 50 条、32MB 权重），阅读器不纳入；页面恢复：SearchView windowTitle/searchTab 快照、OpenSearch 的 JM 号入口直接 OpenBookInfo（不再在 SwitchCurrent 内重定向）、OpenMainJmID 走 OpenBookInfo/OpenBookInfo2 分流、SubComment 头部（cid/6 文本/pixmap）快照、download someDown 点击不再传 bool；动画显式方向 + onFinished 回调与业务解耦（旧无回调调用兼容）；修复 verify 三轮发现的：动画中登出补偿、顶栏 QMenu 当前项勾选、root 吸收截断 Forward、动画中登出被抢占的 mapping guard；新增 91 测试（`test_navigation_history.py` 74 + `test_history_page_restore.py` 17）→ 总 601 / 25 文件；verify-r13 PASS（M1/L1/O1/L2 全关闭，无 blocker/high/medium/low；5 探针 971/0）；1.3.14 安装包已构建（118.4s / exit 0，192,714,121 B / 183.79 MB，SHA256 `D7656558C141BB1A7D7FFD5812E8D5D2E1F86276A0E0151CCC96A4E4CDB4DE45`，AppVersion 1.3.14）+ full smoke PASS 9.7s（临时 LOCALAPPDATA，真实数据未动）；**R13 已提交并推送到 `origin/moonly`：代码 `ba9a68f`（17 文件 +3253/−101）+ 文档回填 `76ebb52`**；待用户安装手测；详见 §4.15。**1.3.15（R14）**：全局超时自动切换分流——只读页面请求与图片/下载图片请求（API 与图片两条线各自独立切换、独立保存 Setting、各自提示）在超时或连接/DNS/TLS/重置/代理等线路类失败，或 HTTP 408/425/429/5xx 时，自动先试当前分流、再依次尝试分流 1–4（当前选 5/6 时先试当前；候选按最终 URL 去重，每个候选本次请求只试一次）；成功后立即保存实际成功的线路、同步分流单选与顶栏，并提示一次（页面/API：「已自动切换至分流N」，图片：「图片分流已自动切换至分流N」）；401/403/404、其它 4xx 与 HTTP 200 业务错误不切换，写操作绝不重放；全部失败保留第一次失败（原始线路）的错误；失败线路短时冷却 20 秒（任意成功、手动点选分流、切换总开关即清空），避免后续请求重复等完整超时；总开关「全局超时自动切换分流」位于 登录→分流 页底部（`ProxySetting/GlobalRouteAutoFallback`，默认开、即时生效；关闭后新请求不进入自动切换，回退链中的请求下一次失败即停，已保存线路不回滚）；登录/注册/验证/DoH/测速/R12 登录回退不受影响、不纳入本机制；手动点选分流与后台自动保存并发时不会互相覆盖（共用提交锁 + UI 忽略过时成功信号）；新增 113 测试（core 56 + API 15 + 图片 21 + UI 20 + 翻译 1）→ 全套 714 / 29 文件；verify-r14 独立验证 PASS（v2，无 blocker/high/medium，无未关闭缺陷；72/72 独立探针；首轮发现的 LOW-01 并发竞态已修复关闭；全量 714 tests / 117.723s OK，lead 118.511s OK）；1.3.15 安装包已构建（109.0s / exit 0，192,715,867 B / 183.79 MB，SHA256 `A4419680DEC3D6CD421C46BFEBA891A26833239B5FAEB42C48E54AB6A6B1DDA7`，AppVersion 1.3.15）+ full smoke PASS 9.5s（临时 LOCALAPPDATA，真实数据未动）；待用户安装手测；详见 §4.16。旧版 1.3.0 的 365 条完整下载已迁入本机新版库（download 366 行，含原 1500742；详见 §4.10）；DSH MCP skill 位于 `integrations/dsh/jmcomic-mcp/skills/`（§4.11）。源码运行/构建见 [开发文档](docs/moonly/DEVELOPMENT.md) §2、§4.5–§4.16。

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
