# -*- coding: utf-8 -*-
"""R2 回归测试：下载书名目录 / NAS 命名可选加 JM 号（默认开启）。

只使用标准库 unittest + 仓库已有 PySide6；全离线、临时目录，不读写真实配置/下载目录。
运行（仓库根目录）：
    $env:QT_QPA_PLATFORM='offscreen'; .\.venv\Scripts\python.exe -m unittest discover -s tests -v
"""
import logging
import os
import shutil
import sys
import tempfile
import time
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
from PySide6.QtWidgets import QApplication, QCheckBox

APP = QApplication.instance() or QApplication([])

# 测试里会刻意触发非法配置/异常路径的日志；挂空 handler 避免刷屏（不影响行为）
logging.getLogger().addHandler(logging.NullHandler())

from config import config
from config.setting import Setting
from qt_owner import QtOwner
from task.task_local import TaskLocal
from tools.status import Status
from tools.str import Str
from tools.tool import ToolUtil
from view.download.download_item import (
    BuildBookDirName,
    DownloadEpsItem,
    DownloadItem,
    SaveNameType,
)
from view.nas.nas_item import NasInfoItem, NasUploadItem
from view.setting.setting_view import SettingView

Str.Reload()


def reset_setting_value(setting):
    """把被测试改过的全局 SettingValue 恢复为默认，避免用例之间互相影响。"""
    setting._value = setting.defaultV
    setting.setV = setting.defaultV
    setting.autoValue = 0


class TempConfigCase(unittest.TestCase):
    """把 Setting.GetConfigPath 指到临时目录，绝不读写真实 config.ini。"""

    TOUCHED_SETTINGS = (Setting.SaveNameWithJM, Setting.SaveNameType, Setting.SavePath)

    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-r2-test-")
        self._cfgPatcher = mock.patch.object(Setting, "GetConfigPath", return_value=self.tmpDir)
        self._cfgPatcher.start()
        Setting.InitLoadSetting()
        Str.Reload()

    def tearDown(self):
        self._cfgPatcher.stop()
        for setting in self.TOUCHED_SETTINGS:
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


