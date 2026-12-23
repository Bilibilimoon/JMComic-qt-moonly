# -*- coding: utf-8 -*-
"""R3 测试（二）：下载完成钩子自动导出、手动“导出 EPUB（每章）”、设置/重启边界与真实任务端到端。

全离线：不联网、不读写真实 data/ 与 config.ini（TempConfigCase 临时目录），
Qt 走 offscreen；外部下载/转换/DB 用记录型替身，EPUB 自动/手动路径用真实 TaskEpub + 真实 BuildEpub 验证。
"""
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import unittest
import zipfile
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from PIL import Image
from PySide6.QtCore import QCoreApplication, QPoint
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication

APP = QApplication.instance() or QApplication([])

from config.setting import Setting
from qt_owner import QtOwner
from task.qt_task import QtTaskBase
from task.task_epub import TaskEpub
from task.task_local import TaskLocal
from task.task_upload import TaskUpload
from tools.epub_export import BuildEpubPath, EPUB_BUSY_MESSAGE, VARIANT_ORIGINAL, VARIANT_WAIFU2X
from tools.log import Log
from tools.status import Status
from tools.str import Str
from tools.tool import ToolUtil
from view.download.download_item import DownloadItem, DownloadEpsItem
from view.download.download_status import DownloadStatus
from view.download.download_view import DownloadView

NS_OPF = "{http://www.idpf.org/2007/opf}"
NS_DC = "{http://purl.org/dc/elements/1.1/}"
NS_XHTML = "{http://www.w3.org/1999/xhtml}"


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


def run_events(seconds=0.08):
    deadline = time.time() + seconds
    while time.time() < deadline:
        QCoreApplication.processEvents()
        time.sleep(0.005)
    QCoreApplication.processEvents()


def reset_task_epub():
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


def read_zip_xml(path, name):
    with zipfile.ZipFile(path, "r") as zf:
        return ET.fromstring(zf.read(name))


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
    """只实现 DownloadView.SelectMenu / ClickExportEpub / UpdateTableItem 用到的 tableWidget 接口。"""

    def __init__(self, rows=None, selected=(), clicked=None):
        self.rows = rows or []
        self.selected = list(selected)
        self.clicked = clicked
        self.items = {}

    def setItem(self, row, col, item):
        # R11：_QueueEpubExport/_FinalizeEpubJob 会调用 UpdateTableItem 刷新 EPUB 列；这里只记录不渲染
        self.items[(row, col)] = item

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
    """替换 QMenu：记录弹出的菜单与动作，不真正 exec_。"""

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


class FakeTaskEpub:
    """替换 task.task_epub.TaskEpub：记录入队调用、模拟 active 去重 key 与跳过规则。"""

    def __init__(self, events):
        self.events = events
        self.active = set()
        self.calls = []
        self.nextId = 3000
        self.forceZero = False

    def IsKeyActive(self, key):
        return key in self.active

    def IsBusy(self):
        return bool(self.active)

    def Release(self, key):
        self.active.discard(key)

    def AddEpubTask(self, outPath, imagePaths, metadata=None, **kwargs):
        call = {"outPath": outPath, "imagePaths": list(imagePaths), "metadata": metadata}
        call.update(kwargs)
        self.calls.append(call)
        key = kwargs.get("dedupeKey")
        if key is None:
            key = (str(kwargs.get("bookId", "")), kwargs.get("epsId"), kwargs.get("variant", "original"))
        if self.forceZero or key in self.active:
            return 0
        if kwargs.get("auto") and not kwargs.get("overwrite", True) and os.path.isfile(outPath):
            return 0
        self.active.add(key)
        self.nextId += 1
        self.events.append(("AddEpubTask", str(kwargs.get("variant", "original")), kwargs.get("epsId")))
        return self.nextId


class DownloadStatusHarness(DownloadStatus):
    """绕过 DownloadStatus.__init__（不建 DB/定时器/UI），保留真实状态机与回调链。"""

    def __init__(self):
        QtTaskBase.__init__(self)
        self.db = mock.MagicMock()
        self.downloadingList = []
        self.downloadList = []
        self.downloadDict = {}
        self.convertList = []
        self.convertingList = []
        self.addedBooks = []
        self.addedConverts = []
        self.tableUpdates = 0
        self.events = []

    def UpdateTableItem(self, task):
        self.tableUpdates += 1

    def AddDownloadBook(self, *args, **kwargs):
        self.addedBooks.append((args, kwargs))
        self.events.append(("AddDownloadBook", args[1] if len(args) > 1 else None,
                            args[2] if len(args) > 2 else None))
        return 900 + len(self.addedBooks)

    def AddConvertTaskByPath(self, *args, **kwargs):
        self.addedConverts.append((args, kwargs))
        self.events.append(("AddConvertTaskByPath", args[0] if args else None, args[1] if len(args) > 1 else None))
        return 800 + len(self.addedConverts)


class IntegrationBase(unittest.TestCase):
    """公共夹具：临时目录、造图、构造 DownloadItem、隔离配置。"""

    TOUCHED_SETTINGS = (
        Setting.EpubAutoAfterDownload, Setting.SaveNameWithJM,
        Setting.SaveNameType, Setting.SavePath,
    )

    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-r3-int-")
        self._cfgPatcher = mock.patch.object(Setting, "GetConfigPath", return_value=self.tmpDir)
        self._cfgPatcher.start()
        Setting.InitLoadSetting()
        Str.Reload()

    def tearDown(self):
        self._cfgPatcher.stop()
        for setting in self.TOUCHED_SETTINGS:
            reset_setting_value(setting)
        shutil.rmtree(self.tmpDir, ignore_errors=True)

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

    def seed_corrupt(self, root, title, count):
        chapterDir = os.path.join(root, ToolUtil.GetCanSaveName(title))
        os.makedirs(chapterDir, exist_ok=True)
        for i in range(1, count + 1):
            with open(os.path.join(chapterDir, "{:04d}.jpg".format(i)), "wb") as fh:
                fh.write(b"not a real image " + bytes([i]))

    def make_task(self, bookId, specs, title="作品名", author="作者", bookDir=None):
        """specs: [(epsId, epsTitle, picCnt, downloaded, converted), ...]"""
        if bookDir is None:
            bookDir = os.path.join(self.tmpDir, "commies", "[JM{}] {}".format(bookId, title))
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
        task.curDownloadEpsId = task.epsIds[0] if task.epsIds else -1
        task.curConvertEpsId = task.epsIds[0] if task.epsIds else -1
        return task

    def out_path(self, task, epsId, variant=VARIANT_ORIGINAL):
        return BuildEpubPath(task.savePath, task.epsInfo[epsId].epsTitle, epsId, variant,
                             bookTitle=task.title, bookId=task.bookId)


# =========================================================================
# A. 下载/转换完成钩子 → 自动导出（替身 TaskEpub）
# =========================================================================

