# -*- coding: utf-8 -*-
"""R14：图片/下载图片超时自动切换内置分流（DownloadBookHandler active 分支）回归测试。

全离线：真实 DownloadBookReq + 真实 route_fallback（AttachRouteFallback / ReportRouteSuccess /
TryNextRouteAfterFailure），fake session 返回 fake stream response 或抛 curl_cffi 异常，
patch user_handler.Server 记录 ReDownload 并以新 Task 继续调用 handler；
Setting 指向临时目录，不联网、不写真实配置/用户目录、不下载真实图片。
"""
import logging
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
from curl_cffi import CurlInfo
from curl_cffi.requests import exceptions as curl_exceptions

APP = QApplication.instance() or QApplication([])
logging.getLogger().addHandler(logging.NullHandler())

from config.global_config import GlobalConfig
from config.setting import Setting
from server import req, route_fallback, user_handler
from server.server import Task
from task.qt_task import TaskBase
from tools.status import Status
from tools.str import Str
from tools.tool import ToolUtil


# 测试专用 backParam（Signal(int, ...) 必须为 int，且用不常见值避免与其他测试的 view 槽冲突）
TEST_BACK_PARAM = 987654321
# 合法图片数据（>=20 字节）；GetPictureSize 已 patch，不依赖真实解码
VALID_BODY = b"\xff\xd8" + b"\x00" * 62 + b"\xff\xd9"
SHORT_BODY = b"x" * 10

RESET_SETTINGS = (
    Setting.ProxyImgSelectIndex,
    Setting.ProxySelectIndex,
    Setting.GlobalRouteAutoFallback,
    Setting.EnableDoh,
)


def reset_setting_value(setting):
    setting._value = setting.defaultV
    setting.setV = setting.defaultV
    setting.autoValue = 0


class SignalRecorder(object):
    """连接 Qt Signal，记录每次 emit 的位置参数；同线程直连，emit 即落记录。"""

    def __init__(self, signal):
        self.calls = []
        self._signal = signal
        signal.connect(self._onSignal)

    def _onSignal(self, *args):
        self.calls.append(tuple(args))

    def disconnect(self):
        try:
            self._signal.disconnect(self._onSignal)
        except Exception:
            pass


class FakeResponse(object):
    """curl_cffi stream 响应的最小替身：status_code/headers/infos/aiter_content/aclose。"""

    def __init__(self, status_code=200, body=b"", headers=None, chunks=None, stream_error=None, infos=None):
        self.status_code = status_code
        self.headers = headers if headers is not None else {}
        self.infos = infos if infos is not None else {CurlInfo.STARTTRANSFER_TIME: 0.01}
        self._body = body
        self._chunks = chunks
        self._stream_error = stream_error
        self.closed = False

    async def aiter_content(self):
        if self._chunks is not None:
            for chunk in self._chunks:
                yield chunk
        elif self._body:
            yield self._body
        if self._stream_error is not None:
            raise self._stream_error

    async def aclose(self):
        self.closed = True


class ScriptedSession(object):
    """按调用顺序返回预设响应或抛预设异常；callable 可用于在失败瞬间改 Setting。"""

    def __init__(self, actions):
        self.actions = list(actions)
        self.calls = []

    async def get(self, url, **kwargs):
        index = len(self.calls)
        self.calls.append({"url": url, "kwargs": kwargs})
        if index >= len(self.actions):
            raise AssertionError("ScriptedSession 收到计划外请求 #{}: {}".format(index + 1, url))
        action = self.actions[index]
        if callable(action):
            action = action(url, index)
        if isinstance(action, BaseException):
            raise action
        return action

    def urls(self):
        return [call["url"] for call in self.calls]


class FakeDownloadServer(object):
    """替换 user_handler.Server：ReDownload 记录当前 req 状态并入队一个新 Task。"""

    def __init__(self, session):
        self.session = session
        self.pending = []
        self.redownloads = []

    def ReDownload(self, task):
        self.redownloads.append({
            "url": task.req.url,
            "attempt": getattr(task.req, "routeFallbackAttempt", None),
            "isReset": bool(getattr(task.req, "isReset", False)),
            "resetCnt": task.req.resetCnt,
            "resetUrl": list(getattr(task.req, "resetUrl", []) or []),
            "backParam": task.backParam,
        })
        newTask = Task(task.req, task.backParam, task.cacheAndLoadPath, task.loadPath)
        newTask._session = self.session
        self.pending.append(newTask)


class DownloadImageRouteFallbackTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-r14-image-")
        self._cfgPatcher = mock.patch.object(Setting, "GetConfigPath", return_value=self.tmpDir)
        self._cfgPatcher.start()
        Setting.InitLoadSetting()
        route_fallback.ResetRouteHealth()
        self._spacePicBefore = set(req.ServerReq.SPACE_PIC)
        self.addCleanup(self._cleanup)

        self.backParam = TEST_BACK_PARAM
        self.downloadRecorder = SignalRecorder(TaskBase.taskObj.downloadBack)
        self.switchRecorder = SignalRecorder(TaskBase.taskObj.routeAutoSwitched)
        self.addCleanup(self._disconnectRecorders)

        self._picSizePatcher = mock.patch.object(ToolUtil, "GetPictureSize", return_value=(100, 100, 1, False))
        self._picSizePatcher.start()
        self.addCleanup(self._picSizePatcher.stop)

    def _disconnectRecorders(self):
        self.downloadRecorder.disconnect()
        self.switchRecorder.disconnect()

    def _cleanup(self):
        route_fallback.ResetRouteHealth()
        req.ServerReq.SPACE_PIC.clear()
        req.ServerReq.SPACE_PIC.update(self._spacePicBefore)
        try:
            self._cfgPatcher.stop()
        except Exception:
            pass
        for setting in RESET_SETTINGS:
            reset_setting_value(setting)
        shutil.rmtree(self.tmpDir, ignore_errors=True)

    # ------------------------------------------------------------------ 工具
    def _newRequest(self, name="12345", index=2, attach=True, expectActive=True, resetCnt=1, url=None):
        """构造真实 DownloadBookReq 并按需 AttachRouteFallback（当前分流 index 默认 2）。"""
        Setting.ProxyImgSelectIndex.SetValue(index)
        if url is None:
            url = "{}/media/photos/{}.jpg".format(GlobalConfig.GetImgUrl2(index), name)
        # saveParam 默认 (0,0,"") 为真值会触发 TaskMulti 超分线程等待；测试传 None 跳过超分/保存
        request = req.DownloadBookReq(url, saveParam=None, resetCnt=resetCnt)
        if attach:
            attached = route_fallback.AttachRouteFallback(request)
            if expectActive:
                self.assertTrue(attached, "R14 AttachRouteFallback 应激活图片请求")
                self.assertIs(getattr(request, "routeFallbackActive", False), True)
                self.assertEqual(getattr(request, "routeFallbackKind", None), "image")
                self.assertEqual(getattr(request, "routeFallbackAttempt", 0), 0)
                self.assertIsNone(getattr(request, "routeFallbackFirstStatus", "missing"))
            else:
                self.assertFalse(attached)
                self.assertIs(getattr(request, "routeFallbackActive", False), False)
        return request

    async def _drive(self, request, session, maxSteps=12):
        """模拟 Server._Download + ReDownload：每次尝试前 resetCnt 自减，同一 req 串行跑完。"""
        fakeServer = FakeDownloadServer(session)
        task = Task(request, self.backParam)
        task._session = session
        with mock.patch.object(user_handler, "Server", return_value=fakeServer):
            for _ in range(maxSteps):
                request.resetCnt -= 1  # 对齐 Server._Download：进入 handler 前自减
                await user_handler.DownloadBookHandler()(task)
                if not fakeServer.pending:
                    break
                task = fakeServer.pending.pop(0)
            else:
                self.fail("ReDownload 流程异常：未在 {} 步内结束".format(maxSteps))
        return fakeServer

    def _downloadCalls(self):
        return [call for call in self.downloadRecorder.calls if call and call[0] == self.backParam]

    def _negativeEmits(self):
        return [call for call in self._downloadCalls() if call[1] < 0]

    def _negativeStatuses(self):
        return [call[1] for call in self._negativeEmits()]

    def _successEmits(self):
        return [call for call in self._downloadCalls() if call[1] == 0 and call[3]]

    def _switchCalls(self):
        return [tuple(call) for call in self.switchRecorder.calls]

    def _assertPersistedImageIndex(self, expected):
        settings = QSettings(os.path.join(self.tmpDir, "config.ini"), QSettings.Format.IniFormat)
        settings.sync()
        self.assertEqual(int(settings.value("ProxySetting/ProxyImgSelectIndex")), expected)

    def _assertSuccess(self, fakeServer, expectedBody=VALID_BODY):
        self.assertEqual(
            self._successEmits(),
            [(self.backParam, 0, len(expectedBody), expectedBody)],
        )

    # ------------------------------------------------------------------ 1. 超时→候选1成功
    async def test_timeout_then_candidate1_success_switches_saves_signal_once(self):
        request = self._newRequest("timeout_then_success")
        candidates = list(request.routeFallbackCandidates)
        self.assertEqual([item[0] for item in candidates], [2, 1, 3, 4])
        self.assertEqual(candidates[0][1], request.url)
        session = ScriptedSession([curl_exceptions.Timeout("timed out"), FakeResponse(200, VALID_BODY)])
        fakeServer = await self._drive(request, session)

        # 候选顺序：当前 2 → 1；只尝试这两次；旧 resetUrl 未混入
        self.assertEqual(session.urls(), [candidates[0][1], candidates[1][1]])
        self.assertEqual(len(fakeServer.redownloads), 1)
        self.assertEqual(fakeServer.redownloads[0]["url"], candidates[1][1])
        self.assertEqual(fakeServer.redownloads[0]["attempt"], 1)
        self.assertEqual(fakeServer.redownloads[0]["backParam"], self.backParam)
        self.assertTrue(fakeServer.redownloads[0]["isReset"])
        self.assertTrue(request.isReset)
        self.assertEqual(request.routeFallbackAttempt, 1)
        self.assertEqual(request.routeFallbackFirstStatus, Status.TimeOut)
        self.assertEqual(request.resetUrl, [])
        self.assertEqual(request.routeFallbackCandidates, candidates)

        # 失败轮 emit -Resetting；最终仅一次成功 emit (0, size, data)
        self.assertEqual(self._negativeStatuses(), [-Status.Resetting])
        self._assertSuccess(fakeServer)
        self.assertEqual(len(self._successEmits()), 1)

        # 保存 + 落盘 + 信号一次
        self.assertEqual(Setting.ProxyImgSelectIndex.value, 1)
        self._assertPersistedImageIndex(1)
        self.assertEqual(self._switchCalls(), [("image", 1)])
        self.assertEqual(Setting.GlobalRouteAutoFallback.value, 1)

    # ------------------------------------------------------------------ 2. HTTP 500→候选1成功
    async def test_http_500_then_candidate1_success_switches(self):
        request = self._newRequest("http500_then_success")
        candidates = list(request.routeFallbackCandidates)
        session = ScriptedSession([FakeResponse(500), FakeResponse(200, VALID_BODY)])
        fakeServer = await self._drive(request, session)

        self.assertEqual(session.urls(), [candidates[0][1], candidates[1][1]])
        self.assertEqual(len(fakeServer.redownloads), 1)
        self.assertEqual(fakeServer.redownloads[0]["url"], candidates[1][1])
        self.assertTrue(fakeServer.redownloads[0]["isReset"])
        self.assertEqual(request.routeFallbackFirstStatus, Status.Error)
        self.assertEqual(request.routeFallbackAttempt, 1)
        self.assertEqual(self._negativeStatuses(), [-Status.Resetting])
        self._assertSuccess(fakeServer)
        self.assertEqual(Setting.ProxyImgSelectIndex.value, 1)
        self._assertPersistedImageIndex(1)
        self.assertEqual(self._switchCalls(), [("image", 1)])

    async def test_http_500_switches_and_candidate_403_restores_first_error(self):
        request = self._newRequest("http500_then_403")
        candidates = list(request.routeFallbackCandidates)
        session = ScriptedSession([FakeResponse(500), FakeResponse(403), FakeResponse(200, VALID_BODY)])
        fakeServer = await self._drive(request, session)

        # 候选1 的 403 不再换线、不再尝试候选3；终态发首败（Error）而非更早的旧行为空转
        self.assertEqual(session.urls(), [candidates[0][1], candidates[1][1]])
        self.assertEqual(len(fakeServer.redownloads), 1)
        self.assertEqual(request.routeFallbackAttempt, 1)
        self.assertEqual(request.routeFallbackFirstStatus, Status.Error)
        self.assertEqual(self._negativeStatuses(), [-Status.Resetting, -Status.Error])
        self.assertEqual(self._successEmits(), [])
        self.assertEqual(Setting.ProxyImgSelectIndex.value, 2)
        self._assertPersistedImageIndex(2)
        self.assertEqual(self._switchCalls(), [])

    # ------------------------------------------------------------------ 3. 首候选 404/403 不切
    async def _runFirstHttpNoSwitch(self, statusCode, name, expectFirstStatus=None):
        request = self._newRequest(name)
        candidates = list(request.routeFallbackCandidates)
        self.assertEqual(request.resetUrl, [])
        session = ScriptedSession([FakeResponse(statusCode), FakeResponse(200, VALID_BODY)])
        fakeServer = await self._drive(request, session)

        self.assertEqual(session.urls(), [candidates[0][1]])
        self.assertEqual(fakeServer.redownloads, [])
        self.assertEqual(self._negativeStatuses(), [-Status.Error])
        self.assertEqual(self._successEmits(), [])
        self.assertEqual(request.routeFallbackAttempt, 0)
        # 404/403 分支与首次 401 等非线路类 HTTP 失败均不记首败（firstStatus 保持 None）
        self.assertEqual(request.routeFallbackFirstStatus, expectFirstStatus)
        self.assertEqual(Setting.ProxyImgSelectIndex.value, 2)
        self._assertPersistedImageIndex(2)
        self.assertEqual(self._switchCalls(), [])

    async def test_http_404_first_candidate_does_not_switch(self):
        await self._runFirstHttpNoSwitch(404, "first_404")

    async def test_http_403_first_candidate_does_not_switch(self):
        await self._runFirstHttpNoSwitch(403, "first_403")

    async def test_http_401_first_candidate_does_not_switch(self):
        await self._runFirstHttpNoSwitch(401, "first_401")

    async def test_http_404_with_3x4_uses_legacy_reset_url_same_host_and_never_switches(self):
        Setting.ProxyImgSelectIndex.SetValue(2)
        base = GlobalConfig.GetImgUrl2(2)
        url3x4 = base + "/media/albums/123_3x4.jpg"
        fullSizeUrl = base + "/media/albums/123.jpg"
        request = self._newRequest(url=url3x4)
        self.assertEqual(request.resetUrl, [fullSizeUrl])
        candidates = list(request.routeFallbackCandidates)
        self.assertEqual(candidates[0][1], url3x4)
        session = ScriptedSession([FakeResponse(404), FakeResponse(404), FakeResponse(200, VALID_BODY)])
        fakeServer = await self._drive(request, session)

        # 404 只走既有 resetUrl（同 host 去 _3x4），第二次仍 404 则终止；绝不换到其他分流
        self.assertEqual(session.urls(), [url3x4, fullSizeUrl])
        self.assertEqual(len(fakeServer.redownloads), 1)
        self.assertEqual(fakeServer.redownloads[0]["url"], fullSizeUrl)
        self.assertTrue(fakeServer.redownloads[0]["isReset"])
        self.assertEqual(request.routeFallbackAttempt, 0)
        self.assertEqual(request.routeFallbackFirstStatus, None)
        self.assertEqual(self._negativeStatuses(), [-Status.Resetting, -Status.Error])
        self.assertEqual(self._successEmits(), [])
        self.assertEqual(Setting.ProxyImgSelectIndex.value, 2)
        self.assertEqual(self._switchCalls(), [])

    # ------------------------------------------------------------------ 4. 超时→候选 404/401 恢复首败 TimeOut
    async def test_timeout_then_candidate_404_restores_first_timeout_without_next_candidate(self):
        request = self._newRequest("timeout_then_404")
        candidates = list(request.routeFallbackCandidates)
        session = ScriptedSession([
            curl_exceptions.Timeout("timed out"),
            FakeResponse(404),
            FakeResponse(200, VALID_BODY),
        ])
        fakeServer = await self._drive(request, session)

        # 只尝试 2 个候选：候选1 的 404 不触发后续候选，也不保存/提示
        self.assertEqual(session.urls(), [candidates[0][1], candidates[1][1]])
        self.assertEqual(len(fakeServer.redownloads), 1)
        self.assertEqual(request.routeFallbackAttempt, 1)
        self.assertEqual(request.routeFallbackFirstStatus, Status.TimeOut)
        self.assertEqual(self._negativeStatuses(), [-Status.Resetting, -Status.TimeOut])
        self.assertEqual(self._successEmits(), [])
        self.assertEqual(Setting.ProxyImgSelectIndex.value, 2)
        self._assertPersistedImageIndex(2)
        self.assertEqual(self._switchCalls(), [])

    async def test_timeout_then_candidate_401_restores_first_timeout_without_next_candidate(self):
        request = self._newRequest("timeout_then_401")
        candidates = list(request.routeFallbackCandidates)
        session = ScriptedSession([
            curl_exceptions.Timeout("timed out"),
            FakeResponse(401),
            FakeResponse(200, VALID_BODY),
        ])
        fakeServer = await self._drive(request, session)

        self.assertEqual(session.urls(), [candidates[0][1], candidates[1][1]])
        self.assertEqual(len(fakeServer.redownloads), 1)
        self.assertEqual(request.routeFallbackAttempt, 1)
        self.assertEqual(request.routeFallbackFirstStatus, Status.TimeOut)
        self.assertEqual(self._negativeStatuses(), [-Status.Resetting, -Status.TimeOut])
        self.assertEqual(self._successEmits(), [])
        self.assertEqual(Setting.ProxyImgSelectIndex.value, 2)
        self.assertEqual(self._switchCalls(), [])

    # ------------------------------------------------------------------ 5. 全失败：候选数正确、不重复 URL、无多余 ReDownload
    async def test_all_candidates_fail_once_each_without_duplicate_url_or_extra_redownload(self):
        request = self._newRequest("all_fail")
        candidates = list(request.routeFallbackCandidates)
        self.assertEqual([item[0] for item in candidates], [2, 1, 3, 4])
        session = ScriptedSession([
            # 首候选在流读取阶段超时（走异常/短包分支而非 get 异常）
            FakeResponse(200, stream_error=curl_exceptions.Timeout("timed out")),
            FakeResponse(500),
            FakeResponse(502),
            curl_exceptions.Timeout("timed out"),
        ])
        fakeServer = await self._drive(request, session)

        urls = session.urls()
        self.assertEqual(urls, [item[1] for item in candidates])
        self.assertEqual(len(urls), 4)
        self.assertEqual(len(set(urls)), 4)
        self.assertEqual(len(fakeServer.redownloads), 3)
        # ReDownload 记录的是换线后下一次要请求的 URL（TryNext 先 ApplyRouteCandidate 再 emit/ReDownload）
        self.assertEqual([item["url"] for item in fakeServer.redownloads], [item[1] for item in candidates[1:]])
        self.assertEqual(request.routeFallbackAttempt, 3)
        self.assertEqual(request.routeFallbackFirstStatus, Status.TimeOut)
        # 每个失败候选 emit 一次 Resetting；耗尽后只发一次首败 TimeOut，不再 ReDownload
        self.assertEqual(self._negativeStatuses(), [-Status.Resetting, -Status.Resetting, -Status.Resetting, -Status.TimeOut])
        self.assertEqual(self._successEmits(), [])
        self.assertEqual(Setting.ProxyImgSelectIndex.value, 2)
        self._assertPersistedImageIndex(2)
        self.assertEqual(self._switchCalls(), [])

        # 健康记录：4 个候选均进入冷却 → 新请求只保留当前 2 单探测；清理后恢复 4 项
        nextRequest = self._newRequest("all_fail_next")
        self.assertEqual([item[0] for item in nextRequest.routeFallbackCandidates], [2])
        route_fallback.ResetRouteHealth("image")
        recovered = self._newRequest("all_fail_after_reset")
        self.assertEqual([item[0] for item in recovered.routeFallbackCandidates], [2, 1, 3, 4])

    # ------------------------------------------------------------------ 6. 开关 off：旧 resetCnt 同 URL 重试
    async def test_global_switch_off_keeps_legacy_same_url_retry(self):
        Setting.GlobalRouteAutoFallback.SetValue(0)
        request = self._newRequest("switch_off", expectActive=False)
        self.assertFalse(hasattr(request, "routeFallbackFirstStatus"))
        fixedUrl = request.url
        # 旧行为：resetCnt 1 → 最多两次同 URL 尝试（_Download 每次自减）
        session = ScriptedSession([
            curl_exceptions.Timeout("timed out"),
            curl_exceptions.Timeout("timed out"),
            curl_exceptions.Timeout("timed out"),
        ])
        fakeServer = await self._drive(request, session)

        self.assertEqual(session.urls(), [fixedUrl, fixedUrl])
        self.assertEqual(len(fakeServer.redownloads), 1)
        self.assertEqual(fakeServer.redownloads[0]["url"], fixedUrl)
        self.assertTrue(fakeServer.redownloads[0]["isReset"])
        self.assertEqual(request.resetCnt, -1)
        self.assertEqual(self._negativeStatuses(), [-Status.Resetting, -Status.TimeOut])
        self.assertEqual(self._successEmits(), [])
        self.assertEqual(Setting.ProxyImgSelectIndex.value, 2)
        self.assertEqual(self._switchCalls(), [])

    # ------------------------------------------------------------------ 7. 回退链中关开关：停止前进
    async def test_switch_off_at_first_failure_stops_without_switching(self):
        request = self._newRequest("switch_off_first_failure")
        candidates = list(request.routeFallbackCandidates)

        def disableAndTimeout(url, idx):
            Setting.GlobalRouteAutoFallback.SetValue(0)
            raise curl_exceptions.Timeout("timed out")

        session = ScriptedSession([disableAndTimeout, FakeResponse(200, VALID_BODY)])
        fakeServer = await self._drive(request, session)

        self.assertEqual(session.urls(), [candidates[0][1]])
        self.assertEqual(fakeServer.redownloads, [])
        self.assertEqual(request.routeFallbackAttempt, 0)
        self.assertEqual(request.routeFallbackFirstStatus, Status.TimeOut)
        self.assertEqual(self._negativeStatuses(), [-Status.TimeOut])
        self.assertEqual(self._successEmits(), [])
        self.assertEqual(Setting.ProxyImgSelectIndex.value, 2)
        self.assertEqual(Setting.GlobalRouteAutoFallback.value, 0)
        self.assertEqual(self._switchCalls(), [])

    async def test_switch_off_after_first_switch_stops_at_candidate1(self):
        request = self._newRequest("switch_off_mid_chain")
        candidates = list(request.routeFallbackCandidates)

        def disableAndTimeout(url, idx):
            Setting.GlobalRouteAutoFallback.SetValue(0)
            raise curl_exceptions.Timeout("timed out")

        session = ScriptedSession([
            curl_exceptions.Timeout("timed out"),
            disableAndTimeout,
            FakeResponse(200, VALID_BODY),
        ])
        fakeServer = await self._drive(request, session)

        # 第一次超时仍能切到候选1；候选1 失败时开关已关 → 不再前进到候选3/4
        self.assertEqual(session.urls(), [candidates[0][1], candidates[1][1]])
        self.assertEqual(len(fakeServer.redownloads), 1)
        self.assertEqual(fakeServer.redownloads[0]["url"], candidates[1][1])
        self.assertEqual(request.routeFallbackAttempt, 1)
        self.assertEqual(request.routeFallbackFirstStatus, Status.TimeOut)
        self.assertEqual(self._negativeStatuses(), [-Status.Resetting, -Status.TimeOut])
        self.assertEqual(self._successEmits(), [])
        self.assertEqual(Setting.ProxyImgSelectIndex.value, 2)
        self.assertEqual(Setting.GlobalRouteAutoFallback.value, 0)
        self.assertEqual(self._switchCalls(), [])

    # ------------------------------------------------------------------ 8. SpacePic 空 200 不切
    async def test_space_pic_empty_200_does_not_switch_routes(self):
        request = self._newRequest("spacepic_case_9f3a")
        candidates = list(request.routeFallbackCandidates)
        originalUrl = request.url
        session = ScriptedSession([FakeResponse(200, b""), FakeResponse(200, b"")])
        fakeServer = await self._drive(request, session)

        self.assertEqual(len(session.calls), 2)
        firstUrl, secondUrl = session.urls()
        self.assertEqual(firstUrl, originalUrl)
        # 旧 SpacePic 路径：第一次只做 cache-bust（同 host 同 URL + ?v=），不换候选
        self.assertTrue(secondUrl.startswith(originalUrl + "?"))
        self.assertIn("v=", secondUrl)
        self.assertEqual(len(fakeServer.redownloads), 1)
        self.assertEqual(fakeServer.redownloads[0]["url"], secondUrl)
        self.assertTrue(fakeServer.redownloads[0]["isReset"])
        self.assertEqual(fakeServer.redownloads[0]["attempt"], 0)
        self.assertEqual(request.routeFallbackAttempt, 0)
        self.assertIsNone(request.routeFallbackFirstStatus)
        self.assertEqual(request.routeFallbackCandidates, candidates)
        self.assertEqual(self._negativeStatuses(), [-Status.Resetting, -Str.SpacePic])
        self.assertEqual(self._successEmits(), [])
        self.assertEqual(Setting.ProxyImgSelectIndex.value, 2)
        self.assertEqual(self._switchCalls(), [])
        self.assertIn(originalUrl, req.ServerReq.SPACE_PIC)

    # ------------------------------------------------------------------ 9. 首候选直接成功：无 Resetting、无切换、无信号、清健康
    async def test_first_candidate_success_no_signal_and_clears_health(self):
        route_fallback.MarkRouteFailure("image", 1)
        route_fallback.MarkRouteFailure("image", 3)
        request = self._newRequest("first_success")
        # 1、3 冷却中 → 当前请求可用候选仅 [2, 4]
        self.assertEqual([item[0] for item in request.routeFallbackCandidates], [2, 4])
        session = ScriptedSession([FakeResponse(200, VALID_BODY)])
        fakeServer = await self._drive(request, session)

        self.assertEqual(session.urls(), [request.routeFallbackCandidates[0][1]])
        self.assertEqual(fakeServer.redownloads, [])
        self.assertEqual(self._negativeStatuses(), [])
        self._assertSuccess(fakeServer)
        self.assertEqual(request.routeFallbackAttempt, 0)
        self.assertEqual(Setting.ProxyImgSelectIndex.value, 2)
        self._assertPersistedImageIndex(2)
        self.assertEqual(self._switchCalls(), [])
        # 首候选成功 ReportRouteSuccess 清健康：新请求恢复完整 4 候选，不发信号不保存新线路
        fresh = self._newRequest("first_success_after")
        self.assertEqual([item[0] for item in fresh.routeFallbackCandidates], [2, 1, 3, 4])
        self.assertEqual(self._switchCalls(), [])

    # ------------------------------------------------------------------ 10. 纯短包（HTTP 200、<20 字节、无异常、非 SpacePic）按 §5.4 不走 R14
    async def test_short_200_first_candidate_keeps_download_busy_without_switch(self):
        request = self._newRequest("short_200")
        session = ScriptedSession([FakeResponse(200, SHORT_BODY), FakeResponse(200, VALID_BODY)])
        fakeServer = await self._drive(request, session)

        self.assertEqual(len(session.calls), 1)
        self.assertEqual(fakeServer.redownloads, [])
        self.assertIsNone(request.routeFallbackFirstStatus)
        self.assertEqual(request.routeFallbackAttempt, 0)
        self.assertEqual(self._negativeStatuses(), [-Status.DownloadBusy])
        self.assertEqual(self._successEmits(), [])
        self.assertEqual(Setting.ProxyImgSelectIndex.value, 2)
        self.assertEqual(self._switchCalls(), [])

    async def test_timeout_then_short_200_emits_first_timeout(self):
        request = self._newRequest("timeout_then_short_200")
        candidates = list(request.routeFallbackCandidates)
        session = ScriptedSession([curl_exceptions.Timeout("timed out"), FakeResponse(200, SHORT_BODY)])
        fakeServer = await self._drive(request, session)

        self.assertEqual(session.urls(), [candidates[0][1], candidates[1][1]])
        self.assertEqual(len(fakeServer.redownloads), 1)
        self.assertEqual(request.routeFallbackAttempt, 1)
        self.assertEqual(request.routeFallbackFirstStatus, Status.TimeOut)
        # 候选纯短包不切；因已有首败（TimeOut），终态发首败而非 DownloadBusy
        self.assertEqual(self._negativeStatuses(), [-Status.Resetting, -Status.TimeOut])
        self.assertEqual(self._successEmits(), [])
        self.assertEqual(Setting.ProxyImgSelectIndex.value, 2)
        self.assertEqual(self._switchCalls(), [])

    # ------------------------------------------------------------------ 11. 408/425/429/5xx 均触发换线
    async def test_http_route_failure_statuses_switch(self):
        for statusCode in (408, 425, 429, 500, 502, 503):
            with self.subTest(statusCode=statusCode):
                route_fallback.ResetRouteHealth()
                self.downloadRecorder.calls.clear()
                self.switchRecorder.calls.clear()
                request = self._newRequest("http_switch_{}".format(statusCode))
                candidates = list(request.routeFallbackCandidates)
                session = ScriptedSession([FakeResponse(statusCode), FakeResponse(200, VALID_BODY)])
                fakeServer = await self._drive(request, session)
                self.assertEqual(session.urls(), [candidates[0][1], candidates[1][1]])
                self.assertEqual(len(fakeServer.redownloads), 1)
                self.assertEqual(fakeServer.redownloads[0]["url"], candidates[1][1])
                self.assertEqual(request.routeFallbackAttempt, 1)
                self.assertEqual(request.routeFallbackFirstStatus, Status.Error)
                self.assertEqual(self._negativeStatuses(), [-Status.Resetting])
                self._assertSuccess(fakeServer)
                self.assertEqual(Setting.ProxyImgSelectIndex.value, 1)
                self._assertPersistedImageIndex(1)
                self.assertEqual(self._switchCalls(), [("image", 1)])

    # ------------------------------------------------------------------ 12. 其他非 2xx（400/401/403/404/410）首候选不换线
    async def test_http_non_route_statuses_do_not_switch(self):
        for statusCode in (400, 401, 403, 404, 410):
            with self.subTest(statusCode=statusCode):
                route_fallback.ResetRouteHealth()
                self.downloadRecorder.calls.clear()
                self.switchRecorder.calls.clear()
                request = self._newRequest("http_noswitch_{}".format(statusCode))
                session = ScriptedSession([FakeResponse(statusCode), FakeResponse(200, VALID_BODY)])
                fakeServer = await self._drive(request, session)
                self.assertEqual(len(session.calls), 1)
                self.assertEqual(fakeServer.redownloads, [])
                self.assertEqual(self._negativeStatuses(), [-Status.Error])
                self.assertEqual(self._successEmits(), [])
                self.assertEqual(request.routeFallbackAttempt, 0)
                self.assertIsNone(request.routeFallbackFirstStatus)
                self.assertEqual(Setting.ProxyImgSelectIndex.value, 2)
                self.assertEqual(self._switchCalls(), [])

    # ------------------------------------------------------------------ 13. _3x4 超时：先显式 resetUrl，再换候选；同一次失败不重复 ReDownload
    async def test_get_picture_size_failure_does_not_report_route_success(self):
        """成功上报必须在 GetPictureSize 之后：坏图解析失败不得保存线路/发信号。"""
        request = self._newRequest("bad_picture_decode")
        candidates = list(request.routeFallbackCandidates)
        session = ScriptedSession([curl_exceptions.Timeout("timed out"), FakeResponse(200, VALID_BODY)])
        with mock.patch.object(ToolUtil, "GetPictureSize", side_effect=ValueError("bad picture")):
            fakeServer = await self._drive(request, session)

        self.assertEqual(session.urls(), [candidates[0][1], candidates[1][1]])
        self.assertEqual(len(fakeServer.redownloads), 1)
        self.assertEqual(request.routeFallbackAttempt, 1)
        self.assertEqual(self._negativeStatuses(), [-Status.Resetting, -Status.DownloadFail])
        self.assertEqual(self._successEmits(), [])
        self.assertEqual(Setting.ProxyImgSelectIndex.value, 2)
        self._assertPersistedImageIndex(2)
        self.assertEqual(self._switchCalls(), [])

    # ------------------------------------------------------------------ 14. _3x4 超时：先显式 resetUrl，再换候选；同一次失败不重复 ReDownload
    async def test_timeout_with_3x4_reset_url_first_then_switches_candidate_once(self):
        Setting.ProxyImgSelectIndex.SetValue(2)
        base = GlobalConfig.GetImgUrl2(2)
        url3x4 = base + "/media/albums/321_3x4.jpg"
        fullSizeUrl = base + "/media/albums/321.jpg"
        request = self._newRequest(url=url3x4)
        self.assertEqual(request.resetUrl, [fullSizeUrl])
        candidates = list(request.routeFallbackCandidates)
        self.assertEqual(candidates[0][1], url3x4)
        session = ScriptedSession([
            curl_exceptions.Timeout("timed out"),  # 当前 _3x4 超时 → 先消耗 resetUrl
            curl_exceptions.Timeout("timed out"),  # 同 host 原图超时 → 再换候选1
            FakeResponse(200, VALID_BODY),
        ])
        fakeServer = await self._drive(request, session)

        self.assertEqual(session.urls(), [url3x4, fullSizeUrl, candidates[1][1]])
        self.assertEqual(len(fakeServer.redownloads), 2)
        self.assertEqual([item["url"] for item in fakeServer.redownloads], [fullSizeUrl, candidates[1][1]])
        self.assertEqual([item["attempt"] for item in fakeServer.redownloads], [0, 1])
        # 两次失败各 emit 一次 Resetting（同一次失败只 ReDownload 一次：resetUrl 与候选不同时用）
        self.assertEqual(self._negativeStatuses(), [-Status.Resetting, -Status.Resetting])
        self.assertEqual(request.routeFallbackAttempt, 1)
        self.assertEqual(request.routeFallbackFirstStatus, Status.TimeOut)
        # ApplyRouteCandidate 清掉旧 host 的 resetUrl，避免换线后回到旧 host
        self.assertEqual(request.resetUrl, [])
        self._assertSuccess(fakeServer)
        self.assertEqual(Setting.ProxyImgSelectIndex.value, 1)
        self._assertPersistedImageIndex(1)
        self.assertEqual(self._switchCalls(), [("image", 1)])


if __name__ == "__main__":
    unittest.main()
