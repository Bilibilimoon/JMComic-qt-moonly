# -*- coding: utf-8 -*-
"""R12：登录失败按 Url2List 自动回退（纯函数 + LoginNewWidget 流程）回归测试。

全离线：临时配置目录 + fake owner（AddHttpTask 只记录请求，手动回调 LoginBack）。
不读写真实配置、不碰网络/端口。
"""
import base64
import json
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

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QCheckBox, QLineEdit, QPushButton
from curl_cffi import CurlOpt

APP = QApplication.instance() or QApplication([])
# 测试会刻意触发回退路径的 Warn 日志；挂空 handler 避免刷屏（不影响行为）
logging.getLogger().addHandler(logging.NullHandler())

from config.global_config import GlobalConfig
from config.setting import Setting
from server import Status
from server import user_handler
from server.login_route import GetLoginRouteCandidates, IsLoginRouteFailure
from qt_owner import QtOwner as RealQtOwner
from tools.str import Str
from view.user import login_new_widget as login_module
from view.user.login_new_widget import LoginNewWidget

RESET_SETTINGS = (
    Setting.ProxySelectIndex,
    Setting.LoginRouteAutoFallback,
    Setting.LoginRouteHealthCheck,
    Setting.GlobalRouteAutoFallback,
    Setting.UserId,
    Setting.Password,
    Setting.SavePassword,
    Setting.AutoLogin,
    Setting.ProxyIpValue,
    Setting.EnableDoh,
)


def reset_setting_value(setting):
    setting._value = setting.defaultV
    setting.setV = setting.defaultV
    setting.autoValue = 0


class FakeRadio(object):
    def __init__(self, checked=False):
        self._checked = bool(checked)
        self.checkedCalls = []

    def setChecked(self, value):
        self._checked = bool(value)
        self.checkedCalls.append(bool(value))

    def isChecked(self):
        return self._checked


class FakeNavigation(object):
    def __init__(self):
        self.loginSucBackCount = 0

    def LoginSucBack(self):
        self.loginSucBackCount += 1


class FakeOwner(object):
    """记录 AddHttpTask 请求/回调，手动回调推进登录流程。"""

    def __init__(self):
        self.autoBox = QCheckBox()
        self.autoSign = QCheckBox()
        self.saveBox = QCheckBox()
        self.loginButton = QPushButton()
        self.userEdit_2 = QLineEdit()
        self.passwdEdit_2 = QLineEdit()
        for i in range(1, 7):
            setattr(self, "radioButton_{}".format(i), FakeRadio(i == 1))
        self.navigationWidget = FakeNavigation()
        self.requests = []
        self.tasks = []
        self.cancelProbeCount = 0

    def AddHttpTask(self, request, callBack=None, backParam=None, cleanFlag=None):
        self.requests.append(request)
        self.tasks.append((request, callBack, backParam))
        return None

    def CancelLoginRouteProbe(self):
        self.cancelProbeCount += 1


class FakeQtOwner(object):
    def __init__(self, owner):
        self.owner = owner
        self.requestGeneration = 0
        self.showLoadingCount = 0
        self.closeLoadingCount = 0
        self.checkShowMsgRaw = []
        self.showMsgList = []
        self.setUserList = []
        self.setLoginCount = 0
        self.openIndexCount = 0
        self.updateProxyNameCount = 0

    def ShowLoading(self):
        self.showLoadingCount += 1

    def CloseLoading(self):
        self.closeLoadingCount += 1

    def CheckShowMsg(self, raw):
        self.checkShowMsgRaw.append(raw)

    def ShowMsg(self, msg):
        self.showMsgList.append(msg)

    def SetUser(self, user):
        self.setUserList.append(user)

    def SetLogin(self):
        self.setLoginCount += 1

    def OpenIndex(self):
        self.openIndexCount += 1

    def UpdateProxyName(self):
        self.updateProxyNameCount += 1


def ok_raw(user=None):
    return {
        "st": Status.Ok,
        "httpStatus": 200,
        "user": user if user is not None else {"uid": "1", "userName": "alice"},
        "errorMsg": "",
        "message": "",
    }


def timeout_raw():
    return {"st": Status.TimeOut, "httpStatus": 0}


