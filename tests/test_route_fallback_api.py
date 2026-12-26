# -*- coding: utf-8 -*-
"""R14 核心：Server._Send 只读 API 自动切换分流端到端测试（fake sessionPool / fake session / fake handler）。

全部离线：tmpdir 配置 + fake 网络响应；不启动 _runner / GUI / 真实网络；不读写真实 config.ini。
"""
import asyncio
import logging
import os
import shutil
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

import curl_cffi.requests.exceptions as curlExceptions
from curl_cffi import CurlInfo, CurlOpt
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

APP = QApplication.instance() or QApplication([])
logging.getLogger().addHandler(logging.NullHandler())

from config.global_config import GlobalConfig
from config.setting import Setting
from qt_owner import QtOwner
from server import req
from server import route_fallback as rf
from server.server import Server, Task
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

OK_JSON = b'{"code":200,"data":{"id":"1"}}'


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


class FakeRawResponse(object):
    def __init__(self, statusCode=200, content=OK_JSON, text=None):
        self.status_code = statusCode
        self.content = content
        if text is None:
            if isinstance(content, (bytes, bytearray)):
                text = bytes(content).decode("utf-8", errors="replace")
            else:
                text = str(content)
        self.text = text
        self.infos = {CurlInfo.STARTTRANSFER_TIME: 0.0}
        self.headers = {}


class FakeSession(object):
    def __init__(self, behaviors):
        self.behaviors = dict(behaviors)
        self.urls = []
        self.kwargs = []
        self.missing = []

    async def get(self, url, **kwargs):
        self.urls.append(url)
        self.kwargs.append(kwargs)
        if url not in self.behaviors:
            self.missing.append(url)
            raise AssertionError("unexpected request url: {}".format(url))
        behavior = self.behaviors[url]
        if callable(behavior) and not isinstance(behavior, FakeRawResponse):
            behavior = behavior(url)
        if isinstance(behavior, BaseException):
            raise behavior
        return behavior


class FakeEntry(object):
    def __init__(self, session):
        self.session = session


class FakeSessionPool(object):
    def __init__(self, session):
        self.session = session
        self.acquired = []
        self.retired = []
        self.released = 0

    async def Acquire(self, request):
        self.acquired.append({
            "url": request.url,
            "proxyUrl": request.proxyUrl,
            "isCdnIp": bool(request.isCdnIp),
            "isOtherCloudFlare": bool(request.isOtherCloudFlare),
            "ipList": list(request.ipList or []),
            "isDohIp": bool(request.isDohIp),
            "curl_opt": dict(request.curl_opt or {}),
            "resetUrl": list(request.resetUrl or []),
            "resetIndex": request.resetIndex,
            "proxy": dict(request.proxy) if isinstance(request.proxy, dict) else request.proxy,
            "headers": dict(request.headers) if isinstance(request.headers, dict) else request.headers,
            "isReset": bool(request.isReset),
        })
        return FakeEntry(self.session)

    async def RetireEntry(self, entry, reason=""):
        self.retired.append(reason)

    async def Release(self, entry):
        self.released += 1


class RecordingHandler(object):
    def __init__(self):
        self.calls = []

    def __call__(self, task):
        raw = getattr(task.res, "raw", None)
        self.calls.append(SimpleNamespace(
            status=task.status,
            raw=raw,
            res=task.res,
            url=task.req.url,
            statusCode=getattr(raw, "status_code", None),
            content=getattr(raw, "content", None),
        ))


class TrailingSlashApiReq(req.ServerReq):
    """测试专用：真实 ServerReq 子类，允许构造无 query 的 API URL 以触发 6 号 SetIndex 追加尾斜杠。"""

    AutoRouteFallback = "api"

    def __init__(self, url):
        super(TrailingSlashApiReq, self).__init__(url, {}, "GET")


