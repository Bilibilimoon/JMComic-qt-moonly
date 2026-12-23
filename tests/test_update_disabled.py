# -*- coding: utf-8 -*-
"""R7 测试：彻底禁用检查更新（启动自动检查 + 帮助页手动入口 + 设置页开关）。

覆盖：
- Setting.IsUpdate / IsPreUpdate 已移除；旧 config.ini 里的 isupdate=1 / IsPreUpdate=1 被忽略，
  不再有任何开关能重新启用版本检查；
- 帮助页无「检测更新」按钮、「接受Beta版本更新」选项与「前往更新」区，也无 InitUpdate 等
  版本检查方法；Init() 只调用 InitUpdateConfig()，只发 CheckUpdateConfigReq（config.txt），
  不发 version.txt / version_pre.txt；
- MainView.Init 在旧配置 isupdate=1 与默认配置下都只经 helpView.Init → InitUpdateConfig
  拉取 config.txt，不调用 InitUpdate、不发任何版本检查请求；
- 设置页无 checkBox_IsUpdate / frame_1 / label_update，无「启动时检查更新」开关；
- 全仓 src 源码审计：无 CheckUpdateReq / CheckUpdateInfoReq 请求类与处理器，无 version.txt
  代码路径；CheckUpdateConfigReq / InitUpdateConfig 仍存在并被调用。

只使用标准库 unittest + 仓库已有 PySide6；临时配置/数据目录，不联网，不读写真实 config.ini。
运行（仓库根目录）：
    $env:QT_QPA_PLATFORM='offscreen'; .\\.venv\\Scripts\\python.exe -X utf8 -m unittest discover -s tests -p "test_update_disabled.py" -v
"""
import ast
import inspect
import io
import logging
import os
import shutil
import sys
import tempfile
import textwrap
import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from PySide6.QtCore import QCoreApplication, QSettings
from PySide6.QtWidgets import QApplication, QCheckBox, QFrame, QPushButton, QWidget

APP = QApplication.instance() or QApplication([])
logging.getLogger().addHandler(logging.NullHandler())

import view.main.main_view as main_view_module
from config import config
from config.global_config import GlobalConfig
from config.setting import Setting, SettingValue
from server import req
from server.server import Server
from tools.str import Str
from view.help.help_view import HelpView
from view.main.main_view import MainView
from view.setting.setting_view import SettingView

Str.Reload()


def snapshot_settings():
    """记录所有 Setting 当前值，用例结束后恢复，避免污染其它测试模块。"""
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
    """把配置/数据/状态/缓存目录指到临时目录，绝不读写真实 config.ini / data。"""

    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-r7-update-")
        self._patchers = []
        for methodName, sub in (("GetConfigPath", ""), ("GetStatePath", "state"),
                                ("GetDataPath", "data"), ("GetCachePath", "cache")):
            dirPath = os.path.join(self.tmpDir, sub) if sub else self.tmpDir
            os.makedirs(dirPath, exist_ok=True)
            patcher = mock.patch.object(Setting, methodName, return_value=dirPath)
            patcher.start()
            self._patchers.append(patcher)
        Setting.InitLoadSetting()
        Str.Reload()
        self.settingsSnapshot = snapshot_settings()

    def tearDown(self):
        for patcher in reversed(self._patchers):
            patcher.stop()
        self._patchers = []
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


# =========================================================================
# 1. Setting：IsUpdate / IsPreUpdate 已移除，旧配置不能重新开启
# =========================================================================