class BuildBookDirNameTest(unittest.TestCase):
    """模块级纯函数 BuildBookDirName：3 种 SaveNameType × 有/无作者 × 开/关 JM。"""

    @staticmethod
    def legacy_name(title, author, bookId, saveNameType):
        """R2 之前 GetDownloadPath 的旧命名规则（独立重写用于逐字比对）。"""
        safeTitle = ToolUtil.GetCanSaveName(title) or str(bookId)
        safeAuthor = ToolUtil.GetCanSaveName(author) if author else ""
        if saveNameType == SaveNameType.AuthorAndTitle:
            if safeAuthor:
                return ToolUtil.GetCanSaveName("[{}]".format(author) + title) or safeTitle
            return safeTitle
        if saveNameType == SaveNameType.AuthorDir:
            if safeAuthor:
                return os.path.join(safeAuthor, safeTitle)
            return os.path.join("default", safeTitle)
        return safeTitle

    def test_jm_prefix_exact_matrix(self):
        cases = [
            (SaveNameType.Default, "作者", "[JM422866] 作品名"),
            (SaveNameType.AuthorAndTitle, "作者", "[JM422866] [作者]作品名"),
            (SaveNameType.AuthorAndTitle, "", "[JM422866] 作品名"),
            (SaveNameType.AuthorDir, "作者", os.path.join("作者", "[JM422866] 作品名")),
            (SaveNameType.AuthorDir, "", os.path.join("default", "[JM422866] 作品名")),
        ]
        for mode, author, expected in cases:
            with self.subTest(mode=mode, author=author):
                self.assertEqual(BuildBookDirName("作品名", author, "422866", mode, True), expected)

    def test_disabled_output_matches_legacy_matrix(self):
        titles = ["作品名", "书:名?*", "  .书名.  ", "长" * 120, "", "???",
                  "original 书名", "[JM999] 书名", "a\tb\nc"]
        authors = ["", "作者", "作:者?", "???", "作者&作者"]
        for title in titles:
            for author in authors:
                for mode in (SaveNameType.Default, SaveNameType.AuthorAndTitle, SaveNameType.AuthorDir):
                    with self.subTest(title=title[:20], author=author, mode=mode):
                        self.assertEqual(BuildBookDirName(title, author, "77", mode, False),
                                         self.legacy_name(title, author, "77", mode))

    def test_with_jm_disabled_paths_stay_exact(self):
        self.assertEqual(BuildBookDirName("作品名", "作者", "42", 0, False), "作品名")
        self.assertEqual(BuildBookDirName("作品名", "作者", "42", 1, False), "[作者]作品名")
        self.assertEqual(BuildBookDirName("作品名", "", "42", 1, False), "作品名")
        self.assertEqual(BuildBookDirName("作品名", "作者", "42", 2, False),
                         os.path.join("作者", "作品名"))
        self.assertEqual(BuildBookDirName("作品名", "", "42", 2, False),
                         os.path.join("default", "作品名"))

    def test_illegal_characters_removed_but_jm_prefix_kept(self):
        self.assertEqual(BuildBookDirName('书:名?*"/\\', "作者", "8", SaveNameType.Default, True),
                         "[JM8] 书名")
        self.assertEqual(BuildBookDirName("书:名?*", "作:者?", "8", SaveNameType.AuthorAndTitle, True),
                         "[JM8] [作者]书名")
        self.assertEqual(BuildBookDirName("书:名?*", "作:者?", "8", SaveNameType.AuthorDir, True),
                         os.path.join("作者", "[JM8] 书名"))
        # 非法字符清洗后为空的回退：有 JM 前缀时前缀保留
        self.assertEqual(BuildBookDirName("???", "???", "8", SaveNameType.Default, True), "[JM8]")
        self.assertEqual(BuildBookDirName("???", "???", "8", SaveNameType.AuthorDir, True),
                         os.path.join("default", "[JM8]"))

    def test_long_title_truncates_to_83_but_keeps_jm_prefix(self):
        title = "长" * 120
        prefix = "[JM422866] "
        out0 = BuildBookDirName(title, "作者", "422866", SaveNameType.Default, True)
        self.assertEqual(out0, ToolUtil.GetCanSaveName(prefix + title))
        self.assertEqual(out0, prefix + "长" * 72)  # 11 + 72 = 83
        self.assertEqual(len(out0), 83)
        self.assertTrue(out0.startswith(prefix))

        out1 = BuildBookDirName(title, "作者", "422866", SaveNameType.AuthorAndTitle, True)
        self.assertEqual(out1, ToolUtil.GetCanSaveName(prefix + "[作者]" + title))
        self.assertTrue(out1.startswith(prefix + "[作者]"))
        self.assertEqual(len(out1), 83)

        out2 = BuildBookDirName(title, "作者", "422866", SaveNameType.AuthorDir, True)
        self.assertEqual(out2, os.path.join("作者", ToolUtil.GetCanSaveName(prefix + title)))
        self.assertTrue(os.path.split(out2)[1].startswith(prefix))
        self.assertLessEqual(len(os.path.split(out2)[1]), 83)

        # 关闭时仍是旧的 83 字符截断
        old = BuildBookDirName(title, "作者", "422866", SaveNameType.Default, False)
        self.assertEqual(old, "长" * 83)
        self.assertEqual(len(old), 83)

    def test_empty_title_falls_back_to_book_id(self):
        for mode in (SaveNameType.Default, SaveNameType.AuthorAndTitle, SaveNameType.AuthorDir):
            for author in ("", "作者"):
                with self.subTest(mode=mode, author=author):
                    self.assertEqual(BuildBookDirName("", author, "123", mode, False),
                                     self.legacy_name("", author, "123", mode))
        self.assertEqual(BuildBookDirName("", "", "123", SaveNameType.Default, False), "123")
        self.assertEqual(BuildBookDirName("", "", "123", SaveNameType.AuthorAndTitle, False), "123")
        self.assertEqual(BuildBookDirName("", "", "123", SaveNameType.AuthorDir, False),
                         os.path.join("default", "123"))
        self.assertEqual(BuildBookDirName("???", "", "123", SaveNameType.Default, False), "123")

        # 开启 JM 后先拼前缀再 GetCanSaveName：前缀本身就是非空书名，不再退化成裸 bookId
        self.assertEqual(BuildBookDirName("", "", "123", SaveNameType.Default, True), "[JM123]")
        self.assertEqual(BuildBookDirName("", "", "123", SaveNameType.AuthorAndTitle, True), "[JM123]")
        self.assertEqual(BuildBookDirName("", "作者", "123", SaveNameType.AuthorAndTitle, True),
                         "[JM123] [作者]")
        self.assertEqual(BuildBookDirName("", "", "123", SaveNameType.AuthorDir, True),
                         os.path.join("default", "[JM123]"))


