# -*- coding: utf-8 -*-
"""R4 MCP 工具层测试：10 个工具的信封、参数校验、上游错误/超时、start_download、get_settings 白名单。

全部用 FakeRuntime / FakeTaskHttp / FakeBridge，不联网、不登录；Setting 只改内存值并在 tearDown 恢复。
"""
import json
import os
import sys
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

APP = QApplication.instance() or QApplication([])
MAIN_TID = threading.get_ident()

from config.setting import Setting, SettingValue
from server.mcp.bridge import McpBridge, McpClosedError, McpTimeoutError
from server.mcp import tools as tools_mod
from server.mcp.tools import (
    DESCRIPTIONS,
    McpToolContext,
    McpToolError,
    McpTools,
    SETTINGS_WHITELIST,
    normalize_book_id,
)
from tools.book import BookEps, BookInfo, Category, CommentInfo
from view.download.download_item import DownloadEpsItem, DownloadItem


def snapshot_settings():
    return {
        name: (getattr(Setting, name)._value, getattr(Setting, name).setV, getattr(Setting, name).autoValue)
        for name in dir(Setting) if isinstance(getattr(Setting, name), SettingValue)
    }


def restore_settings(snap):
    for name, (value, setV, autoValue) in snap.items():
        item = getattr(Setting, name)
        item._value = value
        item.setV = setV
        item.autoValue = autoValue


def set_setting(name, value):
    item = getattr(Setting, name)
    item._value = value
    item.setV = value


# ---------------------------------------------------------------------------
# 假运行时 / 假任务层
# ---------------------------------------------------------------------------

class FakeUser:
    def __init__(self, isLogin=True, token="secret-user-token", uid="1001", userName="tester", level=3):
        self.isLogin = isLogin
        self.jwttoken = token
        self.uid = uid
        self.userName = userName
        self.level = level

    @property
    def token(self):
        return self.jwttoken


class FakeDownloadView:
    def __init__(self):
        self.downloadDict = {}
        self.downloadList = []
        self.downloadingList = []
        self.convertList = []
        self.convertingList = []
        self.add_calls = []
        self.add_result = True
        self.add_exception = None

    def AddDownload(self, bookId, downloadIds, isWaifu2x=False):
        self.add_calls.append((bookId, list(downloadIds), isWaifu2x))
        if self.add_exception is not None:
            raise self.add_exception
        if self.add_result is not True:
            return self.add_result
        task = self.downloadDict.get(str(bookId))
        if task is None:
            task = SimpleNamespace(bookId=str(bookId), epsIds=[], epsInfo={})
            self.downloadDict[str(bookId)] = task
        for i in downloadIds:
            if i not in task.epsIds:
                task.epsIds.append(i)
        return True


class FakeLocalDb:
    def __init__(self, books=None, error=None):
        self.books = books if books is not None else {}
        self.error = error
        self.load_count = 0

    def LoadLocalBook(self):
        self.load_count += 1
        if self.error is not None:
            raise self.error
        return self.books


class FakeOwner:
    def __init__(self):
        self.language = 1
        self.user = FakeUser()
        self.downloadView = FakeDownloadView()
        self.localReadView = SimpleNamespace(db=FakeLocalDb())


class FakeReq:
    def __init__(self):
        self.calls = []

    def _rec(self, kind, *args, **kwargs):
        rec = {"kind": kind, "args": args, "kwargs": kwargs}
        self.calls.append(rec)
        return rec

    def GetSearchReq2(self, *args, **kwargs):
        return self._rec("search", *args, **kwargs)

    def GetCategoryReq2(self, *args, **kwargs):
        return self._rec("category", *args, **kwargs)

    def GetHotTagsReq2(self, *args, **kwargs):
        return self._rec("hot_tags", *args, **kwargs)

    def GetSearchCategoryReq2(self, *args, **kwargs):
        return self._rec("search_category", *args, **kwargs)

    def GetBookInfoReq2(self, *args, **kwargs):
        return self._rec("book_info", *args, **kwargs)

    def GetCommentReq2(self, *args, **kwargs):
        return self._rec("comments", *args, **kwargs)

    def kinds(self):
        return [call["kind"] for call in self.calls]


class FakeTaskHttp:
    def __init__(self):
        self.added = []
        self.cancelled = []
        self.responder = None  # callable(req, callBack) -> raw | None

    def AddHttpTask(self, req, callBack=None, backParam=None, cleanFlag=None):
        self.added.append({"req": req, "cleanFlag": cleanFlag, "callBack": callBack,
                           "thread": threading.get_ident()})
        if self.responder is not None:
            raw = self.responder(req, callBack)
            if raw is not None and callBack is not None:
                callBack(raw)

    def Cancel(self, cleanFlag):
        self.cancelled.append(cleanFlag)


class FakeStr:
    MAP = {2001: "下载完成", 2006: "正在下载", 2007: "等待中", 2008: "暂停",
           2009: "出错了", 2011: "转换中", 2012: "转换成功", 1003: "错误"}

    def GetStr(self, code, default=""):
        return self.MAP.get(code, default)


class FakeRuntime:
    def __init__(self, owner=None):
        self.owner = owner or FakeOwner()
        self.req = FakeReq()
        self.task_http = FakeTaskHttp()
        self.str = FakeStr()
        self.book_mgr = SimpleNamespace(GetBook=lambda book_id: None)

    def QtOwner(self):
        return self.owner

    def Setting(self):
        return Setting

    def TaskHttp(self):
        return self.task_http

    def Req(self):
        return self.req

    def BookMgr(self):
        return self.book_mgr

    def Str(self):
        return self.str


class FakeBridge:
    def __init__(self, closed=False):
        self.closed = closed
        self.call_count = 0

    def Call(self, fn, *args, timeout=15.0):
        self.call_count += 1
        if self.closed:
            raise McpClosedError("closed")
        return fn(*args)


class TimeoutBridge(FakeBridge):
    def Call(self, fn, *args, timeout=15.0):
        self.call_count += 1
        raise McpTimeoutError("bridge timeout")


# ---------------------------------------------------------------------------
# 数据夹具（用真实 tools.book / DownloadItem 对象，字段名跟源码一致）
# ---------------------------------------------------------------------------

