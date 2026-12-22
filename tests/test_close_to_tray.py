# -*- coding: utf-8 -*-
"""R6 测试：点主窗口关闭按钮（X / Alt+F4）时弹窗询问是否最小化到系统托盘。

覆盖：
- Setting.CloseAskOnClose 默认 1、ShowCloseType 默认 1（最小化到系统托盘）及持久化；
- ShowCloseDialog 文案（“系统托盘”，无“任务栏”）、默认选中最小化、取消 / Esc / 关闭弹窗不改设置；
- MainView 默认询问与防重复弹窗；取消 / Esc / 关闭选择框不退出、不隐藏主窗口；
- 选最小化：主窗口 hide、托盘保留、setQuitOnLastWindowClosed(False)、不退出、不调用 Close（MCP/任务继续）；
  托盘菜单“显示主界面”、单击、双击恢复主窗口并置前，再次点 X 还能询问；
- 选退出：走正常退出路径（setQuitOnLastWindowClosed(True)、隐藏托盘、关闭主窗口、app.quit()，
  app.exec() 返回后 start.py 调 main.Close() 清理），托盘菜单“退出”绕过询问；
- 勾选“不再询问”：记住所选动作（最小化/退出）并持久化，下次直接执行；设置页可重新开启；
- CloseAskOnClose=0 时按 ShowCloseType 0/1 直接退出 / 最小化；
- 阅读器子页特例：先关闭阅读器、不弹询问；托盘“退出”仍直接退出；
- 设置页新控件“关闭窗口时先询问”的父级布局、绑定、回填、保存与持久化。

只使用标准库 unittest + 仓库已有 PySide6；临时配置目录，不联网、不读写真实 config.ini。
运行（仓库根目录）：
    $env:QT_QPA_PLATFORM='offscreen'; .\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests
"""
import inspect
import logging
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import contextmanager
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from PySide6.QtCore import QCoreApplication, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QFrame, QPushButton, QRadioButton, QSystemTrayIcon, QWidget,
)

APP = QApplication.instance() or QApplication([])
logging.getLogger().addHandler(logging.NullHandler())

try:
    import images_rc  # noqa: F401  (托盘/主窗口图标资源；源码运行前由 build_qrc.py 生成)
except Exception:
    images_rc = None

from component.dialog.show_close_dialog import ShowCloseDialog
from config.setting import Setting, SettingValue
from qt_owner import QtOwner
from tools.str import Str
from view.main.main_view import MainView
from view.setting.setting_view import SettingView

Str.Reload()

CLOSE_ASK_KEY = "GeneraSetting/CloseAskOnClose"
SHOW_CLOSE_TYPE_KEY = "GeneraSetting/ShowCloseType"
NOT_SHOW_TIP_KEY = "GeneraSetting/IsNotShowCloseTip"


def snapshot_settings():
    """记录所有 Setting 的当前值，用例结束后恢复，避免污染其它测试模块。"""
    result = {}
    for name in dir(Setting):
        item = getattr(Setting, name)
        if isinstance(item, SettingValue):
            result[name] = (item._value, item.setV, item.autoValue)
    return result


def restore_settings(snapshot):
    for name, (value, setV, autoValue) in snapshot.items():
        item = getattr(Setting, name)
        item._value = value
        item.setV = setV
        item.autoValue = autoValue


class TempConfigCase(unittest.TestCase):
    """把 Setting.GetConfigPath 指到临时目录，绝不读写真实 config.ini。"""

    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-r6-close-")
        self._cfgPatcher = mock.patch.object(Setting, "GetConfigPath", return_value=self.tmpDir)
        self._cfgPatcher.start()
        # 隔离状态/数据/缓存目录，避免 MainView 构造时读写仓库下的 data/、缓存目录
        self._extraPatchers = []
        for methodName, sub in (("GetStatePath", "state"), ("GetDataPath", "data"), ("GetCachePath", "cache")):
            dirPath = os.path.join(self.tmpDir, sub)
            os.makedirs(dirPath, exist_ok=True)
            patcher = mock.patch.object(Setting, methodName, return_value=dirPath)
            patcher.start()
            self._extraPatchers.append(patcher)
        Setting.InitLoadSetting()
        Str.Reload()
        self.settingsSnapshot = snapshot_settings()

    def tearDown(self):
        self._cfgPatcher.stop()
        for patcher in reversed(self._extraPatchers):
            patcher.stop()
        self._extraPatchers = []
        restore_settings(self.settingsSnapshot)
        Str.Reload()
        shutil.rmtree(self.tmpDir, ignore_errors=True)
        QCoreApplication.processEvents()

    def config_ini_path(self):
        return os.path.join(self.tmpDir, "config.ini")

    def write_config(self, pairs):
        s = QSettings(self.config_ini_path(), QSettings.Format.IniFormat)
        for key, value in pairs.items():
            s.setValue(key, value)
        s.sync()
        del s

    def read_config(self, key, default=None):
        s = QSettings(self.config_ini_path(), QSettings.Format.IniFormat)
        value = s.value(key, default)
        del s
        return value


class RecordingApp:
    """包装真实 QApplication：记录 setQuitOnLastWindowClosed / quit，测试中不真的退出进程。"""

    def __init__(self, real):
        self.real = real
        self.calls = []
        self.quitCalls = 0
        self._qolwc = bool(real.quitOnLastWindowClosed())

    def setQuitOnLastWindowClosed(self, value):
        value = bool(value)
        self.calls.append(("setQuitOnLastWindowClosed", value))
        self._qolwc = value
        self.real.setQuitOnLastWindowClosed(value)

    def quit(self):
        self.calls.append(("quit",))
        self.quitCalls += 1
        # 不调用 real.quit()：测试进程共享一个 QApplication，避免影响后续用例。

    def quitOnLastWindowClosed(self):
        return self._qolwc

    def __getattr__(self, name):
        return getattr(self.real, name)


# =========================================================================
# 1. Setting：默认值 / 持久化 / 旧配置兼容
# =========================================================================