class DownloadPathTest(TempConfigCase):
    """DownloadItem.GetDownloadPath / GetConvertPath：新路径、旧记录与 original 书名回归。"""

    def setUp(self):
        super().setUp()
        self.base = os.path.join(self.tmpDir, "downloads")
        Setting.SavePath.SetValue(self.base)

    def make_item(self, title="作品名", author="作者", bookId="422866",
                  epsTitle="第1话", epsId=101, picCnt=3, curPreDownloadIndex=0,
                  savePath="", convertPath=""):
        item = DownloadItem()
        item.bookId = bookId
        item.title = title
        item.author = author
        item.savePath = savePath
        item.convertPath = convertPath
        eps = DownloadEpsItem()
        eps.bookId = bookId
        eps.epsId = epsId
        eps.epsTitle = epsTitle
        eps.picCnt = picCnt
        eps.curPreDownloadIndex = curPreDownloadIndex
        eps.curPreConvertId = 0
        item.epsIds = [epsId]
        item.epsInfo = {epsId: eps}
        item.curDownloadEpsId = epsId
        return item

    def test_new_item_paths_3_modes_with_and_without_jm(self):
        for mode in (SaveNameType.Default, SaveNameType.AuthorAndTitle, SaveNameType.AuthorDir):
            for withJM in (0, 1):
                with self.subTest(mode=mode, withJM=withJM):
                    Setting.SaveNameType.SetValue(mode)
                    Setting.SaveNameWithJM.SetValue(withJM)
                    item = self.make_item(curPreDownloadIndex=2)
                    got = item.GetDownloadPath()
                    expectedDir = BuildBookDirName("作品名", "作者", "422866", mode, bool(withJM))
                    expectedBook = os.path.join(self.base, config.SavePathDir, expectedDir)
                    self.assertEqual(item.savePath, os.path.join(expectedBook, "original"))
                    self.assertEqual(item.convertPath, os.path.join(expectedBook, "waifu2x"))
                    self.assertEqual(got, (101, 2, os.path.join(expectedBook, "original", "第1话", "0003"), False))
                    # 关闭时必须是旧目录名；开启时是 [JM422866] 前缀版本
                    if not withJM:
                        legacy = {0: "作品名", 1: "[作者]作品名", 2: os.path.join("作者", "作品名")}[mode]
                        self.assertEqual(expectedDir, legacy)
                    else:
                        prefixed = {0: "[JM422866] 作品名", 1: "[JM422866] [作者]作品名",
                                    2: os.path.join("作者", "[JM422866] 作品名")}[mode]
                        self.assertEqual(expectedDir, prefixed)

    def test_author_dir_defaults_and_author_and_title_without_author(self):
        for withJM in (0, 1):
            with self.subTest(withJM=withJM):
                Setting.SaveNameType.SetValue(SaveNameType.AuthorDir)
                Setting.SaveNameWithJM.SetValue(withJM)
                item = self.make_item(author="")
                item.GetDownloadPath()
                bookDir = "[JM422866] 作品名" if withJM else "作品名"
                expectedBook = os.path.join(self.base, config.SavePathDir, "default", bookDir)
                self.assertEqual(item.savePath, os.path.join(expectedBook, "original"))
                self.assertEqual(item.convertPath, os.path.join(expectedBook, "waifu2x"))

                Setting.SaveNameType.SetValue(SaveNameType.AuthorAndTitle)
                item = self.make_item(author="")
                item.GetDownloadPath()
                expectedBook = os.path.join(self.base, config.SavePathDir, bookDir)
                self.assertEqual(item.savePath, os.path.join(expectedBook, "original"))
                self.assertEqual(item.convertPath, os.path.join(expectedBook, "waifu2x"))

    def test_existing_save_path_not_rebuilt_and_convert_derived_from_dirname(self):
        oldBook = os.path.join(self.base, config.SavePathDir, "旧 original 书名")
        oldSave = os.path.join(oldBook, "original")
        Setting.SaveNameType.SetValue(SaveNameType.AuthorDir)
        Setting.SaveNameWithJM.SetValue(1)
        item = self.make_item(savePath=oldSave, convertPath="")
        got = item.GetDownloadPath()
        self.assertEqual(item.savePath, oldSave)
        self.assertEqual(item.convertPath, os.path.join(oldBook, "waifu2x"))
        self.assertNotIn("[JM", item.convertPath)
        self.assertEqual(got[2], os.path.join(oldSave, "第1话", "0001"))
        # 再次调用不会重算/切换开关后也不变
        Setting.SaveNameWithJM.SetValue(0)
        Setting.SaveNameType.SetValue(SaveNameType.Default)
        item.GetDownloadPath()
        self.assertEqual(item.savePath, oldSave)
        self.assertEqual(item.convertPath, os.path.join(oldBook, "waifu2x"))
        # 即使当前 SavePath 为空，已有 savePath 的旧记录也按父目录推导，而不是留空/按新开关重拼
        Setting.SavePath.SetValue("")
        item2 = self.make_item(savePath=oldSave, convertPath="")
        item2.GetDownloadPath()
        self.assertEqual(item2.savePath, oldSave)
        self.assertEqual(item2.convertPath, os.path.join(oldBook, "waifu2x"))

    def test_existing_both_paths_are_not_overwritten(self):
        Setting.SaveNameType.SetValue(SaveNameType.AuthorDir)
        Setting.SaveNameWithJM.SetValue(1)
        oldSave = os.path.join(self.base, config.SavePathDir, "老目录", "original")
        oldConv = os.path.join(self.base, config.SavePathDir, "老目录", "waifu2x_custom")
        item = self.make_item(savePath=oldSave, convertPath=oldConv)
        got = item.GetDownloadPath()
        self.assertEqual(item.savePath, oldSave)
        self.assertEqual(item.convertPath, oldConv)
        self.assertEqual(got[2], os.path.join(oldSave, "第1话", "0001"))

    def test_get_convert_path_fallback_uses_dirname_not_replace(self):
        title = "original 原版 original"
        oldBook = os.path.join(self.base, config.SavePathDir, "原original书名")
        oldSave = os.path.join(oldBook, "original")
        oldWrong = oldSave.replace("original", "waifu2x")  # 旧实现会误替换书名里的 original
        Setting.SaveNameWithJM.SetValue(1)
        item = self.make_item(title=title, savePath=oldSave, convertPath="")
        item.epsInfo[101].curPreConvertId = 1
        loadPath, outPath = item.GetConvertPath()
        self.assertEqual(item.convertPath, os.path.join(oldBook, "waifu2x"))
        self.assertNotEqual(item.convertPath, oldWrong)
        self.assertIn("原original书名", item.convertPath)
        self.assertEqual(loadPath, os.path.join(oldSave, "第1话", "0002"))
        self.assertEqual(outPath, os.path.join(item.convertPath, "第1话", "0002"))

        # 已有 convertPath 时不覆盖
        customConv = os.path.join(oldBook, "waifu2x_custom")
        item3 = self.make_item(title=title, savePath=oldSave, convertPath=customConv)
        item3.GetConvertPath()
        self.assertEqual(item3.convertPath, customConv)

        # SavePath 当前为空也能基于 savePath 推导（旧记录读取场景）
        Setting.SavePath.SetValue("")
        item2 = self.make_item(title=title, savePath=oldSave, convertPath="")
        item2.GetConvertPath()
        self.assertEqual(item2.convertPath, os.path.join(oldBook, "waifu2x"))
        self.assertNotEqual(item2.convertPath, oldWrong)