def make_book_info(book_id="12345", title="测试漫画", chapters=3, single=False):
    book = BookInfo()
    base = book.baseInfo
    base.bookId = book_id
    base.title = title
    base.authorList = ["作者甲", "作者乙"]
    base.author = "作者甲"
    base.likes = 888
    base.views = 4321
    base.addTime = 1700000000
    base.price = 120
    base.purchased = True
    base.coverUrl = "/media/albums/{}_3x4.jpg".format(book_id)
    base.series_id = "" if single else "999"
    base.tagList = ["标签一", "标签二"]
    base.workList = ["作品X"]
    base.actorList = ["演员Y"]
    book.pageInfo.des = "这是简介"
    book.pageInfo.commentNum = 7
    if single:
        eps = BookEps()
        eps.index = 0
        eps.epsId = book_id
        eps.epsName = ""
        eps.title = "第1话"
        eps.sort = 0
        book.pageInfo.epsInfo[0] = eps
    else:
        for i in range(chapters):
            eps = BookEps()
            eps.index = i
            eps.epsId = "eps{}".format(i)
            eps.epsName = "章节{}".format(i)
            eps.title = "第{}话 章节{}".format(i + 1, i)
            eps.sort = 10 + i
            book.pageInfo.epsInfo[i] = eps
    rel = BookInfo()
    rel.baseInfo.id = "67890"
    rel.baseInfo.title = "相关漫画"
    rel.baseInfo.author = ["作者丙"]
    rel.baseInfo.coverUrl = "/media/albums/67890_3x4.jpg"
    book.related_list.append(rel)
    return book


def make_search_book(i, author=None):
    book = BookInfo()
    book.baseInfo.bookId = str(1000 + i)
    book.baseInfo.title = "搜索结果{}".format(i)
    book.baseInfo.author = author if author is not None else "作者{}".format(i)
    book.baseInfo.coverUrl = "/media/albums/{}_3x4.jpg".format(1000 + i)
    book.baseInfo.addTime = 1700000000 + i
    book.baseInfo.tagList = ["分类A", "分类B"]
    return book


def make_comment(cid="c1"):
    c = CommentInfo()
    c.id = cid
    c.uid = "77"
    c.name = "评论者"
    c.level = 5
    c.title = "Lv.5"
    c.content = "好看"
    c.like = 3
    c.date = "2026-01-02"
    c.linkBookId = "12345"
    c.linkBookName = "测试漫画"
    c.headUrl = "/media/users/a.jpg"
    reply = CommentInfo()
    reply.id = cid + "-r1"
    reply.uid = "88"
    reply.name = "回复者"
    reply.level = 2
    reply.title = "Lv.2"
    reply.content = "回复内容"
    reply.like = 0
    reply.date = "2026-01-03"
    reply.headUrl = "/media/users/b.jpg"
    c.subComments.append(reply)
    return c


def make_local_book(bid="lb1", title="Alpha Book"):
    eps = [
        SimpleNamespace(id=bid + "-0", epsId=0, title="第1话", path="/lib/a/0", picCnt=10, lastIndex=3),
        SimpleNamespace(id=bid + "-1", epsId=1, title="第2话", path="/lib/a/1", picCnt=20, lastIndex=0),
    ]
    return SimpleNamespace(
        id=bid, main_id=bid, title=title, path="/lib/" + bid, cover="/lib/cover.jpg",
        isZipFile=True, epsId=1, lastIndex=4, lastEpsId=1, addTime=1700000001,
        lastReadTime=1700000002, picCnt=5, sumPicCnt=35, isWaifu2x=True, eps=eps,
    )


def make_download_task(book_id="12345", title="测试漫画", status=None, convert_status=None):
    task = DownloadItem()
    task.bookId = book_id
    task.title = title
    task.author = "作者甲"
    task.status = DownloadItem.Downloading if status is None else status
    task.convertStatus = DownloadItem.Converting if convert_status is None else convert_status
    task.speed = 1234
    task.savePath = "/save/" + book_id
    task.convertPath = "/conv/" + book_id
    task.tick = 1700000100
    task.epsIds = [0, 1]
    ep0 = DownloadEpsItem()
    ep0.bookId = book_id
    ep0.epsId = 0
    ep0.epsTitle = "第1话"
    ep0.picCnt = 10
    ep0.curPreDownloadIndex = 5
    ep0.curPreConvertId = 2
    ep1 = DownloadEpsItem()
    ep1.bookId = book_id
    ep1.epsId = 1
    ep1.epsTitle = "第2话"
    ep1.picCnt = 20
    ep1.curPreDownloadIndex = 20
    ep1.curPreConvertId = 20
    task.epsInfo = {0: ep0, 1: ep1}
    task.curDownloadEpsId = 0
    task.curConvertEpsId = 0
    return task


class McpToolsCase(unittest.TestCase):
    def setUp(self):
        self._snap = snapshot_settings()
        self._orig_runtime = tools_mod.runtime
        self.rt = FakeRuntime()
        tools_mod.runtime = self.rt
        self.bridge = FakeBridge()
        self.ctx = McpToolContext(self.bridge, server_info=lambda: {
            "server_name": "jmcomic", "port": 32123,
            "url": "http://127.0.0.1:32123/mcp", "server_version": "1.0.0",
        })
        self.api = McpTools(self.ctx)

    def tearDown(self):
        tools_mod.runtime = self._orig_runtime
        restore_settings(self._snap)

    # ---- 小工具 ---------------------------------------------------------
    def reply(self, raw):
        self.rt.task_http.responder = lambda req, cb: raw

    def assertOk(self, env):
        self.assertIsInstance(env, dict)
        self.assertIs(env.get("ok"), True, env)
        self.assertIn("data", env)
        self.assertNotIn("error", env)
        return env["data"]

    def assertErr(self, env, code):
        self.assertIsInstance(env, dict)
        self.assertIs(env.get("ok"), False, env)
        self.assertIn("error", env)
        self.assertNotIn("data", env)
        self.assertEqual(env["error"].get("code"), code, env)
        self.assertTrue(env["error"].get("message"))
        return env["error"]


class NormalizeBookIdTest(unittest.TestCase):
    def test_valid_ids(self):
        self.assertEqual(normalize_book_id(12345), "12345")
        self.assertEqual(normalize_book_id(" 12345 "), "12345")
        self.assertEqual(normalize_book_id("JM12345"), "12345")
        self.assertEqual(normalize_book_id("jm12345"), "12345")
        self.assertEqual(normalize_book_id(" Jm00123 "), "00123")

    def test_invalid_ids(self):
        for value in ("", "   ", "abc", "JM", "JM 123", "123abc", "12.3", None, True, [], 12.5):
            with self.subTest(value=value):
                with self.assertRaises(McpToolError) as ctx:
                    normalize_book_id(value)
                self.assertEqual(ctx.exception.code, "INVALID_ARGUMENT")


