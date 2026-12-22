# R4 MCP 服务实现规格（2026-12-22，用户已确认开工）

> 本文件是实现期契约，派生自 task-12（API 调研）、task-13（宿主接入调研）、task-14（mcp SDK/DSH 调研）。
> 用户已确认：1A 内嵌 GUI 进程 + 本机 Streamable HTTP，先接 DSH；2A 核心全链路；3A 评论只读；
> 4A 复用 GUI 当前登录；6A 允许新增官方 `mcp==2.4.0`（已装入 .venv 并写入 requirements）；
> 第 5 题按推荐 5A：默认关闭、设置页手动启用、仅 127.0.0.1、随机 token（Authorization: Bearer）。
> 定位：in-process、只读查询为主 + 仅一个写工具（发起下载）；不做删除/暂停/发评论/改设置/超分/NAS/弹窗。

> 实现/验证状态（2026-12-22）：已实现（R4 145 离线用例 / 全套 261 OK）；最终实现偏差、验证结果与 DSH 接入状态见 `docs/moonly/DEVELOPMENT.md` §4.4（本文件保留为原始实现契约）。

## 1. 模块与公共契约

### 1.1 新增 `src/server/mcp/`（核心实现，纯新增）
- `__init__.py`：只写 docstring，import 时不启动任何线程/服务、不写盘。
- `bridge.py`：`McpBridge(QObject)`、`McpError`/`McpClosedError`/`McpTimeoutError`（也可放 errors.py 但保持小文件）。
  - `McpBridge` 必须在 Qt 主线程构造；主线程 `__init__`：`_owner_tid=threading.get_ident()`，`_pending=set()`，`_closed=False`，`dispatch=Signal(object)` 连到主线程槽。
  - `Call(fn, *args, timeout=15.0)`：同线程直接执行；其他线程用 `future=concurrent.futures.Future()`，经 Signal 投到主线程执行 `fn(*args)`，主线程槽必须捕获 BaseException → `future.set_exception`，结果 → `set_result`；`future.result(timeout)` 超时抛 `McpTimeoutError`；`InvalidStateError`（超时后完成）吞掉；超时后 pending 移除。
  - `Close()`：幂等；置 `_closed`，把 pending future 全部 `set_exception(McpClosedError(...))`（主线程退出时不再泵事件也必须立即生效）；之后 `Call` 直接抛 `McpClosedError`。
  - 约束：worker 线程绝不直接构造 QObject/QTimer/任何 Qt 单例（QtOwner/TaskHttp/BookMgr/Server/Task* 等）；所有 Qt 访问经 `Call`。主线程槽不能同步等 worker。
- `server.py`：MCP Streamable HTTP 服务（官方 SDK）与鉴权。
  - `from mcp.server import MCPServer`（**2.4.0 没有 FastMCP，不要 import fastmcp**）；`MCPServer("jmcomic", instructions=..., version="1.0.0", log_level=None)`（必须 `log_level=None`，否则改根 logger；不要默认 INFO）。
  - 每次 `start()` 新建 app：`server.streamable_http_app(streamable_http_path="/mcp", stateless_http=True, host="127.0.0.1")`；随后 `app.add_middleware(BearerAuthMiddleware, token=token)`。每次 `start` 都必须调用新的 `streamable_http_app()`（session manager 只能 run 一次）。
  - Bearer 中间件：纯 ASGI；仅 HTTP scope 校验 `authorization` 精确等于 `"Bearer "+token`（hmac.compare_digest），失败 401 + `WWW-Authenticate: Bearer realm="jmcomic-mcp"` + JSON；非 HTTP scope（lifespan）放行。**不要**用 BaseHTTPMiddleware（SSE）。
  - uvicorn 在后台线程（name=`jm-mcp-http`，daemon=True，独立 asyncio loop）`asyncio.run(http.serve())`；`uvicorn.Config(app, host="127.0.0.1", port=port, loop="asyncio", log_level="warning", log_config=None, access_log=False, timeout_graceful_shutdown=5)`；等待 `http.started`（上限 15s；线程早死则抛错并带原因）。
  - `stop()`：`should_exit=True` + join（<=3s），超时 `force_exit=True` + join；幂等；释放对象；可重复 start/stop。`port=0` 时自动选空闲端口并暴露实际 `port` 与 `url`（供测试）。
  - 绑定只允许 `127.0.0.1`（host 参数不开放给用户）；SDK 在 host=127.0.0.1 时自带 Host/Origin DNS-rebinding 保护。
  - 服务开始绑定前可做一次 bind 探测给出清晰“端口已被占用”错误（注意 Windows SO_REUSEADDR 坑；测试需要真实端口冲突用例）。
