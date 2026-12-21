# -*- coding: utf-8 -*-
"""R1 回归测试：批量“获取信息”有限轮次自动重试 + 设置页重试次数。

只使用标准库 unittest + 仓库已有 PySide6；不联网、不读写真实配置/真实 BookMgr。
运行（仓库根目录）：
    $env:QT_QPA_PLATFORM='offscreen'; .\.venv\Scripts\python.exe -m unittest discover -s tests -v
"""
import logging
import contextlib
import io
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from PySide6.QtCore import QCoreApplication, QSettings
from PySide6.QtWidgets import QApplication, QFrame, QSpinBox

APP = QApplication.instance() or QApplication([])

# 测试里会刻意触发非法配置/异常路径的日志；挂空 handler 避免刷屏（不影响行为）
logging.getLogger().addHandler(logging.NullHandler())

from config.setting import Setting
from qt_owner import QtOwner
from tools.book import BookEps, BookInfo, BookMgr
from tools.status import Status
from tools.str import Str
from view import download as _download_pkg  # noqa: F401
from view.download import download_some_view
from view.download.download_some_view import (
    INFO_RETRY_DEFAULT,
    INFO_RETRY_INTERVAL_STEP_MS,
    INFO_RETRY_MAX,
    INFO_RETRY_MIN,
    DownloadSomeView,
)
from view.setting.setting_view import SettingView

Str.Reload()

# 测试里把重试间隔基准调小，避免真的等 1s/2s；生产默认 1000ms 由单独用例验证
TEST_STEP_MS = 15


def wait_until(predicate, timeout=3.0, interval=0.005):
    """处理 Qt 事件直到 predicate 成立或超时。"""
    deadline = time.monotonic() + timeout
    while True:
        QCoreApplication.processEvents()
        if predicate():
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(interval)


def wait_ms(ms):
    deadline = time.monotonic() + ms / 1000.0
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        time.sleep(0.002)


class FakeRequest:
    """记录一次被视图发出的“获取信息”请求；测试手动回包模拟超时/成功等。"""

    def __init__(self, bookId, req, callBack, backParam, cleanFlag=""):
        self.bookId = str(bookId)
        self.req = req
        self.callBack = callBack
        self.backParam = backParam
        self.cleanFlag = cleanFlag

    def respond(self, raw):
        self.callBack(raw, self.backParam)


class FakeHttp:
    """替换视图实例的 AddHttpTask：记录请求，不触碰 Server / 网络。"""

    def __init__(self, view):
        self.view = view
        self.requests = []
        self._orig = view.AddHttpTask
        view.AddHttpTask = self._AddFake

    def _AddFake(self, req, callBack=None, backParam=None, cleanFlag=""):
        bookId = getattr(req, "bookId", "")
        self.requests.append(FakeRequest(bookId, req, callBack, backParam, cleanFlag or ""))
        return None

    def bookIds(self):
        return [r.bookId for r in self.requests]

    def find(self, bookId, start=0):
        for req in self.requests[start:]:
            if req.bookId == str(bookId):
                return req
        return None


class RetryTestBase(unittest.TestCase):
    STEP_OVERRIDE = TEST_STEP_MS

    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-r1-test-")
        self._cfgPatcher = mock.patch.object(Setting, "GetConfigPath", return_value=self.tmpDir)
        self._cfgPatcher.start()
        # 临时配置目录里没有 config.ini：全部设置回到默认值，并给每个 SettingValue 填上 name
        Setting.InitLoadSetting()
        self._oldStep = download_some_view.INFO_RETRY_INTERVAL_STEP_MS
        if self.STEP_OVERRIDE is not None:
            download_some_view.INFO_RETRY_INTERVAL_STEP_MS = self.STEP_OVERRIDE
        self._bookMgr = BookMgr()
        self._oldBooks = self._bookMgr.books
        self._bookMgr.books = {}
        Str.Reload()
        self._views = []
        self.view = self.make_view()
        self.fake = FakeHttp(self.view)

    def tearDown(self):
        for v in self._views:
            try:
                v._CancelLoadTasks()
                v.close()
                v.deleteLater()
            except Exception:
                pass
        QCoreApplication.processEvents()
        download_some_view.INFO_RETRY_INTERVAL_STEP_MS = self._oldStep
        self._bookMgr.books = self._oldBooks
        self._cfgPatcher.stop()
        setting = Setting.GetInfoRetryCount
        setting._value = setting.defaultV
        setting.setV = setting.defaultV
        setting.autoValue = 0
        shutil.rmtree(self.tmpDir, ignore_errors=True)

    # ---------- 辅助 ----------
    def make_view(self):
        # DownloadSomeView.__init__ 里有调试用 print(self.width())，测试里静音
        with contextlib.redirect_stdout(io.StringIO()):
            v = DownloadSomeView()
        self._views.append(v)
        return v

    def spy_retry_delays(self, view):
        """记录 _StartRetryTimer 实际申请到的等待毫秒数（仍真实启动定时器）。"""
        delays = []
        orig = view._StartRetryTimer

        def wrapper(delayMs):
            delays.append(delayMs)
            orig(delayMs)

        view._StartRetryTimer = wrapper
        return delays

    def add_book(self, bookId, title=None, epsCount=2):
        bookId = str(bookId)
        info = BookInfo()
        info.baseInfo.bookId = bookId
        info.baseInfo.title = title if title is not None else "书名{}".format(bookId)
        for i in range(epsCount):
            eps = BookEps()
            eps.index = i
            eps.epsId = "{}-{}".format(bookId, i)
            eps.title = "第{}话".format(i + 1)
            info.pageInfo.epsInfo[i] = eps
        BookMgr().books[bookId] = info
        return info

    def start_books(self, view, ids):
        """逐本加入以固定行序，再点“获取信息”的起点（Start）。"""
        for bookId in ids:
            view.AddBookInfo([str(bookId)])
        view.Start()

    def respond_ok(self, req, epsCount=2, title=None):
        self.add_book(req.bookId, title=title, epsCount=epsCount)
        req.respond({"st": Status.Ok})

    def cell(self, view, bookId, col):
        item = view.allBookInfo[str(bookId)]
        return view.tableWidget.item(item.rowCount, col).text()

    def assert_enabled(self, view, expected):
        for btn in (view.inputButton, view.outputButton, view.loadInfoButton,
                    view.downButton, view.nasButton, view.cleanButton):
            self.assertEqual(btn.isEnabled(), expected,
                             "button {} enabled != {}".format(btn.objectName(), expected))