class SaveNameWithJMSettingTest(TempConfigCase):
    """Setting.SaveNameWithJM：默认 1=开、旧配置无 key 默认开、持久化与非法值回退。"""

    def test_default_is_on_and_unbounded(self):
        setting = Setting.SaveNameWithJM
        self.assertEqual(setting.tag, "DownloadSetting")
        self.assertEqual(setting.defaultV, 1)
        self.assertEqual(setting.value, 1)
        self.assertEqual(setting.setV, 1)
        self.assertFalse(setting.isNeedReset)
        self.assertIsNone(setting.minV)  # 按约定不加 minV/maxV 边界
        self.assertIsNone(setting.maxV)

    def test_legacy_config_without_key_defaults_to_one(self):
        self.write_config({"DownloadSetting/SaveNameType": "2", "DownloadSetting/MemCacheSize": "128"})
        Setting.InitLoadSetting()
        self.assertEqual(Setting.SaveNameWithJM.value, 1)
        self.assertEqual(Setting.SaveNameWithJM.setV, 1)
        self.assertEqual(Setting.SaveNameType.value, 2)
        self.assertEqual(Setting.MemCacheSize.value, 128)

    def test_switch_value_persists_and_reloads(self):
        Setting.SaveNameWithJM.SetValue(0)
        self.assertEqual(Setting.SaveNameWithJM.value, 0)
        self.assertEqual(Setting.SaveNameWithJM.setV, 0)
        self.assertEqual(int(self.read_config("DownloadSetting/SaveNameWithJM")), 0)
        Setting.InitLoadSetting()
        self.assertEqual(Setting.SaveNameWithJM.value, 0)

        Setting.SaveNameWithJM.SetValue(1)
        self.assertEqual(int(self.read_config("DownloadSetting/SaveNameWithJM")), 1)
        Setting.InitLoadSetting()
        self.assertEqual(Setting.SaveNameWithJM.value, 1)

        for raw, expected in (("0", 0), ("1", 1), ("abc", 1), ("", 1)):
            with self.subTest(raw=raw):
                self.write_config({"DownloadSetting/SaveNameWithJM": raw})
                Setting.InitLoadSetting()
                self.assertEqual(Setting.SaveNameWithJM.value, expected)
                self.assertEqual(Setting.SaveNameWithJM.setV, expected)


