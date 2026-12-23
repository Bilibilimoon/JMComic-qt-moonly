# -*- coding: utf-8 -*-
"""R11 视图层测试：顶部“全部导出 EPUB / 暂停导出 EPUB”按钮、15 列 EPUB 统计列与排序。

全离线（offscreen + 临时配置目录）：不读写真实 data/ / download.db，不联网。
- 按钮：存在/文案/min 108/位于“暂停转换”之后/点击连到 StartAllEpub、PauseAllEpub；
- 列：15 列 + 4 个新表头；11..14 列文本/数值 sortKey；磁盘事实 + 运行态；
- StartAllEpub：只补缺、overwrite=False、跳过已有、按表行顺序（含隐藏行）、四类提示；
- PauseAllEpub：调 PauseEpubExports + ShowMsg；暂停后 pending 归零/磁盘状态；
- ClickExportEpub：入口 ResumeEpubExports（暂停后恢复），仍 overwrite=True；
- 1020 默认宽度：三复选框 + 六按钮在 topCard 内、≥ minimumWidth、不重叠；
- 真实 TaskEpub 端到端：回调后表格更新；新视图/重启按磁盘既存显示已完成。
"""
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from PIL import Image
from PySide6.QtCore import QCoreApplication, QPoint
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QTableWidgetItem

APP = QApplication.instance() or QApplication([])
DEFAULT_FONT = QFont(APP.font())

from config import config
from config.setting import Setting
from qt_owner import QtOwner
from task.task_epub import TaskEpub
from tools.epub_export import BuildEpubPath, VARIANT_ORIGINAL, VARIANT_WAIFU2X
from tools.status import Status
from tools.str import Str
from tools.tool import ToolUtil
from view.download.download_item import DownloadItem, DownloadEpsItem
from view.download.download_view import (
    DownloadView,
    EPUB_STATE_SORT_PRIORITY,
    EPUB_STATE_TEXT,
    SortableTableItem,
)

THEME_DIR = os.path.join(ROOT, "res", "theme")


def reset_setting_value(setting):
    setting._value = setting.defaultV
    setting.setV = setting.defaultV
    setting.autoValue = 0


def wait_until(predicate, timeout=10.0, step=0.01):
    deadline = time.time() + timeout
    while time.time() < deadline:
        QCoreApplication.processEvents()
        if predicate():
            return True
        time.sleep(step)
    QCoreApplication.processEvents()
    return bool(predicate())


def reset_task_epub():
    """关闭并移除 TaskEpub 单例（真实 TaskEpub 端到端用例清理线程）。"""
    entry = TaskEpub._objs.pop(TaskEpub, None)
    if entry:
        obj = entry.get("obj") if isinstance(entry, dict) else entry
        if obj is not None:
            try:
                obj.Stop()
            except Exception:
                pass
            try:
                obj.thread.join(3)
            except Exception:
                pass
            try:
                obj.taskObj.epubBack.disconnect(obj.HandlerTask)
            except Exception:
                pass


class FakeTaskEpub:
    """替换 task.task_epub.TaskEpub：记录入队调用、模拟 active 去重与暂停/恢复。"""

    def __init__(self):
        self.active = set()
        self.calls = []
        self.nextId = 5000
        self.forceZero = False
        self.pauseCalls = 0
        self.resumeCalls = 0
        self.paused = False

    def IsKeyActive(self, key):
        return key in self.active

    def IsBusy(self):
        return bool(self.active)

    def PauseAll(self):
        self.pauseCalls += 1
        self.paused = True
        count = len(self.active)
        self.active.clear()
        return count

    def Resume(self):
        self.resumeCalls += 1
        self.paused = False

    def AddEpubTask(self, outPath, imagePaths, metadata=None, **kwargs):
        call = {"outPath": outPath, "imagePaths": list(imagePaths), "metadata": metadata}
        call.update(kwargs)
        self.calls.append(call)
        key = kwargs.get("dedupeKey")
        if key is None:
            key = (str(kwargs.get("bookId", "")), kwargs.get("epsId"), kwargs.get("variant", "original"))
        if self.forceZero or key in self.active:
            return 0
        if not kwargs.get("overwrite", True) and os.path.isfile(outPath):
            return 0
        self.active.add(key)
        self.nextId += 1
        return self.nextId


class FakeIndex:
    def __init__(self, row, valid=True):
        self._row = row
        self._valid = valid

    def row(self):
        return self._row

    def isValid(self):
        return self._valid


class FakeItem:
    def __init__(self, text):
        self._text = text

    def text(self):
        return self._text


class FakeTable:
    """只实现 SelectMenu / ClickExportEpub 用到的 tableWidget 接口（右键菜单用例）。"""

    def __init__(self, rows=None, selected=(), clicked=None):
        self.rows = rows or []
        self.selected = list(selected)
        self.clicked = clicked

    def selectedIndexes(self):
        return [FakeIndex(r) for r in self.selected]

    def item(self, row, col):
        cols = self.rows[row]
        return FakeItem(cols[col] if col < len(cols) else "")

    def indexAt(self, pos):
        if self.clicked is None:
            return FakeIndex(0, valid=False)
        return FakeIndex(self.clicked, valid=True)


class FakeMenu:
    instances = []

    def __init__(self, *args, **kwargs):
        self.actions = []
        self.menus = []
        self.execCalled = 0
        FakeMenu.instances.append(self)

    def addAction(self, action):
        self.actions.append(action)
        return action

    def addMenu(self, title):
        sub = FakeMenu()
        self.menus.append((title, sub))
        self.actions.append(sub)
        return sub

    def exec_(self, *args, **kwargs):
        self.execCalled += 1
        return None

    def actionTexts(self):
        return [a.text() for a in self.actions if hasattr(a, "text")]

    def findAction(self, text):
        for action in self.actions:
            if hasattr(action, "text") and action.text() == text:
                return action
        return None


