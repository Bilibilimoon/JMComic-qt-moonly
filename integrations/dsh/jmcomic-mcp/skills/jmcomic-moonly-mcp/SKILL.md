---
name: jmcomic-moonly-mcp
description: "通过 JMComic-qt-moonly 的本机 MCP 服务查询漫画并（仅在用户明确要求时）发起下载：搜索漫画、分类浏览、书籍详情、漫画评论、本地漫画库、下载进度、白名单设置与 MCP 连通性。Use when 用户提到 JMComic、JMComic-qt、本子、本子下载、搜索漫画、漫画评论、本地漫画库、下载进度或 MCP。Not for 其他漫画站点、普通网页抓取、旧下载文件改名/移动/删除/整理。"
---

# JMComic-qt-moonly 本机 MCP

JMComic-qt-moonly 在应用进程内提供仅本机可用的 MCP 服务（Streamable HTTP，默认 `http://127.0.0.1:18765/mcp`，Bearer 鉴权），共享应用登录态、下载队列与本地库。DSH 安装配置型 bundle 后得到 10 个 `mcp__jmcomic__*` 原生工具；本 skill 附带 `scripts/jm_mcp_call.py` 作为 HTTP fallback。

## 0. 红线（先读）

- **默认只读**。`start_download` 是唯一写工具：**只有用户明确要求下载时才可调用**。搜索、看详情、看评论、查进度、查本地库、读设置绝不附带调用它，也不要拿它“测试”。
- **不要重复下载已有书**：先查 `list_local_library` 和 `get_downloads`；已在本地库或下载队列里的书不调用 `start_download`。
- **MCP 没有改名、移动、删除、旧库整理、改设置、登录、发评论、收藏、签到、超分接口**。旧文件整理只能走文件/DB 操作并另行征得用户确认；MCP 不是入口。
- **token 安全**：绝不打印、读出、回显或写入仓库/聊天/日志/命令参数。不要 `cat`/`Get-Content`/`grep` 含 token 的配置文件。fallback 脚本会自己读取；不要手动粘贴 token。`get_settings` 是白名单脱敏结果，不要尝试绕过。
- **不要忙等**：轮询下载要有间隔和终止条件；失败最多重试 1–2 次并说明。

## 1. 前提

1. JMComic-qt-moonly 正在运行（当前 v1.3.14）；远程工具要求已登录。
2. 应用「设置 → MCP 服务（本机）」已启用，状态“运行中”，默认端口 18765。服务只监听 `127.0.0.1`，是 JMComic-qt 的 **in-process** 服务：**应用退出或关闭 MCP 后立刻断开**，重新打开应用才恢复。
3. DSH 侧已安装并启用配置型 bundle `integrations/dsh/jmcomic-mcp/`（包名 `@local/jmcomic-mcp`，插入 `@deepseek-ai/dsh-mcp-client` 记录：id `mcp-jmcomic`、serverName `jmcomic`）。它通过 ${credential:JMCOMIC_MCP_TOKEN} 引用 DSH 凭据 `~/.dsh/.credentials.yaml` 的 `refs.JMCOMIC_MCP_TOKEN`；该 token 必须与 config.ini 的 McpToken 一致。**不要手改 .credentials.yaml 或把 token 写进 `cordis.patch.yml`。**
4. 若改过 JMComic 的 MCP 端口：同步把 bundle `cordis.patch.yml` 里的 URL 改成 `http://127.0.0.1:<新端口>/mcp` 并重载 bundle，否则 18765 会连不上。
5. DSH 的 MCP client 设了 `failOnStartupError: false` 与长期重连（最长约 30 秒一次）；DSH 可以先于 JMComic 启动，但 JMComic 没开时工具不可用/调用会失败。

## 2. 第一步：确认工具与状态

当前会话工具清单若出现以下 10 个 `mcp__jmcomic__*` 工具，就直接用原生调用（参数就是 JSON 对象）：

`mcp__jmcomic__get_status`、`mcp__jmcomic__search`、`mcp__jmcomic__list_categories`、`mcp__jmcomic__search_category`、`mcp__jmcomic__get_book`、`mcp__jmcomic__get_book_comments`、`mcp__jmcomic__start_download`、`mcp__jmcomic__get_downloads`、`mcp__jmcomic__list_local_library`、`mcp__jmcomic__get_settings`

- 在 PTC 会话里它们挂在 `tools` 上，例如 `tools.mcp__jmcomic__get_status({})`；查看方式：`Object.keys(tools).filter(k => k.startsWith("mcp__jmcomic__"))`。
- **没有这些工具**（bundle 未装好、或连接尚未建立）→ 用本 skill 的 fallback 脚本，见 §5。不要因为没看到原生工具就认为 MCP 不可用。

