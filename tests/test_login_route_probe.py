# -*- coding: utf-8 -*-
"""R12：登录线路启动健康探测测试（IsLoginProbeHealthy / LoginRouteProbeReq / handler / LoginNewView / 设置 UI）。

全离线：临时配置目录 + fake QtOwner；真实 LoginNewView（offscreen）用实例 AddHttpTask 记录请求，
不真正发送、不碰网络/端口、不读写真实配置。
"""
import logging
import os
import pickle
import shutil
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from PySide6.QtCore import QCoreApplication, QSettings
from PySide6.QtWidgets import QApplication

APP = QApplication.instance() or QApplication([])
logging.getLogger().addHandler(logging.NullHandler())

from config.global_config import GlobalConfig
from config.setting import Setting
from qt_owner import QtOwner as RealQtOwner
from server import Status, req, user_handler
from server.login_route import LOGIN_PROBE_TIMEOUT, IsLoginProbeHealthy
from server.server import Server
from tools.str import Str
from view.user import login_new_view as login_view_module
from view.user import login_new_widget as login_widget_module
from view.user.login_new_view import LoginNewView

RESET_SETTINGS = (
    Setting.ProxySelectIndex,
    Setting.LoginRouteAutoFallback,
    Setting.LoginRouteHealthCheck,
    Setting.GlobalRouteAutoFallback,
    Setting.UserId,
    Setting.Password,
    Setting.SavePassword,
    Setting.AutoLogin,
    Setting.ApiTimeOut,
)


def reset_setting_value(setting):
    setting._value = setting.defaultV
    setting.setV = setting.defaultV
    setting.autoValue = 0


class FakeProbeQtOwner(object):
    def __init__(self, owner=None):
        if owner is None:
            owner = SimpleNamespace(navigationWidget=SimpleNamespace(LoginSucBack=lambda: None))
        self.owner = owner
        self.requestGeneration = 0
        self.dohIpDict = {}
        self.showMsgList = []
        self.updateProxyNameCount = 0
        self.showLoadingCount = 0
        self.closeLoadingCount = 0
        self.checkShowMsgRaw = []
        self.setUserList = []
        self.setLoginCount = 0
        self.openIndexCount = 0

    def ShowMsg(self, msg):
        self.showMsgList.append(msg)

    def UpdateProxyName(self):
        self.updateProxyNameCount += 1

    def ShowLoading(self):
        self.showLoadingCount += 1

    def CloseLoading(self):
        self.closeLoadingCount += 1

    def CheckShowMsg(self, raw):
        self.checkShowMsgRaw.append(raw)

    def SetUser(self, user):
        self.setUserList.append(user)

    def SetLogin(self):
        self.setLoginCount += 1

    def OpenIndex(self):
        self.openIndexCount += 1


class IsLoginProbeHealthyTests(unittest.TestCase):
    def test_healthy_matrix(self):
        trueCases = [
            {"st": Status.Ok, "httpStatus": 401},
            {"st": Status.Ok, "httpStatus": 200},
            {"st": Status.Ok, "httpStatus": 403},
            {"st": Status.Ok, "httpStatus": 404},
            {"st": Status.Ok, "httpStatus": 499},
            {"httpStatus": 401},
            {"httpStatus": "403"},
            # 不要求 st==Ok：只要拿到合法 HTTP 响应即可达
            {"st": Status.TimeOut, "httpStatus": 401},
        ]
        for raw in trueCases:
            self.assertIs(IsLoginProbeHealthy(raw), True, "raw={!r}".format(raw))
        falseCases = [
            {"st": Status.Ok, "httpStatus": 500},
            {"st": Status.Ok, "httpStatus": 503},
            {"st": Status.TimeOut, "httpStatus": 0},
            {"st": Status.NetError, "httpStatus": 0},
            {"st": Status.ConnectErr, "httpStatus": 0},
            {"st": Status.Ok, "httpStatus": -1},
            {"st": Status.Ok, "httpStatus": 600},
            {"st": Status.Ok, "httpStatus": "bad"},
            {"st": Status.Ok},
            {},
            None,
            "oops",
            [],
        ]
        for raw in falseCases:
            self.assertIs(IsLoginProbeHealthy(raw), False, "raw={!r}".format(raw))

    def test_probe_timeout_constant(self):
        self.assertEqual(LOGIN_PROBE_TIMEOUT, 3.0)