class UiTestBase(unittest.TestCase):
    """真实 DownloadView（offscreen）+ 临时配置目录；TaskEpub 不在此层 patch。"""

    TOUCHED_SETTINGS = (
        Setting.EpubAutoAfterDownload, Setting.SaveNameWithJM, Setting.SaveNameType,
        Setting.SavePath, Setting.DownloadAuto, Setting.IsReDownload, Setting.IsSkipPic,
        Setting.FontName, Setting.FontSize, Setting.FontStyle,
    )

    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-r11-ui-")
        self._cfgPatcher = mock.patch.object(Setting, "GetConfigPath", return_value=self.tmpDir)
        self._cfgPatcher.start()
        APP.setStyleSheet("")
        APP.setFont(QFont(DEFAULT_FONT))
        QCoreApplication.processEvents()
        Setting.InitLoadSetting()
        Str.Reload()
        self._oldCanWaifu2x = getattr(config, "CanWaifu2x", True)
        config.CanWaifu2x = False
        self._views = []
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        for view in list(self._views):
            self._closeView(view)
        APP.setStyleSheet("")
        APP.setFont(QFont(DEFAULT_FONT))
        QCoreApplication.processEvents()
        config.CanWaifu2x = self._oldCanWaifu2x
        try:
            self._cfgPatcher.stop()
        except Exception:
            pass
        for setting in self.TOUCHED_SETTINGS:
            reset_setting_value(setting)
        shutil.rmtree(self.tmpDir, ignore_errors=True)

    def _closeView(self, view):
        try:
            view.Close()
        except Exception:
            pass
        try:
            view.deleteLater()
        except Exception:
            pass
        if view in self._views:
            self._views.remove(view)
        QCoreApplication.processEvents()

    def _makeView(self, load=None):
        with mock.patch("view.download.download_status.DownloadDb") as dbCls:
            dbCls.return_value.LoadDownload.return_value = load or {}
            view = DownloadView()
        view.db = mock.MagicMock()
        self._views.append(view)
        return view

    # -- 造数据 ------------------------------------------------------------
    def seed(self, root, title, count, start=1, ext="jpg", color=(200, 40, 40), size=(24, 32)):
        chapterDir = os.path.join(root, ToolUtil.GetCanSaveName(title))
        os.makedirs(chapterDir, exist_ok=True)
        paths = []
        fmt = {"jpg": "JPEG", "png": "PNG"}.get(ext, ext.upper())
        for i in range(start, start + count):
            path = os.path.join(chapterDir, "{:04d}.{}".format(i, ext))
            kwargs = {"quality": 92} if fmt == "JPEG" else {}
            Image.new("RGB", size, color).save(path, format=fmt, **kwargs)
            paths.append(path)
        return paths

    def make_task(self, bookId, specs, title="作品名", author="作者"):
        """specs: [(epsId, epsTitle, picCnt, downloaded, converted), ...]"""
        bookDir = os.path.join(self.tmpDir, "books", "[JM{}] {}".format(bookId, title))
        task = DownloadItem()
        task.bookId = str(bookId)
        task.title = title
        task.author = author
        task.savePath = os.path.join(bookDir, "original")
        task.convertPath = os.path.join(bookDir, "waifu2x")
        task.epsIds = [spec[0] for spec in specs]
        task.epsInfo = {}
        for epsId, epsTitle, picCnt, downloaded, converted in specs:
            info = DownloadEpsItem()
            info.bookId = str(bookId)
            info.epsId = epsId
            info.epsTitle = epsTitle
            info.picCnt = picCnt
            info.curPreDownloadIndex = downloaded
            info.curPreConvertId = converted
            task.epsInfo[epsId] = info
        task.status = task.Success
        task.convertStatus = task.ConvertSuccess
        task.curDownloadEpsId = task.epsIds[0] if task.epsIds else -1
        task.curConvertEpsId = task.epsIds[0] if task.epsIds else -1
        return task

    def out_path(self, task, epsId, variant=VARIANT_ORIGINAL):
        return BuildEpubPath(task.savePath, task.epsInfo[epsId].epsTitle, epsId, variant,
                             bookTitle=task.title, bookId=task.bookId)

    def touch_epub(self, task, epsId, variant=VARIANT_ORIGINAL, content=b"OLD-EPUB"):
        path = self.out_path(task, epsId, variant)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(content)
        return path

    def addRow(self, view, task, row=None):
        table = view.tableWidget
        if row is None:
            row = table.rowCount()
            table.insertRow(row)
        task.tableRow = row
        table.setItem(row, 0, QTableWidgetItem(str(task.bookId)))
        view.downloadDict[str(task.bookId)] = task
        view.UpdateTableItem(task)
        return row

    def rowTexts(self, view, column):
        table = view.tableWidget
        return [table.item(row, column).text() for row in range(table.rowCount())]

    def _applyTheme(self, name):
        with open(os.path.join(THEME_DIR, name), encoding="utf-8") as fp:
            APP.setStyleSheet(fp.read())
        QCoreApplication.processEvents()
        QCoreApplication.processEvents()


class FakeEpubUiBase(UiTestBase):
    """TaskEpub 用记录型替身；DownloadStatus/DownloadView 为真实实现。"""

    def setUp(self):
        super().setUp()
        self.fake = FakeTaskEpub()
        self._tp = mock.patch("task.task_epub.TaskEpub", return_value=self.fake)
        self._tp.start()
        self.addCleanup(self._stopFake)
        self.view = self._makeView()

    def _stopFake(self):
        try:
            self._tp.stop()
        except Exception:
            pass