class GetStatusTest(McpToolsCase):
    def test_logged_in_fields_and_no_token(self):
        data = self.assertOk(self.api.get_status())
        self.assertIs(data["logged_in"], True)
        self.assertIs(data["token_present"], True)
        self.assertEqual(data["user_id"], "1001")
        self.assertEqual(data["user_name"], "tester")
        self.assertEqual(data["level"], 3)
        self.assertEqual(data["language"], "CN")
        self.assertEqual(data["download_dir_configured"], False)
        self.assertEqual(data["download_dir"], "")
        self.assertEqual(data["app_version"], "v1.3.10")
        self.assertEqual(data["mcp"], {"server_name": "jmcomic", "port": 32123,
                                        "url": "http://127.0.0.1:32123/mcp", "server_version": "1.0.0"})
        self.assertNotIn("secret-user-token", json.dumps(data, ensure_ascii=False))
        self.assertNotIn("token", [k for k in data.keys() if k != "token_present"])

    def test_logged_out_and_missing_token(self):
        self.rt.owner.user.isLogin = False
        data = self.assertOk(self.api.get_status())
        self.assertIs(data["logged_in"], False)
        self.assertIs(data["token_present"], True)
        self.rt.owner.user.isLogin = True
        self.rt.owner.user.jwttoken = ""
        data = self.assertOk(self.api.get_status())
        self.assertIs(data["logged_in"], False)
        self.assertIs(data["token_present"], False)

    def test_tw_language_and_download_dir(self):
        self.rt.owner.language = 2
        set_setting("SavePath", "/downloads/jm")
        data = self.assertOk(self.api.get_status())
        self.assertEqual(data["language"], "TW")
        self.assertIs(data["download_dir_configured"], True)
        self.assertEqual(data["download_dir"], "/downloads/jm")

    def test_server_info_defaults_when_no_server_info(self):
        api = McpTools(McpToolContext(FakeBridge()))
        data = self.assertOk(api.get_status())
        self.assertEqual(data["mcp"], {"server_name": "jmcomic", "port": 0, "url": "",
                                        "server_version": "1.0.0"})

    def test_token_present_but_value_never_exposed(self):
        set_setting("McpToken", "mcp-super-secret-value")
        env = self.api.get_status()
        self.assertOk(env)
        self.assertNotIn("mcp-super-secret-value", json.dumps(env, ensure_ascii=False))
        self.assertIs(env["data"]["token_present"], True)

    def test_bridge_closed_and_timeout_and_unexpected(self):
        closed = McpTools(McpToolContext(FakeBridge(closed=True)))
        self.assertErr(closed.get_status(), "MCP_STOPPING")
        timed = McpTools(McpToolContext(TimeoutBridge()))
        self.assertErr(timed.get_status(), "TIMEOUT")

        with mock.patch.object(self.rt, "QtOwner", side_effect=RuntimeError("owner boom")):
            err = self.assertErr(self.api.get_status(), "INTERNAL_ERROR")
        self.assertIn("owner boom", err["message"])


class SearchTest(McpToolsCase):
    def test_success_and_request_args(self):
        self.reply({"st": 1001, "total": 321,
                    "bookList": [make_search_book(0), make_search_book(1, author=["作者A", "作者B"])]})
        data = self.assertOk(self.api.search("  海贼王  ", page=2, sort="mv", search_type="work", year="2024", month="12"))
        self.assertEqual(data["total"], 321)
        self.assertEqual(data["page"], 2)
        self.assertEqual(data["count"], 2)
        b0, b1 = data["books"]
        self.assertEqual(b0, {"book_id": "1000", "title": "搜索结果0", "author": "作者0",
                              "cover_url": "/media/albums/1000_3x4.jpg", "add_time": 1700000000,
                              "categories": ["分类A", "分类B"]})
        self.assertEqual(b1["author"], "作者A, 作者B")
        call = self.rt.req.calls[-1]
        self.assertEqual(call["kind"], "search")
        self.assertEqual(call["args"], ("海贼王",))
        self.assertEqual(call["kwargs"], {"sort": "mv", "page": 2, "search_type": "work",
                                           "y": "2024", "m": "12"})
        added = self.rt.task_http.added
        self.assertEqual(len(added), 1)
        self.assertTrue(added[0]["cleanFlag"].startswith("mcp:"))
        self.assertEqual(len(added[0]["cleanFlag"]), 4 + 32)
        self.assertIsNotNone(added[0]["callBack"])

    def test_year_month_normalization(self):
        self.reply({"st": 1001, "total": 0, "bookList": []})
        cases = [
            (("2024", "12"), ("2024", "12")),
            ((2024, 12), ("2024", "12")),
            (("", "   "), (None, None)),
            ((None, None), (None, None)),
        ]
        for (year, month), (want_y, want_m) in cases:
            with self.subTest(year=year, month=month):
                data = self.assertOk(self.api.search("x", year=year, month=month))
                self.assertEqual(data["count"], 0)
                call = self.rt.req.calls[-1]
                self.assertEqual(call["kwargs"]["y"], want_y)
                self.assertEqual(call["kwargs"]["m"], want_m)

    def test_defaults(self):
        self.reply({"st": 1001, "total": 1, "bookList": [make_search_book(0)]})
        self.assertOk(self.api.search("x"))
        call = self.rt.req.calls[-1]
        self.assertEqual(call["kwargs"], {"sort": "mr", "page": 1, "search_type": "site",
                                           "y": None, "m": None})

    def test_invalid_arguments_issue_no_request(self):
        bad_calls = [
            (("",), {}), (("   ",), {}), ((None,), {}), ((123,), {}),
            (("x",), {"page": 0}), (("x",), {"page": -1}), (("x",), {"page": "abc"}),
            (("x",), {"page": True}), (("x",), {"page": 1.5}),
            (("x",), {"sort": "bad"}), (("x",), {"search_type": "bad"}),
            (("x",), {"year": "abc"}), (("x",), {"year": True}), (("x",), {"month": "-1"}),
            (("x",), {"month": 1.5}),
        ]
        for args, kwargs in bad_calls:
            with self.subTest(args=args, kwargs=kwargs):
                err = self.assertErr(self.api.search(*args, **kwargs), "INVALID_ARGUMENT")
                self.assertTrue(err["message"])
        self.assertEqual(self.rt.req.calls, [])
        self.assertEqual(self.rt.task_http.added, [])

    def test_upstream_error_variants(self):
        cases = [
            ({"st": 1002, "errorMsg": "错误信息"}, "错误信息", 1002),
            ({"st": 1002, "message": "消息字段"}, "消息字段", 1002),
            ({"st": 2007}, "等待中", 2007),
        ]
        for raw, message, status in cases:
            with self.subTest(raw=raw):
                self.reply(raw)
                err = self.assertErr(self.api.search("x"), "UPSTREAM_ERROR")
                self.assertEqual(err["message"], message)
                self.assertEqual(err["upstream_status"], status)
        self.reply({"st": 9999})
        err = self.assertErr(self.api.search("x"), "UPSTREAM_ERROR")
        self.assertEqual(err["upstream_status"], 9999)
        self.assertIn("9999", err["message"])

    def test_upstream_timeout_cancels_clean_flag(self):
        ctx = McpToolContext(self.bridge, upstream_timeout=0.05, cancel_timeout=0.5)
        api = McpTools(ctx)
        self.rt.task_http.responder = lambda req, cb: None  # 永不回调
        began = time.monotonic()
        err = self.assertErr(api.search("x"), "UPSTREAM_TIMEOUT")
        self.assertLess(time.monotonic() - began, 2.0)
        self.assertEqual(len(self.rt.task_http.added), 1)
        clean_flag = self.rt.task_http.added[0]["cleanFlag"]
        self.assertEqual(self.rt.task_http.cancelled, [clean_flag])

    def test_late_callback_after_timeout_is_ignored(self):
        ctx = McpToolContext(self.bridge, upstream_timeout=0.03, cancel_timeout=0.5)
        api = McpTools(ctx)
        gate = threading.Event()

        def responder(req, cb):
            def late():
                gate.wait(2.0)
                cb({"st": 1001, "total": 1, "bookList": [make_search_book(0)]})
            threading.Thread(target=late, daemon=True).start()
            return None

        self.rt.task_http.responder = responder
        self.assertErr(api.search("x"), "UPSTREAM_TIMEOUT")
        gate.set()
        time.sleep(0.1)  # 迟到回调只 set_result 到已取消 future，不应崩
        # 超时后 task_http.cancelled 里记录了 cleanFlag
        self.assertEqual(len(self.rt.task_http.cancelled), 1)

    def test_missing_fields_do_not_crash(self):
        self.reply({"st": 1001})
        data = self.assertOk(self.api.search("x"))
        self.assertEqual(data, {"total": 0, "page": 1, "count": 0, "books": []})
        self.reply({"st": 1001, "total": "7", "bookList": [object()]})
        data = self.assertOk(self.api.search("x"))
        self.assertEqual(data["total"], 7)
        self.assertEqual(data["books"][0], {"book_id": "", "title": "", "author": "",
                                          "cover_url": "", "add_time": 0, "categories": []})

    def test_not_logged_in_blocks_request(self):
        self.rt.owner.user.isLogin = False
        self.reply({"st": 1001})
        self.assertErr(self.api.search("x"), "NOT_LOGGED_IN")
        self.assertEqual(self.rt.req.calls, [])
        self.assertEqual(self.rt.task_http.added, [])
        self.rt.owner.user.isLogin = True
        self.rt.owner.user.jwttoken = ""
        self.assertErr(self.api.search("x"), "NOT_LOGGED_IN")
        self.assertEqual(self.rt.req.calls, [])

    def test_bridge_closed_maps_to_stopping(self):
        api = McpTools(McpToolContext(FakeBridge(closed=True)))
        self.assertErr(api.search("x"), "MCP_STOPPING")

    def test_bridge_timeout_maps_to_timeout(self):
        api = McpTools(McpToolContext(TimeoutBridge()))
        self.assertErr(api.search("x"), "TIMEOUT")

    def test_bridge_closes_while_waiting_upstream(self):
        ctx = McpToolContext(self.bridge, upstream_timeout=5.0, cancel_timeout=0.2)
        api = McpTools(ctx)

        def responder(req, cb):
            self.bridge.closed = True  # 模拟服务停止：bridge.Close() 已发生
            return None

        self.rt.task_http.responder = responder
        began = time.monotonic()
        self.assertErr(api.search("x"), "MCP_STOPPING")
        self.assertLess(time.monotonic() - began, 2.0)