class LoginRouteProbeReqTests(unittest.TestCase):
    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-login-probe-")
        self._cfgPatcher = mock.patch.object(Setting, "GetConfigPath", return_value=self.tmpDir)
        self._cfgPatcher.start()
        Setting.InitLoadSetting()
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        try:
            self._cfgPatcher.stop()
        except Exception:
            pass
        for setting in RESET_SETTINGS:
            reset_setting_value(setting)
        shutil.rmtree(self.tmpDir, ignore_errors=True)

    def test_probe_request_shape(self):
        Setting.ApiTimeOut.SetValue(0)  # API 超时 2 秒；探测必须固定 3.0 秒
        oldToken = RealQtOwner().user.jwttoken
        try:
            RealQtOwner().user.jwttoken = "secret-token"
            request = req.LoginRouteProbeReq(GlobalConfig.GetApiUrl2(2))
            self.assertEqual(request.url, GlobalConfig.GetApiUrl2(2) + "/login")
            self.assertEqual(request.method, "GET")
            self.assertIsNone(request.params)
            self.assertIs(request.isParseRes, False)
            self.assertIs(request.isApi, False)
            self.assertEqual(request.timeout, LOGIN_PROBE_TIMEOUT)
            self.assertEqual(request.timeout, 3.0)
            self.assertFalse(any("authorization" in str(k).lower() for k in request.headers))
            self.assertEqual(request.cookies, {})
            self.assertEqual(request.GetDohIpList(), [])
        finally:
            RealQtOwner().user.jwttoken = oldToken

    def test_probe_request_url_normalization_and_index_forms(self):
        self.assertEqual(req.LoginRouteProbeReq("https://www.cdnbtd.cc/").url,
                         "https://www.cdnbtd.cc/login")
        self.assertEqual(req.LoginRouteProbeReq("https://www.cdnbtd.cc").url,
                         "https://www.cdnbtd.cc/login")
        self.assertEqual(req.LoginRouteProbeReq(3).url, GlobalConfig.GetApiUrl2(3) + "/login")
        self.assertEqual(req.LoginRouteProbeReq(apiIndex=4).url, GlobalConfig.GetApiUrl2(4) + "/login")

    def test_probe_handler_registered(self):
        self.assertIsInstance(Server().handler.get("LoginRouteProbeReq"), user_handler.LoginRouteProbeHandler)
        self.assertIsInstance(Server().handler.get("LoginReq2"), user_handler.LoginReq2Handler)


class LoginRouteProbeHandlerTests(unittest.TestCase):
    def _run(self, task):
        emitted = []
        taskObj = SimpleNamespace(taskBack=SimpleNamespace(emit=lambda *args: emitted.append(args)))
        with mock.patch.object(user_handler.TaskBase, "taskObj", taskObj):
            user_handler.LoginRouteProbeHandler()(task)
        return emitted

    @staticmethod
    def _task(status, status_code, bakParam=7):
        raw = SimpleNamespace(status_code=status_code) if status_code is not None else None
        res = SimpleNamespace(raw=raw, code=status_code or 0, GetText=lambda: "")
        return SimpleNamespace(status=status, res=res, bakParam=bakParam)

    def test_401_emits_status_and_http_status_without_changing_task_status(self):
        task = self._task(Status.Ok, 401)
        emitted = self._run(task)
        self.assertEqual(len(emitted), 1)
        self.assertEqual(emitted[0][0], 7)
        data = pickle.loads(emitted[0][1])
        self.assertEqual(data, {"st": Status.Ok, "httpStatus": 401})
        self.assertEqual(task.status, Status.Ok)

    def test_500_emits_http_status_but_keeps_task_status_ok(self):
        task = self._task(Status.Ok, 500)
        emitted = self._run(task)
        data = pickle.loads(emitted[0][1])
        self.assertEqual(data, {"st": Status.Ok, "httpStatus": 500})
        self.assertEqual(task.status, Status.Ok)

    def test_transport_failure_emits_zero_http_status(self):
        task = self._task(Status.TimeOut, None)
        emitted = self._run(task)
        data = pickle.loads(emitted[0][1])
        self.assertEqual(data, {"st": Status.TimeOut, "httpStatus": 0})
        self.assertEqual(task.status, Status.TimeOut)

    def test_no_bak_param_no_emit(self):
        task = self._task(Status.Ok, 401, bakParam=0)
        self.assertEqual(self._run(task), [])