class ButtonsAndColumnsTest(FakeEpubUiBase):

    def test_buttons_exist_text_min_size_order_and_click_connections(self):
        view = self.view
        allBtn = view.epubAllButton
        pauseBtn = view.epubPauseButton
        self.assertEqual(allBtn.objectName(), "epubAllButton")
        self.assertEqual(pauseBtn.objectName(), "epubPauseButton")
        self.assertEqual(allBtn.text(), "全部导出 EPUB")
        self.assertEqual(pauseBtn.text(), "暂停导出 EPUB")
        self.assertEqual(allBtn.minimumWidth(), 108)
        self.assertEqual(pauseBtn.minimumWidth(), 108)
        self.assertTrue(allBtn.toolTip())
        self.assertTrue(pauseBtn.toolTip())
        lay = view.horizontalLayout
        self.assertEqual(lay.indexOf(allBtn), lay.indexOf(view.pushButton_4) + 1)
        self.assertEqual(lay.indexOf(pauseBtn), lay.indexOf(allBtn) + 1)
        # 连接：点“全部导出 EPUB”→ StartAllEpub（空表 → 无 eligible 提示）
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err:
            allBtn.click()
        show_msg.assert_called_once_with("没有可导出的已完成章节")
        show_err.assert_not_called()
        self.assertFalse(view._epubPaused)
        # 连接：点“暂停导出 EPUB”→ PauseAllEpub → PauseEpubExports + ShowMsg
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg:
            pauseBtn.click()
        self.assertEqual(self.fake.pauseCalls, 1)
        self.assertTrue(view._epubPaused)
        show_msg.assert_called_once_with("已暂停导出 EPUB")

    def test_new_headers_and_15_columns(self):
        table = self.view.tableWidget
        self.assertEqual(table.columnCount(), 15)
        self.assertEqual([table.horizontalHeaderItem(i).text() for i in range(11, 15)],
                         ["EPUB 进度", "EPUB 章节", "EPUB 耗时", "EPUB 状态"])
        self.assertEqual(table.horizontalHeaderItem(10).text(), "转换状态")
        self.assertEqual(len(self.view._HEADER_BASE_WIDTHS), 14)
        self.assertEqual(self.view._HEADER_BASE_WIDTHS[:10],
                         (72, 140, 220, 78, 78, 82, 86, 78, 78, 78))

    def test_default_1020_width_buttons_and_checkboxes_fit_without_overlap(self):
        names = ["redownloadRadio", "skipPic", "radioButton",
                 "pushButton", "pushButton_3", "pushButton_2", "pushButton_4",
                 "epubAllButton", "epubPauseButton"]
        for theme in (None, "dark_pink.qss", "dark_teal.qss"):
            with self.subTest(theme=theme):
                view = self._makeView()
                view.resize(1020, 560)
                view.show()
                QCoreApplication.processEvents()
                QCoreApplication.processEvents()
                if theme:
                    self._applyTheme(theme)
                self.assertEqual(view.width(), 1020, "1020 默认宽度不应被按钮撑大")
                card = view.topCard.mapTo(view, view.topCard.rect().topLeft())
                cardRect = (card.x(), card.y(), view.topCard.width(), view.topCard.height())
                geos = []
                for name in names:
                    w = getattr(view, name)
                    self.assertTrue(w.isVisible(), "%s 不可见" % name)
                    self.assertGreater(w.width(), 0, "%s 被挤没" % name)
                    self.assertGreaterEqual(w.width(), w.minimumWidth(),
                                            "%s 宽 %d < minimumWidth %d" % (name, w.width(), w.minimumWidth()))
                    g = w.geometry()
                    pt = w.mapTo(view, w.rect().topLeft())
                    geos.append((name, pt.x(), pt.y(), g.width(), g.height()))
                    self.assertGreaterEqual(pt.x(), cardRect[0], "%s 超出 topCard 左边界" % name)
                    self.assertGreaterEqual(pt.y(), cardRect[1], "%s 超出 topCard 上边界" % name)
                    self.assertLessEqual(pt.x() + g.width(), cardRect[0] + cardRect[2],
                                         "%s 超出 topCard 右边界" % name)
                    self.assertLessEqual(pt.y() + g.height(), cardRect[1] + cardRect[3],
                                         "%s 超出 topCard 下边界" % name)
                for name in ("redownloadRadio", "skipPic", "radioButton"):
                    w = getattr(view, name)
                    self.assertGreaterEqual(w.width(), w.sizeHint().width(),
                                            "%s 被挤窄：%d < sizeHint %d" % (name, w.width(), w.sizeHint().width()))
                self.assertGreaterEqual(view.epubAllButton.width(), 108)
                self.assertGreaterEqual(view.epubPauseButton.width(), 108)
                row = sorted(geos, key=lambda it: it[1])
                for left, right in zip(row, row[1:]):
                    self.assertLessEqual(left[1] + left[3], right[1],
                                         "%s 与 %s 重叠/压边" % (left[0], right[0]))
                self._closeView(view)
                APP.setStyleSheet("")
                QCoreApplication.processEvents()

    def test_right_click_menu_still_contains_export_epub(self):
        view = self.view
        task = self.make_task("777", [(2, "第2话", 1, 1, 0)])
        self.seed(task.savePath, "第2话", 1)
        self.addRow(view, task)
        FakeMenu.instances = []
        fakeTable = FakeTable([["777", "", ""]], selected=[0], clicked=0)
        with mock.patch.object(view, "tableWidget", fakeTable), \
                mock.patch("view.download.download_view.QMenu", FakeMenu), \
                mock.patch.object(QtOwner, "ShowMsg"), \
                mock.patch.object(QtOwner, "ShowErrOne"):
            view.SelectMenu(QPoint(2, 2))
            menu = FakeMenu.instances[-1]
            texts = menu.actionTexts()
            self.assertIn("导出 EPUB（每章）", texts)
            action = menu.findAction("导出 EPUB（每章）")
            self.assertIsNotNone(action)
            self.assertTrue(action.isEnabled())
            self.assertEqual(menu.execCalled, 1)
        # 还原真实 tableWidget、选中一行后再触发右键菜单动作（走真实 ClickExportEpub）
        view.tableWidget.selectRow(0)
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err:
            action.trigger()
        self.assertEqual(len(self.fake.calls), 1)
        self.assertIs(self.fake.calls[0]["overwrite"], True, "右键导出仍须强制覆盖")
        self.assertEqual(self.fake.calls[0]["epsId"], 2)
        self.assertEqual(self.fake.calls[0]["variant"], VARIANT_ORIGINAL)
        show_err.assert_not_called()
        show_msg.assert_called_once_with("已开始导出 EPUB：原图 1 章、超分 0 章")

    def test_sortable_item_mixed_type_fallback_does_not_recurse(self):
        # PySide6 下 super().__lt__(普通项) 会递归；回退按文本比较，混合列 sortItems 正常完成
        item = SortableTableItem("1/10", (0.1, 1, 10))
        plain = QTableWidgetItem("2/3")
        self.assertIsInstance(item < plain, bool)
        table = self.view.tableWidget
        table.insertRow(0)
        table.setItem(0, 11, SortableTableItem("10/10", (1.0, 10, 10)))
        table.insertRow(1)
        table.setItem(1, 11, QTableWidgetItem("plain"))
        table.insertRow(2)
        table.setItem(2, 11, SortableTableItem("1/10", (0.1, 1, 10)))
        table.sortItems(11)
        self.assertEqual(len(self.rowTexts(self.view, 11)), 3)