class ListCategoriesTest(McpToolsCase):
    def _category_raw(self):
        cat = Category("分类一")
        cat.id = "1"
        cat.slug = "cat1"
        cat.type = "type"
        cat.total = 12
        sub = Category("子一")
        sub.id = "11"
        sub.slug = "sub1"
        cat.sub_categories.append(sub)
        return {"st": 1001, "categoryList": [cat], "categoryTitle": {"标题A": ["x", "y"], "标题B": "z"}}

    def test_success_two_requests(self):
        def responder(req, cb):
            if req["kind"] == "category":
                return self._category_raw()
            if req["kind"] == "hot_tags":
                return {"st": 1001, "tags": ["标签1", {"name": "标签2"}, {"tag": "标签3"}]}
            return None

        self.rt.task_http.responder = responder
        data = self.assertOk(self.api.list_categories())
        self.assertEqual(self.rt.req.kinds(), ["category", "hot_tags"])
        self.assertEqual(self.rt.req.calls[0]["args"], ())
        self.assertEqual(self.rt.req.calls[1]["args"], ())
        self.assertEqual(data["categories"], [{
            "id": "1", "name": "分类一", "slug": "cat1", "type": "type", "total": 12,
            "sub_categories": [{"id": "11", "name": "子一", "slug": "sub1"}],
        }])
        self.assertEqual(data["hot_tags"], ["标签1", "标签2", "标签3"])
        self.assertEqual(data["blocks"], [{"title": "标题A", "content": ["x", "y"]},
                                           {"title": "标题B", "content": "z"}])

    def test_missing_hot_tags_and_blocks_tolerated(self):
        def responder(req, cb):
            if req["kind"] == "category":
                return {"st": 1001, "categoryList": [], "categoryTitle": {}}
            return {"st": 1001}

        self.rt.task_http.responder = responder
        data = self.assertOk(self.api.list_categories())
        self.assertEqual(data, {"categories": [], "hot_tags": [], "blocks": []})

    def test_upstream_error(self):
        self.reply({"st": 1002, "errorMsg": "分类挂了"})
        err = self.assertErr(self.api.list_categories(), "UPSTREAM_ERROR")
        self.assertEqual(err["message"], "分类挂了")

    def test_not_logged_in(self):
        self.rt.owner.user.isLogin = False
        self.assertErr(self.api.list_categories(), "NOT_LOGGED_IN")
        self.assertEqual(self.rt.req.calls, [])


class SearchCategoryTest(McpToolsCase):
    def test_success_and_request_args(self):
        self.reply({"st": 1001, "total": 5, "bookList": [make_search_book(0)]})
        data = self.assertOk(self.api.search_category("doujin", page=2, sort="mv_w"))
        self.assertEqual(data["total"], 5)
        self.assertEqual(data["page"], 2)
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["books"][0]["book_id"], "1000")
        call = self.rt.req.calls[-1]
        self.assertEqual(call["kind"], "search_category")
        self.assertEqual(call["args"], ("doujin",))
        self.assertEqual(call["kwargs"], {"page": 2, "sort": "mv_w"})

    def test_defaults(self):
        self.reply({"st": 1001, "total": 0, "bookList": []})
        self.assertOk(self.api.search_category())
        call = self.rt.req.calls[-1]
        self.assertEqual(call["args"], ("0",))
        self.assertEqual(call["kwargs"], {"page": 1, "sort": "mr"})

    def test_all_valid_sorts(self):
        self.reply({"st": 1001, "total": 0, "bookList": []})
        for sort in ("mr", "mv", "mv_m", "mv_w", "mv_t", "mp", "tf"):
            with self.subTest(sort=sort):
                self.assertOk(self.api.search_category("0", sort=sort))
                self.assertEqual(self.rt.req.calls[-1]["kwargs"]["sort"], sort)

    def test_invalid_arguments(self):
        bad = [
            (("",), {}), (("   ",), {}), ((None,), {}), ((123,), {}),
            (("0",), {"page": 0}), (("0",), {"page": "x"}),
            (("0",), {"sort": "bad"}), (("0",), {"sort": "mv_bad"}),
        ]
        for args, kwargs in bad:
            with self.subTest(args=args, kwargs=kwargs):
                self.assertErr(self.api.search_category(*args, **kwargs), "INVALID_ARGUMENT")
        self.assertEqual(self.rt.req.calls, [])

    def test_upstream_error(self):
        self.reply({"st": 1002, "message": "分类搜索失败"})
        err = self.assertErr(self.api.search_category("0"), "UPSTREAM_ERROR")
        self.assertEqual(err["message"], "分类搜索失败")