class LoginRouteProbeViewTests(unittest.TestCase):
    """用真实 LoginNewView（offscreen）测试 Start/Cancel/OnBack/Init 与设置 UI。"""

    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-login-probe-")
        self._cfgPatcher = mock.patch.object(Setting, "GetConfigPath", return_value=self.tmpDir)
        self._cfgPatcher.start()
        Setting.InitLoadSetting()
        Str.Reload()
        self.addCleanup(self._cleanup)
        self.views = []
        self._patchers = []
        self.fakeQtOwner = None
        self._tasks = []

    def _cleanup(self):
        for patcher in reversed(self._patchers):
            try:
                patcher.stop()
            except Exception:
                pass
        for view in self.views:
            try:
                view.timer.stop()
            except Exception:
                pass
            try:
                view.close()
            except Exception:
                pass
            try:
                view.deleteLater()
            except Exception:
                pass
        QCoreApplication.processEvents()
        try:
            self._cfgPatcher.stop()
        except Exception:
            pass
        for setting in RESET_SETTINGS:
            reset_setting_value(setting)
        shutil.rmtree(self.tmpDir, ignore_errors=True)

    def _make_view(self, selected=None, healthCheck=None, fakeQtOwner=None):
        if selected is not None:
            Setting.ProxySelectIndex.SetValue(selected)
        if healthCheck is not None:
            Setting.LoginRouteHealthCheck.SetValue(healthCheck)
        if fakeQtOwner is None:
            fakeQtOwner = FakeProbeQtOwner()
        self.fakeQtOwner = fakeQtOwner
        for module in (login_view_module, login_widget_module):
            patcher = mock.patch.object(module, "QtOwner", return_value=fakeQtOwner)
            patcher.start()
            self._patchers.append(patcher)
        view = LoginNewView()
        self.views.append(view)
        self._tasks = []
        view.AddHttpTask = self._RecordTask(self._tasks)
        return view

    class _RecordTask(object):
        def __init__(self, tasks):
            self.tasks = tasks

        def __call__(self, request, callBack=None, backParam=None, cleanFlag=None):
            self.tasks.append((request, callBack, backParam))

    def _deliver_probe(self, task, raw):
        _request, callback, backParam = task
        callback(raw, backParam)

    def _probe_tasks(self):
        return [t for t in self._tasks if isinstance(t[0], req.LoginRouteProbeReq)]

    # ---- Start ----
    def test_default_enabled_selected_1_unreachable_switches_to_first_healthy(self):
        self.assertEqual(Setting.LoginRouteHealthCheck.value, 1)
        view = self._make_view(selected=1)
        view.StartLoginRouteProbe()

        self.assertEqual(view._loginRouteProbeGen, 1)
        self.assertEqual(view._loginRouteProbeExpected, 4)
        self.assertEqual(view._loginRouteProbeResults, {})
        tasks = self._probe_tasks()
        self.assertEqual(len(tasks), 4)
        for i, (request, callback, backParam) in enumerate(tasks, 1):
            self.assertEqual(request.url, GlobalConfig.GetApiUrl2(i) + "/login")
            self.assertEqual(request.method, "GET")
            self.assertEqual(backParam, (1, i))
            self.assertEqual(callback, view.OnLoginRouteProbeBack)

        self._deliver_probe(tasks[0], {"st": Status.TimeOut, "httpStatus": 0})
        self.assertEqual(view._loginRouteProbeResults, {1: False})
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        self.assertEqual(self.fakeQtOwner.showMsgList, [])
        self.assertEqual(self.fakeQtOwner.updateProxyNameCount, 0)

        self._deliver_probe(tasks[1], {"st": Status.Ok, "httpStatus": 401})
        self._deliver_probe(tasks[2], {"st": Status.Ok, "httpStatus": 500})
        self.assertEqual(self.fakeQtOwner.showMsgList, [])
        self.assertFalse(view.radioButton_2.isChecked())
        self._deliver_probe(tasks[3], {"st": Status.Ok, "httpStatus": 403})

        self.assertEqual(view._loginRouteProbeResults, {1: False, 2: True, 3: False, 4: True})
        self.assertEqual(view._loginRouteProbeExpected, 0)
        self.assertEqual(Setting.ProxySelectIndex.value, 2)
        self.assertTrue(view.radioButton_2.isChecked())
        self.assertFalse(view.radioButton_1.isChecked())
        self.assertEqual(self.fakeQtOwner.showMsgList, ["已自动切换至分流2"])
        self.assertEqual(self.fakeQtOwner.updateProxyNameCount, 1)
        settings = QSettings(os.path.join(self.tmpDir, "config.ini"), QSettings.Format.IniFormat)
        settings.sync()
        self.assertEqual(int(settings.value("ProxySetting/ProxySelectIndex")), 2)

    def test_current_route_healthy_keeps_setting_and_no_prompt(self):
        view = self._make_view(selected=2)
        view.StartLoginRouteProbe()
        tasks = self._probe_tasks()
        self.assertEqual(len(tasks), 4)
        # 当前 2 可达；其余都不可达，不应改动也不应提示
        raws = {1: {"httpStatus": 0}, 2: {"st": Status.Ok, "httpStatus": 401},
                3: {"httpStatus": 503}, 4: {"httpStatus": 0}}
        for i in (1, 3, 2):
            self._deliver_probe(tasks[i - 1], raws[i])
        self.assertEqual(self.fakeQtOwner.showMsgList, [])
        self.assertEqual(view._loginRouteProbeExpected, 4)
        self._deliver_probe(tasks[3], raws[4])
        self.assertEqual(view._loginRouteProbeExpected, 0)
        self.assertEqual(Setting.ProxySelectIndex.value, 2)
        self.assertTrue(view.radioButton_2.isChecked())
        self.assertEqual(self.fakeQtOwner.showMsgList, [])
        self.assertEqual(self.fakeQtOwner.updateProxyNameCount, 0)

    def test_all_routes_unreachable_keeps_setting_no_error_prompt(self):
        view = self._make_view(selected=1)
        view.StartLoginRouteProbe()
        tasks = self._probe_tasks()
        for i, task in enumerate(tasks, 1):
            self._deliver_probe(task, {"st": Status.TimeOut if i % 2 else Status.Ok,
                                       "httpStatus": 0 if i % 2 else 503})
        self.assertEqual(view._loginRouteProbeResults, {1: False, 2: False, 3: False, 4: False})
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        self.assertTrue(view.radioButton_1.isChecked())
        self.assertEqual(self.fakeQtOwner.showMsgList, [])
        self.assertEqual(self.fakeQtOwner.updateProxyNameCount, 0)
        self.assertEqual(view._loginRouteProbeExpected, 0)

    def test_selected_5_6_and_7_are_not_probed(self):
        for selected in (5, 6, 7):
            view = self._make_view(selected=selected)
            view.StartLoginRouteProbe()
            self.assertEqual(self._probe_tasks(), [], "selected={}".format(selected))
            self.assertEqual(view._loginRouteProbeExpected, 0)
            self.assertEqual(view._loginRouteProbeGen, 0)
            self.assertEqual(Setting.ProxySelectIndex.value, selected)

    def test_health_check_off_does_not_probe(self):
        view = self._make_view(selected=1, healthCheck=0)
        view.StartLoginRouteProbe()
        self.assertEqual(self._probe_tasks(), [])
        self.assertEqual(view._loginRouteProbeGen, 0)
        self.assertEqual(view._loginRouteProbeExpected, 0)

    # ---- generation / cancel ----
    def test_old_generation_callback_is_ignored(self):
        view = self._make_view(selected=1)
        view.StartLoginRouteProbe()
        tasks = self._probe_tasks()
        view.OnLoginRouteProbeBack({"st": Status.Ok, "httpStatus": 401}, (0, 1))
        self.assertEqual(view._loginRouteProbeResults, {})
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        self._deliver_probe(tasks[0], {"st": Status.TimeOut, "httpStatus": 0})
        view.OnLoginRouteProbeBack({"st": Status.Ok, "httpStatus": 401}, (999, 2))
        self.assertEqual(view._loginRouteProbeResults, {1: False})
        # 旧 gen 不能导致切换
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        self.assertEqual(self.fakeQtOwner.showMsgList, [])

    def test_cancel_invalidates_pending_results(self):
        view = self._make_view(selected=1)
        view.StartLoginRouteProbe()
        tasks = self._probe_tasks()
        self._deliver_probe(tasks[0], {"st": Status.Ok, "httpStatus": 401})
        self.assertEqual(view._loginRouteProbeResults, {1: True})
        view.CancelLoginRouteProbe()
        self.assertEqual(view._loginRouteProbeGen, 2)
        self.assertEqual(view._loginRouteProbeResults, {})
        self.assertEqual(view._loginRouteProbeExpected, 0)
        # 取消后旧回调全部忽略：哪怕 2 可达也不能改 Setting
        for i in (1, 2, 3, 4):
            self._deliver_probe(tasks[i - 1], {"st": Status.Ok, "httpStatus": 401})
        self.assertEqual(view._loginRouteProbeResults, {})
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        self.assertTrue(view.radioButton_1.isChecked())
        self.assertEqual(self.fakeQtOwner.showMsgList, [])
        self.assertEqual(self.fakeQtOwner.updateProxyNameCount, 0)

    def test_restart_probe_invalidates_previous_generation(self):
        view = self._make_view(selected=1)
        view.StartLoginRouteProbe()
        oldTasks = self._probe_tasks()
        view.StartLoginRouteProbe()
        self.assertEqual(view._loginRouteProbeGen, 2)
        self.assertEqual(view._loginRouteProbeExpected, 4)
        self.assertEqual(view._loginRouteProbeResults, {})
        newTasks = self._probe_tasks()[4:]
        self.assertEqual(len(newTasks), 4)
        self.assertEqual([bp for _r, _c, bp in newTasks], [(2, i) for i in range(1, 5)])
        for i, task in enumerate(oldTasks):
            self._deliver_probe(task, {"st": Status.Ok, "httpStatus": 401})
        self.assertEqual(view._loginRouteProbeResults, {})
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        self.assertEqual(self.fakeQtOwner.showMsgList, [])
        for i, task in enumerate(newTasks, 1):
            self._deliver_probe(task, {"st": Status.TimeOut, "httpStatus": 0 if i == 1 else 401})
        self.assertEqual(view._loginRouteProbeResults, {1: False, 2: True, 3: True, 4: True})
        self.assertEqual(Setting.ProxySelectIndex.value, 2)
        self.assertEqual(self.fakeQtOwner.showMsgList, ["已自动切换至分流2"])

    def test_duplicate_callback_after_finished_batch_is_ignored(self):
        view = self._make_view(selected=1)
        view.StartLoginRouteProbe()
        tasks = self._probe_tasks()
        for i, task in enumerate(tasks, 1):
            self._deliver_probe(task, {"st": Status.Ok, "httpStatus": 0 if i == 1 else 401})
        self.assertEqual(Setting.ProxySelectIndex.value, 2)
        self.assertEqual(len(self.fakeQtOwner.showMsgList), 1)
        # 已完成后即使当前改回 1，再收到旧回调也不能再次切换/提示
        Setting.ProxySelectIndex.SetValue(1)
        self._deliver_probe(tasks[3], {"st": Status.Ok, "httpStatus": 401})
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        self.assertEqual(len(self.fakeQtOwner.showMsgList), 1)
        self.assertEqual(view._loginRouteProbeExpected, 0)

    def test_current_selected_rechecked_when_results_finalize(self):
        view = self._make_view(selected=1)
        view.StartLoginRouteProbe()
        tasks = self._probe_tasks()
        self._deliver_probe(tasks[0], {"st": Status.TimeOut, "httpStatus": 0})
        self._deliver_probe(tasks[1], {"st": Status.Ok, "httpStatus": 401})
        self._deliver_probe(tasks[2], {"st": Status.TimeOut, "httpStatus": 0})
        # 结果回来前用户手动改到 3（不可达）：最终按当前的 3 判断，应切到第一条可达 2
        Setting.ProxySelectIndex.SetValue(3)
        self._deliver_probe(tasks[3], {"st": Status.Ok, "httpStatus": 403})
        self.assertEqual(Setting.ProxySelectIndex.value, 2)
        self.assertTrue(view.radioButton_2.isChecked())
        self.assertEqual(self.fakeQtOwner.showMsgList, ["已自动切换至分流2"])

    def test_manually_selected_healthy_route_before_finalize_is_kept(self):
        view = self._make_view(selected=1)
        view.StartLoginRouteProbe()
        tasks = self._probe_tasks()
        self._deliver_probe(tasks[0], {"st": Status.TimeOut, "httpStatus": 0})
        self._deliver_probe(tasks[1], {"st": Status.TimeOut, "httpStatus": 0})
        self._deliver_probe(tasks[2], {"st": Status.TimeOut, "httpStatus": 0})
        Setting.ProxySelectIndex.SetValue(4)
        self._deliver_probe(tasks[3], {"st": Status.Ok, "httpStatus": 403})
        self.assertEqual(Setting.ProxySelectIndex.value, 4)
        self.assertEqual(self.fakeQtOwner.showMsgList, [])
        self.assertEqual(self.fakeQtOwner.updateProxyNameCount, 0)

    # ---- Init ----
    def test_init_sends_four_probe_requests_when_enabled(self):
        view = self._make_view(selected=1)
        view.Init()
        probes = self._probe_tasks()
        self.assertEqual(len(probes), 4)
        self.assertEqual([p[0].url for p in probes],
                         [GlobalConfig.GetApiUrl2(i) + "/login" for i in range(1, 5)])
        self.assertEqual([p[2] for p in probes], [(1, i) for i in range(1, 5)])
        self.assertEqual(view._loginRouteProbeGen, 1)
        self.assertEqual(view._loginRouteProbeExpected, 4)
        self.assertTrue(view.timer.isActive())
        view.timer.stop()

    def test_init_sends_no_probe_when_health_check_off(self):
        view = self._make_view(selected=1, healthCheck=0)
        view.Init()
        self.assertEqual(self._probe_tasks(), [])
        self.assertEqual(view._loginRouteProbeGen, 0)
        self.assertEqual(view._loginRouteProbeExpected, 0)
        view.timer.stop()

    def test_login_call_cancels_pending_probe(self):
        fakeOwner = FakeProbeQtOwner(owner=SimpleNamespace(
            navigationWidget=SimpleNamespace(LoginSucBack=lambda: None)))
        view = self._make_view(selected=1, fakeQtOwner=fakeOwner)
        view.StartLoginRouteProbe()
        probeTasks = self._probe_tasks()
        self.assertEqual(len(probeTasks), 4)
        view.loginWidget.owner.userEdit_2.setText("alice")
        view.loginWidget.owner.passwdEdit_2.setText("secret")
        view.loginWidget.Login()
        self.assertEqual(view._loginRouteProbeExpected, 0)
        self.assertEqual(view._loginRouteProbeResults, {})
        self.assertEqual(view._loginRouteProbeGen, 2)
        loginTasks = [t for t in self._tasks if isinstance(t[0], req.LoginReq2)]
        self.assertEqual(len(loginTasks), 1)
        # 旧探测回调到达后不修改 Setting、不提示
        for i, task in enumerate(probeTasks, 1):
            self._deliver_probe(task, {"st": Status.Ok, "httpStatus": 401 if i == 2 else 0})
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        self.assertEqual(fakeOwner.showMsgList, [])
        self.assertEqual(fakeOwner.updateProxyNameCount, 0)
        # 收尾：让在途登录成功结束（避免残留状态）
        self.assertTrue(view.loginWidget._loginInFlight)
        loginTasks[0][1]({"st": Status.Ok, "httpStatus": 200, "user": {"uid": "1"}})
        self.assertFalse(view.loginWidget._loginInFlight)

    # ---- 设置 UI ----
    def test_checkboxes_reflect_setting_and_scroll_parent(self):
        view = self._make_view(selected=1)
        autoBox = view.loginAutoFallbackBox
        probeBox = view.loginRouteProbeBox
        self.assertEqual(autoBox.objectName(), "loginAutoFallbackBox")
        self.assertEqual(probeBox.objectName(), "loginRouteProbeBox")
        self.assertEqual(autoBox.text(), "登录失败时自动切换线路")
        self.assertEqual(probeBox.text(), "启动时检测登录线路")
        self.assertIn("超时", autoBox.toolTip())
        self.assertIn("不重试", autoBox.toolTip())
        self.assertIn("/login", probeBox.toolTip())
        self.assertIn("关闭", probeBox.toolTip())
        self.assertIs(autoBox.parent(), view.scrollAreaWidgetContents_3)
        self.assertIs(probeBox.parent(), view.scrollAreaWidgetContents_3)
        # 默认设置 1 -> 均勾选
        self.assertTrue(autoBox.isChecked())
        self.assertTrue(probeBox.isChecked())

        Setting.LoginRouteAutoFallback.SetValue(0)
        Setting.LoginRouteHealthCheck.SetValue(0)
        view.proxyWidget.LoadSetting()
        self.assertFalse(autoBox.isChecked())
        self.assertFalse(probeBox.isChecked())
        # 回显不反向写 Setting
        self.assertEqual(Setting.LoginRouteAutoFallback.value, 0)
        self.assertEqual(Setting.LoginRouteHealthCheck.value, 0)

        Setting.LoginRouteAutoFallback.SetValue(1)
        Setting.LoginRouteHealthCheck.SetValue(1)
        view.proxyWidget.LoadSetting()
        self.assertTrue(autoBox.isChecked())
        self.assertTrue(probeBox.isChecked())

    def test_clicking_checkboxes_writes_and_persists_setting(self):
        view = self._make_view(selected=1)
        autoBox = view.loginAutoFallbackBox
        probeBox = view.loginRouteProbeBox
        self.assertTrue(autoBox.isChecked())
        self.assertTrue(probeBox.isChecked())

        autoBox.click()
        self.assertFalse(autoBox.isChecked())
        self.assertEqual(Setting.LoginRouteAutoFallback.value, 0)
        probeBox.click()
        self.assertFalse(probeBox.isChecked())
        self.assertEqual(Setting.LoginRouteHealthCheck.value, 0)

        settings = QSettings(os.path.join(self.tmpDir, "config.ini"), QSettings.Format.IniFormat)
        settings.sync()
        self.assertEqual(int(settings.value("ProxySetting/LoginRouteAutoFallback")), 0)
        self.assertEqual(int(settings.value("ProxySetting/LoginRouteHealthCheck")), 0)

        autoBox.click()
        probeBox.click()
        self.assertTrue(autoBox.isChecked())
        self.assertTrue(probeBox.isChecked())
        self.assertEqual(Setting.LoginRouteAutoFallback.value, 1)
        self.assertEqual(Setting.LoginRouteHealthCheck.value, 1)
        settings.sync()
        self.assertEqual(int(settings.value("ProxySetting/LoginRouteAutoFallback")), 1)
        self.assertEqual(int(settings.value("ProxySetting/LoginRouteHealthCheck")), 1)


if __name__ == "__main__":
    unittest.main()