class StartAllEpubTest(FakeEpubUiBase):

    def _mixedFixture(self):
        view = self.view
        # 81: epsIds 乱序 [5,3,2]；2 仅原图、5 原图+超分、3 未完成；5 的原图 EPUB 已存在
        t81 = self.make_task("81", [(5, "第5话", 2, 2, 2), (3, "第3话", 1, 0, 0), (2, "第2话", 1, 1, 0)])
        self.seed(t81.savePath, "第2话", 1)
        self.seed(t81.savePath, "第5话", 2)
        self.seed(t81.convertPath, "第5话", 2, ext="png", color=(20, 180, 60))
        existing = self.touch_epub(t81, 5, VARIANT_ORIGINAL)
        t82 = self.make_task("82", [(7, "第7话", 1, 1, 0)])
        self.seed(t82.savePath, "第7话", 1)
        r0 = self.addRow(view, t81)
        r1 = self.addRow(view, t82)
        return t81, t82, existing, r0, r1

    def test_start_all_epub_only_missing_overwrite_false_with_skip_suffix(self):
        view = self.view
        t81, t82, existing, r0, r1 = self._mixedFixture()
        table = view.tableWidget
        table.setRowHidden(r1, True)      # 隐藏筛选行仍要导出
        table.selectRow(r0)               # 只选一行也不按选择集
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err, \
                mock.patch.object(view, "AddDownloadBook") as add_book, \
                mock.patch.object(view, "AddConvertTaskByPath") as add_conv, \
                mock.patch.object(view, "SetNewStatus") as set_st, \
                mock.patch.object(view, "SetNewCovertStatus") as set_cv:
            view.StartAllEpub()
        show_err.assert_not_called()
        show_msg.assert_called_once_with("已开始导出 EPUB：原图 2 章、超分 1 章（跳过已有 1 项）")
        add_book.assert_not_called()
        add_conv.assert_not_called()
        set_st.assert_not_called()
        set_cv.assert_not_called()
        self.assertEqual([(c["bookId"], c["epsId"], c["variant"]) for c in self.fake.calls],
                         [("81", 2, VARIANT_ORIGINAL), ("81", 5, VARIANT_WAIFU2X), ("82", 7, VARIANT_ORIGINAL)])
        batches = set()
        for call in self.fake.calls:
            self.assertIs(call["overwrite"], False, "全部导出不得覆盖已有 EPUB")
            self.assertIs(call["auto"], False)
            self.assertEqual(call["callBack"], view._OnManualEpubBack)
            self.assertIsInstance(call["backParam"], dict)
            self.assertEqual(call["backParam"]["variant"], call["variant"])
            self.assertNotEqual(call["outPath"], existing)
            batches.add(id(call["backParam"]["batch"]))
        self.assertEqual(len(batches), 1, "同一批导出应共享同一个 batch 计数对象")
        batch = self.fake.calls[0]["backParam"]["batch"]
        self.assertEqual(batch["total"], 3)
        with open(existing, "rb") as fh:
            self.assertEqual(fh.read(), b"OLD-EPUB", "已有 EPUB 不应被改写")
        self.assertEqual(t81.epubPending, 2)
        self.assertEqual(t82.epubPending, 1)
        self.assertEqual(table.item(r0, 11).text(), "1/3")
        self.assertEqual(table.item(r0, 12).text(), "1/2")
        self.assertEqual(table.item(r0, 13).text(), "—")
        self.assertEqual(table.item(r0, 14).text(), "导出中")
        self.assertEqual(table.item(r1, 11).text(), "0/1")
        self.assertEqual(table.item(r1, 12).text(), "0/1")
        self.assertEqual(table.item(r1, 14).text(), "导出中")

    def test_start_all_epub_all_existing_message(self):
        view = self.view
        task = self.make_task("83", [(2, "第2话", 1, 1, 0)])
        self.seed(task.savePath, "第2话", 1)
        self.touch_epub(task, 2)
        row = self.addRow(view, task)
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err:
            view.StartAllEpub()
        self.assertEqual(self.fake.calls, [])
        show_msg.assert_called_once_with("所有可导出的 EPUB 已存在，无需重复导出")
        show_err.assert_not_called()
        self.assertEqual(task.epubPending, 0)
        self.assertEqual(view.tableWidget.item(row, 11).text(), "1/1")
        self.assertEqual(view.tableWidget.item(row, 14).text(), "已完成")

    def test_start_all_epub_no_eligible_message(self):
        view = self.view
        task = self.make_task("84", [(2, "第2话", 2, 1, 0)])   # 下载未完成 → 不可导出
        self.addRow(view, task)
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err:
            view.StartAllEpub()
        self.assertEqual(self.fake.calls, [])
        show_msg.assert_called_once_with("没有可导出的已完成章节")
        show_err.assert_not_called()

    def test_start_all_epub_active_message(self):
        view = self.view
        task = self.make_task("85", [(2, "第2话", 1, 1, 0)])
        self.seed(task.savePath, "第2话", 1)
        row = self.addRow(view, task)
        self.fake.active.add(("85", 2, VARIANT_ORIGINAL))
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err:
            view.StartAllEpub()
        self.assertEqual(len(self.fake.calls), 1)
        self.assertIs(self.fake.calls[0]["overwrite"], False)
        show_msg.assert_called_once_with("EPUB 正在导出中，请稍候")
        show_err.assert_not_called()
        self.assertEqual(task.epubPending, 0)
        self.assertEqual(view.tableWidget.item(row, 14).text(), "未导出")
        # 已有文件但同 key 正在被覆盖导出（如右键覆盖中）：无入队也提示“正在导出中”
        task2 = self.make_task("852", [(2, "第2话", 1, 1, 0)])
        self.seed(task2.savePath, "第2话", 1)
        self.touch_epub(task2, 2)
        self.addRow(view, task2)
        self.fake.active.add(("852", 2, VARIANT_ORIGINAL))
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg2, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err2:
            view.StartAllEpub()
        show_msg2.assert_called_once_with("EPUB 正在导出中，请稍候")
        show_err2.assert_not_called()
        self.assertEqual(task2.epubPending, 0)

    def test_start_all_epub_failed_to_queue_shows_error(self):
        view = self.view
        task = self.make_task("86", [(2, "第2话", 1, 1, 0)])
        self.seed(task.savePath, "第2话", 1)
        self.addRow(view, task)
        self.fake.forceZero = True
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err:
            view.StartAllEpub()
        self.assertEqual(len(self.fake.calls), 1)
        show_msg.assert_not_called()
        show_err.assert_called_once_with("EPUB 导出失败：未能创建导出任务")
        self.assertEqual(task.epubPending, 0)