class SettingViewSaveNameWithJMTest(TempConfigCase):
    """设置页 checkbox：在 saveNameButton2 之后、默认勾选、回填、点击保存与持久化。"""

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

    def make_view(self):
        view = SettingView()
        self._views.append(view)
        return view

    @contextmanager
    def _silent_msgs(self):
        with mock.patch.object(QtOwner, "ShowMsgOne", return_value=None) as msg, \
                mock.patch.object(QtOwner, "ShowErrOne", return_value=None) as err:
            yield msg, err

    def test_checkbox_added_after_save_name_button2_and_bound(self):
        view = self.make_view()
        box = view.saveNameWithJMBox
        self.assertIsInstance(box, QCheckBox)
        self.assertEqual(box.text(), "下载目录名带 JM 号（如 [JM422866] 作品名）")
        self.assertIs(box.parent(), view.frame_15)
        idx = view.verticalLayout_19.indexOf(box)
        idx2 = view.verticalLayout_19.indexOf(view.saveNameButton2)
        self.assertGreaterEqual(idx2, 0)
        self.assertEqual(idx, idx2 + 1)
        self.assertGreater(idx, view.verticalLayout_19.indexOf(view.saveNameButton1))
        self.assertGreater(idx, view.verticalLayout_19.indexOf(view.saveNameButton0))
        # R2 时：命名方式 3 项 + 原尾部控件 1 项 + JM 开关 = 5；R3 又在 JM 开关后追加 EPUB 自动导出开关 → 6
        self.assertEqual(view.verticalLayout_19.count(), 6)
        tip = box.toolTip()
        for word in ("JM", "默认", "旧目录", "旧记录", "关闭"):
            self.assertIn(word, tip)
        self.assertIn("[JM422866]", tip)

        # 默认开：checkbox 勾选、Setting=1；SaveNameType 仍默认第一个单选项
        self.assertTrue(box.isChecked())
        self.assertEqual(Setting.SaveNameWithJM.value, 1)
        self.assertEqual(Setting.SaveNameType.value, 0)
        self.assertTrue(view.saveNameButton0.isChecked())
        self.assertFalse(view.saveNameButton1.isChecked())
        self.assertFalse(view.saveNameButton2.isChecked())

        # R1 的 retry 控件仍在且仍绑定
        self.assertTrue(hasattr(view, "infoRetrySpin"))
        self.assertEqual(view.infoRetrySpin.value(), 2)
        self.assertGreaterEqual(view.verticalLayout_4.indexOf(view.infoRetryFrame), 0)

        # 绑定已接入：外部改设置后 InitSetting / 切换语言都会回填 checkbox
        Setting.SaveNameWithJM.SetValue(0)
        view.InitSetting()
        self.assertFalse(box.isChecked())
        Setting.SaveNameWithJM.SetValue(1)
        view.retranslateUi(view)  # 模拟切换语言：retranslateUi → InitSetting → _LoadSettingBindings
        self.assertTrue(box.isChecked())
        self.assertEqual(Setting.SaveNameWithJM.value, 1)

        # SaveNameType 的单选回填不受 checkbox 影响
        Setting.SaveNameType.SetValue(2)
        view.InitSetting()
        self.assertTrue(view.saveNameButton2.isChecked())
        self.assertFalse(view.saveNameButton0.isChecked())
        self.assertFalse(view.saveNameButton1.isChecked())
        self.assertTrue(box.isChecked())

    def test_click_saves_persists_and_survives_reentry_without_breaking_radio(self):
        view = self.make_view()
        view.InitSetting()
        with self._silent_msgs() as (msg, err):
            view.saveNameButton1.click()
        self.assertEqual(Setting.SaveNameType.value, 1)
        self.assertTrue(view.saveNameButton1.isChecked())
        self.assertEqual(err.call_count, 0)

        # 取消勾选：立即写 Setting、持久化；不破坏 SaveNameType 单选
        with self._silent_msgs() as (msg, err):
            view.saveNameWithJMBox.click()
        self.assertFalse(view.saveNameWithJMBox.isChecked())
        self.assertEqual(Setting.SaveNameWithJM.value, 0)
        self.assertEqual(Setting.SaveNameWithJM.setV, 0)
        self.assertEqual(int(self.read_config("DownloadSetting/SaveNameWithJM")), 0)
        self.assertEqual(Setting.SaveNameType.value, 1)
        self.assertEqual(int(self.read_config("DownloadSetting/SaveNameType")), 1)
        self.assertTrue(view.saveNameButton1.isChecked())
        self.assertFalse(view.saveNameButton0.isChecked())
        self.assertFalse(view.saveNameButton2.isChecked())
        self.assertEqual(msg.call_count, 1)
        self.assertEqual(err.call_count, 0)  # 即时生效设置不提示重启

        # 重进设置页（同一实例再次 InitSetting）状态保持
        view.InitSetting()
        self.assertFalse(view.saveNameWithJMBox.isChecked())
        self.assertTrue(view.saveNameButton1.isChecked())

        # 模拟重启：重新读取 config.ini，新实例初始化即回填正确
        Setting.InitLoadSetting()
        self.assertEqual(Setting.SaveNameWithJM.value, 0)
        self.assertEqual(Setting.SaveNameType.value, 1)
        view2 = self.make_view()
        self.assertFalse(view2.saveNameWithJMBox.isChecked())
        view2.InitSetting()
        self.assertFalse(view2.saveNameWithJMBox.isChecked())
        self.assertTrue(view2.saveNameButton1.isChecked())

        # 再勾上：写 Setting=1 并持久化；单选仍不变
        with self._silent_msgs() as (msg, err):
            view2.saveNameWithJMBox.click()
        self.assertTrue(view2.saveNameWithJMBox.isChecked())
        self.assertEqual(Setting.SaveNameWithJM.value, 1)
        self.assertEqual(int(self.read_config("DownloadSetting/SaveNameWithJM")), 1)
        self.assertEqual(Setting.SaveNameType.value, 1)
        self.assertTrue(view2.saveNameButton1.isChecked())

        # 回填（切换语言）不会触发保存/覆盖已保存值
        view2.retranslateUi(view2)
        self.assertTrue(view2.saveNameWithJMBox.isChecked())
        self.assertTrue(view2.saveNameButton1.isChecked())
        self.assertEqual(Setting.SaveNameWithJM.value, 1)
        self.assertEqual(Setting.SaveNameType.value, 1)
        self.assertTrue(hasattr(view2, "infoRetrySpin"))


