# -*- coding: utf-8 -*-
"""R12 下载页测试：「只看未完成/失败」第 4 项筛选（含动态单行刷新）与「重试失败项」。

全离线：offscreen + 临时配置目录 + 临时书架目录；不读写真实 data/ 或真实 config.ini，不联网。
- 筛选：第 4 项状态集合、totalItems=0 / none / done 隐藏、搜索叠加、0/1/2 既有语义不变；
  真实 GetEpubStats 状态与 UpdateTableItem 动态刷新（仅 1 次统计调用、不重算全表）；
- GetEpubRetryItems：eligible ∩ epubFailedKeys、顺序、无 failed/无 eligible/旧对象无属性；
- RetryFailedEpub：只重试 failed∩eligible、overwrite=True、auto=False、同一 batch 与 backParam；
  含隐藏行/忽略搜索筛选、跳过 active、空/全 active 提示、暂停先恢复、再次重试、成功后隐藏行。
"""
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

from PIL import Image
from PySide6.QtCore import QCoreApplication
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QTableWidgetItem

APP = QApplication.instance() or QApplication([])
DEFAULT_FONT = QFont(APP.font())

from config import config
from config.setting import Setting
from qt_owner import QtOwner
from tools.epub_export import BuildEpubPath, VARIANT_ORIGINAL, VARIANT_WAIFU2X
from tools.status import Status
from tools.str import Str
from tools.tool import ToolUtil
from view.download.download_item import DownloadItem, DownloadEpsItem
from view.download.download_status import DownloadStatus
from view.download.download_view import DownloadView

THEME_DIR = os.path.join(ROOT, "res", "theme")


def reset_setting_value(setting):
    setting._value = setting.defaultV
    setting.setV = setting.defaultV
    setting.autoValue = 0


def empty_stats(state="none", totalItems=0):
    return {
        "totalItems": totalItems, "doneItems": 0, "totalChapters": 0, "doneChapters": 0,
        "pending": 0, "failed": 0, "elapsed": None, "state": state,
    }


class FakeTaskEpub:
    """替换 task.task_epub.TaskEpub：记录入队、模拟 active 去重与暂停/恢复。"""

    def __init__(self):
        self.active = set()
        self.calls = []
        self.nextId = 7000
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


class UiTestBase(unittest.TestCase):
    """真实 DownloadView（offscreen）+ 临时配置目录；TaskEpub 由子类 patch。"""

    TOUCHED_SETTINGS = (
        Setting.DownloadCompactMode, Setting.EpubAutoAfterDownload, Setting.SaveNameWithJM,
        Setting.SaveNameType, Setting.SavePath, Setting.DownloadAuto,
        Setting.IsReDownload, Setting.IsSkipPic,
        Setting.FontName, Setting.FontSize, Setting.FontStyle,
    )

    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-r12-retry-")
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

    def visibleBookIds(self, view):
        table = view.tableWidget
        return [table.item(row, 0).text() for row in range(table.rowCount())
                if not table.isRowHidden(row)]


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