class DownloadSomeRetryTest(RetryTestBase):
    def test_first_round_all_success_no_retry(self):
        view, fake = self.view, self.fake
        self.start_books(view, ["101", "102"])
        self.assertEqual(fake.bookIds(), ["101", "102"])
        self.assertEqual(view.totalLabel.text(), "(0/2)")
        self.assert_enabled(view, False)
        self.assertFalse(view._retryTimer.isActive())

        self.respond_ok(fake.requests[0], epsCount=2, title="作品101")
        self.assertEqual(self.cell(view, "101", 1), "作品101")
        self.assertEqual(self.cell(view, "101", 2), "2")
        self.assertEqual(self.cell(view, "101", 3), Str.GetStr(Str.Ok))
        self.assertEqual(view.totalLabel.text(), "(1/2)")
        self.assert_enabled(view, False)

        self.respond_ok(fake.requests[1], epsCount=3, title="作品102")
        self.assertEqual(self.cell(view, "102", 1), "作品102")
        self.assertEqual(self.cell(view, "102", 2), "3")
        self.assertEqual(self.cell(view, "102", 3), Str.GetStr(Str.Ok))
        self.assertEqual(view.totalLabel.text(), "(2/2)")
        self.assert_enabled(view, True)
        self.assertEqual(view.completeNum, 0)
        self.assertFalse(view._retryTimer.isActive())

        # 超过重试间隔也不应有任何额外请求 / 状态变化
        wait_ms(TEST_STEP_MS * 4)
        self.assertEqual(fake.bookIds(), ["101", "102"])
        self.assertEqual(view.totalLabel.text(), "(2/2)")
        for bookId in ("101", "102"):
            self.assertEqual(self.cell(view, bookId, 3), Str.GetStr(Str.Ok))
        self.assert_enabled(view, True)

    def test_first_round_three_concurrent_requests(self):
        view, fake = self.view, self.fake
        ids = ["111", "112", "113", "114", "115"]
        self.start_books(view, ids)
        # 首轮恰好 3 并发，其余排队
        self.assertEqual(fake.bookIds(), ["111", "112", "113"])
        self.assertEqual(view.loadingBook, ["114", "115"])
        self.assertEqual(view.completeNum, 5)
        self.assertEqual(view.totalLabel.text(), "(0/5)")

        # 任一回包后立刻补位
        self.respond_ok(fake.requests[0], title="作品111")
        self.assertEqual(fake.bookIds(), ["111", "112", "113", "114"])
        self.assertEqual(view.totalLabel.text(), "(1/5)")
        self.assert_enabled(view, False)

        self.respond_ok(fake.requests[1], title="作品112")
        self.assertEqual(fake.bookIds(), ["111", "112", "113", "114", "115"])
        self.assertEqual(view.totalLabel.text(), "(2/5)")

        # 113/114/115 在途，不应再补位
        self.respond_ok(fake.requests[2], title="作品113")
        self.assertEqual(len(fake.requests), 5)
        self.assertEqual(view.totalLabel.text(), "(3/5)")
        self.assert_enabled(view, False)

        self.respond_ok(fake.requests[3], title="作品114")
        self.assertEqual(view.totalLabel.text(), "(4/5)")
        self.assert_enabled(view, False)
        self.respond_ok(fake.requests[4], title="作品115")
        self.assertEqual(view.totalLabel.text(), "(5/5)")
        self.assert_enabled(view, True)
        self.assertEqual(view.completeNum, 0)

        wait_ms(TEST_STEP_MS * 3)
        self.assertEqual(fake.bookIds(), ids)
        self.assertFalse(view._retryTimer.isActive())

    def test_temporary_failure_then_retry_success(self):
        view, fake = self.view, self.fake
        delays = self.spy_retry_delays(view)
        self.start_books(view, ["201"])
        req1 = fake.requests[0]
        req1.respond({"st": Status.TimeOut})

        # 失败后进入重试等待：状态列“正在重试 (1/2)”，按钮保持禁用，等待 1 * step
        self.assertEqual(self.cell(view, "201", 1), "")
        self.assertEqual(self.cell(view, "201", 2), "")
        self.assertEqual(self.cell(view, "201", 3), "正在重试 (1/2)")
        self.assertEqual(view.totalLabel.text(), "(0/1)")
        self.assert_enabled(view, False)
        self.assertEqual(view.completeNum, 1)
        self.assertEqual(delays, [TEST_STEP_MS])
        self.assertTrue(view._retryTimer.isActive())
        self.assertEqual(len(fake.requests), 1)

        # 到点后只重发失败项；进行中仍显示重试状态
        self.assertTrue(wait_until(lambda: len(fake.requests) == 2))
        self.assertEqual(fake.requests[1].bookId, "201")
        self.assertEqual(self.cell(view, "201", 3), "正在重试 (1/2)")
        self.assertEqual(view.totalLabel.text(), "(0/1)")
        self.assert_enabled(view, False)
        self.assertFalse(view._retryTimer.isActive())

        # 第 1 次重试成功：更新 title/epsLen，不再重试，按钮恢复
        self.respond_ok(fake.requests[1], epsCount=4, title="重试成功201")
        self.assertEqual(self.cell(view, "201", 1), "重试成功201")
        self.assertEqual(self.cell(view, "201", 2), "4")
        self.assertEqual(self.cell(view, "201", 3), Str.GetStr(Str.Ok))
        self.assertEqual(view.totalLabel.text(), "(1/1)")
        self.assert_enabled(view, True)
        self.assertEqual(view.completeNum, 0)
        self.assertFalse(view._retryTimer.isActive())

        wait_ms(TEST_STEP_MS * 4)
        self.assertEqual(len(fake.requests), 2)
        self.assertEqual(delays, [TEST_STEP_MS])
        self.assertEqual(self.cell(view, "201", 3), Str.GetStr(Str.Ok))

    def test_book_mgr_local_hit_needs_no_request(self):
        view, fake = self.view, self.fake
        self.add_book("981", title="本地书981", epsCount=2)
        self.add_book("982", title="本地书982", epsCount=4)
        self.start_books(view, ["981", "982"])
        self.assertEqual(len(fake.requests), 0)
        self.assertEqual(self.cell(view, "981", 1), "本地书981")
        self.assertEqual(self.cell(view, "981", 2), "2")
        self.assertEqual(self.cell(view, "981", 3), Str.GetStr(Str.Ok))
        self.assertEqual(self.cell(view, "982", 1), "本地书982")
        self.assertEqual(self.cell(view, "982", 2), "4")
        self.assertEqual(self.cell(view, "982", 3), Str.GetStr(Str.Ok))
        self.assertEqual(view.totalLabel.text(), "(2/2)")
        self.assert_enabled(view, True)
        self.assertEqual(view.completeNum, 0)
        self.assertFalse(view._retryTimer.isActive())

    def test_retry_exhausted_after_default_two_rounds(self):
        view, fake = self.view, self.fake
        delays = self.spy_retry_delays(view)
        self.start_books(view, ["301"])
        self.assertEqual(INFO_RETRY_DEFAULT, 2)
        self.assertEqual(Setting.GetInfoRetryCount.value, 2)

        # 首次尝试失败 → 等 1 * step
        fake.requests[0].respond({"st": Status.TimeOut})
        self.assertEqual(self.cell(view, "301", 3), "正在重试 (1/2)")
        self.assertEqual(delays, [TEST_STEP_MS])
        self.assertTrue(view._retryTimer.isActive())
        self.assert_enabled(view, False)

        # 第 1 次重试失败 → 等 2 * step，显示 (2/2)
        self.assertTrue(wait_until(lambda: len(fake.requests) == 2))
        self.assertEqual(fake.requests[1].bookId, "301")
        self.assertEqual(self.cell(view, "301", 3), "正在重试 (1/2)")
        fake.requests[1].respond({"st": Status.NetError})
        self.assertEqual(self.cell(view, "301", 3), "正在重试 (2/2)")
        self.assertEqual(delays, [TEST_STEP_MS, TEST_STEP_MS * 2])
        self.assertTrue(view._retryTimer.isActive())
        self.assert_enabled(view, False)
        self.assertEqual(view.totalLabel.text(), "(0/1)")

        # 第 2 次重试（总共第 3 次尝试）仍失败 → 不再重试，显示最后错误，按钮恢复
        self.assertTrue(wait_until(lambda: len(fake.requests) == 3))
        self.assertEqual(fake.requests[2].bookId, "301")
        self.assertEqual(self.cell(view, "301", 3), "正在重试 (2/2)")
        fake.requests[2].respond({"st": Status.DnsError})
        self.assertEqual(len(fake.requests), 3)
        # 最终失败项恢复显示最后一次错误（不是第一次的超时）
        self.assertEqual(self.cell(view, "301", 3), Str.GetStr(Str.DnsError))
        self.assertEqual(view.totalLabel.text(), "(0/1)")
        self.assert_enabled(view, True)
        self.assertEqual(view.completeNum, 0)
        self.assertFalse(view._retryTimer.isActive())
        self.assertEqual(delays, [TEST_STEP_MS, TEST_STEP_MS * 2])

        wait_ms(TEST_STEP_MS * 4)
        self.assertEqual(len(fake.requests), 3)
        self.assertEqual(self.cell(view, "301", 3), Str.GetStr(Str.DnsError))

    def test_non_retryable_failures_stop_immediately(self):
        view, fake = self.view, self.fake
        self.start_books(view, ["401", "402", "403", "404", "405"])
        # 405：BookMgr 里有书但空白章节 → Ok 回包会映射为 SpaceEps
        self.add_book("405", epsCount=0)
        raws = {
            "401": {"st": Status.NotFoundBook},
            "402": {"st": Str.SpaceEps},
            "403": {"st": Status.OfflineModel},
            "404": {"st": Status.Ok},  # BookMgr 无书 → NotFoundBook
            "405": {"st": Status.Ok},  # epsInfo 为空 → SpaceEps
        }
        answered = 0
        while answered < 5:
            self.assertTrue(wait_until(lambda a=answered: len(fake.requests) > a))
            req = fake.requests[answered]
            answered += 1
            req.respond(raws[req.bookId])

        self.assertEqual(len(fake.requests), 5)
        expected = {
            "401": Str.NotFoundBook,
            "402": Str.SpaceEps,
            "403": Str.OfflineModel,
            "404": Str.NotFoundBook,
            "405": Str.SpaceEps,
        }
        for bookId, st in expected.items():
            text = self.cell(view, bookId, 3)
            self.assertEqual(text, Str.GetStr(st), bookId)
            self.assertNotIn("正在重试", text)
        self.assertEqual(view.totalLabel.text(), "(0/5)")
        self.assert_enabled(view, True)
        self.assertEqual(view.completeNum, 0)
        self.assertFalse(view._retryTimer.isActive())
        wait_ms(TEST_STEP_MS * 4)
        self.assertEqual(len(fake.requests), 5)

    def test_retry_count_setting_zero_one_two(self):
        cases = [
            (0, 1, []),
            (1, 2, [TEST_STEP_MS]),
            (2, 3, [TEST_STEP_MS, TEST_STEP_MS * 2]),
        ]
        for maxRetry, expectedAttempts, expectedDelays in cases:
            with self.subTest(maxRetry=maxRetry):
                Setting.GetInfoRetryCount.SetValue(maxRetry)
                self.assertEqual(Setting.GetInfoRetryCount.value, maxRetry)
                v = self.make_view()
                fake = FakeHttp(v)
                delays = self.spy_retry_delays(v)
                self.start_books(v, ["501"])

                for attempt in range(expectedAttempts):
                    self.assertTrue(
                        wait_until(lambda a=attempt, f=fake: len(f.requests) > a),
                        "第 {} 次尝试未发出 (maxRetry={})".format(attempt + 1, maxRetry))
                    req = fake.requests[attempt]
                    req.respond({"st": Status.TimeOut})
                    if attempt < expectedAttempts - 1:
                        self.assertEqual(self.cell(v, "501", 3),
                                         "正在重试 ({}/{})".format(attempt + 1, maxRetry))
                        self.assertFalse(v.loadInfoButton.isEnabled())
                    else:
                        self.assertEqual(self.cell(v, "501", 3), Str.GetStr(Str.TimeOut))

                self.assertEqual(len(fake.requests), expectedAttempts)
                self.assertEqual(delays, expectedDelays)
                self.assertEqual(v.totalLabel.text(), "(0/1)")
                self.assert_enabled(v, True)
                self.assertEqual(v.completeNum, 0)
                self.assertFalse(v._retryTimer.isActive())
                wait_ms(TEST_STEP_MS * 3)
                self.assertEqual(len(fake.requests), expectedAttempts)
                self.assertEqual(self.cell(v, "501", 3), Str.GetStr(Str.TimeOut))

    def test_all_temporary_statuses_are_retryable(self):
        retryable = [
            Status.NetError, Status.TimeOut, Status.ConnectErr, Status.SSLErr,
            Status.ResetErr, Status.DnsError, Status.EchError, Status.SNIError,
            Status.Error, Status.ParseError,
        ]
        for idx, st in enumerate(retryable):
            with self.subTest(st=st):
                v = self.make_view()
                fake = FakeHttp(v)
                bookId = "6{:02d}".format(idx)
                self.start_books(v, [bookId])
                fake.requests[0].respond({"st": st})
                self.assertEqual(self.cell(v, bookId, 3), "正在重试 (1/2)")
                self.assertTrue(v._retryTimer.isActive())
                self.assertTrue(wait_until(lambda f=fake: len(f.requests) == 2))
                self.assertEqual(fake.requests[1].bookId, bookId)
                self.assertEqual(self.cell(v, bookId, 3), "正在重试 (1/2)")
                self.respond_ok(fake.requests[1], epsCount=1)
                self.assertEqual(self.cell(v, bookId, 3), Str.GetStr(Str.Ok))
                self.assertEqual(v.totalLabel.text(), "(1/1)")
                self.assert_enabled(v, True)
                self.assertEqual(v.completeNum, 0)
                self.assertFalse(v._retryTimer.isActive())
                wait_ms(TEST_STEP_MS * 3)
                self.assertEqual(len(fake.requests), 2)

    def test_malformed_response_is_retried_not_stuck(self):
        cases = [{}, None, {"st": "bad"}, {"st": None}, {"message": "no st"}]
        for idx, raw in enumerate(cases):
            with self.subTest(raw=raw):
                v = self.make_view()
                fake = FakeHttp(v)
                bookId = "65{}".format(idx)
                self.start_books(v, [bookId])
                fake.requests[0].respond(raw)
                # 缺少合法 st 按解析失败处理：可重试、不会卡死 completeNum
                self.assertEqual(self.cell(v, bookId, 3), "正在重试 (1/2)")
                self.assertEqual(v.completeNum, 1)
                self.assertFalse(v.loadInfoButton.isEnabled())
                self.assertTrue(wait_until(lambda f=fake: len(f.requests) == 2))
                self.respond_ok(fake.requests[1], epsCount=1)
                self.assertEqual(self.cell(v, bookId, 3), Str.GetStr(Str.Ok))
                self.assertEqual(v.totalLabel.text(), "(1/1)")
                self.assert_enabled(v, True)
                self.assertEqual(v.completeNum, 0)

    def test_restart_from_button_resets_retry_rounds(self):
        view, fake = self.view, self.fake
        delays = self.spy_retry_delays(view)
        self.start_books(view, ["801"])

        # 第 1 次运行：3 次尝试全部超时 → 耗尽停止
        fake.requests[0].respond({"st": Status.TimeOut})
        self.assertTrue(wait_until(lambda: len(fake.requests) == 2))
        fake.requests[1].respond({"st": Status.TimeOut})
        self.assertEqual(self.cell(view, "801", 3), "正在重试 (2/2)")
        self.assertTrue(wait_until(lambda: len(fake.requests) == 3))
        fake.requests[2].respond({"st": Status.TimeOut})
        self.assertEqual(self.cell(view, "801", 3), Str.GetStr(Str.TimeOut))
        self.assert_enabled(view, True)
        self.assertEqual(delays, [TEST_STEP_MS, TEST_STEP_MS * 2])

        # 再次点“获取信息”：从首轮重新计数，延迟回到 1 * step
        self.assertTrue(view.loadInfoButton.isEnabled())
        view.loadInfoButton.click()
        self.assertEqual(len(fake.requests), 4)
        self.assertEqual(fake.requests[3].bookId, "801")
        self.assertFalse(view.loadInfoButton.isEnabled())
        self.assertEqual(self.cell(view, "801", 3), Str.GetStr(Str.TimeOut))

        fake.requests[3].respond({"st": Status.TimeOut})
        self.assertEqual(self.cell(view, "801", 3), "正在重试 (1/2)")
        self.assertEqual(delays, [TEST_STEP_MS, TEST_STEP_MS * 2, TEST_STEP_MS])
        self.assertTrue(view._retryTimer.isActive())
        self.assertTrue(wait_until(lambda: len(fake.requests) == 5))
        self.assertFalse(view.loadInfoButton.isEnabled())
        self.assertFalse(view.cleanButton.isEnabled())

        self.respond_ok(fake.requests[4], epsCount=2, title="重开后成功801")
        self.assertEqual(self.cell(view, "801", 1), "重开后成功801")
        self.assertEqual(self.cell(view, "801", 2), "2")
        self.assertEqual(self.cell(view, "801", 3), Str.GetStr(Str.Ok))
        self.assertEqual(view.totalLabel.text(), "(1/1)")
        self.assert_enabled(view, True)
        self.assertEqual(view.completeNum, 0)
        self.assertFalse(view._retryTimer.isActive())
        wait_ms(TEST_STEP_MS * 3)
        self.assertEqual(len(fake.requests), 5)

    def test_restart_while_waiting_cancels_timer_and_invalidates_old_callback(self):
        view, fake = self.view, self.fake
        delays = self.spy_retry_delays(view)
        self.start_books(view, ["811"])
        oldReq = fake.requests[0]
        oldReq.respond({"st": Status.TimeOut})
        self.assertEqual(self.cell(view, "811", 3), "正在重试 (1/2)")
        self.assertTrue(view._retryTimer.isActive())

        # 等待重试期间再次 Start：旧定时器取消、旧回调作废，从首轮重新开始
        view.Start()
        self.assertFalse(view._retryTimer.isActive())
        self.assertEqual(len(fake.requests), 2)
        self.assertEqual(fake.requests[1].bookId, "811")
        self.assertFalse(view.loadInfoButton.isEnabled())

        # 旧回调迟到（成功）：既不能改状态，也不能提前恢复按钮/改 total
        oldReq.respond({"st": Status.Ok})
        self.assertEqual(self.cell(view, "811", 1), "")
        self.assertEqual(self.cell(view, "811", 2), "")
        # 重新 Start 时旧错误状态保留显示，直到新请求返回结果
        self.assertEqual(self.cell(view, "811", 3), Str.GetStr(Str.TimeOut))
        self.assertEqual(view.totalLabel.text(), "(0/1)")
        self.assertFalse(view.loadInfoButton.isEnabled())
        self.assertEqual(view.completeNum, 1)

        # 旧定时器的等待时间过去后旧重试不会发出
        wait_ms(TEST_STEP_MS * 3)
        self.assertEqual(len(fake.requests), 2)

        # 新请求失败 → 新运行自己的首轮重试（延迟 1 * step，不是累加后的 2 * step）
        fake.requests[1].respond({"st": Status.TimeOut})
        self.assertEqual(self.cell(view, "811", 3), "正在重试 (1/2)")
        self.assertEqual(delays, [TEST_STEP_MS, TEST_STEP_MS])
        self.assertTrue(wait_until(lambda: len(fake.requests) == 3))
        self.assertEqual(fake.requests[2].bookId, "811")
        self.respond_ok(fake.requests[2], epsCount=1, title="新批次811")
        self.assertEqual(self.cell(view, "811", 1), "新批次811")
        self.assertEqual(self.cell(view, "811", 3), Str.GetStr(Str.Ok))
        self.assertEqual(view.totalLabel.text(), "(1/1)")
        self.assert_enabled(view, True)
        self.assertEqual(view.completeNum, 0)
        self.assertFalse(view._retryTimer.isActive())

    def test_retry_round_only_requeues_failed_books(self):
        view, fake = self.view, self.fake
        delays = self.spy_retry_delays(view)
        self.start_books(view, ["901", "902", "903"])
        self.assertEqual(fake.bookIds(), ["901", "902", "903"])
        self.respond_ok(fake.requests[0], title="901成功")
        self.respond_ok(fake.requests[2], title="903成功")
        fake.requests[1].respond({"st": Status.TimeOut})

        # 902 等待重试；901/903 已成功不重复请求
        self.assertEqual(view.totalLabel.text(), "(2/3)")
        self.assertEqual(self.cell(view, "901", 3), Str.GetStr(Str.Ok))
        self.assertEqual(self.cell(view, "903", 3), Str.GetStr(Str.Ok))
        self.assertEqual(self.cell(view, "902", 3), "正在重试 (1/2)")
        self.assert_enabled(view, False)
        self.assertEqual(view.completeNum, 1)
        self.assertEqual(delays, [TEST_STEP_MS])

        self.assertTrue(wait_until(lambda: len(fake.requests) == 4))
        self.assertEqual([r.bookId for r in fake.requests[3:]], ["902"])
        self.assertEqual(view.totalLabel.text(), "(2/3)")
        self.assertEqual(self.cell(view, "902", 3), "正在重试 (1/2)")

        # 第 1 次重试仍失败 → 进入第 2 次重试（仍只重试 902）
        fake.requests[3].respond({"st": Status.TimeOut})
        self.assertEqual(self.cell(view, "902", 3), "正在重试 (2/2)")
        self.assertTrue(wait_until(lambda: len(fake.requests) == 5))
        self.assertEqual([r.bookId for r in fake.requests[4:]], ["902"])
        self.respond_ok(fake.requests[4], epsCount=4, title="902成功")

        self.assertEqual(fake.bookIds(), ["901", "902", "903", "902", "902"])
        for bookId, title in (("901", "901成功"), ("902", "902成功"), ("903", "903成功")):
            self.assertEqual(self.cell(view, bookId, 1), title)
            self.assertEqual(self.cell(view, bookId, 3), Str.GetStr(Str.Ok))
        self.assertEqual(self.cell(view, "902", 2), "4")
        self.assertEqual(view.totalLabel.text(), "(3/3)")
        self.assert_enabled(view, True)
        self.assertEqual(view.completeNum, 0)

    def test_partial_retry_success_among_multiple_failures(self):
        view, fake = self.view, self.fake
        delays = self.spy_retry_delays(view)
        self.start_books(view, ["921", "922"])
        fake.requests[0].respond({"st": Status.TimeOut})
        fake.requests[1].respond({"st": Status.NetError})
        self.assertEqual(self.cell(view, "921", 3), "正在重试 (1/2)")
        self.assertEqual(self.cell(view, "922", 3), "正在重试 (1/2)")
        self.assertEqual(view.totalLabel.text(), "(0/2)")
        self.assertEqual(delays, [TEST_STEP_MS])

        self.assertTrue(wait_until(lambda: len(fake.requests) == 4))
        # 重试轮中 921 成功、922 仍失败
        self.respond_ok(fake.find("921", 2), epsCount=2, title="921成功")
        self.assertEqual(self.cell(view, "921", 3), Str.GetStr(Str.Ok))
        self.assertEqual(self.cell(view, "922", 3), "正在重试 (1/2)")
        self.assertEqual(view.totalLabel.text(), "(1/2)")
        self.assert_enabled(view, False)
        self.assertEqual(view.completeNum, 1)
        fake.find("922", 2).respond({"st": Status.TimeOut})
        self.assertEqual(self.cell(view, "922", 3), "正在重试 (2/2)")
        self.assertEqual(delays, [TEST_STEP_MS, TEST_STEP_MS * 2])
        self.assertEqual(view.totalLabel.text(), "(1/2)")

        self.assertTrue(wait_until(lambda: len(fake.requests) == 5))
        self.assertEqual(fake.requests[4].bookId, "922")
        self.respond_ok(fake.requests[4], epsCount=3, title="922成功")
        self.assertEqual(view.totalLabel.text(), "(2/2)")
        self.assertEqual(self.cell(view, "921", 3), Str.GetStr(Str.Ok))
        self.assertEqual(self.cell(view, "922", 3), Str.GetStr(Str.Ok))
        self.assert_enabled(view, True)
        self.assertEqual(view.completeNum, 0)

    def test_clean_cancels_pending_timer_and_stale_callbacks(self):
        view, fake = self.view, self.fake
        self.start_books(view, ["601", "602"])
        self.respond_ok(fake.requests[0], epsCount=2, title="已成功601")
        self.assertEqual(view.totalLabel.text(), "(1/2)")
        req602 = fake.requests[1]
        req602.respond({"st": Status.TimeOut})
        self.assertEqual(self.cell(view, "602", 3), "正在重试 (1/2)")
        self.assertTrue(view._retryTimer.isActive())
        self.assertEqual(view.completeNum, 1)
        self.assertFalse(view.loadInfoButton.isEnabled())

        # Clean：取消待执行定时器、清空簿记、恢复按钮
        view.Clean()
        self.assertFalse(view._retryTimer.isActive())
        self.assertEqual(view.allBookInfo, {})
        self.assertEqual(view.tableWidget.rowCount(), 0)
        self.assertEqual(view.totalLabel.text(), "(0/0)")
        self.assertEqual(view.completeNum, 0)
        self.assertEqual(view.loadingBook, [])
        self.assertEqual(view._retryPending, [])
        self.assert_enabled(view, True)

        # 原定时器间隔过去后旧重试不会发出；旧回调/旧定时器事件即使到达也不改坏状态
        wait_ms(TEST_STEP_MS * 4)
        self.assertEqual(len(fake.requests), 2)
        req602.respond({"st": Status.Ok})
        req602.respond({"st": Status.TimeOut})
        view._OnRetryTimeout()
        self.assertEqual(view.allBookInfo, {})
        self.assertEqual(view.tableWidget.rowCount(), 0)
        self.assertEqual(view.totalLabel.text(), "(0/0)")
        self.assertEqual(view.completeNum, 0)
        self.assert_enabled(view, True)
        self.assertEqual(len(fake.requests), 2)

        # 之后新开一批：旧回调仍不能干扰新批次
        self.start_books(view, ["603"])
        self.assertEqual(len(fake.requests), 3)
        self.assertEqual(fake.requests[2].bookId, "603")
        req602.respond({"st": Status.Ok})
        self.assertFalse(view.loadInfoButton.isEnabled())
        self.assertEqual(self.cell(view, "603", 3), "")
        self.assertEqual(view.totalLabel.text(), "(0/1)")
        self.assertEqual(view.completeNum, 1)
        self.respond_ok(fake.requests[2], epsCount=1, title="新603")
        self.assertEqual(self.cell(view, "603", 1), "新603")
        self.assertEqual(self.cell(view, "603", 3), Str.GetStr(Str.Ok))
        self.assertEqual(view.totalLabel.text(), "(1/1)")
        self.assert_enabled(view, True)
        self.assertEqual(view.completeNum, 0)
        self.assertEqual(len(fake.requests), 3)

    def test_switch_current_new_booklist_cancels_old_timer_and_callbacks(self):
        view, fake = self.view, self.fake
        self.start_books(view, ["701", "702"])
        req701, req702 = fake.requests[0], fake.requests[1]
        req701.respond({"st": Status.TimeOut})
        self.assertEqual(self.cell(view, "701", 3), "正在重试 (1/2)")
        # 702 仍在途：本轮尚未全部出结果，不启动重试计时
        self.assertFalse(view._retryTimer.isActive())
        self.assertFalse(view.loadInfoButton.isEnabled())
        self.respond_ok(req702, epsCount=2, title="已成功702")
        # 本轮全部有结果后才计时等待；701 保持重试状态，total 已计入成功的 702
        self.assertTrue(view._retryTimer.isActive())
        self.assertEqual(self.cell(view, "701", 3), "正在重试 (1/2)")
        self.assertEqual(self.cell(view, "702", 3), Str.GetStr(Str.Ok))
        self.assertEqual(view.totalLabel.text(), "(1/2)")
        self.assertEqual(view.completeNum, 1)

        # 模拟从其它页面带新 bookList 进入本视图：SwitchCurrent → Clean + AddBookInfo
        view.SwitchCurrent(bookList=["703", "704"])
        self.assertFalse(view._retryTimer.isActive())
        self.assertEqual(set(view.allBookInfo.keys()), {"703", "704"})
        self.assertEqual(view.tableWidget.rowCount(), 2)
        self.assertEqual(view.totalLabel.text(), "(0/2)")
        self.assertEqual(view.completeNum, 0)
        self.assert_enabled(view, True)

        # 旧定时器不会发 701 重试，也不会补发 702；旧回调迟到全部丢弃
        wait_ms(TEST_STEP_MS * 4)
        self.assertEqual(len(fake.requests), 2)
        req701.respond({"st": Status.Ok})
        req702.respond({"st": Status.TimeOut})
        view._OnRetryTimeout()
        self.assertEqual(set(view.allBookInfo.keys()), {"703", "704"})
        self.assertEqual(self.cell(view, "703", 3), "")
        self.assertEqual(self.cell(view, "704", 3), "")
        self.assertEqual(view.totalLabel.text(), "(0/2)")
        self.assertEqual(view.completeNum, 0)
        self.assert_enabled(view, True)
        self.assertEqual(len(fake.requests), 2)

        # 新列表正常开始：3 并发上限内两个请求都发出并可成功
        view.Start()
        newReqs = fake.requests[2:]
        self.assertEqual(sorted(r.bookId for r in newReqs), ["703", "704"])
        self.assert_enabled(view, False)
        self.respond_ok(fake.find("703", 2), epsCount=2, title="新703")
        self.assertFalse(view.loadInfoButton.isEnabled())
        self.respond_ok(fake.find("704", 2), epsCount=3, title="新704")
        self.assertEqual(self.cell(view, "703", 1), "新703")
        self.assertEqual(self.cell(view, "704", 1), "新704")
        self.assertEqual(self.cell(view, "703", 3), Str.GetStr(Str.Ok))
        self.assertEqual(self.cell(view, "704", 3), Str.GetStr(Str.Ok))
        self.assertEqual(self.cell(view, "704", 2), "3")
        self.assertEqual(view.totalLabel.text(), "(2/2)")
        self.assert_enabled(view, True)
        self.assertEqual(view.completeNum, 0)

    def test_retry_timer_waits_until_whole_round_finishes(self):
        view, fake = self.view, self.fake
        delays = self.spy_retry_delays(view)
        self.start_books(view, ["711", "712", "713"])
        req711, req712, req713 = fake.requests[0], fake.requests[1], fake.requests[2]
        req711.respond({"st": Status.TimeOut})
        self.assertEqual(self.cell(view, "711", 3), "正在重试 (1/2)")
        self.assertFalse(view._retryTimer.isActive())
        self.assertEqual(delays, [])
        req712.respond({"st": Status.NetError})
        self.assertEqual(self.cell(view, "712", 3), "正在重试 (1/2)")
        # 713 仍在途：本轮未结束，不启动定时器、不提前重发
        self.assertFalse(view._retryTimer.isActive())
        self.assertEqual(delays, [])
        self.assertEqual(len(fake.requests), 3)
        self.assertFalse(view.loadInfoButton.isEnabled())
        self.assertEqual(view.completeNum, 3)

        # 本轮最后一个结果回来后才开始等待：只重试 711/712，不重试已成功的 713
        self.respond_ok(req713, epsCount=2, title="713成功")
        self.assertEqual(delays, [TEST_STEP_MS])
        self.assertTrue(view._retryTimer.isActive())
        self.assertEqual(view.totalLabel.text(), "(1/3)")
        self.assertEqual(view.completeNum, 2)
        self.assertEqual(self.cell(view, "713", 3), Str.GetStr(Str.Ok))
        self.assertEqual(self.cell(view, "711", 3), "正在重试 (1/2)")
        self.assertEqual(self.cell(view, "712", 3), "正在重试 (1/2)")

        self.assertTrue(wait_until(lambda: len(fake.requests) == 5))
        self.assertEqual(sorted(r.bookId for r in fake.requests[3:]), ["711", "712"])
        self.respond_ok(fake.find("711", 3), epsCount=1, title="711成功")
        self.respond_ok(fake.find("712", 3), epsCount=1, title="712成功")
        self.assertEqual(view.totalLabel.text(), "(3/3)")
        self.assert_enabled(view, True)
        self.assertEqual(view.completeNum, 0)
        self.assertFalse(view._retryTimer.isActive())

    def test_retry_round_keeps_three_concurrency(self):
        view, fake = self.view, self.fake
        delays = self.spy_retry_delays(view)
        ids = ["1101", "1102", "1103", "1104", "1105"]
        self.start_books(view, ids)
        self.assertEqual(fake.bookIds(), ["1101", "1102", "1103"])

        # 首轮：3 并发 + 回调补位，5 本全部失败
        answered = 0
        while answered < 5:
            self.assertTrue(wait_until(lambda a=answered: len(fake.requests) > a))
            req = fake.requests[answered]
            answered += 1
            req.respond({"st": Status.TimeOut})
        self.assertEqual(fake.bookIds(), ids)
        self.assertEqual(delays, [TEST_STEP_MS])
        self.assertTrue(view._retryTimer.isActive())
        self.assertEqual(view.completeNum, 5)
        for bookId in ids:
            self.assertEqual(self.cell(view, bookId, 3), "正在重试 (1/2)")
        self.assert_enabled(view, False)

        # 第 1 次重试：同样只先发 3 个，其余排队，回调后补位
        self.assertTrue(wait_until(lambda: len(fake.requests) == 8))
        self.assertEqual(fake.bookIds()[5:], ["1101", "1102", "1103"])
        self.assertEqual(view._inflight, {"1101", "1102", "1103"})
        self.assertEqual(view.loadingBook, ["1104", "1105"])
        self.assertEqual(view._retryMax, 2)
        self.assertEqual(view._retryRound, 1)

        # 1101 重试仍失败 → 只补位 1104；1102 重试仍失败 → 只补位 1105
        self.assertTrue(wait_until(lambda: fake.find("1101", 5) is not None))
        fake.find("1101", 5).respond({"st": Status.TimeOut})
        self.assertEqual(len(fake.requests), 9)
        self.assertEqual(fake.requests[8].bookId, "1104")
        self.assertTrue(wait_until(lambda: fake.find("1102", 5) is not None))
        fake.find("1102", 5).respond({"st": Status.TimeOut})
        self.assertEqual(len(fake.requests), 10)
        self.assertEqual(fake.requests[9].bookId, "1105")
        self.assertEqual(self.cell(view, "1101", 3), "正在重试 (1/2)")
        self.assertEqual(self.cell(view, "1102", 3), "正在重试 (1/2)")
        self.assert_enabled(view, False)
        self.assertEqual(view.completeNum, 5)
        self.assertEqual(view.totalLabel.text(), "(0/5)")

        # 1103/1104/1105 也失败 → 本轮结束，进入第 2 次重试（等 2 * step）
        fake.find("1103", 5).respond({"st": Status.TimeOut})
        fake.find("1104", 5).respond({"st": Status.TimeOut})
        self.assertFalse(view._retryTimer.isActive())  # 还有 1105 在途
        fake.find("1105", 5).respond({"st": Status.TimeOut})
        self.assertEqual(delays, [TEST_STEP_MS, TEST_STEP_MS * 2])
        self.assertTrue(view._retryTimer.isActive())
        for bookId in ids:
            self.assertEqual(self.cell(view, bookId, 3), "正在重试 (2/2)")

        # 第 2 次重试：先发 5 个中的前 3 个；全部成功则收尾，total 正确
        self.assertTrue(wait_until(lambda: len(fake.requests) == 13))
        self.assertEqual(sorted(fake.bookIds()[10:]), ["1101", "1102", "1103"])
        done = set()
        while len(done) < 5:
            # 依次回包；每次成功后应有下一个排队项补位
            pending = [r for r in fake.requests[10:] if r.bookId not in done]
            self.assertTrue(pending, "没有可回包的请求, done={}".format(done))
            req = pending[0]
            done.add(req.bookId)
            self.respond_ok(req, epsCount=2, title="成功" + req.bookId)
        self.assertEqual(view.totalLabel.text(), "(5/5)")
        self.assert_enabled(view, True)
        self.assertEqual(view.completeNum, 0)
        self.assertFalse(view._retryTimer.isActive())
        self.assertEqual(len(fake.requests), 15)

    def test_clean_during_retry_round_discards_late_retry_callback(self):
        view, fake = self.view, self.fake
        self.start_books(view, ["1151"])
        fake.requests[0].respond({"st": Status.TimeOut})
        self.assertTrue(wait_until(lambda: len(fake.requests) == 2))
        retryReq = fake.requests[1]
        self.assertEqual(retryReq.bookId, "1151")
        self.assertEqual(self.cell(view, "1151", 3), "正在重试 (1/2)")
        self.assertFalse(view._retryTimer.isActive())  # 重试轮在途，等待回调

        view.Clean()
        self.assertEqual(view.allBookInfo, {})
        self.assertEqual(view.totalLabel.text(), "(0/0)")
        self.assertEqual(view.completeNum, 0)
        self.assert_enabled(view, True)
        # 旧重试回调迟到：不得把已清空的状态改回成功/改坏 completeNum/total
        self.add_book("1151", title="迟到成功", epsCount=3)
        retryReq.respond({"st": Status.Ok})
        view._OnRetryTimeout()
        self.assertEqual(view.allBookInfo, {})
        self.assertEqual(view.tableWidget.rowCount(), 0)
        self.assertEqual(view.totalLabel.text(), "(0/0)")
        self.assertEqual(view.completeNum, 0)
        self.assert_enabled(view, True)
        wait_ms(TEST_STEP_MS * 3)
        self.assertEqual(len(fake.requests), 2)

    def test_start_when_no_book_needs_info_restores_buttons(self):
        view, fake = self.view, self.fake
        self.start_books(view, ["931"])
        self.respond_ok(fake.requests[0], epsCount=2, title="已获取")
        self.assertEqual(view.totalLabel.text(), "(1/1)")
        self.assert_enabled(view, True)
        # 再点一次“获取信息”：该书 epsLen>0，不需要重取，也不发请求，按钮立即恢复
        view.loadInfoButton.click()
        self.assertEqual(len(fake.requests), 1)
        self.assertEqual(view.totalLabel.text(), "(1/1)")
        self.assert_enabled(view, True)
        self.assertEqual(view.completeNum, 0)
        self.assertFalse(view._retryTimer.isActive())
        wait_ms(TEST_STEP_MS * 3)
        self.assertEqual(len(fake.requests), 1)
        self.assertEqual(self.cell(view, "931", 1), "已获取")

    def test_start_again_retries_only_failed_books_with_fresh_rounds(self):
        view, fake = self.view, self.fake
        delays = self.spy_retry_delays(view)
        self.start_books(view, ["961", "962"])
        self.respond_ok(fake.requests[0], epsCount=2, title="961成功")
        fake.requests[1].respond({"st": Status.TimeOut})
        # 962 耗尽默认 2 轮重试：总尝试 3 次
        for attempt in range(2):
            self.assertTrue(wait_until(lambda a=attempt: len(fake.requests) == 3 + a))
            fake.requests[-1].respond({"st": Status.TimeOut})
        self.assertEqual(fake.bookIds(), ["961", "962", "962", "962"])
        self.assertEqual(view.totalLabel.text(), "(1/2)")
        self.assertEqual(self.cell(view, "961", 3), Str.GetStr(Str.Ok))
        self.assertEqual(self.cell(view, "962", 3), Str.GetStr(Str.TimeOut))
        self.assert_enabled(view, True)
        self.assertEqual(view.completeNum, 0)
        self.assertEqual(delays, [TEST_STEP_MS, TEST_STEP_MS * 2])

        # 再次点“获取信息”：只重新尝试失败项 962（961 已成功不再请求），轮次从头开始
        view.loadInfoButton.click()
        self.assertEqual(len(fake.requests), 5)
        self.assertEqual(fake.requests[4].bookId, "962")
        self.assertFalse(view.loadInfoButton.isEnabled())
        self.assertEqual(view.totalLabel.text(), "(1/2)")
        self.assertEqual(self.cell(view, "961", 3), Str.GetStr(Str.Ok))
        fake.requests[4].respond({"st": Status.TimeOut})
        self.assertEqual(self.cell(view, "962", 3), "正在重试 (1/2)")
        self.assertEqual(delays, [TEST_STEP_MS, TEST_STEP_MS * 2, TEST_STEP_MS])
        self.assertTrue(wait_until(lambda: len(fake.requests) == 6))
        self.assertEqual(fake.requests[5].bookId, "962")
        self.respond_ok(fake.requests[5], epsCount=3, title="962重试成功")
        self.assertEqual(self.cell(view, "962", 1), "962重试成功")
        self.assertEqual(self.cell(view, "962", 2), "3")
        self.assertEqual(self.cell(view, "962", 3), Str.GetStr(Str.Ok))
        self.assertEqual(self.cell(view, "961", 3), Str.GetStr(Str.Ok))
        self.assertEqual(view.totalLabel.text(), "(2/2)")
        self.assert_enabled(view, True)
        self.assertEqual(view.completeNum, 0)
        self.assertFalse(view._retryTimer.isActive())