class NasUploadNamingTest(TempConfigCase):
    """NAS 上传的 bookName（不加作者）/ desPath / desFile / upPath 命名矩阵。"""

    BOOK_ID = "422866"
    TITLE = "作品:名"          # 含非法字符 → 清洗为 作品名
    NAS_PATH = "/nas/books"

    def setUp(self):
        super().setUp()
        self.cacheDir = os.path.join(self.tmpDir, "cache")
        self._cachePatcher = mock.patch.object(Setting, "GetCachePath", return_value=self.cacheDir)
        self._cachePatcher.start()

    def tearDown(self):
        self._cachePatcher.stop()
        super().tearDown()

    def build_download(self, title=None, author="作者", bookId=None):
        title = self.TITLE if title is None else title
        bookId = self.BOOK_ID if bookId is None else bookId
        item = DownloadItem()
        item.bookId = bookId
        item.title = title
        item.author = author
        item.savePath = os.path.join(self.tmpDir, "downloads", "commies", "[JM422866] 作品名", "original")
        item.convertPath = os.path.join(self.tmpDir, "downloads", "commies", "[JM422866] 作品名", "waifu2x")
        item.epsIds = [0, 1, 2]
        item.epsInfo = {}
        for i in item.epsIds:
            eps = DownloadEpsItem()
            eps.bookId = bookId
            eps.epsId = i
            eps.epsTitle = "第{}话".format(i + 1)
            eps.picCnt = 2
            eps.curPreDownloadIndex = 2
            eps.curPreConvertId = 2
            item.epsInfo[i] = eps
        item.curDownloadEpsId = 0
        return item

    def build_nas(self, dir_index=0, compress_index=0, is_waifu2x=0):
        info = NasInfoItem()
        info.nasId = "nas-1"
        info.title = "测试NAS"
        info.path = self.NAS_PATH
        info.dir_index = dir_index
        info.compress_index = compress_index
        info.is_waifu2x = is_waifu2x
        return info

    @staticmethod
    def make_uploader(nasInfo, downloadInfo, curPreUpIndex):
        owner = SimpleNamespace(
            nasView=SimpleNamespace(nasDict={nasInfo.nasId: nasInfo}),
            downloadView=SimpleNamespace(downloadDict={downloadInfo.bookId: downloadInfo}),
        )
        uploader = NasUploadItem()
        uploader.nasId = nasInfo.nasId
        uploader.bookId = downloadInfo.bookId
        uploader.curPreUpIndex = curPreUpIndex
        uploader.epsIds = []
        return owner, uploader

    def test_matrix_dir_index_jm_first_or_other_zip_or_cbz(self):
        for dir_index in (0, 1, 2):
            for withJM in (0, 1):
                for curPreUpIndex in (0, 2):
                    for compress_index in (0, 1):
                        with self.subTest(dir_index=dir_index, withJM=withJM,
                                          curPreUpIndex=curPreUpIndex, compress_index=compress_index):
                            Setting.SaveNameWithJM.SetValue(withJM)
                            # NAS 一直只用 title：即使 SaveNameType=AuthorDir 且 downloadInfo 有作者，也不应带作者目录
                            Setting.SaveNameType.SetValue(SaveNameType.AuthorDir)
                            downloadInfo = self.build_download()
                            nasInfo = self.build_nas(dir_index=dir_index, compress_index=compress_index)
                            owner, uploader = self.make_uploader(nasInfo, downloadInfo, curPreUpIndex)
                            with mock.patch.object(QtOwner, "owner", new_callable=mock.PropertyMock,
                                                   return_value=owner):
                                st, params = uploader.GetNextParams()
                            self.assertEqual(st, Str.CvUpload)
                            self.assertIs(params[0], nasInfo)
                            epsTitle = "第{}话".format(curPreUpIndex + 1)
                            self.assertEqual(params[1], os.path.join(downloadInfo.savePath, epsTitle))

                            if withJM:
                                bookName = ToolUtil.GetCanSaveName("[JM{}] {}".format(self.BOOK_ID, self.TITLE))
                            else:
                                bookName = ToolUtil.GetCanSaveName(self.TITLE)  # 旧命名逐字一致
                            self.assertEqual(bookName, "[JM422866] 作品名" if withJM else "作品名")
                            self.assertNotIn("作者", bookName)
                            desPath = os.path.join(os.path.join(self.cacheDir, "zip"), bookName)

                            if dir_index == 1:
                                expectedUp = self.NAS_PATH + "/" + bookName + "/"
                                expectedDes = os.path.join(desPath, epsTitle + ".zip")
                            else:
                                if dir_index == 0:
                                    expectedUp = self.NAS_PATH + "/"
                                else:
                                    expectedUp = self.NAS_PATH + "/" + time.strftime("%Y-%m-%d") + "/"
                                if curPreUpIndex == 0:
                                    expectedDes = os.path.join(desPath, bookName + ".zip")
                                else:
                                    expectedDes = os.path.join(desPath, "{}_{}.zip".format(bookName, curPreUpIndex + 1))
                            if compress_index == 1:
                                expectedDes = expectedDes.replace(".zip", ".cbz")
                            self.assertEqual(params[2], expectedDes)
                            self.assertEqual(params[3], expectedUp)

    def test_waifu2x_src_dir_uses_convert_path(self):
        Setting.SaveNameWithJM.SetValue(1)
        Setting.SaveNameType.SetValue(SaveNameType.Default)
        downloadInfo = self.build_download()
        nasInfo = self.build_nas(dir_index=0, compress_index=0, is_waifu2x=1)
        owner, uploader = self.make_uploader(nasInfo, downloadInfo, 2)
        with mock.patch.object(QtOwner, "owner", new_callable=mock.PropertyMock, return_value=owner):
            st, params = uploader.GetNextParams()
        self.assertEqual(st, Str.CvUpload)
        self.assertEqual(params[1], os.path.join(downloadInfo.convertPath, "第3话"))
        # 文件名仍遵循开关注入的 bookName
        self.assertEqual(params[2], os.path.join(self.cacheDir, "zip", "[JM422866] 作品名",
                                                 "[JM422866] 作品名_3.zip"))
        self.assertEqual(params[3], self.NAS_PATH + "/")

    def test_jm_off_keeps_legacy_empty_title_behavior(self):
        # 旧 NAS 命名只做 GetCanSaveName(title)，不会像下载书名目录那样回退到 bookId；关闭开关时需逐字保持
        Setting.SaveNameWithJM.SetValue(0)
        downloadInfo = self.build_download(title="???")
        nasInfo = self.build_nas(dir_index=1, compress_index=0)
        owner, uploader = self.make_uploader(nasInfo, downloadInfo, 0)
        with mock.patch.object(QtOwner, "owner", new_callable=mock.PropertyMock, return_value=owner):
            st, params = uploader.GetNextParams()
        self.assertEqual(st, Str.CvUpload)
        oldBookName = ToolUtil.GetCanSaveName("???")
        self.assertEqual(oldBookName, "")
        desPath = os.path.join(os.path.join(self.cacheDir, "zip"), oldBookName)
        self.assertEqual(params[2], os.path.join(desPath, "第1话.zip"))
        self.assertEqual(params[3], self.NAS_PATH + "/" + oldBookName + "/")


