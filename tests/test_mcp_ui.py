# -*- coding: utf-8 -*-
"""R4 UI 测试：SettingView 的 MCP 设置区块 + MainView 生命周期接线。

只使用标准库 unittest + 仓库已有 PySide6；使用临时配置目录，不联网、不读写真实 config.ini。
运行（仓库根目录）：
    QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe -X utf8 -m unittest discover -s tests -v
"""
import ast
import inspect
import logging
import os
import shutil
import sys
import tempfile
import textwrap
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from PySide6.QtCore import QCoreApplication, QSettings
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QFrame, QLabel, QLineEdit, QPushButton,
)

APP = QApplication.instance() or QApplication([])
logging.getLogger().addHandler(logging.NullHandler())

from component.box.wheel_spin_box import WheelSpinBox
from config.setting import Setting, SettingValue
from qt_owner import QtOwner
from tools.log import Log
from tools.str import Str
from view.setting.setting_view import SettingView

Str.Reload()

HOST_PATH = os.path.join(SRC, "server", "mcp", "host.py")

MCP_ENABLE_KEY = "McpSetting/McpEnable"
MCP_PORT_KEY = "McpSetting/McpPort"
MCP_TOKEN_KEY = "McpSetting/McpToken"

TOUCHED_SETTINGS = (Setting.McpEnable, Setting.McpPort, Setting.McpToken)


def reset_setting_value(setting):
    setting._value = setting.defaultV
    setting.setV = setting.defaultV
    setting.autoValue = 0


def snapshot_settings():
    """记录所有 Setting 的当前值，供会顺带改设置的 MainView.Init 测试恢复。"""
    return {
        name: (getattr(Setting, name)._value, getattr(Setting, name).setV,
               getattr(Setting, name).autoValue)
        for name in dir(Setting)
        if isinstance(getattr(Setting, name), SettingValue)
    }


def restore_settings(snapshot):
    for name, (value, setV, autoValue) in snapshot.items():
        item = getattr(Setting, name)
        item._value = value
        item.setV = setV
        item.autoValue = autoValue


class TempConfigCase(unittest.TestCase):
    """把 Setting.GetConfigPath 指到临时目录，绝不读写真实 config.ini。"""

    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-r4-mcp-ui-")
        self._cfgPatcher = mock.patch.object(Setting, "GetConfigPath", return_value=self.tmpDir)
        self._cfgPatcher.start()
        Setting.InitLoadSetting()
        Str.Reload()

    def tearDown(self):
        self._cfgPatcher.stop()
        for setting in TOUCHED_SETTINGS:
            reset_setting_value(setting)
        shutil.rmtree(self.tmpDir, ignore_errors=True)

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


# =========================================================================
# 1. Setting 默认值 / 夹取 / 持久化 / 缺 key
# =========================================================================

class McpSettingValueTest(TempConfigCase):
    def test_missing_keys_use_defaults(self):
        # 临时目录里没有 config.ini，也还没有 McpSetting 段
        self.assertFalse(os.path.isfile(self.config_ini_path()))
        self.assertEqual(int(Setting.McpEnable.value), 0)
        self.assertEqual(int(Setting.McpPort.value), 18765)
        self.assertEqual(Setting.McpToken.value, "")
        # 三项均为即时生效（不提示重启）
        self.assertFalse(Setting.McpEnable.isNeedReset)
        self.assertFalse(Setting.McpPort.isNeedReset)
        self.assertFalse(Setting.McpToken.isNeedReset)

    def test_port_clamped_on_save_and_on_load(self):
        Setting.McpPort.SetValue(80)
        self.assertEqual(Setting.McpPort.value, 1024)
        self.assertEqual(Setting.McpPort.setV, 1024)
        self.assertEqual(int(self.read_config(MCP_PORT_KEY)), 1024)

        Setting.McpPort.SetValue(99999)
        self.assertEqual(Setting.McpPort.value, 65535)
        self.assertEqual(int(self.read_config(MCP_PORT_KEY)), 65535)

        # 从 config.ini 读入的越界值同样夹取
        self.write_config({MCP_PORT_KEY: 99999})
        Setting.InitLoadSetting()
        self.assertEqual(Setting.McpPort.value, 65535)

        self.write_config({MCP_PORT_KEY: 80})
        Setting.InitLoadSetting()
        self.assertEqual(Setting.McpPort.value, 1024)

        # 非法字符串回退默认值，不崩
        self.write_config({MCP_PORT_KEY: "abc"})
        Setting.InitLoadSetting()
        self.assertEqual(Setting.McpPort.value, 18765)

    def test_enable_and_token_persist_and_reload(self):
        Setting.McpEnable.SetValue(1)
        Setting.McpToken.SetValue("tok-persist-abc")
        self.assertEqual(int(self.read_config(MCP_ENABLE_KEY)), 1)
        self.assertEqual(self.read_config(MCP_TOKEN_KEY), "tok-persist-abc")

        Setting.InitLoadSetting()
        self.assertEqual(int(Setting.McpEnable.value), 1)
        self.assertEqual(Setting.McpToken.value, "tok-persist-abc")
        self.assertEqual(Setting.McpPort.value, 18765)