- `tools.py`：10 个工具的实现与注册，输入基本校验、信封、错误映射（§3）。
  - 建议用一个带 `bridge` 的 context/service（如 `McpToolContext(bridge)`）构造函数闭包后 `mcp.tool(name=..., description=...)` 注册；工具函数名/`name` 必须是 §3 表中名字。
  - 所有工具返回 `dict[str, Any]`（`-> dict[str, Any]` 注解），统一信封：成功 `{"ok": True, "data": ...}`，失败 `{"ok": False, "error": {"code": ..., "message": ...}}`。**不要让工具抛异常到 SDK**（预校验/业务异常转 error envelope；只有意外 bug 可抛）。
- `host.py`：`McpHost`（主线程生命周期/设置适配），契约见 §2。

### 1.2 已由 lead 落盘的设置（`src/config/setting.py`）
```python
McpEnable = SettingValue("McpSetting", 0, False)                          # 默认关
McpPort = SettingValue("McpSetting", 18765, False, minV=1024, maxV=65535)
McpToken = SettingValue("McpSetting", "", False)                         # 首次启用生成
```
MCP 配置 tag 固定 `McpSetting`；全部 isNeedReset=False（即时生效）。token 首次启用时由 McpHost 用 `secrets.token_urlsafe(32)` 生成并 `Setting.McpToken.SetValue(token)`；已存在不重写。token 永不写日志、不进工具返回、不进 get_settings。

### 1.3 `McpHost` 公共契约（ui 实现与核心共享；ui 只依赖这些）
```python
from server.mcp.host import McpHost
host = McpHost(owner)            # owner=MainView；仅主线程；不启线程/不写盘
host.AutoStart()                 # MainView.Init() 末尾调用；若 Setting.McpEnable=1 则启动（先 EnsureToken）
host.ApplySetting()              # 设置页 after_save 回调；主线程；200ms 单次 QTimer 防抖；内部 try/except，永不向外抛
host.Stop()                      # MainView.Close() 首行；幂等；关 bridge + 停 HTTP；永不向外抛
host.GetStatusText() -> str      # 主线程；'未启用' / '运行中：http://127.0.0.1:<port>/mcp' / '启动失败：<原因>'
```
宿主行为约定：
- `McpHost` 内部持 `McpBridge`（构造在主线程）、`EmbeddedMcpServer`（或等价）。HTTP 工具层通过 bridge 回主线程。
- 启动：先读 `Setting.McpEnable/McpPort`；enable=1 → 确保 token；在 127.0.0.1:<McpPort> 启动。失败（端口占用/无权限/token 写盘失败/线程失败）只记录+状态文本，绝不抛到 Init/设置回调。
- 停止：`ApplySetting` 里禁用或口改端口只关 HTTP server（bridge 保持可用）；`Stop()`（退出）先 `bridge.Close()` 让挂起调用立即失败，再关 HTTP。建议 Stop 先于 `Server().Stop()`（MainView.Close 首行调用）。
- `AutoStart()` 内先 `TaskHttp()` 预热（主线程）亦可，但**不要**依赖 `Server()` 必须已初始化之外的东西（MainView.Init 末尾时 Server 已 Init）。
- `ApplySetting()` 防抖到期后比较 (enabled, port) 与当前运行状态：相同不重启；启用→start；禁用→stop；端口变→stop 再 start；start 失败保留用户 Setting.McpEnable=1 并显示失败。
- 状态/token 变更后：若 owner.settingView 存在且有 `UpdateMcpStatus` 方法，主线程调用它刷新 UI。
- 测试友好：可注入/传入端口？至少构造 `EmbeddedMcpServer(..., port=0)` 的单测；host 可用 monkeypatch Setting.McpPort 到临时空闲端口。不要在测试中用 18765 固定端口。