class EpubFilterTest(UiTestBase):
    """第 4 项「只看未完成/失败」筛选：状态集合、搜索叠加、既有语义、动态单行刷新。"""

    def setUp(self):
        super().setUp()
        self.view = self._makeView()

    def test_fourth_item_state_set_search_stack_and_legacy_filters_preserved(self):
        view = self.view
        specs = [
            ("901", "Alpha 未导出", "作者甲", "Pause", "idle"),
            ("902", "Alpha 导出中", "作者乙", "Pause", "running"),
            ("903", "Beta 部分完成", "作者丙", "Success", "partial"),
            ("904", "Alpha 部分失败", "作者丁", "Success", "partial_failed"),
            ("905", "Beta 导出失败", "作者戊", "Pause", "failed"),
            ("906", "Alpha 无 eligible", "作者己", "Pause", "none"),
            ("907", "Beta 已完成", "作者庚", "Success", "done"),
            ("908", "Alpha 空统计 idle", "作者辛", "Pause", "idle"),
        ]
        statsByBook = {
            "901": dict(empty_stats("idle", 3), totalChapters=3),
            "902": dict(empty_stats("running", 3), doneItems=1, pending=1, totalChapters=3, doneChapters=1),
            "903": dict(empty_stats("partial", 3), doneItems=1, totalChapters=3, doneChapters=1),
            "904": dict(empty_stats("partial_failed", 3), doneItems=1, failed=1, totalChapters=3, doneChapters=1),
            "905": dict(empty_stats("failed", 3), failed=2, totalChapters=3),
            "906": empty_stats("none", 0),
            "907": dict(empty_stats("done", 3), doneItems=3, totalChapters=3, doneChapters=3),
            # totalItems==0 即使 state=idle 也必须隐藏
            "908": empty_stats("idle", 0),
        }
        empty = empty_stats("none", 0)

        def fakeStats(task):
            if task is None:
                return dict(empty)
            return statsByBook.get(str(getattr(task, "bookId", "")), dict(empty))

        view.GetEpubStats = fakeStats
        tasks = {}
        for bookId, title, author, statusName, state in specs:
            task = self.make_task(bookId, [(1, "第1话", 1, 1, 0)], title=title, author=author)
            task.status = getattr(task, statusName)
            tasks[bookId] = task
            self.addRow(view, task)
        table = view.tableWidget
        self.assertEqual(table.rowCount(), 8)
        # 第 4 项：idle/running/partial/partial_failed/failed 且 totalItems>0 → 可见；none/done/total0 隐藏
        view.comboBox.setCurrentIndex(3)
        self.assertEqual(view.comboBox.currentIndex(), 3)
        self.assertEqual(self.visibleBookIds(view), ["901", "902", "903", "904", "905"])
        # 搜索叠加：只保留搜索匹配的未完成/失败行
        view.lineEdit.setText("Alpha")
        self.assertEqual(self.visibleBookIds(view), ["901", "902", "904"])
        view.lineEdit.setText("904")
        self.assertEqual(self.visibleBookIds(view), ["904"])
        view.lineEdit.setText("作者甲")
        self.assertEqual(self.visibleBookIds(view), ["901"])
        view.lineEdit.setText("")
        self.assertEqual(self.visibleBookIds(view), ["901", "902", "903", "904", "905"])
        # 0=全部（搜索仍然叠加）
        view.comboBox.setCurrentIndex(0)
        self.assertEqual(self.visibleBookIds(view), ["901", "902", "903", "904", "905", "906", "907", "908"])
        view.lineEdit.setText("Alpha")
        self.assertEqual(self.visibleBookIds(view), ["901", "902", "904", "906", "908"])
        # 1=未完成（下载状态非 Success）且搜索匹配
        view.comboBox.setCurrentIndex(1)
        self.assertEqual(self.visibleBookIds(view), ["901", "902", "906", "908"])
        # 2=已完成（下载 Success）且搜索匹配
        view.comboBox.setCurrentIndex(2)
        self.assertEqual(self.visibleBookIds(view), ["904"])
        # 清搜索后的既有语义不变
        view.lineEdit.setText("")
        self.assertEqual(self.visibleBookIds(view), ["903", "904", "907"])
        view.comboBox.setCurrentIndex(1)
        self.assertEqual(self.visibleBookIds(view), ["901", "902", "905", "906", "908"])
        view.comboBox.setCurrentIndex(0)
        self.assertEqual(len(self.visibleBookIds(view)), 8)
        view.comboBox.setCurrentIndex(3)
        self.assertEqual(self.visibleBookIds(view), ["901", "902", "903", "904", "905"])
        # 从第 4 项切回第 1 项：原隐藏的下载未完成行（含 none）重新显示
        view.comboBox.setCurrentIndex(1)
        self.assertEqual(self.visibleBookIds(view), ["901", "902", "905", "906", "908"])
        # 第 4 项下排序（既有 Sort 实现未改）：hidden 状态跟随书目行，不因排序错位
        view.comboBox.setCurrentIndex(3)
        view.Sort(2)
        QCoreApplication.processEvents()
        self.assertEqual(sorted(self.visibleBookIds(view)), ["901", "902", "903", "904", "905"])
        hiddenIds = sorted(table.item(row, 0).text() for row in range(table.rowCount())
                           if table.isRowHidden(row))
        self.assertEqual(hiddenIds, ["906", "907", "908"])
        # 排序后动态刷新：按新的 tableRow 将 idle→done 的 901 行隐藏，其余行不受影响
        statsByBook["901"] = dict(empty_stats("done", 3), doneItems=3, totalChapters=3, doneChapters=3)
        with mock.patch.object(view, "GetEpubStats", wraps=fakeStats) as statsSpy:
            view.UpdateTableItem(tasks["901"])
        self.assertEqual(statsSpy.call_count, 1)
        row901 = tasks["901"].tableRow
        self.assertEqual(table.item(row901, 0).text(), "901")
        self.assertTrue(table.isRowHidden(row901), "排序后 done 行应按新行号隐藏")
        self.assertEqual(table.item(row901, 14).text(), "已完成")
        self.assertEqual(sorted(self.visibleBookIds(view)), ["902", "903", "904", "905"])

    def test_fourth_item_real_epub_stats_states(self):
        view = self.view
        idle = self.make_task("711", [(1, "第1话", 1, 1, 0)], title="idle")
        running = self.make_task("712", [(1, "第1话", 1, 1, 0)], title="running")
        running.epubPending = 1
        partial = self.make_task("713", [(1, "第1话", 1, 1, 0), (2, "第2话", 1, 1, 0)], title="partial")
        self.touch_epub(partial, 1)
        partial_failed = self.make_task("714", [(1, "第1话", 1, 1, 0), (2, "第2话", 1, 1, 0)], title="pfailed")
        self.touch_epub(partial_failed, 1)
        partial_failed.epubFailedKeys = {(2, VARIANT_ORIGINAL)}
        failed = self.make_task("715", [(1, "第1话", 1, 1, 0)], title="failed")
        failed.epubFailedKeys = {(1, VARIANT_ORIGINAL)}
        done = self.make_task("716", [(1, "第1话", 1, 1, 0)], title="done")
        self.touch_epub(done, 1)
        none = self.make_task("717", [(1, "第1话", 1, 0, 0)], title="none")
        order = [idle, running, partial, partial_failed, failed, done, none]
        self.assertEqual([view.GetEpubStats(task)["state"] for task in order],
                         ["idle", "running", "partial", "partial_failed", "failed", "done", "none"])
        rows = {}
        for task in order:
            rows[task.bookId] = self.addRow(view, task)
        view.comboBox.setCurrentIndex(3)
        self.assertEqual(self.visibleBookIds(view), ["711", "712", "713", "714", "715"])
        table = view.tableWidget
        for bookId in ("716", "717"):
            self.assertTrue(table.isRowHidden(rows[bookId]), "%s 不应出现在第 4 项" % bookId)

    def test_dynamic_update_only_refreshes_that_row_and_hides_on_done_reappears_on_idle(self):
        view = self.view
        task = self.make_task("721", [(1, "第1话", 1, 1, 0)], title="动态行")
        other = self.make_task("722", [(1, "第1话", 1, 1, 0)], title="其他行")
        row = self.addRow(view, task)
        otherRow = self.addRow(view, other)
        view.comboBox.setCurrentIndex(3)
        self.assertEqual(self.visibleBookIds(view), ["721", "722"])
        table = view.tableWidget
        # 状态 idle → running：仍可见；只调用 1 次 GetEpubStats，不调 CheckHideItem 全表重算
        with mock.patch.object(view, "GetEpubStats", wraps=view.GetEpubStats) as statsSpy, \
                mock.patch.object(view, "CheckHideItem", side_effect=AssertionError("不应全表重算")):
            task.epubPending = 1
            view.UpdateTableItem(task)
        self.assertEqual(statsSpy.call_count, 1, "动态刷新只应取当前行 1 次 stats")
        self.assertFalse(table.isRowHidden(row))
        self.assertEqual(table.item(row, 14).text(), "导出中")
        self.assertFalse(table.isRowHidden(otherRow), "其他行 hidden 不应被改动")
        # running → done：该行立即隐藏
        path1 = self.touch_epub(task, 1)
        with mock.patch.object(view, "GetEpubStats", wraps=view.GetEpubStats) as statsSpy, \
                mock.patch.object(view, "CheckHideItem", side_effect=AssertionError("不应全表重算")):
            task.epubPending = 0
            view.UpdateTableItem(task)
        self.assertEqual(statsSpy.call_count, 1)
        self.assertTrue(table.isRowHidden(row), "done 行应立即隐藏")
        self.assertEqual(table.item(row, 14).text(), "已完成")
        self.assertEqual(self.visibleBookIds(view), ["722"])
        # done → idle（文件被移除/重新变为未导出）：重新显示
        os.remove(path1)
        with mock.patch.object(view, "GetEpubStats", wraps=view.GetEpubStats) as statsSpy, \
                mock.patch.object(view, "CheckHideItem", side_effect=AssertionError("不应全表重算")):
            view.UpdateTableItem(task)
        self.assertEqual(statsSpy.call_count, 1)
        self.assertFalse(table.isRowHidden(row), "回到 idle 的行应重新显示")
        self.assertEqual(table.item(row, 14).text(), "未导出")
        self.assertEqual(self.visibleBookIds(view), ["721", "722"])
        # 搜索不匹配时，动态更新保持隐藏；匹配后重新显示
        view.lineEdit.setText("动态行")
        self.assertEqual(self.visibleBookIds(view), ["721"])
        view.lineEdit.setText("不存在")
        self.assertEqual(self.visibleBookIds(view), [])
        with mock.patch.object(view, "CheckHideItem", side_effect=AssertionError("不应全表重算")):
            task.epubPending = 1
            view.UpdateTableItem(task)
        self.assertTrue(table.isRowHidden(row), "搜索不匹配的行动态更新后仍应隐藏")
        view.lineEdit.setText("")
        self.assertEqual(self.visibleBookIds(view), ["721", "722"])

    def test_dynamic_partial_to_done_and_back(self):
        view = self.view
        task = self.make_task("731", [(1, "第1话", 1, 1, 0), (2, "第2话", 1, 1, 0)], title="两章")
        self.touch_epub(task, 1)
        self.addRow(view, task)
        view.comboBox.setCurrentIndex(3)
        self.assertFalse(view.tableWidget.isRowHidden(0))
        self.assertEqual(view.tableWidget.item(0, 14).text(), "部分完成")
        self.touch_epub(task, 2)
        view.UpdateTableItem(task)
        self.assertTrue(view.tableWidget.isRowHidden(0), "partial → done 立即隐藏")
        self.assertEqual(view.tableWidget.item(0, 14).text(), "已完成")
        os.remove(self.out_path(task, 2))
        view.UpdateTableItem(task)
        self.assertFalse(view.tableWidget.isRowHidden(0), "done → partial 重新显示")
        self.assertEqual(view.tableWidget.item(0, 14).text(), "部分完成")

    def test_dynamic_refresh_only_when_combo_fourth_and_missing_task_safe(self):
        view = self.view
        task = self.make_task("741", [(1, "第1话", 1, 1, 0)], title="普通")
        row = self.addRow(view, task)
        # 组合框不是第 4 项时，UpdateTableItem 不得因 EPUB 状态改变行可见性
        view.comboBox.setCurrentIndex(0)
        task.epubPending = 1
        view.UpdateTableItem(task)
        self.assertFalse(view.tableWidget.isRowHidden(row))
        task.epubPending = 0
        self.touch_epub(task, 1)
        view.UpdateTableItem(task)
        self.assertFalse(view.tableWidget.isRowHidden(row), "第 1 项下 done 行仍应可见")
        # 缺失 task 兜底：不抛异常，_IsEpubUnfinishedOrFailed(None) → False
        self.assertFalse(view._IsEpubUnfinishedOrFailed(None))
        stats = view.GetEpubStats(None)
        self.assertEqual(stats["totalItems"], 0)
        self.assertEqual(stats["state"], "none")
        table = view.tableWidget
        idle = self.make_task("742", [(1, "第1话", 1, 1, 0)], title="未导出")  # 正常 idle 行对照组
        idleRow = self.addRow(view, idle)
        ghostRow = table.rowCount()
        table.insertRow(ghostRow)
        table.setItem(ghostRow, 0, QTableWidgetItem("ghost-not-in-dict"))
        emptyRow = table.rowCount()
        table.insertRow(emptyRow)   # 连 col0 item 都没有的行
        view.comboBox.setCurrentIndex(3)
        view.CheckHideItem()   # 不抛异常即可
        self.assertTrue(table.isRowHidden(row), "切换到第 4 项后 done 行应隐藏")
        self.assertFalse(table.isRowHidden(idleRow), "idle 行应可见")
        # 缺失书目行 / 无 item 行保持原 hidden 状态（不被误改）
        self.assertFalse(table.isRowHidden(ghostRow))
        self.assertFalse(table.isRowHidden(emptyRow))


