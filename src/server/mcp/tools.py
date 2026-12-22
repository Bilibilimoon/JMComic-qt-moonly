# -*- coding: utf-8 -*-
"""MCP 工具层：10 个工具、参数校验、统一信封与错误映射（R4 规格 §3/§4）。

所有工具都返回 ``dict[str, Any]``：成功 ``{"ok": True, "data": ...}``，失败
``{"ok": False, "error": {"code": ..., "message": ...}}``（上游错误另带 upstream_status）。
工具本身不抛异常到 SDK；所有 Qt / Setting / 请求类访问都在主线程（经 McpBridge.Call）。
"""
from __future__ import annotations

import concurrent.futures
import json
import re
import time
import uuid
from typing import Any, Callable, Optional

from mcp.server import MCPServer

from server.mcp.bridge import McpClosedError, McpError, McpTimeoutError
from tools.log import Log

SERVER_NAME = "jmcomic"
SERVER_VERSION = "1.0.0"
ST_OK = 1001

DEFAULT_BRIDGE_TIMEOUT = 10.0
DEFAULT_REGISTER_TIMEOUT = 10.0
DEFAULT_UPSTREAM_TIMEOUT = 20.0
DEFAULT_CANCEL_TIMEOUT = 3.0

INSTRUCTIONS = (
    "JMComic-qt 的本机只读查询 MCP 服务：搜索漫画、查看分类/书籍详情/评论、"
    "查看本地库/下载任务/设置；唯一写操作是 start_download（发起下载）。"
    "所有工具都返回统一信封 {ok: true, data} 或 {ok: false, error: {code, message}}。"
)

SEARCH_SORTS = ("mr", "mv", "mp", "tf")
CATEGORY_SORTS = ("mr", "mv", "mv_m", "mv_w", "mv_t", "mp", "tf")
SEARCH_TYPES = ("site", "work", "author", "tag", "character")
COMMENT_MODES = ("all", "manhua", "chat")

# get_settings 白名单：绝不含 Password / UserId / McpToken / HttpProxy / Sock5Proxy 等敏感项
SETTINGS_WHITELIST = (
    "SavePath", "SaveNameType", "SaveNameWithJM", "EpubAutoAfterDownload",
    "DownloadAuto", "MultiNum", "IsSkipPic", "IsReDownload", "Language",
    "ThemeIndex", "ProxySelectIndex", "ProxyImgSelectIndex", "AutoLogin",
)

DESCRIPTIONS = {
    "get_status": "查看 MCP 服务与登录状态：是否已登录、用户信息、下载目录、应用版本、MCP 监听端口/地址；不返回 token。",
    "search": "搜索漫画：query 关键词，page>=1，sort 取 mr/mv/mp/tf，search_type 取 site/work/author/tag/character，可选 year/month；返回总数与书籍列表。",
    "list_categories": "列出漫画分类（含子分类与总数）、热门标签与分类区块；无入参。",
    "search_category": "按分类 slug 浏览漫画：category 如 0/doujin，page>=1，sort 取 mr/mv/mv_m/mv_w/mv_t/mp/tf；返回总数与书籍列表。",
    "get_book": "查看漫画详情：book_id 支持数字或 JM 前缀；返回作者、标签、相关推荐与章节列表（index 为 0 起的章节 key）。",
    "get_book_comments": "查看某本漫画的评论：book_id，page>=1，mode 取 all/manhua/chat；返回评论与回复（仅按书评论）。",
    "start_download": "发起下载（唯一写工具）：book_id + chapters（0 起章节 key 列表；不传=全部）；校验后加入下载队列，不等待完成。",
    "get_downloads": "查看下载任务快照：可选 book_id 过滤、active_only 仅活动任务；含状态、进度、速度与各章节完成情况。",
    "list_local_library": "查看本地漫画库：可选 keyword 按标题不区分大小写过滤；返回书籍、章节与阅读进度信息。",
    "get_settings": "读取白名单内的应用设置（不含密码/token/代理账号）与各数据目录路径；可选 keys 指定设置名列表。",
}