无论原生还是 fallback，**先调 `get_status`**：

```text
mcp__jmcomic__get_status({})
```

看 `ok:true` 与 `data` 的关键字段：

- `logged_in: true` → 远程工具可用；`false` → 请用户在 JMComic-qt 登录（远程工具会返回 `NOT_LOGGED_IN`）。
- `app_version`（应类似 `v1.3.14`）、`mcp.port`（默认 18765）、`mcp.url`。
- `download_dir_configured: true` 才可能下载；`download_dir` 是保存目录。
- `token_present` 是**登录 token 是否存在**，不是 MCP token；`get_status` 不返回任何 token。
- 返回形如 `{ok:true,data:{...}}`；原生 MCP 结果还包在 CallToolResult 里（`structuredContent` 是同一个信封，`content[0].text` 是它的 JSON 文本）。

## 3. 10 个工具（原始名；DSH 原生加前缀 `mcp__jmcomic__`）

| 工具 | 关键参数（括号为默认） | `data` 主要字段 |
|---|---|---|
| `get_status` | 无 | `logged_in, token_present, user_id, user_name, level, language, download_dir_configured, download_dir, app_version, mcp{server_name,port,url,server_version}` |
| `search` | `query` 必填非空；`page`(1)≥1；`sort`(mr) ∈ mr/mv/mp/tf；`search_type`(site) ∈ site/work/author/tag/character；`year`,`month` 可选（数字或字符串） | `total, page, count, books[{book_id,title,author,cover_url,add_time,categories}]` |
| `list_categories` | 无 | `categories[{id,name,slug,type,total,sub_categories[{id,name,slug}]}], hot_tags[], blocks[{title,content}]` |
| `search_category` | `category`("0") 分类 slug：0=最新；主分类如 doujin；子分类用 `<主slug>_<子slug>`（如 doujin_chinese）；`page`(1)；`sort`(mr) ∈ mr/mv/mv_m/mv_w/mv_t/mp/tf | 同 `search`：`total,page,count,books[]` |
| `get_book` | `book_id` 必填：数字或字符串，`12345` / `JM12345` 均可 | `book_id,title,author_list,likes,views,add_time,price,purchased,description,comment_total,is_favorite,cover_url,series_id,tags,works,actors,related[],total_chapters,single_chapter,chapters[{index,number,eps_id,name,title,sort}]` |
| `get_book_comments` | `book_id` 必填；`page`(1)；`mode`(manhua) ∈ all/manhua/chat | `book_id,page,mode,total,count,comments[{id,uid,name,level,level_name,content,likes,date,link_book_id,link_book_name,head_url,replies[]}]`（仅按书评论；`replies` 递归同结构） |
| `start_download` ⚠️唯一写 | `book_id` 必填；`chapters` 可选 `int[]` 或 null(全部)；**元素是 `get_book.chapters[].index`（0 起）**；`[]` 非法 | `book_id,title,total_chapters,chapters_requested,chapters_in_task,state:"queued",message`；只入队不等待；`chapters_in_task` 是任务全量（可能含同书此前已排队章节） |
| `get_downloads` | `book_id` 可选；`active_only`(false) bool | `total`(返回 tasks 数), `active_count`(过滤 book 后、active_only 前的活动数), `tasks[{book_id,title,author,status,status_text,convert_status,convert_status_text,progress{cur_pic,max_pic,cur_eps,eps_count},speed,save_path,convert_path,tick,chapters[{index,eps_title,pic_cnt,downloaded_pics,converted_pics,download_complete,convert_complete}]}]` |
| `list_local_library` | `keyword` 可选（标题子串，不区分大小写） | `count, books[{id,main_id,title,path,cover,is_zip,is_waifu2x,eps_id,last_index,last_eps_id,add_time,last_read_time,pic_cnt,sum_pic_cnt,chapters[{id,eps_id,title,path,pic_cnt,last_index}]}]` |
| `get_settings` | `keys` 可选 list[str]，只能取白名单 | `settings{...}, paths{save_path,config_path,state_path,data_path,cache_path,log_path}, available_keys[]` |

补充：