# =========================================================================
# 2. SettingView：控件、布局、绑定、状态与 token
# =========================================================================

class McpSettingViewTest(TempConfigCase):
    def setUp(self):
        super().setUp()
        self._views = []

    def tearDown(self):
        for view in self._views:
            try:
                view.close()
                view.deleteLater()
            except Exception:
                pass
        QCoreApplication.processEvents()
        super().tearDown()
        QCoreApplication.processEvents()

    def make_view(self):
        view = SettingView()
        self._views.append(view)
        return view

    @contextmanager
    def _silent_msgs(self):
        with mock.patch.object(QtOwner, "ShowMsgOne", return_value=None) as msg, \
                mock.patch.object(QtOwner, "ShowErrOne", return_value=None) as err:
            yield msg, err

    def test_mcp_frame_layout_order_and_legacy_controls_unchanged(self):
        view = self.make_view()
        frame = view.mcpFrame
        self.assertIsInstance(frame, QFrame)
        self.assertEqual(frame.objectName(), "mcpFrame")
        self.assertEqual(frame.frameShape(), QFrame.Shape.StyledPanel)
        self.assertEqual(frame.frameShadow(), QFrame.Shadow.Raised)
        self.assertIs(frame.parent(), view.scrollAreaWidgetContents)
        self.assertIs(view.findChild(QFrame, "mcpFrame"), frame)

        layout = view.verticalLayout_4
        idxInfo = layout.indexOf(view.infoRetryFrame)
        idxMcp = layout.indexOf(frame)
        backupFrame = view.findChild(QFrame, "backupFrame")
        self.assertIsNotNone(backupFrame)
        idxBackup = layout.indexOf(backupFrame)
        self.assertGreaterEqual(idxInfo, 0)
        self.assertGreater(idxMcp, idxInfo)
        self.assertLess(idxMcp, idxBackup)
        self.assertEqual(idxMcp, idxBackup - 1, "mcpFrame 应紧邻 backupFrame 之前")

        # 不进 frame_15 / verticalLayout_19：旧的 6 个控件与计数保持不变
        self.assertFalse(view.frame_15.isAncestorOf(frame))
        self.assertEqual(view.verticalLayout_19.indexOf(frame), -1)
        self.assertEqual(view.verticalLayout_19.indexOf(view.mcpLabel), -1)
        self.assertEqual(view.verticalLayout_19.count(), 6)
        # R1-R3 控件不受影响
        self.assertIs(view.saveNameWithJMBox.parent(), view.frame_15)
        self.assertIs(view.epubAutoBox.parent(), view.frame_15)
        self.assertIs(view.infoRetrySpin.parent(), view.infoRetryFrame)
        self.assertTrue(view.saveNameWithJMBox.isChecked())
        self.assertTrue(view.epubAutoBox.isChecked())
        self.assertEqual(view.infoRetrySpin.value(), 2)

    def test_mcp_controls_defaults_types_and_tooltips(self):
        view = self.make_view()

        self.assertIsInstance(view.mcpLabel, QLabel)
        self.assertEqual(view.mcpLabel.text(), "MCP 服务（本机）")
        self.assertIsInstance(view.mcpEnableBox, QCheckBox)
        self.assertIn("启用 MCP 服务", view.mcpEnableBox.text())
        self.assertIn("127.0.0.1", view.mcpEnableBox.text())
        self.assertIsInstance(view.mcpPortSpin, WheelSpinBox)
        self.assertEqual(view.mcpPortSpin.minimum(), 1024)
        self.assertEqual(view.mcpPortSpin.maximum(), 65535)
        self.assertEqual(view.mcpPortSpin.value(), 18765)
        self.assertGreaterEqual(view.mcpPortSpin.minimumWidth(), 100)
        self.assertIsInstance(view.mcpStatusLabel, QLabel)
        self.assertTrue(view.mcpStatusLabel.wordWrap())
        self.assertEqual(view.mcpStatusLabel.text(), "未启用")
        self.assertIsInstance(view.mcpTokenEdit, QLineEdit)
        self.assertTrue(view.mcpTokenEdit.isReadOnly())
        self.assertEqual(view.mcpTokenEdit.echoMode(), QLineEdit.EchoMode.Password)
        self.assertEqual(view.mcpTokenEdit.placeholderText(), "启用后自动生成")
        self.assertEqual(view.mcpTokenEdit.text(), "")
        self.assertIsInstance(view.mcpTokenShowBox, QCheckBox)
        self.assertFalse(view.mcpTokenShowBox.isChecked())
        self.assertIn("显示", view.mcpTokenShowBox.text())
        self.assertIsInstance(view.mcpTokenCopyButton, QPushButton)
        self.assertIn("复制", view.mcpTokenCopyButton.text())
        self.assertFalse(view.mcpTokenCopyButton.isEnabled())
        self.assertIsInstance(view.mcpHintLabel, QLabel)
        self.assertTrue(view.mcpHintLabel.wordWrap())
        hint = view.mcpHintLabel.text()
        for word in ("127.0.0.1", "token", "DSH", "Authorization"):
            self.assertIn(word, hint)

        # 对象名可被 findChild 找到（测试约定按名字查控件）
        for cls, name in (
                (QLabel, "mcpLabel"), (QCheckBox, "mcpEnableBox"),
                (WheelSpinBox, "mcpPortSpin"), (QLabel, "mcpStatusLabel"),
                (QLineEdit, "mcpTokenEdit"), (QCheckBox, "mcpTokenShowBox"),
                (QPushButton, "mcpTokenCopyButton"), (QLabel, "mcpHintLabel")):
            self.assertIs(view.findChild(cls, name), getattr(view, name), name)

        # 默认关闭；Setting 默认值与控件一致
        self.assertFalse(view.mcpEnableBox.isChecked())
        self.assertEqual(int(Setting.McpEnable.value), 0)
        self.assertEqual(int(Setting.McpPort.value), 18765)
        self.assertEqual(Setting.McpToken.value, "")
        for setting in TOUCHED_SETTINGS:
            self.assertFalse(setting.isNeedReset)

        # tooltip 说明关键约束
        self.assertIn("127.0.0.1", view.mcpEnableBox.toolTip())
        self.assertIn("无需重启", view.mcpEnableBox.toolTip())
        self.assertIn("1024", view.mcpPortSpin.toolTip())
        self.assertIn("65535", view.mcpPortSpin.toolTip())
        self.assertIn("token", view.mcpTokenEdit.toolTip())
        self.assertIn("Bearer", view.mcpTokenEdit.toolTip())

    def test_backfill_from_settings_and_out_of_range_values(self):
        Setting.McpEnable.SetValue(1)
        Setting.McpPort.SetValue(18888)
        Setting.McpToken.SetValue("tok-backfill-1")
        view = self.make_view()
        self.assertTrue(view.mcpEnableBox.isChecked())
        self.assertEqual(view.mcpPortSpin.value(), 18888)
        self.assertEqual(view.mcpTokenEdit.text(), "tok-backfill-1")
        self.assertTrue(view.mcpTokenCopyButton.isEnabled())

        # 外部改设置后 InitSetting / 切换语言重新回填
        Setting.McpEnable.SetValue(0)
        Setting.McpPort.SetValue(19000)
        Setting.McpToken.SetValue("tok-backfill-2")
        view.InitSetting()
        self.assertFalse(view.mcpEnableBox.isChecked())
        self.assertEqual(view.mcpPortSpin.value(), 19000)
        self.assertEqual(view.mcpTokenEdit.text(), "tok-backfill-2")

        Setting.McpEnable.SetValue(1)
        Setting.McpPort.SetValue(1024)
        Setting.McpToken.SetValue("")
        view.retranslateUi(view)
        self.assertTrue(view.mcpEnableBox.isChecked())
        self.assertEqual(view.mcpPortSpin.value(), 1024)
        self.assertEqual(view.mcpTokenEdit.text(), "")
        self.assertFalse(view.mcpTokenCopyButton.isEnabled())

        # 越界设置值经 InitSetting 回填时被控件范围夹取
        Setting.McpPort._value = 99999
        Setting.McpPort.setV = 99999
        view.InitSetting()
        self.assertEqual(view.mcpPortSpin.value(), 65535)

        Setting.McpPort._value = 80
        Setting.McpPort.setV = 80
        view.InitSetting()
        self.assertEqual(view.mcpPortSpin.value(), 1024)

    def test_enable_checkbox_saves_persists_and_notifies(self):
        view = self.make_view()
        view.InitSetting()
        observed = []
        callback = mock.Mock(side_effect=lambda: observed.append(int(Setting.McpEnable.value)))
        view.mcpSettingChanged = callback
        with self._silent_msgs() as (msgMock, errMock):
            view.mcpEnableBox.click()
        self.assertTrue(view.mcpEnableBox.isChecked())
        self.assertEqual(int(Setting.McpEnable.value), 1)
        self.assertEqual(int(Setting.McpEnable.setV), 1)
        self.assertEqual(int(self.read_config(MCP_ENABLE_KEY)), 1)
        callback.assert_called_once_with()
        self.assertEqual(observed, [1], "回调应在 Setting 写盘之后触发，便于 host 读取新值")
        self.assertEqual(msgMock.call_count, 1)
        self.assertEqual(errMock.call_count, 0)  # 即时生效，不提示重启
        # 不影响 R1-R3 开关
        self.assertTrue(view.saveNameWithJMBox.isChecked())
        self.assertTrue(view.epubAutoBox.isChecked())

        # 再点一次关闭：再次写盘并通知
        with self._silent_msgs():
            view.mcpEnableBox.click()
        self.assertFalse(view.mcpEnableBox.isChecked())
        self.assertEqual(int(Setting.McpEnable.value), 0)
        self.assertEqual(int(self.read_config(MCP_ENABLE_KEY)), 0)
        self.assertEqual(callback.call_count, 2)

        # 模拟重启：重新读取 config.ini，新实例正确回填
        Setting.McpEnable.SetValue(1)
        Setting.InitLoadSetting()
        view2 = self.make_view()
        self.assertTrue(view2.mcpEnableBox.isChecked())

    def test_port_spin_saves_clamps_persists_and_notifies(self):
        view = self.make_view()
        view.InitSetting()
        observed = []
        callback = mock.Mock(side_effect=lambda: observed.append(int(Setting.McpPort.value)))
        view.mcpSettingChanged = callback
        with self._silent_msgs() as (msgMock, errMock):
            view.mcpPortSpin.setValue(20000)
        self.assertEqual(view.mcpPortSpin.value(), 20000)
        self.assertEqual(int(Setting.McpPort.value), 20000)
        self.assertEqual(int(Setting.McpPort.setV), 20000)
        self.assertEqual(int(self.read_config(MCP_PORT_KEY)), 20000)
        callback.assert_called_once_with()
        self.assertEqual(observed, [20000])
        self.assertEqual(msgMock.call_count, 1)
        self.assertEqual(errMock.call_count, 0)

        # 控件范围夹取：低于下限 -> 1024，高于上限 -> 65535，均写盘并通知
        with self._silent_msgs():
            view.mcpPortSpin.setValue(80)
        self.assertEqual(view.mcpPortSpin.value(), 1024)
        self.assertEqual(int(Setting.McpPort.value), 1024)
        self.assertEqual(int(self.read_config(MCP_PORT_KEY)), 1024)
        self.assertEqual(callback.call_count, 2)

        with self._silent_msgs():
            view.mcpPortSpin.setValue(70000)
        self.assertEqual(view.mcpPortSpin.value(), 65535)
        self.assertEqual(int(Setting.McpPort.value), 65535)
        self.assertEqual(int(self.read_config(MCP_PORT_KEY)), 65535)
        self.assertEqual(callback.call_count, 3)

        # 模拟重启：新实例回填夹取后的值
        Setting.InitLoadSetting()
        view2 = self.make_view()
        self.assertEqual(view2.mcpPortSpin.value(), 65535)

    def test_missing_or_failing_callback_does_not_crash(self):
        view = self.make_view()
        view.InitSetting()
        # 初始回调 / provider 均为 None（独立 SettingView 不访问 QtOwner().owner）
        self.assertIsNone(view.mcpSettingChanged)
        self.assertIsNone(view.mcpStatusProvider)

        # 无回调：正常保存
        with self._silent_msgs():
            view.mcpEnableBox.click()
            view.mcpPortSpin.setValue(20001)
        self.assertEqual(int(Setting.McpEnable.value), 1)
        self.assertEqual(int(Setting.McpPort.value), 20001)

        # 回调抛异常：吞掉并记日志，设置照常保存
        view.mcpSettingChanged = mock.Mock(side_effect=RuntimeError("mcp callback boom"))
        with self._silent_msgs(), mock.patch.object(Log, "Error") as logError:
            view.mcpEnableBox.click()
        self.assertEqual(view.mcpSettingChanged.call_count, 1)
        self.assertGreaterEqual(logError.call_count, 1)
        self.assertEqual(int(Setting.McpEnable.value), 0)
        self.assertEqual(int(self.read_config(MCP_ENABLE_KEY)), 0)

    def test_update_mcp_status_provider_text_and_token_backfill(self):
        view = self.make_view()
        view.InitSetting()
        self.assertEqual(view.mcpStatusLabel.text(), "未启用")
        callback = mock.Mock()
        view.mcpSettingChanged = callback

        # provider 文本展示到状态标签；token 回填；复制按钮按 token 非空启用
        view.mcpStatusProvider = lambda: "运行中：http://127.0.0.1:18765/mcp"
        Setting.McpToken.SetValue("tok-secret-A")
        view.UpdateMcpStatus()
        self.assertEqual(view.mcpStatusLabel.text(), "运行中：http://127.0.0.1:18765/mcp")
        self.assertEqual(view.mcpTokenEdit.text(), "tok-secret-A")
        self.assertTrue(view.mcpTokenCopyButton.isEnabled())
        callback.assert_not_called()  # 回填不触发保存回调
        self.assertEqual(Setting.McpToken.value, "tok-secret-A")

        # provider 返回 None -> 未启用
        view.mcpStatusProvider = lambda: None
        view.UpdateMcpStatus()
        self.assertEqual(view.mcpStatusLabel.text(), "未启用")

        # 无 provider -> 未启用；token 清空则回填为空、复制按钮禁用
        view.mcpStatusProvider = None
        Setting.McpToken.SetValue("")
        view.UpdateMcpStatus()
        self.assertEqual(view.mcpStatusLabel.text(), "未启用")
        self.assertEqual(view.mcpTokenEdit.text(), "")
        self.assertFalse(view.mcpTokenCopyButton.isEnabled())

        # provider 异常：不崩、记日志、显示未启用
        def boom():
            raise RuntimeError("status provider boom")

        view.mcpStatusProvider = boom
        with mock.patch.object(Log, "Error") as logError:
            view.UpdateMcpStatus()
        self.assertEqual(view.mcpStatusLabel.text(), "未启用")
        self.assertGreaterEqual(logError.call_count, 1)

        # InitSetting 末尾会刷新状态与 token
        Setting.McpToken.SetValue("tok-secret-B")
        view.mcpStatusProvider = lambda: "启动失败：端口已被占用"
        view.InitSetting()
        self.assertEqual(view.mcpStatusLabel.text(), "启动失败：端口已被占用")
        self.assertEqual(view.mcpTokenEdit.text(), "tok-secret-B")
        self.assertTrue(view.mcpTokenCopyButton.isEnabled())
        callback.assert_not_called()

        # 切换语言（retranslateUi -> InitSetting）同样刷新
        view.mcpStatusProvider = lambda: "运行中：http://127.0.0.1:18765/mcp"
        Setting.McpToken.SetValue("tok-secret-C")
        view.retranslateUi(view)
        self.assertEqual(view.mcpStatusLabel.text(), "运行中：http://127.0.0.1:18765/mcp")
        self.assertEqual(view.mcpTokenEdit.text(), "tok-secret-C")
        callback.assert_not_called()

    def test_token_copy_visibility_and_empty_hint(self):
        view = self.make_view()
        view.InitSetting()
        self.assertFalse(view.mcpTokenCopyButton.isEnabled())
        with mock.patch.object(QtOwner, "ShowMsgOne") as msgMock, \
                mock.patch.object(QtOwner, "CopyText") as copyMock:
            view._CopyMcpToken()
        self.assertEqual(msgMock.call_count, 1)
        self.assertIn("启用", msgMock.call_args.args[0])
        copyMock.assert_not_called()
        self.assertFalse(view.mcpTokenCopyButton.isEnabled())

        Setting.McpToken.SetValue("tok-copy-123")
        view.UpdateMcpStatus()
        self.assertTrue(view.mcpTokenCopyButton.isEnabled())
        with mock.patch.object(QtOwner, "CopyText") as copyMock, \
                mock.patch.object(QtOwner, "ShowMsgOne") as msgMock:
            view.mcpTokenCopyButton.click()
        copyMock.assert_called_once_with("tok-copy-123")
        msgMock.assert_not_called()  # CopyText 自己负责提示

        # 显示/隐藏 token：默认 Password，勾选 Normal，取消恢复 Password；不写设置
        self.assertEqual(view.mcpTokenEdit.echoMode(), QLineEdit.EchoMode.Password)
        self.assertFalse(view.mcpTokenShowBox.isChecked())
        view.mcpTokenShowBox.click()
        self.assertTrue(view.mcpTokenShowBox.isChecked())
        self.assertEqual(view.mcpTokenEdit.echoMode(), QLineEdit.EchoMode.Normal)
        view.mcpTokenShowBox.click()
        self.assertFalse(view.mcpTokenShowBox.isChecked())
        self.assertEqual(view.mcpTokenEdit.echoMode(), QLineEdit.EchoMode.Password)
        self.assertEqual(Setting.McpToken.value, "tok-copy-123")
        self.assertTrue(view.mcpTokenEdit.isReadOnly())

    def test_init_setting_does_not_write_settings_when_refreshing_mcp(self):
        view = self.make_view()
        view.InitSetting()
        before = {key: self.read_config(key) for key in (MCP_ENABLE_KEY, MCP_PORT_KEY, MCP_TOKEN_KEY)}
        view.mcpSettingChanged = mock.Mock()
        view.mcpStatusProvider = lambda: "未启用"
        view.InitSetting()
        after = {key: self.read_config(key) for key in (MCP_ENABLE_KEY, MCP_PORT_KEY, MCP_TOKEN_KEY)}
        self.assertEqual(before, after)
        view.mcpSettingChanged.assert_not_called()
        self.assertEqual(int(Setting.McpEnable.value), 0)
        self.assertEqual(int(Setting.McpPort.value), 18765)