class LoginRouteCandidateTests(unittest.TestCase):
    """GetLoginRouteCandidates 顺序：当前 -> 其余按列表升序；5/6 保留当前、不按 URL 去重。"""

    def test_selected_1_2_4_order(self):
        urls = list(GlobalConfig.Url2List.value)
        self.assertGreaterEqual(len(urls), 4)
        expect = {
            1: [1, 2, 3, 4],
            2: [2, 1, 3, 4],
            4: [4, 1, 2, 3],
        }
        for selected, order in expect.items():
            got = GetLoginRouteCandidates(selected)
            self.assertEqual([i for i, _u in got], order, "selected={}".format(selected))
            self.assertEqual([u for _i, u in got], [urls[i - 1] for i in order])

    def test_selected_5_6_keep_current_and_do_not_dedupe_url(self):
        urls = list(GlobalConfig.Url2List.value)
        for selected in (5, 6):
            got = GetLoginRouteCandidates(selected)
            self.assertEqual([i for i, _u in got], [selected, 1, 2, 3, 4])
            self.assertEqual(got[0][1], GlobalConfig.GetApiUrl2(selected))
            self.assertEqual([u for _i, u in got[1:]], urls)
            # 5/6 的 URL 与分流3 同 host，仍必须保留两条（当前项 + 3）
            self.assertEqual(got[0][1], got[3][1])
            self.assertEqual(sum(1 for _i, u in got if u == got[0][1]), 2)

    def test_custom_url2list_not_deduped(self):
        got = GetLoginRouteCandidates(3, ["https://a.example", "https://a.example", "https://b.example"])
        self.assertEqual(got, [
            (3, "https://b.example"),
            (1, "https://a.example"),
            (2, "https://a.example"),
        ])
        got = GetLoginRouteCandidates(5, ["https://a.example", "https://a.example", "https://b.example"])
        self.assertEqual([i for i, _u in got], [5, 1, 2, 3])
        self.assertEqual(got[0][1], GlobalConfig.GetApiUrl2(5))
        self.assertEqual(got[1:], [(1, "https://a.example"), (2, "https://a.example"), (3, "https://b.example")])

    def test_out_of_range_skips_empty_current_url(self):
        with mock.patch.object(GlobalConfig, "GetApiUrl2", return_value=""):
            got = GetLoginRouteCandidates(5, ["https://a.example", "https://b.example"])
            self.assertEqual(got, [(1, "https://a.example"), (2, "https://b.example")])
        with mock.patch.object(GlobalConfig, "GetApiUrl2", side_effect=IndexError("empty")):
            got = GetLoginRouteCandidates(7, ["https://a.example"])
            self.assertEqual(got, [(1, "https://a.example")])


class IsLoginRouteFailureTests(unittest.TestCase):
    def test_failure_matrix(self):
        cases = [
            ({"st": Status.Ok, "httpStatus": 200}, False),
            ({"st": Status.Error, "httpStatus": 200}, False, "密码错误/业务错误"),
            ({"st": Status.Error, "httpStatus": 503}, True),
            ({"st": Status.Ok, "httpStatus": 503}, True),
            ({"st": Status.Error, "httpStatus": 504}, True),
            ({"st": Status.TimeOut, "httpStatus": 0}, True),
            ({"st": Status.NetError, "httpStatus": 0}, True),
            ({"st": Status.ConnectErr, "httpStatus": 0}, True),
            ({"st": Status.DnsError, "httpStatus": 0}, True),
            ({"st": Status.ResetErr, "httpStatus": 0}, True),
            ({"st": Status.SSLErr, "httpStatus": 0}, True),
            ({"st": Status.EchError, "httpStatus": 0}, True),
            ({"st": Status.SNIError, "httpStatus": 0}, True),
            ({"st": Status.ProxyError, "httpStatus": 0}, True),
            ({"st": Status.ParseError, "httpStatus": 0}, True),
            ({"st": Status.Error, "httpStatus": 403}, True),
            ({"st": Status.Error, "httpStatus": 408}, True),
            ({"st": Status.Error, "httpStatus": 425}, True),
            ({"st": Status.Error, "httpStatus": 429}, True),
            ({"st": Status.Error, "httpStatus": 401}, False),
            ({"st": Status.Ok, "httpStatus": 401}, False),
            ({"st": Status.Error, "httpStatus": 200}, False),
            ({"st": Status.Ok}, False),
            ({"st": Status.Error}, False),
            ({"st": Status.ParseError, "httpStatus": "not-a-number"}, True),
            (None, False),
            ({}, False),
            ("oops", False),
            ([], False),
        ]
        for raw, expected, *label in cases:
            self.assertIs(IsLoginRouteFailure(raw), expected,
                          "raw={!r} {}".format(raw, label[0] if label else ""))
        # httpStatus 字段类型异常按 0 处理，但 st 仍参与判断
        self.assertIs(IsLoginRouteFailure({"st": Status.TimeOut, "httpStatus": "bad"}), True)
        self.assertIs(IsLoginRouteFailure({"st": Status.Error, "httpStatus": "bad"}), False)
        self.assertIs(IsLoginRouteFailure({"st": Status.Error, "httpStatus": None}), False)