class PauseResumeTest(FakeEpubUiBase):

    def test_pause_button_calls_pause_and_shows_msg_repeat_safe(self):
        view = self.view
        task = self.make_task("87", [(2, "第2话", 1, 1, 0)])
        self.seed(task.savePath, "第2话", 1)
        self.addRow(view, task)
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg:
            view.epubPauseButton.click()
        self.assertEqual(self.fake.pauseCalls, 1)
        self.assertTrue(view._epubPaused)
        show_msg.assert_called_once_with("已暂停导出 EPUB")
        # 重复点安全：不崩、仍提示
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg2:
            view.epubPauseButton.click()
        self.assertEqual(self.fake.pauseCalls, 2)
        show_msg2.assert_called_once_with("已暂停导出 EPUB")

    def test_pause_clears_pending_shows_disk_state_and_drops_late_callback(self):
        view = self.view
        task = self.make_task("88", [(2, "第2话", 1, 1, 0), (3, "第3话", 1, 1, 0)])
        self.seed(task.savePath, "第2话", 1)
        self.seed(task.savePath, "第3话", 1)
        self.touch_epub(task, 2)
        row = self.addRow(view, task)
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg:
            view.StartAllEpub()
        self.assertEqual(len(self.fake.calls), 1, "只补缺：第2话已有，只排第3话")
        self.assertEqual(task.epubPending, 1)
        self.assertEqual(view.tableWidget.item(row, 14).text(), "导出中")
        job = self.fake.calls[0]["backParam"]
        batch = job["batch"]
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg2:
            view.PauseAllEpub()
        show_msg2.assert_called_once_with("已暂停导出 EPUB")
        self.assertEqual(self.fake.pauseCalls, 1)
        self.assertTrue(view._epubPaused)
        self.assertTrue(job.get("paused"))
        self.assertTrue(batch.get("paused"))
        self.assertEqual(task.epubPending, 0)
        self.assertEqual(task.epubFailedKeys, set())
        self.assertIsNone(task.epubElapsed)
        # 暂停后按磁盘真实情况显示：1/2 已存在 → 部分完成（而不是“导出中”）
        self.assertEqual(view.tableWidget.item(row, 11).text(), "1/2")
        self.assertEqual(view.tableWidget.item(row, 14).text(), "部分完成")
        # 暂停后迟到回调：不改 batch、不弹汇总/错误、不落失败 key
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg3, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err3:
            view._OnManualEpubBack(Status.Ok, job, "迟到的完成")
        show_msg3.assert_not_called()
        show_err3.assert_not_called()
        self.assertEqual(batch.get("done", 0), 0)
        self.assertEqual(task.epubPending, 0)
        self.assertEqual(task.epubFailedKeys, set())
        self.assertEqual(view.tableWidget.item(row, 14).text(), "部分完成")

    def test_start_all_epub_after_pause_resumes_and_queues(self):
        view = self.view
        task = self.make_task("89", [(2, "第2话", 1, 1, 0)])
        self.seed(task.savePath, "第2话", 1)
        self.addRow(view, task)
        with mock.patch.object(QtOwner, "ShowMsg"):
            view.PauseAllEpub()
        self.assertTrue(view._epubPaused)
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg:
            view.StartAllEpub()
        self.assertEqual(self.fake.resumeCalls, 1)
        self.assertFalse(view._epubPaused)
        self.assertEqual(len(self.fake.calls), 1)
        self.assertIs(self.fake.calls[0]["overwrite"], False)
        show_msg.assert_called_once_with("已开始导出 EPUB：原图 1 章、超分 0 章")

    def test_click_export_epub_after_pause_resumes_and_still_overwrites(self):
        view = self.view
        task = self.make_task("90", [(2, "第2话", 1, 1, 0)])
        self.seed(task.savePath, "第2话", 1)
        existing = self.touch_epub(task, 2)
        self.addRow(view, task)
        with mock.patch.object(QtOwner, "ShowMsg"):
            view.PauseAllEpub()
        self.assertTrue(view._epubPaused)
        view.tableWidget.selectRow(0)
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err:
            view.ClickExportEpub()
        self.assertEqual(self.fake.resumeCalls, 1)
        self.assertFalse(view._epubPaused)
        self.assertEqual(len(self.fake.calls), 1)
        self.assertIs(self.fake.calls[0]["overwrite"], True, "右键导出仍须 overwrite=True")
        self.assertEqual(self.fake.calls[0]["outPath"], existing)
        show_err.assert_not_called()
        show_msg.assert_called_once_with("已开始导出 EPUB：原图 1 章、超分 0 章")