class UpdateSettingRemovalTest(TempConfigCase):
    def test_is_update_settings_are_removed(self):
        self.assertFalse(hasattr(Setting, "IsUpdate"))
        self.assertFalse(hasattr(Setting, "IsPreUpdate"))
        names = [name for name in dir(Setting) if isinstance(getattr(Setting, name), SettingValue)]
        self.assertNotIn("IsUpdate", names)
        self.assertNotIn("IsPreUpdate", names)
        # 其它通用设置保持正常
        self.assertTrue(isinstance(Setting.Language, SettingValue))
        self.assertTrue(isinstance(Setting.ShowCloseType, SettingValue))

    def test_legacy_config_isupdate_one_is_ignored(self):
        self.write_config({"GeneraSetting/IsUpdate": 1, "Other/IsPreUpdate": 1,
                           "GeneraSetting/Language": 2, "Other/AutoSign": 0})
        Setting.InitLoadSetting()
        self.assertFalse(hasattr(Setting, "IsUpdate"))
        self.assertFalse(hasattr(Setting, "IsPreUpdate"))
        # 旧 isupdate 键被忽略，同配置文件里的其它设置照常读入
        self.assertEqual(Setting.Language.value, 2)
        self.assertEqual(Setting.AutoSign.value, 0)
        # 旧键只是留在磁盘上的死数据，不再对应任何 Setting 项
        self.assertEqual(int(self.read_config("GeneraSetting/IsUpdate")), 1)
        Setting.SaveSetting()
        self.assertFalse(hasattr(Setting, "IsUpdate"))
        # 再次加载仍然不会冒出 IsUpdate
        Setting.InitLoadSetting()
        self.assertFalse(hasattr(Setting, "IsUpdate"))


# =========================================================================
# 2. HelpView：手动更新入口/方法已移除，Init 只拉 config.txt
# =========================================================================

class HelpViewUpdateRemovedTest(TempConfigCase):
    def setUp(self):
        super().setUp()
        self.view = HelpView()

    def tearDown(self):
        try:
            self.view.close()
            self.view.deleteLater()
        except Exception:
            pass
        QCoreApplication.processEvents()
        super().tearDown()

    def test_manual_update_controls_are_removed_from_help_ui(self):
        view = self.view
        for attr in ("verCheck", "preCheckBox", "updateWidget", "updateLabel", "updateButton"):
            self.assertFalse(hasattr(view, attr), attr)
        self.assertIsNone(view.findChild(QPushButton, "verCheck"))
        self.assertIsNone(view.findChild(QCheckBox, "preCheckBox"))
        self.assertIsNone(view.findChild(QWidget, "updateWidget"))
        buttonNames = {b.objectName() for b in view.findChildren(QPushButton)}
        self.assertNotIn("verCheck", buttonNames)
        self.assertNotIn("updateButton", buttonNames)
        self.assertIn("configButton", buttonNames)
        self.assertTrue(hasattr(view, "configButton"))
        # 没有任何「检测更新 / 前往更新 / Beta 更新」入口
        for button in view.findChildren(QPushButton):
            self.assertNotIn("检测更新", button.text())
            self.assertNotIn("前往更新", button.text())
        for box in view.findChildren(QCheckBox):
            self.assertNotIn("Beta", box.text())
            self.assertNotIn("更新", box.text())

    def test_update_check_methods_are_removed_from_help_view(self):
        for name in ("InitUpdate", "StartUpdate", "InitUpdateBack", "InitUpdateInfoBack",
                     "SetNewUpdate", "OpenUpdateUrl", "SwitchCheckPre"):
            self.assertFalse(hasattr(HelpView, name), name)
        # 仍保留的只有接口配置拉取链路
        for name in ("Init", "InitUpdateConfig", "InitUpdateConfigBack"):
            self.assertTrue(callable(getattr(HelpView, name, None)), name)

    def test_init_only_calls_init_update_config_and_requests_config_txt(self):
        view = self.view
        requests = []
        view.AddHttpTask = lambda request, callBack=None, *args, **kwargs: requests.append((request, callBack))
        with mock.patch.object(view, "InitUpdateConfig", wraps=view.InitUpdateConfig) as configSpy:
            view.Init()
        configSpy.assert_called_once_with()
        self.assertEqual(view.configButton.text(), Str.GetStr(Str.UpdateConfigIng))
        self.assertEqual(len(requests), 1)
        request, callBack = requests[0]
        self.assertIsInstance(request, req.CheckUpdateConfigReq)
        self.assertEqual(callBack, view.InitUpdateConfigBack)
        self.assertIn("/config.txt?", request.url)
        self.assertTrue(request.url.startswith(config.AppUrl))
        for url in [request.url] + list(request.resetUrl):
            self.assertIn("/config.txt?", url)
            self.assertNotIn("version.txt", url)
            self.assertNotIn("version_pre.txt", url)

    def test_config_button_click_still_routes_to_init_update_config(self):
        view = self.view
        with mock.patch.object(view, "InitUpdateConfig") as configSpy:
            view.configButton.click()
        configSpy.assert_called_once_with()

    def test_init_update_config_back_still_applies_config_txt(self):
        view = self.view
        with mock.patch.object(GlobalConfig, "UpdateSetting", return_value=False) as updateSpy:
            view.InitUpdateConfigBack({"st": Str.Ok, "data": "config-data"})
        updateSpy.assert_called_once_with("config-data")
        self.assertTrue(view.configButton.isEnabled())
        self.assertEqual(view.configButton.text(), Str.GetStr(Str.UpdateConfigSuc))
        self.assertEqual(view.configVer.text(), "{}({})".format(GlobalConfig.Ver.value, GlobalConfig.VerTime.value))

    def test_legacy_isupdate_config_help_init_still_only_requests_config_txt(self):
        self.write_config({"GeneraSetting/IsUpdate": 1, "Other/IsPreUpdate": 1})
        Setting.InitLoadSetting()
        requests = []
        self.view.AddHttpTask = lambda request, callBack=None, *args, **kwargs: requests.append((request, callBack))
        self.view.Init()
        self.assertEqual([type(r) for r, _ in requests], [req.CheckUpdateConfigReq])
        self.assertTrue(all("/config.txt?" in r.url for r, _ in requests))