## 2. SettingView 修改（ui 实现）
- `__init__`：在 `self.InitEpubAutoAfterDownloadOption()` 之后、`self._CreateSettingBindings()` 之前调用 `self.InitMcpSection()`；并在之前设 `self.mcpSettingChanged = None`、`self.mcpStatusProvider = None`（或类属性）。
- 新增 `InitMcpSection()`：
  - 创建 `self.mcpFrame = QFrame(self.scrollAreaWidgetContents)`，objectName `mcpFrame`，`setFrameShape(StyledPanel)`、`setFrameShadow(Raised)`（同 infoRetryFrame）；用 QVBoxLayout/QHBoxLayout 组织。**只 `self.verticalLayout_4.addWidget(self.mcpFrame)`，不进 frame_15/verticalLayout_19，不 insert 前部。** 因 InitBackupSection 在 __init__ 末尾才加，mcpFrame 自然在 infoRetryFrame 后、backupFrame 前。
  - 控件/属性（测试会按名字找）：`mcpLabel`（QLabel，建议“MCP 服务（本机）”）、`mcpEnableBox`（QCheckBox，文案包含“启用 MCP 服务”和“127.0.0.1/本机”提示）、`mcpPortSpin`（WheelSpinBox，range 1024..65535，setMinimumWidth(100)）、`mcpStatusLabel`（QLabel，wordWrap）、`mcpTokenEdit`（QLineEdit，readOnly，setEchoMode(Password)，placeholder “启用后自动生成”）、`mcpTokenShowBox`（QCheckBox“显示 token”或“显示口令”，默认 unchecked）、`mcpTokenCopyButton`（QPushButton“复制 token”或“复制口令”）、`mcpHintLabel`（QLabel 说明仅本机/token 安全/DSH 配置用）。
  - 初始化：`mcpEnableBox.setChecked(bool(Setting.McpEnable.value))`、`mcpPortSpin.setValue(int(Setting.McpPort.value))`、`mcpTokenEdit.setText(Setting.McpToken.value or "")`；或者交给 InitSetting 填（回填时被 _BlockSettingSignals 屏蔽）。`mcpTokenShowBox.toggled.connect(...)` 切换 Normal/Password；`mcpTokenCopyButton.clicked.connect(...)`：为空时 `QtOwner().ShowMsgOne(...)` 提示先启用，非空用 `QtOwner().CopyText(self.mcpTokenEdit.text())`（测试可 mock）；`mcpTokenCopyButton` 可按 token 是否为空 setEnabled。
  - 不要改 .ui、不改现有 R1–R3 控件/断言；静态中文硬编码可（同 R1–R3 先例）。
- `_CreateSettingBindings()` 追加两条（只这两条）：
  - `BindCheck(Setting.McpEnable, self.mcpEnableBox, after_save=self._NotifyMcpSettingChanged)`
  - `BindSpin(Setting.McpPort, self.mcpPortSpin, after_save=self._NotifyMcpSettingChanged)`
  - token 不绑定；不要增加 QLineEdit 可编辑的绑定。
- 新增 `_NotifyMcpSettingChanged(self)`：取 `getattr(self, 'mcpSettingChanged', None)`，存在则 try 调用（异常 Log.Error，不外抛）；**不可直接访问 QtOwner().owner**（独立 SettingView 测试无 MainView）。
- 新增 `UpdateMcpStatus(self)`：status provider `getattr(self, 'mcpStatusProvider', None)`；有则 try 取文本，否则“未启用”；设置 `mcpStatusLabel.setText(text)`；`mcpTokenEdit.setText(Setting.McpToken.value or "")`；按 token 空/非空设置复制按钮 enabled（不触发设置写入/信号）。
- `InitSetting()` 末尾（`CheckMsgLabel(notify=False)` 后）调用 `self.UpdateMcpStatus()`；这样 LoadSetting/retranslateUi/SwitchCurrent 都会刷新。首次构造时 provider 可能为 None → 显示“未启用”。