class GetBookTest(McpToolsCase):
    def test_success_full_mapping(self):
        self.reply({"st": 1001, "bookInfo": make_book_info(), "isFavorite": True})
        data = self.assertOk(self.api.get_book(" JM12345 "))
        self.assertEqual(self.rt.req.calls[-1]["kind"], "book_info")
        self.assertEqual(self.rt.req.calls[-1]["args"], ("12345",))
        self.assertEqual(data["book_id"], "12345")
        self.assertEqual(data["title"], "测试漫画")
        self.assertEqual(data["author_list"], ["作者甲", "作者乙"])
        self.assertEqual(data["likes"], 888)
        self.assertEqual(data["views"], 4321)
        self.assertEqual(data["add_time"], 1700000000)
        self.assertEqual(data["price"], 120)
        self.assertIs(data["purchased"], True)
        self.assertEqual(data["description"], "这是简介")
        self.assertEqual(data["comment_total"], 7)
        self.assertIs(data["is_favorite"], True)
        self.assertEqual(data["cover_url"], "/media/albums/12345_3x4.jpg")
        self.assertEqual(data["series_id"], "999")
        self.assertEqual(data["tags"], ["标签一", "标签二"])
        self.assertEqual(data["works"], ["作品X"])
        self.assertEqual(data["actors"], ["演员Y"])
        self.assertEqual(data["related"], [{"book_id": "67890", "title": "相关漫画",
                                             "author": "作者丙", "cover_url": "/media/albums/67890_3x4.jpg"}])
        self.assertEqual(data["total_chapters"], 3)
        self.assertIs(data["single_chapter"], False)
        self.assertEqual(data["chapters"], [
            {"index": 0, "number": 1, "eps_id": "eps0", "name": "章节0", "title": "第1话 章节0", "sort": 10},
            {"index": 1, "number": 2, "eps_id": "eps1", "name": "章节1", "title": "第2话 章节1", "sort": 11},
            {"index": 2, "number": 3, "eps_id": "eps2", "name": "章节2", "title": "第3话 章节2", "sort": 12},
        ])

    def test_single_chapter_flag(self):
        self.reply({"st": 1001, "bookInfo": make_book_info(book_id="999", chapters=1, single=True)})
        data = self.assertOk(self.api.get_book(999))
        self.assertIs(data["single_chapter"], True)
        self.assertEqual(data["total_chapters"], 1)
        self.assertEqual(data["chapters"][0]["eps_id"], "999")
        self.assertEqual(data["chapters"][0]["number"], 1)

    def test_invalid_book_id(self):
        for value in ("abc", "", "JM", None, True, 1.5):
            with self.subTest(value=value):
                self.assertErr(self.api.get_book(value), "INVALID_ARGUMENT")
        self.assertEqual(self.rt.req.calls, [])

    def test_upstream_error(self):
        self.reply({"st": 1002, "errorMsg": "本子不存在"})
        err = self.assertErr(self.api.get_book(12345), "UPSTREAM_ERROR")
        self.assertEqual(err["message"], "本子不存在")
        self.assertEqual(err["upstream_status"], 1002)

    def test_missing_book_info_raises_upstream_error(self):
        self.reply({"st": 1001})
        self.assertErr(self.api.get_book(12345), "UPSTREAM_ERROR")

    def test_missing_fields_no_crash(self):
        self.reply({"st": 1001, "bookInfo": BookInfo()})
        data = self.assertOk(self.api.get_book(12345))
        self.assertEqual(data["book_id"], "12345")
        self.assertEqual(data["title"], "")
        self.assertEqual(data["total_chapters"], 0)
        self.assertIs(data["single_chapter"], False)
        self.assertEqual(data["chapters"], [])
        self.assertEqual(data["related"], [])
        self.assertEqual(data["author_list"], [])
        for key in ("likes", "views", "add_time", "price", "comment_total"):
            self.assertEqual(data[key], 0)


class GetBookCommentsTest(McpToolsCase):
    def test_success_and_request_args(self):
        self.reply({"st": 1001, "total": 42, "commentList": [make_comment("c1")]})
        data = self.assertOk(self.api.get_book_comments("JM12345", page=2, mode="chat"))
        call = self.rt.req.calls[-1]
        self.assertEqual(call["kind"], "comments")
        self.assertEqual(call["kwargs"], {"bookId": "12345", "page": "2", "readMode": "chat"})
        self.assertEqual(data["book_id"], "12345")
        self.assertEqual(data["page"], 2)
        self.assertEqual(data["mode"], "chat")
        self.assertEqual(data["total"], 42)
        self.assertEqual(data["count"], 1)
        c = data["comments"][0]
        self.assertEqual(c["id"], "c1")
        self.assertEqual(c["uid"], "77")
        self.assertEqual(c["name"], "评论者")
        self.assertEqual(c["level"], 5)
        self.assertEqual(c["level_name"], "Lv.5")
        self.assertEqual(c["content"], "好看")
        self.assertEqual(c["likes"], 3)
        self.assertEqual(c["date"], "2026-01-02")
        self.assertEqual(c["link_book_id"], "12345")
        self.assertEqual(c["link_book_name"], "测试漫画")
        self.assertEqual(c["head_url"], "/media/users/a.jpg")
        self.assertEqual(len(c["replies"]), 1)
        reply = c["replies"][0]
        self.assertEqual(reply["id"], "c1-r1")
        self.assertEqual(reply["name"], "回复者")
        self.assertEqual(reply["content"], "回复内容")
        self.assertEqual(reply["replies"], [])

    def test_defaults_and_modes(self):
        self.reply({"st": 1001, "total": 0, "commentList": []})
        for mode in ("all", "manhua", "chat"):
            with self.subTest(mode=mode):
                data = self.assertOk(self.api.get_book_comments(12345, mode=mode))
                self.assertEqual(data["page"], 1)
                self.assertEqual(data["mode"], mode)
                call = self.rt.req.calls[-1]
                self.assertEqual(call["kwargs"], {"bookId": "12345", "page": "1", "readMode": mode})
        self.assertEqual(data["comments"], [])
        self.assertEqual(data["count"], 0)

    def test_invalid_arguments(self):
        bad = [
            (("abc",), {}), (("",), {}),
            ((12345,), {"page": 0}), ((12345,), {"page": "x"}),
            ((12345,), {"mode": "bad"}), ((12345,), {"mode": None}),
        ]
        for args, kwargs in bad:
            with self.subTest(args=args, kwargs=kwargs):
                self.assertErr(self.api.get_book_comments(*args, **kwargs), "INVALID_ARGUMENT")
        self.assertEqual(self.rt.req.calls, [])

    def test_upstream_error(self):
        self.reply({"st": 1002, "message": "评论失败"})
        self.assertErr(self.api.get_book_comments(12345), "UPSTREAM_ERROR")