- `get_settings` 白名单 13 项（其它 key → `INVALID_ARGUMENT`）：`SavePath, SaveNameType, SaveNameWithJM, EpubAutoAfterDownload, DownloadAuto, MultiNum, IsSkipPic, IsReDownload, Language, ThemeIndex, ProxySelectIndex, ProxyImgSelectIndex, AutoLogin`。不含 Password/UserId/代理账号/McpToken 等敏感项。`paths` 可能是相对路径（如 `data`、`logs`），不要假设都是绝对路径。
- **`get_downloads` ≠ `list_local_library`**：前者是下载任务/队列快照（`tasks`：状态、进度、速度、章节下载/转换完成度）；后者是本地漫画库记录（`books`：书、路径、章节文件、阅读进度）。一本书可能只在其中一个里；查“下载进度”用 `get_downloads`，查“本地已有/阅读进度”用 `list_local_library`，下载前查重用两者。
- `get_book` 的 `index` 是 0 起章节 key（`number = index + 1`），`start_download.chapters` 必须用它，不要用 `number` 或 `eps_id`。`single_chapter` 是单章启发式（仅 1 章且 eps_id==book_id）。
- `search` 的 `year`/`month` 可传数字、字符串或 null；`sort` 和 `search_type` 只能取列出的枚举。
- `get_book_comments` 只按书评论，没有章节评论参数；默认 `mode=manhua`。

## 4. 返回信封、错误与应对

所有业务工具统一返回：

- 成功：`{ "ok": true, "data": ... }`
- 失败：`{ "ok": false, "error": { "code": "...", "message": "..." } }`；部分上游错误另带 `upstream_status`（整数）。

原生 MCP 的 CallToolResult 里，`structuredContent` 就是上述信封，`content[0].text` 是它的 JSON 字符串；fallback 脚本默认直接打印信封 JSON。SDK 层参数校验失败（未知工具、缺必填、类型错）可能是 `isError:true` 的文本而不是信封——按参数问题处理，不要重试。

| 错误码 | 含义 / 你该怎么办 |
|---|---|
| `NOT_LOGGED_IN` | JMComic-qt 未登录或刚启动未就绪。让用户在应用里登录；稍候重试一次，不要循环。 |
| `NOT_CONFIGURED` | 没设下载目录。让用户在应用设置里选定下载目录后再试（MCP 不能改设置）。 |
| `INVALID_ARGUMENT` | 按 `message` 修参数：`page>=1`；枚举值是否合法；`book_id` 是否为数字/JM 前缀；`chapters` 是否为 `get_book` 的可用 index 且非 `[]`；`get_settings.keys` 是否在白名单。 |
| `UPSTREAM_TIMEOUT` | 上游请求超时（约 20 秒）。稍后重试一次；反复超时说明网络/登录状态有问题，停止重试并告知用户。 |
| `UPSTREAM_ERROR` | 上游返回错误，常带 `upstream_status`。读 `message` 与 status；不要连续重试。 |
| `TIMEOUT` | 等主线程处理超时（应用可能忙）。稍后重试一次。 |
| `MCP_STOPPING` | 应用正在退出或关闭 MCP。重新打开 JMComic-qt 后再试。 |
| `INTERNAL_ERROR` | 内部错误（如 `下载视图不可用`、`读取本地漫画库失败`）。记录 message，不要死循环重试；提示用户应用状态异常。 |

Fallback 脚本自身的退出码：`0` 成功；`2` 用法/JSON 参数错；`3` 连不上或超时；`4` 无 token / HTTP 401；`5` 协议/HTTP 错误或 SDK `isError`；`6` 工具返回 `ok:false`（stdout 仍有信封 JSON 可读）。**退出码 6 不是脚本崩溃**，要根据 `error.code` 处理。

连接类问题：`401` → token 不一致（应用设置页 token 与 DSH 凭据/config 不一致），**不要打印 token**，让用户重新复制到 DSH 凭据；连接被拒绝/超时 → 应用没开、MCP 没启用、端口不对（默认 18765）。

## 5. Fallback：`scripts/jm_mcp_call.py`

两份内容相同的脚本：

- DSH 安装副本：`%USERPROFILE%\.dsh\skills\jmcomic-moonly-mcp\scripts\jm_mcp_call.py`
- 仓库副本（相对仓库根）：`integrations\dsh\jmcomic-mcp\skills\jmcomic-moonly-mcp\scripts\jm_mcp_call.py`

纯 Python 3 标准库（3.8+ 即可；仓库内可用 `.venv\Scripts\python.exe`，其它情况用 `python`）。它自己做 `initialize → notifications/initialized → tools/list 或 tools/call`，处理 SSE 与 JSON 响应、`Mcp-Session-Id`、Bearer、超时；**只连 `http://127.0.0.1:<port>/mcp`，显式绕过系统代理、不跟随重定向**；token 只从 config.ini 读，绝不打印。