## 3. MainView 修改（ui 实现）
- `__init__` 末尾（`self.myTrayIcon.show()` 之后）：
```python
self.mcpHost = None
try:
    from server.mcp.host import McpHost
    self.mcpHost = McpHost(self)
    self.settingView.mcpStatusProvider = self.mcpHost.GetStatusText
    self.settingView.mcpSettingChanged = self.mcpHost.ApplySetting
except Exception as es:
    Log.Error(es)   # 缺依赖/异常不应崩应用；设置页显示未启用
```
- `Init()` 末尾（`TaskCache().Init()` 之后）：`mcpHost = getattr(self, 'mcpHost', None); if mcpHost is not None: mcpHost.AutoStart()`（host 自身吞异常；仍可 try/except Log.Error）。
- `Close()` 最前面（`self.loadingDialog.close()` 之前）：`mcpHost = getattr(self, 'mcpHost', None); if mcpHost is not None: mcpHost.Stop()`（try/except Log.Error）。**必须早于 Server().Stop()**。
- 不改 `src/start.py`；不改 `ShowCloseType` 托盘隐藏逻辑（隐藏时 MCP 继续）。

## 4. 工具规格（10 个；raw 名不带前缀，DSH 侧为 `mcp__jmcomic__<name>`）
通用：
- 远程工具（search/search_category/list_categories/get_book/get_book_comments/start_download）必须检查已登录：主线程 `u=QtOwner().user; bool(u.isLogin and u.token)`（可在主线程桥内检查，不足时抛 McpToolError("NOT_LOGGED_IN", "请先在 JMComic-qt 登录；若刚启动请稍候…")）。未登录不得发请求。
- 非远程：get_status/get_downloads/list_local_library/get_settings 不需要登录。
- `book_id` 接受 int 或 str；去空格；允许 `JM123`/`jm123` 前缀 → 取数字部分；必须为纯数字非空（否则 `INVALID_ARGUMENT`）。返回统一字符串。
- 上游 raw 是 handler 返回的 dict（经 TaskHttp 回调 pickle 解出），成功 `raw['st']==1001`。st!=1001 → error `UPSTREAM_ERROR`，message 取 `errorMsg or message or Str.GetStr(st)`；附 `upstream_status: st`。不得 KeyError。
- TaskHttp 超时 → `UPSTREAM_TIMEOUT`；bridge 超时 → `TIMEOUT`；McpClosedError → `MCP_STOPPING`；未预期异常→ `INTERNAL_ERROR`（Log，不外抛）。