class CloseAskSettingTest(TempConfigCase):
    def test_defaults_and_missing_keys(self):
        self.assertEqual(Setting.CloseAskOnClose.defaultV, 1)
        self.assertEqual(Setting.CloseAskOnClose.value, 1)
        self.assertEqual(Setting.CloseAskOnClose.setV, 1)
        self.assertFalse(Setting.CloseAskOnClose.isNeedReset)
        # 首次弹窗默认预选“最小化到系统托盘”：ShowCloseType 默认改为 1
        self.assertEqual(Setting.ShowCloseType.defaultV, 1)
        self.assertEqual(Setting.ShowCloseType.value, 1)
        self.assertFalse(Setting.ShowCloseType.isNeedReset)
        # 旧键保持默认 0，加载/保存均为即时生效
        self.assertEqual(Setting.IsNotShowCloseTip.defaultV, 0)
        self.assertEqual(Setting.IsNotShowCloseTip.value, 0)
        self.assertFalse(Setting.IsNotShowCloseTip.isNeedReset)

    def test_missing_new_key_defaults_to_ask_and_old_show_close_type_kept(self):
        # 旧配置只有 ShowCloseType=0 和旧“不再询问”标记，没有 CloseAskOnClose：
        # 新键取默认 1（询问），旧动作值 0 保留用于弹窗默认选中“退出”。
        self.write_config({SHOW_CLOSE_TYPE_KEY: 0, NOT_SHOW_TIP_KEY: 1})
        Setting.InitLoadSetting()
        self.assertEqual(Setting.CloseAskOnClose.value, 1)
        self.assertEqual(Setting.ShowCloseType.value, 0)
        self.assertEqual(Setting.IsNotShowCloseTip.value, 1)
        # 旧配置只有 ShowCloseType=1 时同样保持
        self.write_config({SHOW_CLOSE_TYPE_KEY: 1})
        Setting.InitLoadSetting()
        self.assertEqual(Setting.CloseAskOnClose.value, 1)
        self.assertEqual(Setting.ShowCloseType.value, 1)

    def test_persist_reload_and_legacy_aliases(self):
        Setting.CloseAskOnClose.SetValue(0)
        Setting.ShowCloseType.SetValue(0)
        Setting.IsNotShowCloseTip.SetValue(1)
        self.assertEqual(int(self.read_config(CLOSE_ASK_KEY)), 0)
        self.assertEqual(int(self.read_config(SHOW_CLOSE_TYPE_KEY)), 0)
        self.assertEqual(int(self.read_config(NOT_SHOW_TIP_KEY)), 1)
        Setting.InitLoadSetting()
        self.assertEqual(Setting.CloseAskOnClose.value, 0)
        self.assertEqual(Setting.ShowCloseType.value, 0)
        self.assertEqual(Setting.IsNotShowCloseTip.value, 1)

        Setting.CloseAskOnClose.SetValue(1)
        Setting.ShowCloseType.SetValue(1)
        Setting.IsNotShowCloseTip.SetValue(0)
        self.assertEqual(int(self.read_config(CLOSE_ASK_KEY)), 1)
        self.assertEqual(int(self.read_config(SHOW_CLOSE_TYPE_KEY)), 1)
        self.assertEqual(int(self.read_config(NOT_SHOW_TIP_KEY)), 0)
        Setting.InitLoadSetting()
        self.assertEqual(Setting.CloseAskOnClose.value, 1)
        self.assertEqual(Setting.ShowCloseType.value, 1)
        self.assertEqual(Setting.IsNotShowCloseTip.value, 0)

        # 字符串布尔值兼容
        self.write_config({CLOSE_ASK_KEY: "false", SHOW_CLOSE_TYPE_KEY: "true"})
        Setting.InitLoadSetting()
        self.assertEqual(Setting.CloseAskOnClose.value, 0)
        self.assertEqual(Setting.ShowCloseType.value, 1)


# =========================================================================
# 2. ShowCloseDialog 控件本身（独立于 MainView）
# =========================================================================

class FakeOwnerWidget(QWidget):
    """独立测试对话框时的父窗口替身：只记录被调用的动作。"""

    def __init__(self):
        super().__init__()
        self.resize(400, 300)
        self.minimizeCalls = 0
        self.closeCalls = 0

    def MinimizeToTray(self):
        self.minimizeCalls += 1

    def close(self):
        self.closeCalls += 1
        return True