```powershell
$py = ".\.venv\Scripts\python.exe"   # 或 python
$S = "$env:USERPROFILE\.dsh\skills\jmcomic-moonly-mcp\scripts\jm_mcp_call.py"

& $py $S --list                # 10 个工具：name — description
& $py $S --list --json         # 完整 tools/list（含 inputSchema）
& $py $S get_status            # 参数省略 = {}
& $py $S get_downloads '{\"active_only\":true}'
```

- 用法：`jm_mcp_call.py [--list [--json]] | <tool> [<json>] [--args-file PATH] [--timeout SEC] [-v]`。
- `<json>` 必须是 JSON 对象；省略即 `{}`。参数多或引号难转义时用 `--args-file args.json`（`-` 表示 stdin）。
- **Windows PowerShell 5.1 的坑**：传给原生程序的 JSON 内部双引号会被吃掉，必须写成 `\"`（上面示例所示）；PowerShell 7 / bash 用普通 `'{"...":...}'`。报 `Expecting property name enclosed in double quotes` 时就是这个问题。用 `--args-file` 最稳。
- 环境变量覆盖：`JMCOMIC_MCP_CONFIG`（config.ini 路径）、`JMCOMIC_MCP_PORT`、`JMCOMIC_MCP_TOKEN`、`JMCOMIC_MCP_TIMEOUT`。优先用 config 文件，不要为了省事在命令行/日志里出现 token。
- 默认读取配置顺序：`JMCOMIC_MCP_CONFIG` 指定 → `%LOCALAPPDATA%\JMComic-qt-moonly\data\config.ini`（安装版）→ 从脚本目录向上找仓库 `src\data\config.ini`（源码运行）→ 当前目录的 `src\data\config.ini`。
- 只读优先：脚本自己不会调用 `start_download`；只有你传入该工具名才会发。
- 退出码见 §4；`--list --json` 的返回是 `{"tools":[...]}`（不含信封）。
- 原生工具可用时不必用脚本；脚本用于缺工具/脱离 DSH 排查。

## 6. 典型工作流

### A. 搜索 → 详情 → 评论（只读）

1. `mcp__jmcomic__search({query:"关键词", page:1, sort:"mr", search_type:"site"})` → 从 `data.books[]` 取 `book_id/title/author`。
2. `mcp__jmcomic__get_book({book_id:"JM12345"})` → 看 `total_chapters`、`chapters[].index`、`comment_total`。
3. 需要时 `mcp__jmcomic__get_book_comments({book_id:"12345", page:1, mode:"manhua"})` → `comments[]`（含 `replies`）。
4. 分类浏览：`list_categories({})` 取 slug（“最新A漫”的 slug 为空，用 `"0"`；子分类拼成 `主slug_子slug`，如 `doujin_chinese`）→ `search_category({category:"doujin", page:1, sort:"mr"})`。

fallback 对应用法（PowerShell 5.1 引号）：

```powershell
& $py $S search '{\"query\":\"关键词\",\"page\":1,\"sort\":\"mr\",\"search_type\":\"site\"}'
& $py $S get_book '{\"book_id\":\"JM12345\"}'
& $py $S get_book_comments '{\"book_id\":\"12345\",\"page\":1,\"mode\":\"manhua\"}'
```

### B. 下载 → 轮询（⚠️ 仅用户明确要求时）

1. **确认用户明确要下载这本书/这些章节**；不确定就先用 `ask_user_question` 确认，不要默认下载。
2. 查重：`get_downloads({book_id})`（队列）与 `list_local_library({keyword:"标题"})`（本地库）。已有/已排队 → 汇报现状，**不调用** `start_download`。
3. `get_book({book_id})` 看 `chapters[]`。`chapters` 参数用 `index`（0 起），全下就省略/null（不要传 `[]`）。
4. 仅调用一次：`mcp__jmcomic__start_download({book_id:"12345", chapters:[0,1]})`（或 `{book_id:"12345"}` 全部）→ 看 `state:"queued"`、`chapters_requested`、`chapters_in_task`。
5. 轮询 `get_downloads({book_id:"12345", active_only:true})`：至少隔 2–5 秒；之后 5–10 秒一次；设总时限（例如 30–60 次或 5 分钟，除非用户要求更久）。看 `tasks[].status_text`、`progress.cur_pic/max_pic`、`speed`、`chapters[].download_complete`。
6. 当 `active_count == 0`（`active_only:true` 下 `tasks` 为空）再用 `get_downloads({book_id:"12345"})` 看完成态与 `save_path` / `convert_path`；向用户报告最终 `status_text` 与进度。
7. 不要因为“可能没开始”重复调用 `start_download`；一轮任务只调一次。