| # | name | 入参（类型/默认） | 返回 data 形状（要点） |
|---|---|---|---|
| 1 | `get_status` | 无 | `{logged_in:bool, token_present:bool, user_id, user_name, level, language:'CN'|'TW', download_dir_configured:bool, download_dir:str, app_version:str, mcp:{server_name:'jmcomic', port:int, url:'http://127.0.0.1:<port>/mcp', server_version:'1.0.0'}}`；**不得含 token** |
| 2 | `search` | `query:str`(必填), `page:int=1`, `sort:str='mr'`, `search_type:str='site'`, `year:str|int|None=None`, `month:str|int|None=None` | `total,page,count,books:[{book_id,title,author,cover_url,add_time,categories}]`（author 字符串化；categories list[str]） |
| 3 | `list_categories` | 无 | `categories:[{id,name,slug,type,total,sub_categories:[{id,name,slug}]}], hot_tags:[str], blocks:...`（blocks 若难序列化可转 list/dict；至少 categories+hot_tags） |
| 4 | `search_category` | `category:str='0'`, `page:int=1`, `sort:str='mr'` | 同 search：`total,page,count,books` |
| 5 | `get_book` | `book_id:str|int` | `book_id,title,author_list:[str],likes,views,add_time,price,purchased,description,comment_total,is_favorite,cover_url,series_id,tags:[str],works,actors,related:[{book_id,title,author,cover_url}], total_chapters:int, single_chapter:bool, chapters:[{index:int, number:int, eps_id:str, name:str, title:str, sort:int}]`；index 0-based（epsInfo key），number=index+1 |
| 6 | `get_book_comments` | `book_id:str|int`, `page:int=1`, `mode:str='manhua'`（all/manhua/chat） | `book_id,page,mode,total,count,comments:[{id,uid,name,level,level_name,content,likes,date,link_book_id,link_book_name,head_url,replies:[同结构]}]`；**只有按书评论，无按话** |
| 7 | `start_download` | `book_id:str|int`, `chapters:list[int]|None=None` | 先取 GetBookInfoReq2 确保 BookMgr 有章；`chapters=None` → 全部 keys；否则校验每个是 int 且在 epsInfo keys（0-based），去重保序；空列表/越界/未知 → INVALID_ARGUMENT（列出可选范围/可用 key）；再主线程 `QtOwner().downloadView.AddDownload(bookId, ids, isWaifu2x=False)`，必须返回 True；校验 `Setting.SavePath.value` 非空（否则 `NOT_CONFIGURED`/`INVALID_ARGUMENT` 提示先设置下载目录）。返回 `{book_id,title,total_chapters,chapters_requested:[...],chapters_in_task:[...],state:'queued',message:'已加入下载队列，最多约1秒后开始；用 get_downloads 看进度'}`。不要等下载完成；不要调用/触发超分导出参数额外改变默认设置 |
| 8 | `get_downloads` | `book_id:str|int|None=None`, `active_only:bool=False` | `{total,active_count,tasks:[{book_id,title,author,status:int,status_text:str,convert_status:int,convert_status_text:str,progress:{cur_pic,max_pic,cur_eps,eps_count},speed,save_path,convert_path,tick,chapters:[{index:int,eps_title:str,pic_cnt:int,downloaded_pics:int,converted_pics:int,download_complete:bool,convert_complete:bool}]}]}`；来自主线程 `downloadView.downloadDict` 快照；active = 在 downloadList/downloadingList/convertList/convertingList 中的对象；找不到 book 过滤 → 空列表 |
| 9 | `list_local_library` | `keyword:str|None=None` | `{count,books:[{id,main_id,title,path,cover,is_zip:bool,is_waifu2x:bool,eps_id,last_index,last_eps_id,add_time,last_read_time,pic_cnt,sum_pic_cnt,chapters:[{id,eps_id,title,path,pic_cnt,last_index}]}]}`；主线程读 `LocalReadDb`（或 `localReadView.db`）LoadLocalBook；keyword title 不区分大小写子串过滤；无库→count 0 |
| 10 | `get_settings` | `keys:list[str]|None=None` | `{settings:{name:value},paths:{save_path,config_path,state_path,data_path,cache_path,log_path},available_keys:[...]}`；白名单：SavePath,SaveNameType,SaveNameWithJM,EpubAutoAfterDownload,DownloadAuto,MultiNum,IsSkipPic,IsReDownload,Language,ThemeIndex,ProxySelectIndex,ProxyImgSelectIndex,AutoLogin；未知 key→INVALID_ARGUMENT；**绝不含 Password/UserId/McpToken/代理账号/HttpProxy/Sock5Proxy** |

参数校验细节：
- search: query.strip() 非空；page>=1；sort∈{mr,mv,mp,tf}；search_type∈{site,work,author,tag,character}；year/month 允许 None、空串、数字字符串（int 先 str）；否则 INVALID_ARGUMENT。请求 `req.GetSearchReq2(query, sort=sort, page=page, search_type=search_type, y=year, m=month)`。
- search_category: page>=1；sort∈{mr,mv,mv_m,mv_w,mv_t,mp,tf}；category 非空字符串（slug）；请求 `GetSearchCategoryReq2(category, page=page, sort=sort)`。
- get_book_comments: page>=1；mode∈{all,manhua,chat}；请求 `GetCommentReq2(bookId=str(book_id), page=str(page), readMode=mode)`（注意 page 默认是字符串，传 str 保稳）。
- get_book/get_book_comments：按常见字段给默认值（例如 likes=0/None? 用 getattr 安全转换），字段缺失不能崩；在 spec 未定义的附加字段可额外加但保持上述键与类型。
- 所有工具的中文说明（docstring/description）简明写清入参/返回；DSH 截断 160 字符，开头就说做什么。