class McpToolError(Exception):
    """业务错误：携带稳定错误码与中文消息，由工具层转成 error 信封（不抛给 SDK）。"""

    def __init__(self, code: str, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.code = str(code)
        self.message = str(message)
        self.extra = dict(extra)

    def ToError(self) -> dict[str, Any]:
        err: dict[str, Any] = {"code": self.code, "message": self.message}
        err.update(self.extra)
        return err


def _Invalid(message: str) -> McpToolError:
    return McpToolError("INVALID_ARGUMENT", message)


class McpRuntime:
    """运行时依赖访问器：QtOwner / Setting / TaskHttp / 请求类均按需导入。

    所有方法都必须在 Qt 主线程调用；测试可整体替换 ``tools.runtime`` 为假对象。
    """

    def QtOwner(self):
        from qt_owner import QtOwner
        return QtOwner()

    def Setting(self):
        from config.setting import Setting
        return Setting

    def TaskHttp(self):
        from task.task_http import TaskHttp
        return TaskHttp()

    def Req(self):
        from server import req
        return req

    def BookMgr(self):
        from tools.book import BookMgr
        return BookMgr()

    def Str(self):
        from tools.str import Str
        return Str


runtime = McpRuntime()


class McpToolContext:
    """工具层依赖：跨线程桥 + 动态 MCP 服务信息 + 若干超时（秒，测试可调小）。"""

    def __init__(self, bridge: Any, server_info: Optional[Callable[[], dict]] = None,
                 bridge_timeout: float = DEFAULT_BRIDGE_TIMEOUT,
                 register_timeout: float = DEFAULT_REGISTER_TIMEOUT,
                 upstream_timeout: float = DEFAULT_UPSTREAM_TIMEOUT,
                 cancel_timeout: float = DEFAULT_CANCEL_TIMEOUT) -> None:
        self.bridge = bridge
        self.server_info = server_info
        self.bridge_timeout = float(bridge_timeout)
        self.register_timeout = float(register_timeout)
        self.upstream_timeout = float(upstream_timeout)
        self.cancel_timeout = float(cancel_timeout)

    def GetServerInfo(self) -> dict[str, Any]:
        """当前 MCP 服务信息（在主线程内调用；server_info 可返回 None 表示用默认值）。"""
        info: Any = None
        if callable(self.server_info):
            try:
                info = self.server_info()
            except Exception:
                info = None
        data: dict[str, Any] = {
            "server_name": SERVER_NAME,
            "port": 0,
            "url": "",
            "server_version": SERVER_VERSION,
        }
        if isinstance(info, dict):
            for key in list(data.keys()):
                if key in info and info[key] is not None:
                    data[key] = info[key]
        return data


# ---------------------------------------------------------------------------
# 参数校验 / 数据转换小工具
# ---------------------------------------------------------------------------

_BOOK_ID_PATTERN = re.compile(r"^(?:jm)?(\d+)$", re.IGNORECASE)


def normalize_book_id(value: Any) -> str:
    """book_id 去空格、允许 JM/jm 前缀，只保留数字部分；非法抛 INVALID_ARGUMENT。"""
    if isinstance(value, bool):
        raise _Invalid("book_id 必须是数字或 JM 前缀的数字，如 12345 或 JM12345")
    if isinstance(value, int):
        text = str(value)
    elif isinstance(value, str):
        text = value.strip()
    else:
        raise _Invalid("book_id 必须是数字或 JM 前缀的数字，如 12345 或 JM12345")
    match = _BOOK_ID_PATTERN.match(text)
    if not match:
        raise _Invalid("book_id 必须是数字或 JM 前缀的数字，如 12345 或 JM12345")
    return match.group(1)


def _ParseInt(value: Any, name: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool):
        raise _Invalid("{} 必须是整数".format(name))
    if isinstance(value, int):
        result = value
    elif isinstance(value, float) and value.is_integer():
        result = int(value)
    elif isinstance(value, str) and value.strip().lstrip("+-").isdigit():
        result = int(value.strip())
    else:
        raise _Invalid("{} 必须是整数".format(name))
    if minimum is not None and result < minimum:
        raise _Invalid("{} 必须 >= {}".format(name, minimum))
    return result


def _Choice(value: Any, name: str, choices: tuple) -> str:
    if not isinstance(value, str) or value not in choices:
        raise _Invalid("{} 必须是 {} 之一".format(name, "/".join(choices)))
    return value


def _ParseYearMonth(value: Any, name: str) -> Optional[str]:
    """year/month 允许 None、空串、数字字符串或 int；统一返回数字字符串或 None。"""
    if value is None:
        return None
    if isinstance(value, bool):
        raise _Invalid("{} 必须是数字、数字字符串或 null".format(name))
    if isinstance(value, int):
        text = str(value)
    elif isinstance(value, str):
        text = value.strip()
        if text == "":
            return None
    else:
        raise _Invalid("{} 必须是数字、数字字符串或 null".format(name))
    if not text.isdigit():
        raise _Invalid("{} 必须是数字、数字字符串或 null".format(name))
    return text


def _NormalizeChapters(chapters: Any) -> Optional[list]:
    """校验 chapters：None=全部；否则非空 int 列表，去重保序。"""
    if chapters is None:
        return None
    if not isinstance(chapters, (list, tuple)):
        raise _Invalid("chapters 必须是 0 起的章节 key（整数）列表，或 null 表示全部章节")
    result: list[int] = []
    seen: set[int] = set()
    for item in chapters:
        if isinstance(item, bool) or not isinstance(item, int):
            raise _Invalid("chapters 的每一项必须是整数（0 起的章节 key），收到: {!r}".format(item))
        if item not in seen:
            seen.add(item)
            result.append(item)
    if not result:
        raise _Invalid("chapters 不能是空列表；不传（null）表示下载全部章节")
    return result


def _Text(value: Any, default: str = "") -> str:
    if value is None:
        return default
    return str(value)


def _Int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool):
        return int(value)
    try:
        if value is None or value == "":
            return default
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def _Scalar(value: Any, default: Any = "") -> Any:
    if value is None:
        return default
    if isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _JsonSafe(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    try:
        json.dumps(value, ensure_ascii=False)
        return value
    except Exception:
        return str(value)


def _StrList(value: Any) -> list:
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value else []
    if isinstance(value, (list, tuple, set)):
        return [_Text(item) for item in value if item is not None and _Text(item) != ""]
    return [_Text(value)]


def _AuthorText(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple, set)):
        parts = [str(item).strip() for item in value if item is not None and str(item).strip()]
        return ", ".join(parts)
    return str(value)


