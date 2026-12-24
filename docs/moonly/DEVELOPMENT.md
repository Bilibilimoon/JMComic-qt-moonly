# JMComic-qt-moonly 开发文档

- 文档版本：v0.11（2026-12-20 初建；2026-12-21 R1–R3；2026-12-22 R4–R6 与 1.3.9；2026-12-23 R2-后续 旧下载整理；同日 R7 禁更新 / R8 nosr 守卫 + 完整超分版 / R9 旧库迁移 / R10 DSH skill / 1.3.10 回填 / 1.3.11 表头列宽自适应 / DSH 0.3.0-rc.5 MCP 凭据模板兼容修复；2026-12-24 R11 下载页 EPUB 批量导出/进度/暂停 + 1.3.12 版本/README/SKILL 回填（已提交 e2c8f89）+ DEVELOPMENT 文档回填（提交 b97a3d2）；2026-12-24 R12 登录线路自动回退/启动探测 + 下载页筛选/重试失败项/紧凑模式 + 英繁补齐 + 1.3.13 版本/README/SKILL/文档回填（verify-r12 PASS；1.3.13 已构建 + full smoke PASS；已提交 `3a9542b0`，文档回填提交 hash 见 `git log`，准备随文档回填提交推 `origin/moonly`；待用户安装手测））
- 适用仓库：JMComic-qt-moonly 工作副本（本机仓库目录；origin=`Bilibilimoon/JMComic-qt-moonly`）
- 基准提交：`cddebc3`（2026-12-14，`Merge pull request #256 ... feat/total-page-count`）；R1/R2/R3 改动前文件行号以该提交为准；R4 基于 `f5e9bd5`；R5 基于 `e5f5ff7`；R6 基于 `11c675c`；R7–R10 与 1.3.10 基于 `2e77ef6`（2026-12-23，R2-后续 文档提交）。各轮实现后行号见 §4.1–§4.13「实现」，以最终工作区为准；未动文件仍按 `cddebc3`；1.3.11 表头修复基于 `3402dc7`（2026-12-23 v0.7 文档提交），代码提交 `967470b`（2026-12-23，8 文件 +500/−28）；DSH 0.3.0-rc.5 凭据兼容修复提交 `45f098c`（2026-12-23）。**R11（1.3.12）代码提交 = `e2c8f89a1e308668873c288031893a4eaf75197a`（基于 `45f098c`，2026-12-24；19 文件 +3418/−68，含 9 个已改代码/旧测试文件（`src/tools/epub_export.py` 竞态修复）+ 4 个新测试文件（含 `tests/test_epub_io_lock.py`）+ 版本/README/SKILL）**；R11 行号以 2026-12-24 已提交 e2c8f89 工作区为准，见 §4.13。**R12（1.3.13）代码提交 = `3a9542b0ca01e7e40a9d62948588cfcae30dc457`（基于 1.3.12 文档回填提交 `b97a3d2`，2026-12-24；31 文件 +5605/−1575；含 R12 代码/测试/翻译/版本/README/SKILL，不含本 DEVELOPMENT）；最终工作树已通过 verify-r12 PASS、1.3.13 已构建 + full smoke PASS；本 DEVELOPMENT 文档回填提交 hash 见 `git log`，准备随文档回填提交一并推送到 `origin/moonly`；待用户安装手测。§4.14 行号以 2026-12-24 R12 最终工作区为准。**
- 读者：接手本 fork 的所有 agent / 开发者。先读 §1、§5、§8，再按任务跳读对应小节。

## 0. 文档定位与维护约定

- **定位**：本 fork 的唯一开发主文档，记录“为什么做、现状如何、代码在哪、怎么改、怎么验”。需求方案与决策以本文为准。
- **先读再动**：任何 agent 接手前先读完本文（至少 §0、§1、§5、§6），不要重复已否决的路线（见 §1.2）。
- **完成后必须更新**（与代码同一轮提交/同一轮工作内）：
  1. §5 需求状态表（状态、方案要点、验证结果、下一步）；
  2. §7 变更记录/开发日志（日期、改了什么、验证到哪一步、已知问题）；
  3. 若行号/结论失效，顺手改正文与 §8 接手清单。
- **证据标注规则**：
  - `path:line` / 符号名均来自对 HEAD `cddebc3` 源码的**只读静态阅读**，属于 `[源码证据]`；行号会随提交漂移，改代码后请更新引用。
  - 运行时结论必须写明是否**实际跑过**：没跑过写 `[未实跑]` / `[待验证]`；尚未写的方案写 `[设计/未实现]`。
  - 禁止把推测写成事实；不确定处写“待确认”，并在 §5 标出需要用户拍板的点。
- **状态词汇**（§5 统一）：`待确认` → `已确认-未实现` → `实现中` → `已实现-待验证` → `已完成`；取消写 `已取消` 并记原因。
- **当前验证局限（2026-12-24 R12/1.3.13 阶段二回填；R12 已实现并验证：verify-r12 PASS（最终工作树 510 tests 99.016s OK + 8 探针 1469 pass/0 fail；low 2 项见 §4.14）；1.3.13 已构建 + full smoke PASS；代码已提交 `3a9542b0`（31 文件 +5605/−1575），文档回填提交 hash 见 `git log`，准备随文档回填提交一并推 `origin/moonly`；待用户安装手测；R11/1.3.12 已构建 + full smoke + verify PASS 并已提交/推送）**：仓库 `.venv`（Python 3.11.13）已装 `requirements_nosr.txt` + `mcp==2.4.0` + PyInstaller 6.22.3；`build/venv-sr`（gitignored）另装完整超分依赖（sr-vulkan 2.2.1 + 3 个模型包 1.0.1 + PyInstaller 6.22.3 等）。离线用例 **510 个** = 425 既有（359 旧 + R11 63 + 竞态回归 3）+ R12 85（`test_login_route_fallback` 32 + `test_login_route_probe` 25 + `test_download_compact` 8 + `test_epub_retry_filter` 13 + `test_translation_sync` 7；23 个测试文件）；lead 全量 `Ran 510 tests in 102.267s` / `OK`（`build/_r12_fulltest_lead.log`）；build-r12 阶段一定向 `tests.test_mcp_tools` `Ran 73 tests in 0.479s` OK（`build/_r12_build_docs_check.log`）；**verify-r12 最终结论 PASS**（blocker/high/medium=0；low 2 项：L1 `RetryFailedEpub` 在 `AddEpubTask` 异常返回 0 且非 active 时误报无失败项、L2 `LoginBack` 旧响应防护依赖 `TaskHttp` generation 校验；报告 `build/_r12_verify/FINAL_REPORT.md` 40,682 B / SHA256 `EFF5CE...F7FE7`；最终工作树全量 `Ran 510 tests in 99.016s` OK + 8 探针 1469/0；详见 §4.14）；**1.3.13 已构建**（exit 0；脚本 144.5s / 外层 144.8s；`build/build_1313.log`；`dist\installer\JMComic-qt-moonly-Setup-1.3.13.exe` 192,702,308 B / 183.78 MB，SHA256 `993F21D098BC4775BF049D59FB648722F84B25E5DE6E7FA63464AFA671951372`，AppVersion 1.3.13）+ **full smoke PASS**（exit 0；`SMOKE OK（9.8s）` / 外层 9.9s，`build/smoke_1313_full.log`；临时 LOCALAPPDATA，真实数据未动）。R11（1.3.12）完整证据见下条与 §4.13；此前轮次见 §4.7–§4.12 与 §7。**仍未实跑/未覆盖**：真实 GUI 手测/联网登录（用户安装 1.3.13 后目视登录自动回退/启动探测、下载页筛选/重试/紧凑、英文/繁中，以及 R11 的 1.3.12 双按钮 / 4 列 / 排序 / 暂停恢复与真实 DPI/1020 横向滚动）；verify-r12 的 low L1/L2 与 O1–O8 observation 未改代码（见 §4.14 边界）；1.3.13 未实装；1.3.11 安装包实装/表头目视以用户反馈为准；GPU 仅验证 RTX 5080（无 Vulkan/CPU 回退未测）；1.3.10/1.3.11 安装器未静默实装；完整 GUI 人工逐项手测仍有部分只靠用户反馈。不要拿 offscreen 冒烟冒充完整 GUI。
- **R11 验证记录（2026-12-24 关闭时；1.3.12 已构建 + full smoke PASS + verify PASS、已提交 e2c8f89 并已推、待用户安装手测）**：仓库 `.venv`（Python 3.11.13）已装 `requirements_nosr.txt` + `mcp==2.4.0` + PyInstaller 6.22.3；`build/venv-sr`（gitignored）另装完整超分依赖（sr-vulkan 2.2.1 + 3 个模型包 1.0.1 + PyInstaller 6.22.3 等）。离线用例 **425 个** = 359 既有 + R11 功能 63（`test_epub_batch_ui` 22 + `test_epub_progress_state` 34 + `test_epub_pause` 7）+ 竞态回归 3（`tests/test_epub_io_lock.py`；lead 单独复跑 3/3 OK）；回修前全量日志 `build/_r11_verify/full_test.log`（不含新回归）；lead 独立复跑 140 关联组 3 轮 OK：`build/_r11_targeted_lead_{1,2,3}.log` 9.181s/9.183s/9.198s；回修后 lead 全量复跑 `Ran 425 tests in 83.829s` / `OK`（`build/_r11_fulltest_lead.log` 951-953 行）；build-r11 另实跑 `test_epub_io_lock` 3 + `test_mcp_tools` 73 = 76 OK（`build/_r11_build_docs_check.log`）。**R11 已知偶发**：lead 首轮 140 关联组（`build/_r11_targeted_lead.log`，8.459s）有 1 个失败 `ManualRealExportTest.test_manual_real_end_to_end_overwrite_and_waifu2x_cover`（汇总文案期望“原图 2 / 超分 1”，实得“原图 1 / 超分 1”）；随后 3 轮 OK；verify-r11 已定位为批量覆盖已有 EPUB 时统计读取与 worker `os.replace` 的读写竞态（Windows `PermissionError` 被误报“被占用”），impl-r11-state 在 `src/tools/epub_export.py` 加模块级 `_EPUB_IO_LOCK`（RLock）修复并加 `tests/test_epub_io_lock.py` 3 回归；verify 最终结论 **PASS（修复后）**，无 FAIL/无阻断，报告 `build/_r11_verify/FINAL_REPORT.md`；最终全量 `Ran 425 tests in 79.680s` / `OK`（`build/_r11_verify/full_test_final.log`）；锁内真实持句柄 0.45s 竞态复验 PASS（`race_probe_lock.py` / `race_lock_hold_out5.log`）；独立对抗 `adv_state_unit` 12/12、`adv_view` 13/13、`adv_real_e2e` 6/6、`external_busy` PASS；残余低风险观察见 §4.13（重复投递失败回调才重复弹错；契约外非 dict `backParam`；1020 需横向滚动/真实 DPI 待手测；`PauseAll` 不 join worker 可能越过最后检查点落盘但无回调；修复后长时压力未做）。**R11 已构建 + full smoke + verify PASS，已提交 e2c8f89 并已推 `origin/moonly`，待用户安装手测**：1.3.12 安装包 `dist\installer\JMComic-qt-moonly-Setup-1.3.12.exe`（192,691,183 B / 183.76 MB，SHA256 `82EC38D9AF4E113D6729A067161F77A06F2D4D3263180D0CC690CCAAFE9C88BE`，构建 111.2s / exit 0，`build/build_1312.log`）；full smoke PASS 9.3s / exit 0（`build/smoke_1312_full.log`，用户退出 1.3.11 后）；**已提交 `e2c8f89`（已推 `origin/moonly`）**；安装版实装与用户目视待用户安装手测；HEAD = `e2c8f89`（其上为 1.3.12 文档回填提交）。上一版 1.3.11 表头修复 9 新测 / 359 全套 OK；1.3.11 full 包 192,655,240 B（SHA256 `ABBA72...B6D81`，构建 181.9s，`build/build_1311.log`）、full smoke PASS 9.4s（`build/smoke_1311_full.log`）；1.3.11 安装包实装/用户目视以用户反馈为准（此前记录为未实装）。此前轮次：R7 17 用例 + AST/UI 扫描；R8 venv-sr 真 GPU 三族 sr.add、frozen self-test、`--full` staging 124.1s、full smoke 9.5s；1.3.10 全量构建见 §4.9；R9 live apply 21/21 + 幂等 21/21 + 独立 live_postcheck 48/48；R10 10 原生 `mcp__jmcomic__*` 实调 + fallback 错误路径/token 检查；用户 2026-12-23 反馈此前真机验收项基本已测过（仅 MCP `start_download` 留待之后）。**仍未实跑**：用户安装 1.3.12 后目视双按钮 / 4 列 / 排序 / 暂停恢复 & 真实 DPI/1020 横向滚动；1.3.11 安装包实装/表头目视以用户反馈为准；GPU 仅验证 RTX 5080（无 Vulkan/CPU 回退未测）；1.3.10/1.3.11 安装器未静默实装；完整 GUI 人工逐项手测仍有部分只靠用户反馈。不要拿 offscreen 冒烟冒充完整 GUI。

## 1. 项目速览

### 1.1 身份、分支与提交

| 项 | 值 | 证据 |
|---|---|---|
| 上游 | `tonquer/JMComic-qt`（remote `upstream`） | `git remote -v` |
| 本 fork | `Bilibilimoon/JMComic-qt-moonly`（remote `origin`） | `git remote -v` |
| 本地分支 | `main` = 上游镜像；`moonly` = 个人开发分支（当前检出） | `git branch -a` |
| 默认分支 | GitHub fork `Bilibilimoon/JMComic-qt-moonly` 的默认分支 = `moonly`（2026-12-21 由 `main` 改来）；别人 clone / Download ZIP 默认即得到个性化代码 | `gh api repos/Bilibilimoon/JMComic-qt-moonly --jq .default_branch` |
| HEAD | `moonly` 最新提交 = `3a9542b0`（`feat(r12): 登录线路回退与探测、下载页筛选重试与紧凑模式、补齐翻译（1.3.13）`，2026-12-24 20:52:28；**31 文件 +5605/−1575**；R12 代码/测试/翻译/版本/README/SKILL，不含本 `DEVELOPMENT.md`）；其后为本 DEVELOPMENT 文档回填提交（hash 见 `git log`）；其上为 R11 代码提交 `e2c8f89`（`feat(epub): 下载页 EPUB 批量导出/进度/暂停（1.3.12）`，2026-12-24；19 文件 +3418/−68；全 hash 见基准提交行）与 1.3.12 文档回填 `b97a3d2`（`docs(moonly): 回填 R11 1.3.12 设计/验证/交付记录（v0.10）`）；**R12（1.3.13）代码已提交 `3a9542b0ca01e7e40a9d62948588cfcae30dc457`（verify-r12 PASS、1.3.13 已构建 + full smoke PASS）；准备随文档回填提交一并推送 `origin/moonly`；待用户安装手测**；此前 `967470b`（1.3.11 表头列宽自适应 + 版本/README/SKILL，2026-12-23；8 文件，+500/−28）→ 1.3.11 文档回填提交 → `7d92803`（R7–R10 + 1.3.10 完整超分版，2026-12-23；30 文件，+2592/−443）→ `2e77ef6` R2-后续 文档、`94cafa0` R6、`02097d5` R5、`e5f5ff7` R4、`f5e9bd5` 默认分支/同步文档、`c1c3641` R3、`c99da5c` R3 定案、`9f3f9d9` R2、`d31f896` R1、`9a76282` 文档初版 | `git log --oneline -10` / `git status` |
| 分支指向 | `main`/`origin/main`/`upstream/main` = `cddebc3`；`moonly` = `3a9542b0`（本地最新；R12 1.3.13 代码提交，31 文件 +5605/−1575；其后为本 DEVELOPMENT 文档回填提交，hash 见 `git log`；`origin/moonly` 当前 = `b97a3d2`［R11 1.3.12 代码 `e2c8f89` + 文档回填 `b97a3d2`］，R12 代码与文档回填提交准备一并推送到 `origin/moonly`；此前含 R4–R10、1.3.10、1.3.11、DSH 0.3.0-rc.5 修复与 2026-12-23 文档） | `git rev-parse` |
| 克隆深度 | **浅克隆**：`--is-shallow-repository`=true，存在 `.git/shallow`（graft `cddebc3` 之后的本轮提交可见）；完整历史仍待补全 | `git rev-parse` / `.git/shallow` |

- 应用版本常量：`src/config/config.py:28-30` 的 `UpdateVersion`/`RealVersion` = `v1.3.13`，`VersionTime` = 2026-12-24（1.3.12 为 v1.3.12 / 2026-12-24；1.3.11 为 v1.3.11 / 2026-12-23；1.3.10 为 v1.3.10 / 2026-12-23；1.3.9 及之前为 v1.3.9 / 2026-12-22）。
- 分支约定：日常开发提交到 `moonly`；`main` 仅作上游镜像（= `upstream/main`，不含个性化改动）。GitHub 页的默认分支已设为 `moonly`，所以别人直接打开/克隆/下载 ZIP 拿到的是改过的源码；`main` 仍可用来对照上游。上游同步由 lead 按需在本地做：`git fetch upstream` → 看 `git log --oneline moonly..upstream/main` → 在 `moonly` 上 `git merge upstream/main`（只取个别提交用 `cherry-pick`）→ 解冲突/跑 297 tests → 推 `origin/moonly`；也可先把 `main` fast-forward 到 `upstream/main` 再合入。不写自动同步脚本、不直接 push 上游。

- 1.3.11 表头修复（2026-12-23）：基于 `3402dc7`；代码提交 `967470b`（`download_view.py` +105/−13、新 `tests/test_download_header_width.py` 380 行、版本/README/SKILL 同步）；其上为 1.3.11 文档回填提交。
- R11 下载页 EPUB 批量导出/进度/暂停（2026-12-24）：基于 `45f098c`；**已提交 `e2c8f89` 并已推 `origin/moonly`**（19 文件 +3418/−68）；已改 9 个代码/旧测试文件 + 新增 4 个测试文件（`test_epub_batch_ui.py` 22、`test_epub_progress_state.py` 34、`test_epub_pause.py` 7 = 63 新测；`test_epub_io_lock.py` 3 竞态回归）；verify-r11 发现批量覆盖已有 EPUB 的统计读取/写入竞态，impl-r11-state 在 `src/tools/epub_export.py:66` 加模块级 `_EPUB_IO_LOCK`（RLock；`:230` 读标识 / `:268` 路径探测 / `:742` replace）修复；当前总 425；版本/README/SKILL 升 1.3.12；详见 §4.13。
- R12 登录线路自动回退/启动探测 + 下载页「只看未完成/失败」/「重试失败项」/紧凑模式 + 英文/繁中补齐（2026-12-24）：基于 `b97a3d2` 的工作区（**已提交 `3a9542b0`（31 文件 +5605/−1575）；verify-r12 PASS、1.3.13 已构建 + full smoke PASS；文档回填提交 hash 见 `git log`，准备随文档回填提交一并推 `origin/moonly`**）；新增 `src/server/login_route.py` + 5 个测试文件；改 `req.py`/`user_handler.py`/`login_new_widget.py`/`login_new_view.py`/`login_proxy_new_widget.py`/`download_view.py`/`download_status.py`/`setting.py`/`ui_login_new.ui`/`ui_download.ui` + 重生成 `ui_*.py`/`build_translate.py`/`translate/*.ts`/`res/tr/tr_*.qm`；R12 新测 85（登录 57 + 下载 21 + 翻译 7），当前总 510（lead `Ran 510 tests in 102.267s` OK；verify 最终工作树 `Ran 510 tests in 99.016s` OK + 8 探针 1469/0）；1.3.13 安装包 192,702,308 B / SHA256 `993F21...951372` + full smoke PASS 9.8s；设置新增 `LoginRouteAutoFallback=1`/`LoginRouteHealthCheck=1`/`DownloadCompactMode=0`；版本/README/SKILL/文档升 1.3.13 / v0.11；详见 §4.14。

### 1.2 背景与已否决路线

- 上一个 fork 错选 `hect0x7/JMComic-Crawler-Python`（Python 爬虫库）作基础，**已换到本仓库**（PySide6/Qt 桌面客户端）。
- 误 fork 的库 fork `Bilibilimoon/JMComic-moonly` 保留，但**不是本开发对象**，不要往那里写功能。
- 本仓库的 `jmcomic==2.6.20` **只用于解密接口响应**：`src/server/req.py:443-444`（`ServerReq.ParseData` → `JmCryptoTool.decode_resp_data`）、`src/server/user_handler.py:1314-1315`（`GetJmServerReq`）。搜索、详情、章节、下载全部走自写 `ServerReq` + `curl_cffi`。**不要重走“用 jmcomic 库爬取/下载”的路线**。

## 2. 环境、依赖与运行/构建

### 2.1 依赖（Python 3.11）

- Python 3.11：README 标 3.11+，CI 用 3.11（`.github/workflows/CI.yml:19-22`）。
- `src/requirements.txt`（完整）：PySide6==6.9.3、sr-vulkan>=2.2.1、sr-vulkan-model-waifu2x/realcugan/realesrgan、pillow(+jxl/avif 插件)、bs4、lxml、pycryptodomex、Pysocks、natsort、curl_cffi（>=0.13.0,<=0.16.4）、**jmcomic==2.6.20**、webdavclient3、tqdm、pysmb、smbprotocol、cachetools、**mcp==2.4.0**（R4 新增）。
- `src/requirements_nosr.txt`：去掉 sr-vulkan 系列（不要超分）；`start.py:35-47` 捕获 import 失败 → `config.CanWaifu2x=False`，`main_view.py:276-291` 会禁用/关闭相关开关。
- `requirements_macos.txt` / `requirements_win7.txt` 为平台或旧版备选，别改错文件。
- 新增第三方依赖必须同步 `requirements*.txt`；R1/R2/R3 均不需要新包；R4 新增 `mcp==2.4.0`（完整/nosr/macos 三份都加；win7 备份未加）。`[实跑]` `.venv` 已于 2026-12-22 通过清华镜像装好 mcp 2.4.0（连带 starlette 1.11.2、uvicorn 0.58.0、pydantic 2.14.4、anyio 4.16.0、httpx2 2.18.1、pyjwt 2.15.1 等）。

### 2.2 生成物与构建脚本（改 UI/文案前必读）

- **资源**：`python script/build_qrc.py` 用 `pyside6-rcc` 把 `res/images.qrc`（含 `tr/tr_en.qm`、`tr/tr_hk.qm`）编成 `src/images_rc.py`（gitignore）。`src/start.py:58` `import images_rc` → **源码运行前必须先跑**。
- **UI**：`script/build_ui.py` 遍历 `ui/*.ui`，用 `pyside6-uic` 生成 `src/interface/ui_*.py`（硬编码 `pyside6-uic.exe`，在 `script/` 下运行）。`src/interface/` 是生成物，不要手改；优先改 `.ui` 后重生成，或按 `setting_view.py:101-125` `InitBackupSection` 的先例用代码追加控件（避开 `.ui` 冲突，也免重生成）。
- **翻译**：`python script/build_translate.py` 用 `lupdate`/`lrelease` 从 `src/tools/str.py`、`ui/` 生成 `translate/*.ts` 与 `res/tr/tr_{en,hk}.qm`；HK 未译条目用 `langconv` 简转繁（`script/build_translate.py:77`）。改 `Str` 要补 `translate/str_en.ts` 英文。
- **CI**：`.github/workflows/CI.yml` 只打包：Windows（PyInstaller `-F -w` + zip）、Ubuntu AppImage、macOS universal2 dmg；**无测试、无 lint**。`release.yml` 由 tag 触发。仓库无 `pyproject.toml`/pytest/ruff 配置。
- **打包**：Windows 命令见 CI 47-56（`pyinstaller --hidden-import=_cffi_backend --collect-all curl_cffi -F -w -i icon.ico start.py`）；新代码放 `src/` 会被收集，新增数据文件要进 qrc 或 `--add-data`；`-w` 无控制台，调试看 `logs/`。
- **R5 Windows 安装包（2026-12-22 新增；2026-12-23 R8 增加 `--full` 完整超分）**：`script/build_windows_installer.py`（qrc → 复制 `lib/qjpegxl6.dll`/`qavif6.dll` 到 PySide6 imageformats → PyInstaller onedir → Inno Setup 6）产出 `dist/app/JMComic-qt-moonly/JMComic-qt-moonly.exe` 与 `dist/installer/JMComic-qt-moonly-Setup-1.3.10.exe`（完整超分版；旧 1.3.8/1.3.9 留在同目录）。默认 nosr 用 `.venv`；`--full` 必须用 `build/venv-sr`（依赖见 §4.9）。支持 `--skip-app`/`--skip-installer`/`--upgrade-test-version X.Y.Z`/`--iscc PATH`/`--stage-only`。`script/smoke_windows_installer.py` 用临时 LOCALAPPDATA 做两阶段 offscreen 冒烟；`--full` 额外断言 `Waifu2x init` 成功；`--port` 可改 MCP 端口。本机 Inno Setup 6.7.4 不在 PATH，构建时设 env 或传 `--iscc`（不要写死本机路径进脚本/文档）。`dist/`、`build/` 已 gitignore。详见 §4.5、§4.9。

### 2.3 从源码启动（Windows）

```powershell
# 仓库根目录；Python 3.11 环境
pip install -r src\requirements.txt      # 或 requirements_nosr.txt（不要超分）
python script\build_qrc.py                # 生成 src/images_rc.py
cd src
python start.py
```

- **Windows 的配置目录是相对 cwd 的 `data`**：`data/config.ini`、`data/download.db` 等（`config/setting.py` 的 `_xdgDir`/`GetLogPath`；只有 macOS/Linux 走 XDG）。请 `cd src` 再启动，数据落 `src/data/`（已 gitignore）。**安装版（R5）不是这个目录**：PyInstaller frozen Windows 启动时 `Setting.InitWindowsDataDir()` 先切到 `%LOCALAPPDATA%\JMComic-qt-moonly`，安装版的 `data/`、`logs/`、`cache/` 都落在那里（详见 §4.5）；不要拿源码的 `src/data` 往安装版塞（本机 seed 是 lead 的例外）。
- 本机现状（2026-12-20）：仓库内 `.venv`（gitignore）已装好 `requirements_nosr.txt`（清华源）；`src/images_rc.py` 已生成；offscreen 已能导入并实例化 `DownloadSomeView`。**还没启动完整 GUI、没联网登录**。源码启动用 `..\.venv\Scripts\python.exe start.py`（cwd=`src`）。

### 2.4 自动化测试与手测清单

- **自动化测试（2026-12-24 R12 更新）**：仓库根 `tests/` 共 23 个文件、**510 用例**（425 既有 = 359 旧 + R11 功能 63 + 竞态回归 `tests/test_epub_io_lock.py` 3；R12 85 = 登录 57 + 下载 21 + 翻译 7；unittest + offscreen + 临时目录/临时配置隔离；不联网、不读写真实 `data/`）：
  - 旧 R1–R3 共 116：`tests/test_download_some_retry.py`（R1 27）、`tests/test_download_name_jm.py`（R2 21）、`tests/test_epub_export.py`（R3 40）、`tests/test_epub_integration.py`（R3 28）。
  - R4 共 145：`tests/test_mcp_bridge.py`（12，跨线程桥）、`tests/test_mcp_server.py`（14，真实 HTTP/鉴权/重启）、`tests/test_mcp_tools.py`（73，10 工具/校验/错误/假下载链路）、`tests/test_mcp_host.py`（26，生命周期/防抖/端口/token）、`tests/test_mcp_ui.py`（20，设置页/主窗口接线）。
  - R5 共 10：`tests/test_windows_data_path.py`（frozen 数据根、缺/空 LOCALAPPDATA 回退、非 frozen/非 Windows 不触发、已有数据保留、Setting.Init 落盘、start.py 接线顺序；全部在临时目录 mock）。
  - R6 共 26：`tests/test_close_to_tray.py`（关闭询问默认/取消/最小化/退出、记住不再询问与设置页恢复、ShowCloseType=0 直接动作、托盘恢复、托盘退出绕过、阅读器特例、重复弹窗防护、设置页控件/回填、start.py 清理顺序、弹窗打开时托盘菜单最小化会先关弹窗的回归）。
  - R7 共 17：`tests/test_update_disabled.py`（彻底禁用检查更新：启动/帮助页/设置页/请求 handler/旧配置忽略/保留 config.txt 拉取）。
  - R8 nosr 守卫 36：`tests/test_sr_guard.py`（下载页 27 + 批量超分 6 + 其它入口 3；nosr 降级与完整版 `CanWaifu2x=True` 路径）。
  - 表头列宽自适应 9：`tests/test_download_header_width.py`（默认字体全列完整且设计列宽不缩、主题 QSS 后置/前置、应用字体 9–20pt 与仅 header 字体放大、排序箭头余量、宽窄窗 resize、用户拖动/排序、`QT_SCALE_FACTOR=1.5` 子进程）。
  - R11 共 63 + 竞态回归 3：`tests/test_epub_batch_ui.py`（22，双按钮/15 列/4 新表头/1020 布局/StartAllEpub 只补缺/暂停恢复/数值排序/真实 TaskEpub 端到端/重启磁盘既存）、`tests/test_epub_progress_state.py`（34，GetEpubEligibleItems/GetEpubStats 各状态与章节口径/pending·failed·elapsed 结算/入队追踪/pause 后自动不排队与迟到回调/恢复）、`tests/test_epub_pause.py`（7，真实 TaskEpub 的 PauseAll/Resume/IsPaused、epoch 隔离、下一页检查点、.part 清理、旧 EPUB 保留、Stop/Cancel 旧语义）；`tests/test_epub_io_lock.py`（3，reader 持锁→replace 等待后成功 / 高并发读+连续覆盖无 busy / BuildEpubPath 整段同锁 RLock 重入）。
   - R12 共 85：`tests/test_login_route_fallback.py`（32，候选顺序/5·6 不去重/失败矩阵/次数与最终提示/双击防重/候选 5·6/开关即时生效/legacy·stale 回调；handler `httpStatus` 4 类；`LoginReq2(apiIndex=...)` 路由重建 8 类）、`tests/test_login_route_probe.py`（25，可达矩阵/3s 常量/请求形状与 handler/探测视图：默认开·当前健康·全不可达·5/6/7 不探测·开关关·旧 gen·Cancel·重启·重复回调·收齐重读 selected·Init 发 4 探·登录作废探测·复选框回填与点击持久化）、`tests/test_download_compact.py`（8，新控件文案/顺序/最小宽/combo 第 4 项/1020 三主题首行不重叠/切换隐藏列与行高与持久化/Apply 不写 Setting/1020 三主题紧凑 `max()==0` 含空表与非空/宽窗 stretch 与恢复/拖动宽度保留/构造恢复紧凑）、`tests/test_epub_retry_filter.py`（13，第 4 项状态矩阵与搜索叠加/0·1·2 原语义保留/真实 EPUB state/动态单行刷新与只取一次 stats/partial↔done 往返/缺失 task 安全；`GetEpubRetryItems` 交集顺序/空与缺属性；`RetryFailedEpub` 只重试 failed∩eligible 且 overwrite=True·auto=False·backParam job/batch、隐藏行与忽略搜索筛选选中、active 跳过、全 active/无失败提示、暂停先恢复、成功回调清键隐藏、失败可再重试）、`tests/test_translation_sync.py`（7，4 份 ts 合法且无 unfinished/空译文；55 条关键+历史缺口+R12 译文；build_translate 含 3 源文件与全部直调 translate 提取；QTranslator 载入 tr_en/tr_hk 运行时翻译与全量 ts 一致；登录切换文案组合）。
  运行（仓库根）：
  ```powershell
  $env:QT_QPA_PLATFORM='offscreen'; .\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests
  ```
  预期末尾 `Ran 510 tests in ~102s ... OK`（2026-12-24 R12 lead 复跑 `Ran 510 tests in 102.267s` / `OK`，`build/_r12_fulltest_lead.log`；verify-r12 最终工作树复跑 `Ran 510 tests in 99.016s` / `OK`，`build/_r12_verify/full_test_final.log`，基线 `full_test_2002.log` 101.298s；R11 时 425 用例 lead 复跑 `Ran 425 tests in 83.829s`，`build/_r11_fulltest_lead.log` 951-953 行）。负向用例会经 `Log.Error` 打印预期 traceback（如 `add boom`、`disk full`），也会看到 Qt 字体目录告警与旧 R3 测试的 `ResourceWarning`；只要最终 `OK` 即可。R4–R8 测试用临时配置/随机或空闲端口，不写真实 `data/`。`test_epub_pause.py` 用真实 `TaskEpub` + 临时目录；R11 偶发与竞态回修见 §4.13；R12 新增/验证状态见 §4.14。
- **手测（R1/R2/R3，待做）**：启动：登录 → 搜索/任意封面列表 → 右键“多选模式” → 勾选几本 → 右键“批量下载” → 批量窗口点“获取信息” → 观察重试/状态/按钮；断网/关代理可复现失败，`Setting.LogIndex=2` 时看 `logs/`。R2：设置 → 下载与缓存 → 保存命名方式下方新开关“下载目录名带 JM 号（默认勾选）”；新下载一本书看 `commies/[JMxxxxx] 书名/original/...`、章节目录与图片名不变；关开关再下一本恢复旧目录；NAS 上传看远端书名目录/整本 zip 名带 JM（按书名建目录时章节 zip 不加）；下载页右键“添加本地书籍”看多章节书书架标题带前缀。
  **R3**：设置 → 下载与缓存 → 下载区末尾“下载完成后自动导出 EPUB（每章一本，原图与超分各一份）”（默认勾选）保持开；新下载一本 ≥2 章的书：第 1 章下载完即看 `<书目录>/epub/[JMxxxxx] 书名 - 第1话.epub`（不等整本）；开超分时第 1 章超分完成后再出现 `…_超分.epub`；用阅读器打开看封面=第1页、RTL 翻页、目录；下载页右键“导出 EPUB（每章）”测旧书/重导/覆盖/占用提示；关自动开关再下一章确认不自动；看设置重启回填。`_超分` 版需该章 waifu2x 图齐全。
- **手测（R4 MCP，待做）**：设置 → “下载与缓存”最下方新增“MCP 服务（本机）”：默认未勾选、端口 18765、状态“未启用”、token 占位“启用后自动生成”。勾选启用 → 状态“运行中：http://127.0.0.1:<端口>/mcp”、自动生成 token，可显示/复制；取消勾选 → 停止（token 保留）；改端口 → 自动重启；重启应用 → 自动启动且 token 不变。用 `curl`/DSH 验证：无 token 或错 token → 401；带 `Authorization: Bearer <McpToken>` 才能 initialize/tools/list。登录后逐个调用 10 个工具；未登录调远程工具应得 `NOT_LOGGED_IN`；`get_settings` 不含 Password/token。DSH 接入见 §4.4「DSH 接入」；应用日志不得出现 token。
- **手测（R5 安装版，待做）**：双击 `dist\installer\JMComic-qt-moonly-Setup-1.3.9.exe`（当前包含 R6） → 在“选择目标位置”页看默认 `%LOCALAPPDATA%\Programs\JMComic-qt-moonly`，点“浏览”改到自定义路径（如 `D:\Apps\...`）后继续；可选桌面图标（默认不勾），完成页勾“运行” → 首次会要求选下载目录（原有行为），选好后进登录页/主界面，`%LOCALAPPDATA%\JMComic-qt-moonly\data`、`logs` 应生成、安装目录内无 data；当前机 seed 的 MCP 配置会继续启用，选完下载目录后 18765 应监听。升级：有旧版装着时运行新版 Setup → 目标目录页应自动带出上次路径，直接下一步；装完 `DisplayVersion` 更新、数据/配置/下载仍在。卸载：开始菜单→卸载 或 设置→应用；卸载后数据目录保留（如需彻底清空手动删 `%LOCALAPPDATA%\JMComic-qt-moonly`）。另测：安装路径含空格/中文；从 `src/data/config.ini` 复制的配置在 `%LOCALAPPDATA%` 生效（token 不变）。未签名首启 SmartScreen“更多信息→仍要运行”。**未做**：实际 GUI 向导逐页手点（已用静默 `/DIR` 等价验证）、超分版（本轮无超分）。
- **手测（R6 关闭询问/最小化到托盘，待做）**：启动已装 1.3.9 → 主界面点 X（或 Alt+F4）→ 应弹“关闭确认”，默认选中“最小化到系统托盘”，另有“退出”“取消”和“不再询问（可在设置中重新开启）”；点取消/Esc 留在主界面。再点 X 选最小化→窗口隐藏、托盘图标仍在，单击/双击托盘或菜单“显示主界面”恢复并置前；下次 X 仍弹。再点 X 勾“不再询问”后选最小化→之后 X 直接隐藏；设置页“关闭窗口时先询问”显示未勾选，重新勾选后 X 恢复弹窗。取消勾“关闭窗口时先询问”→ X 按上方“关闭后退出 / 关闭后最小化到托盘”直接动作。阅读器子页点 X 仍只关阅读器。托盘菜单“退出”直接退出（不弹窗）；选退出后进程消失、18765 释放；勾不再询问选退出→之后 X 直接退出。
- **手测（R11 EPUB 批量/进度/暂停，待做）**：安装 1.3.12 后，下载页顶部应见「全部导出 EPUB」「暂停导出 EPUB」两按钮（位于「暂停转换」之后）；表格 15 列，新增 EPUB 进度 / EPUB 章节 / EPUB 耗时 / EPUB 状态 4 列，点表头可升/降序（进度/章节/耗时为数值，状态按 导出中→导出失败→部分失败→未导出→部分完成→已完成→—）。对已有 EPUB 的书点「全部导出 EPUB」应跳过已有并提示跳过数量；删掉若干 EPUB 后再点只补缺、已有文件不覆盖（右键「导出 EPUB（每章）」仍强制覆盖）。点「暂停导出 EPUB」后排队项取消、正在写的章在下一页前停止（不产生半成品 .part、旧 EPUB 保留）、状态列按磁盘实况显示；暂停期间新章下载/超分完成不再自动导出；再点「全部导出 EPUB」或右键「导出 EPUB（每章）」后恢复自动导出。重启后已导出文件仍显示已完成；1.3.12 安装包已构建（full smoke PASS；真实 GUI 手测待用户，未实装）。
- **手测（R12 登录线路/筛选重试/紧凑/英繁，待做）**：安装 1.3.13 后，设置 → 登录→分流页底部应见「登录失败时自动切换线路」「启动时检测登录线路」两复选框（默认均勾选；点击立即写配置、重启保持）。登录页当前分流（如 2）不可达/超时：应自动依次尝试其余候选，成功后切到可用线路、提示「已自动切换至分流N」、设置页/重启后线路已更新；密码错误只提示一次、不切线路；两个开关关闭后分别恢复只试当前线路 / 不探测。启动探测：开启且当前分流 1–4 不可达、其他可达时，启动后自动切到第一条可达线路并提示（全不可达不切、选 5/6 不探测）。下载页：第一行多出「紧凑模式」复选与「重试失败项」按钮；筛选下拉第 4 项「只看未完成/失败」仅显示有未完成/失败 EPUB 的书（与搜索叠加；章完成后该行消失）；某章导出失败后点「重试失败项」应只重试失败且仍可导出的项并覆盖旧文件、成功提示并清失败标记（没有失败项时提示「没有需要重试的 EPUB 失败项」；暂停中先恢复）；勾「紧凑模式」隐藏时间/下载章节/下载速度/转换章节/转换耗时/EPUB 耗时 6 列、行高变矮，1020 宽暗青主题无横向滚动条（标题列设计宽暂 220→140），取消后恢复原列宽并记住开关；切换英文/繁中后本次新增 13 条控件/提示与既有缺口文案显示译文。1.3.13 安装包已构建（144.5s / exit 0 / 192,702,308 B / SHA256 `993F21...951372`）+ full smoke PASS 9.8s，verify-r12 PASS；**尚未实装/未做真实 GUI 手测**，真实 GUI/DPI 以用户实测为准（low L1/L2 见 §4.14）。
- 每轮手测在 §7 记一行：日期、操作、结果、未覆盖项。

## 3. 架构地图与关键调用链

### 3.1 目录职责

| 路径 | 职责 / 关键文件 |
|---|---|
| `src/start.py` | 入口：Setting/Log 初始化 → QApplication → QLocalServer 单例 → `QtOwner.SetApp` → `MainView()` + `main.Init()` → `app.exec()` |
| `src/component/` | 通用控件：`list/comic_list_widget.py`（封面网格/右键/多选）、`widget/comic_item_widget.py`、`widget/animation_stack_widget.py`（切换动画后调 `SwitchCurrent`）、对话框/滚动/导航/托盘 |
| `src/config/` | `config.py` 常量（`ResetDownloadCnt=3`、`ResetDownloadCntDefault=2`、`SavePathDir="commies"`、`CachePathDir="cache"`，8-16）、`setting.py` 可持久化设置、`global_config.py` 远端配置（域名/`Ver=92`） |
| `src/interface/` | `ui/*.ui` 生成的 UI 类（`pyside6-uic`）；`ui_main.py` 把各 view addWidget 到 `subStackWidget` |
| `src/server/` | 请求层：`req.py`（`ServerReq` 及 ~50 个子类）、`server.py`（`Server` 单例/asyncio 队列/worker）、`user_handler.py`（`@handler(req.X)` 响应处理器）、`async_loop.py`、`session_pool.py`、`error.py`、`res.py` |
| `src/server/mcp/` | **R4 新增**：`bridge.py`（Qt 主线程调度桥）、`server.py`（内嵌 Streamable HTTP + Bearer 中间件）、`tools.py`（10 工具/统一信封/请求 helper）、`host.py`（McpHost 生命周期与设置联动）；详见 §4.4 |
| `src/task/` | `qt_task.py`（`QtTaskBase`/`QtTaskQObject` 信号/`TaskBase`）、`task_http.py`（`AddHttpTask`）、`task_download.py`（下载队列）、`task_cache.py`（缓存+发 `DownloadBookReq`）、`task_waifu2x.py`、`task_local.py`、`task_upload.py`（NAS，含 zip/cbz）、`task_epub.py`（R3 EPUB 串行队列/信号） |
| `src/tools/` | `book.py`（`BookInfo`/`BookPageInfo`/`BookEps`/`BookMgr`）、`tool.py`（解析、`SaveDownloadPicture`、`GetCanSaveName`、`ParseBookInfo2`、`GetComicInfoXml`）、`str.py`（枚举+翻译字典）、`status.py`、`log.py`、`singleton.py`、`epub_export.py`（R3 纯 Python EPUB 构建） |
| `src/view/` | 页面控制器：`download/`（本任务主战场）、`setting/`、`info/`、`user/`、`tool/`、`read/`、`search/` 等 |
| `src/qt_owner.py` | 全局中介：`OpenSomeDownload`(534-536)、`OpenBookInfo`、`downloadView`、`ShowMsg`、`requestGeneration`(95,124-131) |
| `res/ ui/ translate/ script/ lib/ .github/` | 资源（图标/主题/`tr/*.qm`/各平台打包）、`.ui` 源、`.ts` 源、构建脚本、qjpegxl/qavif DLL、CI/release 工作流 |
| `integrations/dsh/jmcomic-mcp/` | **R4 新增**：DSH 配置型 bundle（`package.json`、`cordis.patch.yml`、locale、`icon.svg`、README）；只插 MCP client 记录，不含可执行代码/token |

### 3.2 启动链与页面切换

- `src/start.py:60-104`：`Setting.Init()` → `InitLoadSetting()` → `Log.Init()` → `QApplication` → 单实例检查 → `QtOwner().SetApp/InitIcons` → `MainView()`/`main.Init()` → `app.exec()`。
- `main_view.Init`（`main_view.py:222-310`）：helpView.Init → **downloadView.Init**（启动 1s/60s 定时器）→ nasView.Init → **`Server().Init()`**（asyncio 线程/队列）→ SR 初始化 → TaskMulti.Start → DownloadDirView/OpenLoginView → TaskCache.Init。
- `SwitchWidget(widget, **kwargs)`（`main_view.py:402-424`）→ `SwitchWidgetByIndex` → 切换动画结束后才调 `SwitchCurrent(**kwargs)`（`animation_stack_widget.py:39-43`）。

### 3.3 请求层（Server / asyncio / 信号 / 回调）

- `ServerReq`（`req.py:22`）：`url/method/params`、`resetCnt=0`、`resetUrl=[]`、`timeout`；`__init__` 依赖 `QtOwner()` 的 user/language/echConfig/dohIpDict，按 host 判定 `isApi/isImg/isRegister` 并设超时/代理/DoH。
- `Server` 单例（`server.py:109`）：`Init()` 启动 `AsyncLoopRunner`，队列 = `in`×8（`config.SpeedThreadNum`）、`download`×`max(1, Setting.MultiNum=5)`、`speed`×8；`Send(req, backParam=taskId)` → 入队；`_Send`（250-286）循环 → `_SendAttempt`（288-329，curl_cffi session）→ 失败 `ClassifyRequestError` → `_InvokeHandler`（242-248，按 `req.__class__.__name__` 查 `Server.handler`，`@handler` 注册，26-31）。
- 回调：handler 在 `finally` 里 `TaskBase.taskObj.taskBack.emit(backParam, pickle.dumps(data))`；`TaskHttp.AddHttpTask` 注册 `taskId/cleanFlag/requestGen` → `QtTaskQObject.taskBack`（`Signal(int, bytes)`）→ `TaskHttp.HandlerTask`：`_TakeTask` → `pickle.loads` → `requestGeneration` 校验（登出后丢弃）→ `callBack(data)` 或 `callBack(data, backParam)`。**回调内异常只 Log**；`_TakeTask` 后 taskId 失效。
- `Server._Send` 的 `resetCnt/resetUrl` 是**备用 URL 切换**（无退避），不是通用重试；详见 §4.1。
- `BookMgr`（`tools/book.py:260`）：纯内存 dict `bookId→BookInfo`；`GetBook/UpdateBookInfo/UpdateBookEps`；**不持久化**；`GetBookInfoReq2Handler` 解析成功后 `UpdateBookInfo`。
- 配置系统：`Setting`（QSettings `data/config.ini`）、`GlobalConfig`（远端下发，存 `Other/GlobalConfig`）；速查表见 §3.6。

### 3.4 封面多选 → 批量下载 → 获取信息

1. `comic_list_widget.SelectMenuBook`（101-207）：普通模式右键“多选模式”→`OpenBatch`（48-55）；批量模式“全选”→`BatchAll`（66-89）、“批量下载”→“`OpenBookDownloadAll`”（502-510）收集选中 `w.id` → `QtOwner().OpenSomeDownload(allBooks)`（`qt_owner.py:534-536`）→ `SwitchWidget(downloadSomeView, bookList=...)` → 动画后 `DownloadSomeView.SwitchCurrent`（`download_some_view.py:68-74`）= `Clean()` + `AddBookInfo(bookList)`。**只填表，不自动获取信息**。
2. `AddBookInfo` → `AddTable` → `SomeItem`；点“获取信息”（`loadInfoButton`）→ `Start` → `StartGetBookInfo`×3 → `AddHttpTask(GetBookInfoReq2(bookId), OpenBookBack, bookId)`；结果写回表，`completeNum` 归零 → `SetEnable(True)`。
3. `Download`（`download_some_view.py:277-295`）：确认框 → 对每本 `epsLen>0` 取 `list(bookInfo.pageInfo.epsInfo.keys())` → `QtOwner().downloadView.AddDownload(bookId, epsIds)`；不切页。`DownloadView` 的 1s `QTimer.TimeOutHandler` 按 `Setting.MultiNum` 启动 `DownloadStatus.StartItemDownload`。
4. 其它入口：`DownloadSomeEditView` 批量输入（正则 `jm(\d+)`，转小写、上限 1000，`download_some_edit_view.py:31-45`）；`DownloadSomeOutputView` 输出 4 种格式；`DownloadView` 页的“批量下载”按钮 `someDownButton.clicked` 会以 `bookList=False` 调 `OpenSomeDownload` → **不清空已有列表**（`download_view.py:95`）。
5. `DownloadAllView`（标题也叫“批量下载”）是旧窗口：`qt_owner.OpenDownloadAll`（444-446）**无调用者**，属孤儿代码；不要把它和 `DownloadSomeView` 混淆。

### 3.5 下载落盘链

`DownloadStatus.StartItemDownload`（`download_status.py:171-181`）→ `DownloadItem.GetDownloadPath()` → `AddDownloadBook` → `TaskDownload.DownloadBook`（线程队列）→ `HandlerDownload`（`task_download.py:220-364`）：`GetBookInfoReq2` → `ReadBookInfoReq2` → `GetBookEpsScrambleReq2` → 逐页 `AddDownloadTask(url, savePath)` → `TaskCache.AddDownloadFromCache` → `Server().Download(DownloadBookReq)`（`task_cache.py:367-387`、`req.py:513-563`）→ `DownloadBookHandler` 流式接收 + 解密/拼图 → `ToolUtil.SaveDownloadPicture`（写盘 + `DownloadConvertFmt` 图片格式转换，`tool.py:557-581`）→ `DownloadCompleteCallBack` → `DownloadItem.DownloadSucCallBack` 推进页码/章节 → 完成 `SetNewStatus(task, Success)`。

- 状态：`DownloadItem.Success/Downloading/Waiting/Pause/Error/Converting/ConvertSuccess`（`download_item.py:17-24`），显示走 `Str.GetStr`。
- 已有重试（可参考，非通用）：`DownloadItem.DownloadFailCallBack` 单页 3 次（250-264）；`TaskDownload.HandlerDownload` 元数据 10 次 + 50 次防死循环（240-260）；`DownloadView.failTimer` 60s 重下（需 `Setting.IsReDownload`，`download_view.py:53-55,674-683`）；`DownloadBookReq` 的 `_3x4` 备用地址与 `TryRetrySpacePic`（`req.py:538-563`）。
- 下载记录：`download.db`（`download_db.py:22-55` 表 `download`/`download_eps`；SQLite，`Setting.GetStatePath()`）。
- R3 EPUB：`DownloadStatus._OnEpsProgress`（`download_status.py:326`）由下载/超分完成钩子调用 → `_QueueEpubExport`（`:407`）在 GUI 线程扫图/算路径/建不可变快照 → `TaskEpub.AddEpubTask`（`task_epub.py:65`）→ worker `BuildEpub`（`epub_export.py:630`）→ `<书目录>/epub/`。详见 §4.3「实现」。

### 3.6 配置系统速查

| 想找什么 | 位置 |
|---|---|
| 所有设置定义 | `src/config/setting.py:99-257`（`SettingValue(tag, default, isNeedReset, des)`） |
| 读取/写入 | `setting.py:265-297`（`InitLoadSetting` / `SaveSettingV` / `SaveSetting`，QSettings INI `tag/name`，缺省取默认 → 老配置兼容） |
| 路径 | `setting.py:363-395`：Windows → 相对 cwd 的 `data`；缓存 = `<SavePath>/cache`；日志 = `logs/` |
| 设置页绑定 | `setting_view.py:392-453` `_CreateSettingBindings()`（`BindCheck/BindRadio/BindSpin/BindLine`，`setting_binding.py`） |
| 回填 | `setting_view.py:566-579`（`InitSetting` → `_LoadSettingBindings`，`QSignalBlocker` 防误写） |
| 全局远端配置 | `global_config.py:160-236`（`Other/GlobalConfig`，`Ver` 比较后加载） |
| 配置备份 zip | `setting_view.py:128-137`（含 `config.ini`，新 Setting 自动纳入，无需另改） |

### 3.7 R4 MCP 调用链

`MainView.__init__` 末尾懒创建 `McpHost(self)`（失败只 Log）→ 绑 `settingView.mcpStatusProvider=host.GetStatusText`、`mcpSettingChanged=host.ApplySetting`；`MainView.Init` 末尾（`TaskCache().Init()` 后）`host.AutoStart()`；`MainView.Close()` 首行 `host.Stop()`（早于 `Server().Stop()`）。

`Setting.McpEnable=1` → `McpHost._StartServer`（`_ReadPort` 1024..65535 → `_EnsureToken` 首次 `secrets.token_urlsafe(32)` 存 `Setting.McpToken` → `_WarmTaskHttp` → `EmbeddedMcpServer.start`）。HTTP 在独立线程 `jm-mcp-http` 的 uvicorn asyncio loop，只绑 `127.0.0.1:<McpPort>`、路径 `/mcp`，`stateless_http=True`；`BearerAuthMiddleware` 对每个 HTTP 请求校验 `Authorization: Bearer <Setting.McpToken>`。

工具调用：MCP/AnyIO worker → `McpTools` → `McpBridge.Call(fn)`（`QObject.dispatch` 信号 → 主线程执行 → Future 回传）→ 主线程 `_RunRemote` 注册 `TaskHttp.AddHttpTask(Get*Req2, on_raw, cleanFlag="mcp:<uuid>")` → 工作线程等回调/超时；主线程 `register` 先查 `QtOwner().user.isLogin and token`。`start_download` 在主线程 `DownloadView.AddDownload(bookId, epsIds, isWaifu2x=False)`，其余工具只读。

设置页 `McpHost.ApplySetting` 经 200ms 单发 QTimer 防抖比较 `(enabled, port)`：同值不重启、改端口先停再启、禁用只停 HTTP（bridge 保留）、`Stop()` 后 `_stopped` 阻断再启动。每次状态变更（及 `UpdateMcpStatus`）刷新设置页状态/token/按钮。

## 4. R1–R10 实现要点与约束（源码证据）

### 4.1 R1：批量下载“获取信息”自动重试

现状（`src/view/download/download_some_view.py`）：
- 状态：`SomeItem`（25-31）`bookId,title,rowCount,st,epsLen`；`allBookInfo`、`loadingBook`、`completeNum`、`order`（47-51）。
- `Start()`（153-166）：`SetEnable(False)`；`loadingBook=[]`；`completeNum=0`；**只把 `epsLen<=0` 的书**放入 `loadingBook` 并计数；**连续调用 `StartGetBookInfo()` 恰好 3 次** → 固定 3 并发（无设置项）。已 `epsLen>0` 的书不重取，旧 `st` 不清。
- `StartGetBookInfo()`（177-197）：`completeNum<=0` → `SetEnable(True)`+`UpdateTotalLabel()` 返回；`loadingBook` 空 → return；`pop(0)`；若 `BookMgr` 已有且 `epsInfo` 非空 → 本地命中（减计数、写表、递归补位）；否则 `AddHttpTask(GetBookInfoReq2(bookId), OpenBookBack, bookId)`。
- `OpenBookBack(raw, bookId)`（199-227）：**先 `completeNum -= 1`**；`st==Ok` 再查 `BookMgr`：无书 → `Str.NotFoundBook`；无 `epsInfo` → `Str.SpaceEps`；否则写 `st=Ok/title/epsLen=len(epsInfo)`；非 Ok 直接 `item.st=st`；然后 `UpdateTable`+`StartGetBookInfo()`。`raw["st"]` 缺键会抛异常并被 `TaskHttp.HandlerTask` 吞掉 → `completeNum` 永不归零。
- `Clean()`（168-175）不清 `completeNum`、不取消在途任务；`SwitchCurrent` 带 `bookList` 时只 `Clean`+`AddBookInfo`，不 Start。`UpdateTotalLabel`（267-275）只按 `epsLen>0` 统计 `(suc/total)`；`Download()`（277-295）只处理 `epsLen>0`，`suc<=0` 静默 return。
- `GetBookInfoReq2`（`server/req.py:712-726`）：`GET {GlobalConfig.GetApiUrl()}/album/?lang=CN|TW&comicName=&id=<bookId>`；默认 API 域 `https://www.cdnbtd.cc`（`global_config.py:44-47,160-179`）；**`resetCnt=0`、`resetUrl=[]` → 实际只尝试 1 次，没有重试**（`server.py:250-286,292`）。处理器 `GetBookInfoReq2Handler`（`user_handler.py:610-643`）：HTTP≠200 或 JSON `code≠200` → `Status.Error`；解析异常 → `ParseError`；成功 → `BookMgr.UpdateBookInfo`。
- 失败状态值（`tools/str.py`、`tools/status.py`、`server/error.py:17-31`）：网络类 `1005 NetError`、`1021 TimeOut`、`1022 ConnectErr`、`1024 ResetErr`、`1034 DnsError`、`1035 EchError`、`1036 SNIError`、`1023 SSLErr`；`1003 Error`（HTTP 非 200 / API code≠200）；`1010 ParseError`；`1027 OfflineModel`；语义类 `1009 NotFoundBook`、`1031 SpaceEps`。全部可由 `Str.GetStr(st)` 显示（`Str.Reload` 有映射）；`1037 Resetting` 已有文案“正在重试”。

设计（**用户已确认 2026-12-20**；已实现 2026-12-20）：
1. **范围**：只改“获取信息”；不动下载逻辑。只重试失败项；**不重试** `NotFoundBook`/`SpaceEps`/`OfflineModel`；其余失败（网络/超时/DNS/TLS/解析/接口 `Status.Error`）可重试。
2. **轮次与间隔**：首轮处理全部 `epsLen<=0` 的号码；本轮全部有结果后，若仍有可重试失败项 → 等 1 秒 → 只重试这些失败项（第 1 次重试）→ 再等 2 秒 → 仍失败的重试（第 2 次）……**每次重试间隔比上次多加 1 秒**；默认每本最多 **2 轮重试**（首次 + 2 次重试 = 最多 3 次尝试）。重试轮数由设置项 `Setting.GetInfoRetryCount` 控制（`DownloadSetting` 分类，默认 2；0=不重试；设置页“下载与缓存”可调，无需重启）。
3. **状态显示**：重试等待/进行期间状态列显示 `正在重试 (r/max)`（`Str.Resetting` 已有“正在重试”文案 + 计数），最终失败保留最后错误状态；`(成功/总数)` 随成功数更新；期间 `SetEnable(False)`，结束/停止后 `SetEnable(True)`。
4. **并发**：保持 3 个槽位（每轮照旧先调 `StartGetBookInfo()` 3 次）；不 sleep，不卡界面。
5. **completeNum / 防串台**：用轮次计数/终态记账保证“重试调度后不会提前归零或提前 `SetEnable(True)`”；`Start`/`Clean`/`SwitchCurrent(bookList)` 用轮次 token 使旧回调/旧定时器失效并停掉 `QTimer`；`Clean()` 重置 `completeNum`/`loadingBook`/轮次；重开“获取信息”从第 1 轮重新计数。
6. 先例：`local_favorite_view.py:337-388` 的 `updateRetryMap`；`DownloadView` 的 1s `QTimer` 泵（`download_view.py:49-55`）。
7. **验证**：新增 `tests/test_download_some_retry.py`（unittest + offscreen + 伪造 `AddHttpTask`/`BookMgr`）覆盖：首轮全成功不重试；临时失败重试成功；重试耗尽停止；不可重试集合不重试；可配置轮数（含 0）；`Clean`/`SwitchCurrent`/重开不串台；状态列/总数/按钮。

实现（2026-12-20，impl-r1；verify-r1 独立验证；行号以工作区最终文件为准）：
- 常量（`download_some_view.py:26-34`）：`INFO_RETRY_INTERVAL_STEP_MS=1000`（实际等待 `基准×轮次`，即 1s、2s、…；测试 patch 小值）、`INFO_RETRY_MIN=0`、`INFO_RETRY_MAX=10`、`INFO_RETRY_DEFAULT=2`、`INFO_NO_RETRY_STATUS=(Str.NotFoundBook, Str.SpaceEps, Str.OfflineModel)`。
- `SomeItem` 新增 `retrying/retryRound/retryMax`；`UpdateTable`（`:143`）在 `retrying` 时显示 `Str.GetStr(Str.Resetting) + " (r/max)"`，否则显示 `Str.GetStr(st)`；`Start()`（`:185`）重置这些标记、读取 `Setting.GetInfoRetryCount.value`（夹 0..10）作 `_retryMax`。
- 新增状态：`_loadSeq`（批次令牌）、`_retryMax/_retryRound`、`_retryPending`、`_roundPending`（本轮已发未回数）、`_inflight`（在途 bookId 集合）、单发 `_retryTimer` + `_retryTimerToken`。`completeNum` 只在成功或终态失败（不可重试/重试耗尽）时减；重试等待/进行期间保持 >0。
- 流程：`StartGetBookInfo()`（`:296`）取队首；本地 `BookMgr` 命中直接成功；否则 `AddHttpTask(req.GetBookInfoReq2(bookId), partial(self.OpenBookBack, token=self._loadSeq), bookId)`。`OpenBookBack(raw, bookId, token=None)`（`:327`）：token 不匹配 / 重复 / 非在途 → 直接丢弃；成功 → 写 title/epsLen 并扣数；可重试失败 → `_retryPending.append`（暂不扣 completeNum）；不可重试 → 显错并扣数；`raw` 非 dict 或缺合法 `st` → 按 `Str.ParseError` 可重试；`Ok` 但 `BookMgr` 无数据/无章节 → `NotFoundBook`/`SpaceEps`。
- `_OnRoundDrained()`（`:264`）：本轮 `_roundPending==0` 且无排队后决策。还可重试且 `_retryRound < _retryMax` → `_retryRound += 1`、pending 项状态“正在重试 (r/max)”、`_retryTimer.start(1000×r)`；到点 `_OnRetryTimeout()`（`:247`）只把 `_retryPending` 重新入队并泵 3 次（保持 3 并发）。轮次耗尽 → pending 项转终态（扣 `completeNum`、恢复最后错误）、清零、`UpdateTotalLabel()`、`SetEnable(True)`；`completeNum` 不一致时有 Log.Warn 并归零兜底。
- `_CancelLoadTasks()`（`:230`）：`_loadSeq += 1`、停表、清 `loadingBook/completeBook/_retryPending/_inflight/_roundPending/completeNum`；`Start()` 与 `Clean()` 都调用。`Clean()` 另 `SetEnable(True)`；`SwitchCurrent(bookList)` 沿用 `Clean()+AddBookInfo()`；`AddBookInfo` 末尾补 `UpdateTotalLabel()`。
- 兼容：旧式 `OpenBookBack(raw, bookId)` 直接调用仍可用（token=None）；`Download()` 未改（仍只看 `epsLen>0`）。
- 设置：`setting.py` 的 `SettingValue` 增加可选 `minV/maxV` 与 `_ClampValue`（仅显式有界设置才夹取；无界设置行为/类型不变 → `IsForbidTag/IsForbidCategory/IsForbidTitle` 仍为 bool）；新增 `Setting.GetInfoRetryCount = SettingValue("DownloadSetting", 2, False, minV=0, maxV=10)`（`:188`）。
- 设置页：`setting_view.py` 新增 `InitDownloadRetrySection()`（`:130`；`__init__` 在 `_CreateSettingBindings()` 之前调用；在下载区末尾、备份区之前追加 `infoRetryFrame`：`infoRetryLabel`“获取信息失败重试次数” + `infoRetrySpin` WheelSpinBox 0..10 + tooltip），`_CreateSettingBindings` 加 `BindSpin(Setting.GetInfoRetryCount, self.infoRetrySpin)`；沿用既有即时保存/回填。文案为硬编码简体（与 `InitBackupSection` 一致，不参与多语言）；tooltip 说明“无需重启，下次点‘获取信息’时生效”。
- 测试：`tests/test_download_some_retry.py` 27 用例（unittest + offscreen，临时配置隔离，不联网）覆盖 §2.4；`[实跑]` `Ran 27 tests in ~2.3s OK`（lead 重跑确认）。
- 未做/已知限制：未做联网真机手测；`TaskHttp.HandlerTask` 在登出（`requestGeneration` 变化）时丢弃回调，极端情况仍可能停在禁用态（原有限制）；回调异常路径按 `ParseError` 处理且不重试。

### 4.2 R2：下载文件名可选加 JM 号

- 命名唯一落点：`DownloadItem.GetDownloadPath()`（`download_item.py:267-309`）+ `GetConvertPath()`（355-378）+ 358 行 `savePath.replace("original","waifu2x")` fallback。链路：`DownloadSomeView.Download` → `DownloadView.AddDownload` → `DownloadStatus.StartItemDownload` → `GetDownloadPath` → `TaskDownload` → `SaveDownloadPicture`。
- 现状格式：`<SavePath>/commies/` 下——`SaveNameType=0` → `<title>/{original,waifu2x}/<epsTitle>/0001.<ext>`；`1` → `[<author>]<title>/...`；`2` → `<author>/<title>/...`（无作者 `default/`）。章节内文件名 = 4 位序号（`curPreDownloadIndex+1`），落盘时按实际图片格式补扩展名（`GetPictureName`，`tool.py:638-646`）。**任何路径都没有 JM 号**（JM 只在 UI 文案：`book_info_view.py:323/378`、`download_view.py:547`、批量输入/输出）。
- `ToolUtil.GetCanSaveName`（`tool.py:486-488`）：删 `\ / : * ? " < > |` 等、去尾点空格，**截断到 83 字符**（`[:254//3-1]`）→ 建议 `[JM{bookId}] {title}` 前缀（拼完再 `GetCanSaveName`），避免被截掉。
- 兼容：`savePath` 已入 `download.db`（`download_db.py:90-105`），**之后不再重算** → 旧记录不受开关影响；不要改名/搬迁既有目录（续传依赖同路径）。`DelRecordingAndFile` 用 `commonpath` 校验（`download_view.py:565-581`）；NAS 上传用 `downloadInfo.savePath`（`nas_item.py:155`）；本地阅读靠导入下载目录，均不依赖固定书名。
- 加开关（详见 §3.6）：`Setting.SaveNameWithJM = SettingValue("DownloadSetting", 0, False)` → `setting_view._CreateSettingBindings()` 加 `BindCheck(...)` → 控件（代码追加或改 `ui/ui_setting_new.ui` 重生成）。
- 约束：三种 `SaveNameType` 与 `convertPath` 两段（272-305）抽同一 helper；`[JM{id}]` 前缀；只改书名目录、不动章节目录与图片名（`[设计/待确认]`）。

设计调研（design-r2，2026-12-20；**待用户确认**，未实现）：
- 唯一改动点：`DownloadItem.GetDownloadPath()`（`download_item.py:267-309`）。把 272-305 的三种 `SaveNameType` 分支抽成纯函数（如 `BuildBookDirName(title, author, bookId, saveNameType, withJM)`）；`GetDownloadPath` 用返回值同时拼 `commies/<bookDir>/original` 与 `commies/<bookDir>/waifu2x`（同时设 `savePath`/`convertPath`）；`GetConvertPath` 维持只读。附带：旧 fallback `savePath.replace("original","waifu2x")`（`:358`）有误替换隐患，建议顺手改 `os.path.join(os.path.dirname(self.savePath), "waifu2x")`。
- 候选命名（前缀拼在整段书名前，再 `GetCanSaveName`）：`[JM{bookId}] {title}`。`SaveNameType=0` → `commies/[JM{id}] 书名/{original,waifu2x}/章节/0001.jpg`；`=1` → `commies/[JM{id}] [作者]书名/...`（无作者同 0）；`=2` → `commies/{作者|default}/[JM{id}] 书名/...`；章节目录与图片名不动；waifu2x 兄弟目录自动跟随同一书名目录。
- 设置：`Setting.SaveNameWithJM = SettingValue("DownloadSetting", 0, False)`（默认 0=关，即时生效）；设置页放在 `frame_15` 的 `verticalLayout_19` 末尾（`saveNameButton2` 之后），用动态追加 `QCheckBox` + `BindCheck`（不改 .ui；文案硬编码简体，同 `InitBackupSection` 先例）。
- 兼容：`savePath/convertPath` 入 DB 后不重算 → 旧记录/旧目录不受开关影响；开关只影响之后第一次算路径的新任务。多章节书导入本地阅读时书架标题取书名目录 basename，会带 `[JMxxx] ` 前缀（`task_local.py:363`）；NAS 远端目录/zip 名仍用原 `title`（`nas_item.py:165-177`）不变。
- 风险：同名不同 bookId 的旧目录（无前缀）可能串书；开开关后分目录；“长书名比关时少约 11 字”；书名本身含 `[JM...]` 只做拼接；前缀以 `[` 开头，Default/AuthorAndTitle 分支避开 Windows 保留名（AuthorDir 的 author 既有风险不变）。
- 待用户确认（4 问）：① 加在哪层（建议仅书名目录）；② 格式（建议 `[JM{id}] {title}` 前缀）；③ 默认开关（建议默认关）；④ 旧目录是否迁移（建议不改名、不迁移）。附带确认：本地阅读书架标题保持带前缀、NAS 远端目录不变。

**用户确认（2026-12-21，ask_user_question）**：① 仅书名目录（章节/图片文件名不动）；② 格式 `[JM{bookId}] {title}`；③ **默认开**；④ 现在**不迁移**旧目录/旧记录，但用户说“之后…需要你帮我重新整理一下现有下载的本子，你可以把这个加到计划里面去” → 记为 §5 的 R2-后续，本次不做；⑤ 附带：**NAS 远端目录/zip 名也加 JM 号**；**本地书架标题保留 JM 前缀**（多章节书取书名目录 basename，默认开启后自然带前缀 → 不改代码，只验证）。
- **补充确认（2026-12-21 21:01）**：NAS 章节 zip 不加 JM（`dir_index==1` 时目录下仍是 `第01话.zip`，只有书名目录和整本 zip 名带 JM）；NAS 书名只用 `[JM{id}] 书名`，不跟随 SaveNameType、不加作者。
R2 实现约定（2026-12-21；随后已实现，见下）：
- `Setting.SaveNameWithJM = SettingValue("DownloadSetting", 1, False)`（**默认 1=开**，即时生效）；设置页 `frame_15` 的 `verticalLayout_19` 中 `saveNameButton2` 之后动态追加 `QCheckBox`（如 `saveNameWithJMBox`，文案“下载目录名带 JM 号（如 [JM422866] 作品名）”）+ `BindCheck`；不改 `.ui`。
- `download_item.py` 抽模块级纯函数（如 `BuildBookDirName(title, author, bookId, saveNameType, withJM)`）：`withJM=False` 必须与旧结果逐字一致；`withJM=True`：=0 `[JM{id}] 书名`、=1 `[JM{id}] [作者]书名`（无作者同 0）、=2 `作者|default/[JM{id}] 书名`；拼完再 `GetCanSaveName`（≤83，前缀在最前）；章节目录与图片名不变。
- `GetDownloadPath` 在路径为空时计算（同时设 `savePath`/`convertPath`）；若 `savePath` 已有（旧记录）而 `convertPath` 空 → 由 `os.path.dirname(savePath)/waifu2x` 推导（不重新按新开关拼，旧记录不串目录）；`GetConvertPath` fallback 改 `os.path.join(os.path.dirname(self.savePath), "waifu2x")`。
- `nas_item.py:165-177`：`bookName = [JM{id}] 书名`（遵循 SaveNameWithJM；**不加作者**，NAS 原命名一直只用 title）；`desPath=cache/zip/<bookName>`；book 级 zip/cbz 名 `<bookName>.zip`/`<bookName>_<idx+1>.zip`；`dir_index==1` 的远端书名目录 `<bookName>/`、其中章节 zip 仍 `<epsTitle>.zip`；`dir_index==0/2` 的 `upPath` 规则不变；关开关时与旧名逐字一致。
- 本地书架：`task_local.py:363` 多章节书标题取 basename（带 `[JM...] `）；不改展示逻辑，用临时目录测试确认。

实现（2026-12-21，impl-r1；verify-r1 独立验证）：
- `setting.py:186`：`SaveNameWithJM = SettingValue("DownloadSetting", 1, False)`（默认 1=开，无 min/max）。
- `download_item.py:16`：模块级纯函数 `BuildBookDirName(title, author, bookId, saveNameType, withJM=False)`。`withJM=False` 与旧输出逐字一致；`withJM=True` 先拼 `[JM{bookId}] ` 再 `GetCanSaveName`（≤83 字符），前缀不会被截掉：=0 `[JM{id}] 书名`、=1 有作者 `[JM{id}] [作者]书名`（无作者同 0）、=2 `作者|default/[JM{id}] 书名`；空/非法标题开启时得 `[JM{id}]`（不丢前缀）。
- `GetDownloadPath`（`:296`）：`savePath` 为空时用 helper 一次算 `commies/<bookDir>/original` 与 `.../waifu2x`（同一书名目录）；旧记录 `savePath` 已有而 `convertPath` 空 → `os.path.join(os.path.dirname(savePath), "waifu2x")` 推导（不按当前开关重拼）；已有路径不覆盖。`GetConvertPath`（`:364`）fallback 改为 `dirname(savePath)/waifu2x`（修复书名含 `original` 被误替换），且只要 `savePath` 存在（即使 `Setting.SavePath` 为空）就能推导。
- `setting_view.py:169`：`InitSaveNameWithJMOption()`（`__init__` 在 `:48` 调）→ `frame_15.verticalLayout_19` 中 `saveNameButton2` 之后加 `QCheckBox` `saveNameWithJMBox`（文案“下载目录名带 JM 号（如 [JM422866] 作品名）”，tooltip 说明仅书名目录/默认开可关/旧目录旧记录不变）；`_CreateSettingBindings`（`:467`）加 `BindCheck(Setting.SaveNameWithJM, self.saveNameWithJMBox)`；复用 InitSetting 回填/即时保存/持久化；未改 .ui。
- `nas_item.py:126` `GetNextParams`：`withJM = bool(Setting.SaveNameWithJM.value)`；开时 `bookName = BuildBookDirName(title, "", bookId, Default, True)`（只用书名、不加作者、不跟随 SaveNameType）；关时严格旧 `GetCanSaveName(title)`（空书名不回退 bookId）。`desPath = cache/zip/<bookName>`；整本 zip/cbz 为 `<bookName>.zip` 或 `<bookName>_<idx+1>.zip`；`dir_index==1` 的 `upPath = nasInfo.path + "/" + bookName + "/"`，其内章节 zip 仍 `<epsTitle>.zip`（不加 JM）；`dir_index==0/2` 的 upPath 不变；cbz 仍 `.zip→.cbz`。
- 本地阅读：生产代码未改；`TaskLocal.ParseBookInfoByDirRecursion` 对 `<tmp>/[JM123] 书名/第1话|第2话/...` 返回 `title == "[JM123] 书名"`（单章节目录仍取章节目录名，原行为）；见 `tests/test_download_name_jm.py` 的 `LocalReadJMNameTest`。
- 测试：新增 `tests/test_download_name_jm.py` 21 用例（helper 3 模式×作者×开关矩阵且与旧逻辑逐字对比、非法字符/超长/空标题、`GetDownloadPath`/`GetConvertPath`、旧记录不重算、设置默认开/旧配置/持久化、设置页 checkbox 绑定/回填/重开/R1 控件、NAS 3 dir_index×开/关×首章/非首章×zip/cbz 24 组、本地阅读标题）；`[实跑]` 全套 `Ran 48 tests OK`（27 R1 + 21 R2，约 2.6s）。
- 用户确认过的旧目录策略：本次**不迁移、不改名**；旧本子以后另做整理（见 §5 R2-后续）。

### 4.3 R3：下载后 EPUB 导出（每章一本，原图+超分双版本）

**状态：已实现-待验证**（2026-12-21：impl-r3 实现；verify-r1 独立验证 PASS，B1/B2 回修后复验 PASS；`Ran 116 tests OK`；**真机手测待做**）。

#### 用户确认（2026-12-21）
- 触发：**自动 + 右键手动**；下载页右键 `导出 EPUB（每章）` 可导旧书/重导。
- 自动开关：**默认开** `Setting.EpubAutoAfterDownload = SettingValue("DownloadSetting", 1, False)`（即时生效）。
- 粒度：**每章一本 EPUB**；来源自定义原话 **“原图和超分之后的各一份”** → 每章两个 EPUB：**原图版** + **超分版**（`_超分`）。
- 输出：`书目录下 epub/ 子目录`（用户先选“书目录内同名”，二次确认选 `epub/` 子目录）。
- 自动时机：**逐章即导**（该章下载完→原图版；该章超分完→超分版；不等整本）；超分未开/未完成/失败时**先只导原图版，之后超分完成再自动补导超分版**，不主动启动超分。
- 图片策略：**智能保留**（见下）；原图版只读 `original/`，超分版只读 `waifu2x/`。
- 元数据：**不额外联网**；封面：**不用书封面，直接用本章第一页**（超分版用超分第一页）；标题 `<书名> - <章名>`（超分版加“（超分）”）。
- 版式：**可重排单页 + 从右往左**。
- 已存在同名：**直接覆盖**（同目录临时文件 + `os.replace` 原子；被占用提示关闭阅读器后重试，旧文件保留）。
- 失败：**不影响下载状态，只弹提示**；自动成功静默（只写日志）、自动失败提示，手动开始+汇总提示。
- 范围：**只导已下载完成章节；缺图/坏图/空章跳过并提示，整本无有效图才报错**。
- 旧书：**不自动，旧书右键手动导**（重启后不自动补导）。

#### 文件布局与命名
```
commies/[JM422866] 作品名/
  original/第1话/0001.jpg ...
  waifu2x/第1话/0001.jpg ...
  epub/
    [JM422866] 作品名 - 第1话.epub        ← 原图版（读 original/）
    [JM422866] 作品名 - 第1话_超分.epub   ← 超分版（读 waifu2x/）
```
- 文件名 = `<书目录 basename> - <safe(epsTitle)>[_超分].epub`；书目录 basename 跟 `SaveNameWithJM`（默认带 `[JM…]`）；epsTitle 空/非法 → `第{epsId+1}话`；**分别对书名/章名 `GetCanSaveName` 后再拼**（不要对整串做 83 字截断，否则会切掉章名）；`_超分` 在截断后加；重名/过长须有保护（追加 `({epsId+1})` 或总长预算，Windows 260 路径限制）；正常输入下则是上面格式。书名目录 basename 为空时回退 `GetCanSaveName(task.title)` 或 bookId。
- 为什么 `epub/`：`DelRecordingAndFile`（`download_view.py:554-585`）删书目录时一并清理；`ClickOpenFilePath`（`:403`）看得见；本地阅读 `TaskLocal.ParseBookInfoByDirRecursion2`（`task_local.py:378-414`）只认图片/zip/cbz，忽略 `epub/`；NAS 按 `original/<eps>` 打包（`nas_item.py:154,161`）不受影响。**别放 `original/<章>/` / `waifu2x/<章>/`**：`TaskUpload.MakeZipFile`（`task_upload.py:191-197`）会 `os.scandir` 所有文件进 NAS 章 zip。

#### 自动触发点（不能用整本 Success 判章）
- 原图版：`DownloadStatus.DownloadCompleteCallBack` Ok 分支（`download_status.py:235-249`）**和** `DownloadStCallBack` 的 `st == Str.Cache` 分支（`:207-215`）——`DownloadSucCallBack()` 前保存 `epsId = task.curDownloadEpsId`，调用并 `SetNewStatus/UpdateTaskDB` 后查该章 `info.isDownloadComplete()` 首达 true → `_OnEpsProgress(task, epsId)`。两处都要挂（命中缓存图片走 Cache 分支）。
- 超分版：`DownloadStatus.AddItemConvertBack` 的 `st == Status.Ok` 分支（`:277-296`）——`ConvertSucCallBack(tick)` 前保存 `epsId = task.curConvertEpsId`，调用后查该章 `info.isConvertComplete()` 首达 true **且** `waifu2x/<safe epsTitle>/0001..picCnt` 齐全 → 排队 `_超分`。不要看 `newState == ConvertSuccess`（那只在全书所有章转换完才来）。
- `_OnEpsProgress(task, epsId)`：GUI 线程；`Setting.EpubAutoAfterDownload` 为 0 则 return；`info.isDownloadComplete()`→原图版；`info.isConvertComplete()`→超分版；`SkipCurEps` 的空章不导（已从 epsIds 移除）；重启 `LoadDownload`/`RepairData` 不挂钩 → 旧书不自动导，补下载新章只导新章。
- 去重：排队 key=`(bookId, epsId, variant)`（original / waifu2x）；`TaskEpub` 的 active 集合在 GUI 线程入队时置；运行中再次触发可记 rerun 或忽略；自动导若已有输出可跳过（manual 强制覆盖）。

#### 手动入口
- `DownloadView.SelectMenu`（`download_view.py:292-384`）新增 `导出 EPUB（每章）`：单选区（`:344-371`）与多选区（`:372-377`）都可显示并遍历 selectedRows；对每个 `bookId` 的 `sorted(task.epsIds, key=int)`：`info.isDownloadComplete()` → 原图版；`info.isConvertComplete()` 且 `waifu2x` 该章图齐全 → 超分版；未完成章跳过；**不触发下载/超分**。全部直接覆盖已有同名 EPUB。
- 提示：开始 “已开始导出 EPUB：原图 a 章、超分 b 章”；全部完成汇总 “EPUB 导出完成（原图 a / 超分 b）”；没有可导的 → “没有可导出的已完成章节”；失败 `ShowErrOne`（`QtOwner().ShowErrOne` 主线程）。自动成功 `Log.Info`、自动失败 `ShowErrOne`；手动有开始+汇总 `ShowMsg`。

#### EPUB 内容与结构（EPUB 3.0 + NCX；每章一本）
- `mimetype` 必须是 ZIP 第一条 `ZIP_STORED`、内容恰为 `application/epub+zip`（20 字节）、无 extra；然后 `META-INF/container.xml` → `OEBPS/content.opf`；`nav.xhtml`（`properties="nav"`）+ `toc.ncx`；`style.css`；`text/page-0001.xhtml`…；`images/p0001.<ext>`…（ZIP 内路径全 ASCII 且全局唯一）。
- `content.opf` version 3.0：`dc:identifier` = `urn:jmcomic:{bookId}:{epsId}`（超分版 `:waifu2x`）；`dc:title` = `<书名> - <章名>`（超分版加“（超分）”）；`dc:creator` 有则加（`task.author` / BookMgr author）；`dc:language` = `zh-CN`；`dc:description`/`dc:subject` 仅当本轮内存 `BookMgr` 有（无网络请求）；`dcterms:modified` UTC `YYYY-MM-DDTHH:MM:SSZ`（必需）；manifest 每项文件必须存在；spine `page-progression-direction="rtl" toc="ncx"`。
- **封面 = 本章第一页**：不加额外 cover.xhtml；第一张图片 manifest 加 `properties="cover-image"`（+ 兼容 `<meta name="cover" content="..."/>`），spine 第一项就是第一页；超分版用超分第 1 页。
- 每页一个 XHTML（可重排，`page-progression-direction="rtl"`），`<img>` 指向 `../images/...`；CSS 置 `html,body{margin:0;padding:0}` `img{display:block;width:100%;height:auto;margin:0 auto}`；`nav.xhtml`/`toc.ncx` 单章一条：章名 → 第一页。
- XML 文本必须转义（`& < >` 等）并剔除 XML 1.0 非法控制字符（标题/作者/简介可能含）；用 `xml.etree.ElementTree` 自检每个 XML 可解析。
- 图片 **智能保留**：普通 JPG（无旋转 EXIF）与不透明静态 PNG（RGB/L 且无 tRNS）原样直通（字节不变，不改源文件）；静态 GIF 保留；其余 → JPEG（quality=90，`ImageOps.exif_transpose` 转正、丢 EXIF，动图取首帧，透明白底合成）：含旋转 EXIF 的 JPEG；带透明信息的 PNG（RGBA/LA/PA/P、RGB/L+tRNS）；WebP/JXL/AVIF/BMP/APNG。`im.load()`/坏图/`MAX_IMAGE_PIXELS` 失败 → 跳过并记 warning。JXL/AVIF 需先 import `pillow_jxl` / `pillow_avif`（照 `tool.py:584-589`）。只读源目录，**绝不改原图**。
- 原子写：目标同目录 `.part-<uuid>` → `zipfile` close → `os.replace`；`finally` 清临时；失败旧 EPUB 原样保留。被阅读器占用时 `os.replace` 抛 `PermissionError` → 提示 “EPUB 文件被占用，请关闭阅读器后重试”（旧文件保留）。
- 缺图/坏图/空章：跳过并记 warnings；**该章无有效图片** → 报错（不建目标）。**超分版要求该章 `waifu2x` 图齐全**，不完整不自动导（可记日志）；原图版按跳过规则。

#### 线程 / 设置 / 建议接口
- 新 `src/tools/epub_export.py`（纯 Python，无 Qt，可单测）：如 `BuildEpub(imagePaths, outPath, *, title, chapterTitle, bookId, epsId, variant, author="", description="", tags=None, ...) -> EpubResult`；辅助 `ListChapterImages(root, epsTitle, picCnt) -> [abs paths]`、`BuildEpubPath(savePath, epsTitle, epsId, variant)`、`HasCompleteChapterImages(root, epsTitle, picCnt)`；`EpubResult(path, pages, converted, skipped, warnings, size)`。实现者可按此调整命名，但要在本节「实现」回填实际签名。
- 新 `src/task/task_epub.py`（照 `TaskUpload`：`TaskBase` + `threading.Thread` + `Queue`；`qt_task.py:18-34` `QtTaskQObject` 加 `epubBack = Signal(int, int, str)` 及 `QtTaskBase.AddEpubTask(...)`）。单个后台 worker 串行队列；主线程建不可变快照（图片绝对路径、outPath、元数据），worker 只读快照/文件，**不碰 DownloadItem/BookMgr/Setting/QtOwner**；信号回主线程提示；`TaskEpub.Stop()` 挂 `main_view.Close()`（`:534-549`）；每页检查 stop；去重 key。
- `Setting.EpubAutoAfterDownload` 默认 1；设置页在 `frame_15.verticalLayout_19` 的 `saveNameWithJMBox` 后加 QCheckBox（照 `InitSaveNameWithJMOption` 先例，动态控件/`BindCheck`），文案含“下载完成后自动导出 EPUB（每章一本，原图与超分各一份）”；tooltip 说明逐章即导、`epub/` 子目录、旧书不自动补导可右键；不改 .ui。菜单文案可用 `Str` 新枚举（补 `InitText` 默认中文）或硬编码中文（同设置页新控件先例）；不要求改 .ts。
- 测试 `tests/test_epub_export.py`（unittest + offscreen + 临时目录，Pillow 造最小图）：mimetype 首条/STORED/20 字节；container/opf/nav/ncx/xhtml 可解析；id/title/creator/language/RTL/toc 断言；每页 XHTML 与图片数量/顺序；智能保留 JPG/PNG + 转换 WebP/动图首帧 + 坏图/缺图/空章；每章两版命名、`epub/` 路径、超分版缺失不导；钩子 `_OnEpsProgress`/直接 `DownloadStatus` 触发（mock `TaskEpub`）覆盖两个 DownloadSuc 调用点与 Convert 回调；`EpubAutoAfterDownload` 默认 1/关；手动 `ClickExportEpub`；覆盖与失败不改下载状态；Windows 占用或 mock `os.replace` 抛错旧文件保留；源图 sha256 不变；无 BookMgr/无封面仍合法；旧书不自动。

#### 待办 / 边界
- 不做（MVP 外）：固定版式 FXL、整本合并 EPUB、独立输出目录、联网补元数据、自动启动超分、进度条/取消按钮、旧书启动补导、导出历史 DB。
- 既有边界：`TaskLocal.ParseBookInfoByDirRecursion2` 忽略 `epub/` 需测试确认；`epub/` 与 `original/` 不受 NAS 影响；`DelRecordingAndFile` 会一起删 EPUB（用户已知，符合“书目录内”）；大章节转码耗时在后台串行，无进度条。
- 实际规模：生产 1004 行（`epub_export.py` 751 + `task_epub.py` 253）+ 新增测试 2905 行（68 用例）；1 个实现子智能体 + 1 个独立验证（初审 + 回修复验）。

实现（2026-12-21，impl-r3；verify-r1 独立验证 + 回修；行号以最终工作区为准）：
- 新增 `src/tools/epub_export.py`（751 行，纯 Python 无 Qt）：`EpubExportMeta`（:85，`Build(imagePaths, outPath, missingPages=..., cancel_check=...)`）、`EpubResult`（:73）、`EpubExportError`（:60）/`EpubExportCancelled`（:68）、`BuildEpub`（:630）、`BuildEpubPath`（:228）、`ScanChapterImages`（:294）、`ListChapterImages`（:338）、`HasCompleteChapterImages`（:343）、`SafeName`（:135，与 `ToolUtil.GetCanSaveName` 逐字一致，含反斜杠）、`CleanXmlText`/`EscapeXml`（:116/:123）、`BuildEpubIdentifier`（:159：`urn:jmcomic:{bookId}:{epsId}[:waifu2x]`）、`GetEpubDir`（:177）。EPUB3 + NCX：mimetype 首条 STORED 20 字节；每页 XHTML（`dir="rtl"`）+ `style.css` + nav/NCX 单章一条；OPF 的 `dc:title/creator/description/subject`、`dcterms:modified`（UTC）、首图 `cover-image` + `meta name="cover"`；同目录 `.part-<uuid>` + `os.replace` 原子写，占用 → “EPUB 文件被占用，请关闭阅读器后重试”（旧文件保留）；缺图/坏图跳过并记 warnings，全无效报错不建目标。
- 命名：`BuildEpubPath` → `<书目录>/epub/<书名目录 basename> - <safe(epsTitle)>[_超分].epub`（书名空回退 bookTitle→bookId→JMComic；章名空/清洗后空 → `第{epsId+1}话`）；`_FileNameBudget`（:185）按 Windows MAX_PATH 预算收缩书名/章名、`_超分` 最后加；同名文件已有别的 `dc:identifier` → 追加 ` ({epsId+1})`，再冲突继续编号（`:253-270`）。
- 图片：`_ProcessChapterImage`（:395）智能保留策略见上；`_FlattenToRGB`（:377）把 RGBA/LA/PA/P 及 RGB/L tRNS 白底合成（B2 回修：`hasAlpha` 纳入 `"transparency" in im.info`）；`_LoadImagePlugins` 尝试 `pillow_jxl`/`pillow_avif`；`_ReadEpubIdentifier`（:215）只读已有目标以判定重名冲突。
- 后台队列：新增 `src/task/task_epub.py`（253 行，照 TaskUpload）：`QtEpubTask`（:28）、`TaskEpub(TaskBase, QtTaskBase)`（:48，单 worker 串行 Queue，`thread.start()`，连接 `taskObj.epubBack`）、`AddEpubTask`（:65；入队复制 tuple 快照、默认 `dedupeKey=(bookId,epsId,variant)`、`_activeKeys` 判重返回 0、`overwrite=False` 且目标已存在则跳过）、`IsKeyActive`（:139）、`IsBusy`（:143）、`Stop`（:147，置 `_stopEvent` + 哨兵，逐页检查取消）、`Cancel(cleanFlag)`（:152）、`Run`（:173）、`_RunTask`（:191，调 `meta.Build`）、`_FinishTask`（:228，先释 key 再 `epubBack.emit`）、`HandlerTask`（:239，主线程回调并捕获异常，worker 不受影响）；`QtTaskQObject.epubBack = Signal(int, int, str)`（`qt_task.py:28`）、`QtTaskBase.AddEpubTask`（`:141`）；`main_view.Close()` 调 `TaskEpub().Stop()`（`:546`）。
- 钩子（`download_status.py`）：`_OnEpsProgress`（:326）在自动开关开时，若 `info.isDownloadComplete()` → 排队原图版；若 `info.isConvertComplete()` 且 `_HasWaifu2xImages`（:368）→ 排队超分版（对称：超分完成时若原图版满足且未导会补导）；`DownloadCompleteCallBack` Ok 分支（:256-268）与 `DownloadStCallBack` 的 `st == Str.Cache` 分支（:220-230）都先存 `epsId=task.curDownloadEpsId` 再调 `DownloadSucCallBack`，记 DB/状态后触发；`AddItemConvertBack` Ok 分支（:304-318）存 `curConvertEpsId` 后触发；空章（从 epsIds 移除）不导；重启 `LoadDownload`/`RepairData` 不挂钩。
- `_QueueEpubExport`（:407）：GUI 线程 `ScanChapterImages` + `_BuildEpubMeta`（:381，`BookMgr().GetBook` 本轮内存信息，不联网）+ `BuildEpubPath`；`auto=True` 已有同名输出则 `Log.Info` 跳过；`TaskEpub().AddEpubTask(..., auto=..., overwrite=not auto, ...)`；自动回调 `_OnAutoEpubBack`（:463：Ok 只 `Log.Info`，失败 `ShowErrOne`）；手动批量 `_OnManualEpubBack`（:473：累计 okOriginal/okWaifu/failed，失败逐条 `ShowErrOne`，全部完成且至少一个成功才 `ShowMsg("EPUB 导出完成（原图 a / 超分 b）")`）。
- 手动入口：`download_view.SelectMenu`（:293）加 `exportEpubAction = QAction("导出 EPUB（每章）")`（:329），`menu.addAction`（:385，单选/多选都对已选书显示）；`ClickExportEpub`（:468）遍历选中 bookId → 每书 `sorted(task.epsIds, key=int)` → 已完成章原图版；`isConvertComplete()` 且 waifu2x 图齐 → 超分版；未完成跳过、不触发下载/超分；`overwrite=True`；开始提示 “已开始导出 EPUB：原图 a 章、超分 b 章”，无可导 → “没有可导出的已完成章节”，全部活跃/失败 → “EPUB 正在导出中，请稍候”/“未能创建导出任务”；逐条失败 `ShowErrOne`，至少成功才汇总。
- 设置/UI：`setting.py:196` `EpubAutoAfterDownload = SettingValue("DownloadSetting", 1, False)`（默认开、即时生效；旧配置缺 key 取默认 1）；`setting_view.py:190` `InitEpubAutoAfterDownloadOption()`（`__init__` :50 调用）在 `frame_15.verticalLayout_19` 的 `saveNameWithJMBox` 后加 `epubAutoBox`（QCheckBox，文案“下载完成后自动导出 EPUB（每章一本，原图与超分各一份）”，tooltip 说明逐章即导/epub 子目录/旧书手动）；`_CreateSettingBindings`（:491）`BindCheck`；未改 .ui 与 Str（硬编码中文，同备份区/`saveNameWithJMBox` 先例）。
- 测试：`tests/test_epub_export.py` 40 用例 + `tests/test_epub_integration.py` 28 用例（共 68；`tests/test_download_name_jm.py` 仅断言设置项数 5→6）。`[实跑]` 全套 `Ran 116 tests in ~5.0s OK`（lead 复跑 exit 0）。verify-r1 独立验证：全量 116 tests；结构 591 checks；图片 126 checks；命名/越界 93 checks；自动/手动钩子 120 checks；TaskEpub 真实线程 92 checks；设置/设置页 70 checks；右键菜单 10 checks；全部 0 失败；compileall/import/diff 通过。**非阻塞观察**：极深目录（bookDir ≥215）文件名预算下限 40 可能使总路径略超 259；不透明 P PNG 转 JPEG；`Stop()` 后复用 `TaskEpub` 会永久 active（正常只应用退出时 Stop）；未做 epubcheck/calibre 或真实阅读器渲染、未做真实鼠标/联网/NAS。
- 回修（verify-r1 发现，impl-r3 已修并复验 PASS）：B1 `_ILLEGAL_FS_RE` 原正则漏匹配 `\`（`SafeName("a\b")` 未清洗，含 `\` 的章名可建嵌套目录/越界）；改为 raw 正则 `re.compile(r'[\\/:*?"<>|\0\t\r\n]')`（:48），与 `ToolUtil.GetCanSaveName` 一致并加越界/可读测试。B2 RGB/L+tRNS PNG 透明被吞（原中心 254,0,0）；`_FlattenToRGB` 的 `hasAlpha` 纳入 `"transparency" in im.info` 后为白底 255,255,255。回修复验：116 tests OK；naming 93/0、images 126/0、structure 591/0。

### 4.4 R4：本机 MCP 服务（2026-12-22 已实现-待验证；规格 `docs/moonly/R4_MCP_SPEC.md`）

#### 用户确认与目标（2026-12-22）
- 用户确认开工并完成 R4 验收：原话见 m01419“确认开工（这次我回复你之后你先继续推进，我去上班了，等我上班回来验收一下，你做完之后给我汇报一下你做了些什么就好了）”。
- 已确认方向：in-process（MCP 跑在 JMComic-qt GUI 进程内，共享登录态/BookMgr/下载队列）；只监听 `127.0.0.1`；默认关闭，设置页手动启用；启用时首次生成随机 token 存 config.ini；Streamable HTTP（`mcp==2.4.0`）；10 个工具中只有 `start_download` 是写操作；远程工具都要求已登录；不做删除/暂停/超分/发评论/收藏/签到/改设置/NAS/弹窗。默认端口 18765、评论按书、`chapters` 用 0-based `epsInfo` key。
- DSH 接入：用户主要想让本机 DSH 直接使用本 MCP（同机）。方案是安装配置型 bundle `integrations/dsh/jmcomic-mcp/`，用 `${credential:JMCOMIC_MCP_TOKEN}` 引用 DSH 凭据；实际安装/实测状态见下「DSH 接入」与 §7。
- 非目标：不把协议逻辑写进 `view/`；不加独立进程/CLI；不对非回环地址开放；不改 R1–R3 的行为。

#### 工具与安全边界（契约 `R4_MCP_SPEC.md` §3/§4）
- 10 个工具（DSH 中名为 `mcp__jmcomic__<name>`）：`get_status`、`search`、`list_categories`、`search_category`、`get_book`、`get_book_comments`、`start_download`、`get_downloads`、`list_local_library`、`get_settings`。统一信封：成功 `{ok:true,data:...}`，失败 `{ok:false,error:{code,message}}`（上游失败另带 `upstream_status`）。
- 错误码：`NOT_LOGGED_IN`、`INVALID_ARGUMENT`、`NOT_CONFIGURED`、`UPSTREAM_TIMEOUT`、`UPSTREAM_ERROR`、`TIMEOUT`、`MCP_STOPPING`、`INTERNAL_ERROR`。上游 `st==1001` 才算成功；`Get*Req2` 经 TaskHttp 必须带超时（登出后回调会被静默丢弃）。
- 安全：`get_settings` 仅白名单 `SavePath,SaveNameType,SaveNameWithJM,EpubAutoAfterDownload,DownloadAuto,MultiNum,IsSkipPic,IsReDownload,Language,ThemeIndex,ProxySelectIndex,ProxyImgSelectIndex,AutoLogin` + 路径（save/config/state/data/cache/log），不含 Password/UserId/HttpProxy/Sock5Proxy/McpToken 等；`get_status` 只给 `token_present`（登录 token 是否存在），不返回 token；`McpToken` 绝不进工具返回/日志/错误消息。只绑 `127.0.0.1`；Host/Origin 由 mcp SDK 校验；Bearer 用 `hmac.compare_digest`，空 token 拒绝。`start_download` 只入队不等待；校验登录、SavePath、章节 key，不能改超分等设置。
- 行为要点：`search`/`search_category` 返回 `total,page,count,books[]`；`get_book` 返回 tags/works/actors/related/chapters（`index` 0-based、`number=index+1`、`eps_id`、`name/title/sort`）与 `single_chapter`；`get_book_comments` 返回 `comments[].replies`（只按书评论）；`get_downloads` 快照含 status/status_text/convert_*/progress/speed/save_path/convert_path/tick/chapters；active 以 task 对象在 `downloadList/downloadingList/convertList/convertingList` 判断；`list_local_library` 用 `localReadView.db` 或 `LocalReadDb()`；`start_download` 成功后 `state=queued`，`chapters_in_task` 是入队后 `task.epsIds` 全量（可能含该书已在队列里的旧章节）。

#### 实现（2026-12-22；impl-r4-core2 + impl-r4-ui；行号以最终工作区为准）
- 新 `src/server/mcp/__init__.py`（6 行）。
- `src/server/mcp/bridge.py`（145 行）：`McpError`(14)/`McpClosedError`(18)/`McpTimeoutError`(22)/`McpBridge`(26)。主线程构造；`Call(fn,*args,timeout=...)`(64) 同线程直调、跨线程经 `dispatch=Signal(object)` 回主线程并等 future；`Close()`(102) 立即 fail pending、幂等；额外 `closed_event`/`pending_count` 供 `_WaitFuture` 0.2s 轮询感知停止（在途上游不用等满 20s）。
- `src/server/mcp/server.py`（254 行）：`BearerAuthMiddleware`(34) 纯 ASGI；`PickFreePort`(79)、`EnsurePortAvailable`(86)；`EmbeddedMcpServer`(100) — 每次 `start`(149) 调 `server.streamable_http_app(...)`（session manager 只能 run 一次）+ 挂中间件 + `uvicorn`（log_level warning / access_log False / timeout_graceful_shutdown=5）在守护线程 `jm-mcp-http`；等 `http.started` 默认 15s；`stop`(225) join 3s→force_exit→2s，幂等可重启；仅允许 host=`127.0.0.1`。
- `src/server/mcp/host.py`（273 行）：`McpHost`(27)（owner/parent）。`DEBOUNCE_MS=200`；`AutoStart`(74)、`ApplySetting`(90)、`Stop`(99)、`GetStatusText`(120)、`_ApplyNow`(131)、`_EnsureToken`(168)、`_StartServer`(191)、`_GetServerInfo`(238)、`_NotifyStatus`(259)。启动失败不抛、保留 `McpEnable=1` 并显示“启动失败：…”；首次 token 用 `secrets.token_urlsafe(32)`，写后读回校验；`Stop` 后 `_stopped` 阻断 AutoStart/ApplySetting 再启动；`_WarmTaskHttp` 预热 TaskHttp。
- `src/server/mcp/tools.py`（1067 行）：`McpToolError`(63)、`runtime=McpRuntime()`、`McpToolContext`(116)；`_BridgeCall`(315)、`_WaitFuture`(327)、`_RunRemote`(353)、`_RequireOk`(397)；序列化 `_BookSummary`(418)、`_BookDetail`(430)、`_CommentDict`(481)、`_DownloadSnapshot`(525)、`_LocalBookSnapshot`(582)；`_Execute`(632) 包统一信封；`McpTools`(647) 10 组公开+impl；`create_mcp_server`(1016) 注册 10 个 `@mcp.tool`（中文描述；`SERVER_NAME='jmcomic'`、`SERVER_VERSION='1.0.0'`）。
- 集成改动：`src/config/setting.py:198-202` 新 `McpEnable`(0)/`McpPort`(18765,min 1024,max 65535)/`McpToken`(""); `src/requirements.txt`/`_nosr`/`_macos` 加 `mcp==2.4.0`（win7 未加）；`src/view/setting/setting_view.py`：`__init__` 调 `InitMcpSection`（:216-305；控件 `mcpFrame/mcpEnableBox/mcpPortSpin/mcpStatusLabel/mcpTokenEdit/mcpTokenShowBox/mcpTokenCopyButton/...`，只加到 `verticalLayout_4` 的 infoRetryFrame 后、backupFrame 前，不改 .ui）、`_ToggleMcpTokenVisible`(307)/`_CopyMcpToken`(313)/`_NotifyMcpSettingChanged`(321)/`UpdateMcpStatus`(331)；绑定在 :677-680（`BindCheck/Spin ... after_save=_NotifyMcpSettingChanged`）；`InitSetting` 末尾 `UpdateMcpStatus()`；`src/view/main/main_view.py:95-103` 懒加载 host 并注入回调，`:322-327` Init 末尾 AutoStart（`TaskCache().Init()` 后），`:552-558` Close 首行 Stop（早于 `Server().Stop()`）。
- 新增测试：`tests/test_mcp_bridge.py` 224 行/12；`test_mcp_server.py` 427 行/14；`test_mcp_tools.py` 1230 行/73；`test_mcp_host.py` 610 行/26；`test_mcp_ui.py` 708 行/20（共 145）。
- 实现决策/细节：`start_download`：主线程 preflight（登录/SavePath）→ `GetBookInfoReq2` → `queue_on_main` 复核 → `epsInfo` 可用 key 校验（`chapters=[]` 非法；None=全部；越界报错带 available）→ `view.AddDownload(book_id, ids, isWaifu2x=False)` 必须 True → 读 `downloadDict[book_id].epsIds` 作 `chapters_in_task`；`list_categories` 串行 `GetCategoryReq2`→`GetHotTagsReq2`；`get_book` 等用真实 `BookInfo/BookEps/CommentInfo/DownloadItem/DownloadEpsItem/LocalData` 字段。
- 偏差/须知：`get_status.token_present` 指登录 token 存在（不是 MCP token）；`get_downloads.total` 是返回 tasks 数、`active_count` 是过滤 book 后且 active_only 前的活动数；`single_chapter = len(chapters)==1 and eps_id==book_id`（启发式）；`TaskHttp` 登出丢回调→统一 `UPSTREAM_TIMEOUT`（默认 20s）。

#### 验证（2026-12-22）
- `[实跑]` lead：全套 `Ran 261 tests in 21.669s ... OK`（旧 116 + R4 145）；`test_mcp_bridge` 12 OK、`server` 14 OK、`tools` 73 OK（0.485s）、`host` 26 OK、`ui` 20 OK；compileall=0、`git diff --check`=0、未跟踪文件无尾随空白；host 测试断言无残留 jm-mcp-http 线程/端口（tearDown 停 host、恢复 Setting、删临时配置）。
- 独立验证（verify-r1，task-17，2026-12-22）**PASS，无阻塞性代码缺陷**：
  - 复跑全套 261 tests OK（21.957s，exit 0）；compileall/import OK；bundle 字段经 app.asar 内 dsh-mcp-client 的 schema 核对合法；隐私扫描无真实 token/本机用户名路径。
  - 真实 Streamable HTTP 黑盒 `verify_http.py`: 84 checks / 0 failed：raw initialize(SSE)→initialized→tools/list→tools/call；10 工具 schema/必填/描述≤160；401（无/错/大小写/空/查询串 token）；坏 Host→421、坏 Origin→403；仅 127.0.0.1 监听；24 并发 raw tools/list、6 并发 mcp.Client 会话；3 次 stop/restart 同端口、占用端口恢复；空 token 全拒；stop 后无 `jm-mcp-http` 线程；get_settings 白名单 13 项且 Password/UserId/McpToken/HttpProxy/Sock5Proxy 哨兵不出现、get_status 不含登录 token。协议请求 2026-07-28 时 SDK 协商为 2025-11-25（正常）。
  - `verify_host.py` 39 checks / 0 failed：默认关闭不启动/不写 config；token URL-safe≥32；200ms 防抖；disable/改端口/重启用、token 不变；端口占用失败→恢复；Stop 幂等、挂起 bridge.Call 和在途 HTTP 及时退出、端口/线程释放。
  - `verify_tools.py` 28 checks / 0 failed：真实 `ToolUtil.ParseBookInfo2` 的 get_book 字段/章节映射；真实 `DownloadView.AddDownload`（`JM12345` chapters=[2,0,2] → requested [2,0]、task [0,2]、Waiting）；真实 `TimeOutHandler` 启动任务（epsId=2/index=0）；get_downloads 快照；未登录/上游错误映射。
  - `verify_ui.py` 30 checks / 0 failed：默认值/缺 key 回填、端口 1024..65535 夹取、mcpFrame 在 infoRetryFrame 后 backupFrame 前、`verticalLayout_19.count()==6`、真实 click 勾选/改端口写 config+触发 mcpSettingChanged、token 显示/复制、状态 provider 文本/异常回退、重启回填。
  - 非阻塞观察：Accept 仅 JSON 或仅 SSE→406（MCP 规范要求 both）；GET/DELETE /mcp→405；SDK 对未知工具/缺参/错类型返回 isError 文本而非统一信封（有效类型才进工具）；SDK 允许 loopback 不同端口 Origin（仍需 Bearer）；`McpBridge` 超时后主线程晚执行仍会执行 fn（既有测试覆盖）；headless DSH 的 get_downloads/list_local_library 受限见下。脚本/输出在 `%TEMP%\jm-r4-verify\`（verify_http.py、verify_host.py、verify_tools.py、verify_ui.py、final_unittest.out）；验证前后未改仓库 tracked 文件。
- 首轮问题：自测曾把分类合法 `sort='mv'` 当非法导致 2 failures（纯测试问题，已改为 'bad'/'mv_bad' 并补 7 个合法 sort）；`add boom`/`disk full`/端口占用等 traceback 是负向用例预期的 `Log.Error`，不是失败。
- 未实跑/边界：真实 GUI 登录/联网下载、真实阅读器未做；DSH 已对临时 headless host 实调 get_status/get_settings 与错误路径（见下），但 get_downloads/list_local_library 在裸 QtOwner 下 INTERNAL_ERROR，真机 MainView 尚未验；登出导致 TaskHttp 丢回调只能等 timeout；测试用临时配置/端口，不写真实 data。

#### DSH 接入（配置型 bundle）
- bundle 文件：`integrations/dsh/jmcomic-mcp/`（package.json `@local/jmcomic-mcp` v1.0.0；cordis.patch.yml 插入 id `mcp-jmcomic`、module `@deepseek-ai/dsh-mcp-client`、serverName `jmcomic`、transport streamable-http、url `http://127.0.0.1:18765/mcp`、headers `Authorization: 'Bearer ${credential:JMCOMIC_MCP_TOKEN}'`、expandTemplates:true、toolCallTimeoutMs 60000、startupTimeoutMs 10000、closeTimeoutMs 5000、failOnStartupError:false、reconnect enabled/initialDelayMs 1000/maxDelayMs 30000/maxAttempts 2880；locale/en.json+zh.json、icon.svg、README.md）。
- 凭据：`~/.dsh/.credentials.yaml` 顶层 `refs` 加 `JMCOMIC_MCP_TOKEN`；token 不写 bundle/源码/日志。安装用 `plugin_manager action=install_bundle target=<绝对路径>`，不要手改 profile。
- 注意事项：`${credential:...}` 需 `expandTemplates:true`；`reconnect.maxAttempts` 调大（默认 10 次约 151s 会失联），`failOnStartupError:false` 允许先开 DSH 后开 JMComic；改端口要同步改 bundle URL。
 - DSH 0.3.0-rc.5 兼容（2026-12-23 实测）：`@deepseek-ai/dsh-mcp-client` 的 `McpTemplateBinding` 在构造和解析时调用 `ctx.get('credentials')`，bundle 的 `mcp-jmcomic` 行必须声明 `inject: [credentials]`，否则报 `MCP credential templates require a credentials provider`。已在该 bundle 的 `cordis.patch.yml` 与 README 中补齐；在 DSH 里对条目关闭→启用后 `include:mcp-jmcomic`=`active`，10 个 `mcp__jmcomic__*` 工具恢复，`get_status` 实调 ok（logged_in=true，app v1.3.11）。`~/.dsh/profiles/desktop/cordis.patch.yml` 哈希前后一致。
- DSH 接入状态（2026-12-22 已实际接入并实测）：
  - 安装：`plugin_manager action=install_bundle` → `@local/jmcomic-mcp` v1.0.0 `application=applied`；`list_bundles` 确认 installed/enabled/removable。`~/.dsh/.credentials.yaml` 的 `refs.JMCOMIC_MCP_TOKEN` 已写入（来自真实 `src/data/config.ini` 的 McpToken；备份 `.bak-lead-r4`）；仓库/会话/日志不存 token。
  - 真实配置：`src/data/config.ini`（gitignore）`McpEnable=1`、`McpPort=18765`；`src` cwd 启动临时 headless `McpHost`（`%TEMP%\jm-r4-integration\host.py`）监听 127.0.0.1:18765。DSH 动态加载 10 个 `mcp__jmcomic__*` 工具并实际调用：`get_status` ok（logged_in=false、token_present=false、v1.3.8、port 18765、无 token）；`get_settings` ok（SavePath=''、SaveNameWithJM=1、EpubAutoAfterDownload=1、paths 相对）；`search` → NOT_LOGGED_IN；`get_book('not-a-number')` → INVALID_ARGUMENT。响应中未出现 MCP token。
  - `[未实跑]` 完整 GUI 下的 MCP：headless 的 `QtOwner` 无 MainView 时 `get_downloads`/`list_local_library` 返回 INTERNAL_ERROR (`'NoneType' object is not callable`)；真机 MainView 才有 downloadView/localReadView，待用户启动 GUI 手测。临时 host 启动时 `_NotifyStatus` 对裸 owner 有一条预期 traceback（服务仍正常），已在收尾时停止；用户正常 `cd src; ..\.venv\Scripts\python.exe start.py` 会按 McpEnable=1 自动启动。
  - 回退：`plugin_manager remove_bundle @local/jmcomic-mcp`；删 `~/.dsh/.credentials.yaml` 的 refs.JMCOMIC_MCP_TOKEN（或还原 `.bak-lead-r4`）；设置页取消启用 / `config.ini` McpEnable=0。

### 4.5 R5：Windows exe 安装包与独立用户数据目录（2026-12-22 已实现-待用户验收）

#### 用户需求与默认决定
- 用户 2026-12-22 原话：“为什么还要用命令行启动，我双击exe不会自动启动吗？（你先帮我打个exe安装包吧，要支持用户手动选择安装路径，并且之后更新了的话把安装包给已经装过旧版本的用户能够自动使用上一次的路径进行更新安装，不会丢失已有数据）”。
- 此前只提供源码运行，没有 exe；原作者的 Release zip 不含 R1–R4。R5 补上本 fork 的 Windows 安装包。
- lead 用 `ask_user_question` 问了 4 个方案问题，**300 秒无回答超时**；按推荐默认推进（用户未逐项确认，最终汇报已明示，用户如改口按新决定）：① 先打 **无超分（nosr）** 版（不含 waifu2x/`_超分.epub`；R1/R2、R3 原图 EPUB、R4 MCP 都在）；② 安装版数据/日志放 **独立用户目录** `%LOCALAPPDATA%\JMComic-qt-moonly`，安装路径可任意选；③ 本机安装版**沿用当前 `src/data/config.ini`**（`McpEnable=1`、token 不变）；④ 先本地交付，**不发 GitHub Release**。
- 更新方式按用户描述实现为 **新版安装包原位覆盖**：同 AppId 的新版本 Setup 默认复用上次安装目录，数据目录不在 `{app}` 内所以不被覆盖/卸载。不实现应用内自动下载更新（原帮助页“检查更新”仍走原作者的 AppUrl/UpdateUrlBack，不能发现 fork 的新版；以后发新版靠新 Setup）。

#### 实现
- **数据根**：`src/config/setting.py:346-371` 新增 `Setting.GetWindowsDataDir()`（`LOCALAPPDATA` 缺失/空时回退 `~\AppData\Local`）与 `Setting.InitWindowsDataDir()`（仅 `sys.platform=="win32"` 且 `getattr(sys,"frozen",False)` 时 `makedirs(root, exist_ok=True)` + `os.chdir(root)` + return root；其他情况返回 None、不改 cwd）。`src/start.py:60-63` 在 `__main__` 的 `try` 内（Qt/error 导入与 `images_rc` 之后、`Setting.Init()`/`InitLoadSetting()` 之前）调用，使相对 `data/`、`logs/`、`cache/` 都落 `%LOCALAPPDATA%\JMComic-qt-moonly`；异常走现有错误框。源码运行/其他平台行为不变。
- **数据布局**：`%LOCALAPPDATA%\JMComic-qt-moonly\data\config.ini`、`download.db`…，`...\logs\YYYYMMDD.log`，以及（若 SavePath 为空）相对 `cache`。旧便携 zip/源码 cwd 下的 data **不会自动迁移**；首次安装版若找不到 `SavePath`/`IsInitSave` 会先弹 `DownloadDirView`（原有首启行为，`main_view.py:313-318`），**选完下载目录后才执行 `mcpHost.AutoStart()`**（:322-325）。本机 seed 的 config 只有 `[McpSetting]`，所以首次启动会要求选下载目录。
- **构建脚本 `script/build_windows_installer.py`（509 行）**：`build_app()`（:295）→ `generate_qrc()` → `copy_imageformat_plugins()`（qjpegxl6/qavif6，同 CI）→ PyInstaller `--onedir --windowed --name JMComic-qt-moonly` + `--hidden-import _cffi_backend` + `--collect-all curl_cffi,mcp,mcp_types,uvicorn,pillow_jxl,pillow_avif` + `--add-binary` VS runtime `msvcp140.dll`/`vcomp140.dll`；staging 在 `build/windows-installer/`，成功后才替换 `dist/app/JMComic-qt-moonly/`；`check_artifact_policy()`（:265）禁止 app 内 `config.ini`/`*.db`/tests/docs/.venv/src/data，并扫描 `src/data/config.ini` 的 McpToken 是否泄漏进产物。`build_installer()`（:397）用 ISCC 先编到 staging 再 `os.replace` 到 `dist/installer/`；`--upgrade-test-version X.Y.Z` 另出 `dist/installer-test/...-upgrade-test.exe`（同 AppId、改 AppVersion，供升级验证，勿发布）。`find_iscc()`（:373）只用 `--iscc` / `INNO_SETUP_ISCC` / 通用路径 / PATH，无本机路径。
- **Inno 脚本 `script/installer/jmcomic-moonly.iss`（84 行）**：`AppId={{740AE30D-E790-4AD0-8C76-9F6D0932DDBF}`（固定；卸载键 `{740AE30D-...}_is1`）；`AppVersion 1.3.8`（R6 起为 `1.3.9`，见 §4.6）；`DefaultDirName={autopf}\JMComic-qt-moonly`（lowest 下 = `%LOCALAPPDATA%\Programs\JMComic-qt-moonly`）；`PrivilegesRequired=lowest`、`DisableDirPage=no`、`UsePreviousAppDir=yes`、`UsePreviousTasks=yes`、`DisableProgramGroupPage=yes`；`[Tasks] desktopicon`（**默认未勾选**）；开始菜单快捷方式必有、桌面快捷方式可选；`WorkingDir={app}`；`CloseApplications=yes`、`RestartApplications=no`；`LicenseFile=LICENSE`、`SetupIconFile=res\icon\icon.ico`、`Compression=lzma2/max`、`ArchitecturesAllowed/InstallIn64BitMode=x64compatible`；`SourceDir=..\..`、只 `Source: dist\app\JMComic-qt-moonly\*`；`[Run]` postinstall 可勾选启动（`skipifsilent`）；**无 `[UninstallDelete]`**，不删 `%LOCALAPPDATA%\JMComic-qt-moonly`。AppId、默认目录、[Files] 来源在升级时不要随意改；版本三处需同步：`APP_VERSION`（build 脚本）、`src/config/config.py` 的 `UpdateVersion`/`RealVersion`、`.iss` 的 `#define MyAppVersion`。
- **冒烟脚本 `script/smoke_windows_installer.py`（349 行）**：A fresh（空临时 LOCALAPPDATA）：进程存活、生成 data/logs、未启用 MCP 时 18765 不监听；B 预置 `IsInitSave=true`/SavePath/McpEnable=1：18765 监听、无 token 401、initialize/tools/list 200、10 工具、无异常日志；kill 进程树后确认 18765 释放。全部用临时 LOCALAPPDATA（不写真实数据目录）。注意 B 必须种 `IsInitSave=true` + 非空 `SavePath`，否则卡在首启目录选择框。
- **本机环境/工具**：`.venv` Python 3.11.13 已装 requirements_nosr+mcp 2.4.0；另装 PyInstaller 6.22.3（清华源，仅构建用）；Inno Setup 6.7.4 装在本机用户可写目录（不在仓库；脚本未写死路径）。R5 当时产物：正式 `dist\installer\JMComic-qt-moonly-Setup-1.3.8.exe` 78,294,703 B / SHA256 `881844B81595921C54843AF6BB2F88E3818DEA809B59AB336CD468E646A8F611`；测试 `dist\installer-test\JMComic-qt-moonly-Setup-1.3.8.1-upgrade-test.exe` 78,294,693 B / SHA256 `7D5F2D15F4766DFC52235648C6C08C898EF0E1A42F388FAC5FDC05A5BE2B619A`；app 2,121 文件 / 252,515,780 B，exe 19,370,605 B / SHA256 `BA6FDECC66B8D7CD6A6444C877991DAB66ACC31EA498A4F503D489903D9A6D49`。`dist/`、`build/`、`src/images_rc.py` 均 ignored，不入库。

#### 验证（2026-12-22）
- `[实跑]` impl-r5-data：全套 **271 tests OK（21.611s）**（旧 261 + `test_windows_data_path.py` 10）；`test_windows_data_path.py` 10 OK（0.030s）；模拟 frozen 子进程 `Setting.Init()`+`Log.Init()` 生成 `%LOCALAPPDATA%\JMComic-qt-moonly\data` 与 `logs\20261222.log`；源码模式不触发。
- `[实跑]` impl-r5-build：全量构建 97.6s；**offscreen 冒烟 SMOKE OK 8.0s**（fresh 存活/data/logs/无端口；预置 McpEnable=1 后 18765 监听、无 token 401、initialize 200、tools/list 200 10 工具、日志无缺模块/Traceback、kill 后端口释放）；`--skip-app` 重编主包 27.6s 且 SHA256 与首次一致；`--upgrade-test-version` 24.1s；自检安装→1.3.8.1 不带 `/DIR` 升级→卸载 PASS。
- `[实跑]` **verify-r5（task-20）独立验证 PASS，无阻塞问题**（临时脚本/日志在 `%TEMP%\jm-r5-verify\REPORT.md`）：
  - 静态：AppId/lowest/`DisableDirPage=no`/`UsePreviousAppDir=yes`/`UsePreviousTasks=yes` 均在；app 2121 文件无 config.ini/db/tests/docs/.venv/src/data；43 字符 token 在 3 脚本 + 2 安装包 + app exe + 2121 app 文件 **0 命中**；真实本机用户目录、工作区、工具目录绝对路径 **0 命中**。
  - 测试：复跑 `Ran 271 tests in 21.765s ... OK`（exit 0）；`git diff --check` 无输出。
  - 安装（正式包静默 `/DIR="...\JM R5 安装 测试\App" /TASKS="desktopicon"`）：exit 0；全部文件在自定义路径；默认 `%LOCALAPPDATA%\Programs\JMComic-qt-moonly` 未创建；桌面 + 开始菜单 .lnk target/workdir 指向该 exe；HKCU 卸载项 `DisplayVersion=1.3.8`、`InstallLocation`/`Inno Setup: App Path`=自定义路径、`Selected Tasks=desktopicon`；无用户 config.ini/download.db。
  - 安装版 exe（临时 LOCALAPPDATA，临时 seed 加 `IsInitSave=true`/SavePath/McpEnable=1）：1.6s 监听 18765；无 token→401、错 token→401；带 token initialize→200（SSE）、tools/list→200 10 工具；日志只有 2 行（init scene ratio + 预期 nosr Waifu2x WARNING），无 ModuleNotFoundError/Traceback；kill 后端口释放；临时数据目录有 data/logs、安装目录无 data/logs；真实 config SHA 未变。注：按字面只复制 `src/data/config.ini`（81B）时进程存活但 18765 不监听——这是卡在 `main_view.py:313-318` 首次选目录对话框（原有 UX，非 R5 回归）。
  - 升级（1.3.8.1 测试包**不传 `/DIR` `/TASKS`**）：exit 0（9.2s）；`DisplayVersion=1.3.8.1`；App Path/InstallLocation 仍为旧自定义路径；Selected Tasks 仍 desktopicon；默认路径未创建；升级日志“Directory for uninstall files=<custom>\App”“Will append to existing uninstall log”，Dest 2125 行仅 3 条快捷方式在 custom 外，无 warning/error、Installation process succeeded；桌面+开始菜单 .lnk 仍在、marker 仍在；real config SHA 未变；升级后再启动 1.6s 监听、initialize 200。
  - 卸载/清理：自定义 `unins000.exe /VERYSILENT` exit 0（2.1s）→ exe/快捷方式/HKCU 键清除、real config 保留；默认路径（不传 /DIR/TASKS）装到 `%LOCALAPPDATA%\Programs\JMComic-qt-moonly`（2123 文件、DisplayVersion=1.3.8、无桌面 lnk、开始菜单 2 个 lnk）→ 卸载 exit 0，全清。最终：JM 进程 0、18765 监听 0、卸载项 0、无快捷方式残留、默认路径不存在、真实数据仅 `data\config.ini`（SHA `8C0E00A1...79095` 未变）；升级 marker 与临时安装目录已删。
  - 非阻塞观察：Inno 升级时会删旧卸载键重建同 AppId 键（正常）；卸载不删安装目录里的非安装器 marker（Inno 正常行为；不涉及数据目录）；未创建 HKCU App Paths 键（App Path 用 `Inno Setup: App Path` 验证）。无阻塞缺陷。
- **未实跑/边界**：真实 GUI 向导逐页点击（仅静默 `/DIR`/`/TASKS` 等价验证）；安装后完整 GUI 登录联网/真实下载/EPUB 阅读器/MCP 全工具（仅 offscreen 启动与 10 工具 tools/list + initialize，未在 GUI 登录后调用）；从更早 1.3.7 升级；带超分完整版安装包；代码签名（无证书，首启 SmartScreen 提示）；仅本机非管理员 Win11 x64、Python 3.11.13 验证。

#### 常用操作 / 下一版发布
```powershell
# 仓库根目录；构建需先装 .venv 依赖、PyInstaller、Inno Setup 6（不在仓库）
$env:INNO_SETUP_ISCC = '<你机器上的 ISCC.exe 路径>'   # 或每次 --iscc PATH
.\.venv\Scripts\python.exe script\build_windows_installer.py                              # 全量：qrc→PyInstaller→ISCC
.\.venv\Scripts\python.exe script\build_windows_installer.py --skip-app                   # 只重编安装包
.\.venv\Scripts\python.exe script\build_windows_installer.py --skip-app --upgrade-test-version 1.3.8.1  # 升级测试包
.\.venv\Scripts\python.exe script\smoke_windows_installer.py --timeout 120                # 安装版 offscreen 冒烟（用临时 LOCALAPPDATA）
```
- **发下一版**：同步改 `src/config/config.py`（`UpdateVersion`/`RealVersion` 和可选 `VersionTime`）、`script/build_windows_installer.py` 的 `APP_VERSION`、`.iss` 的 `#define MyAppVersion`（build 脚本会校验前两处一致），再全量构建；**不要改 AppId**，用户运行新 Setup 即默认沿用旧目录、数据不丢。要发布时再打 tag/上传 GitHub Release（R5 未发布）。
- **本机现状（2026-12-22 20:25）**：测试安装均已卸载清理；真实 `%LOCALAPPDATA%\JMComic-qt-moonly\data\config.ini` 已由 lead 从 `src/data/config.ini` 复制（SHA 8C0E...），没有 logs；未安装任何版本。用户双击 `dist\installer\...exe` 走 GUI 安装即可。回退：不运行安装包/卸载，数据目录手动删 `%LOCALAPPDATA%\JMComic-qt-moonly`（会删配置/下载记录，谨慎）。从源码运行仍用 `cd src; ..\.venv\Scripts\python.exe start.py`。
- **隐私**：`src/data/config.ini`（含 token）是 gitignored 本地文件，**不得**提交或打包；R5 新增脚本/docs/安装包扫描无 token、无本机绝对路径。文档不要写本机用户目录/工作区/工具目录的真实绝对路径，统一用 `%LOCALAPPDATA%` 等占位。

### 4.6 R6：关闭主窗口询问 + 最小化到系统托盘（2026-12-22 已实现-待验证）

#### 用户需求与默认决定
- 用户 2026-12-22 原话：“先做一下叉掉软件时候一般都会有的那个是否最小化到右下角之类的那个功能。做完之后我手动安装到本机，然后你叫个子智能体来帮我整理一下旧的下载，旧下载路径应该是“E:\JM下载”。（因为这样的话子智能体就能使用MCP去干这事了，比如查询之类的）”。
- 顺序：先完成 R6 并重打 Windows 安装包（1.3.9）→ 用户手动安装到本机、登录 → lead 再派子智能体用 MCP 先只读盘点 `E:\JM下载`，给清单确认后再整理（见 §5 R2-后续）。
- lead 用 `ask_user_question` 问 3 项：① 每次点 X/Alt+F4 弹窗询问 / 直接最小化 / 只启用设置；② 弹窗默认最小化到系统托盘 / 退出 / 按上次选择；③ 旧下载先只读盘点再确认 / 直接改名 / 改名并迁移旧记录。**300s+ 无回答超时** → 按推荐默认：**每次弹窗询问；默认选中最小化到系统托盘；可勾“不再询问”且设置页可重开；旧下载先只读盘点、确认后再改**（用户未逐项确认；如改口按新决定）。
- 上游已有但被注释的 `ShowCloseDialog`、`ShowCloseType`（旧默认 0=退出）、`IsNotShowCloseTip` 和系统托盘实现被复用/补齐；不是从零另造一套。

#### 实现
- **设置** `src/config/setting.py:137-146`：新增 `CloseAskOnClose`（默认 1，**唯一**询问开关）；`ShowCloseType` 默认 0→1（0=退出，1=最小化到系统托盘；旧配置显式写 0 的仍预选退出）；`IsNotShowCloseTip` 保留为兼容旧键，只与 `CloseAskOnClose` 同步，不参与询问判断。
- **主窗口路由** `src/view/main/main_view.py:461-576`：`_ShouldAskClose`；`_ShowCloseDialog`（复用同一 `_closeDialog`，可见时只 `raise_`/`activateWindow`，不重复弹）；`MinimizeToTray`（先 `_CloseActiveCloseDialog()` 关掉可能打开着的关闭确认框（verify-r6 低优先观察 1 回修），再 `setQuitOnLastWindowClosed(False)` + 托盘 show + 主窗口 hide）；`_ExitMainWindow`（恢复 `True`、关弹窗、隐藏托盘、`super().closeEvent`+`GetExitScreen`+`accept` 或已隐藏时 hide，然后 `app.quit()`）；`ExitFromTray`；`closeEvent` 顺序：`closeType!=1`（弹窗退出 2 / 托盘退出 3）直接退出 → `totalStackWidget.currentIndex()==1` 阅读器特例只关阅读器并 ignore → `CloseAskOnClose=1` 弹窗 ignore → `ShowCloseType=1` 最小化 → 否则退出。`app.exec()` 返回后仍由 `start.py` 的 `main.Close()` 停 MCP、线程/服务器。
- **关闭确认框** `src/component/dialog/show_close_dialog.py:9-54`：`LoadSetting` 按 `ShowCloseType` 预选（默认 1=最小化到系统托盘）；“不再询问”勾选框不即时保存；确定时保存 `ShowCloseType`、`CloseAskOnClose`（勾选则 0）、`IsNotShowCloseTip`，再 `MinimizeToTray()` 或置 `closeType=2`+`owner.close()`；取消按钮/Esc/关闭选择框只 `close()`，不改设置、不隐藏/退出。
- **对话框 UI/翻译**：`ui/component/ui_exit.ui` + 重生成的 `src/interface/ui_exit.py`——标题“关闭确认”，选项文案“最小化到系统托盘”，勾选文案“不再询问（可在设置中重新开启）”，新增“取消”按钮；`translate/ui_{en,hk}.ts` / `res/tr/tr_{en,hk}.qm` 同步。
- **系统托盘** `src/component/system_tray_icon/my_system_tray_icon.py`：单击/双击及菜单“显示主界面”恢复并置前（`showNormal`/`show`+`raise_`+`activateWindow`）；菜单“最小化”走 `MinimizeToTray()`；菜单“退出”走 `ExitFromTray()` 绕过询问与阅读器特例；`Str.MainUi`、`translate/str_*` 的文案改“显示主界面”。
- **设置页** `src/view/setting/setting_view.py:218-236,654,724-729`：在 `frame_17` 的 `verticalLayout_21` 末尾（`showCloseButton1` 之后）用代码追加 `closeAskBox` “关闭窗口时先询问（可选最小化到系统托盘或退出）”，`BindCheck(Setting.CloseAskOnClose, ...)`，`after_save` 同步 `IsNotShowCloseTip`；即时生效、可回填。既有“关闭后退出 / 关闭后最小化到托盘”单选组仍绑定 `ShowCloseType`：勾着“先询问”时作为弹窗预选项，不勾时作为直接动作。注：`closeAskBox` 的 text/tooltip 是硬编码中文、未进 `.ts/.qm`（沿用 R1–R3 追加控件先例；verify-r6 非阻塞观察 2，保留）。
- **版本/构建**：`src/config/config.py:29-31` → `v1.3.9` / `VersionTime=2026-12-22`；`script/build_windows_installer.py` `APP_VERSION=1.3.9`；`script/installer/jmcomic-moonly.iss` `MyAppVersion=1.3.9`（AppId 未动）；`tests/test_mcp_tools.py:426` 的 app_version 断言同步 `v1.3.9`。

#### 验证（2026-12-22）
- `[实跑]` impl-r6-tray（task-21/24）：新增 `tests/test_close_to_tray.py`；首轮 25 用例 / 296 tests OK（32.431s）。verify-r6 首轮发现低优先观察 1（弹窗打开时托盘“最小化”会残留弹窗）后回修：`MinimizeToTray()` 先 `_CloseActiveCloseDialog()` 再 hide（`main_view.py:519-521`），新增回归 `test_tray_menu_minimize_while_dialog_open_closes_dialog_then_x_prompts_again`（`tests/test_close_to_tray.py:737`）→ 最终 **26 用例 / 297 tests OK（task-24 32.668s）**。lead 首轮复跑 296 OK（32.704s）；`git diff --check` 0。
- `[实跑]` impl-r6-build（task-22 首轮 → task-25 回修后重打）：回修后全量构建 88.8s；**SMOKE OK 8.4s**（fresh 存活/data+logs/无端口；预置 McpEnable=1 → 18765、401/initialize 200/tools/list 200 10 工具）；297 tests OK（33.399s）。最终正式包 `dist\installer\JMComic-qt-moonly-Setup-1.3.9.exe` **78,300,829 B / SHA256 `CDC12D7CD143D067D2D9D02FC247C750E7C3C0CFC651B2931C1164FD91650787`**；app 2121 文件 / 252,524,322 B；exe 19,379,147 B / SHA256 `8F228FF56CA004C976DA01A33EAB3904C7FBFDC5E8BE4B18C87348842BAD0AFE`；旧 1.3.8 正式包保留（78,294,703 B / SHA `881844...8F611` 未变）。首轮旧 1.3.9 包 `CC203B...` 已作废并被覆盖（备份 `%TEMP%\jm-r6-build\obsolete-1.3.9-build1.exe`）。
- `[实跑]` 升级验证（impl-r6-build task-25 + verify-r6 复验）：1.3.8 静默装到含空格/中文自定义目录 `...\JM R6 安装 测试\App`（`/TASKS=desktopicon`）→ 新 1.3.9 不传 `/DIR` `/TASKS` 升级 exit 0（builder 10.8s / verifier 9.0s）→ `DisplayVersion=1.3.9`、InstallLocation/App Path 仍旧自定义路径、Selected Tasks 仍 desktopicon、默认路径未创建、3 快捷方式仍指旧目录、安装 exe 变为 `8F228F...0AFE`；临时数据 9 文件快照（config SHA `7C312C...`）与升级前一致、marker 保留；升级日志 Installation process succeeded、failed/warning 0、旧目录外 Dest 仅 3 条快捷方式；升级后启动 get_status.app_version=v1.3.9；卸载清注册表/exe/快捷方式、数据保留。verifier 的全新安装+升级+启动+卸载 **98/98 checks**；真实 `%LOCALAPPDATA%\JMComic-qt-moonly\data\config.ini` SHA `8C0E00A1...79095` 未变。
- `[实跑]` **verify-r6（task-23 首轮 + task-26 回修复验）PASS，无阻塞缺陷**：首轮 296 tests OK + 253/253 checks；回修复验 297 tests OK（35.940s）+ **269/269 checks**（弹窗/设置资源 20 + 真实 `MainView.Init()` 主流程 63 + 边界 7 场景 58 + 真实 Windows QPA 原生消息 15 + 安装/升级 98 + 隐私/最终状态 15）。关键实测：默认 X→唯一“关闭确认”且默认选最小化/未勾不再询问，重复 close 不重复弹；取消/Esc 不保存不退出；选最小化→主窗隐藏、托盘可见、`quitOnLastWindowClosed=False`、18765 仍监听，托盘单击/双击/菜单恢复；勾“不再询问”+最小化→三键持久化（0/1/1）且之后 X 直接隐藏，设置页回填未勾、重勾后恢复询问；`CloseAskOnClose=0` 时按 `ShowCloseType` 0/1 直接退出或隐藏；阅读器子页真实 `ReadView.Close` 只关阅读器不弹窗；托盘退出（隐藏/可见/弹窗打开）绕过询问，退出后 `app.exec()=0`→`main.Close()`→18765 释放、托盘隐藏；真实 Windows QPA `PostMessage(WM_SYSCOMMAND,SC_CLOSE)`（Alt+F4 等价）与 `WM_CLOSE`（X 等价）均触发弹窗；**弹窗打开时托盘“最小化”→弹窗关闭、主窗隐藏（观察 1 复验 19/19）**。首轮 2 条非阻塞观察：① 已修；② 新增设置项 text/tooltip 硬编码中文、未进 `.ts/.qm`（沿用 R1–R3 追加控件先例，保留）。完整证据 `%TEMP%\jm-r6-verify\task26-report.md` / `final-audit.json`。
- **未实跑/边界**：未真实鼠标点击任务栏通知区托盘图标、未物理按 Alt+F4/非客户区 X（以 `QSystemTrayIcon.activated`+`QAction.trigger` 与真实 Windows QPA 窗口的原生等价消息验证）；未真实登录/下载/书页渲染/EPUB（阅读器特例用真实 `ReadView.Close` 空书状态 index=1→0 验证）；安装向导 GUI 逐页手点、真实键盘 Enter、多显示器/DPI、1.3.7 及更早升级、带超分版未做（待用户手动安装验收）。旧配置若显式含 `ShowCloseType=0`，首次弹窗按该值预选“退出”；旧 `IsNotShowCloseTip=1` 单独残留不抑制询问（询问开关只看 `CloseAskOnClose`）。既有设置页单选文案仍是上游“关闭后最小化到托盘”（未改 `.ui` 大块）；新增弹窗/托盘/关闭设置项文案用“系统托盘”，其中设置项 text/tooltip 是硬编码中文（观察 2）。

#### 常用操作 / 当前状态
- 构建/冒烟/升级测试命令同 §4.5（把版本示例换成 1.3.9）；完整构建后产物在 `dist\installer\JMComic-qt-moonly-Setup-1.3.9.exe`。发布下一版仍须同步三处版本并保留 AppId，见 §4.5。
- 本机当前（2026-12-22 22:42 后）：未安装任何版本；无 JMComic 进程；18765 空闲；真实数据目录仅有 `data\config.ini`（81 B，SHA `8C0E00A1...79095`）；`dist\installer` 同时保留 1.3.8/1.3.9 正式包（1.3.9 为回修后最终包 `CDC12D...50787`）；测试临时目录均已清理（`%TEMP%\jm-r6-build`、`%TEMP%\jm-r6-verify` 保留日志/报告，可删）。

#### 后续（待用户安装登录后）：旧下载整理只读摸底（2026-12-22，只读）
- 用户要求：等 R6 安装后，lead 叫子智能体用 MCP 整理 `E:\JM下载`（“比如查询之类的”）；问询默认：先只读盘点、给清单确认后再改。
- `[只读实跑]` `E:\JM下载` 顶层 `cache` + `commies`：40,740 文件 / 32,418,806,550 B；`commies` 365 个书名目录，全部无 `[JM` 前缀，每目录仅 `original` + `waifu2x`。旧 `E:\jmcomic_v1.3.0_windows_x64\jmcomic\data\download.db`（download 1031 行 / 1031 唯一 bookId；download_eps 1149 行；另有 local_read.db 20480B、config.ini 3899B、history/favorite/nas/disk_cache/batch_sr_tool.db）：1031 行的 savePath 全部映射 commies 下 1031 个唯一 topdir，**365 个磁盘存在、666 个 missing、0 磁盘 orphan、0 一目录多 bookId**。旧版还含旧 config 与多库、`E:\JM下载\cache` 子目录 book/book_new/cover/user/waifu2x。
- MCP 侧：`get_downloads` 读 `downloadView.downloadDict`（新 `download.db` 载入），`list_local_library` 读 `LocalReadDb.LoadLocalBook`（`local_read.db`）；远程 `search/get_book` 需登录。整理前需先确认旧数据库是否迁移到安装版 `data` 目录（只改目录名不改旧库会让旧记录路径失效）；**未动手**，待用户 1.3.9 安装并登录后由子智能体先报告清单与方案。

### 4.7 R2-后续：旧下载整理（2026-12-23 已执行）

#### 用户要求、只读盘点与默认决定
- 用户 m05132（2026-12-23 07:49）：“已经可以了，叫个子智能体帮我整理一下旧的下载吧。软件启动了并且已经登录了”。此前 m04502 已提出旧下载整理；R6 默认是“先只读盘点、确认后再改”。
- `[只读实跑]` 子智能体 oldlib-db（task-29）/ oldlib-mcp（task-30），报告在 `build/oldlib-audit/db/REPORT.md`、`build/oldlib-audit/mcp/REPORT.md`（gitignored）：
  - MCP get_status：logged_in=true、v1.3.9、download_dir=E:/JM下载；get_settings：SaveNameType=1、SaveNameWithJM=1、EpubAutoAfterDownload=1、MultiNum=5；list_local_library count=0（local_read.db 是阅读库，新旧均 0 行）。
  - get_downloads：仅 1 个新任务 1500742《永远娘 Vol.2 (纵6000x) [中国翻译]》，07:50 129/403 → 07:53 402/403 → 07:56 403/403 完成（active=0）；新目录 `[JM1500742] [源五郎]永远娘 Vol.2 (纵6000x) [中国翻译]`，403 webp + 1 epub（429,402,121 B），无 waifu2x（nosr 正常）。
  - MCP 视图只看新 download.db（1 行），完全看不到旧库 1031 条/365 个旧目录；10 工具 = 9 只读 + 仅 `start_download` 写（只把新下载入队），无改名/移动/改旧库 API。旧下载整理必须做文件/DB 操作，MCP 用于只读核对；抽 3 本旧书 1492728/458811/1455374 的 get_book、get_book_comments、search 全成功（未批量查 365 次）。
  - `E:\JM下载` 07:54 盘点：40,831 文件 / 33,033,653,322 B；commies 366 目录（365 旧 + 1 新）/ 36,078 文件；cache 4,753 文件。12-22 的 40,740 → 07:50 的 40,532 差异来自新下载原图 +129 与 cache 30 天 TTL 清理 -337；旧 commies 自 12-01 未变（推断/对账见 db REPORT §1.1）。
  - 旧 download.db（旧版 v1.3.0 安装目录，非新 app 读取）：1031 行 / 1031 唯一 bookId，download_eps 1149 行；365 个磁盘存在（每目录 original+waifu2x 各 17,837 张，全部完整）、666 个 missing（64.6%）、旧 orphan 0、一目录多 id 0、重名 0；7 条 status/convertStatus=2007 但文件齐全；旧库无 author 字段，旧目录名 = GetCanSaveName(title)（旧规则）。
- `ask_user_question` 4 问（naming / old_db / migrate / extras）**420s 超时无回答** → 按推荐默认执行：① **原目录名最前加 `[JM{bookId}] `，保留原名不截断**（不按现行 83 字规则截 97 个）；② 同步更新旧库 365 条 savePath/convertPath；③ **不迁新版 download.db**；④ 666 missing 与 7 条旧状态保持原样。用户如改口按新决定；未做“补作者/严格 SaveNameType=1”。

#### 实际执行（2026-12-23 08:17，lead）
- 脚本 `build/oldlib-audit/apply/apply_oldlib.py --apply`：校验旧库 SHA → 365 次 `os.rename(commies/<old>, commies/[JM{bookId}] <old>)`，逐条写 `apply_journal.jsonl` → 旧库 `BEGIN IMMEDIATE` 单事务 UPDATE 365 行 savePath/convertPath 并 COMMIT。目录内容/章节目录/图片、download_eps、status/tick/bookId/title、666 missing、cache、新 `[JM1500742]`、新 download.db 均未动。
- 备份/证据（均在 gitignored `build/oldlib-audit/apply/`）：`backup/old_download.db.before`（旧库原件 sha256 `6a2ce490...32531b`）、`plan_prefix_only.json`（365 条 old↔new + 新旧路径）、`apply_journal.jsonl`（367 行 = begin + 365 rename + db_commit）、`verify.json`、`RESULT.md`。未提交到仓库。
- 校验：旧库 sha before `6a2ce49026c7d728aeb6945f81300e1ed2247da518f5a0eb2b7b27d16832531b` → after `420d207302a48c31f904945ea549e661b91c28d7968d0860fe1be22e5105a7de`；PRAGMA integrity_check ok；rows 1031 / eps 1149；download_eps 内容 hash 不变；非 365 行（666 missing）全字段不变；365 条新 savePath/convertPath 均存在；365 个新目录 original+waifu2x 文件数/字节与改名前逐条一致（17,837/17,837 张；旧 commies 35,674 文件 / 31,339,231,736 B）；366 目录全部 `[JM…]` 前缀、0 旧名；新下载目录未动；MCP get_downloads 仍 total=1 active=0；app 6 进程、18765 仍监听。
- 踩坑：首次 `--apply` 在 `sorted(con.execute(...).fetchall())` 抛 `TypeError: '<' not supported between instances of 'sqlite3.Row' and 'sqlite3.Row'`，发生在任何 rename/DB UPDATE 之前（已确认旧库 SHA 未变、366 目录/365 旧名仍在）；改 `tuple(r)` 后重跑成功。教训：sqlite3.Row 先转 tuple 再排序；失败后先验证没有部分写入再重试。
- 未做/后续：**未迁移**旧记录 → 新版下载页 / `get_downloads` 仍只有 `[JM1500742]` 1 条；如要只迁 365 条完整旧记录（不迁 666 missing），需用户另确认、先退出 app、备份新库后再改；未把 7 条 2007 改状态、未删 666 missing、未给旧目录补作者（用户可见文件名 = `[JM{id}] 原目录名`，不是新下载的 `[JM] [作者]书名`）。回滚：旧库用 backup 覆盖 + 按 plan/journal 反向 rename（未实跑）。


### 4.8 R7：彻底禁用检查更新（2026-12-23 已实现）

- 用户要求（2026-12-23）：彻底禁用检查更新。此前只把旧版 1.3.9 的当前配置 `IsUpdate=0`；代码默认值仍为 1、帮助页手动“检测更新/前往更新”仍会访问原作者源，因此升 1.3.10 一并移除。
- 行为：启动不再请求 `version.txt` / `version_pre.txt`；无论新装还是旧 config 中 `GeneraSetting/IsUpdate=1`、`Other/IsPreUpdate=1` 都不再生效（Setting 已无这两个属性）；帮助页删除“检测更新”“前往更新”“接受 Beta 版本更新”控件与 `InitUpdate` 等方法；设置页删除“更新：启动时检查更新”整块；删除 `UpdateUrlBack`、`CheckUpdateReq`、`CheckUpdateInfoReq` 及对应 handler；`MainView.Init` 不再调 `helpView.InitUpdate()`。
- 保留：帮助页“更新配置”仍调用 `CheckUpdateConfigReq` 拉取 `config.txt`（域名/HeaderVer 等接口配置，不是版本检查）。`HelpView.Init` 只调 `InitUpdateConfig()`；`Str.UpdateConfigIng=208` / `Str.UpdateConfigSuc=209` 替换原来借用的“检查更新/已是最新”文案。
- 改动文件：`src/config/config.py`、`src/config/setting.py`、`src/view/main/main_view.py`、`src/view/setting/setting_view.py`、`src/view/help/help_view.py`、`src/server/req.py`、`src/server/user_handler.py`、`src/tools/str.py`、`ui/ui_help.ui`、`ui/ui_setting_new.ui` 及 `src/interface/ui_*.py`（用 pyside6-uic 6.9.3 重生成）。
- 测试：`tests/test_update_disabled.py` 17 用例（默认/旧配置、不产生 version 请求、只产生 config.txt 请求、帮助页/设置页无对应控件与绑定、AST 全仓审计等）；全套 350 OK。已知边角：`translate/*.ts` / `res/tr/tr_*.qm` 仍保留旧条目（无代码引用）；新 208/209 未补翻译（回退中文）；`navigation_widget.SetNewUpdate` 成死代码但未删。

### 4.9 R8：nosr 无超分降级守卫 + 完整超分版构建（2026-12-23 已实现）

#### 8a. nosr “点击开始转换显示 Add错误”修复与全入口守卫

- 根因：nosr 包未装 `sr_vulkan`，`config.CanWaifu2x=False`；下载页在 nosr 下仍允许点“开始转换”，`TaskWaifu2x` → `Status.AddError` → 回调把 `Add错误` 当失败。修复原则：不改 `TaskWaifu2x` 的状态机，改为 nosr 入口全部拦截并给中文提示；`CanWaifu2x=True`（完整版）路径原样。
- `src/view/download/download_view.py`（主修）：新增 `WAIFU2X_NOSR_MSG`、`_CanConvert`、`_ShowNoSrTip`、`_ShowNoSrTipOnce`。nosr 下 `ClickConvertStart` / `StartConvertAll` 只 ShowMsg 后 return，不改状态、不入队；单选/多选右键菜单隐藏“开始转换”（其它项保留）；`ClickStart` / `StartAll` 的 `DownloadAuto` 分支、`AddDownload`（`DownloadAuto=1` 或 `isWaifu2x=True`）不再置 convert Waiting（下载照常，提示去重）；`Init` 清残留 `DownloadAuto=1`/单选框并映射状态；`SetAutoConvert` 拒绝开启并提示；override `StartItemConvert` 兜底残留 Waiting→Pause，不送 `TaskWaifu2x`。
- 其它 nosr 入口（扩权后覆盖，全部 `CanWaifu2x=True` 行为不变）：`src/view/tool/batch_sr_tool_view.py`（`StartItemConvert` 不切状态/不起 timer/只提示；`TimeOutHandler` 异常状态兜底；`StartItemConvertToTask` 直接调用返回 False、不入 `convertingIndex`；Init 残留 StartConvert→PauseConvert）；`src/view/read/read_new_view.py` 隐藏“当前页超分/关闭当前页超分”菜单；`src/view/read/read_new_graphics.py` 的 `open_waifu2x_state` 顶部守卫 ShowMsg+恢复勾选；`src/view/tool/waifu2x_tool_view.py` StartWaifu2x 静默返回改提示；`src/view/info/book_info_view.py`、`src/component/list/comic_list_widget.py` 自动封面超分加 `config.CanWaifu2x` 条件（`Waifu2xPicture` 顶部兜底）。
- 测试：`tests/test_sr_guard.py` 36 用例 = 下载页 nosr 手动 7 + nosr 自动 8 + 完整版 12 + 批量超分 6 + 其它入口 3；全套 350 OK（36.69s）。剩余风险：`TaskWaifu2x` 自身 nosr 分支仍 `AddError`（若有未来新增未守卫入口）；独立审查补充：`src/view/read/read_new_task.py:68-79` 的 `AddCovertData` 直接调用 `AddConvertTask`，其上游 `_start_waifu2x` 未显式检查 `CanWaifu2x`——nosr 正常启动会强制 `Setting.IsOpenWaifu=0` 且 `open_waifu2x_state` 已拦截，正常 UI 不可达，只有异常旧配置/状态使自动超分开启时才可能触发 AddError，留待后续补守卫；下载页 `StartItemConvert` nosr 兜底把 Waiting→Pause 后未 `UpdateTaskDB`（下次启动归一，界面正确）；DB 残留 `Converting` 归一化沿用既有加载逻辑未扩展验证。

#### 8b. 完整超分版（sr_vulkan）构建链与 1.3.10 全量包

- 环境：`build/venv-sr`（gitignored，Python 3.11.13）由清华源直连安装 `src/requirements.txt` + `pyinstaller==6.22.3`：`sr-vulkan 2.2.1`、`sr-vulkan-model-waifu2x/realcugan/realesrgan 1.0.1`、PySide6 6.9.3、mcp 2.4.0 等。模型 41 个（waifu2x 19 + realcugan 17 + realesrgan 5；121.07 MB）。安装日志 `build/venv-sr-install.log`、完整报告 `build/sr-test/STAGE1_REPORT.md`。
- `[实跑]` 真 GPU：`sr.init()=0`、GPU `NVIDIA GeForce RTX 5080`、`sr.initSet(0,0)=0`；`sr.add` 实测 1280×1871 webp → 2560×3742 PNG（10,783,441 B，tick 1.235s、总 4.61s）；三族模型均成功。frozen 独立 console exe（同 collect-all）三族 `sr.add` 全对（all_ok=True，exit 0）。注意进程退出前必须 `sr.stop()`（app 退出路径已调）。
- 构建脚本：`script/build_windows_installer.py` 新增 `--full`（需用 `build\venv-sr\Scripts\python.exe`；PyInstaller 追加 `--collect-all sr_vulkan` + 3 模型包 + hidden imports；`_check_full_sr_payload()` 校验 `_internal/sr_vulkan/sr_vulkan*.pyd` 与 41 个模型）与 `--stage-only`（只构建 staging，不替换 dist/app、不编译安装器）。默认 nosr 仍用 `.venv` 且行为不变。`script/smoke_windows_installer.py` 新增 `--full`（要求 `Waifu2x init:0 ... version:2.2.1` 成功日志、不再忽略 `No module named sr_vulkan`；两阶段都断言）与 `--port`。
- `[实跑]` 可行性 `--full --stage-only` 124.1s：staging 372.24 MB / 2243 文件；`--full` smoke PASS 9.5s（A 首次运行 + B MCP 401/initialize/tools/list 10 工具；真实 `%LOCALAPPDATA%` 未动）；nosr 默认 stage-only 68.2s + nosr smoke PASS 8.4s。唯一新告警 `Hidden import "sr_vulkan_model_realsr" not found!` 属预期（requirements 只有 3 族）。
- 1.3.10 版本同步：`src/config/config.py` `UpdateVersion`/`RealVersion=v1.3.10`、`VersionTime=2026-12-23`；`script/build_windows_installer.py` `APP_VERSION=1.3.10`；`script/installer/jmcomic-moonly.iss` `MyAppVersion=1.3.10`；`tests/test_mcp_tools.py` 断言 `app_version=v1.3.10`；smoke seed 移除死键 `IsUpdate=false`。
- 阶段2产物（2026-12-23 20:42:25）：`dist/installer/JMComic-qt-moonly-Setup-1.3.10.exe`，**192,660,110 B**，SHA256 `F17AA321A6AC84EBD2D74658D9CE71546710FCC65CF57B036342B5927213A1D6`；全量构建 108.6s（`build/sr-test/stage2-full-build.log`）；full smoke PASS 9.5s（`stage2-full-smoke.log`：A 首次运行 + B MCP 401/200/10 工具；两次 `full 超分初始化成功: init=0 initSet=0 encode=0 version=2.2.1`）。`dist/app/JMComic-qt-moonly` 372.24 MB / 2243 文件；旧 1.3.9 包（78,300,829 B / `CDC12D7C...`)与 1.3.8 未动。1.3.10 全量包未做静默实装（保护用户现有 `E:\softwares\JMComic-qt-moonly` 的 1.3.9 与真实数据）；待用户手动安装后验证实际超分/`_超分.epub`。GPU 仅 RTX 5080，无 Vulkan/CPU 回退未测。

- `[实跑]` 用真实 `%LOCALAPPDATA%` 启动 1.3.10 `dist/app/...exe`（offscreen，等自动登录 16s）：`get_status` 返回 `app_version=v1.3.10`、`logged_in=true`、`token_present=true`、`mcp.port=18765`；`get_downloads` 返回 `total=366 active_count=0`，366 条均“下载完成”，`转换成功=365` + `暂停=1`（1500742），365 旧书在列。退出后 0 进程/18765 释放，DB 仍 366/477、hash `8ab4d550...` 未变、无 WAL/SHM。

### 4.10 R9：旧 365 条下载记录迁入新版 download.db（2026-12-23 已实跑）

- 用户要求：把旧下载迁到新版下载列表。旧库 `E:\jmcomic_v1.3.0_windows_x64\jmcomic\data\download.db` 只读；新版 `%LOCALAPPDATA%\JMComic-qt-moonly\data\download.db`。脚本/计划/报告/备份全在 gitignored `build/oldlib-audit/migrate/`：`migrate_old_to_new.py`、`verify_live.py`、`restore_backup.py`、`PLAN.md`、`REPORT.md`、`live_verify*.json`、`live_postcheck.json`、`backup/`。
- 范围：只迁 365 条完整记录（358 条 `(2001,2012)` + 7 条 `(2007,2007)` 规范化为 2001/2012；bookId 1455374/1489500/1489506/1490078/1492319/458811/471080）；476 条 download_eps；picCnt 合计 17,837（original/waifu2x 各 17,837 文件）；666 条 missing 不迁；保留新版原 `1500742`（2011/curPreConvertId=0）逐字段不变。
- `[实跑]` 2026-12-23 20:26:47（先停 app）：dry-run READY；`--apply --verify-out build/oldlib-audit/migrate/live_verify.json` exit 0，21/21 PASS：download 1→366、download_eps 1→477、status `{'2001':366}`、convertStatus `{'2012':365,'2011':1}`；备份 `backup/download.db.before-20261223-202647`（sha `fdee39ae...`，pre `d4e713a6...` → post `8ab4d550...`，logical 与 pre 一致）；旧库 sha 全程 `420d2073...` 不变。20:27:02 幂等复跑：insert 0 / already 365 / conflict 0，21/21 PASS，备份 `...202702`。独立只读 `live_postcheck.json` 48/48 PASS（含 365 行/476 eps 逐字段、1500742 全等、7 条规范化、无 666/多余行）。
- 回滚：`build\oldlib-audit\migrate\restore_backup.py --backup <backup> --confirm`（先停 app；sandbox 测过 366/477→1/1）。**不要**在 live 上重跑 `verify_sandbox.py`（其断言 live 仍为写入前，会按预期 false）；live 结果以 `live_postcheck.json` 为准；重启 app 后 DB 可能产生正常写入，届时哈希可能变化。迁移仅本机数据，不入 git。
- `[实跑]` 迁移后重启 1.3.10（真实 LOCALAPPDATA）验证：`get_status` `logged_in=true`（自动登录约 2–3s 后生效；刚启动 ~3s 时曾读到 false，等待 16s 后为 true）、`app_version=v1.3.10`；`get_downloads` `total=366 active_count=0`，366 条“下载完成”，`转换成功=365` + `暂停=1`（1500742）——下载页应显示 366 条；启动未改 DB（仍 366/477、hash `8ab4d550...`、无 sidecar）。

### 4.11 R10：DSH MCP skill `jmcomic-moonly-mcp`（2026-12-23 已交付）

- 用户要求：MCP 下载入口之后再测，先给当前 DSH 写一份这个 MCP 对应的 skills。
- 交付：仓库 `integrations/dsh/jmcomic-mcp/skills/jmcomic-moonly-mcp/SKILL.md`（19,282 B）+ `scripts/jm_mcp_call.py`（24,169 B）；安装到 `%USERPROFILE%\.dsh\skills\jmcomic-moonly-mcp\`（内容相同）；`integrations/dsh/jmcomic-mcp/README.md` 加“配套 skill（可选）”安装/用法说明。`SKILL.md` frontmatter `name: jmcomic-moonly-mcp`，同会话可用 `tools.skill(...)` 加载。
- 内容：默认只读；仅用户明确要求才可 `start_download`；不重复下载；10 个 `mcp__jmcomic__*` 工具参数/返回/错误码（NOT_LOGGED_IN、NOT_CONFIGURED、INVALID_ARGUMENT、UPSTREAM_TIMEOUT、UPSTREAM_ERROR、TIMEOUT、MCP_STOPPING、INTERNAL_ERROR）；`chapters[].index` 0 起；`get_downloads` vs `list_local_library`；token 只放 config/凭据、不打印；fallback 纯标准库实现 Streamable HTTP（initialize/initialized/tools/list/tools/call、SSE/JSON、Mcp-Session-Id、Bearer、超时；只连 127.0.0.1、显式绕代理、不跟随重定向；支持 --args-file、环境变量覆盖、退出码 0/2/3/4/5/6）。
- `[实跑]` 原生 10 工具在当前 PTC 会话可用；只读实调 get_status（logged_in=true、在 1.3.9 时测、mcp.port=18765）、get_downloads、search、get_book、get_book_comments、list_categories、get_settings（13 白名单）、list_local_library；fallback `--list` 10 工具、get_status/get_downloads 成功、错 token exit 4、错端口 exit 3、非法 book_id 信封 INVALID_ARGUMENT+exit 6、未知工具 isError+exit 5。全程未调用 `start_download`；真实 McpToken 在新文件中 0 命中；安装副本与 repo 副本哈希一致；`app_version` 文案已同步 v1.3.10。

### 4.12 下载页表头列宽自适应（1.3.11 已修复）

- 用户反馈（2026-12-23，1.3.10）：下载页表头文字被截断（4 字列如“下载进度/转换状态”等）。旧实现 10 个数据列写死 `(72, 140, 220, 78, 78, 82, 86, 78, 78, 78)`，最后一列由 `stretchLastSection` 拉伸。
- 根因（`[实跑]` 截图/度量，`build/probe_download_header.py`、`build/probe_header_measure.json`）：
  - 主题 QSS 的 `QHeaderView::section` 有 `padding: 0 14px`（dark/light pink/orange）或 `0 20px`（dark/light teal），且 `font-weight: 600`；9pt 下 4 字表头 pink 需约 80px，实际列宽 78/82/86 被裁；teal padding 更宽需约 93px，裁切更明显。
  - 无 QSS 的大字号（应用字体 14/16pt）下 4 字表头需约 80/88px；只调字号/padding 常量覆盖不了字体、DPI、排序箭头。
  - `stretchLastSection` 在窄窗口会把最后一列“转换状态”压到低于文字所需宽度。
- 修复（`src/view/download/download_view.py`，不改字体）：
  - `_HEADER_BASE_WIDTHS = (72, 140, 220, 78, 78, 82, 86, 78, 78, 78)` 保留原设计列宽作下限；`_HeaderRequiredWidths()` 用 `QFontMetrics(header.font()).horizontalAdvance(text)` + `2 * PM_HeaderMargin` + 排序箭头 `PM_HeaderMarkSize`（`isSortIndicatorShown()`），再与 `header.sectionSizeFromContents(column).width()` 取大（把主题 QSS 的 padding 与 font-weight 600 计入）。
  - `_UpdateHeaderColumnWidths()` 取 `max(当前列宽, 设计下限, 所需宽度)`；最后一列 stretch 在窄窗以所需宽度为下限、由横向滚动条兜底；用户拖宽后的列宽不被重置。
  - 重算触发：`changeEvent`（StyleChange/FontChange/ApplicationFontChange/DevicePixelRatioChange/ScreenChangeInternal）、`resizeEvent`、header `eventFilter`、`sortIndicatorChanged`（排序箭头）。
- 测试（`tests/test_download_header_width.py`，9 新测）：默认字体全列完整且设计列宽不缩；主题 QSS 后置/前置应用；应用字体 9–20pt 与仅 header 字体放大（表头字体不被缩小）；排序箭头余量；宽窗最后列仍 stretch、窄窗不截断；用户拖动与点击排序仍生效；`QT_SCALE_FACTOR=1.5` 子进程 DPI 缩放。`[实跑]` 新测 9 个通过；全套 **359 tests OK**（lead 独立复跑 72.095s；本任务与构建并发复跑 97.511s 亦 OK）。
- 构建（1.3.11 完整超分版）：`build\venv-sr\Scripts\python.exe script\build_windows_installer.py --full --iscc "E:\softwares\Inno Setup 6\ISCC.exe"`；产物 `dist\installer\JMComic-qt-moonly-Setup-1.3.11.exe`，**192,655,240 B（183.73 MB）**，SHA256 `ABBA72A37FBBC564F57AD0DE26ECBF9D5059CEE6183EDCA42E651A06A09B6D81`，AppVersion `1.3.11`；构建耗时 **181.9s**（与全套测试并发执行；日志 `build/build_1311.log`，退出码 0）。旧 1.3.10 包 `JMComic-qt-moonly-Setup-1.3.10.exe`（192,660,110 B）保留未删。
- full smoke（`[实跑]`）：用户退出 1.3.10 后，lead 于 21:54:56–21:55:05 跑 `build\venv-sr\Scripts\python.exe -X utf8 script\smoke_windows_installer.py --full --timeout 120`，**PASS 9.4s**，exit 0；A/B 两阶段均 `Waifu2x init=0 initSet=0 encode=0 version=2.2.1`，B 阶段无 token→401、initialize→200、tools/list 10 工具；临时 LOCALAPPDATA，真实数据未动；18765 已释放；日志 `build/smoke_1311_full.log`。
- 未做/局限：未实际安装 1.3.11（用户 1.3.10 已退出，待用户手动安装）；实际 GUI 表头目视待用户安装后确认；不改超分/下载逻辑。

### 4.13 R11：下载页 EPUB 批量导出 / 进度列 / 暂停恢复（1.3.12，已提交 e2c8f89）

**状态：已完成（2026-12-24；425 全套 OK；verify PASS（修复后）；1.3.12 构建+full smoke 已完成；已提交 `e2c8f89` 并已推 `origin/moonly`；待用户安装手测）**（R11 基于 `45f098c` 的改动已提交 `e2c8f89`；63 新测 + 竞态回归 3 = 425 全套 OK（lead 83.829s；verify 79.680s）；lead 140 关联组 3 轮 OK；**1.3.12 全量构建 111.2s / exit 0，安装包 192,691,183 B / SHA256 `82EC38...C88BE`；full smoke PASS 9.3s / exit 0**；verify-r11 最终结论 **PASS（修复后）**，报告 `build/_r11_verify/FINAL_REPORT.md`；已推 `origin/moonly`，待用户安装手测）。

#### 用户需求与确认（2026-12-24，m06764 + ask_user_question）
- 用户 m06764 提需求：下载页 EPUB 批量导出按钮 + EPUB 进度列 + 暂停。lead 用 ask_user_question 确认 5 项：① 顶部加「全部导出 EPUB」+「暂停导出 EPUB」两按钮，右键「导出 EPUB（每章）」保留；② 表格照转换列对齐新增 4 列（EPUB 进度 / EPUB 章节 / EPUB 耗时 / EPUB 状态），表头可点击排序；③ 「全部导出 EPUB」只补缺/失败，不覆盖已有 EPUB（要重导仍用右键 overwrite=True）；④ 进度按导出项统计：每章原图版、超分版各算 1 项；⑤ 暂停 = 取消所有已排队 EPUB 任务 + 正在写的章在下一页检查点停下（不写半成品，旧 EPUB 保留）+ 暂停期间自动导出不排新任务，直到再次「全部导出 EPUB」或右键「导出 EPUB（每章）」恢复；暂停后状态列按磁盘实况显示，不新增“已暂停”状态。设计原文 `build/_r11_design.md`（gitignored）。

#### 实现（行号以 2026-12-24 已提交 e2c8f89 工作区为准）

**UI / 列 / 排序**
- `ui/ui_download.ui:239-269` 新增 `epubAllButton`（239）「全部导出 EPUB」与 `epubPauseButton`（255）「暂停导出 EPUB」，排在 `pushButton_4`（暂停转换）后，min 108×0、tooltip 说明范围；`:389-401` 连接 `Download.StartAllEpub` / `Download.PauseAllEpub`；`:338-357` 增 4 个表头（EPUB 进度 / 章节 / 耗时 / 状态）。`src/interface/ui_download.py:138-148`（控件）、`:202-203`（连接）、`:226-232`（文案/tooltip）、`:256-262`（新表头）由 uic 重生成，与 .ui 同步；`ui_download.py:157-158,181-188` 列数 15。
- `download_view.py:109` `setColumnCount(15)`；`_HEADER_BASE_WIDTHS`（`:80`）扩到 14 项 `(72,140,220,78,78,82,86,78,78,78,78,88,88,88)`，前 10 项不变；列 14 仍由 stretch+required 兜底；`_UpdateHeaderColumnWidths` 注释/逻辑按 15 列；`_HEADER_BASE_WIDTHS` 14 项只覆盖 0..13，末列 14 走 required。
- `download_view.py:35-51` 模块级 `SortableTableItem(text, sortKey)`：同类按 `sortKey` 比较；非同类按文本回退（**不能 `super().__lt__`**——PySide6 虚函数会递归回本重载 `RecursionError`）。`download_view.py:55-73` `EPUB_STATE_TEXT`（none→— / idle→未导出 / running→导出中 / done→已完成 / partial→部分完成 / partial_failed→部分失败 / failed→导出失败）与 `EPUB_STATE_SORT_PRIORITY`（running 0, failed 1, partial_failed 2, idle 3, partial 4, done 5, none 6）。`download_view.py:433-475` `_UpdateEpubColumns`：11 列 `{doneItems}/{totalItems}`，key `total==0 → (-1.0,0,0)` 否则 `(doneItems/totalItems, doneItems, totalItems)`；12 列 `{doneChapters}/{totalChapters}` 同法；13 列 `—` / `f"{elapsed:.1f}s"`，key `-1.0` / float；14 列状态文本+优先级 int。`UpdateTableItem` `:430` 调 `_UpdateEpubColumns`（0..10 列旧逻辑未动）；`Sort`（`:1067`）结构未改。
- 1020 默认宽度布局：`tests/test_epub_batch_ui.py` 的 `ButtonsAndColumnsTest.test_default_1020_width_buttons_and_checkboxes_fit_without_overlap` 覆盖三复选框+六按钮在 topCard 内、≥min、不重叠。

**状态层（`download_status.py` / `download_item.py`）**
- `download_item.py:84-87` 新增仅内存字段 `epubPending=0` / `epubFailedKeys=set()` / `epubElapsed=None`（不落库；进度/章节/done 每次按磁盘现算，重启后已导出文件仍显示）。
- `download_status.py:33-35` `__init__` 新增 `_epubJobs={}`、`_epubPaused=False`；读取处用 getattr 兜底（测试 Harness 可绕过 __init__）。
- `download_status.py:330-368` `GetEpubEligibleItems`：原图版=isDownloadComplete；超分版=isConvertComplete 且 `_HasWaifu2xImages`；epsIds 按 int 升序、每章先原图后超分；纯判定不抛。
- `download_status.py:370-451` `_EmptyEpubStats` / `GetEpubStats`：键 totalItems/doneItems/totalChapters/doneChapters/pending/failed/elapsed/state；done 只认 `BuildEpubPath(...)` 非空且 `os.path.isfile`（不解析 EPUB）；state 顺序：totalItems==0→none → pending>0→running → failed>0→(doneItems>0?partial_failed:failed) → doneItems>=totalItems→done → doneItems>0→partial → idle；totalChapters=至少 1 个 eligible 项的章数；doneChapters=至少 1 个 eligible 版本已存在文件的章数；failed 只数当前 eligible key ∩ epubFailedKeys；无 task/异常返回空统计不抛。
- `download_status.py:537-628` `_QueueEpubExport`：入口若 `_epubPaused` 先 `ResumeEpubExports()`；自动路径（backParam None）构造 `job={"bookId","epsId","variant","auto"}` 作 backParam；手动路径原地补 bookId/epsId，不改 batch/variant（batch 同一性保持）；`AddEpubTask` 返回 taskId>0 后 job 记 taskId/startedAt、`_epubJobs[taskId]=job`（**与回调 backParam 同一 dict**）、`epubPending += 1`、`UpdateTableItem`；返回 0 的路径不增 pending、不登记。
- `download_status.py:630-674` `_OnAutoEpubBack` / `_OnManualEpubBack`：先 `_FinalizeEpubJob`；`job["paused"]` 直接 return（迟到回调不更新 batch、不弹汇总/错误）；旧 2 参 `(st, msg)` 兼容；手动 batch 计数/顺序/文案保持。
- `download_status.py:676-739` `_FinalizeEpubJob`：`_finalized` 保证一次回调只结算一次；pending-1（下限 0）；Ok→discard 失败 key，否则 add；`epubElapsed=round(max(0.0, monotonic-startedAt), 2)`；UpdateTableItem；删 `_epubJobs[taskId]`；task 已删仅清 job 记录不报错；paused job 只清理记录、不改计数。
- `download_status.py:453-495` `_OnEpsProgress`：顶部 `if getattr(self, "_epubPaused", False): return queued`（暂停期间自动导出不排新任务）；UpdateTableItem 在调用前已由下载/超分完成钩子做过，进度列仍更新。
- `download_status.py:741-784` `PauseEpubExports`：`_epubPaused=True` → `TaskEpub().PauseAll()`（异常按 0）→ 遍历 `_epubJobs` 标 `job["paused"]`/`batch["paused"]` → 清空 `_epubJobs` → 所有 `epubPending>0` 的 task 归零并 UpdateTableItem；不新增 failedKeys、不改 epubElapsed；返回取消数。`:786-796` `ResumeEpubExports`：未暂停 no-op 返回 False（不碰 TaskEpub）；否则 `_epubPaused=False` + `TaskEpub().Resume()` 返回 True。

**TaskEpub 暂停（`task_epub.py`）**
- `:48,61-62` `QtEpubTask._pauseEpoch`、`TaskEpub._paused/_pauseEpoch`；`:70-150` `AddEpubTask`：暂停态 Log.Info 后 return 0（不登记、不加 key；`_activeLock` 内二次检查，与 PauseAll 原子）；新任务 `task._pauseEpoch=self._pauseEpoch`（`:145`）。
- `:160-180` `PauseAll`：`_paused=True`、`_pauseEpoch+=1`、清空 `tasks/flagToIds/_activeKeys`、返回 `len(tasks)`；不置 `_stopEvent`、不投递 "" 哨兵（worker 线程存活）；`:182-189` `Resume`（只清 `_paused`、不清 epoch、不复活旧任务）/ `IsPaused`。
- `:241-247` `_RunTask` 的 `cancel_check` 闭包 = `_stopEvent.is_set() or getattr(task,"_pauseEpoch",-1) != self._pauseEpoch`；旧任务在下一页 `_ProcessChapterImage` 前抛 `EpubExportCancelled` → `.part-*` 清理、旧 EPUB 保留；旧任务记录已清 → `_FinishTask` 的 `_GetTask` 返回 None 直接 return，不再 emit `epubBack`；`Stop()`（`:191`）/`Cancel()`（`:196`）旧语义不变。

**视图层（`download_view.py`）**
- `:748-821` `StartAllEpub`：入口 `ResumeEpubExports()`（`:756`）；按表行顺序（含隐藏筛选行）遍历 `downloadDict`；`GetEpubEligibleItems` 后 `BuildEpubPath` 存在 → skippedExisting++ 跳过；否则 `_QueueEpubExport(auto=False, overwrite=False, backParam=job, callBack=self._OnManualEpubBack)`，同一 batch 计数；不触发下载/超分；提示顺序：有入队→「已开始导出 EPUB：原图 a 章、超分 b 章」（skippedExisting>0 追加「（跳过已有 c 项）」）→ active→「EPUB 正在导出中，请稍候」→ eligible==0→「没有可导出的已完成章节」→ 全已有→「所有可导出的 EPUB 已存在，无需重复导出」→ 其他→ShowErrOne(「EPUB 导出失败：未能创建导出任务」)。
- `:823-826` `PauseAllEpub`：`PauseEpubExports()` + ShowMsg(「已暂停导出 EPUB」)；重复点安全；按钮文本不切换。
- `:685-746` `ClickExportEpub`：仅入口加 `ResumeEpubExports()`（`:694`）；其余原逻辑/覆盖/消息/顺序、右键菜单完全保留（旧测试锁定）。
- 开始/恢复：`StartAllEpub` 与 `ClickExportEpub` 入口都恢复；`ResumeEpubExports` 未暂停时 no-op（不调 TaskEpub()，旧 FakeTaskEpub 测试不受影响）。

**旧测试适配（不改产品语义）**
- `tests/test_download_header_width.py`：15 列断言（`:149`）、`widths[:10]` 设计列宽保留（`:169`）、列 10..13 与末列 14 required、宽窗改 2000（`:258`）、窄窗 900 横向滚动、DPI 子进程按 columnCount。
- `tests/test_epub_integration.py`：`FakeTable.setItem`（`:131-138`）承接 `UpdateTableItem` 的 EPUB 列刷新；自动回调 `backParam` 由 None 改为断言 job dict（bookId/epsId/variant/auto，`:379-386`）；其余 callBack equality/手动 batch 同一性不变。

#### 验证发现并回修：批量覆盖已有 EPUB 的统计读取/写入竞态（verify-r11，2026-12-24）
- 现象：lead 首轮 140 关联组（`build/_r11_targeted_lead.log`，`Ran 140 tests in 8.459s`）1 个失败 `ManualRealExportTest.test_manual_real_end_to_end_overwrite_and_waifu2x_cover`（`tests/test_epub_integration.py:1251`）：汇总期望「EPUB 导出完成（原图 2 / 超分 1）」，实得「原图 1 / 超分 1」；随后 3 轮复跑 OK，未复现。
- 根因（verify-r11）：`GetEpubStats` → `BuildEpubPath` → `_ReadEpubIdentifier` 在**主线程**读取已有 EPUB 以判定/生成路径，同时 worker 正在对同一路径 `os.replace`；Windows 下主线程读句柄未带 `FILE_SHARE_DELETE` → `os.replace` 抛 `PermissionError` → 被当作“EPUB 被占用”失败（可导致右键批量覆盖汇总少 1）。探针 `build/_r11_verify/race_probe_export.py`、`race_probe_os.py`。
- 回修（impl-r11-state，已落盘 2026-12-24 00:46；build-r11 复核）：`src/tools/epub_export.py:66` 新增模块级 `_EPUB_IO_LOCK = threading.RLock()`；`:224-238` `_ReadEpubIdentifier` 整个 zip 读取持锁（`:230`）；`:241-287` `BuildEpubPath` 的 `isfile→读标识→候选存在性检查` 整段持锁（`:268`）；`:740-743` `BuildEpub` 末尾 `os.replace(tmpPath, outPath)` 持锁（`:742-743`）；图片解码/压缩/写临时文件等耗时步骤不持锁。回归 `tests/test_epub_io_lock.py`（`EpubIOLockTest` 3 用例：reader 持锁读→replace 等待后成功换新；高频并发读+连续覆盖无 busy 且 identifier 不空；`BuildEpubPath` 整段同锁、同线程 RLock 重入不锁死）；**lead 已单独复跑新锁测试 3/3 OK**，build-r11 实跑该 3 用例 + `test_mcp_tools` 73 = 76 OK（1.381s，`build/_r11_build_docs_check.log`）；425 全套 lead 复跑 OK（`Ran 425 tests in 83.829s`，`build/_r11_fulltest_lead.log`），verify 最终全量 OK（`Ran 425 tests in 79.680s`，`build/_r11_verify/full_test_final.log`）。verify 最终结论 **PASS（修复后）**，报告 `build/_r11_verify/FINAL_REPORT.md`（无 FAIL/无阻断）；锁内真实持句柄 0.45s 探针 `race_probe_lock.py` / `race_lock_hold_out5.log` VERDICT PASS；独立对抗 `adv_state_unit` 12/12、`adv_view` 13/13、`adv_real_e2e` 6/6、`external_busy` PASS。
- 影响：1.3.12 包含此修复（README/§4.13 记一条“修复批量覆盖已有 EPUB 时统计读取与写入的竞态”）。

#### 测试（63 新测 + 竞态回归 3 = 425 全套）
- `tests/test_epub_batch_ui.py` 22：ButtonsAndColumnsTest（按钮/表头/15 列/1020 布局/右键菜单/SortableTableItem 混合类型递归）、StartAllEpubTest（只补缺 overwrite=False 跳过已有/全已有/无 eligible/active/未能创建）、PauseResumeTest（暂停按钮/pending 归零磁盘状态/迟到回调丢弃/全部导出恢复/右键恢复仍覆盖）、EpubColumnsTest（进度/章节/耗时/状态文本与数值排序/0 eligible/回调更新/重启磁盘既存）、RealEpubBatchUiTest（真实 TaskEpub 端到端）。
- `tests/test_epub_progress_state.py` 34：DownloadItem 字段、GetEpubEligibleItems 顺序/排除/健壮、GetEpubStats 状态演进与章节口径/pending 优先/失败/仅超分章/elapsed/异常空统计、QueueTracking（自动 job+pending/返回 0 不计/重复去重/手动原地补字段保持 batch 同一性/暂停中入队先恢复）、FinalizeEpubJob（成功失败转换/幂等/失败→重试成功清键/task 缺失/非 dict/paused 不更计数/旧 2 参兼容/暂停迟到回调）、PauseResume（未暂停 no-op/pending 归零+job 标记+清记录/自动不排/自动开关关闭/异常安全）。
- `tests/test_epub_pause.py` 7：运行+排队 PauseAll 后 IsBusy/IsKeyActive 清、无输出/tmp、旧回调不调、Resume 后同 key 可重新导出；暂停时 AddEpubTask 返回 0、Resume 后可入队；Build 中间暂停只到下一页前、不产生新文件、tmp 清理；epoch 隔离；完成未送达回调被暂停抑制；Stop/Cancel 旧语义。
- 竞态回归 `tests/test_epub_io_lock.py` 3（`EpubIOLockTest`）：reader 持锁读→worker replace 等待后成功换新；高频并发读+连续覆盖无 `EPUB_BUSY`、identifier 不空；`BuildEpubPath` 的 isfile→读标识整段同锁（同线程 RLock 重入不锁死）。

#### 验证（2026-12-24）
- `[实跑]` 回修前全量（不含 `test_epub_io_lock` 3 个）：view/verify 复跑 `build/_r11_verify/full_test.log` → `OK`（77.578s，日志 1287-1289 行）；回修后 **425 全套** = 359 既有 + 63 新测 + 3 竞态回归：lead 复跑 `build/_r11_fulltest_lead.log` → `Ran 425 tests in 83.829s` / `OK`（951-953 行）。
- `[实跑]` 竞态回归 + 版本断言（build-r11）：`build/venv-sr/Scripts/python.exe -X utf8 -m unittest tests.test_epub_io_lock tests.test_mcp_tools -v` → `Ran 76 tests in 1.381s` / `OK` / exit 0（3 竞态回归 + 73 `test_mcp_tools`，含 `app_version == "v1.3.12"`；日志 `build/_r11_build_docs_check.log`）。
- `[实跑]` lead 140 关联组（batch_ui 22 + progress_state 34 + pause 7 + header_width 9 + integration 28 + epub_export 40）：`build/_r11_targeted_lead_1/2/3.log` 均 `Ran 140 tests ... OK`（9.181s / 9.183s / 9.198s）。
- `[实跑]` 首轮 140 组：`build/_r11_targeted_lead.log` `Ran 140 tests in 8.459s`，1 failure（上述覆盖竞态，见上）；`_r11_repro_1/2/3.log` 各 1 test OK（0.187/0.168/0.169s）；`_r11_combo_1/2/3.log` 各 64 tests OK（2.310/2.290/2.303s）；`_r11_verify/single_run1.log` 1 test OK。
- `[实跑]` verify-r11 最终 **PASS（修复后）**：`build/_r11_verify/FINAL_REPORT.md`（无 FAIL/无阻断）；最终全量 `Ran 425 tests in 79.680s` / `OK` / exit 0（`build/_r11_verify/full_test_final.log`）；独立对抗 `adv_state_unit` 12/12、`adv_view` 13/13、`adv_real_e2e` 6/6、external busy PASS；锁内 0.45s 持句柄竞态探针 PASS。
- 已提交 `e2c8f89` 并已推 `origin/moonly`；未做真实 GUI 手测（待用户安装，含真实 DPI/1020 横向滚动目视）。

#### 1.3.12 全量构建与 full smoke（2026-12-24）
- `[实跑]` 全量构建（build-r11）：`build\venv-sr\Scripts\python.exe script\build_windows_installer.py --full --iscc "E:\softwares\Inno Setup 6\ISCC.exe"`（cwd 仓库根；日志 `build/build_1312.log`）→ exit 0，`构建完成（111.2s）`（外层 Stopwatch 111.4s）；产物 `dist\installer\JMComic-qt-moonly-Setup-1.3.12.exe`，**192,691,183 B（183.76 MB）**，SHA256 `82EC38D9AF4E113D6729A067161F77A06F2D4D3263180D0CC690CCAAFE9C88BE`，AppVersion `1.3.12`；旧 1.3.11（192,655,240 B）与 1.3.10/1.3.9/1.3.8 包均保留未动。构建开始时用户 1.3.11 仍在运行（PID 50320，18765 监听），build-r11 未杀进程；lead 于 00:54:45 确认用户已退出（`NO_JMC_PROCESS` / `PORT_18765_FREE`）后才跑 smoke。
- `[实跑]` full smoke（build-r11）：`build\venv-sr\Scripts\python.exe -X utf8 script\smoke_windows_installer.py --full --timeout 120` → exit 0，`SMOKE OK（9.3s）`（外层 9.5s），日志 `build/smoke_1312_full.log`；A 阶段空临时 LOCALAPPDATA 冻结启动 → data/logs 生成、full 超分 `init=0 initSet=0 encode=0 version=2.2.1`、18765 未监听；B 阶段预置 config.ini（McpEnable=1）→ MCP 127.0.0.1:18765 监听、无 token 401 / initialize 200 / tools/list 10 工具（get_status…get_settings）、无 ModuleNotFoundError/Traceback、18765 已释放；两阶段均 kill 测试进程；临时 LOCALAPPDATA 位于 `build\windows-installer\smoke\{fresh,mcp}\localappdata`（真实 `%LOCALAPPDATA%` 未动，日志注明其冒烟前已存在）；smoke 后无 JMComic 残留进程、18765 空闲。

#### verify-r11 独立验证最终结论（2026-12-24，PASS）
- 结论：**PASS（修复后）**，无 FAIL、无阻断；报告 `build/_r11_verify/FINAL_REPORT.md`（verify-r11 / task-41，验证 00:20–01:03）。R11 用户已确认需求全部满足；唯一曾 FAIL 的竞态为已关闭缺陷（修复前证据保留在报告 §2）。
- 最终全量：`Ran 425 tests in 79.680s` / `OK` / exit 0（`build/_r11_verify/full_test_final.log`；18 模块 425 = 359 既有 + 63 新测 + 3 竞态回归）；`tests.test_epub_io_lock` 连跑 3 遍全 OK（`build/_r11_verify/io_lock_3x.log`，约 0.86s/遍）。
- 竞态复验：锁感知探针 `race_probe_lock.py`（`race_lock_hold_out5.log`）在 `_ReadEpubIdentifier` 的 `ZipFile` 内真实持句柄 0.45s → worker 在 `os.replace` 前等待（`replaces=0`，无报错），释放后才替换（`dt_from_gate_release=0.000`），最终 `EPUB 导出完成（原图 1 / 超分 0）`、无错、无失败 key、新 EPUB 正确替换旧文件 → **VERDICT: PASS**；外部真实占用仍报 `EPUB_BUSY_MESSAGE` 并保旧文件（`adv_external_busy.py` PASS）。
- 独立对抗（不依赖新增测试 harness）：`adv_state_unit.py` **12/12** OK、`adv_view.py` **13/13** OK、`adv_real_e2e.py` **6/6** OK（真实 `TaskEpub`+`BuildEpub` 中途暂停/恢复/覆盖、暂停抑制自动导出、重复点击、失败重试不覆盖已有、删任务记录、Cancel/Stop），均在 `build/_r11_verify/`。
- 残余低风险观察（均不阻断，报告 §5/§6）：① 同一失败回调若被**重复投递**（非 TaskEpub 正常路径），仅状态幂等、仍会再次 `ShowErrOne` 弹错；不重复改 pending/failed/elapsed；② `_QueueEpubExport` 契约外传非 dict/None `backParam` 会入队但不登记 `_epubJobs`/不增 pending（无生产调用方）；③ 1020 默认宽下 15 列总宽 > viewport，出现横向滚动条（最后列不压到所需宽以下），更窄窗由 Qt 最小宽阻止；真实 DPI/字体缩放待用户手测；④ `PauseAll` 不 join worker：若任务已越过最后取消检查点（正在写尾部文本/已进入 `os.replace`），暂停后文件可能仍落盘，但任务记录已清、无迟到回调，状态列按磁盘实况（可能显示已完成/部分完成）；⑤ 修复后**未重复长时压力**（仅 425 全量 + io_lock 3 遍 + 0.45s 锁内探针；修复前曾 240 单测 + 20 组测自然跑 0 失败）。

#### 未做 / 局限
- 1.3.12 已构建 + full smoke PASS + verify PASS，已提交 `e2c8f89` 并已推 `origin/moonly`；尚未用户实装/真实 GUI 手测（安装版，含真实 DPI/1020 横向滚动目视）；仅剩用户安装手测。
- verify-r11 最终结论 **PASS（修复后）**（task-41），报告 `build/_r11_verify/FINAL_REPORT.md`；无 FAIL/无阻断，竞态已关闭；残余低风险观察见上，真实 GUI/DPI 手测待用户。
- 首轮 140 组 1 次偶发失败已定位为上述读取/写入竞态并回修；verify 锁内真实持句柄 0.45s 探针 PASS + 425 全量 OK，缺陷已关闭；修复后未重复长时压力（仅 425 全量 + io_lock 3 遍 + 0.45s 探针）。
- 未做真实 GUI 人工手测（双按钮/4 列/排序/暂停恢复/1020/2000 布局仅 offscreen 测试）；1.3.12 安装包仅 full smoke 临时 LOCALAPPDATA 启动验证，未实装/未验证真实安装后的 GUI。
- 不改 EPUB builder/格式、下载/超分列、表头字体、自动导出触发/开关语义（除暂停抑制）、DB schema、旧 EPUB 迁移；不做单任务暂停（只全局暂停+再次导出恢复）；不新增“已暂停”状态。


### 4.14 R12：登录线路自动回退/启动探测 + 下载页「只看未完成/失败」/「重试失败项」/紧凑模式 + 英文/繁中补齐（1.3.13）

**状态：已实现并验证（2026-12-24；R12 85 新测 / 510 全套 OK（lead 102.267s；verify 最终工作树 99.016s）；verify-r12 PASS（8 探针 1469/0；low 2、无 blocker/high/medium）；1.3.13 已构建（144.5s / exit 0，192,702,308 B / SHA256 `993F21...951372`，AppVersion 1.3.13）+ full smoke PASS（9.8s / exit 0）；**代码已提交 `3a9542b0`（31 文件 +5605/−1575）、本文件随文档回填提交（hash 见 `git log`），准备一并推送 `origin/moonly`；待用户安装手测**；版本/README/SKILL/文档 v0.11 已回填）**（R12 基于 1.3.12 文档回填提交 `b97a3d2`；R11/1.3.12 已关闭见 §4.13）。

#### 用户需求与确认（2026-12-24，m07291 + m07437）
- 用户 m07291 提 4 项：① 登录失败按内置线路列表自动切换（并加启动轻量探测）；② 下载页「只看未完成/失败」筛选；③ 「重试失败项」；④ 下载页紧凑模式；并要求补齐英文/繁中翻译。
- lead 用 `ask_user_question` 确认细节，用户 m07437 全部确认按推荐，共 7 点（设计原文 `build/_r12_design.md`，gitignored）：登录失败自动回退仅作用于登录、按 `GlobalConfig.Url2List` 候选顺序（当前线路优先、其余 1..4 升序；5/6/反代保留当前项再列 1..4，不按 URL 去重）；启动轻量探测开关；下载页新增第 4 项「只看未完成/失败」；「重试失败项」仅重试本次运行导出失败且仍可导出的项（覆盖重试）；紧凑模式隐藏 6 个次要列并降低行高；新增 3 个设置默认值（`LoginRouteAutoFallback=1`、`LoginRouteHealthCheck=1`、`DownloadCompactMode=0`）；英文/繁中补齐含本次新增文案。

#### 实现（行号以 2026-12-24 R12 最终工作区为准；代码已提交 `3a9542b0`）

**设置（`src/config/setting.py`）**
- `LoginRouteAutoFallback = SettingValue("ProxySetting", 1, False)`（`:187`，默认 1=开；即时生效，下一次登录使用）。
- `LoginRouteHealthCheck = SettingValue("ProxySetting", 1, False)`（`:189`，默认 1=开；即时生效，下次启动探测使用）。
- `DownloadCompactMode = SettingValue("DownloadSetting", 0, False)`（`:208`，默认 0=关；即时生效并记住）。
- 其余设置默认值不变（`SaveNameWithJM=1`、`EpubAutoAfterDownload=1`、`GetInfoRetryCount=2` 等）；旧配置缺新键取默认。

**登录线路纯函数（新 `src/server/login_route.py`，86 行，无 Qt 依赖）**
- `LOGIN_PROBE_TIMEOUT = 3.0`（`:8`）。
- `GetLoginRouteCandidates(selectedIndex, url2List=None)`（`:28`）：`url2List` 缺省取 `list(GlobalConfig.Url2List.value)`；selected 在 1..N → `[(selected, urls[selected-1])] + 其余按 1..N 升序`（例 2→2,1,3,4；4→4,1,2,3）；selected 不在 1..N（5 CDN / 6 US 反代 / >=7）→ 当前项 URL 用 `GlobalConfig.GetApiUrl2(selected)`（空/异常则跳过当前项），再列 1..N；**不按 URL 去重**（5/6 与分流 3 同 host 仍保留 5/6 与 1..4）。
- `IsLoginRouteFailure(raw)`（`:59`）：非 dict/空 → False；`httpStatus` 非法按 0；`httpStatus ∈ {403,408,425,429}` 或 `>=500` → True（即使 `st==Ok`）；`st==Status.Ok` → False；`st ∈ {TimeOut, NetError, ConnectErr, DnsError, ResetErr, SSLErr, EchError, SNIError, ProxyError, ParseError}` → True；其余（尤其 `Status.Error` + httpStatus 200（密码错/业务错）或 401）→ False，不重试。
- `IsLoginProbeHealthy(raw)`（`:75`）：非 dict/空 → False；`1 <= httpStatus < 500` → True（401/403/200 可达；0/5xx 不可达；不要求 `st==Ok`、不排除 4xx）。

**请求/处理器（`src/server/req.py`、`src/server/user_handler.py`）**
- `_GetTaskHttpStatus(task)`（`user_handler.py:29`）：优先 `task.res.raw.status_code`，否则 `task.res.code`，异常/缺失 → 0。
- `LoginReq2.__init__(self, userId, passwd, apiIndex=None)`（`req.py:565-566`）：`apiIndex=None` 时保持旧构造（`GlobalConfig.GetApiUrl() + "/login"`，`super` 按当前 Setting 算路由）；显式 `apiIndex` 时用 `GlobalConfig.GetApiUrl2(int(apiIndex))`，并在 `super` 之后按该候选重建路由：`SetIndex(index, Setting.ProxyImgSelectIndex.value)`；反代候选若 URL 无 `?` 且不以 `/` 结尾则补尾斜杠，非反代候选恢复为无尾斜杠 `url`；`isCdnIp` 用 `GetProxyIpList()`，否则 `GetDohIpList()`；重新 `SetCurlOpt(IsOpenHTTP3, EnableEch, echConfig, ipList, isDohIp)`；记 `self.apiIndex = apiIndex`；弹出 `authorization`。原因：当前分流与候选不同（或 5/6 反代回退到 1..4）时不能沿用 `super` 按当前 Setting 算出的 `proxyUrl`/CDN 尾斜杠/IP/curl 配置（实测 selected=6 回退候选 1..4 必须去掉反代路由）；实现新增 8 个路由测试。
- `LoginRouteProbeReq.__init__(self, url=None, apiIndex=None)`（`req.py:606-607`）：`url` 可为 URL 字符串/整数 index/None，`apiIndex` 优先；`GET url.rstrip("/") + "/login"`；`super` 之后设 `isParseRes=False`、`timeout=LOGIN_PROBE_TIMEOUT`、弹出 `authorization`/`Authorization`、`isApi=False`（不污染 API 速度统计/自动 reset；放 super 之后让 `SetIndex`/`GetDohIpList` 仍正常执行）。不带 params/body/凭据。
- `LoginReq2Handler`（`user_handler.py:198`）：入口 `data = {"st": task.status, "httpStatus": _GetTaskHttpStatus(task)}`（`:200`），原有 `st/user/errorMsg` 等字段与所有分支语义不变（HTTP 200 + JSON code≠200 仍 `Error`；解析失败仍 `ParseError`；传输异常仍 `task.status`；HTTP 401 仍 `Error` + `httpStatus=401` → 不重试）。
- `LoginRouteProbeHandler`（`user_handler.py:245`）：只 emit `{"st": task.status, "httpStatus": _GetTaskHttpStatus(task)}`，不改 `task.status`；仅 `if task.bakParam:` 才 `taskBack.emit(task.bakParam, ...)`。

**登录自动回退（`src/view/user/login_new_widget.py`）**
- `__init__`（`:43-51`）新增 `_loginInFlight`、`_loginCandidates`、`_loginAttemptIndex`、`_loginRouteIndex`、`_loginInitRouteIndex`、`_loginUserId/_loginPasswd` 快照、`_loginRequestSeq`、`_loginRequestGeneration`。
- `Login()`（`:81`）：`_loginInFlight` 为真时若 `requestGeneration` 未变（或为 None）直接 return（防连点/重复 Loading）；若 generation 已变（登出/切换会话后旧回调已被 `TaskHttp` 丢弃）则重置 inFlight 继续，避免旧标记卡死登录。先调 `getattr(owner, "CancelLoginRouteProbe", None)`（无此方法的 fake owner 也能登录），快照账号密码，读取 `ProxySelectIndex` 取候选；`LoginRouteAutoFallback==0` 只保留首条；候选空按失败收尾；置状态、`QtOwner().ShowLoading()` 一次、`_StartLoginAttempt()`。
- `_StartLoginAttempt()`（`:121`）：按当前 `_loginAttemptIndex` 取 `(routeIndex, _url)`，`_loginRouteIndex=routeIndex`；`req.LoginReq2(_loginUserId, _loginPasswd, apiIndex=routeIndex)` → `AddHttpTask(request, self.LoginBack)`（仍一参回调）。
- `LoginBack(raw)`（`:130`）：若不在 inFlight：`_loginRequestSeq==0` 走 `_LegacyLoginBack`（兼容旧直接调用单次处理）；否则 Log.Warn 忽略过期回调。非 dict 规整为失败。`st==Ok` → `_FinishLoginSuccess`；否则若开关开、非最后候选且 `IsLoginRouteFailure(raw)` → 递增 attemptIndex，**不 CloseLoading、不 CheckShowMsg、不弹错、不结束 inFlight**，Log.Warn 后 `_StartLoginAttempt()`；否则 `_FinishLoginFailure`（CloseLoading + CheckShowMsg 一次，复位 inFlight、清状态）。`_LegacyLoginBack`（`:154`）按旧逻辑单次处理（CloseLoading/CheckShowMsg/成功流程/复位）。
- `_FinishLoginSuccess(raw)`（`:165`）：记 `routeIndex`、`switched = attemptIndex>0 and routeIndex != 初始 ProxySelectIndex`；CloseLoading → CheckShowMsg(raw) → `_ApplyLoginSuccess(..., switchedRouteIndex=routeIndex if switched else None)` → finally 复位 inFlight/清状态；若 switched 则 `QtOwner().ShowMsg(QCoreApplication.translate("LoginNewWidget", "已自动切换至{}", None).format(Str.GetStr(Str.Route).format(routeIndex)))`。
- `_ApplyLoginSuccess`（`:182`）：switched 时先 `Setting.ProxySelectIndex.SetValue(switchedRouteIndex)` 并选中 `owner.radioButton_{routeIndex}`；随后原成功流程（存 UserId/Password（用快照账号密码；SavePassword 关闭写空）、SetUser、SetLogin、OpenIndex、navigationWidget.LoginSucBack）；全部用快照，用户中途改输入框不影响回退一致性；无回退不改 ProxySelectIndex、不提示。
- 关键不变量：每次 Login 最多 `len(candidates)` 次请求；密码错/业务错（Error+200 或 401）只 1 次；全失败只对最后一条 CheckShowMsg、只关一次 Loading；所有结束路径 `_loginInFlight=False`；中间失败无 ShowMsg；回退成功只发一次切换提示。

**启动健康探测（`src/view/user/login_new_view.py`）**
- `__init__`（`:44-46`）新增 `_loginRouteProbeGen=0`、`_loginRouteProbeResults={}`、`_loginRouteProbeExpected=0`；`Init()` 末尾 `StartLoginRouteProbe()`（`:83`）。
- `StartLoginRouteProbe()`（`:86`）：`LoginRouteHealthCheck==0` 直接 return；仅当前 selected 在 1..len(Url2List) 探测（5 CDN/6 US 反代/>=7 不探测、不改，尊重手动选择）；gen+1、清 results、expected=len(urls)；对 i=1..N 并发 `AddHttpTask(req.LoginRouteProbeReq(GlobalConfig.GetApiUrl2(i)), self.OnLoginRouteProbeBack, backParam=(gen, i))`。
- `CancelLoginRouteProbe()`（`:107`）：gen+1、清 results/expected；旧回调因 gen 不匹配全部忽略（`Login()` 首步调用，使启动探测未完成结果失效）。
- `OnLoginRouteProbeBack(raw, backParam=None)`（`:112`）：backParam 必须二元 tuple/list；gen 不等于当前或 expected<=0 → return；记录 `results[index]=IsLoginProbeHealthy(raw)`；未收齐 → return；收齐后 `expected=0`（忽略重复/迟到）；重读当前 `ProxySelectIndex`（结果回来时用户可能已手改），不在 1..len(results) → 不改；当前线路健康 → Log.Info 不改；取所有 healthy 的升序最小 index，空 → Log.Warn 不改，否则 `Setting.ProxySelectIndex.SetValue(newIndex)`、选中 `radioButton_{new}`、`QtOwner().UpdateProxyName()`、`QtOwner().ShowMsg(translate("LoginNewWidget", "已自动切换至{}").format(Str.GetStr(Str.Route).format(newIndex)))`、Log.Info。不弹错误。

**设置 UI（`ui/ui_login_new.ui` + `src/interface/ui_login_new.py` 重生成；`src/view/user/login_proxy_new_widget.py`）**
- 登录→分流页 `scrollAreaWidgetContents_3`/`verticalLayout_10` 末尾（`echBox` 后）新增 `line_12`、`loginAutoFallbackBox`（「登录失败时自动切换线路」，tooltip 说明线路失败才重试、密码错等不重试）、`loginRouteProbeBox`（「启动时检测登录线路」，tooltip 说明启动 GET 各 /login 不带账号、分流 1–4 不可达切第一条可达、可关闭）；taborder 追加两控件（`ui_login_new.ui:1490-1521,1616-1617`；`ui_login_new.py:1003-1013,1083-1084,1217-1223`）。
- `LoginProxyNewWidget.__init__`（`:114-118`）：`clicked` → `partial(SaveLoginRouteSetting, setItem, box)`（只连接一次）；`SaveLoginRouteSetting`（`:326`）→ `setItem.SetValue(int(button.isChecked()))`（即时持久化，不弹保存成功、不触发无关设置保存）；`LoadSetting`（`:286`，回显 `:318-323`）用 blockSignals 回填两个 checkbox；运行时默认勾选由 Setting 决定（旧配置缺键 = 1）。

**下载页 UI（`ui/ui_download.ui` + `src/interface/ui_download.py` 重生成）**
- 第一行 `horizontalLayout_5` 在 `someDownButton` 后新增 `compactCheckBox`（QCheckBox「紧凑模式」，minWidth 80，tooltip「隐藏时间、章节、速度、耗时等次要列，并减小行高」）与 `epubRetryButton`（QPushButton「重试失败项」，minWidth 92，tooltip「重试本次运行中导出失败的 EPUB 项目（覆盖重试）」）；`comboBox` minWidth 96→136 并新增第 4 项「只看未完成/失败」（`ui/ui_download.ui:68,89,131-159`；`ui_download.py:75-85,224-239`）。不改第二行按钮布局/表头/15 列。
- `DownloadView.__init__`：代码连接 `compactCheckBox.clicked→ToggleCompactMode`、`epubRetryButton.clicked→RetryFailedEpub`；设 `_compactMode=False`、`_compactSavedWidths=None`；构造完按 `Setting.DownloadCompactMode` 设 checkbox 并 `ApplyCompactMode(...)`（启动恢复，不写 Setting）。

**紧凑模式（`download_view.py`）**
- 常量（`:80-90`）：`_HEADER_BASE_WIDTHS` 保持 R11 的 14 项不变；`_COMPACT_HIDDEN_COLUMNS=(1,4,5,8,9,13)`（时间/下载章节/下载速度/转换章节/转换耗时/EPUB 耗时）；`_COMPACT_ROW_HEIGHT=28`、`_NORMAL_ROW_HEIGHT=34`；`_COMPACT_TITLE_COLUMN=2`、`_COMPACT_TITLE_WIDTH=140`。
- `_HeaderBaseWidths()`（`:263`）：紧凑模式下把第 2 列（标题）设计宽由 220 暂降为 140，其余沿用 `_HEADER_BASE_WIDTHS`；`_UpdateHeaderColumnWidths` 改用它作下限（`:222` 调用），`_HEADER_BASE_WIDTHS` 常量本身不改。
- `ApplyCompactMode(enabled)`（`:271`）：只改 UI、不读不写 Setting；同步 checkbox（blockSignals）；进入时保存当前各列宽到 `_compactSavedWidths`；行高设 28/34；对 0..count-1 `setColumnHidden(c, enabled and c in hidden)`；紧凑时把标题列宽压到 `max(140, _HeaderRequiredWidths()[2])`（仅在当前更宽时）；退出时对进入前保存宽度中“比当前更宽”的列恢复（只恢复被紧凑压小的列，不回退用户拖动/主题变宽；`_compactSavedWidths=None`）；最后 `_UpdateHeaderColumnWidths()`。不清数据/不重排。
- `ToggleCompactMode(checked=None)`（`:339`）：`checked is None` 时读 checkbox 当前状态；`ApplyCompactMode(enabled)` 后 `Setting.DownloadCompactMode.SetValue(int(enabled))`。
- **偏离/补充设计**：设计未定标题列 140；实现为满足 1020 宽 + `dark_teal` 主题水平滚动条 `maximum()==0`，在紧凑模式额外把标题列设计宽 220→140（README 已注明）；`_HEADER_BASE_WIDTHS` 仍不变、退出恢复原列宽；1020 下默认/暗粉/暗青三主题均实测无横向滚动条（空表与有行）。

**「只看未完成/失败」筛选（`download_view.py`）**
- `_EPUB_UNFINISHED_STATES = ("idle", "running", "partial", "partial_failed", "failed")`（`:90`）。`_IsEpubUnfinishedOrFailed(info)`（`:1290`）：`stats = GetEpubStats(info)`（异常/非 dict → False）→ `totalItems > 0 and state in _EPUB_UNFINISHED_STATES`；`none`/`done` 为 False。
- `_IsSearchMatch(info)`（`:1274`）：沿用原搜索口径（bookId / 简繁归一后的 title / author，`Converter('zh-hans')`）；空搜索恒匹配。`CheckHideItem(self, tableItem=None)`（`:1337`）：新增 `sortId == 3` 分支，`isFind and _IsEpubUnfinishedOrFailed(info)` 才显示；0=全部 / 1=未完成（原下载状态口径）/ 2=已完成 原逻辑保持不变；搜索与第 4 项叠加；`item is None` 跳过。
- 动态刷新：`_UpdateEpubColumns` 末尾调 `_UpdateEpubFilterVisibility(info, stats)`（`:1304`，已拿到 stats）：仅当 `comboBox.currentIndex()==3`、有 `tableWidget` 且 `info.tableRow` 有效时，`visible = _IsSearchMatch(info) and totalItems>0 and state in _EPUB_UNFINISHED_STATES`，只对该行 `setRowHidden(row, not visible)`；不重算全表、不再取 stats。running/partial→done 立即隐藏；done→idle/partial 重新显示；搜索不匹配仍隐藏；缺 task/轻量 harness 安全跳过。

**「重试失败项」（`download_status.py` + `download_view.py`）**
- `DownloadStatus.GetEpubRetryItems(task)`（`download_status.py:369`）：`eligible = GetEpubEligibleItems(task)`；无 eligible 或 `getattr(task, "epubFailedKeys", None)` 为空 → []；按 eligible 顺序保留 `item in failedKeys` 的 `(epsId, variant)`；纯判定不改状态；异常 Log.Error → []。
- `DownloadView.RetryFailedEpub()`（`download_view.py:938`）：① `ResumeEpubExports()`，并防御性 `self._epubPaused = False`（即使 Resume 被 mock/覆盖，后续 `_QueueEpubExport` 不再重复恢复）；② 按表格行序 0..rowCount-1 遍历（**含隐藏行**，忽略搜索/筛选/选中）；取 task → `GetEpubRetryItems(task)`；对每项 `key=(str(task.bookId), epsId, variant)`，`TaskEpub().IsKeyActive(key)` 为真 → 跳过并置 `activeFailed=True`；否则构造 `job={"batch": batch, "variant": variant}`，调 `_QueueEpubExport(task, epsId, variant, auto=False, overwrite=True, backParam=job, callBack=self._OnManualEpubBack)`；`taskId>0` → `batch["total"]+=1`、按 variant 计 `startedOriginal/startedWaifu`、记入 touched；③ 对涉及 task `UpdateTableItem(task)`；④ 提示（每次调用一次）：有入队 → `ShowMsg(translate("DownloadView", "已重试失败 EPUB：原图 {} 章、超分 {} 章").format(startedOriginal, startedWaifu))`；无入队但跳过 active → `“EPUB 正在导出中，请稍候”`；否则 → `“没有需要重试的 EPUB 失败项”`。
- 不触发下载/超分；不改 `epubFailedKeys`（成功的 `_FinalizeEpubJob` 照旧 discard 清键并刷新表格；失败保留，可再次点击重试）；`overwrite=True` 覆盖旧 EPUB；暂停中点击会先恢复自动导出；`ClickExportEpub`/`StartAllEpub` 原逻辑不动。

**翻译（`script/build_translate.py`、`translate/*.ts`、`res/tr/tr_*.qm`）**
- `script/build_translate.py:44-49` 新增 `RUNTIME_TRANSLATION_SOURCES = [download_view.py, login_new_widget.py, login_new_view.py]`；`ui_hk.ts` 与 `ui_en.ts` 两次 `lupdate` 均在 `ui` 目录后追加这 3 个源文件（`:78-86`）；只扫明确列出的源文件，不把历史硬编码日志/提示纳入。
- `translate/str_{en,hk}.ts`：291→289 条/文件（`-no-obsolete` 清理 4 条 R7 遗留旧更新检查条目；补 2 条 `正在更新配置`/`配置已更新`（`cls.obj`））；`translate/ui_{en,hk}.ts`：729→761 条/文件（R12 新增 13 条 + R11 按钮/表头/提示与既有硬编码、历史缺口补齐；清理 obsolete）。4 份 `.ts` 共 1050 条/语言（`str` 289 + `ui` 761；四文件 2100 条译文），全部译完、无 `unfinished`、无空译文；`res/tr/tr_en.qm` 79,182→84,917 B、`tr_hk.qm` 62,665→66,264 B 重新生成（`lrelease`）。
- R12 新增 13 条：`Download`「只看未完成/失败」「紧凑模式」+tooltip、「重试失败项」+tooltip（5 条）；`DownloadView` 3 条重试提示；`LoginNew` 两开关文案+tooltip（4 条）；`LoginNewWidget`「已自动切换至{}」（1 条）。历史/关键译文 55 条（42 条既有缺口 + 13 条 R12）由 `tests/test_translation_sync.py` 锁定；港繁由 `fill_hk_translations` 简转繁后人工校对，英文为定稿译文（如「只看未完成/失败」→ `Incomplete/Failed`、「紧凑模式」→ `Compact Mode`、「重试失败项」→ `Retry Failed Items`、「已自动切换至{}」→ `Automatically switched to {}`）。
- 运行时文案上下文固定：`DownloadView`（3 条重试提示）、`LoginNewWidget`（切换提示）；新增直调 `QCoreApplication.translate` 时上下文必须与 `.ts`/测试一致。

#### 测试（新增 85 例，总 510）
- `tests/test_login_route_fallback.py` 32：LoginRouteCandidateTests（4：selected 1/2/4 顺序；5/6 保留当前项且同 host 不去重；自定义 Url2List 不去重；越界且当前 URL 为空时跳过当前项）、IsLoginRouteFailureTests（1 个大矩阵：Ok/密码错 200/503/504/TimeOut/NetError/…/403/408/425/429/401/非数字/null）、LoginNewWidgetFallbackTests（15：超时→候选 2 成功并保存/提示/只关一次 Loading；密码错不重试；全超时耗尽后再次 Login 从 1 开始；关闭开关只 1 次；双击只 1 请求/1 Loading；无 CancelProbe 的 owner 仍可登录；selected 5/6 候选及回退；2 失败→1 成功；3 首条成功不改不提示；混合 HTTP 失败后成功；HTTP 401 不重试；流程中关开关立即生效；旧直接 LoginBack 兼容；流程结束后迟到回调忽略）、LoginReq2HandlerHttpStatusTests（4：成功/业务错/503 解析失败/传输失败都带 httpStatus 且原 `st` 不变）、LoginReq2ApiIndexTests（8：无 apiIndex 保持旧默认 URL；显式候选 URL/POST 参数；去 Authorization；旧 Setting 路由；显式路由独立于当前 Setting；selected=6 候选重建 IP/curl；selected=5 CDN 候选重建；显式路由与 Setting 路由等效）。
- `tests/test_login_route_probe.py` 25：IsLoginProbeHealthyTests（2：401/200/403 可达、500/503/0 不可达、st 非 Ok+http 0 不可达矩阵；`LOGIN_PROBE_TIMEOUT==3.0`）、LoginRouteProbeReqTests（3：GET/无凭据/无 body/timeout/isParseRes False/isApi False；URL 规范化与 index 形态；handler 注册）、LoginRouteProbeHandlerTests（4：401 回传 st+httpStatus 且不改 task.status；500 仍回传且 task.status 保持 Ok；传输失败 0；无 bakParam 不 emit）、LoginRouteProbeViewTests（16：默认开 1 不可达→2 并 Save/radio/UpdateProxyName/ShowMsg；当前健康不改不提示；全不可达不改不弹错；5/6/7 不探测；开关关不探测；旧 gen 忽略；Cancel 使结果失效；重启新 gen 隔离；收齐后重复回调忽略；收齐时重读 selected；用户手选健康线路被尊重；Init 开时发 4 探；Init 关时不发；Login 调 Cancel 使探测失效；checkbox 回显与滚动父级；点击写 Setting 并持久化）。
- `tests/test_download_compact.py` 8：新控件文案/顺序/minWidth/combo 第 4 项；1020×560 默认/暗粉/暗青首行不重叠、搜索框可用；切换隐藏精确 6 列+行高 34↔28+Setting 持久化；Apply 不写 Setting、Toggle 接受 bool/None；1020 三主题紧凑无横向滚动条（空表/有行；非紧凑基线 max>0）；宽窗 stretch 与恢复原宽；用户拖动宽度跨紧凑保留；构造从 Setting=1 恢复紧凑（暗青 1020 `max()==0`、`_HEADER_BASE_WIDTHS` 不变）。
- `tests/test_epub_retry_filter.py` 13：第 4 项状态集合（idle/running/partial/partial_failed/failed 显示，none/done 隐藏）与搜索叠加、0/1/2 原语义保留、真实 `GetEpubStats` 状态；动态更新只刷当前行且只取 1 次 stats、partial↔done 往返、done→idle 重现、缺 task 安全、仅第 4 项生效；`GetEpubRetryItems` 交集顺序/去 ineligible/无 failed 或缺 `epubFailedKeys`/无 eligible → []；`RetryFailedEpub` 只对 failed∩eligible 入队（overwrite=True/auto=False/backParam=job 同一 dict/batch）、遍历隐藏行忽略搜索筛选选中、active 跳过并入队其它、全 active/无失败提示且不入队、暂停先恢复、成功回调清键并隐藏失败行、失败后仍允许再次重试。
- `tests/test_translation_sync.py` 7：4 份 `.ts` 合法、无 `unfinished`、无空译文；55 条关键/历史缺口/R12 新增译文（`REQUIRED_TRANSLATIONS`）与定稿一致；`build_translate.py` 含 3 源文件且 3 源文件所有直调 `QCoreApplication.translate()` 均已提取；QTranslator 载入 `tr_en.qm`/`tr_hk.qm` 的关键翻译与全量译文同 `.ts` 一致；登录切换提示运行时组合文案。
- `[实跑]` lead 全套：`Ran 510 tests in 102.267s` / `OK`（`build/_r12_fulltest_lead.log`；425 既有 + R12 85；`tests/` 共 23 个测试文件）。build-r12 阶段一定向见下；verify-r12 PASS（最终工作树 `Ran 510 tests in 99.016s` / `OK`，`build/_r12_verify/full_test_final.log`）。

#### 验证与构建（2026-12-24，阶段二已回填）
- `[实跑]` lead 全套 510：`Ran 510 tests in 102.267s` / `OK`（`build/_r12_fulltest_lead.log`）。
- `[实跑]` build-r12 阶段一只读校验：`tests.test_mcp_tools` → `Ran 73 tests in 0.479s` / `OK` / exit 0（含版本断言 `app_version == "v1.3.13"`；日志 `build/_r12_build_docs_check.log`）；`git diff --check` → exit 0（无输出）；6 个未跟踪新文件尾随空白 0；全仓 `1.3.12` 残留 grep → 均为历史/上一版引用（README 上一版包与 R11 历史段、DEVELOPMENT §4.13/历史行、SKILL 无 1.3.12），当前版本引用均为 1.3.13（`config.py:28-29`、`build_windows_installer.py` 5 处、`jmcomic-moonly.iss` 2 处、`test_mcp_tools.py:426`、两份 SKILL 各 2 处、README、DEVELOPMENT）；SKILL 两份 SHA256 一致（`18BB5AEF...F272D17C`）。
- `[实跑]` verify-r12 独立验证：**最终结论 PASS**（blocker=0 / high=0 / medium=0；low=2 见下；observation O1–O8；验证 2026-12-24 约 19:59–20:42，独立审查者未改任何源码/测试/数据）；报告 `build/_r12_verify/FINAL_REPORT.md`（40,682 B，SHA256 `EFF5CE53AB0E9E1AD4D99AD269C042654C58C783E27394174C3D5EA6306F7FE7`）；被验证最终工作树 = git diff 文本 SHA256 `d275251541a19e10562ebcf34a4d0a64f6483762b57f289f0c7d8db97c83b226`（26 modified + 6 新文件，含 1.3.13 版本/文档同步；20:34 与 20:37 两次一致）；最终工作树全量 `Ran 510 tests in 99.016s` / `OK` / exit 0 / 0 fail·error·skipped（`build/_r12_verify/full_test_final.log`；首次基线 `full_test_2002.log` 101.298s OK）；8 个独立对抗探针合计 **1469 pass / 0 fail**、全 exit 0：A 登录回退 218、B 启动探测 183、C1 紧凑/布局 310、C2 筛选 133、C3 重试 157、D i18n 120、E 登录 1020/900 布局+候选边界 333、F 排序指示器 15；i18n 4 份 ts 各 1050 条（str 289 + ui 761）unfinished=0，QTranslator 下 en/hk 各 1050/1050 全量匹配，lrelease 重生 qm 与仓库字节一致、pyside6-uic 重生与仓库一致；新增行静态审计无 print/调试/TODO/真实用户路径/密钥；verify 未覆盖真实 GUI 手测/联网/真实安装（见 §4.14 局限与报告 §7）。**low 2 项（均未改代码，记入已知边界，不夸大）**：**L1** `RetryFailedEpub` 在 `AddEpubTask` 返回 0 且非 active（探针 `fake.forceZero=True` 模拟入队被 `TaskEpub` 其它原因拒绝）时，会误报「没有需要重试的 EPUB 失败项」（pending 0、failedKeys 保留）；正常路径（active→busy、空→none、成功入队计数）均正确，目前无正常用户可达复现路径；建议（非阻断）将“有候选但未入队且非 active”单独提示。**L2** `LoginBack` 本身无 per-request generation/seq 校验，旧响应防护依赖 `TaskHttp` 的 generation 校验（`task_http.py:29/52`、`navigation_widget.py:388-393`；`LoginNewWidget.Login` 在 generation 变化时重置 inFlight）；真实入口 `AddHttpTask→TaskHttp` 已验证安全，仅结构性防御观察，当前无绕过入口。其它 observation：O1 紧凑标题列 220→140 使长标题更早省略（表头完整、退出恢复）；O2 仅人工强制 `setSortIndicatorShown(True)` 时紧凑出 2px 横向滚动（正常 UI 路径不显示排序指示器，不可达）；O3 `GetLoginRouteCandidates` 对 0/负值/≥7 的异常配置行为（UI radio 仅 1..6）；O4 非 eligible 旧 `epubFailedKeys` 成功后残留（不影响显示/重试）；O5 `RetryFailedEpub` 对每个 touched 任务 `UpdateTableItem` 两次；O6 `GetEpubStats` running 优先于 failed；O7 `_ClearLoginState` 未重置 `_loginRequestSeq`（仅 legacy 判断）；O8 探针首轮失败均为探针自身 oracle 错误（已修正，产品未改）。**仍待**：真实 GUI/真实安装后手测、真实网络/登录/下载、真实 DPI/1020 目视、i18n 历史缺口逐条人工语义精校。
- `[实跑]` 1.3.13 全量构建（build-r12 阶段二；命令 `build\venv-sr\Scripts\python.exe script\build_windows_installer.py --full --iscc "E:\softwares\Inno Setup 6\ISCC.exe"`，仓库根；日志 `build/build_1313.log`，2596 行，PowerShell `*>` 写 UTF-16LE，且因构建 python 未加 `-X utf8` 中文行乱码、关键 ASCII 行/数字可读）：**exit 0**；脚本计时 **144.5s**（`构建完成（144.5s）`，日志 :2591；外层 Stopwatch 144.8s）；Python 3.11.13 / PyInstaller 6.22.3 / 完整超分 sr-vulkan 2.2.1 + 三模型包 1.0.1；源码版本校验通过 `UpdateVersion=RealVersion=1.3.13`（:14）；PyInstaller onedir 重建 `dist\app\JMComic-qt-moonly`；Inno Setup `Successful compile (38.703 sec)`（:2581）；产物 `dist\installer\JMComic-qt-moonly-Setup-1.3.13.exe`，**192,702,308 B（183.78 MB）**，SHA256 `993F21D098BC4775BF049D59FB648722F84B25E5DE6E7FA63464AFA671951372`（:2587 / :2596；独立 `Get-FileHash` 一致），mtime 2026-12-24 20:45:36；`AppVersion: 1.3.13`（:2588）且 exe `VersionInfo.ProductVersion=1.3.13` / `ProductName=JMComic-qt-moonly`；旧 1.3.12（192,691,183 B / SHA256 `82EC38...C88BE`）及 1.3.11/1.3.10/1.3.9/1.3.8 包保留未动（新包比 1.3.12 +11,125 B）；构建前 `dist/installer` 无 1.3.13 产物、无 JMComic 进程（`JM_PROC=0`）；未删旧文件、无权限问题。
- `[实跑]` full smoke（build-r12 阶段二；命令 `build\venv-sr\Scripts\python.exe -X utf8 script\smoke_windows_installer.py --full --timeout 120`，仓库根；日志 `build/smoke_1313_full.log`，41 行，UTF-16LE 可正常解码；UTF-8 副本 `build/_r12_smoke_utf8.txt`）：**exit 0**；`SMOKE OK（9.8s）`（:41；外层 Stopwatch 9.9s）。A 首次运行：临时空 `LOCALAPPDATA`（`build\windows-installer\smoke\fresh\localappdata`）、offscreen 启动 frozen exe，进程存活 pid=55380，生成 data/logs（`logs/20261224.log` 400 B），`full 超分初始化成功: init=0 initSet=0 encode=0 version=2.2.1`（:12），首次运行日志无异常特征，随后 kill 测试进程、18765 未监听（:5-17）。B MCP：预置临时 `config.ini`（`McpEnable=1`，`build\windows-installer\smoke\mcp\localappdata`），MCP 监听 `127.0.0.1:18765`；无 token POST /mcp → HTTP 401（预期）；initialize/tools/list → HTTP 200，tools/list 列出 10 工具（get_status/search/list_categories/search_category/get_book/get_book_comments/start_download/get_downloads/list_local_library/get_settings）；`full 超分初始化成功: init=0 initSet=0 encode=0 version=2.2.1`；日志无 `ModuleNotFoundError`/`Traceback`/MCP 启动失败；kill 后 18765 释放（:24-35）。真实 `C:\Users\moonly\AppData\Local\JMComic-qt-moonly` 冒烟前已存在、**未改动**（:22，跳过创建断言）；冒烟后复核 `JM_PROC=0`、`PORT_18765=0`。
- `[提交]` **R12 代码已提交 `3a9542b0ca01e7e40a9d62948588cfcae30dc457`**（`feat(r12): 登录线路回退与探测、下载页筛选重试与紧凑模式、补齐翻译（1.3.13）`，2026-12-24 20:52:28；**31 文件 +5605/−1575**；含 R12 源码/测试/翻译/版本/README/SKILL，不含本 `DEVELOPMENT.md`）；代码提交后工作区仅本文件与 README 提交措辞尚待随文档回填提交（构建产物均 gitignored，无 tracked 垃圾/临时脚本）；`git diff --check` exit 0；**本文件回填随后的文档回填提交，文档提交自身 hash 写“见 `git log`”，并准备随该文档回填提交一并推送到 `origin/moonly`（`origin/moonly` 当前为 `b97a3d2`，本地 `moonly` 领先）；待用户安装手测**；README 第 20/26 行与本文顶部验证局限状态已同步为已提交/待推送/待用户手测。

#### 未做 / 局限（实现边界）
- 未做真实 GUI 人工手测/联网登录：登录自动回退与启动探测、下载页新控件/紧凑布局/筛选动态刷新、英文/繁中运行时显示均仅 offscreen 自动化；真实 DPI/1020 目视待用户安装 1.3.13 后确认（待用户手测）。
- 启动探测只在登录页 `Init()` 触发一次（仅分流 1–4）；不做定时巡检；用户手动选 5/6/7 不探测也不改动；探测与自动登录启动并行，登录一开始即 Cancel 未完成探测（已收齐并切线的结果保留）；结果未全部回来不切。
- 登录回退仅作用于登录（`LoginNewWidget`）；不改变其它请求/下载/API 的 `Server` 重试或 `resetUrl` 机制；不重试密码错误/业务错误/401；回退成功才保存 `ProxySelectIndex`；所有候选失败保留原选中线路并只按最后错误提示。
- 紧凑模式标题列 140 是设计外补充（为使 1020 暗青无横向滚动条）；仅在紧凑期间生效，`_HEADER_BASE_WIDTHS` 不改、退出恢复进入前列宽；用户拖动/主题所需更宽不被压回；未改字体/表头文案；1020 以外窄窗/真实 DPI 未专项测试。
- 筛选第 4 项按 `GetEpubStats` 当前状态（`done`/`none` 不显示）；仅第 4 项时动态刷新单行；其它筛选/排序/搜索沿用旧逻辑；未新增自动重试失败 EPUB，重试仅手动按钮；不重试 active 项；重试覆盖旧文件（overwrite=True）；未改下载/超分触发与 DB schema。
- 翻译只覆盖 lupdate 扫描的 `ui/` + 明确列出的 3 个运行时源文件（`RUNTIME_TRANSLATION_SOURCES`），不扫全仓其它历史硬编码中文；未新增语言；真实界面在英文/繁中下的截断/布局只做 offscreen 与 QTranslator 校验，待真机手测。
- **verify-r12 的 low 2 项（未修复，记入已知边界）**：L1 `RetryFailedEpub` 在 `AddEpubTask` 返回 0 且非 active 时误报「没有需要重试的 EPUB 失败项」（极端/异常批量状态，正常路径无复现；修复建议：单独提示“已找到失败项但未能入队”）；L2 `LoginBack` 自身无 per-request generation 校验，旧响应防护依赖 `TaskHttp`（真实入口已验证；结构防御观察）。两者均无 blocker/high/medium；其余 observation O1–O8 见 §4.14 验证段与 verify 报告 §6。
- **1.3.13 构建/冒烟只验证 exe 级启动与 MCP/超分初始化，不是完整 GUI 手测**：1.3.13 安装包已构建 + full smoke PASS（临时 LOCALAPPDATA，真实数据/配置未动），但**未实装**；真实 GUI 登录回退/启动探测、下载筛选/重试/紧凑、英文/繁中界面与真实 DPI/1020/主题目视待用户安装手测；真实网络登录/下载/真实 TaskEpub 线程端到端重试未在自动化中做；verify 的 i18n 只覆盖 QTranslator 1050/1050 匹配与关键界面，未逐条人工语义精校 42 条历史缺口。

## 5. 当前个性化需求清单与状态

> 状态：`待确认` / `已确认-未实现` / `实现中` / `已实现-待验证` / `已完成` / `已取消`。推进后**必须**更新此表。

| 编号 | 需求 | 状态 | 方案 / 结论 | 下一步 / 待确认 |
|---|---|---|---|---|
| R1 | 批量下载窗口“获取信息”失败后有限次自动重试 | **已实现-待验证**（2026-12-20 实现；27 离线用例 + 独立验证 PASS；真机手测待做） | 已确认方案见 §4.1「设计」；实现细节见 §4.1「实现」：`Setting.GetInfoRetryCount`（默认 2，0..10，设置页“下载与缓存”可调）；重试中状态“正在重试 (r/max)”；只重试临时性失败 | 用户真机手测（设置页改次数、断网看重试）→ 无问题则标“已完成”；有 bug 回修 |
| R2 | 下载文件名称可选加 JM 号 | **已实现-待验证**（2026-12-21 实现；27+21=48 离线用例 + 独立验证 PASS；真机手测待做） | 确认：仅书名目录、`[JM{id}] 作品名`、**默认开**、旧目录/旧记录本次不迁移、NAS 远端目录/整本 zip 加 JM（章节 zip 不加）、本地书架标题保留前缀。实现见 §4.2「实现」：`Setting.SaveNameWithJM` + `BuildBookDirName` + `GetDownloadPath/GetConvertPath` + `setting_view` checkbox + `nas_item` | 用户真机手测（新下载目录名带 JM、设置页开关、NAS 上传、本地书架标题）→ 无问题则标“已完成”；有 bug 回修。旧本子整理见 R2-后续 |
| R2-后续 | 重新整理现有下载的本子（旧目录/旧记录加 JM 号） | **已完成（2026-12-23，按推荐默认；确认超时）** | 用户 m05132 已授权“整理旧的下载”；oldlib-db/oldlib-mcp（task-29/30）只读盘点：旧库 1031 行→365 个完整旧目录（每目录 original+waifu2x 各 17,837 张）、666 missing、0 旧 orphan；新 `[JM1500742]` 1 条。4 问 ask_user_question 420s 超时 → 推荐默认执行：旧目录原名前加 `[JM{bookId}]`（不截断）、旧库 365 条 savePath/convertPath 同步（备份后 365 改名 + 365 UPDATE，integrity ok）、不迁新版、666 missing/7 条 status=2007 原样；详见 §4.7；证据 `build/oldlib-audit/apply/`（gitignored） | 已可正常使用；新版下载页仍只有 `[JM1500742]` 1 条（旧 365 条未导入，若需只迁 365 条另确认，需退出 app）。用户如要补作者（严格 SaveNameType=1）/改截断/删 missing 再议 |
| R3 | 下载后导出 EPUB（每章一本，原图+超分各一份） | **已实现-待验证**（2026-12-21 实现；R3 68 用例 / 全套 116 离线用例 OK + verify-r1 独立验证 PASS，B1/B2 回修并复验 PASS；真机手测待做） | 见 §4.3；实现见 §4.3「实现」：`epub_export.py`/`task_epub.py`/三处钩子/手动导出/设置默认开；`<书目录>/epub/<书名目录名> - <章名>[_超分].epub`；B1/B2 回修（SafeName 反斜杠、tRNS 白底） | 用户真机手测（下载→epub 出现、超分→`_超分`、旧书右键、自动开关、真实阅读器打开）→ 无问题标“已完成”；有 bug 回修 |
| R4 | 本机 MCP 服务（供 DSH 等本机客户端） | **已实现-待验证**（2026-12-22 实现；verify-r1 独立验证 PASS；R4 145 离线用例 / 全套 261 OK；DSH 已接入并在 headless host 上实调成功） | 见 §4.4：in-process Streamable HTTP `127.0.0.1:18765/mcp` + Bearer；默认关、设置页“MCP 服务（本机）”手动启用；token 首次启用随机生成存 config.ini；10 工具统一信封、仅 `start_download` 写、远程要求已登录、`get_settings` 白名单防泄漏；DSH 配置型 bundle 在 `integrations/dsh/jmcomic-mcp/` | 用户启动完整 GUI 并登录后手测 10 工具（§2.4；headless 下 get_downloads/list_local_library 受限）→ 无问题标“已完成”；有 bug 回修 |
| R5 | Windows 双击 exe 安装包（手动选安装路径；升级沿用旧路径、不丢数据） | **已实现-待验证**（2026-12-22；无超分 nosr；verify-r5 独立验证 PASS；当前交付 1.3.9 安装包（含 R6），待用户 GUI 安装验收） | 见 §4.5：PyInstaller onedir + Inno Setup 6；当前正式包 `dist\installer\JMComic-qt-moonly-Setup-1.3.9.exe`（gitignored，本地交付未发 Release；1.3.8 保留在同目录）；固定 AppId + `UsePreviousAppDir=yes` + `UsePreviousTasks=yes`；安装版数据在 `%LOCALAPPDATA%\JMComic-qt-moonly`；本机已 seed 当前 MCP 配置；默认选项（超分/数据目录/配置/Release）为 4 问超时后的推荐默认 | 用户双击安装 1.3.9、手测 GUI 向导/启动/升级（§2.4 R5）→ 无问题标“已完成”；用户如要带超分完整版/发布 Release 再排期 ；2026-12-23 补充：用户已安装使用 1.3.9；1.3.10 完整包见 R8b |
| R6 | 关闭主窗口时询问是否最小化到系统托盘（可不再询问、设置页可重开） | **已实现-待验证**（2026-12-22；297 tests OK；verify-r6 独立验证 PASS；1.3.9 安装包已构建并验证 1.3.8→1.3.9 升级；待用户手动安装与真机手测） | 见 §4.6：每次 X/Alt+F4 弹“关闭确认”，默认最小化到系统托盘；`CloseAskOnClose=1` 唯一询问开关，`ShowCloseType` 默认 0→1；可取消；勾不再询问后直接执行并记住；设置页 `closeAskBox` 可重开；托盘单击/双击恢复、托盘退出绕过询问；阅读器特例保留；版本升 1.3.9 | 用户手动安装 `dist\installer\JMComic-qt-moonly-Setup-1.3.9.exe` 并手测（§2.4 R6）→ 无问题标“已完成”；随后按用户要求派子智能体用 MCP 只读盘点/确认后整理旧下载 |
| R5-后续 | 带超分（waifu2x）完整版 Windows 安装包；GitHub Release 发布 | **已完成（2026-12-23 → R8b；GitHub Release 未发）** | 完整超分包：`sr-vulkan 2.2.1` + 3 个 model 1.0.1 + 41 模型；`build/venv-sr` + `--full` + `--stage-only`；1.3.10 全量包见 §4.9；仅本地交付，未发 GitHub Release（用户只要求做包） | 用户手动安装 1.3.10 后实测超分/`_超分.epub`；Release 如以后要发再另做 |
| R7 | 彻底禁用检查更新 | **已完成**（2026-12-23；17 新测 / 全套 350 OK；1.3.10） | 见 §4.8：删除 IsUpdate/IsPreUpdate、帮助页/设置页更新入口、version 请求与 handler；仅保留 config.txt 接口配置拉取；旧配置键被忽略 | 无；旧翻译文件残留无引用，已记录 §4.8 |
| R8a | nosr 无超分版“开始转换”Add 错误 + 全入口降级守卫 | **已完成**（2026-12-23；36 新测 / 全套 350 OK） | 见 §4.9a：下载页、批量超分、waifu2x 工具、阅读器当前页、封面自动超分全部 nosr 降级为中文提示；`CanWaifu2x=True` 原路径不变；未改 TaskWaifu2x 状态机 | 1.3.10 完整版实装后测真实超分；遗留未守卫的新入口风险见 §4.9a |
| R8b | 完整超分版构建链 + 1.3.10 全量包 | **已完成**（2026-12-23；全量构建 108.6s；full smoke PASS 9.5s；包 192.66 MB） | 见 §4.9b：`build/venv-sr`、`--full`、`--stage-only`、`full smoke`；1.3.10 包 `dist\installer\JMComic-qt-moonly-Setup-1.3.10.exe`；旧 1.3.9 保留 | 用户重新安装验证；CPU/其他 GPU 未测；未发 GitHub Release |
| R9 | 旧 365 条下载记录迁入新版 download.db | **已完成**（2026-12-23 live apply + 独立复核 48/48 PASS + 1.3.10 重启实读 366 条） | 见 §4.10：366 download / 477 eps；1500742 原样；7 条 2007 规范化；666 missing 不迁；备份+幂等+回滚工具齐 | 用户安装 1.3.10 后目视下载页 366 条即可 |
| R10 | DSH MCP skill（jmcomic-moonly-mcp + HTTP fallback） | **已完成**（2026-12-23；原生 10 工具/fallback 实测） | 见 §4.11：repo + `%USERPROFILE%\.dsh\skills/` 安装；10 工具、错误码、只读/token 红线；纯标准库 fallback | `start_download` 写入口按用户要求留待之后真机测 |

| 表头修复 | 下载页表头文字截断（1.3.11） | **已完成（2026-12-23；9 新测 / 359 全套 OK；1.3.11 包已构建 + full smoke PASS 9.4s，待用户安装目视）** | 见 §4.12：不改字体，`_HEADER_BASE_WIDTHS` 下限 + `QFontMetrics`/`PM_HeaderMargin`/排序箭头/`sectionSizeFromContents`，`max(当前/设计/所需)`，Style/Font/DPI/sortIndicator/resize 重算；pink 9pt 4 字表头 78/82/86→≥80、teal 9pt→≥93；窄窗最后一列下限 | 用户安装 1.3.11 后目视默认/主题/大字号表头不截断；1.3.11 未安装（1.3.10 已退出）；full smoke PASS 9.4s |
| R11 | 下载页 EPUB 批量导出按钮 + EPUB 进度 4 列 + 暂停/恢复（1.3.12） | **已完成（2026-12-24；425 全套、verify PASS、1.3.12 已构建+full smoke、已提交 e2c8f89 已推；待用户安装手测）** | 见 §4.13：顶部「全部导出 EPUB」「暂停导出 EPUB」；表 15 列：EPUB 进度/章节/耗时/状态（数值排序）；全部导出只补缺不覆盖（右键仍强制覆盖）；暂停取消排队+在跑下一页检查点+暂停期自动不排；再次全部导出或右键恢复；`epub_export.py:66` RLock 修覆盖统计读/写竞态（`tests/test_epub_io_lock.py` 3） | 用户安装 1.3.12 手测双按钮/4 列/排序/暂停恢复（含真实 DPI/1020 横向滚动目视）；已提交并已推，无其它待办 |
| R12 | 登录线路自动回退/启动探测 + 下载页「只看未完成/失败」筛选/「重试失败项」/紧凑模式 + 英文/繁中补齐（1.3.13） | **已实现并验证（verify PASS，1.3.13 已构建 + full smoke PASS；代码已提交 `3a9542b0`，准备随文档回填提交一并推送 `origin/moonly`；待用户安装手测）**（2026-12-24；R12 85 新测 / 510 全套 OK（lead 102.267s；verify 最终 99.016s）；8 探针 1469/0；low 2 无 blocker/high/medium） | 见 §4.14：登录仅线路失败按 `Url2List` 候选顺序回退（当前优先、其余 1..4；5/6 保留当前项；密码错/业务错/401 不重试），回退成功保存线路+提示；启动探测 GET /login（1..N 分流、3s、不带凭据，当前不可达切第一条可达；5/6/7 不探测）；新设置 `LoginRouteAutoFallback=1`、`LoginRouteHealthCheck=1`、`DownloadCompactMode=0`；下载页第 4 项筛选（未导出/导出中/部分完成/部分失败/导出失败 + 搜索叠加 + 动态单行刷新）、「重试失败项」（failed∩eligible、overwrite、跳过 active、暂停先恢复、成功清键）、紧凑模式（隐藏 6 列 + 行高 34→28 + 标题列设计宽暂 220→140 适配 1020 暗青，退出恢复）；i18n 55 条（42 历史+13 新）、`str` 289+`ui` 761=1050/语言无 unfinished，重生成 `tr_{en,hk}.qm` | verify-r12 PASS（`build/_r12_verify/FINAL_REPORT.md` 40,682 B；low L1/L2 见 §4.14）；1.3.13 安装包 192,702,308 B / SHA256 `993F21...951372` + full smoke PASS 9.8s；代码提交 `3a9542b0`（31 文件 +5605/−1575），本文件文档回填提交 hash 见 `git log`，准备一并推 `origin/moonly`；用户安装 1.3.13 手测登录回退/探测、筛选/重试、紧凑、英文/繁中（§2.4）→ 无问题标“已完成” |

- 用户反馈（2026-12-23）：此前“待真机验收”的项目基本都已测试过，仅 MCP 的 `start_download` 留待之后；各 R1–R6 行中的“待验证”以用户反馈为准。R5 1.3.9 已由用户安装登录；R8b 1.3.10 完整包待用户重新安装验证。
- 用户需求（2026-12-24，R11）：用户 m06764 提“下载页 EPUB 批量导出 + 进度列 + 暂停”；ask_user_question 确认 5 项（双按钮 / 4 列排序 / 只补缺 / 按导出项口径 / 暂停与恢复），详见 §4.13；1.3.12 版本/README/SKILL/文档已回填；**1.3.12 已构建（111.2s / exit 0 / SHA256 `82EC38...C88BE`）+ full smoke PASS 9.3s，已提交 `e2c8f89` 并已推 `origin/moonly`**；verify PASS（修复后，`build/_r11_verify/FINAL_REPORT.md`）；待用户安装手测。
- 用户需求（2026-12-24，R12）：用户 m07291 提登录自动切换/启动探测、下载页筛选/重试失败项/紧凑模式、英文/繁中补齐；m07437 确认 7 点按推荐（详见 §4.14 / `build/_r12_design.md`）；1.3.13 版本/README/SKILL/文档已回填；lead 全套 `Ran 510 tests in 102.267s` OK（`build/_r12_fulltest_lead.log`）；**verify-r12 PASS（最终工作树 510 用例 99.016s OK + 8 探针 1469/0 fail，`build/_r12_verify/FINAL_REPORT.md`）；1.3.13 已构建（144.5s / exit 0 / 192,702,308 B / SHA256 `993F21...951372`）+ full smoke PASS 9.8s；**代码已提交 `3a9542b0`（31 文件 +5605/−1575），本文件随文档回填提交（hash 见 `git log`），准备一并推 `origin/moonly`；待用户安装手测**。
- 已确定前提：R1-R6 不得破坏现有单本下载、批量下载、NAS 上传、本地阅读链路；不破坏旧 `download.db` 记录（必要改 schema 要兼容）；R5 只加安装版数据路径/构建脚本，R6 只改关闭/托盘与相关设置，不改下载/命名/EPUB/MCP 业务逻辑。
- 需求来源：用户按 R1→R2→R3→R4 的优先级要求；R1 已实现并离线验证（2026-12-20；27 tests OK），待用户真机手测；R2 已实现并推送（2026-12-21 9f3f9d9）；R2-后续（旧下载整理）已于 2026-12-23 按推荐默认执行（§4.7）；R3 已实现并推送（2026-12-21；全套 116 tests OK + 独立验证 PASS），待用户真机手测；R4 已实现（2026-12-22；全套 261 tests OK；verify-r1 独立验证 PASS；DSH 接入/headless 实调成功），待用户完整 GUI 手测；R5（2026-12-22 用户要求 exe 安装包；4 个方案问题超时未答，默认见 §4.5；verify-r5 PASS）待用户安装验收。R6（2026-12-22 用户要求关闭询问/最小化托盘；3 个方案问题超时未答，默认见 §4.6；296 tests OK + verify-r6 PASS；1.3.9 安装包）待用户手动安装/真机手测；已派子智能体用 MCP 只读盘点并按推荐默认整理 `E:\JM下载`（§4.7）。

## 6. 开发约定与坑

### 6.1 硬约定

- 只改需要改的，不改无关代码/不整体格式化（fork 要跟 upstream 同步，diff 越小越好）。优先代码追加（`InitBackupSection` 先例）而非改 `.ui`；必须改 `.ui` 时同步重生成 `src/interface/ui_*.py`。
- 新字符串走 `Str` 枚举 + `Str.Reload` 的 `strDict`（`Str.CheckStr` 会校验一一对应，`str.py:633-644`）；补 `translate/str_en.ts`（HK 由脚本自动简转繁）。已有可复用：`Str.Resetting`（正在重试）。
- 新设置：`SettingValue("分类", 默认值, 是否需重启)`；即时生效的开关用 `isNeedReset=False`；不改已有 key 名/默认值。
- 保持 `original`/`waifu2x` 目录结构与编号规则；旧 `download.db` 记录必须仍可读/继续（加列用 `download_db.py:62-75` 的 `_EnsureColumns` 式兼容）。
- 不轻易引新第三方依赖：能标准库/已有 Pillow 解决就自己做。R4 是例外（已确认）：只加 `mcp==2.4.0` 到三份 requirements；不要引入 fastmcp 包或额外依赖（mcp 2.4.0 的 `MCPServer` 已够）。
- `[未实跑]` / `[待验证]` 标记必须保留到实际跑过再改。

### 6.2 Qt / 线程 / 信号

- 请求回调经 `QtTaskQObject.taskBack` 信号进入 `TaskHttp.HandlerTask` → `callBack`；回调里直接操作表格控件（实际在 GUI 线程）。代码未显式 `Qt.QueuedConnection` → 新代码不要从后台线程直接改控件；不要假设回调一定送达。
- `TaskHttp.HandlerTask` 在 `requestGeneration` 变化（登出）时丢弃回调，回调异常只 Log → 依赖回调推进的状态（`completeNum`）必须加兜底/超时，回调代码加 `try/except`。
- 定时用 `QTimer.singleShot` 或 QTimer，**别 sleep**；定时器回调校验 `seq`/`bookId` 有效性；`Clean`/重开要 stop 定时器或让旧回调失效。
- `AddHttpTask` 的 `cleanFlag` 默认绑 `QtTaskBase.__taskFlagId`（视图实例）；视图可 `ClearTask()` 取消。`DownloadSomeView` 目前没调。
- `Server().Init()` 在 `main_view.Init` 才启动（asyncio 线程/队列）；早于它的 `AddHttpTask` 会由 `AsyncLoopRunner.Enqueue` 缓冲。

- MCP（R4）：HTTP 跑在独立 uvicorn 线程，工具函数在 AnyIO worker；**不要直接碰 Qt/Setting/views**——统一经 `McpBridge.Call` 回主线程；`TaskHttp` 回调在主线程。`McpHost.Stop()` 必须早于 `Server().Stop()`；MCP 的 `Stop()` 不可逆（关窗口时调用），之后不再 AutoStart。

### 6.3 状态 / 数据

- `completeNum` 是“未终态计数”，不是“在途数”；R1 实现做到“只在成功或终态失败（不可重试/重试耗尽）时减”，重试等待/进行期间保持 >0（改这块前先读 §4.1「实现」）。`Clean()`/`Start()` 现通过 `_CancelLoadTasks()` 递增 `_loadSeq`、停 `_retryTimer`、清空记账；旧回调靠 token 丢弃。
- `completeNum>0` 但 `loadingBook` 空且无在途时，R1 在 `_OnRoundDrained()` 有 Log.Warn + 归零兜底；**登出导致 `TaskHttp.HandlerTask` 丢回调仍无超时**（原有限制，极端情况下会停在禁用态）。
- `SwitchCurrent(bookList)` 只 `Clean`+`AddBookInfo` 不 `Start`；`DownloadView.someDownButton` 的 `clicked(bool)` → `bookList=False` → 不清空已有列表。别误以为点按钮就自动开始。
- `DownloadSomeView` 表格无右键菜单（`SelectMenu` 空）；表头 `Sort` 后 `rowCount` 由 `UpdateTableRow` 维护；更新行用 `UpdateTable(bookId)`。
- `BookMgr` 不持久化：重启后详情/标签/简介丢失，只能用 `DownloadItem` 与本地文件。`DownloadItem.savePath` 入 DB 后固定 → 命名改动只影响新下载。
- **易混**：`DownloadStatus.DownloadStCallBack` 里 `st == Str.Success` 是“章节元数据取到”（`download_status.py:194-200`），不是整本完成；整本完成看 `SetNewStatus(task, task.Success)`。

### 6.4 其他坑

- `GetCanSaveName` 83 字符截断（`tool.py:486-488`）；Windows 保留名（CON/NUL…）未处理；`author` 用 `&` 拼接。
- **既有小坑（R2 验证发现，未修）**：`nas_item.py` 的 cbz 改名用 `desFile.replace(".zip", ".cbz")`；若书名本身含 `.zip`（如 `my.zip 书`），会把书名部分也改成 `.cbz`（开/关 JM 都如此）。改它会影响旧行为，暂未动；以后可改为只替换结尾（`if desFile.endswith(".zip"): desFile = desFile[:-4] + ".cbz"`）。
- `DownloadSomeEditView` 只识别 `jm(\d+)`（先转小写），最多 1000 个；输出 4 种 mode（`download_some_output_view.py:39-41`）。
- `Setting.GetCachePath()` Windows 下 = `<SavePath>/cache`；`SavePath` 为空时下载 `DownloadInit` 返回 Error。
- `download_format_widget` 不是“导出格式”，是图片格式转换（`DownloadConvertFmt`）；别把 EPUB 设置混进去。
- **R3 EPUB**：放 `<书目录>/epub/`，不要放 `original/<章>/` / `waifu2x/<章>/`（`TaskUpload.MakeZipFile` 的 `os.scandir` 会把所有文件打进 NAS 章 zip）；`TaskLocal` 本地阅读扫描只认图片/zip/cbz，会忽略 `epub/`；`DelRecordingAndFile` 会连 `epub/` 一起删。
- **R3 踩坑记录**：`epub_export.SafeName` 的清洗正则必须用 raw 字符串写（`r'...'`）；普通字符串里两个反斜杠会先被解成单个反斜杠、只在正则里转义 `/`，漏掉反斜杠 → 含反斜杠的章名可建嵌套目录/越界。改命名逻辑后务必跑 `tests/test_epub_export.py` 的反斜杠/越界用例（§4.3 回修）。
- **R4 MCP 踩坑**：`MCPServer.streamable_http_app()` 每次启动必须新建（session manager 不能重复 run），不能复用 app；`EmbeddedMcpServer` 每次 `start()` 重新创建，stop 后可重启；host `_stopped` 仅正常关窗口调用后不可恢复。`McpBridge` 必须在主线程构造；worker 不要直接实例化 `TaskHttp`/访问 `QtOwner()`。`TaskHttp` 登出会静默丢回调，MCP 请求一律 `_WaitFuture` 20s 超时 + cancel；cleanFlag 用 `mcp:<uuid>`。`get_settings` 必须白名单（`Password = SettingValue...` 是既有危险字段，绝不能带出）；`get_status.token_present` 是登录 token 存在，不是 MCP token。`${credential:...}` 需 `expandTemplates:true`，否则 header 原样发送；`reconnect.maxAttempts` 默认 10 约 151s 可能失联。测试/负向用例的 traceback 是 Log.Error 预期输出。
- **R4 DSH bundle**：安装/卸载走 `plugin_manager` 的 `install_bundle`/`remove_bundle`，不要手写 profile `package.json`/`cordis.patch.yml`；只改 bundle 目录后如需生效请重新安装。token 放 `~/.dsh/.credentials.yaml` 的 `refs.JMCOMIC_MCP_TOKEN`，不放到 bundle/会话/日志。
- PyInstaller `-w` 无控制台；调试看 `logs/`（`Setting.LogIndex=2`）和 `QtOwner().ShowMsg`。
- **R5 安装版数据目录（2026-12-22）**：`Setting.InitWindowsDataDir()` 只在 `sys.platform=="win32"` 且 `sys.frozen` 时触发；源码运行/测试不得触发，否则数据与 cwd 会跑偏。安装版 cwd = `%LOCALAPPDATA%\JMComic-qt-moonly`，新代码不要依赖 cwd=安装目录/源码目录，资源走 qrc 或绝对路径；测试也不要写真实 `%LOCALAPPDATA%`（用临时 env 或 mock）。
- **R5 安装包（2026-12-22）**：升级靠 Inno 固定 AppId + `UsePreviousAppDir=yes` + `UsePreviousTasks=yes`，**永远不要改 AppId**；数据必须在安装目录外，别给 `%LOCALAPPDATA%\JMComic-qt-moonly` 加 `[UninstallDelete]`。改版本要同步 `APP_VERSION`/`src/config/config.py`/`.iss`；构建机需装 Inno Setup 6 并传 `--iscc` 或 `INNO_SETUP_ISCC`（本机路径不进脚本/文档）。`script/build_windows_installer.py` 的 `check_artifact_policy` 会扫描 token、禁止用户数据进包，绕过它等于把 `src/data/config.ini` 打进安装包，绝对不行。`--upgrade-test-version` 的 `dist/installer-test` 只供测试，不要发布。
- **R5 首次运行**：安装版 seed 配置只有 `[McpSetting]` 时，`MainView.Init` 会先 `DownloadDirView.exec()`（`main_view.py:313-318`）等用户选下载目录，之后才 `mcpHost.AutoStart()`（:322-325）；offscreen 冒烟若需 MCP 必须给 `IsInitSave=true` + 非空 SavePath，否则不是产品 bug。安装版无签名，首启 SmartScreen 提示“更多信息→仍要运行”正常。
- **R6 关闭询问/托盘（2026-12-22）**：`CloseAskOnClose` 是唯一询问开关；`ShowCloseType` 默认已由 0 改 1（最小化到系统托盘）；旧 `IsNotShowCloseTip` 只做兼容同步，不要再拿它决定是否询问。`closeEvent` 的 `QtOwner().closeType`：1=普通关闭（可询问/可最小化），2=弹窗退出，3=托盘退出（2/3 直接 `_ExitMainWindow`，绕过询问和阅读器特例）。只有 `MinimizeToTray()` 设 `setQuitOnLastWindowClosed(False)`，真正退出 `_ExitMainWindow()` 先恢复 True 再 close/quit；`MinimizeToTray()` 必须先 `_CloseActiveCloseDialog()`，否则弹窗打开时点托盘“最小化”会主窗隐藏而弹窗滞留屏幕（verify-r6 低优先观察 1，已修）；不要像旧 ShowCloseDialog 那样直接 `QApplication.quit()`，否则 `main.Close()`（停 MCP/线程）清理链不完整。
- **R6 弹窗/翻译**：`ShowCloseDialog` 单实例复用；取消/Esc/关窗只 `close()`，不写设置、不动主窗口；别恢复旧 `checkBox.clicked→写设置`。改 `ui_exit.ui` 要同步 `src/interface/ui_exit.py` + `translate/ui_*` + `res/tr/tr_*.qm`（lrelease）；`str.py` 改变要同步 `str_*.ts`。设置页 `closeAskBox` 用代码追加（同 R1/R2/R3 先例），`BindCheck` 的 `after_save` 同步旧键。测试用 offscreen 并代理/捕获 `app.quit`，别在单测里真的退出事件循环。
- **R2-后续 旧下载整理（2026-12-23 已执行）**：365 个旧目录前缀 `[JM{bookId}]` + 旧库 365 条 savePath/convertPath 已更新；备份 `build/oldlib-audit/apply/backup/old_download.db.before`、计划 `plan_prefix_only.json`、journal 均在 gitignored 目录；不要重复执行/再改旧目录；666 missing 和 7 条 status=2007 未动；新 download.db 未迁（新版仍仅 1500742）；旧库不被新 app 读取。sqlite3.Row 必须先转 tuple 才可 sorted；失败后先核对无部分写入再重试。
- **R7 禁用检查更新（2026-12-23）**：`Setting.IsUpdate`/`IsPreUpdate` 已删；旧 config 键会被忽略；只能保留 `CheckUpdateConfigReq`（config.txt 接口配置）。改帮助页/设置页后必须同步重生成 `src/interface/ui_*.py`（uic 6.9.3）。`translate/*.ts`/`*.qm` 中旧更新文案未重建（无代码引用）；新增 208/209 未补英文，回退中文。
- **R8 nosr 守卫（2026-12-23）**：`CanWaifu2x=False` 时全部入口不得将 convertStatus 置 Waiting/调 `AddConvertTask`；`CanWaifu2x=True` 必须走原路径。因为 `TaskWaifu2x` 仍以 `Status.AddError` 表示无超分，所有未来新增 `AddConvertTask*` 调用点都要加守卫或统一改造（当前入口已 grep 全覆盖）。已有 DB 的 `Converting` 归一化沿用既有加载逻辑。完整版构建：`build/venv-sr` 与 `.venv` 隔离；`sr_vulkan` 模型相对路径固定 `_internal/sr_vulkan` + `_internal/sr_vulkan_model_*/models`；退出必须 `sr.stop()`；`--full` smoke 需无运行中 app；`sr_vulkan_model_realsr` hidden import 告警为预期。
- **R9 live 迁移（2026-12-23）**：只做过 365 条，不要在 live 上重跑 `verify_sandbox.py`（其 pre-apply 断言会假失败）；以 `live_postcheck.json` 为准；重跑 `migrate_old_to_new.py --apply` 是幂等的（insert 0/already 365），但会生成新备份；如回滚用 `restore_backup.py --backup ... --confirm`，先停 app。备份/脚本在 gitignored `build/oldlib-audit/migrate/`，不要提交；旧库 sha `420d2073...` 必须保持。
- **R10 MCP skill（2026-12-23）**：`%USERPROFILE%\.dsh\skills/jmcomic-moonly-mcp` 是 DSH 实际安装副本，repo 副本在 `integrations/dsh/jmcomic-mcp/skills/`；改一处要同步另一处。`SKILL.md` 的版本描述随 app 升 1.3.10 已改（2026-12-23 1.3.11 再同步为 v1.3.11，两份哈希一致）。fallback 只用标准库、只连 127.0.0.1、绕代理、不打印 token；`start_download` 仅用户明确要求时可调。
- **表头列宽（2026-12-23，1.3.11）**：QHeaderView 列宽不能只按写死像素；主题 QSS 的 `padding: 0 14px/20px` + `font-weight: 600` 会进 `sectionSizeFromContents`，排序箭头占 `PM_HeaderMarkSize`；`stretchLastSection` 在窄窗会把最后一列压到所需宽度以下，要给它下限并用横向滚动条兜底。不要用缩表头字体的方式解截断（§4.12）。
- **R11 EPUB 批量/进度/暂停（2026-12-24，1.3.12）**：`SortableTableItem.__lt__` 对非同类不能 `super().__lt__`（PySide6 虚函数递归 → RecursionError），按文本回退（`download_view.py:45-51`）。`_epubJobs[taskId]` 与回调 `backParam` 必须**同一个 job dict**（`_QueueEpubExport` 原地写 taskId/startedAt；`PauseEpubExports` 标 `job["paused"]`/`batch["paused"]`，迟到回调直接 return，不更新 batch、不弹汇总）。`_FinalizeEpubJob` 用 `_finalized` 保证一次回调只结算一次；`_epubJobs` 清空/删记录后 pending 不重复减。`ResumeEpubExports()` 未暂停时必须 no-op（不 import/不碰 `TaskEpub()`）；`ClickExportEpub`/`StartAllEpub` 入口恢复。`TaskEpub` 暂停是 epoch+清空 tasks（不是 Stop：线程存活、不置 `_stopEvent`、不投递 "" 哨兵）；旧任务在下一页检查点由 `cancel_check` 抛 `EpubExportCancelled`（`.part-*` 清理、旧 EPUB 保留）；暂停态 `AddEpubTask` 返回 0；`PauseAll` 与 `AddEpubTask` 共用 `_activeLock`。`GetEpubStats` 的进度/章节/done 是磁盘事实每次现算（重启仍显示），pending/failed/elapsed 仅内存；done 只按 `BuildEpubPath` + `os.path.isfile`，不解析 EPUB。表 15 列后 `_HEADER_BASE_WIDTHS` 14 项（末列仍 stretch+required）；宽窗无滚动条阈值实测约 1544px（测试宽 2000），窄窗 900 横向滚动 + 末列下限。**覆盖已有 EPUB 的读/写竞态**：`GetEpubStats→BuildEpubPath→_ReadEpubIdentifier` 在主线程读旧 EPUB 与 worker `os.replace` 同路径，Windows 读句柄未带 `FILE_SHARE_DELETE` → `PermissionError` 被误报“被占用”；`epub_export.py:66` 用模块级 `_EPUB_IO_LOCK`（RLock）锁住读标识（`:230`）、路径探测（`:268`）与 replace（`:742`）；回归 `tests/test_epub_io_lock.py` 3。
- **R12 登录线路回退/探测（2026-12-24，1.3.13）**：`IsLoginRouteFailure` 只看 HTTP 状态码与传输/解析类 `st`；`Status.Error` + httpStatus 200（密码错/业务错）或 401 不重试；`st==Ok` 但 http 403/408/425/429/5xx 仍算线路失败；`LoginReq2Handler` 每条 emit 都带 `httpStatus`（新增字段，旧调用方忽略）；`LoginRouteProbeReq` 必须在 `super().__init__` 之后设 `isApi=False`/`timeout=3.0` 并弹出 `authorization`/`Authorization`；probe handler 不改 `task.status`、无 `bakParam` 不 emit。`LoginReq2(apiIndex=...)` 显式候选必须按候选 index 重建路由（`SetIndex` + 反代尾斜杠 + `ipList` + `SetCurlOpt`），不能沿用 `super` 按当前 Setting 算出的值；`apiIndex=None` 保持旧行为。`LoginNewWidget.Login` 先 `CancelLoginRouteProbe` 并快照账号密码；中间失败不 CloseLoading/不 CheckShowMsg/不弹错，只在最终成功/失败处理一次；`_loginInFlight` 所有结束路径复位；请求 generation 变化（登出/切会话）时旧 inFlight 不能挡住重新登录。`LoginNewView` 探测仅 1..N 分流；5/6/7 不探测；收齐后重读当前 selected，当前健康不改；`_loginRouteProbeExpected=0` 后忽略迟到/重复回调；`CancelLoginRouteProbe` 递增 gen 使在途结果失效；新提示用 `QCoreApplication.translate("LoginNewWidget", "已自动切换至{}", None)`（上下文 `LoginNewWidget`），探测/回退共用同一文案。
- **R12 下载页筛选/重试/紧凑（2026-12-24，1.3.13）**：`CheckHideItem` 第 4 项 = 搜索匹配 AND `_IsEpubUnfinishedOrFailed`（`GetEpubStats` 的 `totalItems>0` 且 state ∈ {idle,running,partial,partial_failed,failed}；none/done 不显示）；动态刷新只在 `comboBox.currentIndex()==3` 时对当前行 `setRowHidden`（`_UpdateEpubFilterVisibility` 由 `_UpdateEpubColumns` 末尾调用，已拿到 stats 不多算 I/O）；0/1/2 原语义不变；搜索叠加。`RetryFailedEpub` 遍历全表行（含 hidden、忽略搜索/筛选/选中），只重试 `GetEpubEligibleItems ∩ task.epubFailedKeys`；active key 跳过；`_QueueEpubExport(auto=False, overwrite=True, backParam=job, callBack=self._OnManualEpubBack)`，`job={"batch": batch, "variant": variant}`（`_QueueEpubExport` 原地补 bookId/epsId）；成功由既有 `_FinalizeEpubJob` 清 `epubFailedKeys`；不触发下载/超分。紧凑模式隐藏 `(1,4,5,8,9,13)`、行高 28/34；**偏离设计**：为让 1020 宽暗青无横向滚动条，紧凑时 `_HeaderBaseWidths()` 把标题列（第 2 列）设计宽从 220 暂降为 140（`_COMPACT_TITLE_WIDTH`，仍 ≥ `_HeaderRequiredWidths`），`_HEADER_BASE_WIDTHS` 常量不改，退出恢复进入前保存的列宽（只恢复更宽的列，不回退用户拖动/主题所需宽度）；`ApplyCompactMode(enabled)` 不写 Setting，`ToggleCompactMode` 写 `DownloadCompactMode`；构造按 Setting 恢复紧凑；新提示用 `QCoreApplication.translate("DownloadView", ...)`。
- **R12 翻译（2026-12-24，1.3.13）**：`script/build_translate.py` 新增 `RUNTIME_TRANSLATION_SOURCES`（3 个源文件），`ui` 的 en 与 hk 两次 lupdate 都追加；`fill_hk_translations` 仍自动简转繁。`str_*.ts` 291→289（`-no-obsolete` 清 4 条 R7 旧更新检查条目、补 2 条「正在更新配置/配置已更新」）；`ui_*.ts` 729→761（R12 13 条 + R11/R12 补齐的历史硬编码/缺口）；`str` 289 + `ui` 761 = 1050 条/语言全部完成、无 unfinished/空译文；`res/tr/tr_{en,hk}.qm` 重新生成；新增 `tests/test_translation_sync.py` 7 例（含 QTranslator 运行时校验与全量译文一致性）。新增直调 translate 时上下文必须与 ts/测试一致（`DownloadView` / `LoginNewWidget`）；build_translate 只扫明确列出的 3 个源文件，不扫全仓历史硬编码。
- 文档行号会随提交漂移：改代码后刷新本文引用。

## 7. 变更记录 / 开发日志

> 新记录加在最上面（倒序）；格式：`日期 | 类型 | 摘要 | 验证`。未验证的明确写“未实跑”。

| 日期 | 类型 | 摘要 | 验证 |
|---|---|---|---|
| 2026-12-24 | R12 实现（1.3.13；verify PASS、已构建 + full smoke PASS，已提交 `3a9542b0`） | 登录失败自动回退（按 Url2List 候选顺序；仅线路失败重试；密码错/业务错/401 不重试；回退成功保存线路+提示）+ 启动轻量探测（GET /login 并发 1..N、3s、不带凭据；当前不可达切第一条可达；5/6/7 不探测；Cancel 失效）；设置新增 LoginRouteAutoFallback=1 / LoginRouteHealthCheck=1（ProxySetting）、DownloadCompactMode=0（DownloadSetting）；下载页第 4 项「只看未完成/失败」+「重试失败项」（failed∩eligible、overwrite、跳过 active、暂停先恢复）+「紧凑模式」（隐藏 6 列、行高 28、标题列 220→140、退出恢复、记住）；改 ui/ui_login_new.ui、ui/ui_download.ui 并重生成 interface；i18n 补 55 条（42 历史+13 新）、str 289 + ui 761 = 1050/语言无 unfinished、重生成 tr_{en,hk}.qm；新增 5 测试文件 85 例（32+25+8+13+7） | `[实跑]` lead 全量 `Ran 510 tests in 102.267s` / OK（`build/_r12_fulltest_lead.log`）；verify-r12 **PASS**（最终工作树 `Ran 510 tests in 99.016s` OK + 8 探针 1469/0 fail；报告 `build/_r12_verify/FINAL_REPORT.md` 40,682 B；low L1/L2 见 §4.14）；1.3.13 全量构建 exit 0 / 144.5s（外层 144.8s）/ 192,702,308 B / SHA256 `993F21...951372` / AppVersion 1.3.13（`build/build_1313.log`）；full smoke PASS 9.8s / exit 0（`build/smoke_1313_full.log`）；代码提交 `3a9542b0`（31 文件 +5605/−1575）；本 DEVELOPMENT 随文档回填提交（hash 见 `git log`），准备一并推 `origin/moonly`；待用户手测 |
| 2026-12-24 | R12 版本/README/SKILL/文档回填（1.3.13，阶段一 + 阶段二结果回填；版本/README/SKILL 已随 `3a9542b0` 提交，本 DEVELOPMENT 随文档回填提交） | `src/config/config.py` v1.3.13/2026-12-24；`build_windows_installer.py` APP_VERSION/docstring 示例 1.3.13；`jmcomic-moonly.iss` MyAppVersion 1.3.13；`test_mcp_tools.py` 期望 v1.3.13；README R1–R12、1.3.13 安装包路径与 R12 功能/R11 历史保留（安装包大小/SHA256/构建耗时/smoke 已回填）；SKILL 两份 v1.3.13 哈希一致；DEVELOPMENT v0.11 + §4.14（verify PASS 与 low L1/L2、构建/smoke 结果） | `[文档+版本]` 阶段一与阶段二结果回填完成；build-r12 定向校验 `tests.test_mcp_tools` 73/0.479s OK（`build/_r12_build_docs_check.log`）；版本/README/SKILL 已随 `3a9542b0` 提交（31 文件 +5605/−1575），本 DEVELOPMENT 随文档回填提交（hash 见 `git log`），准备一并推 `origin/moonly`；待用户手测 |
| 2026-12-24 | R11 实现（1.3.12，已提交 e2c8f89） | 下载页 EPUB 批量导出/进度/暂停：顶部「全部导出 EPUB」「暂停导出 EPUB」；表 11→15 列（EPUB 进度/章节/耗时/状态，SortableTableItem 数值排序）；只补缺不覆盖（右键保留 overwrite）；暂停=TaskEpub.PauseAll epoch 取消排队+在跑下一页检查点+自动不排/再次导出恢复；`epub_export.py:66` `_EPUB_IO_LOCK`（RLock）修覆盖统计读/写竞态；`tests/test_epub_io_lock.py` 3 新测；新增 `test_epub_batch_ui.py` 22 + `test_epub_progress_state.py` 34 + `test_epub_pause.py` 7 新测（合计 425 = 359 + 63 + 3） | `[实跑]` 回修前全量 OK（`build/_r11_verify/full_test.log` 77.578s，未含新回归）；lead 140 关联组 3 轮 OK；首轮 1 次竞态偶发已定位回修；新锁 3/3 OK + build-r11 76 OK；回修后 425 全量 OK（lead `Ran 425 tests in 83.829s`）；1.3.12 全量构建 111.2s / 192,691,183 B / SHA256 `82EC38...C88BE`；full smoke PASS 9.3s；verify **PASS（修复后）**（`build/_r11_verify/FINAL_REPORT.md`，79.680s 全量）；已提交 `e2c8f89` 并已推 `origin/moonly`；详见 §4.13 |
| 2026-12-24 | R11 版本/README/SKILL 回填（1.3.12，已随 e2c8f89 提交） | `src/config/config.py` v1.3.12/2026-12-24；`build_windows_installer.py` APP_VERSION/docstring 示例 1.3.12；`jmcomic-moonly.iss` MyAppVersion 1.3.12；`test_mcp_tools.py` 期望 v1.3.12；README 1.3.12+R11（安装包已构建 + 大小/SHA256）；SKILL 两份 v1.3.12 哈希一致；DEVELOPMENT v0.10（§0/§1.1/§2.4/§4.13/§5/§6.4/§7/§8/附录） | `[文档+版本]` 版本/README/SKILL 等已随 `e2c8f89` 提交（19 文件，不含本 DEVELOPMENT）；本文件在 1.3.12 文档回填提交；构建/smoke 已回填 §4.13；verify PASS（修复后）；文档回填提交 hash 见 `git log`（无源码改动） |
| 2026-12-24 | 1.3.12 全量构建 + full smoke | build-r11：`build\venv-sr\Scripts\python.exe script\build_windows_installer.py --full --iscc "E:\softwares\Inno Setup 6\ISCC.exe"`；产物 `dist\installer\JMComic-qt-moonly-Setup-1.3.12.exe` 192,691,183 B / SHA256 `82EC38...C88BE`；用户退出 1.3.11 后跑 `smoke_windows_installer.py --full --timeout 120`；旧 1.3.11/1.3.10/1.3.9 包保留 | `[实跑]` 构建 exit 0 / `构建完成（111.2s）`（外层 111.4s，`build/build_1312.log`）；full smoke exit 0 / `SMOKE OK（9.3s）`（`build/smoke_1312_full.log`）；A/B 阶段超分 init=0 + MCP 10 工具；临时 LOCALAPPDATA，真实数据未动；代码已随 `e2c8f89` 提交并已推；构建证据在 gitignored `build/`；未安装手测 |
| 2026-12-24 | R11 独立验证（verify-r11，task-41） | 最终报告 `build/_r11_verify/FINAL_REPORT.md`：**PASS（修复后）**，无 FAIL/无阻断；全量 425 79.680s + `io_lock` 3 遍 + 锁内 0.45s 持句柄探针 PASS；独立对抗 adv_state_unit 12/12、adv_view 13/13、adv_real_e2e 6/6、external busy PASS；残余低风险观察 5 项（不阻断） | `[实跑]` `full_test_final.log` `Ran 425 tests in 79.680s` / OK；`race_lock_hold_out5.log` VERDICT PASS；详见 §4.13 与 FINAL_REPORT §5/§6 |
| 2026-12-23 | DSH 0.3.0-rc.5 MCP 凭据模板修复 | 升级 DSH 后 JM MCP 报 `MCP credential templates require a credentials provider`：mcp-client 新检查要求凭据提供方；bundle `mcp-jmcomic` 行缺 `inject: [credentials]`，在 `integrations/dsh/jmcomic-mcp/cordis.patch.yml` 补上并同步 README | `[实跑]` 经 plugin_manager 关闭→重新启用（changed=true×2；profile patch 哈希不变）后 `include:mcp-jmcomic` active，10 个 `mcp__jmcomic__*` 工具恢复，`get_status` ok（logged_in=true，app v1.3.11）；无 DSH 重启 |
| 2026-12-23 | 1.3.11 表头列宽自适应 | 用户反馈 1.3.10 下载页表头截断；根因 QSS padding 14/20px + font-weight 600（pink 9pt 4 字需 80px vs 列宽 78/82/86；teal 需 93px）、无 QSS 14/16pt 需 80/88px、stretch 最后列窄窗无下限；`download_view.py` 加 `_HEADER_BASE_WIDTHS` 下限 + `QFontMetrics`/`PM_HeaderMargin`/排序箭头/`sectionSizeFromContents`、`max(当前/设计/所需)`、Style/Font/DPI/sortIndicator/resize 重算，不缩字体；新增 `tests/test_download_header_width.py` 9 用例（含 QT_SCALE_FACTOR=1.5 子进程） | `[实跑]` 9 新测 OK；全套 359 tests OK（lead 复跑 72.095s，本任务并发构建下 97.511s）；详见 §4.12 |
| 2026-12-23 | 1.3.11 集成/文档/交付 | 版本三处 + test_mcp_tools 断言升 1.3.11；README/DEVELOPMENT v0.8 回填 §4.12；SKILL 两份同步 v1.3.11（哈希一致）；1.3.11 full 包 `dist\installer\JMComic-qt-moonly-Setup-1.3.11.exe` 192,655,240 B SHA256 `ABBA72...B6D81` / 构建 181.9s / 退出码 0；旧 1.3.10 包保留 | `[实跑]` 359 tests OK（lead 复跑 88.355s）；构建 181.9s；1.3.11 full smoke PASS 9.4s（用户退出 1.3.10 后，build/smoke_1311_full.log）；代码提交 967470b；未安装（待用户手动安装）；见 §4.12 |
| 2026-12-23 | R7 彻底禁用检查更新 | 删除 IsUpdate/IsPreUpdate、启动 InitUpdate、帮助页检测更新/前往更新/Beta 控件、设置页更新块、UpdateUrlBack、CheckUpdateReq/InfoReq+handlers；保留 CheckUpdateConfigReq（config.txt）；Str 208/209 新文案；新增 tests/test_update_disabled.py 17 用例 | `[实跑]` 17 用例 OK；全套 350 OK（36.69s）；AST/UI 扫描通过；详见 §4.8 |
| 2026-12-23 | R8 nosr 降级守卫 | 下载页 nosr 不再置 convert Waiting/不送 TaskWaifu2x，菜单隐藏开始转换并提示；批量超分/waifu2x 工具/阅读器当前页/封面自动超分同文案或条件守卫；CanWaifu2x=True 路径保持 | `[实跑]` tests/test_sr_guard.py 36 用例 OK；全套 350 OK；入口 grep 全；详见 §4.9a |
| 2026-12-23 | R8b 完整超分版构建链 | build/venv-sr（sr-vulkan 2.2.1+3 模型包）；build_windows_installer.py --full/--stage-only + 41 模型校验；smoke --full/--port；frozen sr.add 三族通过；升 1.3.10 | `[实跑]` staging 124.1s / 372.24 MB；full smoke PASS 9.5s；nosr 回归 PASS；1.3.10 包 192,660,110 B / 构建 108.6s / full smoke PASS 9.5s；详见 §4.9b |
| 2026-12-23 | R9 旧 365 条迁移 | 停 app → live dry-run READY → --apply 21/21：1→366 download / 1→477 eps；backup before-20261223-202647；幂等复跑 0 insert / 21/21；live_postcheck 48/48；旧库 sha 未变；7 条 2007 规范化；1500742 原样 | `[实跑]` 见上方；证据 build/oldlib-audit/migrate/（gitignored）；详见 §4.10 |
| 2026-12-23 | R10 DSH MCP skill | repo + %USERPROFILE%\.dsh\skills/jmcomic-moonly-mcp：SKILL.md 19282B + jm_mcp_call.py 24169B；README 配套 skill 说明；原生 10 工具 + fallback 实调；token 0 命中 | `[实跑]` 只读 get_status/search/get_book 等 + 错误路径 exit 3/4/5/6；未调 start_download；详见 §4.11 |
| 2026-12-23 | 1.3.10 集成/文档/交付 | 版本三处 + 测试断言升 1.3.10；README/DEVELOPMENT v0.7 回填；350 tests OK；1.3.10 full 包 192,660,110 B SHA `F17AA3...13A1D6` / 构建 108.6s / full smoke PASS 9.5s；真实数据启动 `get_status v1.3.10`、`logged_in=true`、`get_downloads 366`；隐私扫描 PASS（30 文件 / 2592 新增行 / 21 规则；无真实密钥；moonly 46 均为公开产品/仓库名；secret 4 为变量误报；ip 3 为版本号误报）；独立只读审查 PASS；提交 `7d92803`（代码+测试+skill+文档）+ 最终文档提交；已推 `origin/moonly` | `[实跑]` 350 tests OK（36.69s）；构建 108.6s；full smoke 9.5s；真实 1.3.10 启动日志 build/sr-test/check_1310_live.py；详见 §4.9b/§4.10 |
| 2026-12-23 | R2-后续只读盘点 | 用户 m05132 确认 1.3.9 已启动并登录，要求子智能体用 MCP 整理 E:\JM下载。oldlib-db/oldlib-mcp（task-29/30）只读实跑：旧库 1031 行→365 个完整旧目录（original+waifu2x 各 17,837 张）、666 missing、0 旧 orphan；新 [JM1500742] 403 webp+1 epub；MCP 已登录、10 工具=9 只读+仅 start_download 写、看不到旧记录、远程旧书可查；报告 build/oldlib-audit/{db,mcp}/REPORT.md | [实跑] 只读；未改 E:\JM下载/旧库/新库 |
| 2026-12-23 | R2-后续执行（确认超时→推荐默认） | 4 问 ask_user_question 420s 超时 → 推荐默认：旧目录原名前加 [JM{bookId}]（不截断）、同步旧库 365 条 savePath/convertPath、不迁新版 download.db、666 missing/7 条 status=2007 原样；apply_oldlib.py --apply 完成 365 rename + 365 UPDATE；备份旧库。首次因 sqlite3.Row 排序 TypeError 在写入前失败，修复后成功 | [实跑] verify.json 全过：旧 commies 35,674 文件/31,339,231,736 B 不变；366 目录全带 JM 前缀；旧库 1031/1149 行、integrity ok、666 missing 未动；旧库 SHA 6a2ce...→420d20...；MCP get_downloads 仍 1 条；详见 §4.7 |
| 2026-12-23 | R2-后续文档 | DEVELOPMENT.md v0.6：新增 §4.7、§5 R2-后续 完成、§7/§8/§6.4/附录回填；未改源码/未重打包；审计与执行证据留 build/oldlib-audit（gitignored） | [文档] 提交 moonly（hash 见 git log） |
| 2026-12-22 | R6 用户需求/默认 | 用户 m04502：先做点 X 关闭时询问是否最小化到系统托盘；完成后手动安装，再派子智能体用 MCP 整理旧下载（`E:\JM下载`）。3 问 `ask_user_question` 300s 超时 → 按推荐默认：每次弹窗 / 默认最小化到系统托盘 / 可不再询问且设置页可重开；旧下载先只读盘点、确认后再改 | 用户原话 m04502；问询超时；默认见 §4.6；最终汇报须说明 |
| 2026-12-22 | R6 实现+回修 | impl-r6-tray（task-21/24）：`CloseAskOnClose=1`、`ShowCloseType` 默认 1；`closeEvent` 弹窗/最小化/退出路由；ShowCloseDialog 取消/默认最小化；托盘恢复/退出；设置页 closeAskBox；UI/翻译/Str；25→26 回归测试；verify-r6 观察 1 回修：`MinimizeToTray()` 先 `_CloseActiveCloseDialog()` | `[实跑]` 297 tests OK；`git diff --check` 0；详见 §4.6 |
| 2026-12-22 | R6 构建 | impl-r6-build（task-22→25）：升 1.3.9；回修后重打；回修后全量 88.8s；最终包 78,300,829 B SHA `CDC12D...50787`；SMOKE 8.4s；1.3.8→新 1.3.9 原位升级/卸载；旧 1.3.8 保留；首轮作废包 `CC203B...` 已覆盖 | `[实跑]` 297 tests OK（33.399s）；verify-r6 安装/升级 98/98；详见 §4.6 |
| 2026-12-22 | R6 独立验证 | verify-r6（task-23/26）首轮 PASS + 回修复验 PASS：296→297 tests；253/253→269/269 checks；真实 Windows QPA `WM_SYSCOMMAND/SC_CLOSE`、`WM_CLOSE`；弹窗/最小化/托盘恢复/退出/MCP 保持；2 条非阻塞观察（① 已修；② 设置项文案硬编码保留） | `[实跑]` 报告 `%TEMP%\jm-r6-verify\task26-report.md`；真实 config SHA `8C0E...79095` 未变 |
| 2026-12-22 | R6 文档/交付 | 回填 `DEVELOPMENT.md` v0.5（§0/§1/§2.2–§2.4/§4.6/§5/§6.4/§7/§8/附录）、README 1.3.9+R6；隐私扫描 PASS（21 文件，真实 token 0，新增行高危词 0；既有上游内网示例地址行未改、`E:\JM下载` 为用户提供路径）；提交/推送 `moonly`；`dist/installer/JMComic-qt-moonly-Setup-1.3.9.exe` 交用户手动安装；之后等用户登录由子智能体用 MCP 只读盘点 → 确认后整理旧下载 | `[实跑]` 297 tests OK；verify-r6 PASS；提交 hash 见 `git log`；用户手测待做 |
| 2026-12-22 | R5 用户需求 | 用户要求 Windows 双击 exe 安装包：手动选安装路径；后续新版沿上次路径原位升级、不丢已有数据。lead 解释此前仅源码、无 exe，开始 R5 | 用户原话 m03952；方案/计划 m04021；`ask_user_question` 超时 m04023 |
| 2026-12-22 | R5 方案默认 | 4 项 `ask_user_question`（超分版本/数据目录/是否沿用 MCP 配置/是否 Release）300s 无回答 → 按推荐默认：nosr 无超分、独立 `%LOCALAPPDATA%\JMComic-qt-moonly`、沿用当前 `src/data/config.ini`、本地交付不发 Release；用户未逐项确认，如改口按新决定 | prompt m04021；超时 m04023；最终汇报须说明 |
| 2026-12-22 | R5 数据目录+测试 | impl-r5-data（task-18）：`Setting.GetWindowsDataDir()`/`InitWindowsDataDir()` + `src/start.py` 调用（try 内、Setting.Init 前）；新增 `tests/test_windows_data_path.py` 10 用例；全套 **271 tests OK（21.611s）**；模拟 frozen 写出 temp data/logs | `[实跑]` 271 tests OK、new 10 OK（0.030s）、compileall=0；verify-r5 复跑 271 OK（21.765s） |
| 2026-12-22 | R5 构建/冒烟 | impl-r5-build（task-19）：新增 `script/build_windows_installer.py`、`script/installer/jmcomic-moonly.iss`、`script/smoke_windows_installer.py`；PyInstaller 6.22.3 + Inno Setup 6.7.4；正式包 74.67 MiB SHA256 `881844...8F611`；`--upgrade-test-version 1.3.8.1` 测试包 SHA256 `7D5F...B619A`；冒烟 SMOKE OK 8.0s；自检 E2E PASS | `[实跑]` 全量 97.6s、`--skip-app` 27.6s（hash 同首次）、冒烟/自检见 §4.5「验证」 |
| 2026-12-22 | R5 独立验证 | verify-r5（task-20）**PASS，无阻塞**：271 tests OK；自定义含空格/中文路径安装+桌面/开始菜单 lnk+卸载项；1.3.8.1 不带 `/DIR` 升级仍用旧自定义路径、Selected Tasks 保留、marker/config SHA 不变；安装版 offscreen 18765 监听、401/错 token 401、initialize 200、tools/list 10 工具；卸载/默认路径卸载后无残留，真实配置 SHA 未变。报告 `%TEMP%\jm-r5-verify\REPORT.md` | `[实跑]` 临时脚本/日志同目录；详见 §4.5「验证」；真实 20:07 seed config SHA `8C0E...79095` 未变 |
| 2026-12-22 | R5 文档/交付 | 回填 `DEVELOPMENT.md` v0.4（§2.2/§2.3/§2.4/§4.5/§5/§6.4/§7/§8/附录）；新增脚本/iss/测试；测试安装均已卸载清理；`dist/installer/JMComic-qt-moonly-Setup-1.3.8.exe` 交用户 GUI 验收；未发 Release | `[实跑]` verify-r5 PASS；提交 `moonly`（哈希见 `git log`）；用户安装/手测待做 |
| 2026-12-22 | R4 独立验证 | verify-r1（task-17）最终 **PASS**，无阻塞代码缺陷：复跑全套 261 tests OK（21.957s）；真实 HTTP 84 checks/0、host 生命周期 39/0、真实 parser+start_download 真链路 28/0、Setting/UI 30/0；DSH 实调 PASS（headless 限制已确认） | `[实跑]` 脚本 `%TEMP%\jm-r4-verify\verify_{http,host,tools,ui}.py`；详见 §4.4「验证」 |
| 2026-12-22 | R4 DSH 接入 | `plugin_manager install_bundle` 安装 `@local/jmcomic-mcp` v1.0.0（applied）；`~/.dsh/.credentials.yaml` 写 `refs.JMCOMIC_MCP_TOKEN`；真实 `src/data/config.ini` 启用 18765；临时 headless McpHost 下 DSH 动态加载 10 个 `mcp__jmcomic__*` 工具 | `[实跑]` DSH 调 get_status/get_settings 成功（不泄漏 token）、search→NOT_LOGGED_IN、get_book 非法→INVALID_ARGUMENT；get_downloads/list_local_library 需真实 MainView，headless 报 INTERNAL_ERROR（见 §4.4「DSH 接入」）；临时 host 收尾停止 |
| 2026-12-22 | R4 实现 | impl-r4-core2/impl-r4-ui：新增 `src/server/mcp/`（bridge/server/tools/host）+ 5 个 MCP 测试文件；`setting.py` McpEnable/McpPort/McpToken；`setting_view.py` MCP 区块；`main_view.py` 生命周期；requirements 加 mcp==2.4.0；`docs/moonly/R4_MCP_SPEC.md`、`integrations/dsh/jmcomic-mcp/` | `[实跑]` 全套 261 tests OK（21.7s）；compileall/diff check 0；**独立验证/DSH 实测见下条/§4.4** |
| 2026-12-22 | R4 定案 | 用户确认开工（m01419）并要求完成后汇报；10 工具、默认端口 18765、in-process Streamable HTTP、只绑 127.0.0.1、默认关闭+设置页启用、token 存 config.ini、仅 start_download 写、DSH 配置型 bundle | 用户确认（2026-12-22 上午，用户上班后验收）；见 §4.4 |
| 2026-12-22 | R4 调研/设计 | r4-api-scout / r4-embed-scout / mcp-sdk-scout 三路只读调研 → 写 `docs/moonly/R4_MCP_SPEC.md`（17.6KB，实现契约） | 只读；规格见文件 |
| 2026-12-21 | R3 回修+复验 | verify-r1 发现 B1（`SafeName` 正则漏清洗反斜杠）、B2（RGB/L tRNS PNG 透明被吞）；impl-r3 修复并加测试（116 用例）；verify-r1 复验 PASS：116 tests OK、naming 93/0、images 126/0、structure 591/0 | `[实跑]`；见 §4.3「实现」回修条 |
| 2026-12-21 | R3 验证 | verify-r1 独立验证初轮 **PASS**（无阻塞）；全量 116 tests OK；结构 591、图片 122、命名 71（4 fail 均为 B1）、钩子 120、TaskEpub 真实线程 92、设置 70、菜单 10；B1/B2 建议修；回修复验后 naming 93/0、images 126/0 | 脚本在 `%TEMP%\jm-r3-verify\`（仓库外）；回修复验报告见上 |
| 2026-12-21 | R3 实现 | impl-r3：新增 `src/tools/epub_export.py`（751 行）、`src/task/task_epub.py`（253 行）、`tests/test_epub_export.py`（40 用例）、`tests/test_epub_integration.py`（28 用例）；改 `setting.py`/`setting_view.py`/`qt_task.py`/`download_status.py`/`download_view.py`/`main_view.py`，`test_download_name_jm.py` 仅 count 5→6；lead 复核 + verify-r1 | `unittest`: 116 tests OK（R1 27 + R2 21 + R3 68）；未做真机手测 |
| 2026-12-21 | R3 用户确认 | 用户 21:49 答 12 问：自动+手动、自动默认开、**每章一本**、书目录内同名、智能保留、来源**“原图和超分之后的各一份”**、不联网、可重排单页 RTL、直接覆盖、失败不影响下载状态、只导已完成章、旧书不自动；21:57 答 5 补充：**epub/ 子目录**、**逐章即导**、先原图后超分补齐、自动成功静默、封面=本章第一页 | 用户确认（ask_user_question 两次，2026-12-21 21:49 / 21:57） |
| 2026-12-21 | R3 设计 | design-r3 只读调研（初版整本方案 + 按用户改选每章/双版本后的修订方案）；确认触发钩子 `DownloadCompleteCallBack`/`DownloadStCallBack(Cache)`/`AddItemConvertBack`、`epub/` 目录避免 NAS zip 误打包、EPUB 3+NCX、原子写与占用 | 只读，未改仓库；最终规格见 §4.3（lead 整合用户确认） |
| 2026-12-21 | R2 实现 | impl-r1 按用户 2026-12-21 确认实现：`Setting.SaveNameWithJM`（默认 1）+ `BuildBookDirName` helper + `GetDownloadPath/GetConvertPath`（dirname 推导修复）+ 设置页 `saveNameWithJMBox`（frame_15、默认勾选）+ `nas_item.py` 书名目录/整本 zip 名；新增 `tests/test_download_name_jm.py` 21 用例；lead 复核 | `unittest`: 48 tests OK；未做真机手测 |
| 2026-12-21 | R2 验证 | verify-r1 独立验证 **PASS**：48 tests 复跑；旧 oracle 对比 4776 组、JM 矩阵 15065 checks、DownloadItem 集成 661 checks、NAS 6559 checks、设置 138 checks、本地阅读、静态范围；无阻塞缺陷。记录项：F1 既有 cbz+标题含 `.zip` 的 `replace` 误替换（非 R2 引入，未改）；F2 超长 bookId 前缀截断；F5 AuthorDir 保留名风险（既有） | 验证脚本在 `%TEMP%\jm-r2-verify\`（仓库外）；验证后仓库源文件未变 |
| 2026-12-20 | R1 验证 | verify-r1 独立验证 **PASS**：复跑 27 tests OK；20 个对抗场景 + 200 seeds fuzz + 真实 `TaskHttp` 回调链 + 设置 8 项检查 + compileall/import；未发现阻塞缺陷。非阻塞观察：O1 跨轮旧回调（真实 `HandlerTask._TakeTask` 原子消费，不可达）、O2 登出丢回调无超时（原有限制）、O3 `SwitchCurrent(bookList=False)` 原语义保留、O4 新控件文案硬编码中文（同备份区先例） | `verify-r1` 报告 2026-12-20；验证前后 `git diff` 一致 |
| 2026-12-20 | R1 实现 | impl-r1 实现 R1：`download_some_view.py` 轮次重试（间隔 1s 递增、3 并发、token 防串台、状态“正在重试 (r/max)”）；`setting.py` 新 `Setting.GetInfoRetryCount`（默认 2，0..10）；`setting_view.py` 下载区新数值框；新增 `tests/test_download_some_retry.py` 27 用例。lead 复核 + verify-r1 独立验证 | `unittest`: 27 tests OK；未做真机手测 |
| 2026-12-20 | R2 设计 | design-r2 只读设计调研：命名统一落点、`[JM{id}] {title}` 前缀、`SaveNameWithJM`、旧数据兼容、风险、4 个待确认问题（见 §4.2） | 只读；待用户确认 |
| 2026-12-20 | 需求 | 用户确认 R1：每本默认 2 轮重试、间隔每次重试 +1 秒、不重试 NotFoundBook/SpaceEps/OfflineModel、重试次数改为设置页可调；R1 进入实现 | 用户确认（2026-12-20 21:40） |
| 2026-12-20 | 环境 | 建 `.venv`（Python 3.11），清华源装 `src/requirements_nosr.txt`：PySide6 6.9.3、jmcomic 2.6.20、curl_cffi 0.16.3 等（未装 sr-vulkan） | `pip` exit 0；`import PySide6, jmcomic` 输出版本 OK |
| 2026-12-20 | 环境 | 运行 `script/build_qrc.py` 生成 `src/images_rc.py`；offscreen 导入 `DownloadSomeView` 并实例化 + `AddBookInfo(['123','456'])`（2 行）；只产生字体目录告警 | 各命令 exit 0；`totalLabel` 为空因未调 `Str.Reload`，状态列为空同理 |
| 2026-12-20 | 文档 | 建立 `docs/moonly/DEVELOPMENT.md`：项目速览、环境/构建、架构与调用链、R1-R4 要点、需求状态、约定与坑、接手清单 | 只读静态调研；**未运行项目** |
| 2026-12-20 | 调研 | 确认需求背景：误 fork 的 `hect0x7/JMComic-Crawler-Python` 路线已废弃，改用本仓库；`jmcomic==2.6.20` 仅 `JmCryptoTool` 解密 | `git remote -v`；`src/server/req.py:443-444`、`user_handler.py:1314-1315` |
| 2026-12-20 | 环境 | 记录 HEAD `cddebc3`（2026-12-14）与浅克隆（`rev-list --count HEAD`=1，`.git/shallow`）；完整历史待补 | `git rev-parse --is-shallow-repository` |
| 待补 | 环境 | 补全 git 历史（上次完整下载遇网络中断） | 未做 |
| 待补 | 环境 | 启动完整 GUI 并实跑（登录/搜索/获取信息/下载）；R1/R2/R3/R4/R5/R6 真机手测（含真机 GUI 下 MCP 工具、安装版 GUI 向导/安装后启动、真实托盘点击/Alt+F4） | 未做（依赖/导入/实例化/297 离线测试已通过；DSH 对临时 headless host 的 get_status/get_settings 已实调；R4 独立验证见 §4.4；R5 安装包/升级由 verify-r5；R6 由 verify-r6，见 §4.5–§4.6） |

## 8. 给下一个 agent 的接手清单

- [ ] 读本文 §0/§1/§5/§6；确认需求状态与用户已拍板事项。**不要替用户做未确认的选择**（有疑点按用户全局规则用 `ask_user_question`；R1–R4 已确认并实现（均待真机手测）；R5 的 4 个方案问题超时未答，按推荐默认推进（见 §4.5）；R6 的 3 个方案问题超时未答，按推荐默认推进（见 §4.6）；用户如改口按新决定；R4 规格见 `R4_MCP_SPEC.md`；R3 细节均已问定，别再自行改规格）。
- [x] 查 git：`git status`、`git log -1`；当前应在 `moonly`；不要动 `main`/upstream，不要 force push。**R11（1.3.12）已提交 `e2c8f89` 并已推 `origin/moonly`**（R11 代码 `e2c8f89` + 1.3.12 文档回填 `b97a3d2` 已入库；4 个新测试文件与 `src/tools/epub_export.py` 竞态修复均已入库，勿丢）。**R12（1.3.13）代码已提交 `3a9542b0`**（基于 `b97a3d2`；31 文件 +5605/−1575，含新增 `src/server/login_route.py` + 5 个新测试、版本/README/SKILL；**verify-r12 PASS、1.3.13 已构建 + full smoke PASS**；本 `DEVELOPMENT.md` 回填随文档提交，hash 见 `git log`，准备随该文档回填提交一并推 `origin/moonly`；待用户安装手测；勿丢）。
- [x] 备环境（2026-12-20 完成）：`.venv` 已装 `requirements_nosr.txt`；`src/images_rc.py` 已生成；offscreen 导入/实例化通过。`[ ]` 待启动完整 GUI：`cd src; ..\.venv\Scripts\python.exe start.py`；首次实跑后在 §7 记一行。
- [x] R1（2026-12-20 已实现；27 离线用例通过；待用户真机手测）：代码见 §4.1「实现」；新提交后 §4.1「现状」的旧行号可能再漂移，以函数名为准。
- [x] R2（2026-12-21 已实现；全套 116 离线用例 + 独立验证 PASS；待用户真机手测）：见 §4.2「实现」；行号以当前提交为准。
- [x] R2-后续：旧本子整理——**2026-12-23 已完成（按推荐默认）**：365 个旧目录前缀 `[JM{bookId}]`、旧库 365 条路径同步（备份 `build/oldlib-audit/apply/backup/old_download.db.before`），详见 §4.7。666 missing/7 条 status=2007 原样；新版下载库未迁（仍只有 `[JM1500742]` 1 条）。**不要重复整理；如要迁 365 条到新版先退出 app 并另确认。**
- [x] R3（2026-12-21 已实现；R3 68 用例 / 全套 116 离线用例 OK + verify-r1 独立验证 PASS + B1/B2 回修复验 PASS；**待用户真机手测**）：读 §4.3「实现」（每章一本、原图+超分双版本、`epub/` 子目录、逐章即导、自动开关默认开、封面=本章第一页）；代码 `epub_export.py` + `task_epub.py`，接 `DownloadStatus` 三处钩子、`DownloadView.SelectMenu`、设置页；**真机手测清单见 §2.4** → 有问题回修；无问题标“已完成”。
- [x] R4（2026-12-22 已实现；R4 145 用例 / 全套 261 离线用例 OK；独立验证 PASS；待用户真机/DSH 实测）：读 §4.4 + `R4_MCP_SPEC.md`；代码 `src/server/mcp/` + `setting.py:198-202` + `setting_view.py` MCP 区块 + `main_view.py` 接线；DSH bundle `integrations/dsh/jmcomic-mcp/`。**不要手动改 profile，安装走 plugin_manager；token 只在 ~/.dsh/.credentials.yaml 的 refs.JMCOMIC_MCP_TOKEN**。
- [x] R5（2026-12-22 已实现并构建；verify-r5 独立验证 PASS；**待用户双击安装验收**）：读 §4.5 + §2.4 R5；改动 `src/config/setting.py:346-371`、`src/start.py:60-63`、`tests/test_windows_data_path.py`、`script/build_windows_installer.py`、`script/installer/jmcomic-moonly.iss`、`script/smoke_windows_installer.py`。当前安装包 `dist/installer/JMComic-qt-moonly-Setup-1.3.9.exe` 已含 R6（gitignored；源码克隆后需自行重建，命令见 §4.5）；旧 1.3.8 仍保留；升级测试包只作验证；当前默认只做 nosr，超分完整版/R5-后续待用户确认。
- [x] R6（2026-12-22 已实现并构建；297 tests OK；verify-r6 独立验证 PASS；**待用户手动安装 1.3.9 并真机手测**）：读 §4.6 + §2.4 R6；改动 `src/config/setting.py:137-146`、`src/view/main/main_view.py:461-576`、`src/component/dialog/show_close_dialog.py`、`src/component/system_tray_icon/my_system_tray_icon.py`、`src/view/setting/setting_view.py:218-236,654,724-729`、`ui/component/ui_exit.ui`+gen、`str.py`+translate、`tests/test_close_to_tray.py`；版本三处 1.3.9。用户 2026-12-23 已安装登录；子智能体已按 §4.7 完成旧下载整理。
- [x] R7（2026-12-23 已实现；17 新测 / 350 OK）：彻底禁用检查更新；见 §4.8。旧 config 键被忽略，仅 config.txt 接口配置保留。
- [x] R8a（2026-12-23 已实现；36 新测 / 350 OK）：nosr 全入口降级守卫；见 §4.9a；`TaskWaifu2x` 未改。
- [x] R8b（2026-12-23 已构建）：完整超分版构建链 + 1.3.10 全量包；见 §4.9b；用户待安装验证。
- [x] R9（2026-12-23 已实跑）：365 条迁入新版 download.db，366/477，live_postcheck 48/48；见 §4.10；不要重复/回滚除非需要。
- [x] R10（2026-12-23 已交付）：DSH MCP skill `jmcomic-moonly-mcp`（repo + 安装副本）；见 §4.11。
- [x] 1.3.11 表头修复（2026-12-23 已构建 + 冒烟）：`download_view.py` 列宽自适应 + `tests/test_download_header_width.py` 9 新测 / 359 全套 OK（lead 复跑 88.355s）；1.3.11 full 包 `dist\installer\JMComic-qt-moonly-Setup-1.3.11.exe`（192,655,240 B，SHA256 `ABBA72...B6D81`，构建 181.9s）；full smoke PASS 9.4s（用户退出 1.3.10 后）；代码提交 967470b；见 §4.12。未安装（待用户手动安装/目视）。
 - [x] DSH 0.3.0-rc.5 兼容（2026-12-23）：bundle 的 `mcp-jmcomic` 行已补 `inject: [credentials]`；toggle 后 active，10 个 `mcp__jmcomic__*` 工具恢复并实调 `get_status` 成功；改 bundle 后如不生效，用 plugin_manager 关闭→启用（或重启 DSH）；见 §4.4 DSH 接入。
- [x] R11（2026-12-24 已实现并提交 `e2c8f89`、已推 `origin/moonly`；63 新测 + 竞态回归 3 = 425 全套）：读 §4.13；改动 `download_item.py:84-87`、`download_status.py:330-796`、`task_epub.py:48-247`、`download_view.py:35-51,80,109,433-475,685-826`、`ui/ui_download.ui` + `src/interface/ui_download.py`、`epub_export.py:66,230,268,742`（RLock 竞态修复）、`tests/test_download_header_width.py`、`tests/test_epub_integration.py` + 4 个新测试（`test_epub_batch_ui.py`、`test_epub_progress_state.py`、`test_epub_pause.py`、`test_epub_io_lock.py`）；1.3.12 版本/README/SKILL 已随 `e2c8f89` 提交；DEVELOPMENT 见 1.3.12 文档回填提交（hash 见 `git log`）；**1.3.12 已构建（111.2s / exit 0 / 192,691,183 B / SHA256 `82EC38...C88BE`）+ full smoke PASS 9.3s**；**verify-r11 最终结论 PASS（修复后，`build/_r11_verify/FINAL_REPORT.md`）**；构建/smoke/verify 与代码提交均已完成；竞态修复见 §4.13。
- [ ] R11 用户手测（待做）：安装 1.3.12（或直接安装含 R11 的 1.3.13）后目视双按钮 / 4 列 / 表头排序 / 暂停恢复，以及真实 DPI / 1020 横向滚动表现（未实装）。
- [x] R11 提交：代码提交 `e2c8f89`（19 文件 +3418/−68，含 9 个已改代码/旧测试文件、4 个新测试（含 `tests/test_epub_io_lock.py`）、版本/README/SKILL；DEVELOPMENT 见上方文档回填提交（无源码改动））；文档回填提交 hash 见 `git log`；不提交 `data/`、`src/images_rc.py`、日志、`config.ini`、`dist/`、`build/`（构建产物均 gitignored）；已推 `origin/moonly`。
- [x] R12（2026-12-24 已实现并验证；R12 85 新测 / 510 全套 OK（lead 102.267s；verify 最终 99.016s）；**verify-r12 PASS、1.3.13 已构建 + full smoke PASS；代码已提交 `3a9542b0`，准备随文档回填提交一并推送 `origin/moonly`；待用户安装手测**）：读 §4.14；新增 `src/server/login_route.py`（纯函数）+ `tests/test_login_route_fallback.py`（32）、`tests/test_login_route_probe.py`（25）、`tests/test_download_compact.py`（8）、`tests/test_epub_retry_filter.py`（13）、`tests/test_translation_sync.py`（7）；改 `src/config/setting.py`（`LoginRouteAutoFallback=1`/`LoginRouteHealthCheck=1`/`DownloadCompactMode=0`）、`src/server/req.py`、`src/server/user_handler.py`、`src/view/user/login_new_widget.py`、`src/view/user/login_new_view.py`、`src/view/user/login_proxy_new_widget.py`、`src/view/download/download_view.py`、`src/view/download/download_status.py`、`ui/ui_login_new.ui`、`ui/ui_download.ui` + 重生成 `src/interface/ui_{login_new,download}.py`、`script/build_translate.py`、`translate/*.ts`、`res/tr/tr_{en,hk}.qm`；版本/README/SKILL/DEVELOPMENT 已回填 1.3.13 / v0.11；verify PASS（8 探针 1469/0；low L1/L2 见 §4.14）与 1.3.13 构建（144.5s / 192,702,308 B / SHA256 `993F21...951372`）/ full smoke PASS（9.8s）已回填；代码提交 `3a9542b0`（31 文件 +5605/−1575）；本文件随文档回填提交（hash 见 `git log`）。
- [x] R12 阶段二（2026-12-24 已完成验证/构建/冒烟/文档回填；**代码已提交 `3a9542b0`；本文件随文档回填提交**）：build-r12 已回填 `build/_r12_verify/FINAL_REPORT.md` 结论/耗时/残余观察（PASS；最终工作树 510/99.016s OK + 8 探针 1469/0；low L1/L2）；1.3.13 全量构建 exit 0 / 144.5s（外层 144.8s）/ 192,702,308 B / SHA256 `993F21...951372` / AppVersion 1.3.13（`build/build_1313.log`）；full smoke PASS 9.8s / exit 0（`build/smoke_1313_full.log`；真实 LOCALAPPDATA 未动）；已回填 README/DEVELOPMENT/§5 状态；**代码提交 `3a9542b0ca01e7e40a9d62948588cfcae30dc457`（31 文件 +5605/−1575，含版本/README/SKILL）；本 DEVELOPMENT 随后的文档回填提交 hash 见 `git log`，准备随该文档回填提交一并推送 `origin/moonly`；待用户安装手测**。
- [ ] R12 用户手测：安装 1.3.13 后目视登录自动回退/启动探测、下载页「只看未完成/失败」/「重试失败项」/「紧凑模式」、英文/繁中切换（§2.4）；1.3.13 安装包已构建 + full smoke PASS；代码已提交 `3a9542b0`，待随文档回填提交推送 `origin/moonly` 后安装。
- [ ] 接手第一轮先回报：读了什么、当前状态、准备做什么、还有什么待确认。

## 附录 A：关键文件快速索引

| 想改什么 | 去哪里 |
|---|---|
| 批量下载窗口 / 自动重试 | `src/view/download/download_some_view.py`（R1 后：Start 185 / StartGetBookInfo 296 / OpenBookBack 327 / Download 457；实现说明见 §4.1） |
| 下载命名 / JM 号 | `src/view/download/download_item.py`（`BuildBookDirName` 16-42、`GetDownloadPath` 296、`GetConvertPath` 364）；`src/view/nas/nas_item.py:126-190`；`Setting.SaveNameWithJM` `setting.py:186`；`setting_view.py:169` |
| 下载状态机 / 完成触发 | `src/view/download/download_status.py`（SetNewStatus 22、DownloadCompleteCallBack 235） |
| R3 EPUB 导出 | `src/tools/epub_export.py`（纯 Python 构建）、`src/task/task_epub.py`（后台队列）、`download_status.py` 的 `_OnEpsProgress` 钩子、`download_view.py` 的 `导出 EPUB（每章）`、`setting.py` `EpubAutoAfterDownload`、`setting_view.py` 新 checkbox |
| R11 EPUB 批量导出/进度/暂停（1.3.12） | 看 §4.13；`download_view.py`（SortableTableItem 35-51、_UpdateEpubColumns 433-475、StartAllEpub 748-821、PauseAllEpub 823-826、ClickExportEpub 685-746）、`download_status.py`（GetEpubEligibleItems 330、GetEpubStats 377、_QueueEpubExport 537、_FinalizeEpubJob 676、PauseEpubExports 741、ResumeEpubExports 786）、`task_epub.py`（PauseAll 160、Resume 182、IsPaused 187）、`download_item.py:84-87` 运行态、`ui/ui_download.ui` + `src/interface/ui_download.py`、`src/tools/epub_export.py:66` `_EPUB_IO_LOCK`（`:230,268,742`）；测试 `tests/test_epub_{batch_ui,progress_state,pause}.py`（63）+ `tests/test_epub_io_lock.py`（3） |
| R12 登录线路回退/探测 + 下载筛选/重试/紧凑 + 英繁（1.3.13） | 看 §4.14；`src/server/login_route.py`（纯函数：`LOGIN_PROBE_TIMEOUT` 8、`GetLoginRouteCandidates` 28、`IsLoginRouteFailure` 59、`IsLoginProbeHealthy` 75）、`src/server/req.py`（`LoginReq2` 565、`LoginRouteProbeReq` 606）、`src/server/user_handler.py`（`_GetTaskHttpStatus` 29、`LoginReq2Handler` 198、`LoginRouteProbeHandler` 245）、`src/view/user/login_new_widget.py`（`Login` 81、`_StartLoginAttempt` 121、`LoginBack` 130、`_FinishLoginSuccess` 165、`_ApplyLoginSuccess` 182）、`src/view/user/login_new_view.py`（`StartLoginRouteProbe` 86、`CancelLoginRouteProbe` 107、`OnLoginRouteProbeBack` 112）、`src/view/user/login_proxy_new_widget.py`（`LoadSetting` 286、`SaveLoginRouteSetting` 326）、`src/view/download/download_view.py`（`_HeaderBaseWidths` 263、`ApplyCompactMode` 271、`ToggleCompactMode` 339、`_UpdateEpubColumns` 541、`RetryFailedEpub` 938、`_IsSearchMatch` 1274、`_IsEpubUnfinishedOrFailed` 1290、`_UpdateEpubFilterVisibility` 1304、`CheckHideItem` 1337）、`src/view/download/download_status.py`（`GetEpubRetryItems` 369）、`ui/ui_{login_new,download}.ui` + `src/interface/ui_*.py`、`script/build_translate.py`（`RUNTIME_TRANSLATION_SOURCES` 44）、`translate/*.ts` + `res/tr/tr_*.qm`、`src/config/setting.py`（187/189/208）；测试 `tests/test_login_route_{fallback,probe}.py`（57）+ `tests/test_download_compact.py`（8）+ `tests/test_epub_retry_filter.py`（13）+ `tests/test_translation_sync.py`（7） |
| R4 本机 MCP | `src/server/mcp/`（host/bridge/server/tools）、`setting.py:198-202`、`setting_view.py:216-346`、`main_view.py:95-103,322-327,552-558`；规格 `docs/moonly/R4_MCP_SPEC.md`；DSH bundle `integrations/dsh/jmcomic-mcp/` |
| R5 安装包 / 数据目录 | 构建 `script/build_windows_installer.py`、`script/installer/jmcomic-moonly.iss`、`script/smoke_windows_installer.py`；数据根 `src/config/setting.py:346-371`、调用 `src/start.py:60-63`、测试 `tests/test_windows_data_path.py`；当前产物 `dist/installer/JMComic-qt-moonly-Setup-1.3.9.exe`（1.3.8 保留）；详见 §4.5 |
| R6 关闭询问 / 到系统托盘 | `src/view/main/main_view.py:461-576`（closeEvent 路由、MinimizeToTray/_ExitMainWindow/ExitFromTray）、`src/component/dialog/show_close_dialog.py`、`src/component/system_tray_icon/my_system_tray_icon.py`、`src/config/setting.py:137-146`（CloseAskOnClose/ShowCloseType）、`src/view/setting/setting_view.py:218-236,654,724-729`、`ui/component/ui_exit.ui`+gen、`tests/test_close_to_tray.py`；详见 §4.6 |
| 旧下载整理（R2-后续） | 看 §4.7；旧库 `E:\jmcomic_v1.3.0_windows_x64\jmcomic\data\download.db`；本地证据（gitignored）`build/oldlib-audit/{db,mcp,apply}/`；新版 download.db 不读旧库 |
| R7 禁更新 | 看 §4.8；`src/view/help/help_view.py`（只剩 InitUpdateConfig）、`src/config/setting.py`（无 IsUpdate/IsPreUpdate）、`src/server/req.py`（无 CheckUpdateReq）、`tests/test_update_disabled.py` |
| R8 nosr 守卫 / 完整超分 | 看 §4.9；`src/view/download/download_view.py`（WAIFU2X_NOSR_MSG/_CanConvert）、`src/view/tool/batch_sr_tool_view.py`、`src/view/read/read_new_graphics.py`、`tests/test_sr_guard.py`；`script/build_windows_installer.py --full/--stage-only`、`script/smoke_windows_installer.py --full`、`build/venv-sr`（gitignored） |
| R9 迁移证据 | `build/oldlib-audit/migrate/{PLAN.md,REPORT.md,live_verify.json,live_postcheck.json,backup/}`（gitignored）；live DB 366 download/477 eps |
| R10 DSH MCP skill | `integrations/dsh/jmcomic-mcp/skills/jmcomic-moonly-mcp/`；安装副本 `%USERPROFILE%\.dsh\skills/jmcomic-moonly-mcp/`；fallback `scripts/jm_mcp_call.py` |
| R5 首个启动引导（原有限制） | `src/view/main/main_view.py:313-318`：`SavePath` 空/`IsInitSave==0` 会先弹 `DownloadDirView`；`:322-325` 才 `mcpHost.AutoStart()`（MCP 冒烟需 seed `IsInitSave=true` + SavePath） |
| 下载入库 / 恢复 | `src/view/download/download_view.py`（AddDownload 196、Init 138）、`download_db.py` |
| 请求 / 底层重试 | `src/server/server.py:250-286`、`src/server/req.py:712-726`、`src/server/error.py` |
| 请求回调 | `src/task/task_http.py`、`src/task/qt_task.py`、`src/server/user_handler.py` |
| 设置项 / 设置界面 | `src/config/setting.py`、`src/view/setting/setting_view.py`、`ui/ui_setting_new.ui` |
| 封面多选批量入口 | `src/component/list/comic_list_widget.py:101-207,502-510`；`src/qt_owner.py:534-536` |
| 文件 / 字符串工具 | `src/tools/tool.py`、`src/tools/str.py` |
| 本地阅读 / NAS zip 参考 | `src/view/tool/local_read_view.py`、`src/task/task_upload.py:137-207` |
| 构建 / CI | `script/*.py`（含 `build_windows_installer.py`、`smoke_windows_installer.py`、`installer/*.iss`）、`.github/workflows/CI.yml` |