class GetEpubRetryItemsTest(UiTestBase):
    """DownloadStatus.GetEpubRetryItems 纯状态层单元测试。"""

    def setUp(self):
        super().setUp()
        self.status = DownloadStatus.__new__(DownloadStatus)

    def test_intersect_failed_with_eligible_preserves_order_and_ignores_ineligible(self):
        task = self.make_task("T1", [(1, "第1话", 1, 1, 1), (2, "第2话", 1, 1, 0)])
        self.seed(task.savePath, "第1话", 1)
        self.seed(task.convertPath, "第1话", 1, ext="png")
        self.seed(task.savePath, "第2话", 1)
        eligible = self.status.GetEpubEligibleItems(task)
        self.assertEqual(eligible, [(1, VARIANT_ORIGINAL), (1, VARIANT_WAIFU2X), (2, VARIANT_ORIGINAL)])
        task.epubFailedKeys = {(2, VARIANT_ORIGINAL), (1, VARIANT_WAIFU2X)}
        self.assertEqual(self.status.GetEpubRetryItems(task),
                         [(1, VARIANT_WAIFU2X), (2, VARIANT_ORIGINAL)])
        # 不在 eligible 的失败 key 被忽略
        task.epubFailedKeys = {(2, VARIANT_WAIFU2X), (1, VARIANT_ORIGINAL), (99, VARIANT_ORIGINAL)}
        self.assertEqual(self.status.GetEpubRetryItems(task), [(1, VARIANT_ORIGINAL)])
        # 不要求 failedKeys 是 set：list 也按 eligible 顺序返回
        task.epubFailedKeys = [(2, VARIANT_ORIGINAL), (1, VARIANT_ORIGINAL)]
        self.assertEqual(self.status.GetEpubRetryItems(task),
                         [(1, VARIANT_ORIGINAL), (2, VARIANT_ORIGINAL)])
        # 不改 failedKeys / eligible
        beforeFailed = set(task.epubFailedKeys)
        beforeEligible = list(self.status.GetEpubEligibleItems(task))
        self.status.GetEpubRetryItems(task)
        self.assertEqual(set(task.epubFailedKeys), beforeFailed)
        self.assertEqual(self.status.GetEpubEligibleItems(task), beforeEligible)

    def test_empty_failed_missing_attr_no_eligible_and_none(self):
        task = self.make_task("T2", [(1, "第1话", 1, 1, 0)])
        self.seed(task.savePath, "第1话", 1)
        self.assertEqual(task.epubFailedKeys, set())
        self.assertEqual(self.status.GetEpubRetryItems(task), [])   # 无 failed
        del task.epubFailedKeys
        self.assertEqual(self.status.GetEpubRetryItems(task), [])   # 旧 harness 无属性
        # 有 failed 但无 eligible
        task2 = self.make_task("T3", [(1, "第1话", 2, 1, 0)])   # 下载未完成 → 不可导出
        task2.epubFailedKeys = {(1, VARIANT_ORIGINAL)}
        self.assertEqual(self.status.GetEpubRetryItems(task2), [])
        # None / 空任务 / 空 epsIds
        self.assertEqual(self.status.GetEpubRetryItems(None), [])
        self.assertEqual(self.status.GetEpubRetryItems(DownloadItem()), [])
        empty = DownloadItem()
        empty.epubFailedKeys = {(1, VARIANT_ORIGINAL)}
        self.assertEqual(self.status.GetEpubRetryItems(empty), [])