### 4.1 请求复用 helper（核心实现关键）
- 工具 handler 默认用 **sync def**（mcp 2.4.0 会把同步工具丢 AnyIO worker 线程，不会阻塞 server loop；40 线程池够用）。在 worker 里调用 bridge/等待网络是允许的。**不要在 async def 里直接 blocking 调用。**
- 网络请求流程（不要在主线程里等网络响应）：
  1. worker 创建 `concurrent.futures.Future`（结果 raw）与唯一 `cleanFlag="mcp:"+uuid4().hex`。
  2. `bridge.Call(_register, timeout=10.0)` 在主线程执行：检查登录态 → 构造 `req = XxxReq2(...)`（主线程）→ `TaskHttp().AddHttpTask(req, callBack=on_raw, cleanFlag=cleanFlag)`；`on_raw(data)` 在主线程被调用 → 若 fut 未完成 `fut.set_result(data)`。`_register` 立刻返回，不等网络。
  3. worker `fut.result(timeout=20.0)`（同步工具在 AnyIO worker 线程，阻塞可接受）；超时 → 尝试 `bridge.Call(lambda: TaskHttp().Cancel(cleanFlag), timeout=3)` → 抛 McpToolError('UPSTREAM_TIMEOUT', ...). 迟到回调检查 fut.done() 后忽略（`InvalidStateError` 吞掉）。
  4. 收到 raw 后校验 `st==1001` 再序列化。
- `TaskHttp()` 必须在主线程构造：`_register` 就在主线程；最好在 McpHost 启动前主线程预热一次 `TaskHttp()`。绝不可在 worker 首次调用 `TaskHttp().AddHttpTask`。
- 不要用 `Server().Send(isASync=False)`（返回 BaseRes 无解析结果、无超时）。不要自建 `taskBack` 连接。
- 禁止绕过 handler；不要直接调用 curl_cffi；不要从 worker 读/写 QtOwner/Setting/BookMgr/DownloadView；读取也经 `bridge.Call(lambda: ...)`。
- 挂起清理：`bridge.Close()` 后 worker 的 `bridge.Call` 立即 McpClosedError；在途 `fut.result(timeout)` 最多等 20s（HTTP 服务 stop 时 uvicorn 等其完成最多 5s grace）。工具层捕获 McpClosedError → MCP_STOPPING 信封。若要在 Stop 时更快唤醒网络等待，可在 bridge 加关闭事件；可选。

## 5. 测试与验收
现有 116 用例不得修改；新增 `tests/test_mcp_*.py`（unittest、offscreen 头部照旧）：
- bridge：worker→主线程执行并返回；异常透传；超时；Close 立即失败 pending；关闭后拒绝；同线程直连；超时后主线程晚执行不崩。
- server/协议（真实起服务，port=0/临时端口）：`MCPServer`/Streamable HTTP `initialize` + `tools/list` + 一个假工具 `tools/call`；无 token/错 token → 401；正确 token 通过；Host/Origin 拒绝（若可测）；start/stop/restart 多轮；端口占用报错；至少一个真实 `tools/call` 通过 DSH 同款 TS client 或官方 client（可参照 temp 调研 demo）。
- tools：用 fake bridge/直接调用 handler 覆盖每个工具：登录检查、参数校验（book_id/year/month/sort/chapters/mode/keys）、成功/上游 st 错/超时/缺字段序列化；`start_download` 的章节校验与 AddDownload 参数（用 fake DownloadView 或 monkeypatch 主线程函数；不联网）；get_settings 白名单（无 Password/McpToken）；get_downloads 快照字段；本地库空/有数据。
- settings UI（SettingView 独立构造、TempConfigCase）：三个 Setting 默认/夹取/持久化/缺 key；mcpFrame 在 verticalLayout_4，位于 infoRetryFrame 之后、backupFrame 之前；**verticalLayout_19.count()==6 保持不变**；控件存在/类型/只读/Password/显示切换；绑定点击后写 config.ini 且触发注入的 `mcpSettingChanged`；无注入回调不崩；UpdateMcpStatus 展示 provider 文本与 token 回填；复制按钮（mock QtOwner.CopyText）；`InitSetting` 后 token 回填。
- host（可选独立测试）：AutoStart/ApplySetting/Stop，端口占用失败、token 生成持久化、启用/禁用/重启；用随机端口避免冲突；tearDown 必须 Stop 并恢复设置。
- 全套测试：`$env:QT_QPA_PLATFORM='offscreen'; .\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests` 退出 0；compileall；git diff --check；无残留后台线程/端口。