```powershell
& $py $S start_download '{\"book_id\":\"12345\",\"chapters\":[0,1]}'
& $py $S get_downloads '{\"book_id\":\"12345\",\"active_only\":true}'
& $py $S get_downloads '{\"book_id\":\"12345\"}'
```

（`start_download` 只有在第 1 步已获用户明确授权时才执行。）

### C. 检查本地库 / 设置

- 本地库：`list_local_library({keyword:"关键词"})`；`keyword` 是标题子串、不区分大小写。无 keyword 可能返回很多，先按关键词缩小。返回 `count,books[]`（`path`、`chapters[].path`、`last_index`、`last_read_time` 等阅读进度）。
- 设置：`get_settings({keys:["SavePath","Language"]})`；不带 keys 返回全部 13 项白名单。**只读**，不能通过 MCP 改任何设置。
- 下载目录/版本：`get_status` 的 `download_dir`、`app_version`。

## 7. Token 与配置位置（只读提及，绝不打开）

- 应用配置：`%LOCALAPPDATA%\JMComic-qt-moonly\data\config.ini` → `[McpSetting]`：`McpEnable`、`McpToken`，以及可选的 `McpPort`（**缺省时脚本用 18765**；当前实测 config 里没有 McpPort 键）。源码运行是 `<repo>\src\data\config.ini`。
- DSH 凭据：`~/.dsh/.credentials.yaml` → `refs.JMCOMIC_MCP_TOKEN`。bundle 的 `cordis.patch.yml` 用 ${credential:JMCOMIC_MCP_TOKEN} + `expandTemplates:true` 引用；不要把 token 写进 `cordis.patch.yml`、repo、README、skill、聊天或日志。
- 不要用 `Get-Content`/`cat`/`grep`/`read` 打开 config.ini 全文或 `.credentials.yaml` 去“看看 token 是什么”。fallback 脚本自己读；需要覆盖时用环境变量或 `--args-file`，不要把 token 放在命令行里（会进日志/历史）。
- 若怀疑 token 泄露：停止输出，提醒用户轮换/重配，不要把值贴出来。
- `get_status`/`get_settings` 不会返回 token；`get_settings` 只给白名单与路径。

## 8. 安装 / 生效 / 排查

- **skill 安装**：repo 可分发副本在 `integrations/dsh/jmcomic-mcp/skills/jmcomic-moonly-mcp/`（`SKILL.md` + `scripts/jm_mcp_call.py`）。DSH 实际目录是 `%USERPROFILE%\.dsh\skills\jmcomic-moonly-mcp/`。可以 `create_skill` 生成 `SKILL.md` 后手动复制 `scripts/`；或直接整目录复制。DSH 的 `create_skill` 只写 `SKILL.md`，不会带脚本。
- **skill 生效**：DSH 从 `%USERPROFILE%\.dsh\skills\<name>/SKILL.md` 发现 skill。本次用 `create_skill` 创建后，**同一会话的可用技能清单立刻出现**，`tools.skill`（provider=filesystem）可加载；其它会话若没看到，新开会话或等目录重扫。目录名必须等于 `name`（`jmcomic-moonly-mcp`），文件名必须正好 `SKILL.md`，frontmatter 用 `---` 包住。没有出现在清单时也可以直接按本文件操作，并直接调用脚本路径。
- **原生 MCP 工具立刻可用性**：bundle 已安装且 `mcp-jmcomic` 活跃时，本次验证会话的 10 个 `mcp__jmcomic__*` 原生工具可直接调用（PTC 中为 `tools.mcp__jmcomic__*`），无需新会话。若工具清单没有：查 `plugin_manager list_bundles`（`@local/jmcomic-mcp` installed+enabled）与 `plugin_manager list_plugins`（`include:mcp-jmcomic` fiberPhase active）；确认 JMComic-qt 在运行且 MCP 已启用；缺凭据就补 `refs.JMCOMIC_MCP_TOKEN`。刚改 bundle/凭据时可能需要重载或新会话（未在本轮实测，先查状态再定）。
- 排查顺序：`get_status`（脚本或原生）→ 退出码 3 看应用/端口 → 退出码 4 看 token 一致性 → 信封 `NOT_LOGGED_IN` 看登录 → `INTERNAL_ERROR` 看应用 GUI 状态。