class RetryFailedEpubTest(FakeEpubUiBase):
    """DownloadView.RetryFailedEpub：只重试 failed∩eligible，overwrite=True，提示与边界。"""

    def _mixedFixture(self):
        view = self.view
        t1 = self.make_task("101", [(1, "第1话", 1, 1, 0), (2, "第2话", 1, 1, 1), (3, "第3话", 1, 1, 0)], title="甲")
        self.seed(t1.savePath, "第1话", 1)
        self.seed(t1.savePath, "第2话", 1)
        self.seed(t1.convertPath, "第2话", 1, ext="png")
        self.seed(t1.savePath, "第3话", 1)
        untouched = self.touch_epub(t1, 1, VARIANT_ORIGINAL, content=b"EPUB-CH1")   # 成功项，不在 failedKeys
        stale = self.touch_epub(t1, 2, VARIANT_ORIGINAL, content=b"STALE-EPUB")      # 失败项已存在旧文件，overwrite=True 仍应入队
        t1.epubFailedKeys = {(3, VARIANT_ORIGINAL), (2, VARIANT_WAIFU2X), (2, VARIANT_ORIGINAL)}
        t2 = self.make_task("102", [(1, "第1话", 1, 1, 0), (2, "第2话", 1, 1, 0)], title="乙")
        self.seed(t2.savePath, "第1话", 1)
        self.seed(t2.savePath, "第2话", 1)
        t2.epubFailedKeys = {(2, VARIANT_ORIGINAL), (1, VARIANT_ORIGINAL), (1, VARIANT_WAIFU2X), (99, VARIANT_ORIGINAL)}
        r0 = self.addRow(view, t1)
        r1 = self.addRow(view, t2)
        return t1, t2, untouched, stale, r0, r1

    def test_only_failed_eligible_queued_overwrite_true_manual_job_and_batch(self):
        view = self.view
        t1, t2, untouched, stale, r0, r1 = self._mixedFixture()
        beforeFailed1 = set(t1.epubFailedKeys)
        beforeFailed2 = set(t2.epubFailedKeys)
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err, \
                mock.patch.object(view, "UpdateTableItem", wraps=view.UpdateTableItem) as update_spy, \
                mock.patch.object(view, "SetNewStatus") as set_st, \
                mock.patch.object(view, "SetNewCovertStatus") as set_cv, \
                mock.patch.object(view, "ResumeEpubExports", wraps=view.ResumeEpubExports) as resume_spy:
            view.RetryFailedEpub()
        show_err.assert_not_called()
        show_msg.assert_called_once_with("已重试失败 EPUB：原图 4 章、超分 1 章")
        self.assertEqual(resume_spy.call_count, 1, "应先调用一次 ResumeEpubExports")
        expected = [
            ("101", 2, VARIANT_ORIGINAL), ("101", 2, VARIANT_WAIFU2X), ("101", 3, VARIANT_ORIGINAL),
            ("102", 1, VARIANT_ORIGINAL), ("102", 2, VARIANT_ORIGINAL),
        ]
        actual = [(c["bookId"], c["epsId"], c["variant"]) for c in self.fake.calls]
        self.assertEqual(actual, expected, "按表行顺序 + eligible 顺序，只重试 failed∩eligible")
        batches = set()
        for call in self.fake.calls:
            self.assertIs(call["overwrite"], True, "失败重试必须 overwrite=True")
            self.assertIs(call["auto"], False, "失败重试必须 auto=False 手动 job")
            self.assertEqual(call["callBack"], view._OnManualEpubBack)
            job = call["backParam"]
            self.assertIsInstance(job, dict)
            self.assertIs(job, call["backParam"])
            self.assertEqual(job["variant"], call["variant"])
            self.assertEqual(job["bookId"], call["bookId"])
            self.assertEqual(job["epsId"], call["epsId"])
            self.assertIsInstance(job.get("taskId"), int)
            self.assertGreater(job["taskId"], 0)
            self.assertIn("startedAt", job)
            batches.add(id(job["batch"]))
        self.assertEqual(len(batches), 1, "同一批重试应共享同一 batch 计数对象")
        batch = self.fake.calls[0]["backParam"]["batch"]
        self.assertEqual(batch["total"], 5)
        # 已有旧文件的失败项 2 原图：outPath 命中旧文件仍 overwrite=True 入队；成功项第1话绝不在入队中
        staleCall = [c for c in self.fake.calls if (c["bookId"], c["epsId"], c["variant"]) == ("101", 2, VARIANT_ORIGINAL)][0]
        self.assertEqual(staleCall["outPath"], stale)
        self.assertNotIn(("101", 1, VARIANT_ORIGINAL), actual)
        with open(untouched, "rb") as fh:
            self.assertEqual(fh.read(), b"EPUB-CH1")
        with open(stale, "rb") as fh:
            self.assertEqual(fh.read(), b"STALE-EPUB")
        # 不改 failedKeys、不触发下载/超分、pending 与表格更新
        self.assertEqual(t1.epubFailedKeys, beforeFailed1)
        self.assertEqual(t2.epubFailedKeys, beforeFailed2)
        set_st.assert_not_called()
        set_cv.assert_not_called()
        self.assertEqual(t1.status, t1.Success)
        self.assertEqual(t1.convertStatus, t1.ConvertSuccess)
        self.assertEqual(t1.epubPending, 3)
        self.assertEqual(t2.epubPending, 2)
        self.assertGreaterEqual(update_spy.call_count, 2)
        update_spy.assert_any_call(t1)
        update_spy.assert_any_call(t2)
        # 第 4 项筛选下 pending>0 → running 可见；第 4 列状态为导出中
        view.comboBox.setCurrentIndex(3)
        self.assertFalse(view.tableWidget.isRowHidden(r0))
        self.assertFalse(view.tableWidget.isRowHidden(r1))
        self.assertEqual(view.tableWidget.item(r0, 14).text(), "导出中")
        self.assertEqual(view.tableWidget.item(r1, 14).text(), "导出中")

    def test_traverses_hidden_rows_and_ignores_search_filter_and_selection(self):
        view = self.view
        tasks = []
        for idx, (bookId, title, epsId) in enumerate((("201", "甲", 1), ("202", "乙", 2), ("203", "丙", 3))):
            task = self.make_task(bookId, [(epsId, "第{}话".format(epsId), 1, 1, 0)], title=title)
            self.seed(task.savePath, "第{}话".format(epsId), 1)
            task.epubFailedKeys = {(epsId, VARIANT_ORIGINAL)}
            tasks.append(task)
            self.addRow(view, task)
        table = view.tableWidget
        table.setRowHidden(0, True)            # 手动隐藏行
        view.lineEdit.setText("乙")            # 只匹配第 2 行
        view.comboBox.setCurrentIndex(3)
        self.assertEqual(self.visibleBookIds(view), ["202"])
        table.selectRow(1)                     # 选择集不应限制重试范围
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err:
            view.RetryFailedEpub()
        show_err.assert_not_called()
        show_msg.assert_called_once_with("已重试失败 EPUB：原图 3 章、超分 0 章")
        self.assertEqual([(c["bookId"], c["epsId"], c["variant"]) for c in self.fake.calls],
                         [("201", 1, VARIANT_ORIGINAL), ("202", 2, VARIANT_ORIGINAL), ("203", 3, VARIANT_ORIGINAL)])
        for task in tasks:
            self.assertEqual(task.epubPending, 1)
        # 搜索不匹配的行动态更新后保持隐藏；匹配的 202 变为 running 仍可见
        self.assertTrue(table.isRowHidden(0))
        self.assertFalse(table.isRowHidden(1))
        self.assertTrue(table.isRowHidden(2))

    def test_skips_active_failed_keys_and_queues_others(self):
        view = self.view
        t1 = self.make_task("301", [(1, "第1话", 1, 1, 0), (2, "第2话", 1, 1, 0)], title="甲")
        self.seed(t1.savePath, "第1话", 1)
        self.seed(t1.savePath, "第2话", 1)
        t1.epubFailedKeys = {(1, VARIANT_ORIGINAL), (2, VARIANT_ORIGINAL)}
        t2 = self.make_task("302", [(1, "第1话", 1, 1, 0)], title="乙")
        self.seed(t2.savePath, "第1话", 1)
        t2.epubFailedKeys = {(1, VARIANT_ORIGINAL)}
        self.addRow(view, t1)
        self.addRow(view, t2)
        self.fake.active.add(("301", 1, VARIANT_ORIGINAL))
        self.fake.active.add(("302", 1, VARIANT_ORIGINAL))
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err:
            view.RetryFailedEpub()
        show_err.assert_not_called()
        show_msg.assert_called_once_with("已重试失败 EPUB：原图 1 章、超分 0 章")
        self.assertEqual([(c["bookId"], c["epsId"], c["variant"]) for c in self.fake.calls],
                         [("301", 2, VARIANT_ORIGINAL)])
        self.assertEqual(t1.epubPending, 1, "active 的失败项不应计入 pending")
        self.assertEqual(t2.epubPending, 0)
        self.assertIn(("301", 1, VARIANT_ORIGINAL), self.fake.active)
        self.assertIn(("302", 1, VARIANT_ORIGINAL), self.fake.active)

    def test_all_active_or_no_failed_messages_and_no_enqueue(self):
        view = self.view
        # 空表 + 按钮点击连接：没有需要重试的 EPUB 失败项
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err:
            view.epubRetryButton.click()
        self.assertEqual(self.fake.calls, [])
        show_msg.assert_called_once_with("没有需要重试的 EPUB 失败项")
        show_err.assert_not_called()
        # 失败项全部 active：不调 AddEpubTask，提示正在导出中
        t1 = self.make_task("401", [(1, "第1话", 1, 1, 0)], title="全 active")
        self.seed(t1.savePath, "第1话", 1)
        t1.epubFailedKeys = {(1, VARIANT_ORIGINAL)}
        self.addRow(view, t1)
        self.fake.active.add(("401", 1, VARIANT_ORIGINAL))
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg2, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err2:
            view.RetryFailedEpub()
        self.assertEqual(self.fake.calls, [])
        show_msg2.assert_called_once_with("EPUB 正在导出中，请稍候")
        show_err2.assert_not_called()
        self.assertEqual(t1.epubPending, 0)
        self.assertEqual(t1.epubFailedKeys, {(1, VARIANT_ORIGINAL)})
        # 有任务但没有失败项（只有未导出 idle 项）：没有需要重试的 EPUB 失败项
        view2 = self._makeView()
        t2 = self.make_task("402", [(1, "第1话", 1, 1, 0)], title="无失败")
        self.seed(t2.savePath, "第1话", 1)
        self.addRow(view2, t2)
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg3, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err3:
            view2.RetryFailedEpub()
        self.assertEqual(self.fake.calls, [])
        show_msg3.assert_called_once_with("没有需要重试的 EPUB 失败项")
        show_err3.assert_not_called()
        # 有 failed key 但已不在 eligible（章节下载未完成）：同样视为无失败项可重试
        view3 = self._makeView()
        t3 = self.make_task("403", [(1, "第1话", 2, 1, 0)], title="无 eligible")
        t3.epubFailedKeys = {(1, VARIANT_ORIGINAL)}
        self.addRow(view3, t3)
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg4, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err4:
            view3.RetryFailedEpub()
        self.assertEqual(self.fake.calls, [])
        show_msg4.assert_called_once_with("没有需要重试的 EPUB 失败项")
        show_err4.assert_not_called()

    def test_paused_retry_resumes_exports_first_then_queues(self):
        view = self.view
        task = self.make_task("501", [(1, "第1话", 1, 1, 0)], title="暂停恢复")
        self.seed(task.savePath, "第1话", 1)
        task.epubFailedKeys = {(1, VARIANT_ORIGINAL)}
        self.addRow(view, task)
        with mock.patch.object(QtOwner, "ShowMsg") as pause_msg:
            view.PauseAllEpub()
        self.assertEqual(self.fake.pauseCalls, 1)
        self.assertTrue(view._epubPaused)
        pause_msg.assert_called_once_with("已暂停导出 EPUB")
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err, \
                mock.patch.object(view, "ResumeEpubExports", wraps=view.ResumeEpubExports) as resume_spy:
            view.RetryFailedEpub()
        self.assertFalse(view._epubPaused, "重试前应先恢复暂停状态")
        self.assertEqual(self.fake.resumeCalls, 1)
        resume_spy.assert_called_once()
        show_err.assert_not_called()
        show_msg.assert_called_once_with("已重试失败 EPUB：原图 1 章、超分 0 章")
        self.assertEqual(len(self.fake.calls), 1)
        self.assertIs(self.fake.calls[0]["overwrite"], True)
        self.assertIs(self.fake.calls[0]["auto"], False)
        self.assertEqual(task.epubPending, 1)

    def test_success_callback_clears_failed_hides_row_and_failure_allows_retry_again(self):
        view = self.view
        task = self.make_task("601", [(1, "第1话", 1, 1, 0), (2, "第2话", 1, 1, 0)], title="回调")
        self.seed(task.savePath, "第1话", 1)
        self.seed(task.savePath, "第2话", 1)
        task.epubFailedKeys = {(1, VARIANT_ORIGINAL), (2, VARIANT_ORIGINAL)}
        row = self.addRow(view, task)
        view.comboBox.setCurrentIndex(3)
        self.assertFalse(view.tableWidget.isRowHidden(row), "failed 行初始可见")
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg:
            view.RetryFailedEpub()
        show_msg.assert_called_once_with("已重试失败 EPUB：原图 2 章、超分 0 章")
        self.assertEqual(len(self.fake.calls), 2)
        self.assertEqual(task.epubPending, 2)
        self.assertFalse(view.tableWidget.isRowHidden(row))
        job1, job2 = self.fake.calls[0]["backParam"], self.fake.calls[1]["backParam"]
        # 第 1 条失败：failed key 保留；状态仍 running（还有 pending）→ 仍可见
        self.fake.active.discard(("601", 1, VARIANT_ORIGINAL))
        with mock.patch.object(QtOwner, "ShowErrOne") as show_err, \
                mock.patch.object(QtOwner, "ShowMsg") as show_msg_fail:
            view._OnManualEpubBack(Status.Error, job1, "磁盘已满")
        show_err.assert_called_once_with("EPUB 导出失败：磁盘已满")
        show_msg_fail.assert_not_called()
        self.assertEqual(task.epubPending, 1)
        self.assertEqual(task.epubFailedKeys, {(1, VARIANT_ORIGINAL), (2, VARIANT_ORIGINAL)})
        self.assertFalse(view.tableWidget.isRowHidden(row))
        # 失败项仍 failed 且非 active → 允许用户再次点击重试；active 的 (2, 原图) 被跳过
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg2, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err2:
            view.RetryFailedEpub()
        show_err2.assert_not_called()
        show_msg2.assert_called_once_with("已重试失败 EPUB：原图 1 章、超分 0 章")
        self.assertEqual(len(self.fake.calls), 3)
        new_call = self.fake.calls[2]
        self.assertEqual((new_call["bookId"], new_call["epsId"], new_call["variant"]),
                         ("601", 1, VARIANT_ORIGINAL))
        self.assertIs(new_call["overwrite"], True)
        job3 = new_call["backParam"]
        self.assertEqual(task.epubPending, 2)
        # 第 1 批的 (2, 原图) 成功：pending 1、failed 仍有 (1, 原图)、running 仍可见，并弹出第 1 批汇总
        self.touch_epub(task, 2)
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg3, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err3:
            view._OnManualEpubBack(Status.Ok, job2, "ok")
        show_err3.assert_not_called()
        show_msg3.assert_called_once_with("EPUB 导出完成（原图 1 / 超分 0）")
        self.assertEqual(task.epubPending, 1)
        self.assertEqual(task.epubFailedKeys, {(1, VARIANT_ORIGINAL)})
        self.assertFalse(view.tableWidget.isRowHidden(row))
        # 重试的 (1, 原图) 成功：failed 清空、pending 0、全部文件存在 → done 立即隐藏
        self.touch_epub(task, 1)
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg4, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err4:
            view._OnManualEpubBack(Status.Ok, job3, "ok")
        show_err4.assert_not_called()
        show_msg4.assert_called_once_with("EPUB 导出完成（原图 1 / 超分 0）")
        self.assertEqual(task.epubPending, 0)
        self.assertEqual(task.epubFailedKeys, set())
        self.assertTrue(view.tableWidget.isRowHidden(row), "done 后应立即从第 4 项筛选中隐藏")
        self.assertEqual(view.tableWidget.item(row, 14).text(), "已完成")
        self.assertEqual(self.visibleBookIds(view), [])
        # 关闭筛选后该行仍存在且可见
        view.comboBox.setCurrentIndex(0)
        self.assertEqual(self.visibleBookIds(view), ["601"])


if __name__ == "__main__":
    unittest.main()