class ShowCloseDialogTest(TempConfigCase):
    def setUp(self):
        super().setUp()
        self.dialogs = []
        QtOwner().closeType = 1

    def tearDown(self):
        QtOwner().closeType = 1
        for dlg in self.dialogs:
            try:
                dlg.close()
                dlg.deleteLater()
            except Exception:
                pass
        self.dialogs = []
        QCoreApplication.processEvents()
        super().tearDown()

    def make_dialog(self, owner=None):
        parent = owner if owner is not None else QWidget()
        parent.resize(400, 300)
        dlg = ShowCloseDialog(parent)
        dlg.LoadSetting()
        self.dialogs.append(dlg)
        return dlg, parent

    def visible_dialogs(self):
        return [d for d in self.dialogs if d.isVisible()]

    def test_texts_use_system_tray_and_widget_types(self):
        dlg, _ = self.make_dialog()
        self.assertIsInstance(dlg.radioButton1, QRadioButton)
        self.assertIsInstance(dlg.radioButton2, QRadioButton)
        self.assertIsInstance(dlg.checkBox, QCheckBox)
        self.assertIsInstance(dlg.button, QPushButton)
        self.assertIsInstance(dlg.cancelButton, QPushButton)
        self.assertEqual(dlg.radioButton1.text(), "退出")
        self.assertEqual(dlg.radioButton2.text(), "最小化到系统托盘")
        self.assertEqual(dlg.checkBox.text(), "不再询问（可在设置中重新开启）")
        self.assertEqual(dlg.button.text(), "确定")
        self.assertEqual(dlg.cancelButton.text(), "取消")
        self.assertEqual(dlg.windowTitle(), "关闭确认")
        # 全部可见文案不得再出现“任务栏”
        for widget in (dlg.radioButton1, dlg.radioButton2, dlg.checkBox, dlg.button, dlg.cancelButton):
            self.assertNotIn("任务栏", widget.text())
            self.assertNotIn("任务栏", widget.toolTip())
        # 按钮组 ID 保持：0=退出，1=最小化到系统托盘
        self.assertEqual(dlg.buttonGroup.id(dlg.radioButton1), 0)
        self.assertEqual(dlg.buttonGroup.id(dlg.radioButton2), 1)

    def test_load_setting_preselects_minimize_and_shows_not_ask_state(self):
        # 默认：选中最小化到系统托盘，不勾“不再询问”
        dlg, _ = self.make_dialog()
        self.assertFalse(dlg.radioButton1.isChecked())
        self.assertTrue(dlg.radioButton2.isChecked())
        self.assertFalse(dlg.checkBox.isChecked())

        # ShowCloseType=0（关闭后退出）→ 预选退出
        Setting.ShowCloseType.SetValue(0)
        dlg.LoadSetting()
        self.assertTrue(dlg.radioButton1.isChecked())
        self.assertFalse(dlg.radioButton2.isChecked())
        self.assertFalse(dlg.checkBox.isChecked())

        # ShowCloseType 非 1 的异常值按退出处理，不崩
        Setting.ShowCloseType.SetValue(9)
        dlg.LoadSetting()
        self.assertTrue(dlg.radioButton1.isChecked())

        # 询问已关闭（CloseAskOnClose=0）时，“不再询问”回显为勾选
        Setting.CloseAskOnClose.SetValue(0)
        dlg.LoadSetting()
        self.assertTrue(dlg.checkBox.isChecked())
        # 重新开启询问后回显为未勾选
        Setting.CloseAskOnClose.SetValue(1)
        dlg.LoadSetting()
        self.assertFalse(dlg.checkBox.isChecked())

    def test_click_minimize_saves_action_and_calls_owner(self):
        owner = FakeOwnerWidget()
        Setting.ShowCloseType.SetValue(0)  # 先置为退出，验证会改为最小化并持久化
        dlg, _ = self.make_dialog(owner)
        dlg.radioButton2.click()
        self.assertTrue(dlg.radioButton2.isChecked())
        dlg.button.click()
        QCoreApplication.processEvents()
        self.assertEqual(owner.minimizeCalls, 1)
        self.assertEqual(owner.closeCalls, 0)
        self.assertFalse(dlg.isVisible())
        self.assertEqual(Setting.ShowCloseType.value, 1)
        self.assertEqual(Setting.CloseAskOnClose.value, 1)
        self.assertEqual(Setting.IsNotShowCloseTip.value, 0)
        self.assertEqual(int(self.read_config(SHOW_CLOSE_TYPE_KEY)), 1)
        self.assertEqual(int(self.read_config(CLOSE_ASK_KEY, 1)), 1)
        self.assertEqual(int(self.read_config(NOT_SHOW_TIP_KEY, 0)), 0)

    def test_click_dont_ask_minimize_remembers_action_and_disables_asking(self):
        owner = FakeOwnerWidget()
        dlg, _ = self.make_dialog(owner)
        # 点击勾选框本身不应立刻写设置（取消时不生效）
        dlg.checkBox.click()
        self.assertTrue(dlg.checkBox.isChecked())
        self.assertEqual(Setting.CloseAskOnClose.value, 1)
        self.assertEqual(Setting.IsNotShowCloseTip.value, 0)
        self.assertEqual(Setting.ShowCloseType.value, 1)
        dlg.button.click()
        QCoreApplication.processEvents()
        self.assertEqual(owner.minimizeCalls, 1)
        self.assertEqual(owner.closeCalls, 0)
        self.assertEqual(Setting.CloseAskOnClose.value, 0)
        self.assertEqual(Setting.ShowCloseType.value, 1)
        self.assertEqual(Setting.IsNotShowCloseTip.value, 1)
        self.assertEqual(int(self.read_config(CLOSE_ASK_KEY)), 0)
        self.assertEqual(int(self.read_config(SHOW_CLOSE_TYPE_KEY, 1)), 1)
        self.assertEqual(int(self.read_config(NOT_SHOW_TIP_KEY)), 1)
        # 模拟重启后仍保持
        Setting.InitLoadSetting()
        self.assertEqual(Setting.CloseAskOnClose.value, 0)
        self.assertEqual(Setting.ShowCloseType.value, 1)
        self.assertEqual(Setting.IsNotShowCloseTip.value, 1)

    def test_click_exit_and_dont_ask_persists_exit_action(self):
        owner = FakeOwnerWidget()
        Setting.CloseAskOnClose.SetValue(0)  # 模拟从“不再询问”状态再打开弹窗
        Setting.IsNotShowCloseTip.SetValue(1)
        try:
            dlg, _ = self.make_dialog(owner)
            self.assertTrue(dlg.checkBox.isChecked())  # 回显不再询问
            self.assertTrue(dlg.radioButton2.isChecked())  # 默认最小化
            dlg.radioButton1.click()
            # 取消勾选“不再询问”：应恢复询问
            dlg.checkBox.click()
            dlg.button.click()
            QCoreApplication.processEvents()
            self.assertEqual(owner.closeCalls, 1)
            self.assertEqual(owner.minimizeCalls, 0)
            self.assertEqual(QtOwner().closeType, 2)
            self.assertEqual(Setting.ShowCloseType.value, 0)
            self.assertEqual(Setting.CloseAskOnClose.value, 1)
            self.assertEqual(Setting.IsNotShowCloseTip.value, 0)
            self.assertEqual(int(self.read_config(SHOW_CLOSE_TYPE_KEY)), 0)
            self.assertEqual(int(self.read_config(CLOSE_ASK_KEY)), 1)
            self.assertEqual(int(self.read_config(NOT_SHOW_TIP_KEY)), 0)
        finally:
            QtOwner().closeType = 1

    def test_click_exit_with_dont_ask_persists_all_three_keys(self):
        owner = FakeOwnerWidget()
        dlg, _ = self.make_dialog(owner)
        dlg.radioButton1.click()
        dlg.checkBox.click()
        dlg.button.click()
        QCoreApplication.processEvents()
        self.assertEqual(owner.closeCalls, 1)
        self.assertEqual(owner.minimizeCalls, 0)
        self.assertEqual(QtOwner().closeType, 2)
        self.assertEqual(Setting.CloseAskOnClose.value, 0)
        self.assertEqual(Setting.ShowCloseType.value, 0)
        self.assertEqual(Setting.IsNotShowCloseTip.value, 1)
        self.assertEqual(int(self.read_config(CLOSE_ASK_KEY)), 0)
        self.assertEqual(int(self.read_config(SHOW_CLOSE_TYPE_KEY)), 0)
        self.assertEqual(int(self.read_config(NOT_SHOW_TIP_KEY)), 1)
        Setting.InitLoadSetting()
        self.assertEqual(Setting.CloseAskOnClose.value, 0)
        self.assertEqual(Setting.ShowCloseType.value, 0)
        self.assertEqual(Setting.IsNotShowCloseTip.value, 1)

    def test_cancel_button_escape_and_close_do_not_save_or_touch_owner(self):
        owner = FakeOwnerWidget()
        dlg, _ = self.make_dialog(owner)

        def dirty():
            dlg.radioButton1.click()
            dlg.checkBox.click()
            self.assertTrue(dlg.radioButton1.isChecked())
            self.assertTrue(dlg.checkBox.isChecked())

        # 1) 取消按钮
        dirty()
        dlg.cancelButton.click()
        QCoreApplication.processEvents()
        self.assertFalse(dlg.isVisible())
        self.assertEqual(owner.minimizeCalls, 0)
        self.assertEqual(owner.closeCalls, 0)
        self.assertEqual(QtOwner().closeType, 1)
        self.assertEqual((Setting.CloseAskOnClose.value, Setting.ShowCloseType.value, Setting.IsNotShowCloseTip.value), (1, 1, 0))
        self.assertIsNone(self.read_config(CLOSE_ASK_KEY))
        self.assertIsNone(self.read_config(SHOW_CLOSE_TYPE_KEY))
        self.assertIsNone(self.read_config(NOT_SHOW_TIP_KEY))

        # 2) Esc：重新显示后应回显未改动的设置
        dlg.LoadSetting()
        dlg.show()
        QCoreApplication.processEvents()
        self.assertTrue(dlg.radioButton2.isChecked())
        self.assertFalse(dlg.checkBox.isChecked())
        dirty()
        QTest.keyClick(dlg, Qt.Key_Escape)
        QCoreApplication.processEvents()
        self.assertFalse(dlg.isVisible())
        self.assertEqual((owner.minimizeCalls, owner.closeCalls), (0, 0))
        self.assertEqual((Setting.CloseAskOnClose.value, Setting.ShowCloseType.value, Setting.IsNotShowCloseTip.value), (1, 1, 0))

        # 3) 直接关闭选择框（窗口 X / Alt+F4 → close()）
        dlg.LoadSetting()
        dlg.show()
        QCoreApplication.processEvents()
        dirty()
        dlg.close()
        QCoreApplication.processEvents()
        self.assertFalse(dlg.isVisible())
        self.assertEqual((owner.minimizeCalls, owner.closeCalls), (0, 0))
        self.assertEqual((Setting.CloseAskOnClose.value, Setting.ShowCloseType.value, Setting.IsNotShowCloseTip.value), (1, 1, 0))
        self.assertEqual(QtOwner().closeType, 1)


# =========================================================================
# 3. MainView 集成：关闭询问 / 最小化托盘 / 退出 / 托盘恢复 / 阅读器特例
# =========================================================================