class LoginNewWidgetFallbackTests(unittest.TestCase):
    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-login-route-")
        self._cfgPatcher = mock.patch.object(Setting, "GetConfigPath", return_value=self.tmpDir)
        self._cfgPatcher.start()
        Setting.InitLoadSetting()
        Str.Reload()
        self.addCleanup(self._cleanup)
        self.owner = None
        self.fakeQtOwner = None

    def _cleanup(self):
        try:
            self._cfgPatcher.stop()
        except Exception:
            pass
        for setting in RESET_SETTINGS:
            reset_setting_value(setting)
        shutil.rmtree(self.tmpDir, ignore_errors=True)

    def _make_widget(self):
        if self.owner is None:
            self.owner = FakeOwner()
        if self.fakeQtOwner is None:
            self.fakeQtOwner = FakeQtOwner(self.owner)
            patcher = mock.patch.object(login_module, "QtOwner", return_value=self.fakeQtOwner)
            patcher.start()
            self.addCleanup(patcher.stop)
        return LoginNewWidget(self.owner)

    def _deliver(self, raw, index=None):
        if index is None:
            index = len(self.owner.tasks) - 1
        _request, callback, backParam = self.owner.tasks[index]
        self.assertIsNone(backParam)
        callback(raw)

    def _api_indexes(self):
        return [getattr(r, "apiIndex", None) for r in self.owner.requests]

    def test_timeout_then_success_switches_route_saves_and_prompts(self):
        widget = self._make_widget()
        self.owner.userEdit_2.setText("alice")
        self.owner.passwdEdit_2.setText("secret")
        widget.Login()

        self.assertEqual(len(self.owner.requests), 1)
        req1 = self.owner.requests[0]
        self.assertEqual(req1.apiIndex, 1)
        self.assertEqual(req1.url, GlobalConfig.Url2List.value[0] + "/login")
        self.assertEqual(req1.method, "POST")
        self.assertEqual(self.owner.cancelProbeCount, 1)
        self.assertEqual(self.fakeQtOwner.showLoadingCount, 1)
        self.assertTrue(widget._loginInFlight)
        self.assertEqual(self.owner.tasks[0][1], widget.LoginBack)

        # 用户中途改了输入框：回退过程仍使用快照
        self.owner.userEdit_2.setText("changed-user")
        self.owner.passwdEdit_2.setText("changed-pass")
        self.owner.radioButton_2.setChecked(False)
        self.owner.radioButton_2.checkedCalls.clear()

        self._deliver(timeout_raw())
        self.assertEqual(len(self.owner.requests), 2)
        req2 = self.owner.requests[1]
        self.assertEqual(req2.apiIndex, 2)
        self.assertEqual(req2.url, GlobalConfig.Url2List.value[1] + "/login")
        self.assertIn("alice", req2.params)
        self.assertIn("secret", req2.params)
        self.assertNotIn("changed", req2.params)
        # 中间失败：不关 Loading、不 CheckShowMsg、不弹切换提示
        self.assertEqual(self.fakeQtOwner.closeLoadingCount, 0)
        self.assertEqual(self.fakeQtOwner.checkShowMsgRaw, [])
        self.assertEqual(self.fakeQtOwner.showMsgList, [])
        self.assertEqual(self.fakeQtOwner.showLoadingCount, 1)
        self.assertTrue(widget._loginInFlight)

        success = ok_raw()
        self._deliver(success)

        self.assertEqual(self._api_indexes(), [1, 2])
        self.assertEqual(self.fakeQtOwner.showLoadingCount, 1)
        self.assertEqual(self.fakeQtOwner.closeLoadingCount, 1)
        self.assertEqual(self.fakeQtOwner.checkShowMsgRaw, [success])
        self.assertEqual(self.fakeQtOwner.showMsgList, ["已自动切换至分流2"])
        self.assertEqual(self.fakeQtOwner.openIndexCount, 1)
        self.assertEqual(self.fakeQtOwner.setLoginCount, 1)
        self.assertEqual(self.fakeQtOwner.setUserList, [success["user"]])
        self.assertEqual(self.owner.navigationWidget.loginSucBackCount, 1)
        self.assertTrue(self.owner.radioButton_2.isChecked())
        self.assertEqual(self.owner.radioButton_2.checkedCalls, [True])
        self.assertFalse(widget._loginInFlight)
        self.assertEqual(widget._loginCandidates, [])

        self.assertEqual(Setting.ProxySelectIndex.value, 2)
        self.assertEqual(Setting.UserId.value, "alice")
        self.assertEqual(base64.b64decode(Setting.Password.value).decode("utf-8"), "secret")
        settings = QSettings(os.path.join(self.tmpDir, "config.ini"), QSettings.Format.IniFormat)
        settings.sync()
        self.assertEqual(int(settings.value("ProxySetting/ProxySelectIndex")), 2)

    def test_password_error_not_retried(self):
        widget = self._make_widget()
        widget.Login()
        raw = {"st": Status.Error, "httpStatus": 200, "errorMsg": "用户名密码错误", "message": ""}
        self._deliver(raw)

        self.assertEqual(len(self.owner.requests), 1)
        self.assertEqual(self._api_indexes(), [1])
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        self.assertEqual(self.fakeQtOwner.checkShowMsgRaw, [raw])
        self.assertEqual(self.fakeQtOwner.showMsgList, [])
        self.assertEqual(self.fakeQtOwner.closeLoadingCount, 1)
        self.assertEqual(self.fakeQtOwner.showLoadingCount, 1)
        self.assertEqual(self.fakeQtOwner.openIndexCount, 0)
        self.assertEqual(self.owner.radioButton_2.checkedCalls, [])
        self.assertFalse(widget._loginInFlight)
        self.assertEqual(widget._loginCandidates, [])

    def test_all_timeout_final_failure_then_login_restarts_from_first(self):
        widget = self._make_widget()
        widget.Login()
        for i in range(1, 5):
            self.assertEqual(self.owner.requests[-1].apiIndex, i)
            self.assertEqual(self.owner.requests[-1].url, GlobalConfig.Url2List.value[i - 1] + "/login")
            raw = timeout_raw()
            self._deliver(raw)
            if i < 4:
                self.assertTrue(widget._loginInFlight)
        self.assertEqual(self._api_indexes(), [1, 2, 3, 4])
        self.assertEqual(self.fakeQtOwner.showLoadingCount, 1)
        self.assertEqual(self.fakeQtOwner.closeLoadingCount, 1)
        self.assertEqual(self.fakeQtOwner.checkShowMsgRaw, [raw])
        self.assertEqual(self.fakeQtOwner.showMsgList, [])
        self.assertEqual(self.fakeQtOwner.openIndexCount, 0)
        self.assertFalse(widget._loginInFlight)
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        self.assertEqual(self.owner.radioButton_2.checkedCalls, [])

        # 再点一次 Login：必须能从候选 1 重新开始
        widget.Login()
        self.assertEqual(len(self.owner.requests), 5)
        self.assertEqual(self.owner.requests[-1].apiIndex, 1)
        self.assertEqual(self.fakeQtOwner.showLoadingCount, 2)
        self._deliver(ok_raw())
        self.assertEqual(self.fakeQtOwner.closeLoadingCount, 2)
        self.assertEqual(len(self.fakeQtOwner.checkShowMsgRaw), 2)
        self.assertEqual(self.fakeQtOwner.showMsgList, [])
        self.assertEqual(self.fakeQtOwner.openIndexCount, 1)
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        self.assertFalse(widget._loginInFlight)

    def test_auto_fallback_disabled_only_one_attempt(self):
        Setting.LoginRouteAutoFallback.SetValue(0)
        widget = self._make_widget()
        widget.Login()
        self.assertEqual(len(widget._loginCandidates), 1)
        self._deliver(timeout_raw())
        self.assertEqual(self._api_indexes(), [1])
        self.assertEqual(self.fakeQtOwner.checkShowMsgRaw[-1]["st"], Status.TimeOut)
        self.assertEqual(self.fakeQtOwner.closeLoadingCount, 1)
        self.assertEqual(self.fakeQtOwner.showLoadingCount, 1)
        self.assertEqual(self.fakeQtOwner.showMsgList, [])
        self.assertFalse(widget._loginInFlight)
        self.assertEqual(Setting.ProxySelectIndex.value, 1)

    def test_double_click_only_one_request_and_one_loading(self):
        widget = self._make_widget()
        widget.Login()
        widget.Login()
        widget.Login()
        self.assertEqual(len(self.owner.requests), 1)
        self.assertEqual(self.fakeQtOwner.showLoadingCount, 1)
        self.assertEqual(self.owner.cancelProbeCount, 1)
        self._deliver(ok_raw())
        self.assertEqual(self.fakeQtOwner.closeLoadingCount, 1)
        self.assertEqual(self.fakeQtOwner.openIndexCount, 1)
        self.assertEqual(self.fakeQtOwner.showMsgList, [])
        self.assertFalse(widget._loginInFlight)

    def test_owner_without_cancel_probe_still_logs_in(self):
        self.owner = FakeOwner()
        self.owner.CancelLoginRouteProbe = None
        widget = self._make_widget()
        widget.Login()
        self.assertEqual(len(self.owner.requests), 1)
        self._deliver(ok_raw())
        self.assertEqual(self.fakeQtOwner.openIndexCount, 1)

    def test_selected_5_candidate_order_and_fallback_to_4(self):
        Setting.ProxySelectIndex.SetValue(5)
        widget = self._make_widget()
        widget.Login()
        expectedUrls = [GlobalConfig.GetApiUrl2(5) + "/login"] + [
            u + "/login" for u in GlobalConfig.Url2List.value]
        for n, index in enumerate([5, 1, 2, 3, 4]):
            req = self.owner.requests[-1]
            self.assertEqual(req.apiIndex, index)
            self.assertEqual(req.url, expectedUrls[n])
            self.assertEqual(req.proxyUrl, "")
            # 当前候选 5 仍是 CDN 分流；回退候选 1..4 必须按各自 apiIndex 重建为普通线路
            self.assertEqual(req.isCdnIp, n == 0)
            if n < 4:
                self._deliver(timeout_raw())
        self._deliver(ok_raw())
        self.assertEqual(self._api_indexes(), [5, 1, 2, 3, 4])
        self.assertEqual(Setting.ProxySelectIndex.value, 4)
        self.assertTrue(self.owner.radioButton_4.isChecked())
        self.assertEqual(self.fakeQtOwner.showMsgList, ["已自动切换至分流4"])
        self.assertEqual(self.fakeQtOwner.closeLoadingCount, 1)
        self.assertEqual(len(self.fakeQtOwner.checkShowMsgRaw), 1)

    def test_selected_6_candidate_order_all_fail_keeps_6(self):
        Setting.ProxySelectIndex.SetValue(6)
        widget = self._make_widget()
        widget.Login()
        # selected=6 时：当前候选 6 仍走 US 反代并保留既有 /login/ 尾斜杠；
        # 回退候选 1..4 必须按各自 apiIndex 重建为直连（无 proxyUrl、无 CDN IP、无尾斜杠）。
        expectedUrls = [GlobalConfig.GetApiUrl2(6) + "/login/"] + [
            u + "/login" for u in GlobalConfig.Url2List.value]
        for n, index in enumerate([6, 1, 2, 3, 4]):
            req = self.owner.requests[-1]
            self.assertEqual(req.apiIndex, index)
            self.assertEqual(req.url, expectedUrls[n])
            self.assertFalse(req.isCdnIp)
            if n == 0:
                self.assertEqual(req.proxyUrl, GlobalConfig.ProxyApiDomain2.value)
                self.assertTrue(req.url.endswith("/login/"))
            else:
                self.assertEqual(req.proxyUrl, "")
                self.assertFalse(req.url.endswith("/login/"))
            self._deliver(timeout_raw())
        self.assertEqual(self._api_indexes(), [6, 1, 2, 3, 4])
        self.assertEqual(Setting.ProxySelectIndex.value, 6)
        self.assertEqual(self.fakeQtOwner.showMsgList, [])
        self.assertEqual(self.fakeQtOwner.closeLoadingCount, 1)
        self.assertEqual(self.fakeQtOwner.checkShowMsgRaw[-1]["st"], Status.TimeOut)
        self.assertFalse(widget._loginInFlight)

    def test_selected_2_fails_then_1_succeeds(self):
        Setting.ProxySelectIndex.SetValue(2)
        widget = self._make_widget()
        widget.Login()
        self.assertEqual(self.owner.requests[-1].apiIndex, 2)
        self.assertEqual(self.owner.requests[-1].url, GlobalConfig.Url2List.value[1] + "/login")
        self._deliver(timeout_raw())
        self.assertEqual(self.owner.requests[-1].apiIndex, 1)
        self.assertEqual(self.owner.requests[-1].url, GlobalConfig.Url2List.value[0] + "/login")
        self.owner.radioButton_1.setChecked(False)
        self.owner.radioButton_1.checkedCalls.clear()
        self._deliver(ok_raw())
        self.assertEqual(self._api_indexes(), [2, 1])
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        self.assertTrue(self.owner.radioButton_1.isChecked())
        self.assertEqual(self.fakeQtOwner.showMsgList, ["已自动切换至分流1"])
        self.assertEqual(self.fakeQtOwner.closeLoadingCount, 1)
        self.assertEqual(len(self.fakeQtOwner.checkShowMsgRaw), 1)

    def test_selected_3_first_success_no_setting_write_no_prompt(self):
        Setting.ProxySelectIndex.SetValue(3)
        widget = self._make_widget()
        widget.Login()
        self.assertEqual(self.owner.requests[-1].apiIndex, 3)
        success = ok_raw()
        self._deliver(success)
        self.assertEqual(self._api_indexes(), [3])
        self.assertEqual(Setting.ProxySelectIndex.value, 3)
        self.assertEqual(self.owner.radioButton_3.checkedCalls, [])
        self.assertEqual(self.fakeQtOwner.showMsgList, [])
        self.assertEqual(self.fakeQtOwner.checkShowMsgRaw, [success])
        self.assertEqual(self.fakeQtOwner.closeLoadingCount, 1)
        self.assertEqual(self.fakeQtOwner.openIndexCount, 1)
        self.assertFalse(widget._loginInFlight)

    def test_mixed_http_failures_then_success(self):
        widget = self._make_widget()
        widget.Login()
        self._deliver({"st": Status.Error, "httpStatus": 504})
        self.assertEqual(self.owner.requests[-1].apiIndex, 2)
        self._deliver({"st": Status.ParseError, "httpStatus": 403})
        self.assertEqual(self.owner.requests[-1].apiIndex, 3)
        self._deliver({"st": Status.Error, "httpStatus": 429})
        self.assertEqual(self.owner.requests[-1].apiIndex, 4)
        self.assertEqual(self.fakeQtOwner.closeLoadingCount, 0)
        self.assertEqual(self.fakeQtOwner.checkShowMsgRaw, [])
        success = ok_raw()
        self._deliver(success)
        self.assertEqual(self._api_indexes(), [1, 2, 3, 4])
        self.assertEqual(Setting.ProxySelectIndex.value, 4)
        self.assertTrue(self.owner.radioButton_4.isChecked())
        self.assertEqual(self.fakeQtOwner.showMsgList, ["已自动切换至分流4"])
        self.assertEqual(self.fakeQtOwner.checkShowMsgRaw, [success])
        self.assertEqual(self.fakeQtOwner.closeLoadingCount, 1)
        self.assertEqual(self.fakeQtOwner.showLoadingCount, 1)

    def test_http_401_error_not_retried(self):
        widget = self._make_widget()
        widget.Login()
        raw = {"st": Status.Error, "httpStatus": 401}
        self._deliver(raw)
        self.assertEqual(self._api_indexes(), [1])
        self.assertEqual(self.fakeQtOwner.checkShowMsgRaw, [raw])
        self.assertEqual(self.fakeQtOwner.showMsgList, [])
        self.assertFalse(widget._loginInFlight)

    def test_turning_switch_off_mid_flow_takes_effect_immediately(self):
        widget = self._make_widget()
        widget.Login()
        self._deliver(timeout_raw())
        self.assertEqual(self.owner.requests[-1].apiIndex, 2)
        Setting.LoginRouteAutoFallback.SetValue(0)
        raw = timeout_raw()
        self._deliver(raw)
        self.assertEqual(self._api_indexes(), [1, 2])
        self.assertEqual(self.fakeQtOwner.checkShowMsgRaw, [raw])
        self.assertEqual(self.fakeQtOwner.closeLoadingCount, 1)
        self.assertFalse(widget._loginInFlight)

    def test_legacy_direct_login_back_without_login_still_works(self):
        widget = self._make_widget()
        self.owner.userEdit_2.setText("legacy")
        self.owner.passwdEdit_2.setText("pw")
        raw = ok_raw()
        widget.LoginBack(raw)
        self.assertEqual(self.fakeQtOwner.closeLoadingCount, 1)
        self.assertEqual(self.fakeQtOwner.checkShowMsgRaw, [raw])
        self.assertEqual(self.fakeQtOwner.openIndexCount, 1)
        self.assertEqual(Setting.UserId.value, "legacy")
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        self.assertEqual(self.fakeQtOwner.showMsgList, [])
        self.assertFalse(widget._loginInFlight)

    def test_stale_login_back_after_flow_finished_is_ignored(self):
        widget = self._make_widget()
        widget.Login()
        for _ in range(4):
            self._deliver(timeout_raw())
        self.assertEqual(len(self.owner.requests), 4)
        self.assertEqual(self.fakeQtOwner.closeLoadingCount, 1)
        self.assertEqual(len(self.fakeQtOwner.checkShowMsgRaw), 1)
        oldCallback = self.owner.tasks[0][1]
        oldCallback(timeout_raw())
        self.assertEqual(len(self.owner.requests), 4)
        self.assertEqual(self.fakeQtOwner.closeLoadingCount, 1)
        self.assertEqual(len(self.fakeQtOwner.checkShowMsgRaw), 1)
        self.assertFalse(widget._loginInFlight)