class AutoHookTest(IntegrationBase):
    def setUp(self):
        super().setUp()
        self.harness = DownloadStatusHarness()
        self.harness.db.AddDownloadDB.side_effect = lambda task: self.harness.events.append(
            ("AddDownloadDB", str(task.bookId)))
        self.harness.db.AddDownloadEpsDB.side_effect = lambda info: self.harness.events.append(
            ("AddDownloadEpsDB", str(info.bookId), info.epsId))
        self.fake = FakeTaskEpub(self.harness.events)
        self._tp = mock.patch("task.task_epub.TaskEpub", return_value=self.fake)
        self._tp.start()
        self.addCleanup(self._tp.stop)
        self.calls = self.fake.calls

    def _add(self, task, status, convertStatus=None):
        task.status = status
        task.convertStatus = convertStatus if convertStatus is not None else task.Waiting
        self.harness.downloadDict[task.bookId] = task
        return task

    def test_download_complete_ok_triggers_auto_when_chapter_first_completes(self):
        task = self.make_task("77", [(5, "第5话", 2, 1, 0), (6, "第6话", 2, 0, 0)])
        p5 = self.seed(task.savePath, "第5话", 2)
        p6 = self.seed(task.savePath, "第6话", 2)
        self._add(task, task.Downloading, task.Waiting)
        self.harness.downloadingList.append(task)

        # 第一次回调：第 5 章最后一页完成 → 本章完成，但整本状态仍是 Downloading（不能按 Success 判章完成）
        self.harness.DownloadCompleteCallBack(None, Status.Ok, "77")
        self.assertEqual(task.curDownloadEpsId, 6)
        self.assertEqual(task.status, task.Downloading)
        self.assertEqual(len(self.harness.addedBooks), 1)
        bookArgs, bookKw = self.harness.addedBooks[0]
        self.assertEqual(bookArgs[1], 6)
        self.assertEqual(bookArgs[2], 0)
        self.assertEqual(bookKw["savePath"], os.path.join(task.savePath, "第6话", "0001"))
        self.assertEqual(len(self.calls), 1, "第 5 章完成应立即触发一次自动导出（即使整本尚未完成）")
        call = self.calls[0]
        self.assertEqual(call["outPath"], self.out_path(task, 5, VARIANT_ORIGINAL))
        self.assertEqual(call["imagePaths"], [os.path.abspath(p) for p in p5])
        self.assertEqual(list(call["missingPages"]), [])
        self.assertEqual(call["metadata"].title, "作品名")
        self.assertEqual(call["metadata"].chapterTitle, "第5话")
        self.assertEqual(call["metadata"].author, "作者")
        self.assertEqual(call["metadata"].bookId, "77")
        self.assertEqual(call["metadata"].epsId, 5)
        self.assertEqual(call["metadata"].variant, VARIANT_ORIGINAL)
        self.assertEqual(call["bookId"], "77")
        self.assertEqual(call["epsId"], 5)
        self.assertEqual(call["variant"], VARIANT_ORIGINAL)
        self.assertIs(call["auto"], True)
        self.assertIs(call["overwrite"], False)
        self.assertEqual(call["dedupeKey"], ("77", 5, VARIANT_ORIGINAL))
        # R11：自动回调用 job 字典做完成态结算（不再为 None），手动 batch 的 backParam 另有断言
        self.assertIsInstance(call["backParam"], dict)
        self.assertEqual(call["backParam"].get("bookId"), "77")
        self.assertEqual(call["backParam"].get("epsId"), 5)
        self.assertEqual(call["backParam"].get("variant"), VARIANT_ORIGINAL)
        self.assertIs(call["backParam"].get("auto"), True)
        self.assertEqual(call["callBack"], self.harness._OnAutoEpubBack)
        # 顺序：先记 DB/更新状态，再入队导出（自动导失败不会影响已完成的下载状态）
        kinds = [e[0] for e in self.harness.events]
        self.assertIn("AddDownloadBook", kinds)
        self.assertIn("AddDownloadDB", kinds)
        self.assertIn("AddEpubTask", kinds)
        self.assertLess(kinds.index("AddDownloadBook"), kinds.index("AddEpubTask"))
        self.assertLess(kinds.index("AddDownloadDB"), kinds.index("AddEpubTask"))

        # 第二次回调：第 6 章第 1 页完成 → 章未完成，不导
        self.harness.DownloadCompleteCallBack(None, Status.Ok, "77")
        self.assertEqual(task.curDownloadEpsId, 6)
        self.assertEqual(task.status, task.Downloading)
        self.assertEqual(len(self.calls), 1, "章节未完成不应触发导出")
        self.assertEqual(len(self.harness.addedBooks), 2)

        # 第三次回调：第 6 章完成（最后一章）→ status 变 Success，也触发该章导出
        self.harness.DownloadCompleteCallBack(None, Status.Ok, "77")
        self.assertEqual(task.status, task.Success)
        self.assertEqual(len(self.harness.addedBooks), 2, "最后一章完成后不应再排下载")
        self.assertEqual(len(self.calls), 2)
        call6 = self.calls[1]
        self.assertEqual(call6["outPath"], self.out_path(task, 6, VARIANT_ORIGINAL))
        self.assertEqual(call6["imagePaths"], [os.path.abspath(p) for p in p6])
        self.assertEqual(call6["epsId"], 6)
        self.assertEqual(call6["metadata"].chapterTitle, "第6话")
        self.assertIs(call6["auto"], True)
        self.assertEqual(task.epsIds, [5, 6])

    def test_cache_branch_triggers_auto_and_keeps_reschedule_return_path(self):
        task = self.make_task("78", [(3, "第3话", 2, 1, 0), (4, "第4话", 1, 0, 0)])
        p3 = self.seed(task.savePath, "第3话", 2)
        p4 = self.seed(task.savePath, "第4话", 1)
        self._add(task, task.Downloading, task.Waiting)
        self.harness.downloadingList.append(task)

        # Cache 分支：命中缓存的最后一页；newStatus 仍 Downloading（下一章刚开始）
        self.harness.DownloadStCallBack({"st": Str.Cache}, "78")
        self.assertEqual(task.curDownloadEpsId, 4)
        self.assertEqual(task.status, task.Downloading)
        self.assertEqual(len(self.harness.addedBooks), 1, "应保留原有继续排下一章的路径")
        args, kw = self.harness.addedBooks[0]
        self.assertEqual((args[1], args[2]), (4, 0))
        self.assertEqual(kw["savePath"], os.path.join(task.savePath, "第4话", "0001"))
        self.assertEqual(len(self.calls), 1)
        call = self.calls[0]
        self.assertEqual(call["epsId"], 3)
        self.assertEqual(call["outPath"], self.out_path(task, 3, VARIANT_ORIGINAL))
        self.assertEqual(call["imagePaths"], [os.path.abspath(p) for p in p3])
        self.assertIs(call["auto"], True)
        self.assertEqual(call["callBack"], self.harness._OnAutoEpubBack)
        self.assertEqual(call["dedupeKey"], ("78", 3, VARIANT_ORIGINAL))
        # 既有 Cache 分支不调 UpdateTaskDB/AddDownloadDB（保持原行为，不额外扩展）
        self.assertFalse(self.harness.db.AddDownloadDB.called)
        self.assertFalse(self.harness.db.AddDownloadEpsDB.called)
        # 第 4 章刚排下一张，不应导出
        self.assertTrue(all(c["epsId"] == 3 for c in self.calls))

        # 第二次 Cache：第 4 章唯一一页完成 → 整本 Success；不重排下载，但仍导出第 4 章
        self.harness.DownloadStCallBack({"st": Str.Cache}, "78")
        self.assertEqual(task.status, task.Success)
        self.assertEqual(len(self.harness.addedBooks), 1)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.calls[1]["epsId"], 4)
        self.assertEqual(self.calls[1]["outPath"], self.out_path(task, 4, VARIANT_ORIGINAL))
        self.assertEqual(self.calls[1]["imagePaths"], [os.path.abspath(p) for p in p4])

    def test_auto_switch_off_blocks_original_and_convert_then_on_works(self):
        Setting.EpubAutoAfterDownload.SetValue(0)
        self.assertEqual(Setting.EpubAutoAfterDownload.value, 0)

        # 原图：DownloadCompleteCallBack Ok
        t1 = self.make_task("81", [(5, "第5话", 1, 0, 0)])
        self.seed(t1.savePath, "第5话", 1)
        self._add(t1, t1.Downloading, t1.Waiting)
        self.harness.DownloadCompleteCallBack(None, Status.Ok, "81")
        self.assertEqual(t1.status, t1.Success)
        self.assertEqual(self.calls, [], "开关为 0 时下载完成不得自动导出")
        # 原图：Cache 分支
        t2 = self.make_task("82", [(7, "第7话", 1, 0, 0)])
        self.seed(t2.savePath, "第7话", 1)
        self._add(t2, t2.Downloading, t2.Waiting)
        self.harness.DownloadStCallBack({"st": Str.Cache}, "82")
        self.assertEqual(t2.status, t2.Success)
        self.assertEqual(self.calls, [], "开关为 0 时 Cache 完成不得自动导出")
        # 超分：AddItemConvertBack Ok
        t3 = self.make_task("83", [(8, "第8话", 1, 1, 0)])
        self.seed(t3.savePath, "第8话", 1)
        self.seed(t3.convertPath, "第8话", 1)
        self._add(t3, t3.Success, t3.Converting)
        self.harness.convertingList.append(t3)
        self.harness.AddItemConvertBack(None, Status.Ok, "83", 1.0)
        self.assertEqual(t3.convertStatus, t3.ConvertSuccess)
        self.assertEqual(self.calls, [], "开关为 0 时超分完成不得自动导出")

        # 打开开关后新建任务 → 恢复自动（开关在完成时实时读取）
        Setting.EpubAutoAfterDownload.SetValue(1)
        t4 = self.make_task("84", [(9, "第9话", 1, 0, 0)])
        self.seed(t4.savePath, "第9话", 1)
        self._add(t4, t4.Downloading, t4.Waiting)
        self.harness.DownloadCompleteCallBack(None, Status.Ok, "84")
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0]["epsId"], 9)
        self.assertEqual(self.calls[0]["variant"], VARIANT_ORIGINAL)

    def test_convert_hook_triggers_waifu2x_independently_of_whole_book_success(self):
        task = self.make_task("85", [(2, "第2话", 2, 2, 1), (3, "第3话", 2, 2, 0)])
        p2 = self.seed(task.savePath, "第2话", 2)
        self.seed(task.convertPath, "第2话", 2, ext="png", color=(20, 180, 60))
        p3o = self.seed(task.savePath, "第3话", 2)
        self.seed(task.convertPath, "第3话", 2, ext="png", color=(20, 180, 60))
        self._add(task, task.Success, task.Converting)
        self.harness.convertingList.append(task)
        # 原图版 第2话 已有输出 → 自动跳过（测试“已有输出跳过”同时验证超分版仍入队）
        orig2 = self.out_path(task, 2, VARIANT_ORIGINAL)
        os.makedirs(os.path.dirname(orig2), exist_ok=True)
        with open(orig2, "wb") as fh:
            fh.write(b"OLD-EPUB")

        self.harness.AddItemConvertBack(None, Status.Ok, "85", 1.5)

        # 第 2 章转换完成；因为还有第 3 章待转，newState 是 Converting（不是整本 ConvertSuccess）
        self.assertEqual(task.epsInfo[2].curPreConvertId, 2)
        self.assertEqual(task.curConvertEpsId, 3)
        self.assertEqual(task.convertStatus, task.Converting)
        self.assertEqual(len(self.harness.addedConverts), 1, "应继续排第 3 章转换")
        convArgs, convKw = self.harness.addedConverts[0]
        self.assertEqual(convArgs[0], os.path.join(task.savePath, "第3话", "0001"))
        self.assertEqual(convArgs[1], os.path.join(task.convertPath, "第3话", "0001"))
        self.assertEqual(convArgs[2], self.harness.AddItemConvertBack)
        self.assertEqual(convArgs[3], "85")
        self.assertEqual(convKw.get("otherParams"), {"bookId": "85", "type": "download"})

        self.assertEqual(open(orig2, "rb").read(), b"OLD-EPUB", "自动导出已有输出必须跳过且不覆盖")
        self.assertEqual(len(self.calls), 1, "原图已有输出跳过；仅应入队第 2 章超分版")
        call = self.calls[0]
        self.assertEqual(call["variant"], VARIANT_WAIFU2X)
        self.assertEqual(call["epsId"], 2)
        self.assertEqual(call["outPath"], self.out_path(task, 2, VARIANT_WAIFU2X))
        self.assertEqual(call["imagePaths"],
                         [os.path.join(task.convertPath, "第2话", "0001.png"),
                          os.path.join(task.convertPath, "第2话", "0002.png")])
        self.assertEqual(call["metadata"].variant, VARIANT_WAIFU2X)
        self.assertEqual(call["metadata"].chapterTitle, "第2话")
        self.assertEqual(call["dedupeKey"], ("85", 2, VARIANT_WAIFU2X))
        self.assertIs(call["auto"], True)
        self.assertIs(call["overwrite"], False)
        self.assertEqual(call["callBack"], self.harness._OnAutoEpubBack)
        self.assertEqual(list(call["missingPages"]), [])
        kinds = [e[0] for e in self.harness.events]
        self.assertLess(kinds.index("AddDownloadDB"), kinds.index("AddEpubTask"), "DB 更新应在入队之前")
        self.assertIn("AddConvertTaskByPath", kinds)
        self.assertNotIn(3, [c["epsId"] for c in self.calls])

    def test_convert_last_chapter_success_triggers_waifu2x(self):
        task = self.make_task("86", [(2, "第2话", 1, 0, 0)])
        # 下载未完成（downloaded=0），转换完成（converted→1）且 waifu2x 图齐全：仅超分版入队
        wp = self.seed(task.convertPath, "第2话", 1, ext="png", color=(20, 180, 60))
        self._add(task, task.Waiting, task.Converting)
        self.harness.convertingList.append(task)
        self.harness.AddItemConvertBack(None, Status.Ok, "86", 2.0)
        self.assertEqual(task.convertStatus, task.ConvertSuccess)
        self.assertEqual(task.epsInfo[2].curPreConvertId, 1)
        self.assertEqual(task.curConvertEpsId, 2)
        self.assertNotIn(task, self.harness.convertingList)
        self.assertEqual(len(self.harness.addedConverts), 0)
        self.assertEqual(len(self.calls), 1)
        call = self.calls[0]
        self.assertEqual(call["variant"], VARIANT_WAIFU2X)
        self.assertEqual(call["outPath"], self.out_path(task, 2, VARIANT_WAIFU2X))
        self.assertEqual(call["imagePaths"], [os.path.abspath(wp[0])])
        self.assertEqual(call["metadata"].epsId, 2)

    def test_waifu2x_images_incomplete_not_queued_until_complete(self):
        task = self.make_task("87", [(2, "第2话", 2, 2, 1)])
        self.seed(task.savePath, "第2话", 2)
        self.seed(task.convertPath, "第2话", 1, ext="png", color=(20, 180, 60))  # 缺 0002
        self._add(task, task.Success, task.Converting)
        self.harness.convertingList.append(task)
        orig2 = self.out_path(task, 2, VARIANT_ORIGINAL)
        os.makedirs(os.path.dirname(orig2), exist_ok=True)
        with open(orig2, "wb") as fh:
            fh.write(b"OLD-EPUB")

        self.harness.AddItemConvertBack(None, Status.Ok, "87", 1.2)
        self.assertEqual(task.epsInfo[2].curPreConvertId, 2)
        self.assertEqual(task.convertStatus, task.ConvertSuccess)
        self.assertEqual(self.calls, [], "waifu2x 图不齐时不得入队超分版（原图已有输出跳过）")
        self.assertEqual(open(orig2, "rb").read(), b"OLD-EPUB")

        # 补齐缺图后再次触发该章检查（例如人工重试）→ 超分版入队且 imagePaths 齐全
        self.seed(task.convertPath, "第2话", 1, start=2, ext="png", color=(20, 180, 60))
        self.assertEqual(self.calls, [])
        queued = self.harness._OnEpsProgress(task, 2)
        self.assertEqual(len(queued), 1)
        self.assertEqual(len(self.calls), 1)
        call = self.calls[0]
        self.assertEqual(call["variant"], VARIANT_WAIFU2X)
        self.assertEqual([os.path.basename(x) for x in call["imagePaths"]], ["0001.png", "0002.png"])
        self.assertEqual(list(call["missingPages"]), [])

    def test_original_missing_or_empty_images_still_queued_for_worker(self):
        # 缺图：缺 0003 → 入队（缺页逐页跳过，由 worker 告警）；首达章完成后由 worker 判定有效图
        t1 = self.make_task("88", [(2, "第2话", 3, 3, 0)])
        present = self.seed(t1.savePath, "第2话", 2)
        self._add(t1, t1.Downloading, t1.Waiting)
        self.harness.DownloadCompleteCallBack(None, Status.Ok, "88")
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0]["imagePaths"], [os.path.abspath(p) for p in present])
        self.assertEqual(list(self.calls[0]["missingPages"]), [3])
        self.assertIs(self.calls[0]["auto"], True)
        self.assertEqual(self.calls[0]["overwrite"], False)

        # 空章（一章图片全缺）：仍入队，imagePaths 为空，由 worker 报“无有效图”走失败提示
        t2 = self.make_task("89", [(4, "第4话", 2, 2, 0)])
        self._add(t2, t2.Downloading, t2.Waiting)
        self.harness.DownloadCompleteCallBack(None, Status.Ok, "89")
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.calls[1]["imagePaths"], [])
        self.assertEqual(list(self.calls[1]["missingPages"]), [1, 2])
        self.assertEqual(self.calls[1]["epsId"], 4)
        self.assertIs(self.calls[1]["auto"], True)

    def test_auto_existing_output_skipped_silently(self):
        task = self.make_task("90", [(2, "第2话", 1, 0, 0)])
        self.seed(task.savePath, "第2话", 1)
        self._add(task, task.Downloading, task.Waiting)
        out = self.out_path(task, 2, VARIANT_ORIGINAL)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "wb") as fh:
            fh.write(b"OLD-EPUB")
        with mock.patch.object(Log, "Info") as log_info:
            self.harness.DownloadCompleteCallBack(None, Status.Ok, "90")
        self.assertEqual(task.status, task.Success)
        self.assertEqual(self.calls, [])
        self.assertEqual(open(out, "rb").read(), b"OLD-EPUB")
        self.assertTrue(any("已存在" in str(c.args[0]) for c in log_info.call_args_list if c.args))

    def test_old_book_resume_only_exports_newly_completed_chapter(self):
        # 旧书续下新章：第 2 话早已完成（不会补导），本次只完成第 3 话 → 只导第 3 话
        task = self.make_task("99", [(2, "第2话", 2, 2, 0), (3, "第3话", 1, 0, 0)])
        self.seed(task.savePath, "第2话", 2)
        p3 = self.seed(task.savePath, "第3话", 1)
        self._add(task, task.Downloading, task.Waiting)
        self.harness.downloadingList.append(task)
        task.curDownloadEpsId = 3  # 续传时 DownloadInit 已跳过完成的第 2 话
        task.curConvertEpsId = 3
        self.harness.DownloadCompleteCallBack(None, Status.Ok, "99")
        self.assertEqual(task.status, task.Success)
        self.assertEqual([c["epsId"] for c in self.calls], [3], "旧书已完成章节不应被补导，只导本次完成的新章")
        self.assertEqual(self.calls[0]["imagePaths"], [os.path.abspath(p3[0])])
        self.assertEqual(self.calls[0]["outPath"], self.out_path(task, 3, VARIANT_ORIGINAL))
        self.assertIs(self.calls[0]["auto"], True)

    def test_skip_cur_eps_blank_chapter_not_exported(self):
        task = self.make_task("91", [(5, "第5话", 0, 0, 0), (6, "第6话", 1, 0, 0)])
        p6 = self.seed(task.savePath, "第6话", 1)
        Setting.SavePath.SetValue(self.tmpDir)
        self._add(task, task.Downloading, task.Waiting)
        self.harness.downloadingList.append(task)

        # 空白章节：SkipCurEps 把 5 从 epsIds 移除 → 不导出，继续排第 6 章下载
        self.harness.DownloadStCallBack({"st": Str.SpaceEps}, "91")
        self.assertEqual(task.epsIds, [6])
        self.assertEqual(task.curDownloadEpsId, 6)
        self.assertEqual(task.status, task.Downloading)
        self.assertEqual(len(self.harness.addedBooks), 1)
        self.assertEqual(self.harness.addedBooks[0][0][1], 6)
        self.assertEqual(self.calls, [], "空白章节跳过不得自动导出")
        # 即使对已移除的空章调用检查也不导
        self.assertEqual(self.harness._OnEpsProgress(task, 5), [])
        self.assertEqual(self.calls, [])

        # 第 6 章完成后正常导出（仅 6）
        self.harness.DownloadCompleteCallBack(None, Status.Ok, "91")
        self.assertEqual(task.status, task.Success)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0]["epsId"], 6)
        self.assertEqual(self.calls[0]["imagePaths"], [os.path.abspath(p6[0])])

    def test_hook_guards_and_bookmgr_metadata(self):
        task = self.make_task("92", [(2, "第2话", 1, 1, 0), (3, "", 1, 1, 0), (4, "第4话", 0, 0, 0)])
        self.seed(task.savePath, "第2话", 1)
        self._add(task, task.Success, task.Waiting)
        # 无 epsInfo / epsTitle 为空 / picCnt=0 / epsId 不在 epsIds：一律不导
        self.assertEqual(self.harness._OnEpsProgress(None, 2), [])
        self.assertEqual(self.harness._OnEpsProgress(task, 999), [])
        self.assertEqual(self.harness._OnEpsProgress(task, 3), [])
        self.assertEqual(self.harness._OnEpsProgress(task, 4), [])
        self.assertEqual(self.calls, [])

        # BookMgr 内存书信息可用时补全元数据（不联网）
        task.title = ""
        task.author = ""
        fakeBook = SimpleNamespace(
            baseInfo=SimpleNamespace(title="书库书名", author="书库作者", tagList=["标签一", "标签二"]),
            pageInfo=SimpleNamespace(des="书库简介"),
        )
        with mock.patch("tools.book.BookMgr") as bookMgr:
            bookMgr.return_value.GetBook.return_value = fakeBook
            queued = self.harness._OnEpsProgress(task, 2)
        self.assertEqual(len(queued), 1)
        self.assertEqual(len(self.calls), 1)
        meta = self.calls[0]["metadata"]
        self.assertEqual(meta.title, "书库书名")
        self.assertEqual(meta.author, "书库作者")
        self.assertEqual(meta.description, "书库简介")
        self.assertEqual(tuple(meta.tags), ("标签一", "标签二"))
        bookMgr.return_value.GetBook.assert_called_with("92")
        # BookMgr 异常/无书：用 task 字段兜底，不影响导出
        self.fake.Release(("92", 2, VARIANT_ORIGINAL))
        task.title = "内存书名"
        task.author = "内存作者"
        with mock.patch("tools.book.BookMgr") as bookMgr:
            bookMgr.return_value.GetBook.side_effect = RuntimeError("db broken")
            self.assertEqual(len(self.harness._OnEpsProgress(task, 2)), 1)
        self.assertEqual(self.calls[1]["metadata"].title, "内存书名")
        self.assertEqual(self.calls[1]["metadata"].author, "内存作者")
        self.assertEqual(self.calls[1]["metadata"].description, "")
        self.assertEqual(tuple(self.calls[1]["metadata"].tags), ())

    def test_restart_old_book_does_not_auto_export(self):
        # 1) TimeOutHandler 续跑一本早就下载/转换完成的旧书：状态初始化置 Success/ConvertSuccess，不触发导出
        old = self.make_task("93", [(2, "第2话", 2, 2, 2)])
        self.seed(old.savePath, "第2话", 2)
        self.seed(old.convertPath, "第2话", 2, ext="png", color=(20, 180, 60))
        old.status = old.Waiting
        old.convertStatus = old.Waiting
        Setting.SavePath.SetValue(self.tmpDir)
        self.harness.downloadDict[old.bookId] = old
        self.harness.downloadList.append(old)
        self.harness.convertList.append(old)
        self.harness.TimeOutHandler()
        self.assertEqual(old.status, old.Success)
        self.assertEqual(old.convertStatus, old.ConvertSuccess)
        self.assertEqual(self.calls, [], "旧书 TimeOutHandler 续跑不得自动导出")
        self.assertFalse(os.path.isdir(os.path.join(os.path.dirname(old.savePath), "epub")))

        # 2) RepairData（启动加载旧记录时由 DownloadView.__init__ 调用）：只修状态，不入队
        old.status = str(Str.Success)
        old.convertStatus = str(Str.ConvertSuccess)
        view = DownloadView.__new__(DownloadView)
        view.RepairData(old)
        self.assertEqual(old.status, old.Success)
        self.assertEqual(old.convertStatus, old.ConvertSuccess)
        self.assertEqual(self.calls, [])

        # 3) 真实 LoadDownload（启动时从 DB 读旧任务）不触发导出：DownloadView.__init__ 用替身数据走完整流程
        old2 = self.make_task("94", [(3, "第3话", 1, 1, 1)])
        self.seed(old2.savePath, "第3话", 1)
        old2.status = str(Str.Success)
        old2.convertStatus = str(Str.ConvertSuccess)
        with mock.patch("view.download.download_status.DownloadDb") as dbCls:
            dbCls.return_value.LoadDownload.return_value = {"94": old2}
            view2 = DownloadView()
            try:
                run_events(0.05)
                self.assertEqual(self.calls, [], "启动 LoadDownload/RepairData 旧记录不得自动导出")
                self.assertEqual(old2.status, old2.Success)
                self.assertFalse(os.path.isdir(os.path.join(os.path.dirname(old2.savePath), "epub")))
            finally:
                view2.close()
                view2.deleteLater()
                QCoreApplication.processEvents()