class MainViewCase(TempConfigCase):
    """真实 MainView（offscreen），记录 app 调用，每个用例独立实例。"""

    def setUp(self):
        super().setUp()
        self._prevOwner = getattr(QtOwner(), "_owner", None)
        self.views = []
        self.appProxy = None
        QtOwner().SetApp(APP)
        QtOwner().closeType = 1
        QtOwner().InitIcons()
        # 固定中文界面，避免宿主系统语言影响文案断言
        Setting.Language.SetValue(1)
        self.mv = self.make_main_view()
        self.appProxy = RecordingApp(APP)
        QtOwner().SetApp(self.appProxy)
        self.mv.show()
        QCoreApplication.processEvents()

    def make_main_view(self):
        view = MainView()
        self.views.append(view)
        return view

    def tearDown(self):
        mv = getattr(self, "mv", None)
        try:
            if mv is not None:
                try:
                    mv._CloseActiveCloseDialog()
                except Exception:
                    pass
                try:
                    mv.myTrayIcon.hide()
                except Exception:
                    pass
                try:
                    mv.hide()
                except Exception:
                    pass
            QtOwner().SetApp(APP)
            QtOwner().closeType = 1
            QtOwner().language = 0
            for view in reversed(getattr(self, "views", [])):
                try:
                    view.myTrayIcon.hide()
                    view.deleteLater()
                except Exception:
                    pass
            self.views = []
            QCoreApplication.processEvents()
            APP.setQuitOnLastWindowClosed(True)
            APP.setStyleSheet("")
            try:
                QtOwner()._owner = self._prevOwner
            except Exception:
                pass
        finally:
            super().tearDown()

    # ---- 辅助 ----
    def open_dialog(self):
        self.mv.close()
        QCoreApplication.processEvents()
        dlg = self.mv._closeDialog
        self.assertIsNotNone(dlg)
        self.assertTrue(dlg.isVisible())
        return dlg

    def visible_dialogs(self):
        return [d for d in self.mv.findChildren(ShowCloseDialog) if d.isVisible()]

    def tray_action(self, text):
        for action in self.mv.myTrayIcon.menu.actions():
            if action.text() == text:
                return action
        self.fail("托盘菜单缺少动作：{}".format(text))

    def restore_from_tray(self):
        self.tray_action(Str.GetStr(Str.MainUi)).trigger()
        QCoreApplication.processEvents()

    @contextmanager
    def _spy_restore(self):
        with mock.patch.object(self.mv, "raise_", wraps=self.mv.raise_) as raiseSpy, \
                mock.patch.object(self.mv, "activateWindow", wraps=self.mv.activateWindow) as actSpy:
            yield raiseSpy, actSpy

    @contextmanager
    def _silent_setting_msgs(self):
        with mock.patch.object(QtOwner, "ShowMsgOne", return_value=None) as msg, \
                mock.patch.object(QtOwner, "ShowErrOne", return_value=None) as err:
            yield msg, err

    # ---- 用例 ----
    def test_default_close_asks_preselects_minimize_and_does_not_duplicate(self):
        mv = self.mv
        self.assertTrue(mv.isVisible())
        self.assertTrue(mv.myTrayIcon.isVisible())
        self.assertEqual((Setting.CloseAskOnClose.value, Setting.ShowCloseType.value, Setting.IsNotShowCloseTip.value), (1, 1, 0))

        mv.close()
        QCoreApplication.processEvents()
        dlg = mv._closeDialog
        self.assertIsNotNone(dlg)
        self.assertIsInstance(dlg, ShowCloseDialog)
        self.assertTrue(dlg.isVisible())
        # 主窗口仍显示；未退出、未改设置、未调用托盘/退出相关 app API
        self.assertTrue(mv.isVisible())
        self.assertFalse(mv.isHidden())
        self.assertTrue(mv.myTrayIcon.isVisible())
        self.assertEqual(self.appProxy.calls, [])
        self.assertEqual(Setting.CloseAskOnClose.value, 1)
        self.assertEqual(Setting.ShowCloseType.value, 1)
        self.assertEqual(Setting.IsNotShowCloseTip.value, 0)
        # 默认选中“最小化到系统托盘”，不勾“不再询问”
        self.assertFalse(dlg.radioButton1.isChecked())
        self.assertTrue(dlg.radioButton2.isChecked())
        self.assertFalse(dlg.checkBox.isChecked())
        self.assertEqual(dlg.radioButton2.text(), "最小化到系统托盘")
        self.assertEqual(dlg.checkBox.text(), "不再询问（可在设置中重新开启）")
        # 文案不使用“任务栏”
        for widget in (dlg.radioButton1, dlg.radioButton2, dlg.checkBox, dlg.button, dlg.cancelButton):
            self.assertNotIn("任务栏", widget.text())

        # 弹窗打开期间再次触发关闭（再点 X / Alt+F4）：不重复弹窗
        mv.close()
        QCoreApplication.processEvents()
        self.assertIs(mv._closeDialog, dlg)
        self.assertEqual(len(self.visible_dialogs()), 1)
        self.assertEqual(len(mv.findChildren(ShowCloseDialog)), 1)
        self.assertTrue(mv.isVisible())
        self.assertEqual(self.appProxy.calls, [])
        # 清理：取消关闭
        dlg.cancelButton.click()
        QCoreApplication.processEvents()
        self.assertFalse(dlg.isVisible())
        self.assertTrue(mv.isVisible())

    def test_cancel_buttons_escape_and_close_keep_main_window_and_settings(self):
        mv = self.mv
        unchanged = (1, 1, 0)

        # 1) 取消按钮：先改选“退出”并勾“不再询问”，取消后全部不生效
        dlg = self.open_dialog()
        dlg.radioButton1.click()
        dlg.checkBox.click()
        self.assertTrue(dlg.checkBox.isChecked())
        dlg.cancelButton.click()
        QCoreApplication.processEvents()
        self.assertFalse(dlg.isVisible())
        self.assertTrue(mv.isVisible())
        self.assertFalse(mv.isHidden())
        self.assertEqual(self.appProxy.calls, [])
        self.assertTrue(mv.myTrayIcon.isVisible())
        self.assertEqual((Setting.CloseAskOnClose.value, Setting.ShowCloseType.value, Setting.IsNotShowCloseTip.value), unchanged)

        # 重新点 X：回显未被取消操作污染（仍是默认最小化、未勾不再询问）
        dlg = self.open_dialog()
        self.assertIs(mv._closeDialog, dlg)
        self.assertTrue(dlg.radioButton2.isChecked())
        self.assertFalse(dlg.radioButton1.isChecked())
        self.assertFalse(dlg.checkBox.isChecked())

        # 2) Esc = 取消
        dlg.radioButton1.click()
        dlg.checkBox.click()
        QTest.keyClick(dlg, Qt.Key_Escape)
        QCoreApplication.processEvents()
        self.assertFalse(dlg.isVisible())
        self.assertTrue(mv.isVisible())
        self.assertEqual(self.appProxy.calls, [])
        self.assertEqual((Setting.CloseAskOnClose.value, Setting.ShowCloseType.value, Setting.IsNotShowCloseTip.value), unchanged)

        # 3) 直接关闭选择框（窗口 X / Alt+F4 → close()）= 取消
        dlg = self.open_dialog()
        dlg.radioButton1.click()
        dlg.checkBox.click()
        dlg.close()
        QCoreApplication.processEvents()
        self.assertFalse(dlg.isVisible())
        self.assertTrue(mv.isVisible())
        self.assertFalse(mv.isHidden())
        self.assertEqual(self.appProxy.calls, [])
        self.assertEqual((Setting.CloseAskOnClose.value, Setting.ShowCloseType.value, Setting.IsNotShowCloseTip.value), unchanged)
        self.assertEqual(mv.findChildren(ShowCloseDialog), [dlg])

        # 取消后再次点 X 仍能正常询问（复用的同一实例）
        dlg = self.open_dialog()
        self.assertTrue(dlg.radioButton2.isChecked())
        dlg.cancelButton.click()
        QCoreApplication.processEvents()

    def test_minimize_to_tray_keeps_app_and_tasks_and_tray_restores_window(self):
        mv = self.mv
        mv.mcpHost = mock.MagicMock()
        with mock.patch.object(mv, "Close", wraps=mv.Close) as closeSpy:
            dlg = self.open_dialog()
            dlg.button.click()  # 默认：最小化到系统托盘
            QCoreApplication.processEvents()

            # 窗口隐藏、托盘保留、不退出、不执行 Close 清理（MCP/下载/任务继续）
            self.assertFalse(mv.isVisible())
            self.assertTrue(mv.isHidden())
            self.assertTrue(mv.myTrayIcon.isVisible())
            self.assertFalse(dlg.isVisible())
            self.assertEqual(self.appProxy.quitCalls, 0)
            self.assertEqual(self.appProxy.quitOnLastWindowClosed(), False)
            self.assertEqual(APP.quitOnLastWindowClosed(), False)
            self.assertIn(("setQuitOnLastWindowClosed", False), self.appProxy.calls)
            self.assertNotIn(("quit",), self.appProxy.calls)
            closeSpy.assert_not_called()
            mv.mcpHost.Stop.assert_not_called()
            # 选择“最小化”仍保持询问开启、默认选中最小化
            self.assertEqual((Setting.CloseAskOnClose.value, Setting.ShowCloseType.value, Setting.IsNotShowCloseTip.value), (1, 1, 0))

            # 托盘菜单“显示主界面”恢复并置前
            texts = [a.text() for a in mv.myTrayIcon.menu.actions()]
            self.assertEqual(texts, [Str.GetStr(Str.MainUi), Str.GetStr(Str.ShowMin), Str.GetStr(Str.Exit)])
            self.assertIn("显示主界面", texts)
            with self._spy_restore() as (raiseSpy, actSpy):
                self.restore_from_tray()
            self.assertTrue(mv.isVisible())
            self.assertFalse(mv.isHidden())
            self.assertEqual(raiseSpy.call_count, 1)
            self.assertEqual(actSpy.call_count, 1)

            # 恢复后再次点 X：仍正常询问（复用同一选择框，不重复创建/弹窗）
            mv.close()
            QCoreApplication.processEvents()
            self.assertTrue(dlg.isVisible())
            self.assertTrue(mv.isVisible())
            self.assertTrue(dlg.radioButton2.isChecked())
            self.assertEqual(len(mv.findChildren(ShowCloseDialog)), 1)
            self.assertEqual(self.appProxy.quitCalls, 0)
            dlg.button.click()
            QCoreApplication.processEvents()
            self.assertTrue(mv.isHidden())

            # 托盘单击（Trigger）恢复
            with self._spy_restore() as (raiseSpy, actSpy):
                mv.myTrayIcon.OnActive(QSystemTrayIcon.Trigger)
                QCoreApplication.processEvents()
            self.assertTrue(mv.isVisible())
            self.assertEqual(raiseSpy.call_count, 1)
            self.assertEqual(actSpy.call_count, 1)

            # 托盘双击（DoubleClick）恢复
            mv.close()
            QCoreApplication.processEvents()
            self.assertTrue(dlg.isVisible())
            dlg.button.click()
            QCoreApplication.processEvents()
            self.assertTrue(mv.isHidden())
            with self._spy_restore() as (raiseSpy, actSpy):
                mv.myTrayIcon.OnActive(QSystemTrayIcon.DoubleClick)
                QCoreApplication.processEvents()
            self.assertTrue(mv.isVisible())
            self.assertEqual(raiseSpy.call_count, 1)
            self.assertEqual(actSpy.call_count, 1)

            # 托盘菜单“最小化”也走同一隐藏到托盘逻辑；之后仍可从菜单恢复
            self.tray_action(Str.GetStr(Str.ShowMin)).trigger()
            QCoreApplication.processEvents()
            self.assertTrue(mv.isHidden())
            self.assertTrue(mv.myTrayIcon.isVisible())
            self.assertEqual(APP.quitOnLastWindowClosed(), False)
            self.restore_from_tray()
            self.assertTrue(mv.isVisible())

            # 全程未真正退出、未调用 Close
            self.assertEqual(self.appProxy.quitCalls, 0)
            self.assertEqual(APP.quitOnLastWindowClosed(), False)  # 仍处于“最小化到托盘不退出”状态
            closeSpy.assert_not_called()
            mv.mcpHost.Stop.assert_not_called()


    def test_tray_menu_minimize_while_dialog_open_closes_dialog_then_x_prompts_again(self):
        """回归：关闭确认框打开时点托盘菜单“最小化”，不能留下滞留弹窗。

        复现原缺陷：MinimizeToTray 只隐藏主窗口而未关闭活动弹窗，导致主窗口已隐藏、
        弹窗仍在屏上。修复后：主窗口隐藏、弹窗不可见、托盘可见、不退出、不写设置；
        托盘恢复后再次点 X 仍能正常弹窗（复用实例，回填已保存设置）。
        """
        mv = self.mv
        mv.mcpHost = mock.MagicMock()
        with mock.patch.object(mv, "Close", wraps=mv.Close) as closeSpy:
            dlg = self.open_dialog()
            self.assertTrue(dlg.isVisible())
            # 在弹窗中改选“退出”并勾“不再询问”（尚未点确定）：托盘最小化不应保存这些临时选择
            dlg.radioButton1.click()
            dlg.checkBox.click()
            self.assertTrue(dlg.radioButton1.isChecked())
            self.assertTrue(dlg.checkBox.isChecked())

            self.tray_action(Str.GetStr(Str.ShowMin)).trigger()
            QCoreApplication.processEvents()

            # 主窗口隐藏；关闭确认框随之关闭且不可见；托盘可见；不退出、不清理后台
            self.assertFalse(mv.isVisible())
            self.assertTrue(mv.isHidden())
            self.assertFalse(dlg.isVisible())
            self.assertEqual(self.visible_dialogs(), [])
            self.assertEqual(mv.findChildren(ShowCloseDialog), [dlg])
            self.assertTrue(mv.myTrayIcon.isVisible())
            self.assertEqual(self.appProxy.quitCalls, 0)
            self.assertEqual(self.appProxy.quitOnLastWindowClosed(), False)
            self.assertEqual(APP.quitOnLastWindowClosed(), False)
            closeSpy.assert_not_called()
            mv.mcpHost.Stop.assert_not_called()
            # 临时选择未保存，仍为默认询问开启/默认动作最小化
            self.assertEqual((Setting.CloseAskOnClose.value, Setting.ShowCloseType.value, Setting.IsNotShowCloseTip.value), (1, 1, 0))

            # 托盘恢复主窗口：弹窗不应自动重新出现
            self.restore_from_tray()
            self.assertTrue(mv.isVisible())
            self.assertFalse(dlg.isVisible())
            self.assertEqual(self.visible_dialogs(), [])
            self.assertEqual(self.appProxy.quitCalls, 0)

            # 再次点 X：正常弹窗（复用同一实例），回填已保存的默认设置
            mv.close()
            QCoreApplication.processEvents()
            self.assertIs(mv._closeDialog, dlg)
            self.assertTrue(dlg.isVisible())
            self.assertTrue(mv.isVisible())
            self.assertFalse(mv.isHidden())
            self.assertTrue(dlg.radioButton2.isChecked())
            self.assertFalse(dlg.radioButton1.isChecked())
            self.assertFalse(dlg.checkBox.isChecked())
            self.assertEqual(len(self.visible_dialogs()), 1)
            self.assertEqual(self.appProxy.quitCalls, 0)

            # 取消可正常关闭，主窗口保持显示
            dlg.cancelButton.click()
            QCoreApplication.processEvents()
            self.assertFalse(dlg.isVisible())
            self.assertTrue(mv.isVisible())

    def test_exit_choice_quits_hides_tray_and_uses_normal_cleanup_path(self):
        mv = self.mv
        mv.mcpHost = mock.MagicMock()
        with mock.patch.object(mv, "Close", wraps=mv.Close) as closeSpy:
            dlg = self.open_dialog()
            dlg.radioButton1.click()  # 退出
            self.assertTrue(dlg.radioButton1.isChecked())
            dlg.button.click()
            QCoreApplication.processEvents()

            # 正常退出：恢复 quitOnLastWindowClosed=True、隐藏托盘、关闭窗口、app.quit()
            self.assertEqual(self.appProxy.quitCalls, 1)
            self.assertEqual(self.appProxy.calls[-1], ("quit",))
            self.assertEqual(self.appProxy.quitOnLastWindowClosed(), True)
            self.assertEqual(APP.quitOnLastWindowClosed(), True)
            self.assertIn(("setQuitOnLastWindowClosed", True), self.appProxy.calls)
            self.assertFalse(mv.myTrayIcon.isVisible())
            self.assertFalse(mv.isVisible())
            self.assertFalse(dlg.isVisible())
            self.assertEqual(QtOwner().closeType, 2)
            # 动作持久化：下次弹窗默认“退出”，仍保持询问
            self.assertEqual((Setting.CloseAskOnClose.value, Setting.ShowCloseType.value, Setting.IsNotShowCloseTip.value), (1, 0, 0))
            self.assertEqual(int(self.read_config(SHOW_CLOSE_TYPE_KEY)), 0)
            self.assertEqual(int(self.read_config(CLOSE_ASK_KEY, 1)), 1)
            # 清理由 start.py 在 app.exec() 返回后调 main.Close() 完成，不在 closeEvent 里直接 Close
            closeSpy.assert_not_called()
            mv.mcpHost.Stop.assert_not_called()
            self.assertEqual(self.visible_dialogs(), [])

    def test_dont_ask_minimize_is_remembered_and_settings_can_reenable_ask(self):
        mv = self.mv
        v = mv.settingView
        dlg = self.open_dialog()
        # 勾选本身不写设置；确定后才生效
        dlg.checkBox.click()
        self.assertTrue(dlg.checkBox.isChecked())
        self.assertEqual((Setting.CloseAskOnClose.value, Setting.ShowCloseType.value, Setting.IsNotShowCloseTip.value), (1, 1, 0))
        dlg.button.click()
        QCoreApplication.processEvents()

        self.assertTrue(mv.isHidden())
        self.assertTrue(mv.myTrayIcon.isVisible())
        self.assertEqual(self.appProxy.quitCalls, 0)
        self.assertEqual(self.appProxy.quitOnLastWindowClosed(), False)
        self.assertEqual((Setting.CloseAskOnClose.value, Setting.ShowCloseType.value, Setting.IsNotShowCloseTip.value), (0, 1, 1))
        self.assertEqual(int(self.read_config(CLOSE_ASK_KEY)), 0)
        self.assertEqual(int(self.read_config(SHOW_CLOSE_TYPE_KEY, 1)), 1)
        self.assertEqual(int(self.read_config(NOT_SHOW_TIP_KEY)), 1)

        # 设置页“关闭窗口时先询问”同步为未勾选
        v.InitSetting()
        self.assertFalse(v.closeAskBox.isChecked())

        # 下次点 X：不再弹窗，直接最小化到托盘
        self.restore_from_tray()
        self.assertTrue(mv.isVisible())
        mv.close()
        QCoreApplication.processEvents()
        self.assertFalse(dlg.isVisible())
        self.assertEqual(self.visible_dialogs(), [])
        self.assertTrue(mv.isHidden())
        self.assertTrue(mv.myTrayIcon.isVisible())
        self.assertEqual(self.appProxy.quitCalls, 0)
        self.assertEqual(self.appProxy.quitOnLastWindowClosed(), False)

        # 设置页重新勾选“关闭窗口时先询问”：恢复询问并清旧键
        with self._silent_setting_msgs() as (msg, err):
            v.closeAskBox.click()
        self.assertTrue(v.closeAskBox.isChecked())
        self.assertEqual((Setting.CloseAskOnClose.value, Setting.ShowCloseType.value, Setting.IsNotShowCloseTip.value), (1, 1, 0))
        self.assertEqual(int(self.read_config(CLOSE_ASK_KEY)), 1)
        self.assertEqual(int(self.read_config(NOT_SHOW_TIP_KEY)), 0)
        self.assertEqual(err.call_count, 0)

        # 再次点 X：重新弹窗，默认仍选中最小化到托盘
        self.restore_from_tray()
        self.assertTrue(mv.isVisible())
        mv.close()
        QCoreApplication.processEvents()
        self.assertTrue(dlg.isVisible())
        self.assertTrue(mv.isVisible())
        self.assertTrue(dlg.radioButton2.isChecked())
        self.assertFalse(dlg.radioButton1.isChecked())
        self.assertFalse(dlg.checkBox.isChecked())
        self.assertEqual(self.appProxy.quitCalls, 0)

    def test_dont_ask_exit_is_remembered_and_settings_can_reenable_ask(self):
        mv = self.mv
        v = mv.settingView
        dlg = self.open_dialog()
        dlg.radioButton1.click()
        dlg.checkBox.click()
        dlg.button.click()
        QCoreApplication.processEvents()

        # 首次选退出：真正退出并记住“退出 + 不再询问”
        self.assertEqual(self.appProxy.quitCalls, 1)
        self.assertFalse(mv.myTrayIcon.isVisible())
        self.assertFalse(mv.isVisible())
        self.assertEqual((Setting.CloseAskOnClose.value, Setting.ShowCloseType.value, Setting.IsNotShowCloseTip.value), (0, 0, 1))
        self.assertEqual(int(self.read_config(CLOSE_ASK_KEY)), 0)
        self.assertEqual(int(self.read_config(SHOW_CLOSE_TYPE_KEY)), 0)
        self.assertEqual(int(self.read_config(NOT_SHOW_TIP_KEY)), 1)
        v.InitSetting()
        self.assertFalse(v.closeAskBox.isChecked())

        # 下次点 X（模拟窗口重新显示后正常点关闭）：不弹窗、直接退出
        QtOwner().closeType = 1
        mv.show()
        mv.myTrayIcon.show()
        QCoreApplication.processEvents()
        self.assertTrue(mv.isVisible())
        quitBefore = self.appProxy.quitCalls
        mv.close()
        QCoreApplication.processEvents()
        self.assertEqual(self.appProxy.quitCalls, quitBefore + 1)
        self.assertFalse(dlg.isVisible())
        self.assertEqual(self.visible_dialogs(), [])
        self.assertFalse(mv.isVisible())
        self.assertFalse(mv.myTrayIcon.isVisible())
        self.assertEqual(self.appProxy.quitOnLastWindowClosed(), True)
        self.assertEqual((Setting.CloseAskOnClose.value, Setting.ShowCloseType.value, Setting.IsNotShowCloseTip.value), (0, 0, 1))

        # 设置页重新勾选：恢复询问；旧选择退出仍保留（ShowCloseType=0）
        with self._silent_setting_msgs() as (msg, err):
            v.closeAskBox.click()
        self.assertTrue(v.closeAskBox.isChecked())
        self.assertEqual((Setting.CloseAskOnClose.value, Setting.ShowCloseType.value, Setting.IsNotShowCloseTip.value), (1, 0, 0))
        self.assertEqual(int(self.read_config(CLOSE_ASK_KEY)), 1)
        self.assertEqual(int(self.read_config(NOT_SHOW_TIP_KEY)), 0)
        self.assertEqual(int(self.read_config(SHOW_CLOSE_TYPE_KEY)), 0)
        self.assertEqual(err.call_count, 0)

        # 再次点 X：重新弹窗，且按上次记住的动作预选“退出”
        QtOwner().closeType = 1
        mv.show()
        mv.myTrayIcon.show()
        QCoreApplication.processEvents()
        self.assertTrue(mv.isVisible())
        mv.close()
        QCoreApplication.processEvents()
        self.assertTrue(dlg.isVisible())
        self.assertTrue(mv.isVisible())
        self.assertTrue(dlg.radioButton1.isChecked())
        self.assertFalse(dlg.radioButton2.isChecked())
        self.assertFalse(dlg.checkBox.isChecked())
        self.assertEqual(self.appProxy.quitCalls, quitBefore + 1)

    def test_close_ask_off_follows_show_close_type(self):
        mv = self.mv
        Setting.CloseAskOnClose.SetValue(0)

        # ShowCloseType=1：不询问，直接最小化到系统托盘
        Setting.ShowCloseType.SetValue(1)
        mv.myTrayIcon.show()
        mv.close()
        QCoreApplication.processEvents()
        self.assertIsNone(mv._closeDialog)
        self.assertEqual(mv.findChildren(ShowCloseDialog), [])
        self.assertTrue(mv.isHidden())
        self.assertTrue(mv.myTrayIcon.isVisible())
        self.assertEqual(self.appProxy.quitCalls, 0)
        self.assertEqual(self.appProxy.quitOnLastWindowClosed(), False)
        self.assertEqual(Setting.ShowCloseType.value, 1)
        self.assertEqual(Setting.CloseAskOnClose.value, 0)

        # 从托盘恢复后再次点 X（CloseAskOnClose 仍为 0）
        self.restore_from_tray()
        self.assertTrue(mv.isVisible())

        # ShowCloseType=0：不询问，直接退出
        Setting.ShowCloseType.SetValue(0)
        mv.close()
        QCoreApplication.processEvents()
        self.assertIsNone(mv._closeDialog)
        self.assertEqual(self.appProxy.quitCalls, 1)
        self.assertEqual(self.appProxy.quitOnLastWindowClosed(), True)
        self.assertFalse(mv.myTrayIcon.isVisible())
        self.assertFalse(mv.isVisible())
        self.assertEqual((Setting.CloseAskOnClose.value, Setting.ShowCloseType.value), (0, 0))

    def test_reader_page_close_only_closes_reader_without_dialog(self):
        mv = self.mv
        mv.readView.Close = mock.MagicMock()
        mv.totalStackWidget.setCurrentIndex(1)
        QCoreApplication.processEvents()

        mv.close()
        QCoreApplication.processEvents()
        # 只关闭阅读器，不弹询问、不退出、不隐藏主窗口
        mv.readView.Close.assert_called_once_with()
        self.assertIsNone(mv._closeDialog)
        self.assertEqual(mv.findChildren(ShowCloseDialog), [])
        self.assertTrue(mv.isVisible())
        self.assertFalse(mv.isHidden())
        self.assertEqual(self.appProxy.calls, [])
        self.assertEqual((Setting.CloseAskOnClose.value, Setting.ShowCloseType.value, Setting.IsNotShowCloseTip.value), (1, 1, 0))

        # 阅读器仍打开时，托盘菜单“退出”绕过询问与阅读器特例，直接退出
        mv.mcpHost = mock.MagicMock()
        with mock.patch.object(mv, "Close", wraps=mv.Close) as closeSpy:
            self.tray_action(Str.GetStr(Str.Exit)).trigger()
            QCoreApplication.processEvents()
            mv.readView.Close.assert_called_once_with()
            self.assertEqual(self.appProxy.quitCalls, 1)
            self.assertEqual(QtOwner().closeType, 3)
            self.assertFalse(mv.myTrayIcon.isVisible())
            self.assertFalse(mv.isVisible())
            self.assertEqual(self.appProxy.quitOnLastWindowClosed(), True)
            self.assertEqual(self.visible_dialogs(), [])
            closeSpy.assert_not_called()
            mv.mcpHost.Stop.assert_not_called()

    def test_tray_exit_bypasses_prompt_when_hidden_and_when_visible(self):
        mv = self.mv
        mv.mcpHost = mock.MagicMock()
        with mock.patch.object(mv, "Close", wraps=mv.Close) as closeSpy:
            # 先通过弹窗最小化到托盘（隐藏状态）
            dlg = self.open_dialog()
            dlg.button.click()
            QCoreApplication.processEvents()
            self.assertTrue(mv.isHidden())
            self.assertEqual(self.appProxy.quitCalls, 0)

            # 托盘“退出”：隐藏状态下也绕过询问直接退出
            self.tray_action(Str.GetStr(Str.Exit)).trigger()
            QCoreApplication.processEvents()
            self.assertEqual(self.appProxy.quitCalls, 1)
            self.assertEqual(QtOwner().closeType, 3)
            self.assertEqual(self.appProxy.quitOnLastWindowClosed(), True)
            self.assertFalse(mv.myTrayIcon.isVisible())
            self.assertTrue(mv.isHidden())
            self.assertFalse(dlg.isVisible())
            self.assertEqual(self.visible_dialogs(), [])
            closeSpy.assert_not_called()
            mv.mcpHost.Stop.assert_not_called()

            # 模拟窗口可见时从托盘“退出”：同样绕过询问
            QtOwner().closeType = 1
            mv.show()
            mv.myTrayIcon.show()
            QCoreApplication.processEvents()
            self.assertTrue(mv.isVisible())
            self.tray_action(Str.GetStr(Str.Exit)).trigger()
            QCoreApplication.processEvents()
            self.assertEqual(self.appProxy.quitCalls, 2)
            self.assertEqual(QtOwner().closeType, 3)
            self.assertEqual(self.appProxy.quitOnLastWindowClosed(), True)
            self.assertFalse(mv.myTrayIcon.isVisible())
            self.assertFalse(mv.isVisible())
            self.assertFalse(dlg.isVisible())
            self.assertEqual(self.visible_dialogs(), [])
            closeSpy.assert_not_called()
            mv.mcpHost.Stop.assert_not_called()