class RetryIntervalDefaultTest(RetryTestBase):
    """不调小常量：验证生产默认 1000ms 基准，以及第 1/2 次重试等待 1000ms/2000ms。"""

    STEP_OVERRIDE = None

    def test_production_interval_is_1000ms_times_round(self):
        self.assertEqual(download_some_view.INFO_RETRY_INTERVAL_STEP_MS, 1000)
        self.assertEqual(INFO_RETRY_INTERVAL_STEP_MS, 1000)
        self.assertEqual(INFO_RETRY_MIN, 0)
        self.assertEqual(INFO_RETRY_MAX, 10)
        view, fake = self.view, self.fake
        delays = self.spy_retry_delays(view)
        self.start_books(view, ["951"])

        # 首次失败 → 第 1 次重试等待 1000ms
        fake.requests[0].respond({"st": Status.TimeOut})
        self.assertEqual(delays, [1000])
        self.assertTrue(view._retryTimer.isActive())
        self.assertEqual(self.cell(view, "951", 3), "正在重试 (1/2)")

        # 用 stop + 手动触发代替真的等 1 秒/2 秒
        view._retryTimer.stop()
        view._OnRetryTimeout()
        self.assertEqual(len(fake.requests), 2)
        self.assertEqual(fake.requests[1].bookId, "951")
        self.assertEqual(self.cell(view, "951", 3), "正在重试 (1/2)")

        # 第 1 次重试失败 → 第 2 次重试等待 2000ms
        fake.requests[1].respond({"st": Status.TimeOut})
        self.assertEqual(delays, [1000, 2000])
        self.assertEqual(self.cell(view, "951", 3), "正在重试 (2/2)")
        self.assertTrue(view._retryTimer.isActive())
        view._retryTimer.stop()
        view._OnRetryTimeout()
        self.assertEqual(len(fake.requests), 3)
        self.assertEqual(fake.requests[2].bookId, "951")

        # 第 2 次重试失败：默认 2 轮耗尽，停止
        fake.requests[2].respond({"st": Status.TimeOut})
        self.assertEqual(len(fake.requests), 3)
        self.assertEqual(self.cell(view, "951", 3), Str.GetStr(Str.TimeOut))
        self.assert_enabled(view, True)
        self.assertEqual(view.completeNum, 0)
        self.assertFalse(view._retryTimer.isActive())
        self.assertEqual(delays, [1000, 2000])