# =========================================================================
# B. 真实 TaskEpub 自动导出端到端（成功静默 / 失败提示 / 不改下载状态）
# =========================================================================

class RealAutoExportTest(IntegrationBase):
    def setUp(self):
        super().setUp()
        reset_task_epub()
        Setting.EpubAutoAfterDownload.SetValue(1)
        self.harness = DownloadStatusHarness()
        self.harness.db.AddDownloadDB.side_effect = lambda task: self.harness.events.append(
            ("AddDownloadDB", str(task.bookId)))

    def tearDown(self):
        reset_task_epub()
        super().tearDown()

    def _add(self, task, status, convertStatus):
        task.status = status
        task.convertStatus = convertStatus
        self.harness.downloadDict[task.bookId] = task
        return task

    def test_auto_success_is_silent_logs_info_and_exports_valid_epub(self):
        task = self.make_task("95", [(2, "第2话", 2, 1, 0)])
        pngs = self.seed(task.savePath, "第2话", 2, ext="png", color=(30, 60, 200))
        self._add(task, task.Downloading, task.Waiting)
        self.harness.downloadingList.append(task)
        out = self.out_path(task, 2, VARIANT_ORIGINAL)

        with mock.patch.object(QtOwner, "ShowErrOne") as show_err, \
                mock.patch.object(QtOwner, "ShowMsg") as show_msg, \
                mock.patch.object(Log, "Info") as log_info:
            self.harness.DownloadCompleteCallBack(None, Status.Ok, "95")
            self.assertEqual(task.status, task.Success)
            self.assertTrue(wait_until(
                lambda: os.path.isfile(out) and not TaskEpub().IsBusy()
                and any("自动导出完成" in str(c.args[0]) for c in log_info.call_args_list if c.args),
                timeout=10), "自动导出未在超时内完成")
            run_events(0.1)

            show_err.assert_not_called()
            show_msg.assert_not_called()
            self.assertTrue(os.path.isfile(out))
            self.assertFalse(any(".part-" in n for n in os.listdir(os.path.dirname(out))))
            log_texts = [str(c.args[0]) for c in log_info.call_args_list if c.args]
            self.assertTrue(any("EPUB 导出完成" in t for t in log_texts), log_texts)
            self.assertTrue(any("EPUB 自动导出完成" in t for t in log_texts), log_texts)

        # ZIP/OPF 校验
        with zipfile.ZipFile(out, "r") as zf:
            imgs = sorted(n for n in zf.namelist() if n.startswith("OEBPS/images/"))
            self.assertEqual(imgs, ["OEBPS/images/p0001.png", "OEBPS/images/p0002.png"])
            with open(pngs[0], "rb") as fh:
                self.assertEqual(zf.read("OEBPS/images/p0001.png"), fh.read())
            self.assertEqual(zf.read("mimetype"), b"application/epub+zip")
        opf = read_zip_xml(out, "OEBPS/content.opf")
        self.assertEqual(opf.find(NS_OPF + "metadata/" + NS_DC + "title").text, "作品名 - 第2话")
        self.assertEqual(opf.find(NS_OPF + "metadata/" + NS_DC + "identifier").text, "urn:jmcomic:95:2")
        # 自动导出不改变下载状态/进度、不重排下载
        self.assertEqual(task.status, task.Success)
        self.assertEqual(task.curDownloadEpsId, 2)
        self.assertEqual(task.epsInfo[2].curPreDownloadIndex, 2)
        self.assertEqual(self.harness.addedBooks, [])
        self.assertTrue(self.harness.db.AddDownloadDB.called)

    def test_auto_failure_shows_one_error_and_keeps_download_flow_state(self):
        task = self.make_task("96", [(3, "第3话", 1, 0, 0), (4, "第4话", 1, 0, 0)])
        # 第 3 话目录为空（无有效图）→ 自动导出失败；第 4 话正常排下载
        self.seed(task.savePath, "第4话", 1)
        self._add(task, task.Downloading, task.Waiting)
        self.harness.downloadingList.append(task)
        out3 = self.out_path(task, 3, VARIANT_ORIGINAL)

        with mock.patch.object(QtOwner, "ShowErrOne") as show_err, \
                mock.patch.object(QtOwner, "ShowMsg") as show_msg, \
                mock.patch.object(Log, "Info") as log_info:
            self.harness.DownloadCompleteCallBack(None, Status.Ok, "96")
            # 下载状态机不受导出影响：第 3 章完成、推进到第 4 章并排下一张
            self.assertEqual(task.status, task.Downloading)
            self.assertEqual(task.curDownloadEpsId, 4)
            self.assertEqual(len(self.harness.addedBooks), 1)
            self.assertTrue(wait_until(lambda: show_err.called, timeout=10), "自动导出失败未提示")
            run_events(0.1)

            show_msg.assert_not_called()
            self.assertEqual(show_err.call_count, 1)
            errMsg = show_err.call_args.args[0]
            self.assertIn("EPUB 自动导出失败", errMsg)
            self.assertIn("没有可导出的有效图片", errMsg)
            self.assertFalse(any("自动导出完成" in str(c.args[0])
                                 for c in log_info.call_args_list if c.args))
            self.assertFalse(os.path.exists(out3))
        self.assertEqual(task.status, task.Downloading)
        self.assertEqual(task.curDownloadEpsId, 4)
        self.assertEqual(task.epsInfo[3].curPreDownloadIndex, 1)
        self.assertEqual(self.harness.addedBooks[0][0][1], 4)
        self.assertTrue(self.harness.db.AddDownloadDB.called)

    def test_auto_convert_triggers_both_original_and_waifu2x_exports(self):
        task = self.make_task("97", [(4, "第4话", 1, 1, 0)])
        orig = self.seed(task.savePath, "第4话", 1, color=(200, 40, 40))
        waifu = self.seed(task.convertPath, "第4话", 1, ext="png", color=(20, 180, 60))
        self._add(task, task.Success, task.Converting)
        self.harness.convertingList.append(task)
        outOrig = self.out_path(task, 4, VARIANT_ORIGINAL)
        outWaifu = self.out_path(task, 4, VARIANT_WAIFU2X)

        with mock.patch.object(QtOwner, "ShowErrOne") as show_err, \
                mock.patch.object(QtOwner, "ShowMsg") as show_msg, \
                mock.patch.object(Log, "Info") as log_info:
            self.harness.AddItemConvertBack(None, Status.Ok, "97", 1.0)
            self.assertEqual(task.convertStatus, task.ConvertSuccess)
            self.assertTrue(wait_until(
                lambda: os.path.isfile(outOrig) and os.path.isfile(outWaifu)
                and not TaskEpub().IsBusy()
                and sum(1 for c in log_info.call_args_list if c.args and "自动导出完成" in str(c.args[0])) >= 2,
                timeout=12), "两版自动导出未在超时内完成")
            run_events(0.1)
            show_err.assert_not_called()
            show_msg.assert_not_called()

        self.assertTrue(os.path.isfile(outOrig))
        self.assertTrue(os.path.isfile(outWaifu))
        with zipfile.ZipFile(outWaifu, "r") as zf:
            with open(waifu[0], "rb") as fh:
                self.assertEqual(zf.read("OEBPS/images/p0001.png"), fh.read())
        with zipfile.ZipFile(outOrig, "r") as zf:
            with open(orig[0], "rb") as fh:
                self.assertEqual(zf.read("OEBPS/images/p0001.jpg"), fh.read())
        opf_w = read_zip_xml(outWaifu, "OEBPS/content.opf")
        self.assertEqual(opf_w.find(NS_OPF + "metadata/" + NS_DC + "identifier").text, "urn:jmcomic:97:4:waifu2x")
        self.assertEqual(opf_w.find(NS_OPF + "metadata/" + NS_DC + "title").text, "作品名 - 第4话（超分）")

    def test_auto_existing_output_skips_worker(self):
        task = self.make_task("98", [(5, "第5话", 1, 0, 0)])
        self.seed(task.savePath, "第5话", 1)
        self._add(task, task.Downloading, task.Waiting)
        out = self.out_path(task, 5, VARIANT_ORIGINAL)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "wb") as fh:
            fh.write(b"OLD-EPUB")
        with mock.patch.object(QtOwner, "ShowErrOne") as show_err, \
                mock.patch.object(Log, "Info") as log_info:
            self.harness.DownloadCompleteCallBack(None, Status.Ok, "98")
            run_events(0.3)
            show_err.assert_not_called()
            self.assertFalse(TaskEpub().IsBusy())
        self.assertEqual(open(out, "rb").read(), b"OLD-EPUB")
        self.assertEqual(task.status, task.Success)
        self.assertTrue(any("已存在" in str(c.args[0]) for c in log_info.call_args_list if c.args))