# =========================================================================
# 4. 设置页：新控件、既有绑定不受影响、回填/保存/持久化
# =========================================================================

class CloseAskSettingViewTest(TempConfigCase):
    def setUp(self):
        super().setUp()
        self.views = []

    def tearDown(self):
        for view in self.views:
            try:
                view.close()
                view.deleteLater()
            except Exception:
                pass
        self.views = []
        QCoreApplication.processEvents()
        super().tearDown()

    def make_view(self):
        view = SettingView()
        self.views.append(view)
        # 独立实例不会自动走 MainView.__init__ 里的 LoadSetting，需显式回填控件状态
        view.InitSetting()
        return view

    @contextmanager
    def _silent_msgs(self):
        with mock.patch.object(QtOwner, "ShowMsgOne", return_value=None) as msg, \
                mock.patch.object(QtOwner, "ShowErrOne", return_value=None) as err:
            yield msg, err

    def test_close_ask_checkbox_layout_text_defaults_and_legacy_controls(self):
        view = self.make_view()
        box = view.closeAskBox
        self.assertIsInstance(box, QCheckBox)
        self.assertEqual(box.objectName(), "closeAskBox")
        self.assertIs(box.parent(), view.frame_17)
        # 追加在“关闭设置”单选区末尾：showCloseButton0 → showCloseButton1 → closeAskBox
        idx = view.verticalLayout_21.indexOf(box)
        idxRadio1 = view.verticalLayout_21.indexOf(view.showCloseButton1)
        self.assertGreaterEqual(idxRadio1, 0)
        self.assertEqual(idx, idxRadio1 + 1)
        self.assertGreater(idx, view.verticalLayout_21.indexOf(view.showCloseButton0))
        self.assertEqual(view.verticalLayout_21.count(), 4)
        self.assertEqual(view.verticalLayout_4.indexOf(box), -1)
        # MCP / 备份区布局不受影响
        backupFrame = view.findChild(QFrame, "backupFrame")
        self.assertIsNotNone(backupFrame)
        self.assertEqual(view.verticalLayout_4.indexOf(view.mcpFrame),
                         view.verticalLayout_4.indexOf(backupFrame) - 1)
        # R1–R3 控件布局计数保持不变
        self.assertEqual(view.verticalLayout_19.count(), 6)
        self.assertTrue(view.saveNameWithJMBox.isChecked())
        self.assertTrue(view.epubAutoBox.isChecked())
        self.assertEqual(view.infoRetrySpin.value(), 2)

        text = box.text()
        self.assertIn("关闭窗口时先询问", text)
        self.assertIn("系统托盘", text)
        self.assertIn("退出", text)
        self.assertNotIn("任务栏", text)
        tip = box.toolTip()
        for word in ("默认开启", "最小化到系统托盘", "不再询问", "关闭设置", "即时生效", "阅读器"):
            self.assertIn(word, tip)
        self.assertNotIn("任务栏", tip)

        # 默认开启；ShowCloseType 默认改为“关闭后最小化到托盘”（单选第 2 项）
        self.assertTrue(box.isChecked())
        self.assertEqual(Setting.CloseAskOnClose.value, 1)
        self.assertEqual(Setting.ShowCloseType.value, 1)
        self.assertTrue(view.showCloseButton1.isChecked())
        self.assertFalse(view.showCloseButton0.isChecked())
        self.assertEqual(view.showCloseButtonGroup.id(view.showCloseButton0), 0)
        self.assertEqual(view.showCloseButtonGroup.id(view.showCloseButton1), 1)

    def test_toggle_saves_persists_syncs_legacy_flag_and_refills(self):
        view = self.make_view()
        box = view.closeAskBox
        view.InitSetting()

        # 关闭询问：写 CloseAskOnClose=0，并同步旧键 IsNotShowCloseTip=1；不动 ShowCloseType
        with self._silent_msgs() as (msg, err):
            box.click()
        self.assertFalse(box.isChecked())
        self.assertEqual(Setting.CloseAskOnClose.value, 0)
        self.assertEqual(Setting.CloseAskOnClose.setV, 0)
        self.assertEqual(Setting.IsNotShowCloseTip.value, 1)
        self.assertEqual(Setting.ShowCloseType.value, 1)
        self.assertEqual(int(self.read_config(CLOSE_ASK_KEY)), 0)
        self.assertEqual(int(self.read_config(NOT_SHOW_TIP_KEY)), 1)
        self.assertIsNone(self.read_config(SHOW_CLOSE_TYPE_KEY))
        self.assertEqual(msg.call_count, 1)
        self.assertEqual(err.call_count, 0)

        # 重新开启询问：CloseAskOnClose=1，旧键清 0
        with self._silent_msgs() as (msg, err):
            box.click()
        self.assertTrue(box.isChecked())
        self.assertEqual(Setting.CloseAskOnClose.value, 1)
        self.assertEqual(Setting.IsNotShowCloseTip.value, 0)
        self.assertEqual(int(self.read_config(CLOSE_ASK_KEY)), 1)
        self.assertEqual(int(self.read_config(NOT_SHOW_TIP_KEY)), 0)
        self.assertEqual(err.call_count, 0)

        # 外部改设置后：InitSetting / 切换语言回填
        Setting.CloseAskOnClose.SetValue(0)
        Setting.IsNotShowCloseTip.SetValue(1)
        view.InitSetting()
        self.assertFalse(box.isChecked())
        Setting.CloseAskOnClose.SetValue(1)
        Setting.IsNotShowCloseTip.SetValue(0)
        view.retranslateUi(view)  # 模拟切换语言
        self.assertTrue(box.isChecked())
        self.assertTrue(view.showCloseButton1.isChecked())
        self.assertEqual(Setting.CloseAskOnClose.value, 1)

        # 取消询问 + 选择退出后重启：新实例回填正确
        with self._silent_msgs():
            box.click()
            view.showCloseButton0.click()
        self.assertEqual(Setting.ShowCloseType.value, 0)
        self.assertTrue(box.isChecked() is False)
        self.assertEqual(int(self.read_config(SHOW_CLOSE_TYPE_KEY)), 0)
        Setting.InitLoadSetting()
        self.assertEqual((Setting.CloseAskOnClose.value, Setting.ShowCloseType.value, Setting.IsNotShowCloseTip.value), (0, 0, 1))
        view2 = self.make_view()
        view2.InitSetting()
        self.assertFalse(view2.closeAskBox.isChecked())
        self.assertTrue(view2.showCloseButton0.isChecked())
        self.assertFalse(view2.showCloseButton1.isChecked())

    def test_show_close_radio_still_binds_and_keeps_checkbox_state(self):
        view = self.make_view()
        box = view.closeAskBox
        view.InitSetting()
        with self._silent_msgs() as (msg, err):
            view.showCloseButton0.click()
        self.assertEqual(Setting.ShowCloseType.value, 0)
        self.assertEqual(int(self.read_config(SHOW_CLOSE_TYPE_KEY)), 0)
        self.assertTrue(box.isChecked())
        self.assertEqual(Setting.CloseAskOnClose.value, 1)
        self.assertEqual(err.call_count, 0)

        with self._silent_msgs() as (msg, err):
            view.showCloseButton1.click()
        self.assertEqual(Setting.ShowCloseType.value, 1)
        self.assertEqual(int(self.read_config(SHOW_CLOSE_TYPE_KEY)), 1)
        self.assertTrue(box.isChecked())
        self.assertTrue(view.showCloseButton1.isChecked())
        self.assertFalse(view.showCloseButton0.isChecked())

        # 关掉询问不影响 ShowCloseType 单选与回填
        with self._silent_msgs():
            box.click()
        self.assertEqual(Setting.CloseAskOnClose.value, 0)
        self.assertEqual(Setting.ShowCloseType.value, 1)
        self.assertTrue(view.showCloseButton1.isChecked())
        view.InitSetting()
        self.assertFalse(box.isChecked())
        self.assertTrue(view.showCloseButton1.isChecked())