class SettingRetryValueTest(unittest.TestCase):
    """Setting.GetInfoRetryCount：默认值、旧配置兼容、非法值安全、持久化。"""

    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-r1-setting-")
        self._cfgPatcher = mock.patch.object(Setting, "GetConfigPath", return_value=self.tmpDir)
        self._cfgPatcher.start()
        Setting.InitLoadSetting()
        Str.Reload()

    def tearDown(self):
        self._cfgPatcher.stop()
        shutil.rmtree(self.tmpDir, ignore_errors=True)
        setting = Setting.GetInfoRetryCount
        setting._value = setting.defaultV
        setting.setV = setting.defaultV
        setting.autoValue = 0

    def write_ini(self, pairs):
        path = os.path.join(self.tmpDir, "config.ini")
        s = QSettings(path, QSettings.Format.IniFormat)
        for key, value in pairs.items():
            s.setValue(key, value)
        s.sync()
        del s

    def read_ini(self, key, default=None):
        path = os.path.join(self.tmpDir, "config.ini")
        s = QSettings(path, QSettings.Format.IniFormat)
        value = s.value(key, default)
        del s
        return value

    def test_default_and_legacy_config_without_key(self):
        setting = Setting.GetInfoRetryCount
        self.assertEqual(setting.tag, "DownloadSetting")
        self.assertEqual(setting.defaultV, 2)
        self.assertEqual(setting.value, 2)
        self.assertEqual(setting.setV, 2)
        self.assertFalse(setting.isNeedReset)  # 即时生效，无需重启
        self.assertEqual(setting.minV, 0)
        self.assertEqual(setting.maxV, 10)

        # 旧配置里没有 GetInfoRetryCount 这个 key：默认 2，且旧键照常读取
        self.write_ini({"DownloadSetting/SaveNameType": "1", "DownloadSetting/MemCacheSize": "256"})
        Setting.InitLoadSetting()
        self.assertEqual(Setting.GetInfoRetryCount.value, 2)
        self.assertEqual(Setting.GetInfoRetryCount.setV, 2)
        self.assertEqual(Setting.SaveNameType.value, 1)
        self.assertEqual(Setting.MemCacheSize.value, 256)

    def test_unbounded_bool_settings_keep_bool_type_after_init(self):
        Setting.InitLoadSetting()
        self.assertIs(Setting.IsForbidTag.value, False)
        self.assertIs(Setting.IsForbidCategory.value, True)
        self.assertIs(Setting.IsForbidTitle.value, False)
        # 从配置文件读回布尔值也保持 bool：无界设置不做数值夹取/类型转换
        self.write_ini({"Other/IsForbidTag": "true", "Other/IsForbidCategory": "false"})
        Setting.InitLoadSetting()
        self.assertIs(Setting.IsForbidTag.value, True)
        self.assertIs(Setting.IsForbidCategory.value, False)

    def test_invalid_and_out_of_range_config_values_are_clamped(self):
        cases = [
            ("0", 0), ("1", 1), ("2", 2), ("5", 5), ("10", 10),
            ("99", 10), ("-3", 0), ("abc", 2), ("", 2), ("2.5", 2),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.write_ini({"DownloadSetting/GetInfoRetryCount": raw})
                Setting.InitLoadSetting()
                self.assertEqual(Setting.GetInfoRetryCount.value, expected)
                self.assertEqual(Setting.GetInfoRetryCount.setV, expected)

        # 直接 SetValue 也做范围限制
        Setting.GetInfoRetryCount.SetValue(99)
        self.assertEqual(Setting.GetInfoRetryCount.value, 10)
        Setting.GetInfoRetryCount.SetValue(-5)
        self.assertEqual(Setting.GetInfoRetryCount.value, 0)
        Setting.GetInfoRetryCount.SetValue(3)
        self.assertEqual(Setting.GetInfoRetryCount.value, 3)
        self.assertEqual(int(self.read_ini("DownloadSetting/GetInfoRetryCount")), 3)


class SettingViewRetryTest(unittest.TestCase):
    """设置页“获取信息失败重试次数”：动态追加控件、绑定、回填、即时保存与持久化。"""

    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-r1-settingview-")
        self._cfgPatcher = mock.patch.object(Setting, "GetConfigPath", return_value=self.tmpDir)
        self._cfgPatcher.start()
        Setting.InitLoadSetting()
        Str.Reload()
        self._views = []

    def tearDown(self):
        for view in self._views:
            try:
                view.close()
                view.deleteLater()
            except Exception:
                pass
        QCoreApplication.processEvents()
        self._cfgPatcher.stop()
        shutil.rmtree(self.tmpDir, ignore_errors=True)
        setting = Setting.GetInfoRetryCount
        setting._value = setting.defaultV
        setting.setV = setting.defaultV
        setting.autoValue = 0

    def make_view(self):
        view = SettingView()
        self._views.append(view)
        return view

    def read_ini(self, key, default=None):
        path = os.path.join(self.tmpDir, "config.ini")
        s = QSettings(path, QSettings.Format.IniFormat)
        value = s.value(key, default)
        del s
        return value

    def test_control_added_in_download_section_and_bound(self):
        Setting.GetInfoRetryCount.SetValue(3)
        view = self.make_view()

        # 动态追加控件存在且是数值框，范围 0..10，初值=当前生效设置
        self.assertTrue(hasattr(view, "infoRetrySpin"))
        self.assertIsInstance(view.infoRetrySpin, QSpinBox)
        self.assertEqual(view.infoRetrySpin.minimum(), 0)
        self.assertEqual(view.infoRetrySpin.maximum(), 10)
        self.assertEqual(view.infoRetrySpin.value(), 3)
        self.assertEqual(view.infoRetryLabel.text(), "获取信息失败重试次数")
        self.assertIn("重试", view.infoRetryLabel.toolTip())
        self.assertIn("0", view.infoRetrySpin.toolTip())
        self.assertIn("10", view.infoRetrySpin.toolTip())
        # 重试次数在 Start 时快照：文案说明无需重启、下次点“获取信息”时生效
        self.assertIn("无需重启", view.infoRetrySpin.toolTip())
        self.assertIn("下次点“获取信息”时生效", view.infoRetrySpin.toolTip())
        self.assertNotIn("立即生效", view.infoRetrySpin.toolTip())

        # 位于“下载与缓存”区块末尾（downloadLabel/frame_11 之后、备份区块之前）
        layout = view.verticalLayout_4
        frameIndex = layout.indexOf(view.infoRetryFrame)
        self.assertGreaterEqual(frameIndex, 0)
        self.assertGreater(frameIndex, layout.indexOf(view.downloadLabel))
        self.assertGreater(frameIndex, layout.indexOf(view.frame_11))
        backupFrame = view.findChild(QFrame, "backupFrame")
        self.assertIsNotNone(backupFrame)
        self.assertLess(frameIndex, layout.indexOf(backupFrame))

        # 绑定已接入：InitSetting 回填当前生效值；外部改设置后重进/切换语言回填正确
        view.InitSetting()
        self.assertEqual(view.infoRetrySpin.value(), 3)
        Setting.GetInfoRetryCount.SetValue(5)
        view.retranslateUi(view)  # 模拟切换语言：retranslateUi → InitSetting → _LoadSettingBindings
        self.assertEqual(view.infoRetrySpin.value(), 5)
        self.assertEqual(view.infoRetryLabel.text(), "获取信息失败重试次数")
        self.assertEqual(Setting.GetInfoRetryCount.value, 5)
        self.assertEqual(Setting.GetInfoRetryCount.setV, 5)

    def test_editing_spin_saves_immediately_persists_and_survives_reentry(self):
        view = self.make_view()
        view.InitSetting()
        self.assertEqual(view.infoRetrySpin.value(), 2)  # 默认 2

        with mock.patch.object(QtOwner, "ShowMsgOne", return_value=None) as msgMock, \
                mock.patch.object(QtOwner, "ShowErrOne", return_value=None) as errMock:
            view.infoRetrySpin.setValue(4)
        self.assertEqual(Setting.GetInfoRetryCount.value, 4)
        self.assertEqual(Setting.GetInfoRetryCount.setV, 4)
        self.assertEqual(int(self.read_ini("DownloadSetting/GetInfoRetryCount")), 4)
        self.assertEqual(msgMock.call_count, 1)
        self.assertEqual(errMock.call_count, 0)  # 即时生效设置不提示重启

        # 边界：控件自身限制在 0..10，并立即保存
        with mock.patch.object(QtOwner, "ShowMsgOne", return_value=None) as msgMock, \
                mock.patch.object(QtOwner, "ShowErrOne", return_value=None) as errMock:
            view.infoRetrySpin.setValue(99)
        self.assertEqual(view.infoRetrySpin.value(), 10)
        self.assertEqual(Setting.GetInfoRetryCount.value, 10)
        self.assertEqual(int(self.read_ini("DownloadSetting/GetInfoRetryCount")), 10)
        self.assertEqual(errMock.call_count, 0)

        with mock.patch.object(QtOwner, "ShowMsgOne", return_value=None), \
                mock.patch.object(QtOwner, "ShowErrOne", return_value=None):
            view.infoRetrySpin.setValue(-1)
        self.assertEqual(view.infoRetrySpin.value(), 0)  # 0 合法：不重试
        self.assertEqual(Setting.GetInfoRetryCount.value, 0)
        self.assertEqual(int(self.read_ini("DownloadSetting/GetInfoRetryCount")), 0)

        with mock.patch.object(QtOwner, "ShowMsgOne", return_value=None), \
                mock.patch.object(QtOwner, "ShowErrOne", return_value=None):
            view.infoRetrySpin.setValue(2)
        self.assertEqual(int(self.read_ini("DownloadSetting/GetInfoRetryCount")), 2)

        # 模拟重启：重新从 config.ini 读取后，新设置页实例回填正确
        with mock.patch.object(QtOwner, "ShowMsgOne", return_value=None), \
                mock.patch.object(QtOwner, "ShowErrOne", return_value=None):
            view.infoRetrySpin.setValue(4)
        Setting.InitLoadSetting()
        self.assertEqual(Setting.GetInfoRetryCount.value, 4)
        view2 = self.make_view()
        self.assertEqual(view2.infoRetrySpin.value(), 4)
        view2.InitSetting()
        self.assertEqual(view2.infoRetrySpin.value(), 4)
        # 重进设置页（同一实例再次 InitSetting）数值保持正确
        view2.InitSetting()
        self.assertEqual(view2.infoRetrySpin.value(), 4)
        self.assertEqual(Setting.GetInfoRetryCount.value, 4)

    def test_spin_value_drives_download_some_retry(self):
        # 设置页改 1 → 批量获取信息最多再试 1 次（共 2 次尝试）
        view = self.make_view()
        view.InitSetting()
        with mock.patch.object(QtOwner, "ShowMsgOne", return_value=None), \
                mock.patch.object(QtOwner, "ShowErrOne", return_value=None):
            view.infoRetrySpin.setValue(1)
        self.assertEqual(Setting.GetInfoRetryCount.value, 1)
        oldStep = download_some_view.INFO_RETRY_INTERVAL_STEP_MS
        oldBooks = BookMgr().books
        download_some_view.INFO_RETRY_INTERVAL_STEP_MS = TEST_STEP_MS
        BookMgr().books = {}
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                retryView = DownloadSomeView()
            self._views.append(retryView)
            fake = FakeHttp(retryView)
            retryView.AddBookInfo(["991"])
            retryView.Start()
            fake.requests[0].respond({"st": Status.TimeOut})
            self.assertEqual(self._cell(retryView, "991", 3), "正在重试 (1/1)")
            self.assertTrue(wait_until(lambda: len(fake.requests) == 2))
            fake.requests[1].respond({"st": Status.TimeOut})
            self.assertEqual(len(fake.requests), 2)
            self.assertEqual(self._cell(retryView, "991", 3), Str.GetStr(Str.TimeOut))
            self.assertTrue(retryView.loadInfoButton.isEnabled())
            self.assertEqual(retryView.completeNum, 0)
        finally:
            download_some_view.INFO_RETRY_INTERVAL_STEP_MS = oldStep
            BookMgr().books = oldBooks

    @staticmethod
    def _cell(view, bookId, col):
        item = view.allBookInfo[str(bookId)]
        return view.tableWidget.item(item.rowCount, col).text()


if __name__ == "__main__":
    unittest.main(verbosity=2)