class FakeLoginResponse(object):
    def __init__(self, content, status_code=200):
        if isinstance(content, str):
            content = content.encode("utf-8")
        text = content.decode("utf-8", "replace")
        self.raw = SimpleNamespace(
            status_code=status_code,
            content=content,
            cookies=SimpleNamespace(jar=[]),
            text=text,
        )
        self.code = status_code

    def GetText(self):
        return self.raw.text


class LoginReq2HandlerHttpStatusTests(unittest.TestCase):
    """LoginReq2Handler 各条 emit 路径都带 httpStatus，且不改变既有 st 语义。"""

    def _run(self, task):
        emitted = []
        taskObj = SimpleNamespace(taskBack=SimpleNamespace(emit=lambda *args: emitted.append(args)))
        with mock.patch.object(user_handler.TaskBase, "taskObj", taskObj):
            user_handler.LoginReq2Handler()(task)
        self.assertEqual(len(emitted), 1)
        self.assertEqual(emitted[0][0], 1)
        return pickle.loads(emitted[0][1])

    @staticmethod
    def _task(res, status=Status.Ok):
        req = SimpleNamespace(ParseData=lambda _data: json.dumps({"uid": "1", "username": "alice"}))
        return SimpleNamespace(status=status, res=res, req=req, backParam=1)

    def test_success_has_http_status(self):
        res = FakeLoginResponse(json.dumps({"code": 200, "data": "cipher", "errorMsg": "", "message": ""}), 200)
        data = self._run(self._task(res))
        self.assertEqual(data["st"], Status.Ok)
        self.assertEqual(data["httpStatus"], 200)
        self.assertEqual(data["user"].uid, "1")
        self.assertEqual(data["user"].userName, "alice")

    def test_business_error_keeps_error_and_http_status(self):
        content = json.dumps({"code": 201, "errorMsg": "用户名密码错误", "message": ""})
        data = self._run(self._task(FakeLoginResponse(content, 200)))
        self.assertEqual(data["st"], Status.Error)
        self.assertEqual(data["httpStatus"], 200)
        self.assertEqual(data["errorMsg"], "用户名密码错误")

    def test_parse_error_on_503_keeps_parse_error_and_http_status(self):
        data = self._run(self._task(FakeLoginResponse("<html>Bad Gateway</html>", 503)))
        self.assertEqual(data["st"], Status.ParseError)
        self.assertEqual(data["httpStatus"], 503)

    def test_transport_failure_has_zero_http_status(self):
        data = self._run(self._task(FakeLoginResponse("", 0), status=Status.TimeOut))
        self.assertEqual(data["st"], Status.TimeOut)
        self.assertEqual(data["httpStatus"], 0)