# =========================================================================
# C. 手动“导出 EPUB（每章）”（替身 TaskEpub）：右键菜单、顺序、覆盖、提示、去重
# =========================================================================

class ManualExportTest(IntegrationBase):
    def setUp(self):
        super().setUp()
        self.events = []
        self.fake = FakeTaskEpub(self.events)
        self._tp = mock.patch("task.task_epub.TaskEpub", return_value=self.fake)
        self._tp.start()
        self.addCleanup(self._tp.stop)
        FakeMenu.instances = []
        with mock.patch("view.download.download_status.DownloadDb") as dbCls:
            dbCls.return_value.LoadDownload.return_value = {}
            self.view = DownloadView()
        self.addCleanup(self._cleanup_view)
        self.view.db = mock.MagicMock()
        self.view.downloadDict = {}

    def _cleanup_view(self):
        try:
            self.view.close()
            self.view.deleteLater()
        except Exception:
            pass
        QCoreApplication.processEvents()

    def _set_table(self, rows, selected, clicked=None):
        self.view.tableWidget = FakeTable(rows, selected=selected, clicked=clicked)

    def _add(self, task):
        self.view.downloadDict[task.bookId] = task
        return task

    def test_select_menu_single_and_multi_contains_export_and_triggers(self):
        # 单选
        t1 = self._add(self.make_task("77", [(2, "第2话", 1, 1, 0)]))
        self.seed(t1.savePath, "第2话", 1)
        self._set_table([["77", "", ""]], [0], clicked=0)
        with mock.patch("view.download.download_view.QMenu", FakeMenu), \
                mock.patch.object(QtOwner, "ShowMsg") as show_msg, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err:
            self.view.SelectMenu(QPoint(2, 2))
            menu = FakeMenu.instances[-1]
            self.assertTrue(menu.execCalled == 1)
            texts = menu.actionTexts()
            self.assertIn("导出 EPUB（每章）", texts)
            action = menu.findAction("导出 EPUB（每章）")
            self.assertIsNotNone(action)
            self.assertTrue(action.isEnabled())
            # 触发菜单项 → 走 ClickExportEpub
            action.trigger()
        self.assertEqual(len(self.fake.calls), 1)
        self.assertEqual(self.fake.calls[0]["epsId"], 2)
        self.assertEqual(self.fake.calls[0]["variant"], VARIANT_ORIGINAL)
        self.assertIs(self.fake.calls[0]["auto"], False)
        self.assertIs(self.fake.calls[0]["overwrite"], True)
        show_msg.assert_called_once_with("已开始导出 EPUB：原图 1 章、超分 0 章")
        show_err.assert_not_called()

        # 多选：两本（第二本含超分可导）；清掉上一轮模拟的 active key（相当于上一轮已导完）
        self.fake.calls.clear()
        self.fake.active.clear()
        FakeMenu.instances = []
        t2 = self._add(self.make_task("78", [(3, "第3话", 1, 1, 1)]))
        self.seed(t2.savePath, "第3话", 1)
        self.seed(t2.convertPath, "第3话", 1, ext="png", color=(20, 180, 60))
        self._set_table([["77", "", ""], ["78", "", ""]], [1, 0], clicked=1)
        with mock.patch("view.download.download_view.QMenu", FakeMenu), \
                mock.patch.object(QtOwner, "ShowMsg") as show_msg2, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err2:
            self.view.SelectMenu(QPoint(2, 2))
            menu2 = FakeMenu.instances[-1]
            texts2 = menu2.actionTexts()
            self.assertIn("导出 EPUB（每章）", texts2)
            self.assertIn("开始", texts2)
            action2 = menu2.findAction("导出 EPUB（每章）")
            action2.trigger()
        self.assertEqual(len(self.fake.calls), 3, "77 原图 + 78 原图 + 78 超分")
        self.assertEqual([(c["bookId"], c["epsId"], c["variant"]) for c in self.fake.calls],
                         [("77", 2, VARIANT_ORIGINAL), ("78", 3, VARIANT_ORIGINAL), ("78", 3, VARIANT_WAIFU2X)])
        show_msg2.assert_called_once_with("已开始导出 EPUB：原图 2 章、超分 1 章")
        show_err2.assert_not_called()

    def test_click_export_order_overwrite_snapshot_and_summary(self):
        # 77: epsIds 故意乱序 [5, 3, 2]；2 仅原图、5 原图+超分、3 未完成
        t77 = self._add(self.make_task("77", [(5, "第5话", 2, 2, 2), (3, "第3话", 1, 0, 0), (2, "第2话", 1, 1, 0)]))
        o2 = self.seed(t77.savePath, "第2话", 1)
        self.seed(t77.savePath, "第5话", 2)
        w5 = self.seed(t77.convertPath, "第5话", 2, ext="png", color=(20, 180, 60))
        # 78: eps 7 仅原图
        t78 = self._add(self.make_task("78", [(7, "第7话", 1, 1, 0)]))
        o7 = self.seed(t78.savePath, "第7话", 1)
        self._set_table([["77"], ["78"]], [0, 1])

        st_before = (t77.status, t77.convertStatus, t78.status, t78.convertStatus)
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err, \
                mock.patch.object(self.view, "AddDownloadBook") as add_book, \
                mock.patch.object(self.view, "AddConvertTaskByPath") as add_conv, \
                mock.patch.object(self.view, "SetNewStatus") as set_st, \
                mock.patch.object(self.view, "SetNewCovertStatus") as set_cv:
            self.view.ClickExportEpub()
            show_err.assert_not_called()
            show_msg.assert_called_once_with("已开始导出 EPUB：原图 3 章、超分 1 章")
            # 不触发下载/超分/状态修改
            add_book.assert_not_called()
            add_conv.assert_not_called()
            set_st.assert_not_called()
            set_cv.assert_not_called()

        self.assertEqual((t77.status, t77.convertStatus, t78.status, t78.convertStatus), st_before)
        self.assertEqual([(c["bookId"], c["epsId"], c["variant"]) for c in self.fake.calls],
                         [("77", 2, VARIANT_ORIGINAL), ("77", 5, VARIANT_ORIGINAL),
                          ("77", 5, VARIANT_WAIFU2X), ("78", 7, VARIANT_ORIGINAL)])
        expected_outputs = {
            ("77", 2, VARIANT_ORIGINAL): self.out_path(t77, 2, VARIANT_ORIGINAL),
            ("77", 5, VARIANT_ORIGINAL): self.out_path(t77, 5, VARIANT_ORIGINAL),
            ("77", 5, VARIANT_WAIFU2X): self.out_path(t77, 5, VARIANT_WAIFU2X),
            ("78", 7, VARIANT_ORIGINAL): self.out_path(t78, 7, VARIANT_ORIGINAL),
        }
        batches = set()
        for call in self.fake.calls:
            key = (call["bookId"], call["epsId"], call["variant"])
            self.assertEqual(call["outPath"], expected_outputs[key])
            self.assertEqual(call["dedupeKey"], key)
            self.assertIs(call["auto"], False)
            self.assertIs(call["overwrite"], True)
            self.assertEqual(call["callBack"], self.view._OnManualEpubBack)
            self.assertIsInstance(call["backParam"], dict)
            self.assertEqual(call["backParam"]["variant"], call["variant"])
            batches.add(id(call["backParam"]["batch"]))
            meta = call["metadata"]
            self.assertEqual(meta.title, "作品名")
            self.assertEqual(meta.chapterTitle, call["metadata"].chapterTitle)
            self.assertEqual(meta.bookId, call["bookId"])
            self.assertEqual(meta.epsId, call["epsId"])
            self.assertEqual(meta.variant, call["variant"])
            self.assertEqual(meta.author, "作者")
        self.assertEqual(len(batches), 1, "同一批导出应共享同一个 batch 计数对象")
        self.assertEqual(self.fake.calls[0]["imagePaths"], [os.path.abspath(p) for p in o2])
        self.assertEqual(self.fake.calls[1]["imagePaths"][1], os.path.join(t77.savePath, "第5话", "0002.jpg"))
        self.assertEqual(self.fake.calls[2]["imagePaths"], [os.path.abspath(p) for p in w5])
        self.assertEqual(self.fake.calls[3]["imagePaths"], [os.path.abspath(p) for p in o7])
        self.assertEqual(self.fake.calls[0]["metadata"].chapterTitle, "第2话")
        self.assertEqual(self.fake.calls[2]["metadata"].chapterTitle, "第5话")
        self.assertEqual(self.fake.calls[2]["metadata"].variant, VARIANT_WAIFU2X)
        self.assertEqual(self.fake.calls[3]["metadata"].chapterTitle, "第7话")
        batch = self.fake.calls[0]["backParam"]["batch"]
        self.assertEqual(batch["total"], 4)

        # ◀ 模拟 worker 回调回主线程：逐条完成 → 前 3 条不汇总，第 4 条汇总
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg2, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err2:
            for i, call in enumerate(self.fake.calls):
                call["callBack"](Status.Ok, call["backParam"], call["outPath"])
                if i < 3:
                    self.assertEqual(show_msg2.call_count, 0, "未全部完成不应提前汇总")
            show_msg2.assert_called_once_with("EPUB 导出完成（原图 3 / 超分 1）")
            show_err2.assert_not_called()
        self.assertTrue(batch["finished"])
        self.assertEqual((batch["done"], batch["okOriginal"], batch["okWaifu"], batch["failed"]), (4, 3, 1, 0))

    def test_click_export_failure_messages_and_partial_summary(self):
        task = self._add(self.make_task("79", [(2, "第2话", 1, 1, 0), (3, "第3话", 1, 1, 1)]))
        self.seed(task.savePath, "第2话", 1)
        self.seed(task.savePath, "第3话", 1)
        self.seed(task.convertPath, "第3话", 1, ext="png", color=(20, 180, 60))
        self._set_table([["79"]], [0])
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err:
            self.view.ClickExportEpub()
            self.assertEqual(len(self.fake.calls), 3)
            self.assertEqual(show_msg.call_count, 1)
            # 第 1 条失败：EPUB 导出失败：...；此时未汇总
            cb = self.view._OnManualEpubBack
            c0, c1, c2 = self.fake.calls
            cb(Status.Error, c0["backParam"], "磁盘已满")
            self.assertEqual(show_err.call_count, 1)
            show_err.assert_called_with("EPUB 导出失败：磁盘已满")
            self.assertEqual(show_msg.call_count, 1)
            # 第 2 条成功（原图）
            cb(Status.Ok, c1["backParam"], c1["outPath"])
            self.assertEqual(show_msg.call_count, 1)
            # 第 3 条失败（超分）：逐条报错 + 汇总仅按成功数
            cb(Status.Error, c2["backParam"], "文件被占用")
            self.assertEqual(show_err.call_count, 2)
            self.assertEqual(show_err.call_args_list[1].args[0], "EPUB 导出失败：文件被占用")
            self.assertEqual(show_msg.call_count, 2)
            self.assertEqual(show_msg.call_args_list[1].args[0], "EPUB 导出完成（原图 1 / 超分 0）")
            batch = c0["backParam"]["batch"]
            self.assertEqual((batch["done"], batch["okOriginal"], batch["okWaifu"], batch["failed"]), (3, 1, 0, 2))
            self.assertTrue(batch["finished"])

        # 全部失败：逐条报错，不显示完成汇总
        self.fake.calls.clear()
        task2 = self._add(self.make_task("80", [(4, "第4话", 1, 1, 0)]))
        self.seed(task2.savePath, "第4话", 1)
        self._set_table([["80"]], [0])
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg3, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err3:
            self.view.ClickExportEpub()
            self.assertEqual(len(self.fake.calls), 1)
            call = self.fake.calls[0]
            call["callBack"](Status.Error, call["backParam"], "坏图")
            self.assertEqual(show_err3.call_count, 1)
            self.assertEqual(show_err3.call_args.args[0], "EPUB 导出失败：坏图")
            self.assertEqual(show_msg3.call_count, 1)
            self.assertEqual(show_msg3.call_args.args[0], "已开始导出 EPUB：原图 1 章、超分 0 章")

    def test_click_export_nothing_exportable_and_no_selection(self):
        task = self._add(self.make_task("71", [(2, "第2话", 2, 1, 0), (3, "第3话", 1, 1, 1)]))
        self.seed(task.savePath, "第2话", 1)  # 不完整
        self.seed(task.convertPath, "第3话", 1, ext="png")  # 超分图缺？先造 1 张齐全？这里只造1且 picCnt=2 下面改
        task.epsInfo[3].picCnt = 2  # 转换标记 complete 但图只有 1 张
        self.seed(task.savePath, "第3话", 2)
        self._set_table([["71"]], [0])
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err:
            self.view.ClickExportEpub()
        self.assertEqual(self.fake.calls, [])
        show_msg.assert_called_once_with("没有可导出的已完成章节")
        show_err.assert_not_called()

        # 未选中任何行：静默返回
        self._set_table([["71"]], [])
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg2, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err2:
            self.view.ClickExportEpub()
        show_msg2.assert_not_called()
        show_err2.assert_not_called()
        self.assertEqual(self.fake.calls, [])

    def test_click_export_waifu2x_requires_complete_images_and_excludes_unfinished(self):
        task = self._add(self.make_task("72", [
            (2, "第2话", 2, 1, 1),   # 原图未完成（1/2），超分标记完成但图不齐 → 不导
            (3, "第3话", 2, 2, 1),   # 原图完成、超分未完成 → 仅原图
            (4, "第4话", 1, 1, 1),   # 原图完成、超分完成且图齐全 → 原图 + 超分
            (5, "第5话", 1, 0, 0),   # 未完成 → 跳过
        ]))
        self.seed(task.convertPath, "第2话", 1, ext="png")  # 只有 0001，缺 0002
        self.seed(task.savePath, "第3话", 2, ext="png")
        p4 = self.seed(task.savePath, "第4话", 1)
        w4 = self.seed(task.convertPath, "第4话", 1, ext="png", color=(20, 180, 60))
        self._set_table([["72"]], [0])
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err:
            self.view.ClickExportEpub()
        show_err.assert_not_called()
        self.assertEqual([(c["epsId"], c["variant"]) for c in self.fake.calls],
                         [(3, VARIANT_ORIGINAL), (4, VARIANT_ORIGINAL), (4, VARIANT_WAIFU2X)])
        show_msg.assert_called_once_with("已开始导出 EPUB：原图 2 章、超分 1 章")
        self.assertEqual(self.fake.calls[1]["imagePaths"], [os.path.abspath(p4[0])])
        self.assertEqual(self.fake.calls[2]["imagePaths"], [os.path.abspath(w4[0])])

        # 仅超分可导（原图未完成但超分完成且图齐全）：原图 0、超分 1
        self.fake.calls.clear()
        self.fake.active.clear()
        task2 = self._add(self.make_task("73", [(6, "第6话", 1, 0, 1)]))
        self.seed(task2.convertPath, "第6话", 1, ext="png", color=(20, 180, 60))
        self._set_table([["73"]], [0])
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg2:
            self.view.ClickExportEpub()
        self.assertEqual([(c["epsId"], c["variant"]) for c in self.fake.calls], [(6, VARIANT_WAIFU2X)])
        show_msg2.assert_called_once_with("已开始导出 EPUB：原图 0 章、超分 1 章")

    def test_click_export_all_skipped_when_active_or_failed_to_queue(self):
        task = self._add(self.make_task("74", [(2, "第2话", 1, 1, 0)]))
        self.seed(task.savePath, "第2话", 1)
        self._set_table([["74"]], [0])
        # 1) 同 key 正在导出（active）→ 提示稍候，不报错、不显示开始
        self.fake.active.add(("74", 2, VARIANT_ORIGINAL))
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err:
            self.view.ClickExportEpub()
        show_msg.assert_called_once_with("EPUB 正在导出中，请稍候")
        show_err.assert_not_called()
        # 2) 未 active 但未能入队（意外 0）→ ShowErrOne
        self.fake.active.clear()
        self.fake.forceZero = True
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg2, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err2:
            self.view.ClickExportEpub()
        show_msg2.assert_not_called()
        show_err2.assert_called_once_with("EPUB 导出失败：未能创建导出任务")