class StartDownloadTest(McpToolsCase):
    def _prepare(self, chapters=3, save_path="/downloads/jm"):
        set_setting("SavePath", save_path)
        self.book = make_book_info(chapters=chapters)
        self.reply({"st": 1001, "bookInfo": self.book, "isFavorite": False})
        return self.rt.owner.downloadView

    def test_all_chapters(self):
        view = self._prepare()
        data = self.assertOk(self.api.start_download("JM12345"))
        self.assertEqual(data["book_id"], "12345")
        self.assertEqual(data["title"], "测试漫画")
        self.assertEqual(data["total_chapters"], 3)
        self.assertEqual(data["chapters_requested"], [0, 1, 2])
        self.assertEqual(data["chapters_in_task"], [0, 1, 2])
        self.assertEqual(data["state"], "queued")
        self.assertEqual(data["message"], "已加入下载队列，最多约1秒后开始；用 get_downloads 看进度")
        self.assertEqual(view.add_calls, [("12345", [0, 1, 2], False)])
        self.assertEqual(self.rt.req.kinds(), ["book_info"])
        self.assertEqual(self.rt.req.calls[0]["args"], ("12345",))

    def test_selected_chapters_dedupe_preserve_order(self):
        view = self._prepare()
        data = self.assertOk(self.api.start_download(12345, [2, 1, 2]))
        self.assertEqual(data["chapters_requested"], [2, 1])
        self.assertEqual(data["chapters_in_task"], [1, 2])
        self.assertEqual(view.add_calls, [("12345", [2, 1], False)])

    def test_chapters_in_task_reflects_merged_task(self):
        view = self._prepare()
        view.downloadDict["12345"] = SimpleNamespace(bookId="12345", epsIds=[0], epsInfo={})
        data = self.assertOk(self.api.start_download(12345, [2]))
        self.assertEqual(data["chapters_requested"], [2])
        self.assertEqual(data["chapters_in_task"], [0, 2])
        self.assertEqual(view.add_calls, [("12345", [2], False)])

    def test_invalid_chapter_values(self):
        view = self._prepare()
        for chapters in (["1"], [1.0], [True], [None], [2, "x"]):
            with self.subTest(chapters=chapters):
                self.assertErr(self.api.start_download(12345, chapters), "INVALID_ARGUMENT")
        self.assertEqual(view.add_calls, [])
        # 这些在发请求前就被参数校验拦下
        self.assertEqual(self.rt.task_http.added, [])
        for chapters in ([], "0", 2, True):
            with self.subTest(chapters=chapters):
                self.assertErr(self.api.start_download(12345, chapters), "INVALID_ARGUMENT")
        self.assertEqual(self.rt.task_http.added, [])

    def test_out_of_range_chapter_lists_available(self):
        view = self._prepare()
        err = self.assertErr(self.api.start_download(12345, [3]), "INVALID_ARGUMENT")
        self.assertIn("可用 key", err["message"])
        self.assertIn("0", err["message"])
        self.assertIn("2", err["message"])
        self.assertEqual(view.add_calls, [])
        self.assertEqual(self.rt.req.kinds(), ["book_info"])  # 已取过书信息，但未 AddDownload

    def test_not_logged_in(self):
        view = self._prepare()
        self.rt.owner.user.isLogin = False
        self.assertErr(self.api.start_download(12345), "NOT_LOGGED_IN")
        self.assertEqual(view.add_calls, [])
        self.assertEqual(self.rt.req.calls, [])
        self.assertEqual(self.rt.task_http.added, [])

    def test_save_path_missing(self):
        view = self._prepare(save_path="")
        err = self.assertErr(self.api.start_download(12345), "NOT_CONFIGURED")
        self.assertIn("下载目录", err["message"])
        self.assertEqual(view.add_calls, [])
        self.assertEqual(self.rt.req.calls, [])  # preflight 在发请求前失败

    def test_upstream_error_no_add(self):
        view = self._prepare()
        self.reply({"st": 1002, "errorMsg": "书取不到"})
        self.assertErr(self.api.start_download(12345), "UPSTREAM_ERROR")
        self.assertEqual(view.add_calls, [])

    def test_add_download_not_true(self):
        view = self._prepare()
        view.add_result = None
        self.assertErr(self.api.start_download(12345), "INTERNAL_ERROR")
        self.assertEqual(len(view.add_calls), 1)
        view.add_result = False
        self.assertErr(self.api.start_download(12345), "INTERNAL_ERROR")

    def test_add_download_exception(self):
        view = self._prepare()
        view.add_exception = RuntimeError("add boom")
        err = self.assertErr(self.api.start_download(12345), "INTERNAL_ERROR")
        self.assertIn("add boom", err["message"])

    def test_book_without_chapters(self):
        view = self._prepare(chapters=0)
        self.assertErr(self.api.start_download(12345), "INVALID_ARGUMENT")
        self.assertEqual(view.add_calls, [])

    def test_invalid_book_id_before_network(self):
        view = self._prepare()
        self.assertErr(self.api.start_download("abc"), "INVALID_ARGUMENT")
        self.assertEqual(self.rt.task_http.added, [])
        self.assertEqual(view.add_calls, [])