class LoginReq2ApiIndexTests(unittest.TestCase):
    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-login-route-")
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

    def _fake_dns(self, dohDict, echConfig=""):
        """临时替换真实 QtOwner 单例的 DoH IP 缓存/ECH 配置，结束后原样恢复。"""
        owner = RealQtOwner()
        oldDoh = owner.dohIpDict
        oldEch = owner.echConfig
        owner.dohIpDict = dict(dohDict)
        owner.echConfig = echConfig

        def restore():
            owner.dohIpDict = oldDoh
            owner.echConfig = oldEch

        self.addCleanup(restore)
        return owner

    def test_api_index_none_keeps_old_default_url(self):
        Setting.ProxySelectIndex.SetValue(2)
        request = login_module.req.LoginReq2("alice", "secret")
        self.assertEqual(request.url, GlobalConfig.GetApiUrl() + "/login")
        self.assertEqual(request.url, GlobalConfig.Url2List.value[1] + "/login")
        self.assertIsNone(request.apiIndex)

    def test_api_index_uses_candidate_url_and_keeps_post_params(self):
        Setting.ProxySelectIndex.SetValue(1)
        request = login_module.req.LoginReq2("alice", "secret", apiIndex=3)
        self.assertEqual(request.apiIndex, 3)
        self.assertEqual(request.url, GlobalConfig.GetApiUrl2(3) + "/login")
        self.assertEqual(request.method, "POST")
        self.assertEqual(request.params, "username=alice&password=secret")
        self.assertNotEqual(request.url, GlobalConfig.Url2List.value[0] + "/login")

    def test_login_request_drops_authorization_header(self):
        oldToken = RealQtOwner().user.jwttoken
        try:
            RealQtOwner().user.jwttoken = "secret-token"
            request = login_module.req.LoginReq2("alice", "secret", apiIndex=2)
            self.assertFalse(any("authorization" in str(k).lower() for k in request.headers))
        finally:
            RealQtOwner().user.jwttoken = oldToken

    def test_api_index_none_keeps_old_setting_routing(self):
        Setting.ProxySelectIndex.SetValue(6)
        old6 = login_module.req.LoginReq2("alice", "secret")
        self.assertIsNone(old6.apiIndex)
        self.assertEqual(old6.url, GlobalConfig.GetApiUrl2(6) + "/login/")
        self.assertEqual(old6.proxyUrl, GlobalConfig.ProxyApiDomain2.value)
        self.assertFalse(old6.isCdnIp)

        Setting.ProxySelectIndex.SetValue(5)
        old5 = login_module.req.LoginReq2("alice", "secret")
        self.assertIsNone(old5.apiIndex)
        self.assertEqual(old5.url, GlobalConfig.GetApiUrl2(5) + "/login")
        self.assertEqual(old5.proxyUrl, "")
        self.assertTrue(old5.isCdnIp)

    def test_explicit_index_routing_is_independent_of_current_setting(self):
        Setting.ProxySelectIndex.SetValue(1)
        proxy = login_module.req.LoginReq2("alice", "secret", apiIndex=6)
        self.assertEqual(proxy.proxyUrl, GlobalConfig.ProxyApiDomain2.value)
        self.assertEqual(proxy.url, GlobalConfig.GetApiUrl2(6) + "/login/")
        self.assertFalse(proxy.isCdnIp)
        cdn = login_module.req.LoginReq2("alice", "secret", apiIndex=5)
        self.assertTrue(cdn.isCdnIp)
        self.assertEqual(cdn.proxyUrl, "")
        self.assertEqual(cdn.url, GlobalConfig.GetApiUrl2(5) + "/login")
        self.assertEqual(Setting.ProxySelectIndex.value, 1)

    def test_selected_6_explicit_candidate_rebuilds_ip_and_curl_opt(self):
        Setting.ProxySelectIndex.SetValue(6)
        Setting.ProxyIpValue.SetValue("9.9.9.9")
        Setting.EnableDoh.SetValue(1)
        self._fake_dns({
            "www.cdnbtd.cc": ["1.1.1.1"],
            "www.cdnutc.cc": ["1.1.1.2"],
            "www.cdngwc.net": ["1.1.1.3"],
            "www.cdngwc.club": ["1.1.1.4"],
            "jm2-api.jpacg.cc": ["2.2.2.2"],
        }, "FAKEECH")
        proxyHost = GlobalConfig.ProxyApiDomain2.value

        cur = login_module.req.LoginReq2("alice", "secret", apiIndex=6)
        self.assertEqual(cur.proxyUrl, proxyHost)
        self.assertEqual(cur.url, GlobalConfig.GetApiUrl2(6) + "/login/")
        self.assertFalse(cur.isCdnIp)
        self.assertEqual(cur.ipList, ["2.2.2.2"])
        self.assertTrue(cur.isDohIp)
        self.assertEqual(cur.curl_opt.get(CurlOpt.RESOLVE), ["{}:443:2.2.2.2".format(proxyHost)])
        self.assertNotIn(CurlOpt.ECH, cur.curl_opt)

        cand = login_module.req.LoginReq2("alice", "secret", apiIndex=1)
        self.assertEqual(cand.url, GlobalConfig.Url2List.value[0] + "/login")
        self.assertEqual(cand.proxyUrl, "")
        self.assertFalse(cand.isCdnIp)
        self.assertEqual(cand.ipList, ["1.1.1.1"])
        self.assertTrue(cand.isDohIp)
        resolve = cand.curl_opt.get(CurlOpt.RESOLVE)
        self.assertEqual(resolve[0], "www.cdnbtd.cc:443:1.1.1.1")
        self.assertIn("www.cdnutc.cc:443:1.1.1.2", resolve)
        self.assertNotIn("{}:443:2.2.2.2".format(proxyHost), resolve)
        self.assertEqual(cand.curl_opt.get(CurlOpt.ECH), "ecl:FAKEECH")

    def test_selected_5_explicit_candidate_rebuilds_cdn_ip_and_curl_opt(self):
        Setting.ProxySelectIndex.SetValue(5)
        Setting.ProxyIpValue.SetValue("9.9.9.9, 9.9.9.8")
        Setting.EnableDoh.SetValue(1)
        self._fake_dns({
            "www.cdnbtd.cc": ["1.1.1.1"],
            "www.cdngwc.net": ["1.1.1.3"],
        }, "FAKEECH")

        cur = login_module.req.LoginReq2("alice", "secret", apiIndex=5)
        self.assertTrue(cur.isCdnIp)
        self.assertEqual(cur.proxyUrl, "")
        self.assertEqual(cur.url, GlobalConfig.GetApiUrl2(5) + "/login")
        self.assertEqual(cur.ipList, ["9.9.9.9", "9.9.9.8"])
        self.assertFalse(cur.isDohIp)
        self.assertEqual(cur.curl_opt.get(CurlOpt.RESOLVE)[0],
                         "www.cdngwc.net:443:9.9.9.9,9.9.9.8")
        self.assertEqual(cur.curl_opt.get(CurlOpt.ECH), "ecl:FAKEECH")

        cand = login_module.req.LoginReq2("alice", "secret", apiIndex=1)
        self.assertFalse(cand.isCdnIp)
        self.assertEqual(cand.proxyUrl, "")
        self.assertEqual(cand.url, GlobalConfig.Url2List.value[0] + "/login")
        self.assertEqual(cand.ipList, ["1.1.1.1"])
        self.assertTrue(cand.isDohIp)
        self.assertEqual(cand.curl_opt.get(CurlOpt.RESOLVE),
                         ["www.cdnbtd.cc:443:1.1.1.1", "www.cdngwc.net:443:1.1.1.3"])
        self.assertNotIn("9.9.9.9", str(cand.curl_opt.get(CurlOpt.RESOLVE)))
        self.assertEqual(cand.curl_opt.get(CurlOpt.ECH), "ecl:FAKEECH")

    def test_explicit_routing_equivalent_to_setting_routing(self):
        Setting.ProxyIpValue.SetValue("9.9.9.9, 9.9.9.8")
        Setting.EnableDoh.SetValue(1)
        self._fake_dns({
            "www.cdnbtd.cc": ["1.1.1.1"],
            "www.cdnutc.cc": ["1.1.1.2"],
            "www.cdngwc.net": ["1.1.1.3"],
            "www.cdngwc.club": ["1.1.1.4"],
            "jm2-api.jpacg.cc": ["2.2.2.2"],
        }, "FAKEECH")
        fields = ("url", "proxyUrl", "isCdnIp", "isDohIp", "ipList", "curl_opt",
                  "timeout", "isApi", "isImg", "isRegister", "isOtherCloudFlare")
        for selected in (1, 2, 3, 4, 5, 6):
            for candidate in (1, 2, 3, 4, 5, 6):
                Setting.ProxySelectIndex.SetValue(candidate)
                baseline = login_module.req.LoginReq2("alice", "secret")
                Setting.ProxySelectIndex.SetValue(selected)
                explicit = login_module.req.LoginReq2("alice", "secret", apiIndex=candidate)
                self.assertEqual(Setting.ProxySelectIndex.value, selected)
                for field in fields:
                    self.assertEqual(getattr(explicit, field), getattr(baseline, field),
                                     "selected={} candidate={} field={}".format(selected, candidate, field))
                self.assertFalse(any("authorization" in str(k).lower() for k in explicit.headers))



if __name__ == "__main__":
    unittest.main()
