# -*- coding: utf-8 -*-
"""R14 核心：全局超时自动切换分流（候选/分类/健康/attach/advance/report/allowlist）测试。

全部离线：tmpdir 配置 + fake 请求 + offscreen（真实信号用例）；不读写真实 config.ini、不发网络。
"""
import inspect
import logging
import os
import shutil
import sys
import tempfile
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

from curl_cffi import CurlOpt
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

APP = QApplication.instance() or QApplication([])
logging.getLogger().addHandler(logging.NullHandler())

from config.global_config import GlobalConfig
from config.setting import Setting
from qt_owner import QtOwner
from server import req
from server import route_fallback as rf
from server.route_fallback import (
    API,
    IMAGE,
    ROUTE_FAILURE_COOLDOWN,
    AttachRouteFallback,
    BuildRouteCandidates,
    ClassifyApiReadResponse,
    GetAutoRouteKind,
    GetRouteBaseUrl,
    GetRouteSettingIndex,
    GetUsableRouteCandidates,
    IsRouteAttemptFailure,
    IsRouteAttemptSuccess,
    IsRouteAutoFallbackEnabled,
    IsRouteFailureHttp,
    IsRouteFailureStatus,
    MarkRouteFailure,
    MarkRouteSuccess,
    ReplaceUrlOrigin,
    ReportRouteSuccess,
    ResetRouteHealth,
    TryNextRouteAfterFailure,
)
from server.server import Server
from task.qt_task import TaskBase
from tools.status import Status

RESET_SETTINGS = (
    Setting.ProxySelectIndex,
    Setting.ProxyImgSelectIndex,
    Setting.GlobalRouteAutoFallback,
    Setting.EnableDoh,
    Setting.EnableEch,
    Setting.IsOpenHTTP3,
    Setting.ProxyIpValue,
    Setting.IsHttpProxy,
    Setting.HttpProxy,
    Setting.Sock5Proxy,
    Setting.ApiTimeOut,
    Setting.ImgTimeOut,
)

EXPECTED_API_ALLOWLIST = {
    "GetSearchReq2",
    "GetCategoryReq2",
    "GetSearchCategoryReq2",
    "GetIndexInfoReq2",
    "GetLatestInfoReq2",
    "GetFavoritesReq2",
    "GetCommentReq2",
    "GetMyCommentReq2",
    "GetHistoryReq2",
    "GetWeekCategoriesReq2",
    "GetSerializationReq2",
    "GetWeekFilterReq2",
    "GetHotTagsReq2",
    "GetDailyReq2",
    "GetBookEpsScrambleReq2",
    "GetBookInfoReq2",
    "ReadBookInfoReq2",
}
EXPECTED_WRITE_REQUESTS = {
    "AddAndDelFavoritesReq2",
    "AddFavoritesFoldReq2",
    "DelFavoritesFoldReq2",
    "MoveFavoritesFoldReq2",
    "SendCommentReq2",
    "GetBuyComicsReq2",
    "SignDailyReq2",
    "GetBookEpsInfoReq2",
}
EXPECTED_LOGIN_REQUESTS = {
    "LoginReq2",
    "LoginRouteProbeReq",
    "LoginCheck301Req",
    "LoginPreReq",
    "RegisterReq",
    "RegisterVerifyMailReq",
    "ResetPasswordReq",
    "VerifyMailReq",
    "GetCaptchaReq",
}
EXPECTED_AUX_REQUESTS = {
    "CheckUpdateConfigReq",
    "DnsOverHttpsReq",
    "GetEchConfigReq",
    "SpeedTestPingReq",
    "SpeedTestPing2Req",
    "SpeedTestReq",
    "GetJmServerReq",
    "GetCfDnsReq",
    "GetIpInfoReq",
    "GetProxyIpInfoReq",
    "GetBestCfIpReq",
}
EXPECTED_DEAD_READ_REQUESTS = {
    "GetBlogsReq2",
    "GetBlogInfoReq2",
    "GetBlogForumReq2",
    "RandomRecommendReq2",
}


class FakeSignal(object):
    def __init__(self):
        self.calls = []

    def emit(self, *args):
        self.calls.append(args)


class FakeTaskObj(object):
    def __init__(self):
        self.statuApiBack = FakeSignal()
        self.statuImgBack = FakeSignal()
        self.routeAutoSwitched = FakeSignal()
        self.taskBack = FakeSignal()
        self.downloadBack = FakeSignal()


class FakeRouteReq(object):
    """实现 ApplyRouteCandidate 的 fake 请求（测纯逻辑，不构造真实网络请求）。"""

    def __init__(self, kind="api", url="https://www.cdngwc.net/search?q=1", baseUrl=None):
        self.AutoRouteFallback = kind
        self.url = url
        self._routeBaseUrl = url if baseUrl is None else baseUrl
        self.applied = []

    def ApplyRouteCandidate(self, candidateIndex, candidateUrl):
        self.applied.append((candidateIndex, candidateUrl))
        self.url = candidateUrl


