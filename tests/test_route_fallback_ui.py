# -*- coding: utf-8 -*-
"""R14：全局超时自动切换分流 UI 测试（设置项、总开关 checkbox、信号同步、手动清健康）。

全离线：临时配置目录 + fake QtOwner + 独立 QtTaskQObject；真实 LoginNewView（offscreen），
不启动网络、不读写真实 config.ini、不碰真实下载目录。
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

from PySide6.QtCore import QCoreApplication, QSettings
from PySide6.QtWidgets import QApplication, QCheckBox

APP = QApplication.instance() or QApplication([])
logging.getLogger().addHandler(logging.NullHandler())

from config.setting import Setting
from server.route_fallback import (
    GetUsableRouteCandidates,
    MarkRouteFailure,
    ResetRouteHealth,
)
from task.qt_task import QtTaskQObject, TaskBase
from tools.str import Str
from view.user import login_new_view as login_view_module
from view.user import login_new_widget as login_widget_module
from view.user import login_proxy_new_widget as login_proxy_module
from view.user.login_new_view import LoginNewView

GLOBAL_BOX_TEXT = "全局超时自动切换分流"
GLOBAL_BOX_TOOLTIP = (
    "只读页面、图片/下载图片请求超时或线路异常时，自动先试当前分流，再依次尝试分流1–4；"
    "成功后保存并提示。401/404/业务错误不切换，写操作不重放；已失败线路短时间不重复尝试。"
    "登录回退由上方开关单独控制。默认开启，即时生效。"
)

RESET_SETTINGS = (
    Setting.ProxySelectIndex,
    Setting.ProxyImgSelectIndex,
    Setting.GlobalRouteAutoFallback,
    Setting.LoginRouteAutoFallback,
    Setting.LoginRouteHealthCheck,
    Setting.UserId,
    Setting.Password,
    Setting.SavePassword,
    Setting.AutoLogin,
    Setting.EnableDoh,
    Setting.DohAddress,
    Setting.ProxyIpValue,
    Setting.ProxyIpCountry,
    Setting.PreferCDNList,
)


def reset_setting_value(setting):
    setting._value = setting.defaultV
    setting.setV = setting.defaultV
    setting.autoValue = 0


class FakeSettingView(object):
    """替代真实 SettingView：只记录事件，不写 Setting/不弹窗。"""

    def __init__(self):
        self.buttonClickEvents = []
        self.lineEditEvents = []
        self.checkButtonEvents = []

    def ButtonClickEvent(self, *args):
        self.buttonClickEvents.append(args)

    def LineEditEvent(self, *args):
        self.lineEditEvents.append(args)

    def CheckButtonEvent(self, *args):
        self.checkButtonEvents.append(args)


class FakeUiQtOwner(object):
    """替代 QtOwner：记录 UpdateProxyName/ShowMsg，不触碰真实窗口与网络。"""

    def __init__(self):
        self.dohIpDict = {}
        self.showMsgList = []
        self.updateProxyNameCount = 0
        self.settingView = FakeSettingView()

    def reset(self):
        self.showMsgList = []
        self.updateProxyNameCount = 0

    def ShowMsg(self, msg):
        self.showMsgList.append(msg)

    def UpdateProxyName(self, *args):
        self.updateProxyNameCount += 1


class _UiTestBase(unittest.TestCase):
    """公共夹具：tmpdir 配置目录、fake owner、独立 taskObj、视图清理。"""

    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-r14-ui-")
        self._cfgPatcher = mock.patch.object(Setting, "GetConfigPath", return_value=self.tmpDir)
        self._cfgPatcher.start()
        Setting.InitLoadSetting()
        Str.Reload()
        ResetRouteHealth()
        self.fakeQtOwner = FakeUiQtOwner()
        self._patchers = []
        self.views = []
        self.taskObj = None
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        for patcher in reversed(self._patchers):
            try:
                patcher.stop()
            except Exception:
                pass
        self._patchers = []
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
        self.views = []
        QCoreApplication.processEvents()
        ResetRouteHealth()
        for setting in RESET_SETTINGS:
            reset_setting_value(setting)
        try:
            self._cfgPatcher.stop()
        except Exception:
            pass
        shutil.rmtree(self.tmpDir, ignore_errors=True)

    def _make_view(self, fallback=None, selectApi=None, selectImg=None):
        if fallback is not None:
            Setting.GlobalRouteAutoFallback.SetValue(int(fallback))
        if selectApi is not None:
            Setting.ProxySelectIndex.SetValue(int(selectApi))
        if selectImg is not None:
            Setting.ProxyImgSelectIndex.SetValue(int(selectImg))
        for module in (login_view_module, login_widget_module, login_proxy_module):
            patcher = mock.patch.object(module, "QtOwner", return_value=self.fakeQtOwner)
            patcher.start()
            self._patchers.append(patcher)
        taskObj = QtTaskQObject()
        patcher = mock.patch.object(TaskBase, "taskObj", taskObj)
        patcher.start()
        self._patchers.append(patcher)
        self.taskObj = taskObj
        view = LoginNewView()
        self.views.append(view)
        return view

    def _read_ini_global(self):
        settings = QSettings(os.path.join(self.tmpDir, "config.ini"), QSettings.Format.IniFormat)
        settings.sync()
        return int(settings.value("ProxySetting/GlobalRouteAutoFallback"))

    def _init_proxy_handlers(self, view):
        # 触发 __InitSetting 连接（手动 radio 清健康只在 Init 时接线）；屏蔽 DoH 探网
        view.proxyWidget.isInitProxy = False
        with mock.patch.object(view.proxyWidget, "CheckDohReq"), \
                mock.patch.object(view.proxyWidget, "InitDohDns"):
            view.proxyWidget.Init()


class GlobalRouteAutoFallbackSettingTests(_UiTestBase):
    def test_default_value_and_reset_flag(self):
        item = Setting.GlobalRouteAutoFallback
        self.assertEqual(item.defaultV, 1)
        self.assertEqual(item.value, 1)
        self.assertEqual(item.setV, 1)
        self.assertIs(item.isNeedReset, False)

    def test_set_value_writes_tmp_config_ini(self):
        Setting.GlobalRouteAutoFallback.SetValue(0)
        self.assertEqual(Setting.GlobalRouteAutoFallback.value, 0)
        self.assertEqual(Setting.GlobalRouteAutoFallback.setV, 0)
        self.assertEqual(self._read_ini_global(), 0)
        Setting.GlobalRouteAutoFallback.SetValue(1)
        self.assertEqual(Setting.GlobalRouteAutoFallback.value, 1)
        self.assertEqual(Setting.GlobalRouteAutoFallback.setV, 1)
        self.assertEqual(self._read_ini_global(), 1)

    def test_init_load_missing_key_defaults_on_and_legacy_off_loads_off(self):
        iniPath = os.path.join(self.tmpDir, "config.ini")
        self.assertFalse(os.path.exists(iniPath))
        Setting.InitLoadSetting()
        self.assertEqual(Setting.GlobalRouteAutoFallback.value, 1)
        self.assertEqual(Setting.GlobalRouteAutoFallback.setV, 1)
        # 旧/新 ini 明确写 0：加载为 0
        settings = QSettings(iniPath, QSettings.Format.IniFormat)
        settings.setValue("ProxySetting/GlobalRouteAutoFallback", 0)
        settings.sync()
        del settings
        Setting.InitLoadSetting()
        self.assertEqual(Setting.GlobalRouteAutoFallback.value, 0)
        self.assertEqual(Setting.GlobalRouteAutoFallback.setV, 0)
        # 删除键后重新加载：缺省 → 1
        os.remove(iniPath)
        Setting.InitLoadSetting()
        self.assertEqual(Setting.GlobalRouteAutoFallback.value, 1)
        self.assertEqual(Setting.GlobalRouteAutoFallback.setV, 1)


class GlobalRouteFallbackCheckboxTests(_UiTestBase):
    def test_widget_properties_layout_order_and_tab_order(self):
        view = self._make_view()
        box = view.globalRouteFallbackBox
        self.assertEqual(box.objectName(), "globalRouteFallbackBox")
        self.assertIsInstance(box, QCheckBox)
        self.assertEqual(box.text(), GLOBAL_BOX_TEXT)
        self.assertEqual(box.toolTip(), GLOBAL_BOX_TOOLTIP)
        self.assertIs(box.parent(), view.scrollAreaWidgetContents_3)
        layout = view.verticalLayout_10
        idx = layout.indexOf(box)
        self.assertGreaterEqual(idx, 1)
        prevItem = layout.itemAt(idx - 1)
        self.assertIsNotNone(prevItem)
        self.assertIs(prevItem.widget(), view.loginRouteProbeBox)
        self.assertEqual(prevItem.widget().objectName(), "loginRouteProbeBox")
        # 新开关是 verticalLayout_10 的最后一项、紧跟 loginRouteProbeBox
        self.assertEqual(idx, layout.count() - 1)
        # R12 两开关对象/文案/父子关系保持不变
        self.assertEqual(view.loginAutoFallbackBox.objectName(), "loginAutoFallbackBox")
        self.assertEqual(view.loginRouteProbeBox.objectName(), "loginRouteProbeBox")
        self.assertEqual(view.loginAutoFallbackBox.text(), "登录失败时自动切换线路")
        self.assertEqual(view.loginRouteProbeBox.text(), "启动时检测登录线路")
        self.assertIs(view.loginAutoFallbackBox.parent(), view.scrollAreaWidgetContents_3)
        self.assertIs(view.loginRouteProbeBox.parent(), view.scrollAreaWidgetContents_3)
        # 键盘 Tab 顺序：loginRouteProbeBox 之后是 globalRouteFallbackBox
        self.assertIs(view.loginRouteProbeBox.nextInFocusChain(), box)

    def test_default_checked_and_load_setting_echo_without_writeback(self):
        view = self._make_view()
        box = view.globalRouteFallbackBox
        self.assertTrue(box.isChecked())
        self.assertEqual(Setting.GlobalRouteAutoFallback.value, 1)
        self.assertEqual(Setting.GlobalRouteAutoFallback.setV, 1)

        Setting.GlobalRouteAutoFallback.SetValue(0)
        view.proxyWidget.LoadSetting()
        self.assertFalse(box.isChecked())
        self.assertEqual(Setting.GlobalRouteAutoFallback.value, 0)
        self.assertEqual(Setting.GlobalRouteAutoFallback.setV, 0)

        Setting.GlobalRouteAutoFallback.SetValue(1)
        view.proxyWidget.LoadSetting()
        self.assertTrue(box.isChecked())
        self.assertEqual(Setting.GlobalRouteAutoFallback.value, 1)
        self.assertEqual(Setting.GlobalRouteAutoFallback.setV, 1)

    def test_starts_unchecked_when_setting_off(self):
        view = self._make_view(fallback=0)
        self.assertFalse(view.globalRouteFallbackBox.isChecked())
        self.assertEqual(Setting.GlobalRouteAutoFallback.value, 0)
        self.assertEqual(Setting.GlobalRouteAutoFallback.setV, 0)

    def test_unchecked_when_legacy_ini_off_loaded(self):
        iniPath = os.path.join(self.tmpDir, "config.ini")
        settings = QSettings(iniPath, QSettings.Format.IniFormat)
        settings.setValue("ProxySetting/GlobalRouteAutoFallback", 0)
        settings.sync()
        del settings
        Setting.InitLoadSetting()
        self.assertEqual(Setting.GlobalRouteAutoFallback.value, 0)
        view = self._make_view()
        self.assertFalse(view.globalRouteFallbackBox.isChecked())
        # 回显不反写
        self.assertEqual(Setting.GlobalRouteAutoFallback.value, 0)
        self.assertEqual(Setting.GlobalRouteAutoFallback.setV, 0)
        self.assertEqual(self._read_ini_global(), 0)

    def test_click_writes_setting_and_ini_silently(self):
        view = self._make_view()
        box = view.globalRouteFallbackBox
        self.fakeQtOwner.showMsgList.clear()
        self.assertTrue(box.isChecked())

        box.click()
        self.assertFalse(box.isChecked())
        self.assertEqual(Setting.GlobalRouteAutoFallback.value, 0)
        self.assertEqual(Setting.GlobalRouteAutoFallback.setV, 0)
        self.assertEqual(self._read_ini_global(), 0)
        self.assertEqual(self.fakeQtOwner.showMsgList, [])

        box.click()
        self.assertTrue(box.isChecked())
        self.assertEqual(Setting.GlobalRouteAutoFallback.value, 1)
        self.assertEqual(Setting.GlobalRouteAutoFallback.setV, 1)
        self.assertEqual(self._read_ini_global(), 1)
        self.assertEqual(self.fakeQtOwner.showMsgList, [])

    def test_new_switch_independent_from_r12_switches(self):
        view = self._make_view()
        globalBox = view.globalRouteFallbackBox
        autoBox = view.loginAutoFallbackBox
        probeBox = view.loginRouteProbeBox
        self.assertTrue(globalBox.isChecked())
        self.assertTrue(autoBox.isChecked())
        self.assertTrue(probeBox.isChecked())

        autoBox.click()
        self.assertFalse(autoBox.isChecked())
        self.assertEqual(Setting.LoginRouteAutoFallback.value, 0)
        self.assertTrue(globalBox.isChecked())
        self.assertTrue(probeBox.isChecked())
        self.assertEqual(Setting.GlobalRouteAutoFallback.value, 1)
        self.assertEqual(Setting.LoginRouteHealthCheck.value, 1)

        probeBox.click()
        self.assertFalse(probeBox.isChecked())
        self.assertEqual(Setting.LoginRouteHealthCheck.value, 0)
        self.assertTrue(globalBox.isChecked())
        self.assertEqual(Setting.GlobalRouteAutoFallback.value, 1)

        globalBox.click()
        self.assertFalse(globalBox.isChecked())
        self.assertEqual(Setting.GlobalRouteAutoFallback.value, 0)
        self.assertEqual(Setting.LoginRouteAutoFallback.value, 0)
        self.assertEqual(Setting.LoginRouteHealthCheck.value, 0)
        self.assertEqual(self._read_ini_global(), 0)

        # 回显各开关独立
        Setting.LoginRouteAutoFallback.SetValue(1)
        Setting.LoginRouteHealthCheck.SetValue(1)
        view.proxyWidget.LoadSetting()
        self.assertFalse(globalBox.isChecked())
        self.assertTrue(autoBox.isChecked())
        self.assertTrue(probeBox.isChecked())

        # 重新开启新总开关不影响 R12 设置
        globalBox.click()
        self.assertTrue(globalBox.isChecked())
        self.assertEqual(Setting.GlobalRouteAutoFallback.value, 1)
        self.assertEqual(Setting.LoginRouteAutoFallback.value, 1)
        self.assertEqual(Setting.LoginRouteHealthCheck.value, 1)

    def test_retranslate_keeps_state_and_new_copy(self):
        view = self._make_view(fallback=0)
        box = view.globalRouteFallbackBox
        self.assertFalse(box.isChecked())
        view.retranslateUi(view)
        self.assertEqual(box.objectName(), "globalRouteFallbackBox")
        self.assertEqual(box.text(), GLOBAL_BOX_TEXT)
        self.assertEqual(box.toolTip(), GLOBAL_BOX_TOOLTIP)
        self.assertFalse(box.isChecked())
        self.assertEqual(Setting.GlobalRouteAutoFallback.value, 0)
        self.assertEqual(Setting.GlobalRouteAutoFallback.setV, 0)
        self.assertEqual(view.loginAutoFallbackBox.text(), "登录失败时自动切换线路")
        self.assertEqual(view.loginRouteProbeBox.text(), "启动时检测登录线路")


class AutoRouteSwitchedSignalTests(_UiTestBase):
    def test_api_signal_updates_radio_name_and_toast(self):
        view = self._make_view(selectApi=1, selectImg=1)
        self.assertTrue(view.radioButton_1.isChecked())
        self.assertTrue(view.radio_img_1.isChecked())
        self.fakeQtOwner.reset()
        # UI 同步槽本身不应清健康（真实流程由核心先 MarkRouteSuccess）
        MarkRouteFailure("api", 2)
        # 真实流程：核心 ReportRouteSuccess 先写 Setting 再 emit（UI 槽不写 Setting）
        Setting.ProxySelectIndex.SetValue(2)
        self.taskObj.routeAutoSwitched.emit("api", 2)
        QCoreApplication.processEvents()
        self.assertTrue(view.radioButton_2.isChecked())
        for i in (1, 3, 4, 5, 6):
            self.assertFalse(getattr(view, "radioButton_{}".format(i)).isChecked(), "radioButton_{}".format(i))
        # 图片分组选中状态不受影响
        self.assertTrue(view.radio_img_1.isChecked())
        self.assertFalse(view.radio_img_2.isChecked())
        self.assertEqual(self.fakeQtOwner.updateProxyNameCount, 1)
        self.assertEqual(self.fakeQtOwner.showMsgList, ["已自动切换至分流2"])
        # UI 槽不写 Setting（保持核心写入的目标值 2）、不清核心健康
        self.assertEqual(Setting.ProxySelectIndex.value, 2)
        self.assertEqual(Setting.ProxySelectIndex.setV, 2)
        self.assertEqual([i for i, _u in GetUsableRouteCandidates("api", [(1, "u1"), (2, "u2")])], [1])

    def test_image_signal_updates_radio_name_and_toast(self):
        view = self._make_view(selectApi=2, selectImg=1)
        self.assertTrue(view.radioButton_2.isChecked())
        self.assertTrue(view.radio_img_1.isChecked())
        self.fakeQtOwner.reset()
        MarkRouteFailure("image", 3)
        # 真实流程：核心 ReportRouteSuccess 先写 Setting 再 emit（UI 槽不写 Setting）
        Setting.ProxyImgSelectIndex.SetValue(3)
        self.taskObj.routeAutoSwitched.emit("image", 3)
        QCoreApplication.processEvents()
        self.assertTrue(view.radio_img_3.isChecked())
        for i in (1, 2, 4, 5, 6):
            self.assertFalse(getattr(view, "radio_img_{}".format(i)).isChecked(), "radio_img_{}".format(i))
        # API 分组选中状态不受影响
        self.assertTrue(view.radioButton_2.isChecked())
        self.assertFalse(view.radioButton_3.isChecked())
        self.assertEqual(self.fakeQtOwner.updateProxyNameCount, 1)
        self.assertEqual(self.fakeQtOwner.showMsgList, ["图片分流已自动切换至分流3"])
        # UI 槽不写 Setting（保持核心写入的目标值 3）
        self.assertEqual(Setting.ProxyImgSelectIndex.value, 3)
        self.assertEqual(Setting.ProxyImgSelectIndex.setV, 3)
        self.assertEqual(Setting.ProxySelectIndex.value, 2)
        self.assertEqual([i for i, _u in GetUsableRouteCandidates("image", [(1, "i1"), (3, "i3")])], [1])

    def test_stale_api_signal_after_manual_reselect_is_ignored(self):
        # 后台先提交并 emit(api, 2) 排入队列；排队期间用户手动改选 4（Setting=4）
        view = self._make_view(selectApi=4, selectImg=1)
        self.assertTrue(view.radioButton_4.isChecked())
        self.assertTrue(view.radio_img_1.isChecked())
        self.fakeQtOwner.reset()
        Setting.ProxySelectIndex.SetValue(4)
        self.taskObj.routeAutoSwitched.emit("api", 2)
        QCoreApplication.processEvents()
        # 过时信号不得把 radio/顶栏/提示改回旧线路
        self.assertTrue(view.radioButton_4.isChecked())
        self.assertFalse(view.radioButton_2.isChecked())
        self.assertFalse(view.radioButton_1.isChecked())
        self.assertTrue(view.radio_img_1.isChecked())
        self.assertFalse(view.radio_img_2.isChecked())
        self.assertEqual(self.fakeQtOwner.updateProxyNameCount, 0)
        self.assertEqual(self.fakeQtOwner.showMsgList, [])
        self.assertEqual(Setting.ProxySelectIndex.value, 4)
        self.assertEqual(Setting.ProxySelectIndex.setV, 4)
        # 其它 kind 直接忽略（不按 api 兜底处理）
        self.taskObj.routeAutoSwitched.emit("other", 2)
        QCoreApplication.processEvents()
        self.assertTrue(view.radioButton_4.isChecked())
        self.assertEqual(self.fakeQtOwner.updateProxyNameCount, 0)
        self.assertEqual(self.fakeQtOwner.showMsgList, [])
        self.assertEqual(Setting.ProxySelectIndex.value, 4)

    def test_stale_image_signal_after_manual_reselect_is_ignored(self):
        # 后台 emit(image, 2) 排队期间，用户已手动改选图片分流 4（Setting=4）
        view = self._make_view(selectApi=2, selectImg=4)
        self.assertTrue(view.radio_img_4.isChecked())
        self.assertTrue(view.radioButton_2.isChecked())
        self.fakeQtOwner.reset()
        Setting.ProxyImgSelectIndex.SetValue(4)
        self.taskObj.routeAutoSwitched.emit("image", 2)
        QCoreApplication.processEvents()
        # 过时信号不得改图片 radio/顶栏/提示，API 分组也不受影响
        self.assertTrue(view.radio_img_4.isChecked())
        self.assertFalse(view.radio_img_2.isChecked())
        self.assertFalse(view.radio_img_1.isChecked())
        self.assertTrue(view.radioButton_2.isChecked())
        self.assertFalse(view.radioButton_4.isChecked())
        self.assertEqual(self.fakeQtOwner.updateProxyNameCount, 0)
        self.assertEqual(self.fakeQtOwner.showMsgList, [])
        self.assertEqual(Setting.ProxyImgSelectIndex.value, 4)
        self.assertEqual(Setting.ProxyImgSelectIndex.setV, 4)
        self.assertEqual(Setting.ProxySelectIndex.value, 2)

    def test_sync_auto_route_radio_direct_and_unknown_index(self):
        view = self._make_view(selectApi=1, selectImg=1)
        proxy = view.proxyWidget
        self.fakeQtOwner.reset()
        MarkRouteFailure("api", 2)
        MarkRouteFailure("image", 3)
        proxy.SyncAutoRouteRadio("api", 3)
        self.assertTrue(view.radioButton_3.isChecked())
        self.assertFalse(view.radioButton_1.isChecked())
        self.assertFalse(view.radioButton_2.isChecked())
        self.assertTrue(view.radio_img_1.isChecked())
        self.assertEqual(self.fakeQtOwner.showMsgList, [])
        self.assertEqual(self.fakeQtOwner.updateProxyNameCount, 0)
        self.assertEqual(Setting.ProxySelectIndex.value, 1)
        self.assertEqual([i for i, _u in GetUsableRouteCandidates("api", [(1, "u1"), (2, "u2")])], [1])
        proxy.SyncAutoRouteRadio("image", 4)
        self.assertTrue(view.radio_img_4.isChecked())
        self.assertFalse(view.radio_img_1.isChecked())
        self.assertTrue(view.radioButton_3.isChecked())
        self.assertEqual([i for i, _u in GetUsableRouteCandidates("image", [(1, "i1"), (3, "i3")])], [1])
        # 不存在的 index 静默忽略，已有选中保持
        proxy.SyncAutoRouteRadio("api", 99)
        proxy.SyncAutoRouteRadio("image", 0)
        self.assertTrue(view.radioButton_3.isChecked())
        self.assertTrue(view.radio_img_4.isChecked())


class ManualRouteHealthResetTests(_UiTestBase):
    API_CANDIDATES = [(1, "api1"), (2, "api2")]
    IMG_CANDIDATES = [(1, "img1"), (2, "img2")]

    def _usable_indices(self, kind, candidates):
        return [i for i, _u in GetUsableRouteCandidates(kind, candidates)]

    def _mark_both(self):
        MarkRouteFailure("api", 2)
        MarkRouteFailure("image", 2)
        self.assertEqual(self._usable_indices("api", self.API_CANDIDATES), [1])
        self.assertEqual(self._usable_indices("image", self.IMG_CANDIDATES), [1])

    def test_manual_api_radio_click_clears_only_api_health(self):
        view = self._make_view(selectApi=1, selectImg=1)
        self._init_proxy_handlers(view)
        self._mark_both()
        view.radioButton_2.click()
        QCoreApplication.processEvents()
        self.assertTrue(view.radioButton_2.isChecked())
        self.assertEqual(self._usable_indices("api", self.API_CANDIDATES), [1, 2])
        self.assertEqual(self._usable_indices("image", self.IMG_CANDIDATES), [1])

    def test_manual_image_radio_click_clears_only_image_health(self):
        view = self._make_view(selectApi=1, selectImg=1)
        self._init_proxy_handlers(view)
        self._mark_both()
        view.radio_img_2.click()
        QCoreApplication.processEvents()
        self.assertTrue(view.radio_img_2.isChecked())
        self.assertEqual(self._usable_indices("image", self.IMG_CANDIDATES), [1, 2])
        self.assertEqual(self._usable_indices("api", self.API_CANDIDATES), [1])

    def test_new_global_toggle_click_clears_both_health(self):
        view = self._make_view(selectApi=1, selectImg=1)
        self._init_proxy_handlers(view)
        box = view.globalRouteFallbackBox
        for expectedChecked in (False, True):
            self._mark_both()
            box.click()
            QCoreApplication.processEvents()
            self.assertEqual(box.isChecked(), expectedChecked)
            self.assertEqual(self._usable_indices("api", self.API_CANDIDATES), [1, 2])
            self.assertEqual(self._usable_indices("image", self.IMG_CANDIDATES), [1, 2])

    def test_old_r12_toggles_do_not_clear_health(self):
        view = self._make_view(selectApi=1, selectImg=1)
        self._init_proxy_handlers(view)
        self._mark_both()
        view.loginAutoFallbackBox.click()
        view.loginRouteProbeBox.click()
        QCoreApplication.processEvents()
        self.assertFalse(view.loginAutoFallbackBox.isChecked())
        self.assertFalse(view.loginRouteProbeBox.isChecked())
        self.assertEqual(self._usable_indices("api", self.API_CANDIDATES), [1])
        self.assertEqual(self._usable_indices("image", self.IMG_CANDIDATES), [1])

    def test_load_setting_echo_does_not_clear_health(self):
        view = self._make_view(selectApi=1, selectImg=1)
        self._mark_both()
        Setting.GlobalRouteAutoFallback.SetValue(0)
        view.proxyWidget.LoadSetting()
        self.assertFalse(view.globalRouteFallbackBox.isChecked())
        self.assertEqual(self._usable_indices("api", self.API_CANDIDATES), [1])
        self.assertEqual(self._usable_indices("image", self.IMG_CANDIDATES), [1])


if __name__ == "__main__":
    unittest.main()