class LocalReadJMNameTest(unittest.TestCase):
    """本地阅读：多章节书名取书名目录 basename，保留 [JM...] 前缀（不改生产代码，仅验证）。"""

    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-r2-local-")

    def tearDown(self):
        shutil.rmtree(self.tmpDir, ignore_errors=True)

    def make_book(self, bookName, chapters=("第1话", "第2话")):
        root = os.path.join(self.tmpDir, bookName)
        for chapter in chapters:
            chapterDir = os.path.join(root, chapter)
            os.makedirs(chapterDir, exist_ok=True)
            for picture in ("1.jpg", "2.png"):
                with open(os.path.join(chapterDir, picture), "wb") as fh:
                    fh.write(b"fake-image")
        return root

    def test_multi_chapter_book_title_keeps_jm_prefix(self):
        root = self.make_book("[JM123] 书名")
        # 用 __new__ 创建实例，避免 TaskLocal.__init__ 启动后台线程
        task = TaskLocal.__new__(TaskLocal)
        st, data = task.ParseBookInfoByDirRecursion(root)
        self.assertEqual(st, Status.Ok)
        self.assertEqual(data.title, "[JM123] 书名")
        self.assertEqual([eps.title for eps in data.eps], ["第1话", "第2话"])
        self.assertEqual([eps.picCnt for eps in data.eps], [2, 2])
        self.assertEqual(data.eps[0].file, os.path.join(root, "第1话"))
        self.assertEqual(data.file, root)

    def test_legacy_directory_title_without_prefix_unchanged(self):
        root = self.make_book("书名")
        task = TaskLocal.__new__(TaskLocal)
        st, data = task.ParseBookInfoByDirRecursion(root)
        self.assertEqual(st, Status.Ok)
        self.assertEqual(data.title, "书名")
        self.assertEqual([eps.title for eps in data.eps], ["第1话", "第2话"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