## 6. 非目标 / 不修改
- 不改 `src/start.py`、`.ui`、`src/interface/*`、`settings_binding.py`、旧 DB schema、下载/EPUB/R1-R3 逻辑；不改现有测试断言。
- 不实现删除/暂停/恢复/超分/发评论/收藏/签到/改设置/NAS/本地导入/打开页面；不主动触发任何弹窗或模态窗口。
- 不改 `requirements_win7.txt`（Python/依赖老，不支持 mcp 2.4.0；文档注明 Win7 老环境不含 MCP）。
- 安全：只绑 127.0.0.1；固定 Bearer 鉴权；日志不得输出 token/Authorization；`get_settings` 绝不返回 Password/UserId/McpToken/代理信息；`get_status` 只给 token_present。

## 7. 调研要点（实现参考）
- SDK demo 证据：`%TEMP%\r4-mcp-sdk-scout\demo_server.py`（不在仓库内）；报告 `%TEMP%\r4-mcp-sdk-scout\REPORT.md`。
- mcp 2.4.0 已装进 .venv；`SMCP` 只有 `MCPServer` 没有 `FastMCP`；`MCPServer.tool(name=..., ...)` 返回装饰器；`streamable_http_app(streamable_http_path=..., stateless_http=..., host=...)`。
- `TaskHttp.AddHttpTask(req, callBack=None, backParam=None, cleanFlag=None)`：不传 backParam 时回调 `callBack(data)`；`backParam=None` 才单参；回调在主线程；`TaskHttp().Cancel(cleanFlag)` 可清；`requestGeneration` 变化（登出）会静默丢回调 → 超时错误。
- `DownloadView.AddDownload(bookId, downloadIds, isWaifu2x=False)`：`downloadIds` 是 `epsInfo` 0-based key（不是远程 epsId）；返回 True/None；会改 QTableWidget/DB，必须主线程；不校验不存在的 book/eps → MCP 必须先验证；`downloadView.downloadDict` 是 dict[bookId→DownloadItem]。
- `DownloadItem`: status int/`status_text`；`convertStatus`/`convertMsg`；`epsIds`；`curDownloadEpsId`；`curDownloadPic`/`maxDownloadPic`；`curDownloadEps`/`epsCount`；`curConvertCnt`/`convertCnt`；`curConvertEps`/`convertEpsCount`；`speed`/`speedStr`；`savePath`/`convertPath`；`epsInfo` dict[int→DownloadEpsItem]（`epsId` 字段其实是索引，`epsTitle`,`picCnt`,`curPreDownloadIndex`,`curPreConvertId`,`isDownloadComplete()`,`isConvertComplete()`）。具体以源码为准，用 getattr 防缺。
- `LocalReadDb().LoadLocalBook()` 可在主线程调用（sqlite3，check_same_thread=False），或调用 GUI 的 `localReadView.db`；`LocalReadView` 在 MainView。
- `QtOwner().user.isLogin`/`.token`/`.uid`/`.userName`/`.level`；`config.LoginUserName` 另存；判断 `isLogin and token`。
- UI 已有 depend：`WheelSpinBox`；`QtOwner().CopyText`；`SettingView._BlockSettingSignals` 会阻塞 QLineEdit 信号。