def _Attr(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _StrGet(value: Any, default: str = "") -> str:
    try:
        result = runtime.Str().GetStr(value, default)
        return _Text(result, default) if result is not None else default
    except Exception:
        return default


_STATUS_TEXT_FALLBACK = {
    1003: "错误", 2001: "下载完成", 2006: "正在下载", 2007: "等待中",
    2008: "暂停", 2009: "出错了", 2011: "转换中", 2012: "转换成功",
}


# ---------------------------------------------------------------------------
# 跨线程请求 helper
# ---------------------------------------------------------------------------

def _BridgeCall(ctx: McpToolContext, fn: Callable, *args: Any, timeout: Optional[float] = None) -> Any:
    """在 Qt 主线程执行 fn(*args)；把桥异常翻译成业务错误（McpToolError）。"""
    try:
        return ctx.bridge.Call(fn, *args, timeout=ctx.bridge_timeout if timeout is None else timeout)
    except McpToolError:
        raise
    except McpClosedError as exc:
        raise McpToolError("MCP_STOPPING", "MCP 服务正在停止，请稍后重试") from exc
    except McpTimeoutError as exc:
        raise McpToolError("TIMEOUT", "等待主线程处理超时，请稍后重试") from exc


def _WaitFuture(ctx: McpToolContext, future: concurrent.futures.Future, timeout: float) -> Any:
    """等工作线程 future，同时感知 bridge 关闭（Close 后立即唤醒，不必等满 20 秒）。"""
    bridge = ctx.bridge
    closed_event = getattr(bridge, "closed_event", None)
    deadline = time.monotonic() + float(timeout)
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise concurrent.futures.TimeoutError()
        try:
            return future.result(timeout=min(remaining, 0.2))
        except concurrent.futures.TimeoutError:
            pass
        if closed_event is not None and closed_event.is_set():
            raise McpClosedError("MCP 桥已关闭")
        if getattr(bridge, "closed", False):
            raise McpClosedError("MCP 桥已关闭")


def _CancelQuietly(ctx: McpToolContext, clean_flag: str) -> None:
    try:
        ctx.bridge.Call(lambda: runtime.TaskHttp().Cancel(clean_flag), timeout=ctx.cancel_timeout)
    except Exception:
        pass


def _RunRemote(ctx: McpToolContext, make_req: Callable[[], Any]) -> Any:
    """工作线程发起一次 TaskHttp 请求：主线程登记 + 回调，工作线程等结果（含超时/取消）。"""
    future: concurrent.futures.Future = concurrent.futures.Future()
    clean_flag = "mcp:" + uuid.uuid4().hex

    def on_raw(data: Any) -> None:
        if future.done():
            return
        try:
            future.set_result(data)
        except concurrent.futures.InvalidStateError:
            pass

    def register() -> None:
        owner = runtime.QtOwner()
        user = getattr(owner, "user", None)
        token = getattr(user, "token", "") if user is not None else ""
        if not (getattr(user, "isLogin", False) and token):
            raise McpToolError("NOT_LOGGED_IN", "请先在 JMComic-qt 登录；若刚启动请稍候…")
        request = make_req()
        runtime.TaskHttp().AddHttpTask(request, callBack=on_raw, cleanFlag=clean_flag)

    try:
        _BridgeCall(ctx, register, timeout=ctx.register_timeout)
    except McpToolError:
        raise
    except Exception as exc:
        _CancelQuietly(ctx, clean_flag)
        raise McpToolError("INTERNAL_ERROR", "提交上游请求失败：{}".format(exc)) from exc

    try:
        return _WaitFuture(ctx, future, ctx.upstream_timeout)
    except McpClosedError as exc:
        _CancelQuietly(ctx, clean_flag)
        raise McpToolError("MCP_STOPPING", "MCP 服务正在停止，请稍后重试") from exc
    except concurrent.futures.TimeoutError:
        _CancelQuietly(ctx, clean_flag)
        raise McpToolError("UPSTREAM_TIMEOUT", "上游请求超时（{} 秒），请稍后重试".format(
            int(ctx.upstream_timeout) if float(ctx.upstream_timeout).is_integer() else ctx.upstream_timeout)) from None
    finally:
        if not future.done():
            future.cancel()


def _RequireOk(raw: Any) -> dict:
    """校验上游 raw st==1001；否则抛带 upstream_status 的 UPSTREAM_ERROR。"""
    if not isinstance(raw, dict):
        raise McpToolError("UPSTREAM_ERROR", "上游返回数据格式异常")
    status = raw.get("st")
    if status == ST_OK:
        return raw
    message = raw.get("errorMsg") or raw.get("message") or ""
    if not message:
        message = _StrGet(status, "")
    if not message:
        message = _STATUS_TEXT_FALLBACK.get(status, "")
    if not message:
        message = "上游返回错误状态（st={}）".format(status)
    raise McpToolError("UPSTREAM_ERROR", _Text(message), upstream_status=status)


# ---------------------------------------------------------------------------
# 序列化：书籍 / 评论 / 下载 / 本地库
# ---------------------------------------------------------------------------

def _BookSummary(book: Any) -> dict[str, Any]:
    base = getattr(book, "baseInfo", None) or book
    return {
        "book_id": _Text(_Attr(base, "bookId") or _Attr(base, "id", "")),
        "title": _Text(_Attr(base, "title")),
        "author": _AuthorText(_Attr(base, "author") or _Attr(base, "authorList")),
        "cover_url": _Text(_Attr(base, "coverUrl")),
        "add_time": _Int(_Attr(base, "addTime")),
        "categories": _StrList(_Attr(base, "tagList") or _Attr(base, "category")),
    }


def _BookDetail(info: Any, is_favorite: bool) -> dict[str, Any]:
    base = getattr(info, "baseInfo", None)
    page = getattr(info, "pageInfo", None)
    eps_info = getattr(page, "epsInfo", None) or {}
    chapters: list[dict[str, Any]] = []
    for key in sorted(eps_info.keys(), key=lambda x: _Int(x)):
        eps = eps_info[key]
        index = _Int(key)
        chapters.append({
            "index": index,
            "number": index + 1,
            "eps_id": _Text(getattr(eps, "epsId", "")),
            "name": _Text(getattr(eps, "epsName", "")),
            "title": _Text(getattr(eps, "title", "")),
            "sort": _Int(getattr(eps, "sort", 0)),
        })
    related: list[dict[str, Any]] = []
    for rel in (getattr(info, "related_list", None) or []):
        rb = getattr(rel, "baseInfo", None) or rel
        related.append({
            "book_id": _Text(_Attr(rb, "bookId") or _Attr(rb, "id", "")),
            "title": _Text(_Attr(rb, "title") or _Attr(rb, "name", "")),
            "author": _AuthorText(_Attr(rb, "author") or _Attr(rb, "authorList")),
            "cover_url": _Text(_Attr(rb, "coverUrl") or _Attr(rb, "image", "")),
        })
    book_id = _Text(_Attr(base, "bookId") or _Attr(base, "id", ""))
    single_chapter = len(chapters) == 1 and _Text(chapters[0]["eps_id"]) == book_id
    return {
        "book_id": book_id,
        "title": _Text(_Attr(base, "title")),
        "author_list": _StrList(_Attr(base, "authorList")),
        "likes": _Int(_Attr(base, "likes")),
        "views": _Int(_Attr(base, "views")),
        "add_time": _Int(_Attr(base, "addTime")),
        "price": _Int(_Attr(base, "price")),
        "purchased": bool(_Attr(base, "purchased")),
        "description": _Text(_Attr(page, "des")),
        "comment_total": _Int(_Attr(page, "commentNum")),
        "is_favorite": bool(is_favorite),
        "cover_url": _Text(_Attr(base, "coverUrl")),
        "series_id": _Text(_Attr(base, "series_id")),
        "tags": _StrList(_Attr(base, "tagList")),
        "works": _StrList(_Attr(base, "workList")),
        "actors": _StrList(_Attr(base, "actorList")),
        "related": related,
        "total_chapters": len(chapters),
        "single_chapter": single_chapter,
        "chapters": chapters,
    }


def _CommentDict(comment: Any) -> dict[str, Any]:
    replies = getattr(comment, "subComments", None) or []
    return {
        "id": _Text(getattr(comment, "id", "")),
        "uid": _Text(getattr(comment, "uid", "")),
        "name": _Text(getattr(comment, "name", "")),
        "level": _Scalar(getattr(comment, "level", ""), ""),
        "level_name": _Text(getattr(comment, "title", "")),
        "content": _Text(getattr(comment, "content", "")),
        "likes": _Int(getattr(comment, "like", 0)),
        "date": _Text(getattr(comment, "date", "")),
        "link_book_id": _Text(getattr(comment, "linkBookId", "")),
        "link_book_name": _Text(getattr(comment, "linkBookName", "")),
        "head_url": _Text(getattr(comment, "headUrl", "")),
        "replies": [_CommentDict(reply) for reply in replies],
    }


def _TaskProp(task: Any, name: str, default: Any = 0) -> Any:
    try:
        value = getattr(task, name, default)
    except Exception:
        return default
    if callable(value):
        try:
            value = value()
        except Exception:
            return default
    return value


def _EpsComplete(eps: Any, method_name: str, count_name: str) -> bool:
    if eps is None:
        return False
    method = getattr(eps, method_name, None)
    if callable(method):
        try:
            return bool(method())
        except Exception:
            pass
    pic_cnt = _Int(getattr(eps, "picCnt", 0))
    return pic_cnt > 0 and _Int(getattr(eps, count_name, 0)) >= pic_cnt


def _DownloadSnapshot(task: Any) -> dict[str, Any]:
    eps_ids = list(_TaskProp(task, "epsIds", []) or [])
    eps_info = _TaskProp(task, "epsInfo", {}) or {}
    chapters: list[dict[str, Any]] = []
    for eps_id in eps_ids:
        eps = eps_info.get(eps_id) if isinstance(eps_info, dict) else None
        chapters.append({
            "index": _Int(eps_id),
            "eps_title": _Text(getattr(eps, "epsTitle", "")) if eps is not None else "",
            "pic_cnt": _Int(getattr(eps, "picCnt", 0)) if eps is not None else 0,
            "downloaded_pics": _Int(getattr(eps, "curPreDownloadIndex", 0)) if eps is not None else 0,
            "converted_pics": _Int(getattr(eps, "curPreConvertId", 0)) if eps is not None else 0,
            "download_complete": _EpsComplete(eps, "isDownloadComplete", "curPreDownloadIndex"),
            "convert_complete": _EpsComplete(eps, "isConvertComplete", "curPreConvertId"),
        })
    status = _Int(_TaskProp(task, "status", 0))
    convert_status = _Int(_TaskProp(task, "convertStatus", 0))
    status_text = ""
    convert_text = ""
    get_status_msg = getattr(task, "GetStatusMsg", None)
    if callable(get_status_msg):
        try:
            status_text = _Text(get_status_msg())
        except Exception:
            status_text = ""
    get_convert_msg = getattr(task, "GetConvertStatusMsg", None)
    if callable(get_convert_msg):
        try:
            convert_text = _Text(get_convert_msg())
        except Exception:
            convert_text = ""
    if not status_text:
        status_text = _StrGet(status) or _STATUS_TEXT_FALLBACK.get(status, str(status))
    if not convert_text:
        convert_text = _StrGet(convert_status) or _STATUS_TEXT_FALLBACK.get(convert_status, str(convert_status))
    return {
        "book_id": _Text(_TaskProp(task, "bookId", "")),
        "title": _Text(_TaskProp(task, "title", "")),
        "author": _Text(_TaskProp(task, "author", "")),
        "status": status,
        "status_text": status_text,
        "convert_status": convert_status,
        "convert_status_text": convert_text,
        "progress": {
            "cur_pic": _Int(_TaskProp(task, "curDownloadPic", 0)),
            "max_pic": _Int(_TaskProp(task, "maxDownloadPic", 0)),
            "cur_eps": _Int(_TaskProp(task, "curDownloadEps", 0)),
            "eps_count": _Int(_TaskProp(task, "epsCount", len(eps_ids))) or len(eps_ids),
        },
        "speed": _Scalar(_TaskProp(task, "speed", 0), 0),
        "save_path": _Text(_TaskProp(task, "savePath", "")),
        "convert_path": _Text(_TaskProp(task, "convertPath", "")),
        "tick": _Int(_TaskProp(task, "tick", 0)),
        "chapters": chapters,
    }


def _LocalBookSnapshot(book: Any) -> dict[str, Any]:
    eps_list = getattr(book, "eps", None) or []
    chapters = []
    for eps in eps_list:
        chapters.append({
            "id": _Text(getattr(eps, "id", "")),
            "eps_id": _Scalar(getattr(eps, "epsId", 0), 0),
            "title": _Text(getattr(eps, "title", "")),
            "path": _Text(getattr(eps, "path", "")),
            "pic_cnt": _Int(getattr(eps, "picCnt", 0)),
            "last_index": _Int(getattr(eps, "lastIndex", 0)),
        })
    pic_cnt = _Int(getattr(book, "picCnt", 0))
    sum_pic_cnt = getattr(book, "sumPicCnt", None)
    if sum_pic_cnt is None:
        sum_pic_cnt = pic_cnt + sum(_Int(item.get("pic_cnt", 0)) for item in chapters)
    is_waifu = False
    try:
        is_waifu = bool(getattr(book, "isWaifu2x", False))
    except Exception:
        is_waifu = False
    return {
        "id": _Text(getattr(book, "id", "")),
        "main_id": _Text(getattr(book, "main_id", "") or getattr(book, "id", "")),
        "title": _Text(getattr(book, "title", "")),
        "path": _Text(getattr(book, "path", "")),
        "cover": _Text(getattr(book, "cover", "")),
        "is_zip": bool(getattr(book, "isZipFile", False)),
        "is_waifu2x": is_waifu,
        "eps_id": _Scalar(getattr(book, "epsId", 0), 0),
        "last_index": _Int(getattr(book, "lastIndex", 0)),
        "last_eps_id": _Int(getattr(book, "lastEpsId", 0)),
        "add_time": _Int(getattr(book, "addTime", 0)),
        "last_read_time": _Int(getattr(book, "lastReadTime", 0)),
        "pic_cnt": pic_cnt,
        "sum_pic_cnt": _Int(sum_pic_cnt),
        "chapters": chapters,
    }


# ---------------------------------------------------------------------------
# 统一信封 + 工具实现
# ---------------------------------------------------------------------------

def _ErrorEnvelope(code: str, message: str, **extra: Any) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    err.update(extra)
    return {"ok": False, "error": err}


def _Execute(name: str, fn: Callable[[], Any]) -> dict[str, Any]:
    """执行工具实现并转成统一信封；任何异常都不抛给 MCP SDK。"""
    try:
        return {"ok": True, "data": fn()}
    except McpToolError as exc:
        return {"ok": False, "error": exc.ToError()}
    except McpClosedError:
        return _ErrorEnvelope("MCP_STOPPING", "MCP 服务正在停止，请稍后重试")
    except McpTimeoutError:
        return _ErrorEnvelope("TIMEOUT", "等待主线程处理超时，请稍后重试")
    except Exception as exc:  # noqa: BLE001 - 意外 bug 只记日志，转 INTERNAL_ERROR
        Log.Error("MCP tool {} internal error: {}".format(name, exc))
        return _ErrorEnvelope("INTERNAL_ERROR", "内部错误：{}".format(exc))


class McpTools:
    """10 个工具的实现。每个公共方法都返回统一信封，可直接被单测调用。"""

    def __init__(self, context: McpToolContext) -> None:
        self.context = context

    # -- 1. get_status ------------------------------------------------------
    def get_status(self) -> dict[str, Any]:
        return _Execute("get_status", self._get_status_impl)

    def _get_status_impl(self) -> dict[str, Any]:
        ctx = self.context

        def on_main() -> dict[str, Any]:
            owner = runtime.QtOwner()
            setting = runtime.Setting()
            user = getattr(owner, "user", None)
            token = _Text(getattr(user, "token", ""))
            save_path = _Text(setting.SavePath.value or "")
            try:
                from config import config as app_config
                app_version = _Text(getattr(app_config, "RealVersion", "") or getattr(app_config, "UpdateVersion", ""))
            except Exception:
                app_version = ""
            language = "TW" if getattr(owner, "language", 0) == 2 else "CN"
            return {
                "logged_in": bool(getattr(user, "isLogin", False) and token),
                "token_present": bool(token),
                "user_id": _Text(getattr(user, "uid", "")),
                "user_name": _Text(getattr(user, "userName", "")),
                "level": _Scalar(getattr(user, "level", ""), ""),
                "language": language,
                "download_dir_configured": bool(save_path.strip()),
                "download_dir": save_path,
                "app_version": app_version,
                "mcp": ctx.GetServerInfo(),
            }

        return _BridgeCall(ctx, on_main)

    # -- 2. search ----------------------------------------------------------
    def search(self, query: Any, page: Any = 1, sort: Any = "mr", search_type: Any = "site",
               year: Any = None, month: Any = None) -> dict[str, Any]:
        return _Execute("search", lambda: self._search_impl(query, page, sort, search_type, year, month))

    def _search_impl(self, query: Any, page: Any, sort: Any, search_type: Any,
                     year: Any, month: Any) -> dict[str, Any]:
        if not isinstance(query, str) or not query.strip():
            raise _Invalid("query 必须是非空字符串")
        query = query.strip()
        page = _ParseInt(page, "page", 1)
        sort = _Choice(sort, "sort", SEARCH_SORTS)
        search_type = _Choice(search_type, "search_type", SEARCH_TYPES)
        y = _ParseYearMonth(year, "year")
        m = _ParseYearMonth(month, "month")

        def make_req():
            return runtime.Req().GetSearchReq2(query, sort=sort, page=page, search_type=search_type, y=y, m=m)

        raw = _RequireOk(_RunRemote(self.context, make_req))
        books = [_BookSummary(book) for book in (raw.get("bookList") or [])]
        return {"total": _Int(raw.get("total")), "page": page, "count": len(books), "books": books}

    # -- 3. list_categories -------------------------------------------------
    def list_categories(self) -> dict[str, Any]:
        return _Execute("list_categories", self._list_categories_impl)

    def _list_categories_impl(self) -> dict[str, Any]:
        ctx = self.context

        def make_category_req():
            return runtime.Req().GetCategoryReq2()

        raw = _RequireOk(_RunRemote(ctx, make_category_req))
        categories: list[dict[str, Any]] = []
        for item in (raw.get("categoryList") or []):
            sub_categories = []
            for sub in (getattr(item, "sub_categories", None) or []):
                sub_categories.append({
                    "id": _Text(getattr(sub, "id", "")),
                    "name": _Text(getattr(sub, "name", "")),
                    "slug": _Text(getattr(sub, "slug", "")),
                })
            categories.append({
                "id": _Text(getattr(item, "id", "")),
                "name": _Text(getattr(item, "name", "")),
                "slug": _Text(getattr(item, "slug", "")),
                "type": _Text(getattr(item, "type", "")),
                "total": _Int(getattr(item, "total", 0)),
                "sub_categories": sub_categories,
            })
        blocks: list[dict[str, Any]] = []
        block_map = raw.get("categoryTitle") or {}
        if isinstance(block_map, dict):
            for title, content in block_map.items():
                blocks.append({"title": _Text(title), "content": _JsonSafe(content)})
        elif isinstance(block_map, (list, tuple)):
            for entry in block_map:
                blocks.append({"title": _Text(_Attr(entry, "title", "")), "content": _JsonSafe(_Attr(entry, "content", entry))})

        def make_hot_req():
            return runtime.Req().GetHotTagsReq2()

        hot_raw = _RequireOk(_RunRemote(ctx, make_hot_req))
        hot_tags: list[str] = []
        for tag in (hot_raw.get("tags") or []):
            if isinstance(tag, dict):
                hot_tags.append(_Text(tag.get("name") or tag.get("tag") or tag.get("title") or _JsonSafe(tag)))
            else:
                hot_tags.append(_Text(tag))
        return {"categories": categories, "hot_tags": hot_tags, "blocks": blocks}

    # -- 4. search_category -------------------------------------------------
    def search_category(self, category: Any = "0", page: Any = 1, sort: Any = "mr") -> dict[str, Any]:
        return _Execute("search_category", lambda: self._search_category_impl(category, page, sort))

    def _search_category_impl(self, category: Any, page: Any, sort: Any) -> dict[str, Any]:
        if not isinstance(category, str) or not category.strip():
            raise _Invalid("category 必须是非空字符串（分类 slug，如 0、doujin）")
        category = category.strip()
        page = _ParseInt(page, "page", 1)
        sort = _Choice(sort, "sort", CATEGORY_SORTS)

        def make_req():
            return runtime.Req().GetSearchCategoryReq2(category, page=page, sort=sort)

        raw = _RequireOk(_RunRemote(self.context, make_req))
        books = [_BookSummary(book) for book in (raw.get("bookList") or [])]
        return {"total": _Int(raw.get("total")), "page": page, "count": len(books), "books": books}

    # -- 5. get_book --------------------------------------------------------
    def get_book(self, book_id: Any) -> dict[str, Any]:
        return _Execute("get_book", lambda: self._get_book_impl(book_id))

    def _get_book_impl(self, book_id: Any) -> dict[str, Any]:
        book_id = normalize_book_id(book_id)

        def make_req():
            return runtime.Req().GetBookInfoReq2(book_id)

        raw = _RequireOk(_RunRemote(self.context, make_req))
        info = raw.get("bookInfo")
        if info is None:
            raise McpToolError("UPSTREAM_ERROR", "上游返回缺少 bookInfo")
        detail = _BookDetail(info, bool(raw.get("isFavorite", False)))
        if not detail.get("book_id"):
            detail["book_id"] = book_id
        return detail

    # -- 6. get_book_comments -----------------------------------------------
    def get_book_comments(self, book_id: Any, page: Any = 1, mode: Any = "manhua") -> dict[str, Any]:
        return _Execute("get_book_comments", lambda: self._get_book_comments_impl(book_id, page, mode))

    def _get_book_comments_impl(self, book_id: Any, page: Any, mode: Any) -> dict[str, Any]:
        book_id = normalize_book_id(book_id)
        page = _ParseInt(page, "page", 1)
        mode = _Choice(mode, "mode", COMMENT_MODES)

        def make_req():
            return runtime.Req().GetCommentReq2(bookId=str(book_id), page=str(page), readMode=mode)

        raw = _RequireOk(_RunRemote(self.context, make_req))
        comments = [_CommentDict(comment) for comment in (raw.get("commentList") or [])]
        return {
            "book_id": book_id,
            "page": page,
            "mode": mode,
            "total": _Int(raw.get("total")),
            "count": len(comments),
            "comments": comments,
        }

    # -- 7. start_download --------------------------------------------------
    def start_download(self, book_id: Any, chapters: Any = None) -> dict[str, Any]:
        return _Execute("start_download", lambda: self._start_download_impl(book_id, chapters))

    def _start_download_impl(self, book_id: Any, chapters: Any) -> dict[str, Any]:
        ctx = self.context
        book_id = normalize_book_id(book_id)
        requested = _NormalizeChapters(chapters)

        def preflight() -> None:
            user = getattr(runtime.QtOwner(), "user", None)
            token = getattr(user, "token", "") if user is not None else ""
            if not (getattr(user, "isLogin", False) and token):
                raise McpToolError("NOT_LOGGED_IN", "请先在 JMComic-qt 登录；若刚启动请稍候…")
            save_path = runtime.Setting().SavePath.value
            if not (isinstance(save_path, str) and save_path.strip()):
                raise McpToolError("NOT_CONFIGURED", "未设置下载目录，请先在设置中配置下载目录后再开始下载")

        _BridgeCall(ctx, preflight, timeout=ctx.register_timeout)

        def make_req():
            return runtime.Req().GetBookInfoReq2(book_id)

        raw = _RequireOk(_RunRemote(ctx, make_req))
        info = raw.get("bookInfo")
        if info is None:
            raise McpToolError("UPSTREAM_ERROR", "上游返回缺少 bookInfo")

        def queue_on_main() -> dict[str, Any]:
            user = getattr(runtime.QtOwner(), "user", None)
            token = getattr(user, "token", "") if user is not None else ""
            if not (getattr(user, "isLogin", False) and token):
                raise McpToolError("NOT_LOGGED_IN", "请先在 JMComic-qt 登录；若刚启动请稍候…")
            save_path = runtime.Setting().SavePath.value
            if not (isinstance(save_path, str) and save_path.strip()):
                raise McpToolError("NOT_CONFIGURED", "未设置下载目录，请先在设置中配置下载目录后再开始下载")
            eps_info = getattr(getattr(info, "pageInfo", None), "epsInfo", None) or {}
            available = sorted(_Int(key) for key in eps_info.keys())
            if not available:
                raise McpToolError("INVALID_ARGUMENT", "该书没有可下载的章节")
            if requested is None:
                ids = list(available)
            else:
                unknown = [item for item in requested if item not in available]
                if unknown:
                    raise McpToolError(
                        "INVALID_ARGUMENT",
                        "chapters 含不可用的章节 key: {}；本书可用 key: {}（范围 {}..{}）".format(
                            unknown, available, available[0], available[-1]),
                    )
                ids = list(requested)
            view = getattr(runtime.QtOwner(), "downloadView", None)
            if view is None:
                raise McpToolError("INTERNAL_ERROR", "下载视图不可用")
            added = view.AddDownload(book_id, ids, isWaifu2x=False)
            if added is not True:
                raise McpToolError("INTERNAL_ERROR", "加入下载队列失败（AddDownload 未返回 True）")
            in_task: list[int] = list(ids)
            try:
                task = (getattr(view, "downloadDict", None) or {}).get(book_id)
                if task is not None:
                    task_ids = getattr(task, "epsIds", None)
                    if task_ids:
                        in_task = sorted(_Int(item) for item in task_ids)
            except Exception:
                in_task = list(ids)
            title = _Text(getattr(getattr(info, "baseInfo", None), "title", ""))
            return {
                "title": title,
                "total_chapters": len(available),
                "requested": list(ids),
                "in_task": in_task,
            }

        queued = _BridgeCall(ctx, queue_on_main, timeout=ctx.register_timeout)
        return {
            "book_id": book_id,
            "title": queued.get("title", ""),
            "total_chapters": queued.get("total_chapters", 0),
            "chapters_requested": queued.get("requested", []),
            "chapters_in_task": queued.get("in_task", []),
            "state": "queued",
            "message": "已加入下载队列，最多约1秒后开始；用 get_downloads 看进度",
        }

    # -- 8. get_downloads ---------------------------------------------------
    def get_downloads(self, book_id: Any = None, active_only: Any = False) -> dict[str, Any]:
        return _Execute("get_downloads", lambda: self._get_downloads_impl(book_id, active_only))

    def _get_downloads_impl(self, book_id: Any, active_only: Any) -> dict[str, Any]:
        if book_id is not None:
            book_id = normalize_book_id(book_id)
        if not isinstance(active_only, bool):
            raise _Invalid("active_only 必须是 bool")
        ctx = self.context

        def on_main() -> dict[str, Any]:
            owner = runtime.QtOwner()
            view = getattr(owner, "downloadView", None)
            download_dict = getattr(view, "downloadDict", None) or {}
            active_ids: set[int] = set()
            for attr in ("downloadList", "downloadingList", "convertList", "convertingList"):
                try:
                    for task in (getattr(view, attr, None) or []):
                        active_ids.add(id(task))
                except Exception:
                    pass
            if book_id is not None:
                task = download_dict.get(book_id) if isinstance(download_dict, dict) else None
                candidates = [task] if task is not None else []
            else:
                candidates = list(download_dict.values()) if isinstance(download_dict, dict) else []
            active_count = sum(1 for task in candidates if id(task) in active_ids)
            snapshots: list[dict[str, Any]] = []
            for task in candidates:
                if active_only and id(task) not in active_ids:
                    continue
                snapshots.append(_DownloadSnapshot(task))
            return {"total": len(snapshots), "active_count": active_count, "tasks": snapshots}

        return _BridgeCall(ctx, on_main)

    # -- 9. list_local_library ---------------------------------------------
    def list_local_library(self, keyword: Any = None) -> dict[str, Any]:
        return _Execute("list_local_library", lambda: self._list_local_library_impl(keyword))

    def _list_local_library_impl(self, keyword: Any) -> dict[str, Any]:
        if keyword is not None and not isinstance(keyword, str):
            raise _Invalid("keyword 必须是字符串或 null")
        keyword = keyword.strip() if isinstance(keyword, str) else ""
        ctx = self.context

        def on_main() -> dict[str, Any]:
            owner = runtime.QtOwner()
            view = getattr(owner, "localReadView", None)
            db = getattr(view, "db", None)
            if db is None:
                from view.tool.local_read_db import LocalReadDb
                db = LocalReadDb()
            try:
                books_map = db.LoadLocalBook() or {}
            except Exception as exc:
                raise McpToolError("INTERNAL_ERROR", "读取本地漫画库失败：{}".format(exc)) from exc
            items = list(books_map.values()) if isinstance(books_map, dict) else list(books_map)
            if keyword:
                lowered = keyword.lower()
                items = [book for book in items if lowered in _Text(getattr(book, "title", "")).lower()]
            books = [_LocalBookSnapshot(book) for book in items]
            return {"count": len(books), "books": books}

        return _BridgeCall(ctx, on_main)

    # -- 10. get_settings ---------------------------------------------------
    def get_settings(self, keys: Any = None) -> dict[str, Any]:
        return _Execute("get_settings", lambda: self._get_settings_impl(keys))

    def _get_settings_impl(self, keys: Any) -> dict[str, Any]:
        if keys is None:
            wanted = list(SETTINGS_WHITELIST)
        else:
            if not isinstance(keys, (list, tuple)):
                raise _Invalid("keys 必须是设置名列表或 null")
            wanted = []
            for key in keys:
                if not isinstance(key, str) or not key:
                    raise _Invalid("keys 的每一项必须是非空字符串")
                if key not in SETTINGS_WHITELIST:
                    raise _Invalid("未知设置名: {}；可用设置: {}".format(key, ", ".join(SETTINGS_WHITELIST)))
                if key not in wanted:
                    wanted.append(key)
        ctx = self.context

        def on_main() -> dict[str, Any]:
            setting = runtime.Setting()
            values: dict[str, Any] = {}
            for name in wanted:
                item = getattr(setting, name, None)
                if item is None or not hasattr(item, "value"):
                    raise _Invalid("未知设置名: {}".format(name))
                values[name] = _JsonSafe(item.value)
            paths = {
                "save_path": _Text(setting.SavePath.value or ""),
                "config_path": _Text(setting.GetConfigPath()),
                "state_path": _Text(setting.GetStatePath()),
                "data_path": _Text(setting.GetDataPath()),
                "cache_path": _Text(setting.GetCachePath()),
                "log_path": _Text(setting.GetLogPath()),
            }
            return {"settings": values, "paths": paths, "available_keys": list(SETTINGS_WHITELIST)}

        return _BridgeCall(ctx, on_main)


# ---------------------------------------------------------------------------
# MCPServer 注册：工具名与 §4 表一致，签名决定 inputSchema
# ---------------------------------------------------------------------------

def create_mcp_server(context: McpToolContext) -> MCPServer:
    """创建 MCPServer 并注册 10 个工具（raw 名不带前缀）。"""
    api = McpTools(context)
    mcp = MCPServer(SERVER_NAME, instructions=INSTRUCTIONS, version=SERVER_VERSION, log_level=None)

    @mcp.tool(name="get_status", description=DESCRIPTIONS["get_status"])
    def get_status() -> dict[str, Any]:
        return api.get_status()

    @mcp.tool(name="search", description=DESCRIPTIONS["search"])
    def search(query: str, page: int = 1, sort: str = "mr", search_type: str = "site",
               year: str | int | None = None, month: str | int | None = None) -> dict[str, Any]:
        return api.search(query, page=page, sort=sort, search_type=search_type, year=year, month=month)

    @mcp.tool(name="list_categories", description=DESCRIPTIONS["list_categories"])
    def list_categories() -> dict[str, Any]:
        return api.list_categories()

    @mcp.tool(name="search_category", description=DESCRIPTIONS["search_category"])
    def search_category(category: str = "0", page: int = 1, sort: str = "mr") -> dict[str, Any]:
        return api.search_category(category, page=page, sort=sort)

    @mcp.tool(name="get_book", description=DESCRIPTIONS["get_book"])
    def get_book(book_id: str | int) -> dict[str, Any]:
        return api.get_book(book_id)

    @mcp.tool(name="get_book_comments", description=DESCRIPTIONS["get_book_comments"])
    def get_book_comments(book_id: str | int, page: int = 1, mode: str = "manhua") -> dict[str, Any]:
        return api.get_book_comments(book_id, page=page, mode=mode)

    @mcp.tool(name="start_download", description=DESCRIPTIONS["start_download"])
    def start_download(book_id: str | int, chapters: list[int] | None = None) -> dict[str, Any]:
        return api.start_download(book_id, chapters=chapters)

    @mcp.tool(name="get_downloads", description=DESCRIPTIONS["get_downloads"])
    def get_downloads(book_id: str | int | None = None, active_only: bool = False) -> dict[str, Any]:
        return api.get_downloads(book_id, active_only=active_only)

    @mcp.tool(name="list_local_library", description=DESCRIPTIONS["list_local_library"])
    def list_local_library(keyword: str | None = None) -> dict[str, Any]:
        return api.list_local_library(keyword=keyword)

    @mcp.tool(name="get_settings", description=DESCRIPTIONS["get_settings"])
    def get_settings(keys: list[str] | None = None) -> dict[str, Any]:
        return api.get_settings(keys=keys)

    return mcp


def create_tools(context: McpToolContext) -> McpTools:
    """便捷工厂：仅创建工具实现对象（单测用）。"""
    return McpTools(context)
