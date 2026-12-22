# -*- coding: utf-8 -*-
"""R5 前置：Windows 安装版（PyInstaller frozen）独立用户数据目录测试。

覆盖：frozen Windows 切到 %LOCALAPPDATA%\\JMComic-qt-moonly、缺/空 LOCALAPPDATA
回退 ~\\AppData\\Local、非 frozen 与非 Windows 不触发、目录自动创建与已有数据保留、
cwd 可恢复，以及 start.py 在 Setting.Init/InitLoadSetting 之前完成接线。
所有目录操作都在临时目录中进行，不读写真实用户数据目录。
"""
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import ExitStack
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from config.setting import Setting

DATA_ROOT_NAME = "JMComic-qt-moonly"


def normPath(path):
    """按 Windows 语义归一化绝对路径（大小写、分隔符）。"""
    return os.path.normcase(os.path.abspath(path))


class WindowsDataDirTest(unittest.TestCase):
    def setUp(self):
        self.origCwd = os.getcwd()
        self.tmpDir = tempfile.mkdtemp(prefix="jm-r5-data-")
        self.addCleanup(shutil.rmtree, self.tmpDir, ignore_errors=True)
        self.addCleanup(os.chdir, self.origCwd)
        self.cwd = os.path.join(self.tmpDir, "cwd")
        os.makedirs(self.cwd)
        os.chdir(self.cwd)
        self.localAppData = os.path.join(self.tmpDir, "LocalAppData")
        self.home = os.path.join(self.tmpDir, "home")
        os.makedirs(self.home)
        self.expectedRoot = os.path.join(self.localAppData, DATA_ROOT_NAME)

    @staticmethod
    def platformPatch(platform="win32", frozen=True):
        """同时 mock sys.platform 与 sys.frozen（退出时自动恢复）。"""
        stack = ExitStack()
        stack.enter_context(mock.patch.object(sys, "platform", platform))
        stack.enter_context(mock.patch.object(sys, "frozen", frozen, create=True))
        return stack

    def test_frozen_windows_switches_to_localappdata_and_creates_root(self):
        self.assertFalse(os.path.exists(self.expectedRoot))
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": self.localAppData}), \
                self.platformPatch("win32", True):
            root = Setting.InitWindowsDataDir()
            self.assertEqual(normPath(root), normPath(self.expectedRoot))
            self.assertTrue(os.path.isdir(self.expectedRoot), "数据根应自动创建")
            self.assertTrue(os.path.samefile(os.getcwd(), self.expectedRoot))
            # Windows 下 data/、logs/ 仍是相对路径，现在都相对新 cwd（数据根）
            self.assertEqual(Setting.GetDataPath(), "data")
            self.assertEqual(Setting.GetLogPath(), "logs")
            self.assertEqual(normPath(Setting.GetDataPath()),
                             normPath(os.path.join(self.expectedRoot, "data")))
            self.assertEqual(normPath(Setting.GetLogPath()),
                             normPath(os.path.join(self.expectedRoot, "logs")))
            self.assertEqual(normPath(Setting.GetConfigPath()),
                             normPath(os.path.join(self.expectedRoot, "data")))
            self.assertEqual(normPath(Setting.GetStatePath()),
                             normPath(os.path.join(self.expectedRoot, "data")))

    def test_frozen_windows_existing_data_is_preserved_and_idempotent(self):
        dataDir = os.path.join(self.expectedRoot, "data")
        os.makedirs(dataDir)
        configFile = os.path.join(dataDir, "config.ini")
        with open(configFile, "w", encoding="utf-8") as fh:
            fh.write("[Other]\nUserId=keep-me\n")
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": self.localAppData}), \
                self.platformPatch():
            first = Setting.InitWindowsDataDir()
            second = Setting.InitWindowsDataDir()
            self.assertEqual(normPath(first), normPath(self.expectedRoot))
            self.assertEqual(normPath(second), normPath(self.expectedRoot))
            self.assertTrue(os.path.samefile(os.getcwd(), self.expectedRoot))
            with open(configFile, "r", encoding="utf-8") as fh:
                self.assertEqual(fh.read(), "[Other]\nUserId=keep-me\n")
            self.assertTrue(os.path.isdir(dataDir))

    def test_missing_localappdata_falls_back_to_home_appdata_local(self):
        fallbackRoot = os.path.join(self.home, "AppData", "Local", DATA_ROOT_NAME)
        with mock.patch.dict(os.environ, {}):
            os.environ.pop("LOCALAPPDATA", None)
            with mock.patch.object(os.path, "expanduser", return_value=self.home), \
                    self.platformPatch():
                root = Setting.InitWindowsDataDir()
                self.assertEqual(normPath(root), normPath(fallbackRoot))
                self.assertTrue(os.path.isdir(fallbackRoot), "回退目录应自动创建")
                self.assertTrue(os.path.samefile(os.getcwd(), fallbackRoot))

    def test_empty_localappdata_falls_back_to_home_appdata_local(self):
        fallbackRoot = os.path.join(self.home, "AppData", "Local", DATA_ROOT_NAME)
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": ""}), \
                mock.patch.object(os.path, "expanduser", return_value=self.home), \
                self.platformPatch():
            root = Setting.InitWindowsDataDir()
            self.assertEqual(normPath(root), normPath(fallbackRoot))
            self.assertTrue(os.path.isdir(fallbackRoot))
            self.assertTrue(os.path.samefile(os.getcwd(), fallbackRoot))

    def test_not_frozen_does_not_trigger(self):
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": self.localAppData}), \
                self.platformPatch("win32", False):
            root = Setting.InitWindowsDataDir()
            self.assertIsNone(root)
            self.assertTrue(os.path.samefile(os.getcwd(), self.cwd))
            self.assertFalse(os.path.exists(self.expectedRoot))
            # 源码运行保持现状：data/logs 仍相对当前 cwd
            self.assertEqual(Setting.GetDataPath(), "data")
            self.assertEqual(Setting.GetLogPath(), "logs")
            self.assertEqual(normPath(Setting.GetDataPath()),
                             normPath(os.path.join(self.cwd, "data")))

    def test_frozen_non_windows_does_not_trigger(self):
        for platform in ("linux", "darwin"):
            with self.subTest(platform=platform):
                with mock.patch.dict(os.environ, {"LOCALAPPDATA": self.localAppData}), \
                        self.platformPatch(platform, True):
                    root = Setting.InitWindowsDataDir()
                    self.assertIsNone(root)
                    self.assertTrue(os.path.samefile(os.getcwd(), self.cwd))
                    self.assertFalse(os.path.exists(self.expectedRoot))
                    self.assertNotEqual(Setting.GetDataPath(), "data")

    def test_setting_init_creates_data_under_root(self):
        self.assertFalse(os.path.exists(os.path.join(self.cwd, "data")))
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": self.localAppData}), \
                self.platformPatch(), \
                mock.patch.object(Setting.SavePath, "_value", ""):
            Setting.InitWindowsDataDir()
            Setting.Init()
            dataDir = os.path.join(self.expectedRoot, "data")
            self.assertTrue(os.path.isdir(dataDir), "Setting.Init 应把 data/ 建在数据根下")
            self.assertFalse(os.path.exists(os.path.join(self.cwd, "data")),
                             "原 cwd 下不应再生成 data/")
            self.assertEqual(normPath(os.path.join(Setting.GetConfigPath(), "config.ini")),
                             normPath(os.path.join(dataDir, "config.ini")))

    def test_cwd_can_be_restored(self):
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": self.localAppData}), \
                self.platformPatch():
            Setting.InitWindowsDataDir()
            self.assertTrue(os.path.samefile(os.getcwd(), self.expectedRoot))
            os.chdir(self.origCwd)
            self.assertTrue(os.path.samefile(os.getcwd(), self.origCwd))
        self.assertTrue(os.path.samefile(os.getcwd(), self.origCwd))
        self.assertTrue(os.path.isdir(self.expectedRoot))

    def test_get_windows_data_dir_is_pure(self):
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": self.localAppData}):
            self.assertEqual(normPath(Setting.GetWindowsDataDir()), normPath(self.expectedRoot))
        self.assertFalse(os.path.exists(self.expectedRoot))
        self.assertTrue(os.path.samefile(os.getcwd(), self.cwd))

    def test_start_py_calls_helper_before_setting_init(self):
        startPath = os.path.join(SRC, "start.py")
        with open(startPath, "r", encoding="utf-8") as fh:
            source = fh.read()
        mainIndex = source.index('if __name__ == "__main__":')
        freezeIndex = source.index("multiprocessing.freeze_support()", mainIndex)
        showErrorIndex = source.index("from qt_error import showError", mainIndex)
        switchIndex = source.index("Setting.InitWindowsDataDir()", mainIndex)
        initIndex = source.index("Setting.Init()", mainIndex)
        loadIndex = source.index("Setting.InitLoadSetting()", mainIndex)
        self.assertLess(freezeIndex, switchIndex)
        # 先完成 Qt 错误框等导入再切换，失败时 except 才能 showError；且必须在 Setting.Init 之前
        self.assertLess(showErrorIndex, switchIndex)
        self.assertLess(switchIndex, initIndex)
        self.assertLess(initIndex, loadIndex)


if __name__ == "__main__":
    unittest.main()