class GetDownloadsTest(McpToolsCase):
    def _setup_tasks(self):
        view = self.rt.owner.downloadView
        task1 = make_download_task("12345", "测试漫画", DownloadItem.Downloading, DownloadItem.Converting)
        task2 = make_download_task("67890", "暂停的漫画", DownloadItem.Pause, DownloadItem.Pause)
        task3 = make_download_task("55555", "等待的漫画", DownloadItem.Waiting, DownloadItem.Pause)
        view.downloadDict = {"12345": task1, "67890": task2, "55555": task3}
        view.downloadingList = [task1]
        view.downloadList = [task3]
        view.convertList = []
        view.convertingList = []
        return view, task1, task2, task3

    def test_snapshot_fields(self):
        view, task1, _, _ = self._setup_tasks()
        data = self.assertOk(self.api.get_downloads())
        self.assertEqual(data["total"], 3)
        self.assertEqual(data["active_count"], 2)
        self.assertEqual(len(data["tasks"]), 3)
        snap = data["tasks"][0]
        self.assertEqual(snap["book_id"], "12345")
        self.assertEqual(snap["title"], "测试漫画")
        self.assertEqual(snap["author"], "作者甲")
        self.assertEqual(snap["status"], DownloadItem.Downloading)
        self.assertEqual(snap["status_text"], "正在下载")
        self.assertEqual(snap["convert_status"], DownloadItem.Converting)
        self.assertEqual(snap["convert_status_text"], "转换中")
        self.assertEqual(snap["progress"], {"cur_pic": 5, "max_pic": 10, "cur_eps": 0, "eps_count": 2})
        self.assertEqual(snap["speed"], 1234)
        self.assertEqual(snap["save_path"], "/save/12345")
        self.assertEqual(snap["convert_path"], "/conv/12345")
        self.assertEqual(snap["tick"], 1700000100)
        self.assertEqual(snap["chapters"], [
            {"index": 0, "eps_title": "第1话", "pic_cnt": 10, "downloaded_pics": 5,
             "converted_pics": 2, "download_complete": False, "convert_complete": False},
            {"index": 1, "eps_title": "第2话", "pic_cnt": 20, "downloaded_pics": 20,
             "converted_pics": 20, "download_complete": True, "convert_complete": True},
        ])
        self.assertEqual(data["tasks"][1]["status_text"], "暂停")
        self.assertEqual(data["tasks"][2]["status_text"], "等待中")

    def test_success_task_progress_uses_totals(self):
        view = self.rt.owner.downloadView
        task = make_download_task("12345", "完成的漫画", DownloadItem.Success, DownloadItem.ConvertSuccess)
        view.downloadDict = {"12345": task}
        data = self.assertOk(self.api.get_downloads())
        snap = data["tasks"][0]
        self.assertEqual(snap["progress"], {"cur_pic": 10, "max_pic": 10, "cur_eps": 2, "eps_count": 2})
        self.assertEqual(snap["status_text"], "下载完成")
        self.assertEqual(snap["convert_status_text"], "转换成功")
        self.assertEqual(data["active_count"], 0)

    def test_active_only_and_counts(self):
        self._setup_tasks()
        data = self.assertOk(self.api.get_downloads(active_only=True))
        self.assertEqual([t["book_id"] for t in data["tasks"]], ["12345", "55555"])
        self.assertEqual(data["total"], 2)
        self.assertEqual(data["active_count"], 2)
        # 把 67890 放进 convertList 也视为活动
        view = self.rt.owner.downloadView
        view.convertList = [view.downloadDict["67890"]]
        data = self.assertOk(self.api.get_downloads(active_only=True))
        self.assertEqual(data["total"], 3)
        self.assertEqual(data["active_count"], 3)

    def test_book_filter(self):
        self._setup_tasks()
        data = self.assertOk(self.api.get_downloads("JM12345"))
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["active_count"], 1)
        self.assertEqual([t["book_id"] for t in data["tasks"]], ["12345"])
        data = self.assertOk(self.api.get_downloads(67890))
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["active_count"], 0)
        data = self.assertOk(self.api.get_downloads("99999"))
        self.assertEqual(data, {"total": 0, "active_count": 0, "tasks": []})

    def test_invalid_arguments(self):
        self.assertErr(self.api.get_downloads("abc"), "INVALID_ARGUMENT")
        self.assertErr(self.api.get_downloads(active_only="yes"), "INVALID_ARGUMENT")
        self.assertErr(self.api.get_downloads(active_only=1), "INVALID_ARGUMENT")
        self.assertErr(self.api.get_downloads(book_id=True), "INVALID_ARGUMENT")

    def test_missing_download_view_returns_empty(self):
        self.rt.owner.downloadView = None
        data = self.assertOk(self.api.get_downloads())
        self.assertEqual(data, {"total": 0, "active_count": 0, "tasks": []})

    def test_works_when_logged_out(self):
        self.rt.owner.user.isLogin = False
        self._setup_tasks()
        data = self.assertOk(self.api.get_downloads())
        self.assertEqual(data["total"], 3)


class ListLocalLibraryTest(McpToolsCase):
    def test_empty(self):
        data = self.assertOk(self.api.list_local_library())
        self.assertEqual(data, {"count": 0, "books": []})
        self.assertEqual(self.rt.owner.localReadView.db.load_count, 1)

    def test_snapshot_and_keyword_filter(self):
        books = {"lb1": make_local_book("lb1", "Alpha Book"), "lb2": make_local_book("lb2", "Beta Story")}
        self.rt.owner.localReadView = SimpleNamespace(db=FakeLocalDb(books))
        data = self.assertOk(self.api.list_local_library())
        self.assertEqual(data["count"], 2)
        b = data["books"][0]
        self.assertEqual(b, {
            "id": "lb1", "main_id": "lb1", "title": "Alpha Book", "path": "/lib/lb1",
            "cover": "/lib/cover.jpg", "is_zip": True, "is_waifu2x": True, "eps_id": 1,
            "last_index": 4, "last_eps_id": 1, "add_time": 1700000001, "last_read_time": 1700000002,
            "pic_cnt": 5, "sum_pic_cnt": 35,
            "chapters": [
                {"id": "lb1-0", "eps_id": 0, "title": "第1话", "path": "/lib/a/0", "pic_cnt": 10, "last_index": 3},
                {"id": "lb1-1", "eps_id": 1, "title": "第2话", "path": "/lib/a/1", "pic_cnt": 20, "last_index": 0},
            ],
        })
        data = self.assertOk(self.api.list_local_library(keyword="  ALPHA  "))
        self.assertEqual([x["id"] for x in data["books"]], ["lb1"])
        self.assertEqual(data["count"], 1)
        data = self.assertOk(self.api.list_local_library(keyword="story"))
        self.assertEqual([x["id"] for x in data["books"]], ["lb2"])
        data = self.assertOk(self.api.list_local_library(keyword="no-such"))
        self.assertEqual(data, {"count": 0, "books": []})
        data = self.assertOk(self.api.list_local_library(keyword=""))
        self.assertEqual(data["count"], 2)

    def test_invalid_keyword(self):
        for value in (123, True, ["x"]):
            with self.subTest(value=value):
                self.assertErr(self.api.list_local_library(value), "INVALID_ARGUMENT")

    def test_db_error_maps_internal(self):
        self.rt.owner.localReadView = SimpleNamespace(db=FakeLocalDb(error=RuntimeError("db gone")))
        err = self.assertErr(self.api.list_local_library(), "INTERNAL_ERROR")
        self.assertIn("db gone", err["message"])

    def test_fallback_to_local_read_db_when_view_missing(self):
        fake_db = FakeLocalDb({"lb1": make_local_book("lb1", "Fallback Book")})
        self.rt.owner.localReadView = SimpleNamespace(db=None)
        with mock.patch("view.tool.local_read_db.LocalReadDb", return_value=fake_db):
            data = self.assertOk(self.api.list_local_library())
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["books"][0]["title"], "Fallback Book")
        self.assertEqual(fake_db.load_count, 1)

    def test_works_when_logged_out(self):
        self.rt.owner.user.isLogin = False
        data = self.assertOk(self.api.list_local_library())
        self.assertEqual(data["count"], 0)