class EpubColumnsTest(FakeEpubUiBase):

    def test_progress_and_chapter_text_and_numeric_sort(self):
        view = self.view
        # A: 10 项 1 完成 → 1/10；B: 3 项 2 完成 → 2/3；C: 10 项 10 完成 → 10/10
        a = self.make_task("A", [(i, "第{}话".format(i), 1, 1, 0) for i in range(1, 11)])
        self.touch_epub(a, 1)
        b = self.make_task("B", [(i, "第{}话".format(i), 1, 1, 0) for i in range(1, 4)])
        self.touch_epub(b, 1)
        self.touch_epub(b, 2)
        c = self.make_task("C", [(i, "第{}话".format(i), 1, 1, 0) for i in range(1, 11)])
        for i in range(1, 11):
            self.touch_epub(c, i)
        # 故意按 C, A, B 顺序插入：文本排序会得 1/10, 10/10, 2/3；数值排序须 A, B, C
        for task in (c, a, b):
            self.addRow(view, task)
        table = view.tableWidget
        self.assertEqual(self.rowTexts(view, 11), ["10/10", "1/10", "2/3"])
        self.assertEqual(self.rowTexts(view, 12), ["10/10", "1/10", "2/3"])
        self.assertEqual(table.item(0, 11).sortKey(), (1.0, 10, 10))
        self.assertEqual(table.item(1, 11).sortKey(), (0.1, 1, 10))
        self.assertEqual(table.item(2, 11).sortKey(), (2.0 / 3.0, 2, 3))
        self.assertEqual(table.item(0, 12).sortKey(), (1.0, 10, 10))
        self.assertEqual(table.item(1, 12).sortKey(), (0.1, 1, 10))
        self.assertEqual(table.item(2, 12).sortKey(), (2.0 / 3.0, 2, 3))
        self.assertIsInstance(table.item(0, 11), SortableTableItem)
        # 第一次点击表头（col 11）→ 升序：1/10 < 2/3 < 10/10
        view.Sort(11)
        self.assertEqual(self.rowTexts(view, 0), ["A", "B", "C"])
        self.assertEqual(self.rowTexts(view, 11), ["1/10", "2/3", "10/10"])
        self.assertEqual(view.order[11], 0)
        self.assertEqual((a.tableRow, b.tableRow, c.tableRow), (0, 1, 2), "UpdateTableRow 后 tableRow 不得串")
        # 第二次点击 → 降序
        view.Sort(11)
        self.assertEqual(self.rowTexts(view, 0), ["C", "B", "A"])
        self.assertEqual(self.rowTexts(view, 11), ["10/10", "2/3", "1/10"])
        self.assertEqual(view.order[11], 1)
        # 列 12（EPUB 章节）同样数值排序
        view.Sort(12)
        self.assertEqual(self.rowTexts(view, 0), ["A", "B", "C"])
        self.assertEqual(self.rowTexts(view, 12), ["1/10", "2/3", "10/10"])
        view.Sort(12)
        self.assertEqual(self.rowTexts(view, 0), ["C", "B", "A"])

    def test_chapter_sort_uses_chapter_counts_not_item_counts(self):
        view = self.view
        # X：2 章各原图+超分（4 项），两章原图均已导出 → 进度 2/4，章节 2/2
        x = self.make_task("X", [(1, "第1话", 1, 1, 1), (2, "第2话", 1, 1, 1)])
        self.seed(x.savePath, "第1话", 1)
        self.seed(x.convertPath, "第1话", 1, ext="png", color=(20, 180, 60))
        self.seed(x.savePath, "第2话", 1)
        self.seed(x.convertPath, "第2话", 1, ext="png", color=(20, 180, 60))
        self.touch_epub(x, 1, VARIANT_ORIGINAL)
        self.touch_epub(x, 2, VARIANT_ORIGINAL)
        # Y：3 章各原图+超分（6 项）；第1话双版本导出、第2话仅原图导出 → 进度 3/6，章节 2/3
        y = self.make_task("Y", [(1, "第1话", 1, 1, 1), (2, "第2话", 1, 1, 1), (3, "第3话", 1, 1, 1)])
        for i in (1, 2, 3):
            self.seed(y.savePath, "第{}话".format(i), 1)
            self.seed(y.convertPath, "第{}话".format(i), 1, ext="png", color=(20, 180, 60))
        self.touch_epub(y, 1, VARIANT_ORIGINAL)
        self.touch_epub(y, 1, VARIANT_WAIFU2X)
        self.touch_epub(y, 2, VARIANT_ORIGINAL)
        rx = self.addRow(view, x)
        ry = self.addRow(view, y)
        table = view.tableWidget
        self.assertEqual(table.item(rx, 11).text(), "2/4")
        self.assertEqual(table.item(rx, 12).text(), "2/2")
        self.assertEqual(table.item(ry, 11).text(), "3/6")
        self.assertEqual(table.item(ry, 12).text(), "2/3")
        self.assertEqual(table.item(rx, 12).sortKey(), (1.0, 2, 2))
        self.assertEqual(table.item(ry, 12).sortKey(), (2.0 / 3.0, 2, 3))
        # 进度：X(0.5,2,4) < Y(0.5,3,6)；章节：Y(2/3) < X(2/2) → 两列排序次序不同
        view.Sort(11)
        self.assertEqual(self.rowTexts(view, 0), ["X", "Y"])
        view.Sort(12)
        self.assertEqual(self.rowTexts(view, 0), ["Y", "X"])

    def test_elapsed_text_and_numeric_sort(self):
        view = self.view
        t1 = self.make_task("E1", [(1, "第1话", 1, 1, 0)])
        t1.epubElapsed = 10.0
        t2 = self.make_task("E2", [(1, "第1话", 1, 1, 0)])
        t2.epubElapsed = None
        t3 = self.make_task("E3", [(1, "第1话", 1, 1, 0)])
        t3.epubElapsed = 2.34
        t4 = self.make_task("E4", [(1, "第1话", 1, 1, 0)])
        t4.epubElapsed = 3.26
        for task in (t1, t2, t3, t4):
            self.addRow(view, task)
        table = view.tableWidget
        self.assertEqual(self.rowTexts(view, 13), ["10.0s", "—", "2.3s", "3.3s"])
        self.assertEqual([table.item(i, 13).sortKey() for i in range(4)], [10.0, -1.0, 2.34, 3.26])
        self.assertIsInstance(table.item(0, 13).sortKey(), float)
        view.Sort(13)
        self.assertEqual(self.rowTexts(view, 0), ["E2", "E3", "E4", "E1"])
        self.assertEqual(self.rowTexts(view, 13), ["—", "2.3s", "3.3s", "10.0s"])
        view.Sort(13)
        self.assertEqual(self.rowTexts(view, 0), ["E1", "E4", "E3", "E2"])
        self.assertEqual(self.rowTexts(view, 13), ["10.0s", "3.3s", "2.3s", "—"])

    def test_state_labels_and_priority_sort(self):
        view = self.view
        # 七个状态各造一个 task；插入顺序故意打乱
        done = self.make_task("S_done", [(1, "第1话", 1, 1, 0)])
        self.touch_epub(done, 1)
        none = self.make_task("S_none", [(1, "第1话", 1, 0, 0)])
        partial_failed = self.make_task("S_pfailed", [(1, "第1话", 1, 1, 0), (2, "第2话", 1, 1, 0)])
        self.touch_epub(partial_failed, 1)
        partial_failed.epubFailedKeys = {(2, VARIANT_ORIGINAL)}
        idle = self.make_task("S_idle", [(1, "第1话", 1, 1, 0)])
        running = self.make_task("S_running", [(1, "第1话", 1, 1, 0)])
        running.epubPending = 1
        partial = self.make_task("S_partial", [(1, "第1话", 1, 1, 0), (2, "第2话", 1, 1, 0)])
        self.touch_epub(partial, 1)
        failed = self.make_task("S_failed", [(1, "第1话", 1, 1, 0)])
        failed.epubFailedKeys = {(1, VARIANT_ORIGINAL)}
        order = [done, none, partial_failed, idle, running, partial, failed]
        rows = {}
        for task in order:
            rows[task.bookId] = self.addRow(view, task)
        table = view.tableWidget
        expectedText = {
            "S_done": "已完成", "S_none": "—", "S_pfailed": "部分失败", "S_idle": "未导出",
            "S_running": "导出中", "S_partial": "部分完成", "S_failed": "导出失败",
        }
        expectedPriority = {
            "S_done": 5, "S_none": 6, "S_pfailed": 2, "S_idle": 3,
            "S_running": 0, "S_partial": 4, "S_failed": 1,
        }
        for bookId, row in rows.items():
            self.assertEqual(table.item(row, 14).text(), expectedText[bookId], bookId)
            self.assertEqual(table.item(row, 14).sortKey(), expectedPriority[bookId], bookId)
        # 状态排序优先级：running(0) failed(1) partial_failed(2) idle(3) partial(4) done(5) none(6)
        view.Sort(14)
        self.assertEqual(self.rowTexts(view, 0),
                         ["S_running", "S_failed", "S_pfailed", "S_idle", "S_partial", "S_done", "S_none"])
        self.assertEqual(self.rowTexts(view, 14),
                         ["导出中", "导出失败", "部分失败", "未导出", "部分完成", "已完成", "—"])
        view.Sort(14)
        self.assertEqual(self.rowTexts(view, 0),
                         ["S_none", "S_done", "S_partial", "S_idle", "S_pfailed", "S_failed", "S_running"])
        # 文案映射常量完整
        self.assertEqual(EPUB_STATE_TEXT, {"none": "—", "idle": "未导出", "running": "导出中",
                                           "done": "已完成", "partial": "部分完成",
                                           "partial_failed": "部分失败", "failed": "导出失败"})
        self.assertEqual(EPUB_STATE_SORT_PRIORITY, {"running": 0, "failed": 1, "partial_failed": 2,
                                                   "idle": 3, "partial": 4, "done": 5, "none": 6})

    def test_zero_eligible_shows_0_over_0_dash_and_none(self):
        view = self.view
        task = self.make_task("Z", [(1, "第1话", 2, 0, 0)])
        row = self.addRow(view, task)
        table = view.tableWidget
        self.assertEqual([table.item(row, c).text() for c in (11, 12, 13, 14)],
                         ["0/0", "0/0", "—", "—"])
        self.assertEqual(table.item(row, 11).sortKey(), (-1.0, 0, 0))
        self.assertEqual(table.item(row, 12).sortKey(), (-1.0, 0, 0))
        self.assertEqual(table.item(row, 13).sortKey(), -1.0)
        self.assertEqual(table.item(row, 14).sortKey(), 6)
        # 无 eligible 项排在数值升序最前（-1.0 < 任何已有进度）；状态降序时最后
        other = self.make_task("Z2", [(1, "第1话", 1, 1, 0)])
        self.addRow(view, other)
        view.Sort(11)
        self.assertEqual(self.rowTexts(view, 0), ["Z", "Z2"])

    def test_callbacks_update_pending_elapsed_failed_and_retry_to_done(self):
        view = self.view
        task = self.make_task("C1", [(2, "第2话", 1, 1, 0), (3, "第3话", 1, 1, 0)])
        self.seed(task.savePath, "第2话", 1)
        self.seed(task.savePath, "第3话", 1)
        row = self.addRow(view, task)
        self.assertEqual(view.tableWidget.item(row, 14).text(), "未导出")
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err:
            view.StartAllEpub()
            self.assertEqual(len(self.fake.calls), 2)
            self.assertEqual(task.epubPending, 2)
            self.assertEqual(view.tableWidget.item(row, 11).text(), "0/2")
            self.assertEqual(view.tableWidget.item(row, 14).text(), "导出中")
            job1 = self.fake.calls[0]["backParam"]
            job2 = self.fake.calls[1]["backParam"]
            # 第 1 条成功：真实 worker 会先原子落盘；这里造出文件再回调
            self.touch_epub(task, 2)
            view._OnManualEpubBack(Status.Ok, job1, "ok")
            self.assertEqual(task.epubPending, 1)
            self.assertEqual(task.epubFailedKeys, set())
            self.assertIsNotNone(task.epubElapsed)
            self.assertIsInstance(task.epubElapsed, float)
            self.assertEqual(view.tableWidget.item(row, 11).text(), "1/2")
            self.assertEqual(view.tableWidget.item(row, 12).text(), "1/2")
            self.assertEqual(view.tableWidget.item(row, 13).text(), "{:.1f}s".format(task.epubElapsed))
            self.assertEqual(view.tableWidget.item(row, 14).text(), "导出中")
            self.assertEqual(show_msg.call_count, 1, "未全部完成不提前汇总")
            # 第 2 条失败：done 1/2 + failed → partial_failed，逐条报错 + 汇总成功数
            view._OnManualEpubBack(Status.Error, job2, "磁盘已满")
            self.assertEqual(task.epubPending, 0)
            self.assertEqual(task.epubFailedKeys, {(3, VARIANT_ORIGINAL)})
            self.assertEqual(view.tableWidget.item(row, 11).text(), "1/2")
            self.assertEqual(view.tableWidget.item(row, 14).text(), "部分失败")
            show_err.assert_called_once_with("EPUB 导出失败：磁盘已满")
            self.assertEqual(show_msg.call_count, 2)
            self.assertEqual(show_msg.call_args_list[0].args[0], "已开始导出 EPUB：原图 2 章、超分 0 章")
            self.assertEqual(show_msg.call_args_list[1].args[0], "EPUB 导出完成（原图 1 / 超分 0）")
        # 再次“全部导出”只补第 3 话；成功后失败记录清除 → 已完成
        self.fake.calls.clear()
        self.fake.active.clear()
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg2, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err2:
            view.StartAllEpub()
            self.assertEqual([(c["epsId"], c["variant"]) for c in self.fake.calls], [(3, VARIANT_ORIGINAL)])
            self.assertIs(self.fake.calls[0]["overwrite"], False)
            self.assertEqual(view.tableWidget.item(row, 14).text(), "导出中")
            self.touch_epub(task, 3)
            view._OnManualEpubBack(Status.Ok, self.fake.calls[0]["backParam"], "ok")
            self.assertEqual(task.epubPending, 0)
            self.assertEqual(task.epubFailedKeys, set())
            self.assertEqual(view.tableWidget.item(row, 11).text(), "2/2")
            self.assertEqual(view.tableWidget.item(row, 14).text(), "已完成")
        show_err2.assert_not_called()

    def test_new_view_after_restart_shows_disk_existing_as_done(self):
        task = self.make_task("R1", [(2, "第2话", 1, 1, 0), (3, "第3话", 1, 1, 0)])
        self.touch_epub(task, 2)
        self.touch_epub(task, 3)
        row = self.addRow(self.view, task)
        self.assertEqual(self.view.tableWidget.item(row, 11).text(), "2/2")
        self.assertEqual(self.view.tableWidget.item(row, 12).text(), "2/2")
        self.assertEqual(self.view.tableWidget.item(row, 13).text(), "—")
        self.assertEqual(self.view.tableWidget.item(row, 14).text(), "已完成")
        # 重启：全新 DownloadItem（仅持久化字段，运行态为默认值 0/空/None）+ 新视图
        fresh = self.make_task("R1", [(2, "第2话", 1, 1, 0), (3, "第3话", 1, 1, 0)])
        self.assertEqual(fresh.epubPending, 0)
        self.assertEqual(fresh.epubFailedKeys, set())
        self.assertIsNone(fresh.epubElapsed)
        view2 = self._makeView()
        row2 = self.addRow(view2, fresh)
        self.assertEqual(view2.tableWidget.item(row2, 11).text(), "2/2")
        self.assertEqual(view2.tableWidget.item(row2, 12).text(), "2/2")
        self.assertEqual(view2.tableWidget.item(row2, 13).text(), "—")
        self.assertEqual(view2.tableWidget.item(row2, 14).text(), "已完成")