class RouteFallbackTestBase(unittest.TestCase):
    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-route-fallback-")
        self._cfgPatcher = mock.patch.object(Setting, "GetConfigPath", return_value=self.tmpDir)
        self._cfgPatcher.start()
        Setting.InitLoadSetting()
        rf.ResetRouteHealth()
        owner = QtOwner()
        self._ownerBackup = {
            name: getattr(owner, name)
            for name in ("language", "isOfflineModel", "echConfig", "dohIpDict")
        }
        owner.language = 0
        owner.isOfflineModel = False
        owner.echConfig = ""
        owner.dohIpDict = {}

    def tearDown(self):
        rf.ResetRouteHealth()
        owner = QtOwner()
        for name, value in self._ownerBackup.items():
            setattr(owner, name, value)
        for setting in RESET_SETTINGS:
            setting._value = setting.defaultV
            setting.setV = setting.defaultV
            setting.autoValue = 0
        self._cfgPatcher.stop()
        shutil.rmtree(self.tmpDir, ignore_errors=True)

    def _iniValue(self, key):
        settings = QSettings(os.path.join(self.tmpDir, "config.ini"), QSettings.Format.IniFormat)
        settings.sync()
        return settings.value(key)

    def _iniPath(self):
        return os.path.join(self.tmpDir, "config.ini")

    def _iniExists(self):
        return os.path.exists(self._iniPath())

    def _clearIni(self):
        if os.path.exists(self._iniPath()):
            os.remove(self._iniPath())

    def _patchTaskObj(self):
        fake = FakeTaskObj()
        patcher = mock.patch.object(TaskBase, "taskObj", fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        return fake

    def _attachFake(self, kind="api", current=2, url=None, baseUrl=None):
        if kind == "api":
            Setting.ProxySelectIndex.SetValue(current)
            if url is None:
                url = GlobalConfig.GetApiUrl2(current) + "/search?q=1"
        else:
            Setting.ProxyImgSelectIndex.SetValue(current)
            if url is None:
                url = GlobalConfig.GetImgUrl2(current) + "/media/photos/1.jpg"
        request = FakeRouteReq(kind=kind, url=url, baseUrl=baseUrl)
        self.assertTrue(AttachRouteFallback(request))
        return request


class CandidateBuilderTests(RouteFallbackTestBase):
    def test_api_current_3_order_and_url_fidelity(self):
        path = "/search/photos?search_query=a%20b&page=2#top"
        base = "https://www.cdngwc.net" + path
        got = BuildRouteCandidates(API, 3, base, base)
        self.assertEqual([i for i, _ in got], [3, 1, 2, 4])
        self.assertEqual(got[0], (3, base))
        self.assertEqual(got[1], (1, "https://www.cdnbtd.cc" + path))
        self.assertEqual(got[2], (2, "https://www.cdnutc.cc" + path))
        self.assertEqual(got[3], (4, "https://www.cdngwc.club" + path))

    def test_api_current_5_keeps_current_and_dedupes_3(self):
        base = "https://www.cdngwc.net/album/?id=1&lang=CN"
        got = BuildRouteCandidates(API, 5, base, base)
        self.assertEqual([i for i, _ in got], [5, 1, 2, 4])
        self.assertEqual(got[0], (5, base))
        self.assertEqual(got[1], (1, "https://www.cdnbtd.cc/album/?id=1&lang=CN"))
        self.assertEqual(got[2], (2, "https://www.cdnutc.cc/album/?id=1&lang=CN"))
        self.assertEqual(got[3], (4, "https://www.cdngwc.club/album/?id=1&lang=CN"))

    def test_api_current_6_wrapped_url_uses_clean_base(self):
        clean = "https://www.cdngwc.net/album?id=7"
        wrapped = "https://jm2-api.jpacg.cc/www.cdngwc.net/album/?id=7"
        got = BuildRouteCandidates(API, 6, clean, wrapped)
        self.assertEqual([i for i, _ in got], [6, 1, 2, 3, 4])
        self.assertEqual(got[0], (6, wrapped))
        self.assertEqual(got[1], (1, "https://www.cdnbtd.cc/album?id=7"))
        self.assertEqual(got[2], (2, "https://www.cdnutc.cc/album?id=7"))
        self.assertEqual(got[3], (3, "https://www.cdngwc.net/album?id=7"))
        self.assertEqual(got[4], (4, "https://www.cdngwc.club/album?id=7"))

    def test_api_current_6_added_trailing_slash_not_in_fallbacks(self):
        clean = "https://www.cdngwc.net/categories"
        wrapped = "https://jm2-api.jpacg.cc/www.cdngwc.net/categories/"
        got = BuildRouteCandidates(API, 6, clean, wrapped)
        self.assertEqual([i for i, _ in got], [6, 1, 2, 3, 4])
        self.assertEqual(got[0], (6, wrapped))
        self.assertEqual(got[3], (3, "https://www.cdngwc.net/categories"))
        self.assertEqual([u for _i, u in got[1:]], [
            "https://www.cdnbtd.cc/categories",
            "https://www.cdnutc.cc/categories",
            "https://www.cdngwc.net/categories",
            "https://www.cdngwc.club/categories",
        ])

    def test_image_current_2_order_and_url_fidelity(self):
        path = "/media/photos/123.jpg?v=1"
        base = "https://cdn-msp.jmapiproxy3.cc" + path
        got = BuildRouteCandidates(IMAGE, 2, base, base)
        self.assertEqual([i for i, _ in got], [2, 1, 3, 4])
        self.assertEqual(got[0], (2, base))
        self.assertEqual(got[1], (1, "https://cdn-msp.jmapiproxy1.cc" + path))
        self.assertEqual(got[2], (3, "https://cdn-msp.jmapinodeudzn.net" + path))
        self.assertEqual(got[3], (4, "https://cdn-msp.jmdanjonproxy.xyz" + path))

    def test_image_current_5_keeps_current_and_dedupes_3(self):
        base = "https://cdn-msp.jmapiproxy3.cc/media/photos/1.jpg"
        got = BuildRouteCandidates(IMAGE, 5, base, base)
        self.assertEqual([i for i, _ in got], [5, 1, 3, 4])
        self.assertEqual(got[0], (5, base))
        self.assertEqual(got[1], (1, "https://cdn-msp.jmapiproxy1.cc/media/photos/1.jpg"))
        self.assertEqual(got[2], (3, "https://cdn-msp.jmapinodeudzn.net/media/photos/1.jpg"))
        self.assertEqual(got[3], (4, "https://cdn-msp.jmdanjonproxy.xyz/media/photos/1.jpg"))

    def test_image_current_6_wrapped_url_uses_clean_base(self):
        clean = "https://cdn-msp.jmapiproxy3.cc/media/photos/1.jpg"
        wrapped = "https://jm2-img.jpacg.cc/cdn-msp.jmapiproxy3.cc/media/photos/1.jpg"
        got = BuildRouteCandidates(IMAGE, 6, clean, wrapped)
        self.assertEqual([i for i, _ in got], [6, 1, 2, 3, 4])
        self.assertEqual(got[0], (6, wrapped))
        self.assertEqual(got[1], (1, "https://cdn-msp.jmapiproxy1.cc/media/photos/1.jpg"))
        self.assertEqual(got[2], (2, "https://cdn-msp.jmapiproxy3.cc/media/photos/1.jpg"))
        self.assertEqual(got[3], (3, "https://cdn-msp.jmapinodeudzn.net/media/photos/1.jpg"))
        self.assertEqual(got[4], (4, "https://cdn-msp.jmdanjonproxy.xyz/media/photos/1.jpg"))

    def test_dedupe_when_5_or_6_url_equals_fallback(self):
        url = "https://www.cdngwc.net/x"
        self.assertEqual([i for i, _ in BuildRouteCandidates(API, 5, url, url)], [5, 1, 2, 4])
        self.assertEqual([i for i, _ in BuildRouteCandidates(API, 6, url, url)], [6, 1, 2, 4])
        img = "https://cdn-msp.jmapiproxy3.cc/x.jpg"
        self.assertEqual([i for i, _ in BuildRouteCandidates(IMAGE, 6, img, img)], [6, 1, 3, 4])

    def test_replace_url_origin_preserves_path_query_fragment(self):
        self.assertEqual(
            ReplaceUrlOrigin("https://a.example:8443/p/q?x=1&y=2#frag", "http://b.example"),
            "http://b.example/p/q?x=1&y=2#frag",
        )
        self.assertEqual(
            ReplaceUrlOrigin("https://a.example", "https://b.example:9443"),
            "https://b.example:9443",
        )
        # 只用 base 的 scheme+netloc，不拼接 base 的 path
        self.assertEqual(
            ReplaceUrlOrigin("https://a.example/p?q=1", "https://b.example/ignored/path"),
            "https://b.example/p?q=1",
        )

    def test_route_base_url_setting_index_and_unknown_kind(self):
        for i in range(1, 5):
            self.assertEqual(GetRouteBaseUrl(API, i), GlobalConfig.Url2List.value[i - 1])
            self.assertEqual(GetRouteBaseUrl(IMAGE, i), GlobalConfig.PicUrlList.value[i - 1])
        Setting.ProxySelectIndex.SetValue(3)
        Setting.ProxyImgSelectIndex.SetValue(4)
        self.assertEqual(GetRouteSettingIndex(API), 3)
        self.assertEqual(GetRouteSettingIndex(IMAGE), 4)
        self.assertIsNone(GetAutoRouteKind(SimpleNamespace(AutoRouteFallback="video")))
        self.assertIsNone(GetAutoRouteKind(SimpleNamespace()))
        for fn in (
            lambda: GetRouteBaseUrl("video", 1),
            lambda: GetRouteSettingIndex("video"),
            lambda: BuildRouteCandidates("video", 1, "https://a.example/x"),
        ):
            with self.assertRaises(ValueError):
                fn()


_MISSING = object()


class FailureClassificationTests(unittest.TestCase):
    def test_route_failure_status_set(self):
        failureStatuses = (
            Status.TimeOut,
            Status.NetError,
            Status.ConnectErr,
            Status.DnsError,
            Status.ResetErr,
            Status.SSLErr,
            Status.EchError,
            Status.SNIError,
            Status.ProxyError,
        )
        for st in failureStatuses:
            self.assertTrue(IsRouteFailureStatus(st), st)
        for st in (
            Status.Ok,
            Status.Error,
            Status.DownloadFail,
            Status.ParseError,
            Status.UserError,
            Status.OfflineModel,
            Status.DownloadBusy,
            Status.Resetting,
            0,
            -1,
        ):
            self.assertFalse(IsRouteFailureStatus(st), st)

    def test_route_failure_http_matrix(self):
        for code in (408, 425, 429, 500, 501, 502, 503, 504, 599, 1000):
            self.assertTrue(IsRouteFailureHttp(code), code)
        for code in (0, 200, 204, 301, 302, 400, 401, 403, 404, 405, 409, 422, 499, None, "bad"):
            self.assertFalse(IsRouteFailureHttp(code), code)

    def test_attempt_failure_matrix(self):
        transportStatuses = (
            Status.TimeOut,
            Status.NetError,
            Status.ConnectErr,
            Status.DnsError,
            Status.ResetErr,
            Status.SSLErr,
            Status.EchError,
            Status.SNIError,
            Status.ProxyError,
        )
        for st in transportStatuses:
            self.assertIs(IsRouteAttemptFailure(st, 0), True, st)
            self.assertIs(IsRouteAttemptFailure(st, 200), True, st)
        for code in (408, 425, 429, 500, 502, 503):
            self.assertIs(IsRouteAttemptFailure(Status.Ok, code), True, ("Ok", code))
            self.assertIs(IsRouteAttemptFailure(Status.Error, code), True, ("Error", code))
        for code in (0, 200, 204, 301, 302, 400, 401, 403, 404, 405, 499):
            self.assertIs(IsRouteAttemptFailure(Status.Ok, code), False, ("Ok", code))
            self.assertIs(IsRouteAttemptFailure(Status.Error, code), False, ("Error", code))
        for st in (Status.DownloadFail, Status.ParseError, Status.UserError, Status.OfflineModel, Status.DownloadBusy):
            self.assertIs(IsRouteAttemptFailure(st, 500), False, st)

    def test_attempt_success_matrix(self):
        for code in (200, 204, 301, 302, 399):
            self.assertIs(IsRouteAttemptSuccess(Status.Ok, code), True, code)
        for code in (0, 199, 400, 401, 403, 404, 500, 503):
            self.assertIs(IsRouteAttemptSuccess(Status.Ok, code), False, code)
        for st in (Status.TimeOut, Status.Error, Status.NetError, Status.OfflineModel, Status.ConnectErr):
            self.assertIs(IsRouteAttemptSuccess(st, 200), False, st)

    @staticmethod
    def _classify(status=Status.Ok, http=200, content=b"{\"code\":200}", withRaw=True, bodyKind="json", rawObject=_MISSING):
        if rawObject is not _MISSING:
            resObj = SimpleNamespace(raw=rawObject)
        elif withRaw:
            resObj = SimpleNamespace(raw=SimpleNamespace(status_code=http, content=content, text=""))
        else:
            resObj = None
        task = SimpleNamespace(status=status, res=resObj)
        request = SimpleNamespace(AutoRouteBodyKind=bodyKind)
        return ClassifyApiReadResponse(request, task)

    def test_classify_transport_and_http_status_matrix(self):
        for st in (Status.TimeOut, Status.NetError, Status.ConnectErr, Status.DnsError, Status.ResetErr, Status.SSLErr, Status.EchError, Status.SNIError, Status.ProxyError, Status.Error):
            self.assertEqual(self._classify(status=st, http=200), "retry", st)
        for http in (408, 425, 429, 500, 502, 503, 599):
            self.assertEqual(self._classify(http=http), "retry", http)
        for http in (401, 403, 404, 400, 405, 409, 499, 302, 301, 204, 304):
            self.assertEqual(self._classify(http=http), "stop", http)
        for http in (0, None):
            self.assertEqual(self._classify(http=http), "retry", http)
        self.assertEqual(self._classify(withRaw=False), "retry")
        self.assertEqual(self._classify(rawObject=None), "retry")
        self.assertEqual(self._classify(rawObject=""), "retry")

    def test_classify_ok_business_and_body_matrix(self):
        for content in (
            b"{\"code\":200}",
            b"{\"code\":200,\"data\":{}}",
            b"{\"data\":1,\"code\":200}",
        ):
            self.assertEqual(self._classify(content=content), "ok", content)
        for content in (
            b"{\"code\":401}",
            b"{\"code\":403}",
            b"{\"code\":404}",
            b"{\"code\":500}",
            b"{\"code\":0}",
            b"{\"code\":201}",
            b"{}",
            b"{\"data\":1}",
            b"{\"code\":\"200\"}",
        ):
            self.assertEqual(self._classify(content=content), "business", content)
        for content in (
            b"",
            None,
            b"   ",
            b"<html><body>Just a moment...</body></html>",
            b"{not-json",
            b"{\"code\":200",
            b"[1,2]",
            b"\"ok\"",
            b"200",
            b"null",
        ):
            self.assertEqual(self._classify(content=content), "retry", content)

    def test_classify_text_body_kind(self):
        for content in (b"var scramble_id = 220980;", b"<html>text-ish</html>", b"{\"code\":500}"):
            self.assertEqual(self._classify(content=content, bodyKind="text"), "ok", content)
        self.assertEqual(self._classify(content=b"", bodyKind="text"), "retry")
        self.assertEqual(self._classify(content=None, bodyKind="text"), "retry")
        # HTTP 状态优先于 text 特例
        self.assertEqual(self._classify(http=500, content=b"var x=1;", bodyKind="text"), "retry")
        self.assertEqual(self._classify(http=404, content=b"var x=1;", bodyKind="text"), "stop")


class RouteHealthTests(unittest.TestCase):
    def setUp(self):
        rf.ResetRouteHealth()

    def tearDown(self):
        rf.ResetRouteHealth()

    def test_mark_failure_filters_and_expires(self):
        candidates = [(3, "u3"), (1, "u1"), (2, "u2"), (4, "u4")]
        MarkRouteFailure(API, 2, now=1000.0)
        self.assertEqual([i for i, _ in GetUsableRouteCandidates(API, candidates, now=1005.0)], [3, 1, 4])
        self.assertEqual([i for i, _ in GetUsableRouteCandidates(API, candidates, now=1019.999)], [3, 1, 4])
        # 冷却到 until=1020.0，恰好到期即恢复
        self.assertEqual([i for i, _ in GetUsableRouteCandidates(API, candidates, now=1020.0)], [3, 1, 2, 4])
        # 不同时间失败，各自到期
        MarkRouteFailure(API, 4, now=1008.0)
        self.assertEqual([i for i, _ in GetUsableRouteCandidates(API, candidates, now=1021.0)], [3, 1, 2])
        self.assertEqual([i for i, _ in GetUsableRouteCandidates(API, candidates, now=1028.0)], [3, 1, 2, 4])
        # 再次失败刷新冷却
        MarkRouteFailure(API, 2, now=1000.0)
        MarkRouteFailure(API, 2, now=1010.0)
        # 2 的刷新冷却到 1030；4 的冷却到 1028
        self.assertEqual([i for i, _ in GetUsableRouteCandidates(API, candidates, now=1025.0)], [3, 1])
        self.assertEqual([i for i, _ in GetUsableRouteCandidates(API, candidates, now=1030.0)], [3, 1, 2, 4])
        self.assertEqual(ROUTE_FAILURE_COOLDOWN, 20.0)

    def test_all_fallback_cooling_keeps_only_current(self):
        candidates = [(3, "u3"), (1, "u1"), (2, "u2"), (4, "u4")]
        for index in (1, 2, 4):
            MarkRouteFailure(API, index, now=1000.0)
        self.assertEqual(GetUsableRouteCandidates(API, candidates, now=1005.0), [(3, "u3")])
        self.assertEqual(GetUsableRouteCandidates(API, candidates, now=1020.0), candidates)

    def test_first_candidate_retained_even_if_cooling(self):
        candidates = [(2, "u2"), (1, "u1"), (3, "u3"), (4, "u4")]
        for index in (2, 1, 3, 4):
            MarkRouteFailure(API, index, now=1000.0)
        self.assertEqual(GetUsableRouteCandidates(API, candidates, now=1001.0), [(2, "u2")])
        self.assertEqual(GetUsableRouteCandidates(API, [], now=1001.0), [])

    def test_default_now_uses_monotonic(self):
        candidates = [(3, "u3"), (1, "u1"), (2, "u2"), (4, "u4")]
        MarkRouteFailure(API, 2)
        self.assertEqual([i for i, _ in GetUsableRouteCandidates(API, candidates)], [3, 1, 4])
        rf.ResetRouteHealth()
        self.assertEqual([i for i, _ in GetUsableRouteCandidates(API, candidates)], [3, 1, 2, 4])

    def test_success_and_reset_clear_scopes(self):
        candidates = [(3, "u3"), (1, "u1"), (2, "u2"), (4, "u4")]
        MarkRouteFailure(API, 2, now=1000.0)
        MarkRouteFailure(IMAGE, 2, now=1000.0)
        MarkRouteSuccess(API)
        self.assertEqual([i for i, _ in GetUsableRouteCandidates(API, candidates, now=1005.0)], [3, 1, 2, 4])
        self.assertEqual([i for i, _ in GetUsableRouteCandidates(IMAGE, candidates, now=1005.0)], [3, 1, 4])
        MarkRouteFailure(API, 2, now=1010.0)
        ResetRouteHealth(API)
        self.assertEqual([i for i, _ in GetUsableRouteCandidates(API, candidates, now=1011.0)], [3, 1, 2, 4])
        self.assertEqual([i for i, _ in GetUsableRouteCandidates(IMAGE, candidates, now=1011.0)], [3, 1, 4])
        ResetRouteHealth(IMAGE)
        self.assertEqual([i for i, _ in GetUsableRouteCandidates(IMAGE, candidates, now=1011.0)], [3, 1, 2, 4])
        MarkRouteFailure(API, 2, now=1020.0)
        MarkRouteFailure(IMAGE, 2, now=1020.0)
        ResetRouteHealth()
        self.assertEqual(GetUsableRouteCandidates(API, candidates, now=1021.0), candidates)
        self.assertEqual(GetUsableRouteCandidates(IMAGE, candidates, now=1021.0), candidates)


class AttachRouteFallbackTests(RouteFallbackTestBase):
    def test_disabled_or_non_allowlisted_does_not_attach(self):
        Setting.ProxySelectIndex.SetValue(2)
        Setting.GlobalRouteAutoFallback.SetValue(0)
        reqOff = FakeRouteReq(kind="api")
        self.assertFalse(AttachRouteFallback(reqOff))
        self.assertFalse(getattr(reqOff, "routeFallbackActive", False))
        self.assertFalse(hasattr(reqOff, "routeFallbackCandidates"))
        self.assertFalse(hasattr(reqOff, "routeFallbackKind"))
        Setting.GlobalRouteAutoFallback.SetValue(1)
        reqNone = FakeRouteReq(kind=None)
        self.assertFalse(AttachRouteFallback(reqNone))
        self.assertFalse(hasattr(reqNone, "routeFallbackCandidates"))
        reqUnknown = FakeRouteReq(kind="video")
        self.assertFalse(AttachRouteFallback(reqUnknown))
        self.assertFalse(hasattr(reqUnknown, "routeFallbackCandidates"))
        reqMissing = SimpleNamespace(url=reqOff.url, _routeBaseUrl=reqOff.url)
        self.assertFalse(AttachRouteFallback(reqMissing))
        self.assertFalse(hasattr(reqMissing, "routeFallbackCandidates"))

    def test_enabled_attach_sets_all_fields(self):
        Setting.ProxySelectIndex.SetValue(2)
        url = "https://www.cdnutc.cc/forum?aid=1&page=2"
        request = FakeRouteReq(kind="api", url=url)
        self.assertTrue(AttachRouteFallback(request))
        self.assertIs(request.routeFallbackActive, True)
        self.assertEqual(request.routeFallbackKind, API)
        self.assertEqual(request.routeFallbackOriginalIndex, 2)
        self.assertEqual(request.routeFallbackNextIndex, 1)
        self.assertEqual(request.routeFallbackAttempt, 0)
        self.assertIsNone(request.routeFallbackFirstStatus)
        self.assertEqual(request.routeFallbackCandidates, [
            (2, url),
            (1, "https://www.cdnbtd.cc/forum?aid=1&page=2"),
            (3, "https://www.cdngwc.net/forum?aid=1&page=2"),
            (4, "https://www.cdngwc.club/forum?aid=1&page=2"),
        ])

    def test_image_attach(self):
        Setting.ProxyImgSelectIndex.SetValue(1)
        url = "https://cdn-msp.jmapiproxy1.cc/media/photos/1.jpg"
        request = FakeRouteReq(kind="image", url=url)
        self.assertTrue(AttachRouteFallback(request))
        self.assertEqual(request.routeFallbackKind, IMAGE)
        self.assertEqual(request.routeFallbackOriginalIndex, 1)
        self.assertEqual([i for i, _ in request.routeFallbackCandidates], [1, 2, 3, 4])
        self.assertEqual(request.routeFallbackCandidates[0], (1, url))
        self.assertEqual(request.routeFallbackCandidates[1][1], "https://cdn-msp.jmapiproxy3.cc/media/photos/1.jpg")

    def test_attach_uses_route_base_url_not_wrapped_url(self):
        Setting.ProxySelectIndex.SetValue(6)
        clean = "https://www.cdngwc.net/album"
        wrapped = "https://jm2-api.jpacg.cc/www.cdngwc.net/album/"
        request = FakeRouteReq(kind="api", url=wrapped, baseUrl=clean)
        self.assertTrue(AttachRouteFallback(request))
        self.assertEqual([i for i, _ in request.routeFallbackCandidates], [6, 1, 2, 3, 4])
        self.assertEqual(request.routeFallbackCandidates[0], (6, wrapped))
        self.assertEqual(request.routeFallbackCandidates[1], (1, "https://www.cdnbtd.cc/album"))
        self.assertEqual(request.routeFallbackCandidates[3], (3, "https://www.cdngwc.net/album"))

    def test_attach_filters_cooling_and_keeps_current_only_when_all_cooling(self):
        Setting.ProxySelectIndex.SetValue(3)
        MarkRouteFailure(API, 2, now=time.monotonic())
        url = "https://www.cdngwc.net/search?q=1"
        request = FakeRouteReq(kind="api", url=url)
        self.assertTrue(AttachRouteFallback(request))
        self.assertEqual([i for i, _ in request.routeFallbackCandidates], [3, 1, 4])
        MarkRouteFailure(API, 1, now=time.monotonic())
        MarkRouteFailure(API, 4, now=time.monotonic())
        request2 = FakeRouteReq(kind="api", url=url)
        self.assertTrue(AttachRouteFallback(request2))
        self.assertEqual([i for i, _ in request2.routeFallbackCandidates], [3])
        self.assertIs(request2.routeFallbackActive, True)

    def test_attach_idempotent(self):
        request = self._attachFake("api", current=2)
        candidates = request.routeFallbackCandidates
        request.routeFallbackAttempt = 2
        request.routeFallbackNextIndex = 3
        self.assertTrue(AttachRouteFallback(request))
        self.assertEqual(request.routeFallbackAttempt, 2)
        self.assertEqual(request.routeFallbackNextIndex, 3)
        self.assertIs(request.routeFallbackCandidates, candidates)


class TryNextRouteTests(RouteFallbackTestBase):
    def test_advances_one_candidate_per_failure_and_marks_health(self):
        request = self._attachFake("api", current=3, url="https://www.cdngwc.net/search?q=1")
        self.assertEqual([i for i, _ in request.routeFallbackCandidates], [3, 1, 2, 4])
        self.assertTrue(TryNextRouteAfterFailure(request, Status.TimeOut))
        self.assertEqual(request.applied, [(1, "https://www.cdnbtd.cc/search?q=1")])
        self.assertEqual(request.url, "https://www.cdnbtd.cc/search?q=1")
        self.assertEqual(request.routeFallbackAttempt, 1)
        self.assertEqual(request.routeFallbackNextIndex, 2)
        healthProbe = [(1, "a"), (2, "b"), (3, "c"), (4, "d")]
        # 当前候选 3 失败被记录；首项 1 始终保留，3 被过滤
        self.assertEqual([i for i, _ in GetUsableRouteCandidates(API, healthProbe, now=time.monotonic())], [1, 2, 4])
        self.assertTrue(TryNextRouteAfterFailure(request, Status.Ok, 500))
        self.assertEqual(request.applied[-1], (2, "https://www.cdnutc.cc/search?q=1"))
        self.assertEqual(request.routeFallbackAttempt, 2)
        self.assertEqual(request.routeFallbackNextIndex, 3)
        self.assertTrue(TryNextRouteAfterFailure(request, Status.Ok, 503))
        self.assertEqual(request.applied[-1], (4, "https://www.cdngwc.club/search?q=1"))
        self.assertEqual(request.routeFallbackAttempt, 3)
        self.assertEqual(request.routeFallbackNextIndex, 4)
        # 候选耗尽：返回 False、不再 Apply、不越界
        self.assertFalse(TryNextRouteAfterFailure(request, Status.TimeOut))
        self.assertEqual(len(request.applied), 3)
        self.assertEqual(request.routeFallbackAttempt, 3)
        self.assertEqual(request.routeFallbackNextIndex, 4)
        self.assertEqual(request.url, "https://www.cdngwc.club/search?q=1")
        self.assertEqual([i for i, _ in GetUsableRouteCandidates(API, healthProbe, now=time.monotonic())], [1])

    def test_non_failure_status_does_not_advance_or_mark(self):
        request = self._attachFake("api", current=2)
        for status, code in (
            (Status.Error, 404),
            (Status.Error, 401),
            (Status.Error, 403),
            (Status.Ok, 200),
            (Status.Ok, 404),
            (Status.Ok, 401),
            (Status.Error, 400),
            (Status.Ok, 302),
            (Status.Error, 0),
        ):
            self.assertFalse(TryNextRouteAfterFailure(request, status, code), (status, code))
        self.assertEqual(request.applied, [])
        self.assertEqual(request.routeFallbackAttempt, 0)
        self.assertEqual(request.routeFallbackNextIndex, 1)
        self.assertEqual(request.url, "https://www.cdnutc.cc/search?q=1")
        healthProbe = [(1, "a"), (2, "b"), (3, "c"), (4, "d")]
        self.assertEqual([i for i, _ in GetUsableRouteCandidates(API, healthProbe, now=time.monotonic())], [1, 2, 3, 4])

    def test_error_with_http_failure_advances_without_force(self):
        request = self._attachFake("api", current=2)
        self.assertTrue(TryNextRouteAfterFailure(request, Status.Error, 500))
        self.assertEqual([i for i, _ in request.applied], [1])
        self.assertTrue(TryNextRouteAfterFailure(request, Status.Error, 408))
        self.assertEqual([i for i, _ in request.applied], [1, 3])
        self.assertFalse(TryNextRouteAfterFailure(request, Status.Error, 404))
        self.assertEqual([i for i, _ in request.applied], [1, 3])

    def test_force_advances_for_non_failure_status(self):
        request = self._attachFake("api", current=2)
        self.assertFalse(TryNextRouteAfterFailure(request, Status.Ok, 200))
        self.assertEqual(request.applied, [])
        self.assertTrue(TryNextRouteAfterFailure(request, Status.Ok, 200, force=True))
        self.assertEqual([i for i, _ in request.applied], [1])
        self.assertEqual(request.routeFallbackAttempt, 1)
        healthProbe = [(1, "a"), (2, "b"), (3, "c"), (4, "d")]
        # 当前候选 2 被记失败（force 分支同样记健康）
        self.assertEqual([i for i, _ in GetUsableRouteCandidates(API, healthProbe, now=time.monotonic())], [1, 3, 4])

    def test_switch_disabled_mid_chain_marks_but_stops(self):
        request = self._attachFake("api", current=3, url="https://www.cdngwc.net/search?q=1")
        Setting.GlobalRouteAutoFallback.SetValue(0)
        self.assertFalse(TryNextRouteAfterFailure(request, Status.TimeOut))
        self.assertEqual(request.applied, [])
        self.assertEqual(request.routeFallbackAttempt, 0)
        self.assertEqual(request.routeFallbackNextIndex, 1)
        self.assertEqual(request.url, "https://www.cdngwc.net/search?q=1")
        healthProbe = [(1, "a"), (2, "b"), (3, "c"), (4, "d")]
        # 当前候选 3 被记失败（开关关闭前已记录）；1/2/4 未冷却
        self.assertEqual([i for i, _ in GetUsableRouteCandidates(API, healthProbe, now=time.monotonic())], [1, 2, 4])

    def test_inactive_request_returns_false(self):
        Setting.ProxySelectIndex.SetValue(2)
        request = FakeRouteReq(kind="api")
        self.assertFalse(TryNextRouteAfterFailure(request, Status.TimeOut))
        self.assertFalse(TryNextRouteAfterFailure(request, Status.TimeOut, force=True))
        self.assertEqual(request.applied, [])
        self.assertFalse(TryNextRouteAfterFailure(SimpleNamespace(), Status.TimeOut))
        self.assertFalse(TryNextRouteAfterFailure(SimpleNamespace(routeFallbackActive=False), Status.TimeOut, force=True))

    def test_single_candidate_all_cooling_exhausts_after_current(self):
        Setting.ProxySelectIndex.SetValue(3)
        for index in (1, 2, 4):
            MarkRouteFailure(API, index, now=time.monotonic())
        url = "https://www.cdngwc.net/search?q=1"
        request = FakeRouteReq(kind="api", url=url)
        self.assertTrue(AttachRouteFallback(request))
        self.assertEqual([i for i, _ in request.routeFallbackCandidates], [3])
        self.assertFalse(TryNextRouteAfterFailure(request, Status.TimeOut))
        self.assertEqual(request.applied, [])
        self.assertEqual(request.routeFallbackAttempt, 0)
        self.assertEqual(request.url, url)
        healthProbe = [(1, "a"), (2, "b"), (3, "c"), (4, "d")]
        # 1/2/4 冷却 + 3 失败被记录；首项 1 始终保留，2/3/4 均被过滤
        self.assertEqual([i for i, _ in GetUsableRouteCandidates(API, healthProbe, now=time.monotonic())], [1])


class ReportRouteSuccessTests(RouteFallbackTestBase):
    def test_first_candidate_success_clears_health_without_saving_or_signal(self):
        fake = self._patchTaskObj()
        Setting.ProxySelectIndex.SetValue(2)
        self._clearIni()
        MarkRouteFailure(API, 3, now=time.monotonic())
        request = self._attachFake("api", current=2)
        self.assertEqual([i for i, _ in request.routeFallbackCandidates], [2, 1, 4])
        self.assertFalse(ReportRouteSuccess(request))
        self.assertEqual(Setting.ProxySelectIndex.value, 2)
        self.assertFalse(self._iniExists())
        self.assertEqual(fake.routeAutoSwitched.calls, [])
        healthProbe = [(1, "a"), (3, "c")]
        self.assertEqual([i for i, _ in GetUsableRouteCandidates(API, healthProbe, now=time.monotonic())], [1, 3])

    def test_switched_api_success_saves_persists_and_emits_once(self):
        fake = self._patchTaskObj()
        Setting.ProxyImgSelectIndex.SetValue(3)
        Setting.ProxySelectIndex.SetValue(2)
        self._clearIni()
        request = self._attachFake("api", current=2)
        self.assertTrue(TryNextRouteAfterFailure(request, Status.TimeOut))
        self.assertFalse(self._iniExists())
        self.assertTrue(ReportRouteSuccess(request))
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        self.assertEqual(Setting.ProxyImgSelectIndex.value, 3)
        self.assertEqual(int(self._iniValue("ProxySetting/ProxySelectIndex")), 1)
        self.assertIsNone(self._iniValue("ProxySetting/ProxyImgSelectIndex"))
        self.assertEqual(fake.routeAutoSwitched.calls, [("api", 1)])
        healthProbe = [(1, "a"), (2, "b")]
        self.assertEqual([i for i, _ in GetUsableRouteCandidates(API, healthProbe, now=time.monotonic())], [1, 2])

    def test_switched_image_success_saves_image_setting_and_emits(self):
        fake = self._patchTaskObj()
        Setting.ProxySelectIndex.SetValue(3)
        Setting.ProxyImgSelectIndex.SetValue(2)
        self._clearIni()
        request = self._attachFake("image", current=2)
        self.assertEqual([i for i, _ in request.routeFallbackCandidates], [2, 1, 3, 4])
        self.assertTrue(TryNextRouteAfterFailure(request, Status.TimeOut))
        self.assertEqual(request.applied, [(1, "https://cdn-msp.jmapiproxy1.cc/media/photos/1.jpg")])
        self.assertTrue(ReportRouteSuccess(request))
        self.assertEqual(Setting.ProxyImgSelectIndex.value, 1)
        self.assertEqual(Setting.ProxySelectIndex.value, 3)
        self.assertEqual(int(self._iniValue("ProxySetting/ProxyImgSelectIndex")), 1)
        self.assertIsNone(self._iniValue("ProxySetting/ProxySelectIndex"))
        self.assertEqual(fake.routeAutoSwitched.calls, [("image", 1)])

    def test_cas_does_not_overwrite_when_current_changed(self):
        fake = self._patchTaskObj()
        request = self._attachFake("api", current=2)
        self.assertTrue(TryNextRouteAfterFailure(request, Status.TimeOut))
        Setting.ProxySelectIndex.SetValue(3)
        self.assertFalse(ReportRouteSuccess(request))
        self.assertEqual(Setting.ProxySelectIndex.value, 3)
        self.assertEqual(fake.routeAutoSwitched.calls, [])
        # 当前值已等于目标成功线路（被并发请求提交）也不重复写/提示
        Setting.ProxySelectIndex.SetValue(2)
        request2 = self._attachFake("api", current=2)
        self.assertTrue(TryNextRouteAfterFailure(request2, Status.TimeOut))
        Setting.ProxySelectIndex.SetValue(1)
        self.assertFalse(ReportRouteSuccess(request2))
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        self.assertEqual(fake.routeAutoSwitched.calls, [])

    def test_same_as_original_or_out_of_range_not_saved(self):
        fake = self._patchTaskObj()
        Setting.ProxySelectIndex.SetValue(2)
        Setting.ProxyImgSelectIndex.SetValue(1)
        cases = [
            (API, 2, [(2, "u2"), (2, "u2-again")], "same index as original"),
            (API, 2, [(2, "u2"), (5, "u5")], "fallback index 5"),
            (API, 2, [(2, "u2"), (6, "u6")], "fallback index 6"),
            (API, 2, [(2, "u2"), (0, "u0")], "fallback index 0"),
            (IMAGE, 1, [(1, "i1"), (1, "i1-again")], "image same as original"),
            (IMAGE, 1, [(1, "i1"), (6, "i6")], "image fallback index 6"),
        ]
        for kind, original, candidates, label in cases:
            request = FakeRouteReq(kind=kind, url=candidates[0][1])
            request.routeFallbackActive = True
            request.routeFallbackKind = kind
            request.routeFallbackOriginalIndex = original
            request.routeFallbackCandidates = candidates
            request.routeFallbackAttempt = 1
            request.routeFallbackNextIndex = 2
            request.routeFallbackFirstStatus = None
            self.assertFalse(ReportRouteSuccess(request), label)
        self.assertEqual(Setting.ProxySelectIndex.value, 2)
        self.assertEqual(Setting.ProxyImgSelectIndex.value, 1)
        self.assertEqual(fake.routeAutoSwitched.calls, [])

    def test_inactive_or_unknown_kind_returns_false(self):
        fake = self._patchTaskObj()
        self.assertFalse(ReportRouteSuccess(FakeRouteReq(kind="api")))
        self.assertFalse(ReportRouteSuccess(SimpleNamespace()))
        request = FakeRouteReq(kind="api")
        request.routeFallbackActive = True
        request.routeFallbackKind = None
        request.routeFallbackAttempt = 1
        self.assertFalse(ReportRouteSuccess(request))
        self.assertEqual(fake.routeAutoSwitched.calls, [])

    def test_concurrent_requests_same_original_commit_and_emit_once(self):
        fake = self._patchTaskObj()
        Setting.ProxySelectIndex.SetValue(2)
        url = "https://www.cdnutc.cc/search?q=1"
        reqA = FakeRouteReq(kind="api", url=url)
        reqB = FakeRouteReq(kind="api", url=url)
        self.assertTrue(AttachRouteFallback(reqA))
        self.assertTrue(AttachRouteFallback(reqB))
        for request in (reqA, reqB):
            self.assertEqual(request.routeFallbackOriginalIndex, 2)
            self.assertTrue(TryNextRouteAfterFailure(request, Status.TimeOut))
        barrier = threading.Barrier(2)
        results = [None, None]

        def worker(slot, request):
            barrier.wait(timeout=5)
            results[slot] = ReportRouteSuccess(request)

        threads = [
            threading.Thread(target=worker, args=(0, reqA)),
            threading.Thread(target=worker, args=(1, reqB)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        self.assertEqual(sorted(results), [False, True])
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        self.assertEqual(int(self._iniValue("ProxySetting/ProxySelectIndex")), 1)
        self.assertEqual(fake.routeAutoSwitched.calls, [("api", 1)])
        healthProbe = [(1, "a"), (2, "b")]
        self.assertEqual([i for i, _ in GetUsableRouteCandidates(API, healthProbe, now=time.monotonic())], [1, 2])

    def test_different_original_second_request_ignored(self):
        fake = self._patchTaskObj()
        Setting.ProxySelectIndex.SetValue(3)
        reqB = FakeRouteReq(kind="api", url="https://www.cdngwc.net/search?q=1")
        self.assertTrue(AttachRouteFallback(reqB))
        Setting.ProxySelectIndex.SetValue(2)
        reqA = FakeRouteReq(kind="api", url="https://www.cdnutc.cc/search?q=1")
        self.assertTrue(AttachRouteFallback(reqA))
        self.assertEqual(reqA.routeFallbackOriginalIndex, 2)
        self.assertEqual(reqB.routeFallbackOriginalIndex, 3)
        self.assertTrue(TryNextRouteAfterFailure(reqA, Status.TimeOut))
        self.assertTrue(TryNextRouteAfterFailure(reqB, Status.TimeOut))
        self.assertTrue(ReportRouteSuccess(reqA))
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        self.assertEqual(fake.routeAutoSwitched.calls, [("api", 1)])
        self.assertFalse(ReportRouteSuccess(reqB))
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        self.assertEqual(fake.routeAutoSwitched.calls, [("api", 1)])


class CommitLockSerializationTests(RouteFallbackTestBase):
    """R14 LOW-01：分流 Setting 的 SetValue 与 ReportRouteSuccess 的 CAS 写入共用提交锁。"""

    def _assert_setvalue_waits_for_lock(self, setting, target, valueWhileHeld, expectedAfter):
        lock = rf.GetRouteCommitLock()
        started = threading.Event()
        done = threading.Event()
        errors = []

        def worker():
            started.set()
            try:
                setting.SetValue(target)
            except Exception as es:
                errors.append(es)
            finally:
                done.set()

        thread = threading.Thread(target=worker, daemon=True)
        acquired = False
        try:
            lock.acquire()
            acquired = True
            thread.start()
            self.assertTrue(started.wait(5), "SetValue worker did not start")
            self.assertFalse(done.wait(0.2), "SetValue must wait while commit lock is held")
            self.assertEqual(setting.value, valueWhileHeld)
            lock.release()
            acquired = False
            self.assertTrue(done.wait(5), "SetValue did not finish after lock release")
            thread.join(timeout=5)
        finally:
            if acquired:
                lock.release()
            thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(setting.value, expectedAfter)

    def test_route_settings_share_same_commit_lock(self):
        lock = rf.GetRouteCommitLock()
        self.assertIs(lock, rf._commitLock)
        self.assertIs(rf.GetRouteCommitLock(), lock)
        self.assertIs(Setting.ProxySelectIndex._commitLock, lock)
        self.assertIs(Setting.ProxyImgSelectIndex._commitLock, lock)
        # 只有 R14 两个分流 Setting 挂锁，其它 Setting 零变化
        for other in (Setting.GlobalRouteAutoFallback, Setting.IsHttpProxy, Setting.ApiTimeOut, Setting.ProxyIpValue):
            self.assertFalse(hasattr(other, "_commitLock"), other.tag)

    def test_manual_setvalue_waits_for_commit_lock_api_and_image(self):
        cases = (
            (Setting.ProxySelectIndex, "ProxySetting/ProxySelectIndex"),
            (Setting.ProxyImgSelectIndex, "ProxySetting/ProxyImgSelectIndex"),
        )
        for setting, iniKey in cases:
            with self.subTest(setting=iniKey):
                setting.SetValue(2)
                self._clearIni()
                self._assert_setvalue_waits_for_lock(setting, 4, 2, 4)
                self.assertEqual(int(self._iniValue(iniKey)), 4)
                # 相等早退也在锁内：值未变时 SetValue 同样须等待锁释放
                self._assert_setvalue_waits_for_lock(setting, 4, 4, 4)

    def test_manual_selection_holding_lock_blocks_report_and_prevents_overwrite(self):
        fake = self._patchTaskObj()
        request = self._attachFake("api", current=2)
        self.assertTrue(TryNextRouteAfterFailure(request, Status.TimeOut))
        self.assertEqual(request.routeFallbackOriginalIndex, 2)
        lock = rf.GetRouteCommitLock()
        manualHasLock = threading.Event()
        reportStarted = threading.Event()
        reportDone = threading.Event()
        releaseManual = threading.Event()
        reportResult = []
        errors = []

        def manual_worker():
            try:
                with lock:
                    # 模拟用户手动改选 4：SetValue 在已持锁的同线程内可重入写盘
                    Setting.ProxySelectIndex.SetValue(4)
                    manualHasLock.set()
                    releaseManual.wait(5)
            except Exception as es:
                errors.append(("manual", es))

        def report_worker():
            reportStarted.set()
            try:
                reportResult.append(ReportRouteSuccess(request))
            except Exception as es:
                errors.append(("report", es))
            finally:
                reportDone.set()

        manualThread = threading.Thread(target=manual_worker, daemon=True)
        reportThread = threading.Thread(target=report_worker, daemon=True)
        try:
            manualThread.start()
            self.assertTrue(manualHasLock.wait(5))
            self.assertEqual(Setting.ProxySelectIndex.value, 4)
            reportThread.start()
            self.assertTrue(reportStarted.wait(5))
            # Report 先等提交锁，不能抢在手动改选前查看 original
            self.assertFalse(reportDone.wait(0.15), "ReportRouteSuccess must wait for the commit lock")
            releaseManual.set()
            manualThread.join(timeout=5)
            reportThread.join(timeout=5)
        finally:
            releaseManual.set()
            manualThread.join(timeout=5)
            reportThread.join(timeout=5)
        self.assertFalse(manualThread.is_alive())
        self.assertFalse(reportThread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(reportResult, [False])
        self.assertEqual(Setting.ProxySelectIndex.value, 4)
        self.assertEqual(int(self._iniValue("ProxySetting/ProxySelectIndex")), 4)
        self.assertEqual(fake.routeAutoSwitched.calls, [])

    def test_user_setvalue_after_background_commit_is_not_lost(self):
        fake = self._patchTaskObj()
        request = self._attachFake("api", current=2)
        self.assertTrue(TryNextRouteAfterFailure(request, Status.TimeOut))
        lock = rf.GetRouteCommitLock()
        started = threading.Event()
        done = threading.Event()
        errors = []

        def user_worker():
            started.set()
            try:
                Setting.ProxySelectIndex.SetValue(4)
            except Exception as es:
                errors.append(es)
            finally:
                done.set()

        thread = threading.Thread(target=user_worker, daemon=True)
        acquired = False
        try:
            lock.acquire()
            acquired = True
            thread.start()
            self.assertTrue(started.wait(5))
            # 后台先完成“切到 1”的 CAS 写盘与 emit；用户 SetValue(4) 在锁外等待
            self.assertTrue(ReportRouteSuccess(request))
            self.assertEqual(Setting.ProxySelectIndex.value, 1)
            self.assertEqual(fake.routeAutoSwitched.calls, [("api", 1)])
            self.assertFalse(done.wait(0.15), "user SetValue must wait for the backend commit lock")
            lock.release()
            acquired = False
            self.assertTrue(done.wait(5))
            thread.join(timeout=5)
        finally:
            if acquired:
                lock.release()
            thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        # 用户后续手动选 4 生效且持久化，未被后台 1 覆盖/丢失
        self.assertEqual(Setting.ProxySelectIndex.value, 4)
        self.assertEqual(int(self._iniValue("ProxySetting/ProxySelectIndex")), 4)
        self.assertEqual(fake.routeAutoSwitched.calls, [("api", 1)])


class RealRouteAutoSwitchedSignalTests(RouteFallbackTestBase):
    def test_report_route_success_emits_real_qt_signal(self):
        Setting.ProxySelectIndex.SetValue(2)
        url = "https://www.cdnutc.cc/search?q=1"
        request = FakeRouteReq(kind="api", url=url)
        self.assertTrue(AttachRouteFallback(request))
        self.assertTrue(TryNextRouteAfterFailure(request, Status.TimeOut))
        received = []

        def slot(kind, index):
            received.append((kind, index))

        signal = TaskBase.taskObj.routeAutoSwitched
        signal.connect(slot)
        try:
            self.assertTrue(ReportRouteSuccess(request))
            APP.processEvents()
        finally:
            signal.disconnect(slot)
        self.assertEqual(received, [("api", 1)])
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        # 断开后不再收到旧连接通知
        Setting.ProxySelectIndex.SetValue(2)
        request2 = FakeRouteReq(kind="api", url=url)
        self.assertTrue(AttachRouteFallback(request2))
        self.assertTrue(TryNextRouteAfterFailure(request2, Status.TimeOut))
        self.assertTrue(ReportRouteSuccess(request2))
        APP.processEvents()
        self.assertEqual(received, [("api", 1)])
        self.assertEqual(Setting.ProxySelectIndex.value, 1)


class AllowlistTests(RouteFallbackTestBase):
    def _allServerReqClasses(self):
        classes = {}
        for _name, obj in inspect.getmembers(req, inspect.isclass):
            if obj is req.ServerReq:
                continue
            if issubclass(obj, req.ServerReq) and obj.__module__ == req.__name__:
                classes[obj.__name__] = obj
        return classes

    def test_allowlist_exactly_17_api_plus_1_image(self):
        classes = self._allServerReqClasses()
        expectedOther = EXPECTED_WRITE_REQUESTS | EXPECTED_LOGIN_REQUESTS | EXPECTED_AUX_REQUESTS | EXPECTED_DEAD_READ_REQUESTS
        self.assertEqual(len(classes), 50)
        self.assertEqual(set(classes), EXPECTED_API_ALLOWLIST | {"DownloadBookReq"} | expectedOther)
        enabled = {name for name, cls in classes.items() if getattr(cls, "AutoRouteFallback", None) is not None}
        self.assertEqual(enabled, EXPECTED_API_ALLOWLIST | {"DownloadBookReq"})
        self.assertEqual(len(enabled), 18)
        for name in sorted(EXPECTED_API_ALLOWLIST):
            self.assertEqual(getattr(classes[name], "AutoRouteFallback", None), API, name)
        self.assertEqual(getattr(classes["DownloadBookReq"], "AutoRouteFallback", None), IMAGE)
        for name in sorted(expectedOther):
            self.assertIsNone(getattr(classes[name], "AutoRouteFallback", None), name)

    def test_write_side_effect_classes_explicitly_none(self):
        for name in sorted(EXPECTED_WRITE_REQUESTS):
            self.assertIsNone(getattr(getattr(req, name), "AutoRouteFallback", None), name)
        for name in sorted(EXPECTED_DEAD_READ_REQUESTS):
            self.assertIsNone(getattr(getattr(req, name), "AutoRouteFallback", None), name)
        for name in sorted(EXPECTED_LOGIN_REQUESTS):
            self.assertIsNone(getattr(getattr(req, name), "AutoRouteFallback", None), name)
        for name in sorted(EXPECTED_AUX_REQUESTS):
            self.assertIsNone(getattr(getattr(req, name), "AutoRouteFallback", None), name)

    def test_class_defaults_and_scramble_body_kind(self):
        self.assertIsNone(req.ServerReq.AutoRouteFallback)
        self.assertIs(req.ServerReq.routeFallbackActive, False)
        self.assertEqual(req.ServerReq.AutoRouteBodyKind, "json")
        self.assertEqual(req.GetBookEpsScrambleReq2.AutoRouteFallback, API)
        self.assertEqual(req.GetBookEpsScrambleReq2.AutoRouteBodyKind, "text")
        for name, cls in self._allServerReqClasses().items():
            if name != "GetBookEpsScrambleReq2":
                self.assertEqual(getattr(cls, "AutoRouteBodyKind", None), "json", name)

    def test_get_auto_route_kind_on_real_requests(self):
        Setting.ProxySelectIndex.SetValue(2)
        self.assertEqual(GetAutoRouteKind(req.GetSearchReq2("x")), API)
        self.assertEqual(GetAutoRouteKind(req.ReadBookInfoReq2("1", "2", 0)), API)
        self.assertEqual(GetAutoRouteKind(req.GetBookEpsScrambleReq2("1", 0, "2")), API)
        self.assertEqual(GetAutoRouteKind(req.GetBookInfoReq2("1")), API)
        self.assertEqual(GetAutoRouteKind(req.DownloadBookReq("https://cdn-msp.jmapiproxy1.cc/a.jpg")), IMAGE)
        self.assertIsNone(GetAutoRouteKind(req.AddAndDelFavoritesReq2("1")))
        self.assertIsNone(GetAutoRouteKind(req.GetBookEpsInfoReq2("1", "2", 0)))
        self.assertIsNone(GetAutoRouteKind(req.GetBlogsReq2()))
        self.assertIsNone(GetAutoRouteKind(req.DnsOverHttpsReq()))


class ApplyRouteCandidateTests(RouteFallbackTestBase):
    def test_download_book_candidate_clears_old_proxy_fields_and_reset_url(self):
        Setting.ProxyImgSelectIndex.SetValue(6)
        Setting.IsHttpProxy.SetValue(1)
        Setting.HttpProxy.SetValue("http://127.0.0.1:7890")
        Setting.EnableDoh.SetValue(1)
        owner = QtOwner()
        owner.dohIpDict = {
            "cdn-msp.jmapiproxy1.cc": ["104.18.1.1"],
            "cdn-msp.jmapiproxy3.cc": ["104.18.1.3"],
            "jm2-img.jpacg.cc": ["104.18.1.6"],
        }
        rawUrl = "https://cdn-msp.jmapiproxy3.cc/media/photos/7_3x4.jpg"
        request = req.DownloadBookReq(rawUrl)
        self.assertEqual(request._routeBaseUrl, rawUrl)
        self.assertEqual(request.proxyUrl, "jm2-img.jpacg.cc")
        self.assertFalse(request.isCdnIp)
        self.assertEqual(request.resetUrl, ["https://cdn-msp.jmapiproxy3.cc/media/photos/7.jpg"])
        server = Server.__new__(Server)
        server._PrepareRequest(request)
        self.assertTrue(request.routeFallbackActive)
        self.assertEqual(request.url, "https://jm2-img.jpacg.cc/cdn-msp.jmapiproxy3.cc/media/photos/7_3x4.jpg")
        self.assertEqual(request.proxyUrl, "jm2-img.jpacg.cc")
        self.assertEqual(request.resetUrl, ["https://jm2-img.jpacg.cc/cdn-msp.jmapiproxy3.cc/media/photos/7.jpg"])
        expectedProxy = {"http": "http://127.0.0.1:7890", "https": "http://127.0.0.1:7890"}
        self.assertEqual(request.proxy, expectedProxy)
        headersBefore = dict(request.headers)
        proxyBefore = dict(request.proxy)
        self.assertTrue(AttachRouteFallback(request))
        self.assertEqual([i for i, _ in request.routeFallbackCandidates], [6, 1, 2, 3, 4])
        self.assertEqual(request.routeFallbackCandidates[1][1], "https://cdn-msp.jmapiproxy1.cc/media/photos/7_3x4.jpg")
        self.assertTrue(TryNextRouteAfterFailure(request, Status.TimeOut))
        self.assertEqual(request.url, "https://cdn-msp.jmapiproxy1.cc/media/photos/7_3x4.jpg")
        self.assertEqual(request.proxyUrl, "")
        self.assertFalse(request.isCdnIp)
        self.assertFalse(request.isOtherCloudFlare)
        self.assertEqual(request.resetUrl, [])
        self.assertEqual(request.resetIndex, 0)
        self.assertEqual(request.ipList, ["104.18.1.1"])
        self.assertTrue(request.isDohIp)
        resolve = request.curl_opt.get(CurlOpt.RESOLVE)
        self.assertIsNotNone(resolve)
        self.assertIn("cdn-msp.jmapiproxy1.cc:443:104.18.1.1", resolve)
        self.assertIn(CurlOpt.CONNECTTIMEOUT, request.curl_opt)
        self.assertIn(CurlOpt.LOW_SPEED_LIMIT, request.curl_opt)
        self.assertEqual(request.proxy, proxyBefore)
        self.assertEqual(request.headers, headersBefore)
        self.assertTrue(request.isImg)
        self.assertFalse(request.isApi)
        self.assertEqual(request.method, "Download")
        self.assertIs(request.isReset, False)

    def test_api_candidate_from_six_clears_proxy_and_keeps_user_proxy(self):
        Setting.ProxySelectIndex.SetValue(6)
        Setting.IsHttpProxy.SetValue(1)
        Setting.HttpProxy.SetValue("http://127.0.0.1:7890")
        request = req.GetSearchReq2("x")
        server = Server.__new__(Server)
        server._PrepareRequest(request)
        self.assertTrue(request.routeFallbackActive)
        self.assertEqual(request.proxyUrl, "jm2-api.jpacg.cc")
        self.assertTrue(request.url.startswith("https://jm2-api.jpacg.cc/www.cdngwc.net/search/?"))
        headersBefore = dict(request.headers)
        proxyBefore = dict(request.proxy)
        self.assertEqual(proxyBefore, {"http": "http://127.0.0.1:7890", "https": "http://127.0.0.1:7890"})
        self.assertTrue(TryNextRouteAfterFailure(request, Status.TimeOut))
        self.assertEqual(request.url, "https://www.cdnbtd.cc/search/?search_query=x&page=1&o=mr&lang=CN")
        self.assertEqual(request.proxyUrl, "")
        self.assertFalse(request.isCdnIp)
        self.assertFalse(request.isOtherCloudFlare)
        self.assertEqual(request.resetUrl, [])
        self.assertEqual(request.resetIndex, 0)
        self.assertEqual(request.ipList, [])
        self.assertFalse(request.isDohIp)
        self.assertNotIn(CurlOpt.RESOLVE, request.curl_opt)
        self.assertEqual(request.curl_opt.get(CurlOpt.HTTP_VERSION), 3)
        self.assertEqual(request.proxy, proxyBefore)
        self.assertEqual(request.headers, headersBefore)
        self.assertTrue(request.isApi)
        self.assertFalse(request.isImg)
        self.assertEqual(request.method, "GET")
        self.assertIs(request.isReset, False)

    def test_api_candidate_from_cdn_index_clears_cdn_ip(self):
        Setting.ProxySelectIndex.SetValue(5)
        Setting.ProxyIpValue.SetValue("9.9.9.9, 9.9.9.8")
        Setting.EnableDoh.SetValue(1)
        request = req.GetCategoryReq2()
        self.assertTrue(request.isCdnIp)
        self.assertEqual(request.ipList, ["9.9.9.9", "9.9.9.8"])
        resolveBefore = request.curl_opt.get(CurlOpt.RESOLVE)
        self.assertIsNotNone(resolveBefore)
        self.assertTrue(any("9.9.9.9" in item for item in resolveBefore))
        self.assertTrue(AttachRouteFallback(request))
        self.assertEqual([i for i, _ in request.routeFallbackCandidates], [5, 1, 2, 4])
        self.assertTrue(TryNextRouteAfterFailure(request, Status.TimeOut))
        self.assertEqual(request.url, "https://www.cdnbtd.cc/categories/?lang=CN")
        self.assertEqual(request.proxyUrl, "")
        self.assertFalse(request.isCdnIp)
        self.assertFalse(request.isOtherCloudFlare)
        self.assertEqual(request.ipList, [])
        self.assertFalse(request.isDohIp)
        self.assertNotIn(CurlOpt.RESOLVE, request.curl_opt)
        self.assertEqual(request.resetUrl, [])
        self.assertEqual(request.resetIndex, 0)

    def test_download_book_cache_bust_preserved_in_route_base_url(self):
        raw = "https://cdn-msp.jmapiproxy3.cc/media/photos/9.jpg"
        req.ServerReq.SPACE_PIC.add(raw)
        try:
            request = req.DownloadBookReq(raw)
        finally:
            req.ServerReq.SPACE_PIC.discard(raw)
        self.assertTrue(request.url.startswith(raw + "?v="))
        self.assertEqual(request._routeBaseUrl, request.url)


if __name__ == "__main__":
    unittest.main()