class GetSettingsTest(McpToolsCase):
    def test_all_whitelist_default(self):
        set_setting("SavePath", "/my/save")
        data = self.assertOk(self.api.get_settings())
        self.assertEqual(list(data["settings"].keys()), list(SETTINGS_WHITELIST))
        self.assertEqual(data["available_keys"], list(SETTINGS_WHITELIST))
        self.assertEqual(data["settings"]["SavePath"], "/my/save")
        self.assertEqual(data["settings"]["Language"], Setting.Language.value)
        self.assertEqual(set(data["paths"].keys()),
                         {"save_path", "config_path", "state_path", "data_path", "cache_path", "log_path"})
        self.assertEqual(data["paths"]["save_path"], "/my/save")
        self.assertTrue(all(isinstance(v, str) for v in data["paths"].values()))

    def test_selected_keys(self):
        set_setting("SavePath", "/my/save")
        set_setting("Language", 2)
        data = self.assertOk(self.api.get_settings(["Language", "SavePath"]))
        self.assertEqual(list(data["settings"].keys()), ["Language", "SavePath"])
        self.assertEqual(data["settings"]["Language"], 2)
        self.assertEqual(data["settings"]["SavePath"], "/my/save")
        data = self.assertOk(self.api.get_settings([]))
        self.assertEqual(data["settings"], {})
        self.assertEqual(data["available_keys"], list(SETTINGS_WHITELIST))
        data = self.assertOk(self.api.get_settings(["SavePath", "SavePath"]))
        self.assertEqual(list(data["settings"].keys()), ["SavePath"])

    def test_unknown_or_invalid_keys(self):
        for keys in (["Password"], ["McpToken"], ["UserId"], ["HttpProxy"], ["Sock5Proxy"], ["Nope"]):
            with self.subTest(keys=keys):
                err = self.assertErr(self.api.get_settings(keys), "INVALID_ARGUMENT")
                self.assertIn(keys[0], err["message"])
        for keys in ("SavePath", 123, [1], [""], [None]):
            with self.subTest(keys=keys):
                self.assertErr(self.api.get_settings(keys), "INVALID_ARGUMENT")

    def test_sensitive_values_never_leak(self):
        set_setting("Password", "pw-secret-123")
        set_setting("UserId", "user-secret-456")
        set_setting("McpToken", "mcp-secret-789")
        set_setting("HttpProxy", "http://proxy-secret:8080")
        set_setting("Sock5Proxy", "socks5://sock-secret:1080")
        env = self.api.get_settings()
        data = self.assertOk(env)
        text = json.dumps(env, ensure_ascii=False)
        for secret in ("pw-secret-123", "user-secret-456", "mcp-secret-789",
                       "proxy-secret", "sock-secret"):
            self.assertNotIn(secret, text)
        for forbidden in ("Password", "UserId", "McpToken", "HttpProxy", "Sock5Proxy", "IsHttpProxy"):
            self.assertNotIn(forbidden, data["settings"])
            self.assertNotIn(forbidden, data["available_keys"])

    def test_works_when_logged_out(self):
        self.rt.owner.user.isLogin = False
        self.assertOk(self.api.get_settings(["SavePath"]))
        self.assertOk(self.api.get_status())
        self.assertOk(self.api.get_downloads())
        self.assertOk(self.api.list_local_library())


class RegistryAndDescriptionsTest(unittest.TestCase):
    def test_ten_descriptions_exist_and_short(self):
        expected = ["get_status", "search", "list_categories", "search_category", "get_book",
                    "get_book_comments", "start_download", "get_downloads", "list_local_library", "get_settings"]
        self.assertEqual(sorted(DESCRIPTIONS.keys()), sorted(expected))
        for name, description in DESCRIPTIONS.items():
            self.assertTrue(description.startswith(("查看", "搜索", "列出", "按分类", "发起", "读取")), name)
            self.assertLessEqual(len(description), 160, name)

    def test_mcp_tools_exposes_all_methods(self):
        for name in ("get_status", "search", "list_categories", "search_category", "get_book",
                     "get_book_comments", "start_download", "get_downloads", "list_local_library", "get_settings"):
            self.assertTrue(callable(getattr(McpTools, name, None)), name)


class RealBridgeIntegrationTest(McpToolsCase):
    def test_search_registers_task_http_on_main_thread(self):
        bridge = McpBridge()
        self.addCleanup(bridge.Close)
        ctx = McpToolContext(bridge, upstream_timeout=5.0, register_timeout=5.0)
        api = McpTools(ctx)
        self.rt.task_http.responder = lambda req, cb: {"st": 1001, "total": 1,
                                                      "bookList": [make_search_book(0)]}
        holder = {}

        def worker():
            holder["result"] = api.search("hello")

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        deadline = time.monotonic() + 5.0
        while thread.is_alive() and time.monotonic() < deadline:
            QCoreApplication.processEvents()
            time.sleep(0.003)
        self.assertFalse(thread.is_alive(), "worker 未在超时内完成")
        data = self.assertOk(holder["result"])
        self.assertEqual(data["count"], 1)
        self.assertEqual(len(self.rt.task_http.added), 1)
        self.assertEqual(self.rt.task_http.added[0]["thread"], MAIN_TID)  # TaskHttp 在主线程登记
        self.assertEqual(self.rt.task_http.cancelled, [])

    def test_get_status_runs_on_main_thread(self):
        bridge = McpBridge()
        self.addCleanup(bridge.Close)
        api = McpTools(McpToolContext(bridge))
        holder = {}
        thread = threading.Thread(target=lambda: holder.setdefault("result", api.get_status()), daemon=True)
        thread.start()
        deadline = time.monotonic() + 5.0
        while thread.is_alive() and time.monotonic() < deadline:
            QCoreApplication.processEvents()
            time.sleep(0.003)
        self.assertFalse(thread.is_alive())
        data = self.assertOk(holder["result"])
        self.assertEqual(data["user_name"], "tester")


if __name__ == "__main__":
    unittest.main()