# =========================================================================
# 3. MainView.Init：旧配置 isupdate=1 也不检查版本，只拉 config.txt
# =========================================================================

class MainViewStartupUpdateDisabledTest(TempConfigCase):
    def setUp(self):
        super().setUp()
        self.helpView = HelpView()
        self.requests = []
        self.helpView.AddHttpTask = self._record_request

    def tearDown(self):
        try:
            self.helpView.close()
            self.helpView.deleteLater()
        except Exception:
            pass
        QCoreApplication.processEvents()
        super().tearDown()

    def _record_request(self, request, callBack=None, *args, **kwargs):
        self.requests.append((request, callBack))

    def _makeStub(self):
        stub = SimpleNamespace()
        stub.mcpHost = mock.MagicMock()
        stub.SwitchWidgetAndClear = mock.MagicMock()
        stub.subStackWidget = mock.MagicMock()
        stub.helpView = self.helpView
        for name in ("downloadView", "nasView", "searchView", "readView",
                     "waifu2xToolView", "settingView"):
            setattr(stub, name, mock.MagicMock())
        stub.OpenLoginView = mock.MagicMock()
        return stub

    def _runInit(self, stub):
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(main_view_module, "Server"))
            stack.enter_context(mock.patch.object(main_view_module, "TaskMulti"))
            stack.enter_context(mock.patch.object(main_view_module, "MsgLabel"))
            stack.enter_context(mock.patch.object(main_view_module, "DownloadDirView"))
            stack.enter_context(mock.patch.object(main_view_module, "TaskCache"))
            stack.enter_context(mock.patch.object(main_view_module.config, "CanWaifu2x", False))
            stack.enter_context(mock.patch.object(main_view_module.config, "CloseWaifu2x", True))
            MainView.Init(stub)

    def _assert_only_config_request(self):
        self.assertEqual(len(self.requests), 1)
        request, callBack = self.requests[0]
        self.assertIsInstance(request, req.CheckUpdateConfigReq)
        self.assertEqual(callBack, self.helpView.InitUpdateConfigBack)
        urls = [request.url] + list(request.resetUrl)
        self.assertTrue(urls)
        for url in urls:
            self.assertIn("/config.txt?", url)
            self.assertNotIn("version.txt", url)
            self.assertNotIn("version_pre.txt", url)
        self.assertTrue(request.url.startswith(config.AppUrl))

    def test_legacy_isupdate_one_startup_only_requests_config_txt(self):
        self.write_config({"GeneraSetting/IsUpdate": 1, "Other/IsPreUpdate": 1})
        Setting.InitLoadSetting()
        self.assertFalse(hasattr(Setting, "IsUpdate"))
        self.assertFalse(hasattr(Setting, "IsPreUpdate"))
        # 故意挂一个旧入口陷阱：若启动路径仍调用 InitUpdate，这里立刻暴露。
        trap = mock.MagicMock()
        self.helpView.InitUpdate = trap
        stub = self._makeStub()
        with mock.patch.object(self.helpView, "Init", wraps=self.helpView.Init) as initSpy, \
                mock.patch.object(self.helpView, "InitUpdateConfig",
                                  wraps=self.helpView.InitUpdateConfig) as configSpy:
            self._runInit(stub)
        initSpy.assert_called_once_with()
        configSpy.assert_called_once_with()
        trap.assert_not_called()
        self._assert_only_config_request()
        stub.mcpHost.AutoStart.assert_called_once_with()

    def test_default_config_startup_only_requests_config_txt(self):
        stub = self._makeStub()
        with mock.patch.object(self.helpView, "InitUpdateConfig",
                               wraps=self.helpView.InitUpdateConfig) as configSpy:
            self._runInit(stub)
        configSpy.assert_called_once_with()
        self._assert_only_config_request()

    def test_main_init_source_has_no_update_check_call_or_setting(self):
        src = inspect.getsource(MainView.Init)
        self.assertNotIn("InitUpdate", src)
        self.assertNotIn("IsUpdate", src)
        self.assertIn("self.helpView.Init()", src)
        tree = ast.parse(textwrap.dedent(src))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                self.assertNotIn(node.attr, ("InitUpdate", "StartUpdate", "IsUpdate", "IsPreUpdate"))
        moduleSrc = inspect.getsource(main_view_module)
        self.assertNotIn("InitUpdate", moduleSrc)
        self.assertNotIn("IsUpdate", moduleSrc)