# =========================================================================
# D. 手动导出真实端到端（真实 TaskEpub）：覆盖、超分封面、占用保留旧文件、全坏图
# =========================================================================

class ManualRealExportTest(IntegrationBase):
    def setUp(self):
        super().setUp()
        reset_task_epub()
        with mock.patch("view.download.download_status.DownloadDb") as dbCls:
            dbCls.return_value.LoadDownload.return_value = {}
            self.view = DownloadView()
        self.addCleanup(self._cleanup_view)
        self.view.db = mock.MagicMock()
        self.view.downloadDict = {}

    def _cleanup_view(self):
        try:
            self.view.close()
            self.view.deleteLater()
        except Exception:
            pass
        QCoreApplication.processEvents()
        reset_task_epub()

    def _set_table(self, rows, selected):
        self.view.tableWidget = FakeTable(rows, selected=selected, clicked=0)

    def test_manual_real_end_to_end_overwrite_and_waifu2x_cover(self):
        task = self.make_task("75", [(2, "第2话", 2, 2, 0), (5, "第5话", 2, 2, 2)])
        o2 = self.seed(task.savePath, "第2话", 2, color=(200, 40, 40))
        self.seed(task.savePath, "第5话", 2, color=(40, 60, 200))
        w5 = self.seed(task.convertPath, "第5话", 2, ext="png", color=(20, 180, 60), size=(60, 80))
        self.view.downloadDict[task.bookId] = task
        task.status = task.Success
        task.convertStatus = task.ConvertSuccess
        self._set_table([["75"]], [0])
        out2 = self.out_path(task, 2, VARIANT_ORIGINAL)
        out5 = self.out_path(task, 5, VARIANT_ORIGINAL)
        out5w = self.out_path(task, 5, VARIANT_WAIFU2X)
        # 已有原图版 → 手动导出直接覆盖
        os.makedirs(os.path.dirname(out5), exist_ok=True)
        with open(out5, "wb") as fh:
            fh.write(b"OLD-EPUB-TO-OVERWRITE")

        with mock.patch.object(QtOwner, "ShowMsg") as show_msg, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err, \
                mock.patch.object(self.view, "AddDownloadBook") as add_book, \
                mock.patch.object(self.view, "AddConvertTaskByPath") as add_conv, \
                mock.patch.object(self.view, "SetNewStatus") as set_st, \
                mock.patch.object(self.view, "SetNewCovertStatus") as set_cv:
            self.view.ClickExportEpub()
            show_err.assert_not_called()
            self.assertEqual(show_msg.call_count, 1)
            self.assertEqual(show_msg.call_args.args[0], "已开始导出 EPUB：原图 2 章、超分 1 章")
            self.assertTrue(wait_until(
                lambda: len(show_msg.call_args_list) >= 2 and not TaskEpub().IsBusy(),
                timeout=12), "手动导出未在超时内完成: {}".format(show_msg.call_args_list))
            run_events(0.1)
            self.assertEqual(show_msg.call_count, 2)
            self.assertEqual(show_msg.call_args_list[1].args[0], "EPUB 导出完成（原图 2 / 超分 1）")
            show_err.assert_not_called()
            add_book.assert_not_called()
            add_conv.assert_not_called()
            set_st.assert_not_called()
            set_cv.assert_not_called()
            self.assertEqual((task.status, task.convertStatus), (task.Success, task.ConvertSuccess))

        for path in (out2, out5, out5w):
            self.assertTrue(os.path.isfile(path), path)
            self.assertTrue(zipfile.is_zipfile(path), path)
        self.assertEqual(os.listdir(os.path.dirname(out2)),
                         sorted(os.listdir(os.path.dirname(out2))))
        self.assertFalse(any(".part-" in n for n in os.listdir(os.path.dirname(out2))))
        # 覆盖后的第 5 话原图版是新的有效 EPUB（不是旧字节）
        with zipfile.ZipFile(out5, "r") as zf:
            self.assertEqual(zf.read("mimetype"), b"application/epub+zip")
            opf = ET.fromstring(zf.read("OEBPS/content.opf"))
            self.assertEqual(opf.find(NS_OPF + "metadata/" + NS_DC + "title").text, "作品名 - 第5话")
        # 超分版：封面=本章第一页 = waifu2x/第5话/0001.png（直通字节），2 页，标识带 :waifu2x
        with zipfile.ZipFile(out5w, "r") as zf:
            with open(w5[0], "rb") as fh:
                self.assertEqual(zf.read("OEBPS/images/p0001.png"), fh.read())
            names = zf.namelist()
            self.assertEqual(len([n for n in names if n.startswith("OEBPS/images/")]), 2)
            opf = ET.fromstring(zf.read("OEBPS/content.opf"))
            self.assertEqual(opf.find(NS_OPF + "metadata/" + NS_DC + "identifier").text,
                             "urn:jmcomic:75:5:waifu2x")
            self.assertEqual(opf.find(NS_OPF + "metadata/" + NS_DC + "title").text, "作品名 - 第5话（超分）")
            cover = [it.get("id") for it in opf.findall(NS_OPF + "manifest/" + NS_OPF + "item")
                     if it.get("properties") == "cover-image"]
            self.assertEqual(cover, ["img-0001"])
            self.assertIn("OEBPS/images/p0001.png", names)
        with zipfile.ZipFile(out2, "r") as zf:
            with open(o2[0], "rb") as fh:
                self.assertEqual(zf.read("OEBPS/images/p0001.jpg"), fh.read())
            opf = ET.fromstring(zf.read("OEBPS/content.opf"))
            self.assertEqual(opf.find(NS_OPF + "metadata/" + NS_DC + "identifier").text, "urn:jmcomic:75:2")

    def test_manual_real_busy_keeps_old_file_and_reports_error(self):
        task = self.make_task("76", [(2, "第2话", 1, 1, 0)])
        self.seed(task.savePath, "第2话", 1)
        self.view.downloadDict[task.bookId] = task
        self._set_table([["76"]], [0])
        out = self.out_path(task, 2, VARIANT_ORIGINAL)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "wb") as fh:
            fh.write(b"OLD-BUSY-KEEP")

        with mock.patch.object(QtOwner, "ShowMsg") as show_msg, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err:
            with mock.patch("tools.epub_export.os.replace",
                            side_effect=PermissionError(13, "file in use")):
                self.view.ClickExportEpub()
                self.assertTrue(wait_until(lambda: show_err.called, timeout=10), "占用失败未提示")
                run_events(0.15)
            # 已占用：只报错，不显示“完成”汇总（全部失败）
            self.assertEqual(show_err.call_count, 1)
            self.assertEqual(show_err.call_args.args[0],
                             "EPUB 导出失败：" + EPUB_BUSY_MESSAGE)
            self.assertIn("被占用", show_err.call_args.args[0])
            self.assertIn("关闭阅读器后重试", show_err.call_args.args[0])
            self.assertEqual([c.args[0] for c in show_msg.call_args_list],
                             ["已开始导出 EPUB：原图 1 章、超分 0 章"])
        self.assertEqual(open(out, "rb").read(), b"OLD-BUSY-KEEP")
        self.assertEqual(os.listdir(os.path.dirname(out)), [os.path.basename(out)])
        self.assertFalse(TaskEpub().IsBusy())
        self.assertEqual(task.status, task.Pause)

    def test_manual_real_all_invalid_images_no_target_and_error(self):
        task = self.make_task("70", [(2, "第2话", 2, 2, 0)])
        self.seed_corrupt(task.savePath, "第2话", 2)
        self.view.downloadDict[task.bookId] = task
        self._set_table([["70"]], [0])
        out = self.out_path(task, 2, VARIANT_ORIGINAL)
        with mock.patch.object(QtOwner, "ShowMsg") as show_msg, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err:
            self.view.ClickExportEpub()
            self.assertTrue(wait_until(lambda: show_err.called, timeout=10), "全坏图未提示失败")
            run_events(0.15)
            self.assertEqual(show_err.call_count, 1)
            self.assertEqual(show_err.call_args.args[0], "EPUB 导出失败：本章没有可导出的有效图片")
            self.assertEqual([c.args[0] for c in show_msg.call_args_list],
                             ["已开始导出 EPUB：原图 1 章、超分 0 章"])
        self.assertFalse(os.path.exists(out))
        self.assertFalse(any("完成" in c.args[0] for c in show_msg.call_args_list))
        self.assertFalse(TaskEpub().IsBusy())