class RouteFallbackApiTestBase(unittest.TestCase):
    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-route-api-")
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
        self.server = Server.__new__(Server)
        # Server 是 Singleton：__new__ 返回全局单例。先备份真实 handler，tearDown 原样还原，
        # 避免本测试的 fake handler 覆盖污染后续测试（如 test_update_disabled 的 handler 审计）。
        self._handlerBackup = self.server.handler
        self.server.handler = {}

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
        self.server.handler = self._handlerBackup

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

    def _suffix(self, request, current):
        base = GlobalConfig.GetApiUrl2(current)
        self.assertTrue(request._routeBaseUrl.startswith(base), request._routeBaseUrl)
        return request._routeBaseUrl[len(base):]

    def runSend(self, request, behaviors, handler=None, fake=None, server=None):
        server = server or self.server
        handler = handler if handler is not None else RecordingHandler()
        fake = fake if fake is not None else FakeTaskObj()
        session = FakeSession(behaviors)
        pool = FakeSessionPool(session)
        server.handler = {request.__class__.__name__: handler}
        task = Task(request)
        with mock.patch.object(TaskBase, "taskObj", fake):
            response = asyncio.run(server._Send(task, 0, pool))
        self.assertEqual(session.missing, [], "unexpected URLs requested: {!r}".format(session.missing))
        self.assertEqual([entry["url"] for entry in pool.acquired], session.urls)
        self.assertEqual(pool.released, len(session.urls))
        return SimpleNamespace(
            response=response,
            task=task,
            handler=handler,
            pool=pool,
            session=session,
            fake=fake,
        )