# =========================================================================
# 4. SettingView：设置页没有「启动时检查更新」开关
# =========================================================================

class SettingViewUpdateOptionRemovedTest(TempConfigCase):
    def setUp(self):
        super().setUp()
        self.view = SettingView()

    def tearDown(self):
        try:
            self.view.close()
            self.view.deleteLater()
        except Exception:
            pass
        QCoreApplication.processEvents()
        super().tearDown()

    def test_no_check_update_checkbox_or_section(self):
        view = self.view
        for attr in ("checkBox_IsUpdate", "label_update", "frame_1"):
            self.assertFalse(hasattr(view, attr), attr)
        self.assertIsNone(view.findChild(QCheckBox, "checkBox_IsUpdate"))
        self.assertIsNone(view.findChild(QWidget, "frame_1"))
        texts = [box.text() for box in view.findChildren(QCheckBox)]
        self.assertFalse(any("检查更新" in text for text in texts), texts)
        self.assertFalse(any("启动时检查更新" in text for text in texts), texts)
        # 其它设置项保持完好（构造函数本身也会走 _CreateSettingBindings）
        for attr in ("saveNameWithJMBox", "closeAskBox", "mcpEnableBox", "epubAutoBox"):
            self.assertTrue(hasattr(view, attr), attr)

    def test_setting_bindings_no_longer_reference_is_update(self):
        src = inspect.getsource(SettingView._CreateSettingBindings)
        self.assertNotIn("IsUpdate", src)
        self.assertNotIn("checkBox_IsUpdate", src)
        names = [getattr(getattr(binding, "setting", None), "name", "")
                 for binding in self.view._settingBindings]
        self.assertNotIn("IsUpdate", names)
        self.assertNotIn("IsPreUpdate", names)
        self.assertGreater(len(names), 0)
        # 无需重启即可保存的即时生效设置不再会写 isupdate 键
        self.view.InitSetting()


# =========================================================================
# 5. 全仓源码审计：无可达版本检查路径，config.txt 配置链路保留
# =========================================================================

def iter_python_files():
    for dirpath, dirnames, filenames in os.walk(SRC):
        dirnames[:] = [d for d in dirnames if d != "__pycache__"]
        for name in sorted(filenames):
            if name.endswith(".py"):
                yield os.path.join(dirpath, name)


def docstring_node_ids(tree):
    result = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", None) or []
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                result.add(id(body[0].value))
    return result


class SourceAuditUpdateDisabledTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sources = {}
        for path in iter_python_files():
            with io.open(path, "r", encoding="utf-8") as f:
                text = f.read()
            rel = os.path.relpath(path, ROOT)
            cls.sources[rel] = (text, ast.parse(text, filename=path))

    def test_no_version_check_urls_in_code_strings(self):
        offenders = []
        for rel, (text, tree) in self.sources.items():
            docstrings = docstring_node_ids(tree)
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                        and id(node) not in docstrings:
                    if "version.txt" in node.value or "version_pre.txt" in node.value \
                            or "JMComic/version" in node.value:
                        offenders.append((rel, node.lineno, node.value[:120]))
        self.assertEqual(offenders, [], "源码字符串中不应再有版本检查 URL")

    def test_no_update_check_symbols_in_source_ast(self):
        forbidden = {
            "IsUpdate", "IsPreUpdate", "InitUpdate", "StartUpdate", "InitUpdateBack",
            "InitUpdateInfoBack", "CheckUpdateReq", "CheckUpdateInfoReq", "verCheck",
            "preCheckBox", "checkBox_IsUpdate", "updateWidget", "updateButton",
            "updateLabel", "HaveUpdate", "CheckUpdateAndUp",
        }
        offenders = []
        for rel, (text, tree) in self.sources.items():
            for node in ast.walk(tree):
                name = None
                if isinstance(node, ast.Attribute):
                    name = node.attr
                elif isinstance(node, ast.Name):
                    name = node.id
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    name = node.name
                elif isinstance(node, ast.arg):
                    name = node.arg
                if name in forbidden:
                    offenders.append((rel, getattr(node, "lineno", "?"), name))
        self.assertEqual(offenders, [], "src 中不应再有检查更新的可执行符号")

    def test_removed_request_classes_and_handlers(self):
        import server.user_handler as user_handler
        for name in ("CheckUpdateReq", "CheckUpdateInfoReq"):
            self.assertFalse(hasattr(req, name), name)
            self.assertNotIn(name, Server().handler)
        self.assertTrue(hasattr(req, "CheckUpdateConfigReq"))
        self.assertIn("CheckUpdateConfigReq", Server().handler)
        self.assertFalse(hasattr(user_handler, "CheckUpdateHandler"))
        self.assertFalse(hasattr(user_handler, "CheckUpdateInfoHandler"))
        self.assertTrue(callable(getattr(user_handler, "CheckUpdateConfigHandler", None)))

    def test_config_update_pipeline_is_preserved(self):
        helpInitSrc = inspect.getsource(HelpView.Init)
        self.assertIn("self.InitUpdateConfig()", helpInitSrc)
        helpInitTree = ast.parse(textwrap.dedent(helpInitSrc))
        calls = [node for node in ast.walk(helpInitTree)
                 if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                 and node.func.attr == "InitUpdateConfig"]
        self.assertEqual(len(calls), 1)
        self.assertIn("CheckUpdateConfigReq", inspect.getsource(HelpView.InitUpdateConfig))
        self.assertIn("config.txt", inspect.getsource(req.CheckUpdateConfigReq))

        mainInitSrc = inspect.getsource(MainView.Init)
        self.assertIn("self.helpView.Init()", mainInitSrc)
        mainInitTree = ast.parse(textwrap.dedent(mainInitSrc))
        helpInitCalls = [node for node in ast.walk(mainInitTree)
                         if isinstance(node, ast.Call)
                         and isinstance(node.func, ast.Attribute)
                         and node.func.attr == "Init"
                         and isinstance(node.func.value, ast.Attribute)
                         and node.func.value.attr == "helpView"]
        self.assertEqual(len(helpInitCalls), 1)
        self.assertIn("self.InitUpdateConfig()", inspect.getsource(HelpView.Init))
        # 配置拉取改用配置专属状态文案，不再复用「检查更新 / 已是最新」等版本检查文案
        self.assertTrue(hasattr(Str, "UpdateConfigIng"))
        self.assertTrue(hasattr(Str, "UpdateConfigSuc"))
        self.assertFalse(hasattr(Str, "CheckUp"))
        self.assertFalse(hasattr(Str, "AlreadyUpdate"))
        # 不再有仅用于「前往更新」提示的文案
        self.assertFalse(hasattr(Str, "CheckUpdateAndUp"))
        self.assertFalse(hasattr(Str, "HaveUpdate"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