# =========================================================================
# 3. MainView 生命周期接线
# =========================================================================

class MainViewMcpWiringTest(unittest.TestCase):
    """MainView 生命周期接线：Close 最先 Stop、Init 末尾 AutoStart、__init__ 懒加载接线。"""

    @classmethod
    def setUpClass(cls):
        import view.main.main_view as mv
        cls.mv = mv
        cls.initSrc = inspect.getsource(mv.MainView.__init__)
        cls.initLaterSrc = inspect.getsource(mv.MainView.Init)
        cls.closeSrc = inspect.getsource(mv.MainView.Close)

    def _makeCloseStub(self):
        stub = SimpleNamespace()
        stub.mcpHost = mock.MagicMock()
        stub.loadingDialog = mock.MagicMock()
        for name in ("downloadView", "nasView", "searchView", "readView",
                     "batchSrView", "navigationWidget"):
            setattr(stub, name, mock.MagicMock())
        return stub

    def test_init_creates_lazy_host_inside_try_and_wires_setting_view(self):
        src = self.initSrc
        self.assertIn("from server.mcp.host import McpHost", src)
        self.assertIn("self.mcpHost = None", src)
        idxNone = src.index("self.mcpHost = None")
        idxImport = src.index("from server.mcp.host import McpHost")
        idxCreate = src.index("McpHost(self)")
        idxProvider = src.index("self.settingView.mcpStatusProvider = self.mcpHost.GetStatusText")
        idxCallback = src.index("self.settingView.mcpSettingChanged = self.mcpHost.ApplySetting")
        self.assertLess(idxNone, idxImport)
        self.assertLess(idxImport, idxCreate)
        self.assertLess(idxCreate, idxProvider)
        self.assertLess(idxCreate, idxCallback)
        tail = src[idxNone:]
        self.assertIn("except Exception", tail)
        self.assertIn("Log.Error(es)", tail)

        # 懒加载：模块顶部（class 之前）不得 import server.mcp.host，缺失依赖时模块仍可导入
        moduleSrc = inspect.getsource(self.mv)
        header = moduleSrc[:moduleSrc.index("class MainView")]
        self.assertNotIn("server.mcp.host", header)

    def test_init_autostarts_at_end_and_close_stops_at_start(self):
        # Init：AutoStart 位于 TaskCache().Init() 之后
        initSrc = self.initLaterSrc
        idxCache = initSrc.index("TaskCache().Init()")
        idxAuto = initSrc.index("mcpHost.AutoStart()")
        self.assertGreater(idxAuto, idxCache)
        self.assertIn("getattr(self, \"mcpHost\", None)", initSrc[idxCache:])
        self.assertIn("except Exception", initSrc[idxCache:])

        # Close：host.Stop 位于 loadingDialog.close / Server().Stop 之前
        closeSrc = self.closeSrc
        idxStop = closeSrc.index("mcpHost.Stop()")
        idxLoading = closeSrc.index("self.loadingDialog.close()")
        idxServerStop = closeSrc.index("Server().Stop()", idxLoading)
        self.assertLess(idxStop, idxLoading)
        self.assertLess(idxLoading, idxServerStop)
        self.assertIn("getattr(self, \"mcpHost\", None)", closeSrc)
        self.assertGreater(idxStop, closeSrc.index("def Close(self):"))

    def test_close_stops_mcp_host_first_and_before_server_stop(self):
        mv = self.mv
        stub = self._makeCloseStub()
        events = []
        stub.mcpHost.Stop.side_effect = lambda: events.append("mcpStop")
        stub.loadingDialog.close.side_effect = lambda: events.append("loading")
        stub.downloadView.Close.side_effect = lambda: events.append("download")
        with mock.patch.object(mv, "TaskWaifu2x") as waifu, \
                mock.patch.object(mv, "TaskQImage") as qimage, \
                mock.patch.object(mv, "TaskEpub") as epub, \
                mock.patch.object(mv, "TaskMulti") as multi, \
                mock.patch.object(mv, "Server") as server:
            server.return_value.Stop.side_effect = lambda: events.append("serverStop")
            mv.MainView.Close(stub)

        stub.mcpHost.Stop.assert_called_once_with()
        stub.loadingDialog.close.assert_called_once_with()
        stub.downloadView.Close.assert_called_once_with()
        stub.nasView.Close.assert_called_once_with()
        stub.searchView.Stop.assert_called_once_with()
        stub.readView.Stop.assert_called_once_with()
        stub.batchSrView.Stop.assert_called_once_with()
        stub.navigationWidget.Stop.assert_called_once_with()
        waifu.return_value.Stop.assert_called_once_with()
        qimage.return_value.Stop.assert_called_once_with()
        epub.return_value.Stop.assert_called_once_with()
        multi.return_value.Stop.assert_called_once_with()
        server.return_value.Stop.assert_called_once_with()
        self.assertEqual(events[0], "mcpStop")
        self.assertLess(events.index("mcpStop"), events.index("loading"))
        self.assertLess(events.index("mcpStop"), events.index("download"))
        self.assertLess(events.index("mcpStop"), events.index("serverStop"))

    def test_close_still_works_when_mcp_stop_raises(self):
        mv = self.mv
        stub = self._makeCloseStub()
        stub.mcpHost.Stop.side_effect = RuntimeError("mcp stop boom")
        with mock.patch.object(mv, "TaskWaifu2x"), \
                mock.patch.object(mv, "TaskQImage"), \
                mock.patch.object(mv, "TaskEpub"), \
                mock.patch.object(mv, "TaskMulti"), \
                mock.patch.object(mv, "Server") as server, \
                mock.patch.object(mv, "Log") as logMock:
            mv.MainView.Close(stub)
        stub.loadingDialog.close.assert_called_once_with()
        stub.downloadView.Close.assert_called_once_with()
        server.return_value.Stop.assert_called_once_with()
        self.assertTrue(logMock.Error.called)

    def test_close_without_mcp_host_attribute_still_works(self):
        # 兼容旧 stub / 旧调用方：没有 mcpHost 属性时不崩，仍会走到 Server().Stop()
        mv = self.mv
        stub = self._makeCloseStub()
        del stub.mcpHost
        with mock.patch.object(mv, "TaskWaifu2x"), \
                mock.patch.object(mv, "TaskQImage"), \
                mock.patch.object(mv, "TaskEpub"), \
                mock.patch.object(mv, "TaskMulti"), \
                mock.patch.object(mv, "Server") as server:
            mv.MainView.Close(stub)
        stub.loadingDialog.close.assert_called_once_with()
        server.return_value.Stop.assert_called_once_with()

    def test_init_calls_autostart_after_task_cache(self):
        """用轻量 stub + mock 运行 MainView.Init，验证末尾 AutoStart 在 TaskCache().Init() 之后。"""
        mv = self.mv
        QtOwner()  # 确保单例已初始化（allSupportFmt）
        stub = SimpleNamespace()
        stub.mcpHost = mock.MagicMock()
        stub.SwitchWidgetAndClear = mock.MagicMock()
        stub.subStackWidget = mock.MagicMock()
        for name in ("helpView", "downloadView", "nasView", "searchView",
                     "readView", "waifu2xToolView", "settingView"):
            setattr(stub, name, mock.MagicMock())
        stub.OpenLoginView = mock.MagicMock()

        events = []
        snapshot = snapshot_settings()
        try:
            with mock.patch.object(mv, "Server") as server, \
                    mock.patch.object(mv, "TaskMulti") as taskMulti, \
                    mock.patch.object(mv, "MsgLabel") as msgLabel, \
                    mock.patch.object(mv, "DownloadDirView") as dirView, \
                    mock.patch.object(mv, "TaskCache") as taskCache, \
                    mock.patch.object(mv.config, "CanWaifu2x", False), \
                    mock.patch.object(mv.config, "CloseWaifu2x", True):
                taskCache.return_value.Init.side_effect = lambda: events.append("taskCache")
                stub.mcpHost.AutoStart.side_effect = lambda: events.append("mcpAutoStart")
                mv.MainView.Init(stub)
        finally:
            restore_settings(snapshot)

        self.assertEqual(events, ["taskCache", "mcpAutoStart"])
        stub.mcpHost.AutoStart.assert_called_once_with()
        taskCache.return_value.Init.assert_called_once_with()
        server.return_value.Init.assert_called_once_with()
        stub.helpView.Init.assert_called_once_with()
        stub.downloadView.Init.assert_called_once_with()
        stub.nasView.Init.assert_called_once_with()
        stub.searchView.InitWord.assert_called_once_with()

    def test_init_uses_lazy_getattr_when_host_missing(self):
        """源码级：Init 用 getattr 容错，__init__ 缺依赖时 mcpHost 为 None 也能走完 Init。"""
        self.assertIn('getattr(self, "mcpHost", None)', self.initLaterSrc)
        self.assertIn('getattr(self, "mcpHost", None)', self.closeSrc)
        tree = ast.parse(textwrap.dedent(self.initLaterSrc))
        autoCalls = [node for node in ast.walk(tree)
                     if isinstance(node, ast.Attribute) and node.attr == "AutoStart"]
        self.assertEqual(len(autoCalls), 1)


@unittest.skipUnless(os.path.isfile(HOST_PATH), "server.mcp.host 尚未由 R4 核心实现提供")
class MainViewMcpHostImportTest(unittest.TestCase):
    """host.py 落盘后补的 import 级验证：UI 依赖的 McpHost 公共契约存在。"""

    def test_mcphost_exposes_ui_contract(self):
        from server.mcp.host import McpHost
        for name in ("AutoStart", "ApplySetting", "Stop", "GetStatusText"):
            self.assertTrue(callable(getattr(McpHost, name, None)), name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