class RealEpubBatchUiTest(UiTestBase):
    """真实 TaskEpub + 真实 EPUB 构建：点击“全部导出 EPUB”→ 回调 → 表格更新 → 重启仍显示。"""

    def setUp(self):
        super().setUp()
        reset_task_epub()
        self.addCleanup(reset_task_epub)
        self.view = self._makeView()

    def test_real_start_all_epub_updates_table_and_restart_keeps_done(self):
        task = self.make_task("RT", [(2, "第2话", 2, 2, 0)])
        self.seed(task.savePath, "第2话", 2)
        row = self.addRow(self.view, task)
        self.assertEqual(self.view.tableWidget.item(row, 14).text(), "未导出")
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err:
            self.view.StartAllEpub()
            show_msg.assert_called_once_with("已开始导出 EPUB：原图 1 章、超分 0 章")
            outPath = self.out_path(task, 2, VARIANT_ORIGINAL)
            self.assertTrue(wait_until(lambda: os.path.isfile(outPath) and task.epubPending == 0,
                                       timeout=30.0), "真实 TaskEpub 未在超时内完成导出")
            self.assertTrue(wait_until(lambda: self.view.tableWidget.item(row, 14).text() == "已完成",
                                       timeout=5.0), "真实回调后表格未更新为已完成")
            self.assertEqual(self.view.tableWidget.item(row, 11).text(), "1/1")
            self.assertEqual(self.view.tableWidget.item(row, 12).text(), "1/1")
            self.assertIsNotNone(task.epubElapsed)
            self.assertEqual(self.view.tableWidget.item(row, 13).text(),
                             "{:.1f}s".format(task.epubElapsed))
            self.assertFalse(self.view._epubPaused)
            self.assertEqual(task.epubFailedKeys, set())
            self.assertEqual(show_msg.call_count, 2, "完成回调应弹汇总")
            self.assertEqual(show_msg.call_args_list[1].args[0], "EPUB 导出完成（原图 1 / 超分 0）")
        show_err.assert_not_called()
        # 重启：新 DownloadItem / 新 DownloadView，仅靠磁盘既存显示已完成
        fresh = self.make_task("RT", [(2, "第2话", 2, 2, 0)])
        view2 = self._makeView()
        row2 = self.addRow(view2, fresh)
        self.assertEqual(view2.tableWidget.item(row2, 11).text(), "1/1")
        self.assertEqual(view2.tableWidget.item(row2, 12).text(), "1/1")
        self.assertEqual(view2.tableWidget.item(row2, 13).text(), "—")
        self.assertEqual(view2.tableWidget.item(row2, 14).text(), "已完成")
        # 再点“全部导出 EPUB” → 全部已有，不覆盖、不重新入队
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg2, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err2:
            view2.StartAllEpub()
        show_msg2.assert_called_once_with("所有可导出的 EPUB 已存在，无需重复导出")
        show_err2.assert_not_called()


if __name__ == "__main__":
    unittest.main()