# =========================================================================
# 5. 退出清理路径的源码级回归（不替换现有 start.py / MainView.Close 逻辑）
# =========================================================================

class CloseCleanupPathSourceTest(unittest.TestCase):
    def test_start_calls_main_close_after_app_exec(self):
        with open(os.path.join(SRC, "start.py"), encoding="utf-8") as f:
            src = f.read()
        idxExec = src.index("sts = app.exec()")
        idxClose = src.index("main.Close()", idxExec)
        idxExit = src.index("sys.exit(sts)", idxClose)
        self.assertLess(idxExec, idxClose)
        self.assertLess(idxClose, idxExit)

    def test_main_view_close_stops_mcp_host_before_server_stop(self):
        src = inspect.getsource(MainView.Close)
        idxMcp = src.index("mcpHost.Stop()")
        idxLoading = src.index("self.loadingDialog.close()")
        idxServer = src.index("Server().Stop()", idxLoading)
        self.assertLess(idxMcp, idxLoading)
        self.assertLess(idxLoading, idxServer)

    def test_close_event_does_not_bypass_normal_cleanup(self):
        # closeEvent 里不直接调用 self.Close()：清理仍由 start.py 在 app.exec() 返回后统一执行
        src = inspect.getsource(MainView.closeEvent)
        self.assertNotIn("self.Close()", src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