class ApiFallbackEndToEndTests(RouteFallbackApiTestBase):
    def test_timeout_then_candidate1_ok_switches_saves_prompts(self):
        Setting.ProxySelectIndex.SetValue(2)
        request = req.GetSearchReq2("x")
        self.server._PrepareRequest(request)
        self.assertTrue(request.routeFallbackActive)
        self.assertEqual([i for i, _ in request.routeFallbackCandidates], [2, 1, 3, 4])
        suffix = self._suffix(request, 2)
        urls = {i: GlobalConfig.GetApiUrl2(i) + suffix for i in (2, 1, 3, 4)}
        self.assertEqual([u for _i, u in request.routeFallbackCandidates], [urls[2], urls[1], urls[3], urls[4]])
        self._clearIni()
        ok = FakeRawResponse(200, b'{"code":200,"data":{"id":"1"}}')
        result = self.runSend(request, {urls[2]: curlExceptions.Timeout("simulated timeout"), urls[1]: ok})
        self.assertEqual(result.session.urls, [urls[2], urls[1]])
        self.assertEqual(result.pool.retired, ["timeout"])
        self.assertEqual(len(result.handler.calls), 1)
        call = result.handler.calls[0]
        self.assertEqual(call.status, Status.Ok)
        self.assertIs(call.raw, ok)
        self.assertEqual(call.url, urls[1])
        self.assertEqual([entry[1] for entry in result.fake.statuApiBack.calls], [Status.TimeOut, Status.Ok])
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        self.assertEqual(int(self._iniValue("ProxySetting/ProxySelectIndex")), 1)
        self.assertEqual(result.fake.routeAutoSwitched.calls, [("api", 1)])
        self.assertIs(result.response.raw, ok)

    def test_http_500_then_candidate1_ok_switches_saves_prompts(self):
        Setting.ProxySelectIndex.SetValue(2)
        request = req.GetSearchReq2("x")
        self.server._PrepareRequest(request)
        suffix = self._suffix(request, 2)
        urls = {i: GlobalConfig.GetApiUrl2(i) + suffix for i in (2, 1, 3, 4)}
        self._clearIni()
        body500 = b"<html><body>500 Internal Server Error</body></html>"
        ok = FakeRawResponse(200, b'{"code":200}')
        result = self.runSend(request, {urls[2]: FakeRawResponse(500, body500), urls[1]: ok})
        self.assertEqual(result.session.urls, [urls[2], urls[1]])
        self.assertEqual(result.pool.retired, [])
        self.assertEqual(len(result.handler.calls), 1)
        call = result.handler.calls[0]
        self.assertEqual(call.status, Status.Ok)
        self.assertIs(call.raw, ok)
        self.assertEqual(call.url, urls[1])
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        self.assertEqual(int(self._iniValue("ProxySetting/ProxySelectIndex")), 1)
        self.assertEqual(result.fake.routeAutoSwitched.calls, [("api", 1)])

    def test_timeout_then_candidate1_404_stops_and_restores_first_timeout(self):
        Setting.ProxySelectIndex.SetValue(2)
        request = req.GetSearchReq2("x")
        self.server._PrepareRequest(request)
        suffix = self._suffix(request, 2)
        urls = {i: GlobalConfig.GetApiUrl2(i) + suffix for i in (2, 1, 3, 4)}
        self._clearIni()
        notFound = FakeRawResponse(404, b"not found")
        result = self.runSend(request, {urls[2]: curlExceptions.Timeout("simulated timeout"), urls[1]: notFound})
        self.assertEqual(result.session.urls, [urls[2], urls[1]])
        self.assertEqual(len(result.handler.calls), 1)
        call = result.handler.calls[0]
        self.assertEqual(call.status, Status.TimeOut)
        self.assertEqual(call.raw, "")
        self.assertIsNot(call.raw, notFound)
        self.assertIsNot(call.statusCode, 404)
        self.assertEqual(call.url, urls[1])
        self.assertEqual(Setting.ProxySelectIndex.value, 2)
        self.assertFalse(self._iniExists())
        self.assertEqual(result.fake.routeAutoSwitched.calls, [])
        self.assertEqual([entry[1] for entry in result.fake.statuApiBack.calls], [Status.TimeOut, Status.Ok])

    def test_first_candidate_401_403_404_single_attempt(self):
        for http in (401, 403, 404):
            with self.subTest(http=http):
                Setting.ProxySelectIndex.SetValue(2)
                request = req.GetSearchReq2("x")
                self.server._PrepareRequest(request)
                suffix = self._suffix(request, 2)
                urls = {i: GlobalConfig.GetApiUrl2(i) + suffix for i in (2, 1, 3, 4)}
                self._clearIni()
                rawResp = FakeRawResponse(http, b"denied")
                result = self.runSend(request, {urls[2]: rawResp})
                self.assertEqual(result.session.urls, [urls[2]])
                self.assertEqual(len(result.handler.calls), 1)
                call = result.handler.calls[0]
                self.assertEqual(call.status, Status.Ok)
                self.assertIs(call.raw, rawResp)
                self.assertEqual(call.statusCode, http)
                self.assertEqual(call.url, urls[2])
                self.assertNotIn(urls[1], result.session.urls)
                self.assertEqual(Setting.ProxySelectIndex.value, 2)
                self.assertFalse(self._iniExists())
                self.assertEqual(result.fake.routeAutoSwitched.calls, [])

    def test_business_error_200_not_switched_or_saved(self):
        # 首候选 HTTP 200 + 业务错误：只发 1 次；原 200 响应交 handler；不保存不提示
        for body in (b'{"code":500,"data":""}', b'{"code":401}', b'{"code":404}'):
            with self.subTest(firstCandidateBody=body):
                Setting.ProxySelectIndex.SetValue(2)
                request = req.GetSearchReq2("x")
                self.server._PrepareRequest(request)
                suffix = self._suffix(request, 2)
                urls = {i: GlobalConfig.GetApiUrl2(i) + suffix for i in (2, 1, 3, 4)}
                self._clearIni()
                rawResp = FakeRawResponse(200, body)
                result = self.runSend(request, {urls[2]: rawResp})
                self.assertEqual(result.session.urls, [urls[2]])
                self.assertEqual(len(result.handler.calls), 1)
                call = result.handler.calls[0]
                self.assertEqual(call.status, Status.Ok)
                self.assertIs(call.raw, rawResp)
                self.assertEqual(call.statusCode, 200)
                self.assertEqual(call.content, body)
                self.assertEqual(call.url, urls[2])
                self.assertEqual(Setting.ProxySelectIndex.value, 2)
                self.assertFalse(self._iniExists())
                self.assertEqual(result.fake.routeAutoSwitched.calls, [])
        # 首候选 TimeOut -> 候选1 200 + 业务错误：共 2 次；恢复首候选 TimeOut；不保存不提示
        for body in (b'{"code":500,"data":""}', b'{"code":401}', b'{"code":404}'):
            with self.subTest(afterTimeoutBody=body):
                Setting.ProxySelectIndex.SetValue(2)
                request = req.GetSearchReq2("x")
                self.server._PrepareRequest(request)
                suffix = self._suffix(request, 2)
                urls = {i: GlobalConfig.GetApiUrl2(i) + suffix for i in (2, 1, 3, 4)}
                self._clearIni()
                business = FakeRawResponse(200, body)
                result = self.runSend(request, {urls[2]: curlExceptions.Timeout("simulated timeout"), urls[1]: business})
                self.assertEqual(result.session.urls, [urls[2], urls[1]])
                self.assertEqual(len(result.handler.calls), 1)
                call = result.handler.calls[0]
                self.assertEqual(call.status, Status.TimeOut)
                self.assertEqual(call.raw, "")
                self.assertIsNot(call.raw, business)
                self.assertEqual(call.statusCode, None)
                self.assertEqual(Setting.ProxySelectIndex.value, 2)
                self.assertFalse(self._iniExists())
                self.assertEqual(result.fake.routeAutoSwitched.calls, [])

    def test_timeout_then_empty_or_html_then_candidate3_ok(self):
        for badBody in (b"", b"<html>blocked</html>", b"{not-json", b"[1,2]"):
            with self.subTest(badBody=badBody):
                Setting.ProxySelectIndex.SetValue(2)
                request = req.GetSearchReq2("x")
                self.server._PrepareRequest(request)
                suffix = self._suffix(request, 2)
                urls = {i: GlobalConfig.GetApiUrl2(i) + suffix for i in (2, 1, 3, 4)}
                self._clearIni()
                bad = FakeRawResponse(200, badBody)
                ok = FakeRawResponse(200, b'{"code":200,"data":{"hit":3}}')
                result = self.runSend(request, {
                    urls[2]: curlExceptions.Timeout("simulated timeout"),
                    urls[1]: bad,
                    urls[3]: ok,
                })
                self.assertEqual(result.session.urls, [urls[2], urls[1], urls[3]])
                self.assertEqual(len(result.handler.calls), 1)
                call = result.handler.calls[0]
                self.assertEqual(call.status, Status.Ok)
                self.assertIs(call.raw, ok)
                self.assertEqual(call.url, urls[3])
                self.assertEqual(request.routeFallbackAttempt, 2)
                self.assertEqual(request.routeFallbackNextIndex, 3)
                self.assertEqual(Setting.ProxySelectIndex.value, 3)
                self.assertEqual(int(self._iniValue("ProxySetting/ProxySelectIndex")), 3)
                self.assertEqual(result.fake.routeAutoSwitched.calls, [("api", 3)])
                self.assertEqual([entry[1] for entry in result.fake.statuApiBack.calls], [Status.TimeOut, Status.Ok, Status.Ok])

    def test_switch_off_old_behavior_single_attempt_no_save_no_signal(self):
        Setting.ProxySelectIndex.SetValue(2)
        Setting.GlobalRouteAutoFallback.SetValue(0)
        request = req.GetSearchReq2("x")
        self.server._PrepareRequest(request)
        self.assertFalse(getattr(request, "routeFallbackActive", False))
        self.assertNotIn("routeFallbackActive", request.__dict__)
        self.assertNotIn("routeFallbackCandidates", request.__dict__)
        suffix = self._suffix(request, 2)
        urls = {i: GlobalConfig.GetApiUrl2(i) + suffix for i in (2, 1, 3, 4)}
        self._clearIni()
        result = self.runSend(request, {urls[2]: curlExceptions.Timeout("simulated timeout")})
        self.assertEqual(result.session.urls, [urls[2]])
        self.assertEqual(len(result.handler.calls), 1)
        call = result.handler.calls[0]
        self.assertEqual(call.status, Status.TimeOut)
        self.assertEqual(call.raw, "")
        self.assertEqual(Setting.ProxySelectIndex.value, 2)
        self.assertFalse(self._iniExists())
        self.assertEqual(result.fake.routeAutoSwitched.calls, [])

    def test_switch_off_mid_chain_stops_with_original_error(self):
        Setting.ProxySelectIndex.SetValue(2)
        Setting.GlobalRouteAutoFallback.SetValue(1)
        request = req.GetSearchReq2("x")
        self.server._PrepareRequest(request)
        self.assertTrue(request.routeFallbackActive)
        suffix = self._suffix(request, 2)
        urls = {i: GlobalConfig.GetApiUrl2(i) + suffix for i in (2, 1, 3, 4)}
        self._clearIni()

        def turnOffThenTimeout(url):
            Setting.GlobalRouteAutoFallback.SetValue(0)
            return curlExceptions.Timeout("timeout after switch off")

        result = self.runSend(request, {urls[2]: turnOffThenTimeout})
        self.assertEqual(result.session.urls, [urls[2]])
        self.assertEqual(len(result.handler.calls), 1)
        call = result.handler.calls[0]
        self.assertEqual(call.status, Status.TimeOut)
        self.assertEqual(call.raw, "")
        self.assertEqual(request.url, urls[2])
        self.assertEqual(request.routeFallbackAttempt, 0)
        self.assertEqual(Setting.GlobalRouteAutoFallback.value, 0)
        self.assertEqual(Setting.ProxySelectIndex.value, 2)
        self.assertEqual(int(self._iniValue("ProxySetting/GlobalRouteAutoFallback")), 0)
        self.assertIsNone(self._iniValue("ProxySetting/ProxySelectIndex"))
        self.assertEqual(result.fake.routeAutoSwitched.calls, [])

    def test_all_candidates_fail_restores_first_error_and_health_cooldown(self):
        Setting.ProxySelectIndex.SetValue(2)
        request = req.GetSearchReq2("x")
        self.server._PrepareRequest(request)
        suffix = self._suffix(request, 2)
        urls = {i: GlobalConfig.GetApiUrl2(i) + suffix for i in (2, 1, 3, 4)}
        self._clearIni()
        result = self.runSend(request, {
            urls[2]: curlExceptions.Timeout("timeout-2"),
            urls[1]: FakeRawResponse(500, b"<html>500</html>"),
            urls[3]: FakeRawResponse(502, b"<html>502</html>"),
            urls[4]: curlExceptions.Timeout("timeout-4"),
        })
        self.assertEqual(result.session.urls, [urls[2], urls[1], urls[3], urls[4]])
        self.assertEqual(len(result.handler.calls), 1)
        call = result.handler.calls[0]
        self.assertEqual(call.status, Status.TimeOut)
        self.assertEqual(call.raw, "")
        self.assertEqual(Setting.ProxySelectIndex.value, 2)
        self.assertFalse(self._iniExists())
        self.assertEqual(result.fake.routeAutoSwitched.calls, [])
        # 冷却生效：同健康下新请求只尝试当前线路一次
        request2 = req.GetSearchReq2("x")
        self.server._PrepareRequest(request2)
        self.assertTrue(request2.routeFallbackActive)
        self.assertEqual([i for i, _ in request2.routeFallbackCandidates], [2])
        result2 = self.runSend(request2, {urls[2]: curlExceptions.Timeout("cooldown-timeout")})
        self.assertEqual(result2.session.urls, [urls[2]])
        self.assertEqual(len(result2.handler.calls), 1)
        self.assertEqual(result2.handler.calls[0].status, Status.TimeOut)
        self.assertEqual(Setting.ProxySelectIndex.value, 2)
        self.assertFalse(self._iniExists())
        self.assertEqual(result2.fake.routeAutoSwitched.calls, [])
        # 清健康后恢复全部候选；成功再次切换保存
        rf.ResetRouteHealth()
        request3 = req.GetSearchReq2("x")
        self.server._PrepareRequest(request3)
        self.assertEqual([i for i, _ in request3.routeFallbackCandidates], [2, 1, 3, 4])
        result3 = self.runSend(request3, {
            urls[2]: curlExceptions.Timeout("timeout-again"),
            urls[1]: FakeRawResponse(200, b'{"code":200}'),
        })
        self.assertEqual(result3.session.urls, [urls[2], urls[1]])
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        self.assertEqual(int(self._iniValue("ProxySetting/ProxySelectIndex")), 1)
        self.assertEqual(result3.fake.routeAutoSwitched.calls, [("api", 1)])

    def test_concurrent_two_requests_same_original_commit_and_emit_once(self):
        Setting.ProxySelectIndex.SetValue(2)
        reqA = req.GetSearchReq2("x")
        self.server._PrepareRequest(reqA)
        reqB = req.GetSearchReq2("x")
        self.server._PrepareRequest(reqB)
        for request in (reqA, reqB):
            self.assertEqual(request.routeFallbackOriginalIndex, 2)
        suffix = self._suffix(reqA, 2)
        urls = {i: GlobalConfig.GetApiUrl2(i) + suffix for i in (2, 1, 3, 4)}
        self._clearIni()
        sharedFake = FakeTaskObj()
        handlerA = RecordingHandler()
        handlerB = RecordingHandler()
        resA = self.runSend(
            reqA,
            {urls[2]: curlExceptions.Timeout("A-timeout"), urls[1]: FakeRawResponse(200, b'{"code":200,"who":"A"}')},
            handler=handlerA,
            fake=sharedFake,
        )
        self.assertEqual(resA.session.urls, [urls[2], urls[1]])
        self.assertEqual(len(handlerA.calls), 1)
        self.assertEqual(handlerA.calls[0].status, Status.Ok)
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        self.assertEqual(sharedFake.routeAutoSwitched.calls, [("api", 1)])
        resB = self.runSend(
            reqB,
            {urls[2]: curlExceptions.Timeout("B-timeout"), urls[1]: FakeRawResponse(200, b'{"code":200,"who":"B"}')},
            handler=handlerB,
            fake=sharedFake,
        )
        self.assertEqual(resB.session.urls, [urls[2], urls[1]])
        self.assertEqual(len(handlerA.calls), 1)
        self.assertEqual(len(handlerB.calls), 1)
        self.assertEqual(handlerB.calls[0].status, Status.Ok)
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        self.assertEqual(sharedFake.routeAutoSwitched.calls, [("api", 1)])
        self.assertEqual(int(self._iniValue("ProxySetting/ProxySelectIndex")), 1)

    def test_switch_fields_consistent_with_acquire(self):
        Setting.ProxySelectIndex.SetValue(2)
        Setting.IsHttpProxy.SetValue(1)
        Setting.HttpProxy.SetValue("http://127.0.0.1:7890")
        request = req.GetSearchReq2("x")
        expectedProxy = {"http": "http://127.0.0.1:7890", "https": "http://127.0.0.1:7890"}
        headersBefore = dict(request.headers)
        proxyBefore = dict(request.proxy)
        self.assertEqual(proxyBefore, expectedProxy)
        self.server._PrepareRequest(request)
        suffix = self._suffix(request, 2)
        urls = {i: GlobalConfig.GetApiUrl2(i) + suffix for i in (2, 1, 3, 4)}
        self._clearIni()
        ok = FakeRawResponse(200, b'{"code":200}')
        result = self.runSend(request, {urls[2]: curlExceptions.Timeout("simulated timeout"), urls[1]: ok})
        self.assertEqual(result.session.urls, [urls[2], urls[1]])
        self.assertEqual([s["url"] for s in result.pool.acquired], [urls[2], urls[1]])
        first, second = result.pool.acquired
        self.assertEqual(first["url"], urls[2])
        self.assertEqual(first["proxyUrl"], "")
        self.assertFalse(first["isCdnIp"])
        self.assertEqual(first["resetUrl"], [])
        self.assertEqual(first["proxy"], proxyBefore)
        self.assertEqual(first["headers"], headersBefore)
        self.assertEqual(second["url"], urls[1])
        self.assertEqual(second["url"], "https://www.cdnbtd.cc/search/?search_query=x&page=1&o=mr&lang=CN")
        self.assertEqual(second["proxyUrl"], "")
        self.assertFalse(second["isCdnIp"])
        self.assertFalse(second["isOtherCloudFlare"])
        self.assertEqual(second["resetUrl"], [])
        self.assertEqual(second["resetIndex"], 0)
        self.assertEqual(second["ipList"], list(request.ipList))
        self.assertEqual(second["curl_opt"], dict(request.curl_opt))
        self.assertEqual(second["proxy"], proxyBefore)
        self.assertEqual(second["headers"], headersBefore)
        for kwargs in result.session.kwargs:
            self.assertEqual(kwargs["proxies"], proxyBefore)
        self.assertEqual(len(result.session.kwargs), 2)
        self.assertEqual(result.session.kwargs[0]["timeout"], request.timeout)
        self.assertEqual(result.session.kwargs[1]["timeout"], request.timeout)
        self.assertEqual(request.url, urls[1])
        self.assertEqual(request.proxyUrl, "")
        self.assertFalse(request.isCdnIp)
        self.assertEqual(request.ipList, [])
        self.assertNotIn(CurlOpt.RESOLVE, request.curl_opt)
        self.assertEqual(request.proxy, proxyBefore)
        self.assertEqual(request.headers, headersBefore)
        self.assertTrue(request.isApi)
        self.assertFalse(request.isImg)
        self.assertEqual(request.method, "GET")
        self.assertIs(request.isReset, False)
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        self.assertEqual(int(self._iniValue("ProxySetting/ProxySelectIndex")), 1)
        self.assertEqual(result.fake.routeAutoSwitched.calls, [("api", 1)])

    def test_six_reverse_proxy_first_attempt_wrapped_and_fallbacks_clean(self):
        Setting.ProxySelectIndex.SetValue(6)
        request = req.GetSearchReq2("x")
        cleanBase = "https://www.cdngwc.net/search/?search_query=x&page=1&o=mr&lang=CN"
        self.assertEqual(request._routeBaseUrl, cleanBase)
        self.assertEqual(request.proxyUrl, "jm2-api.jpacg.cc")
        self.server._PrepareRequest(request)
        wrapped = "https://jm2-api.jpacg.cc/www.cdngwc.net/search/?search_query=x&page=1&o=mr&lang=CN"
        self.assertEqual(request.url, wrapped)
        self.assertEqual([i for i, _ in request.routeFallbackCandidates], [6, 1, 2, 3, 4])
        candidateUrls = [u for _i, u in request.routeFallbackCandidates]
        suffix = self._suffix(request, 6)
        clean = {i: GlobalConfig.GetApiUrl2(i) + suffix for i in (1, 2, 3, 4)}
        self.assertEqual(candidateUrls[0], wrapped)
        self.assertEqual(candidateUrls[1:], [clean[1], clean[2], clean[3], clean[4]])
        self.assertEqual(clean[3], cleanBase)
        self.assertTrue(all("jm2-api.jpacg.cc" not in u for u in candidateUrls[1:]))
        self._clearIni()
        ok = FakeRawResponse(200, b'{"code":200}')
        result = self.runSend(request, {wrapped: curlExceptions.Timeout("wrapped timeout"), clean[1]: ok})
        self.assertEqual(result.session.urls, [wrapped, clean[1]])
        self.assertEqual([s["url"] for s in result.pool.acquired], [wrapped, clean[1]])
        self.assertEqual(result.pool.acquired[0]["proxyUrl"], "jm2-api.jpacg.cc")
        self.assertEqual(result.pool.acquired[1]["url"], clean[1])
        self.assertEqual(result.pool.acquired[1]["proxyUrl"], "")
        self.assertFalse(result.pool.acquired[1]["isCdnIp"])
        self.assertEqual(result.pool.acquired[1]["resetUrl"], [])
        self.assertEqual(result.pool.acquired[1]["resetIndex"], 0)
        self.assertEqual(len(result.handler.calls), 1)
        self.assertIs(result.handler.calls[0].raw, ok)
        self.assertEqual(result.handler.calls[0].status, Status.Ok)
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        self.assertEqual(int(self._iniValue("ProxySetting/ProxySelectIndex")), 1)
        self.assertEqual(result.fake.routeAutoSwitched.calls, [("api", 1)])

    def test_six_reverse_proxy_added_trailing_slash_not_in_fallbacks(self):
        Setting.ProxySelectIndex.SetValue(6)
        request = TrailingSlashApiReq("https://www.cdngwc.net/categories")
        self.assertEqual(request._routeBaseUrl, "https://www.cdngwc.net/categories")
        self.assertEqual(request.url, "https://www.cdngwc.net/categories/")
        self.assertEqual(request.proxyUrl, "jm2-api.jpacg.cc")
        self.server._PrepareRequest(request)
        wrapped = "https://jm2-api.jpacg.cc/www.cdngwc.net/categories/"
        self.assertEqual(request.url, wrapped)
        self.assertEqual(request.routeFallbackCandidates, [
            (6, wrapped),
            (1, "https://www.cdnbtd.cc/categories"),
            (2, "https://www.cdnutc.cc/categories"),
            (3, "https://www.cdngwc.net/categories"),
            (4, "https://www.cdngwc.club/categories"),
        ])
        self._clearIni()
        ok = FakeRawResponse(200, b'{"code":200}')
        clean1 = "https://www.cdnbtd.cc/categories"
        result = self.runSend(request, {wrapped: curlExceptions.Timeout("wrapped timeout"), clean1: ok})
        self.assertEqual(result.session.urls, [wrapped, clean1])
        self.assertEqual([s["url"] for s in result.pool.acquired], [wrapped, clean1])
        self.assertEqual(result.pool.acquired[0]["proxyUrl"], "jm2-api.jpacg.cc")
        self.assertEqual(result.pool.acquired[1]["url"], clean1)
        self.assertEqual(result.pool.acquired[1]["proxyUrl"], "")
        self.assertEqual(len(result.handler.calls), 1)
        self.assertIs(result.handler.calls[0].raw, ok)
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        self.assertEqual(int(self._iniValue("ProxySetting/ProxySelectIndex")), 1)
        self.assertEqual(result.fake.routeAutoSwitched.calls, [("api", 1)])

    def test_first_candidate_200_ok_direct_success_no_save_no_signal(self):
        Setting.ProxySelectIndex.SetValue(2)
        rf.MarkRouteFailure(rf.API, 1, now=time.monotonic())
        request = req.GetSearchReq2("x")
        self.server._PrepareRequest(request)
        self.assertEqual([i for i, _ in request.routeFallbackCandidates], [2, 3, 4])
        suffix = self._suffix(request, 2)
        urls = {i: GlobalConfig.GetApiUrl2(i) + suffix for i in (2, 1, 3, 4)}
        self._clearIni()
        ok = FakeRawResponse(200, b'{"code":200,"data":{"ok":true}}')
        result = self.runSend(request, {urls[2]: ok})
        self.assertEqual(result.session.urls, [urls[2]])
        self.assertEqual(len(result.handler.calls), 1)
        call = result.handler.calls[0]
        self.assertEqual(call.status, Status.Ok)
        self.assertIs(call.raw, ok)
        self.assertEqual(call.url, urls[2])
        self.assertEqual(request.routeFallbackAttempt, 0)
        self.assertEqual(Setting.ProxySelectIndex.value, 2)
        self.assertFalse(self._iniExists())
        self.assertEqual(result.fake.routeAutoSwitched.calls, [])
        # 首候选成功也清该 kind 健康
        healthProbe = [(1, "a"), (2, "b"), (3, "c"), (4, "d")]
        self.assertEqual([i for i, _ in rf.GetUsableRouteCandidates(rf.API, healthProbe, now=time.monotonic())], [1, 2, 3, 4])

    def test_scramble_text_body_kind_end_to_end(self):
        # 200 非空 JS 文本即 ok，不要求 JSON envelope；首候选直接成功不保存不提示
        Setting.ProxySelectIndex.SetValue(2)
        request = req.GetBookEpsScrambleReq2("book", 0, "eps")
        self.server._PrepareRequest(request)
        self.assertEqual(request.AutoRouteBodyKind, "text")
        suffix = self._suffix(request, 2)
        urls = {i: GlobalConfig.GetApiUrl2(i) + suffix for i in (2, 1, 3, 4)}
        self._clearIni()
        ok = FakeRawResponse(200, b"var scramble_id = 220980;")
        result = self.runSend(request, {urls[2]: ok})
        self.assertEqual(result.session.urls, [urls[2]])
        self.assertEqual(len(result.handler.calls), 1)
        self.assertEqual(result.handler.calls[0].status, Status.Ok)
        self.assertIs(result.handler.calls[0].raw, ok)
        self.assertEqual(Setting.ProxySelectIndex.value, 2)
        self.assertFalse(self._iniExists())
        self.assertEqual(result.fake.routeAutoSwitched.calls, [])
        # 首候选 200 空 body → retry；候选1 非空 JS → ok 并保存切换
        request2 = req.GetBookEpsScrambleReq2("book", 0, "eps")
        self.server._PrepareRequest(request2)
        self._clearIni()
        ok2 = FakeRawResponse(200, b"var scramble_id = 220981;")
        result2 = self.runSend(request2, {urls[2]: FakeRawResponse(200, b""), urls[1]: ok2})
        self.assertEqual(result2.session.urls, [urls[2], urls[1]])
        self.assertEqual(len(result2.handler.calls), 1)
        self.assertEqual(result2.handler.calls[0].status, Status.Ok)
        self.assertIs(result2.handler.calls[0].raw, ok2)
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        self.assertEqual(int(self._iniValue("ProxySetting/ProxySelectIndex")), 1)
        self.assertEqual(result2.fake.routeAutoSwitched.calls, [("api", 1)])


if __name__ == "__main__":
    unittest.main()