# =========================================================================
# E. 关闭与边界：main_view.Close、本地阅读忽略 epub/、NAS 打包不受 epub/ 影响
# =========================================================================

class BoundaryIntegrationTest(IntegrationBase):
    def test_main_view_close_stops_task_epub_and_others(self):
        import view.main.main_view as mv
        stub = SimpleNamespace()
        stub.loadingDialog = mock.MagicMock()
        for name in ("downloadView", "nasView", "searchView", "readView", "batchSrView", "navigationWidget"):
            setattr(stub, name, mock.MagicMock())
        with mock.patch.object(mv, "TaskWaifu2x") as waifu, \
                mock.patch.object(mv, "TaskQImage") as qimage, \
                mock.patch.object(mv, "TaskEpub") as epub, \
                mock.patch.object(mv, "TaskMulti") as multi, \
                mock.patch.object(mv, "Server") as server:
            mv.MainView.Close(stub)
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

    def test_local_read_ignores_epub_directory(self):
        bookDir = os.path.join(self.tmpDir, "commies", "[JM77] 作品名")
        self.seed(os.path.join(bookDir, "original"), "第1话", 2)
        self.seed(os.path.join(bookDir, "original"), "第2话", 1, ext="png")
        # 书目录下放一份真实有效的 epub/ 文件
        epubDir = os.path.join(bookDir, "epub")
        os.makedirs(epubDir, exist_ok=True)
        img = os.path.join(bookDir, "original", "第1话", "0001.jpg")
        from tools.epub_export import BuildEpub
        epubPath = os.path.join(epubDir, "[JM77] 作品名 - 第1话.epub")
        BuildEpub([img], epubPath, title="作品名", chapterTitle="第1话", bookId="77", epsId=0)

        task = TaskLocal.__new__(TaskLocal)
        allData = task.ParseBookInfoByDirRecursion2(bookDir)
        self.assertEqual(len(allData), 2, [getattr(d, "title", None) for d in allData])
        self.assertEqual({d.title for d in allData}, {"第1话", "第2话"})
        for d in allData:
            self.assertNotIn("epub", (d.file or "").replace("\\", "/").lower())
            self.assertFalse(any("epub" in e.lower() for e in (d.eps or [])))
        st, data = task.ParseBookInfoByDirRecursion(bookDir)
        self.assertEqual(st, Status.Ok)
        self.assertEqual({e.title for e in data.eps}, {"第1话", "第2话"})
        self.assertEqual(len(data.eps), 2)
        self.assertNotIn("epub", data.title.lower())

    def test_nas_make_zip_only_packages_chapter_images_not_sibling_epub(self):
        bookDir = os.path.join(self.tmpDir, "commies", "[JM78] 作品名")
        srcDir = os.path.join(bookDir, "original", "第1话")
        imgs = self.seed(os.path.join(bookDir, "original"), "第1话", 2)
        # sibling epub/ 下有导出文件，不应进 NAS 章节 zip
        epubDir = os.path.join(bookDir, "epub")
        os.makedirs(epubDir, exist_ok=True)
        with open(os.path.join(epubDir, "[JM78] 作品名 - 第1话.epub"), "wb") as fh:
            fh.write(b"PK-fake-epub")
        desFile = os.path.join(self.tmpDir, "nas", "book.zip")
        task = SimpleNamespace(srcDir=srcDir, desFile=desFile, bookId="",
                               nasInfo=SimpleNamespace(isCbz=False))
        st = TaskUpload.MakeZipFile(task)
        self.assertEqual(st, Str.Ok)
        with zipfile.ZipFile(desFile, "r") as zf:
            self.assertEqual(sorted(zf.namelist()), ["0001.jpg", "0002.jpg"])
            self.assertFalse(any(n.endswith(".epub") or "epub" in n.lower() for n in zf.namelist()))
            with open(imgs[0], "rb") as fh:
                self.assertEqual(zf.read("0001.jpg"), fh.read())


if __name__ == "__main__":
    unittest.main(verbosity=2)
