# -*- coding: utf-8 -*-
"""R11 状态层测试：EPUB 进度统计 / 入队追踪 / 完成结算 / 暂停-恢复编排。

全离线：临时目录 + mock Setting.GetConfigPath，不联网、不碰真实配置/数据；
TaskEpub 用可记录 PauseAll/Resume 的替身（真实 TaskEpub 暂停行为由 test_epub_pause 覆盖）。
"""
import os
import shutil
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from PIL import Image
from PySide6.QtWidgets import QApplication

APP = QApplication.instance() or QApplication([])

from config.setting import Setting
from qt_owner import QtOwner
from task.qt_task import QtTaskBase
from tools.epub_export import BuildEpubPath, VARIANT_ORIGINAL, VARIANT_WAIFU2X
from tools.log import Log
from tools.status import Status
from tools.str import Str
from tools.tool import ToolUtil
from view.download.download_item import DownloadItem, DownloadEpsItem
from view.download.download_status import DownloadStatus

EMPTY_STATS = {
    "totalItems": 0, "doneItems": 0, "totalChapters": 0, "doneChapters": 0,
    "pending": 0, "failed": 0, "elapsed": None, "state": "none",
}


def reset_setting_value(setting):
    setting._value = setting.defaultV
    setting.setV = setting.defaultV
    setting.autoValue = 0


class FakeTaskEpub:
    """R11 状态层替身：记录 AddEpubTask 入队、PauseAll/Resume 调用与 active 去重。"""

    def __init__(self):
        self.calls = []
        self.active = set()
        self.nextId = 5000
        self.forceZero = False
        self.pauseCalls = 0
        self.resumeCalls = 0
        self.pauseCount = 0
        self.pauseError = None
        self.resumeError = None

    def IsKeyActive(self, key):
        return key in self.active

    def IsBusy(self):
        return bool(self.active)

    def PauseAll(self):
        self.pauseCalls += 1
        if self.pauseError is not None:
            raise self.pauseError
        return self.pauseCount

    def Resume(self):
        self.resumeCalls += 1
        if self.resumeError is not None:
            raise self.resumeError

    def AddEpubTask(self, outPath, imagePaths, metadata=None, **kwargs):
        call = {"outPath": outPath, "imagePaths": list(imagePaths), "metadata": metadata}
        call.update(kwargs)
        self.calls.append(call)
        key = kwargs.get("dedupeKey")
        if key is None:
            key = (str(kwargs.get("bookId", "")), kwargs.get("epsId"), kwargs.get("variant", "original"))
        if self.forceZero or key in self.active:
            return 0
        self.active.add(key)
        self.nextId += 1
        return self.nextId


class StateHarness(DownloadStatus):
    """绕过 DownloadStatus.__init__（不建 DB/定时器/UI），保留状态层真实逻辑。

    故意不初始化 _epubJobs / _epubPaused，验证所有读取处的 getattr 兜底。
    """

    def __init__(self):
        QtTaskBase.__init__(self)
        self.db = mock.MagicMock()
        self.downloadingList = []
        self.downloadList = []
        self.downloadDict = {}
        self.convertList = []
        self.convertingList = []
        self.tableUpdates = []

    def UpdateTableItem(self, task):
        self.tableUpdates.append(task)


class EpubStateBase(unittest.TestCase):
    TOUCHED_SETTINGS = (
        Setting.EpubAutoAfterDownload, Setting.SaveNameWithJM,
        Setting.SaveNameType, Setting.SavePath,
    )

    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-r11-state-")
        self._cfgPatcher = mock.patch.object(Setting, "GetConfigPath", return_value=self.tmpDir)
        self._cfgPatcher.start()
        Setting.InitLoadSetting()
        Str.Reload()
        self.fake = FakeTaskEpub()
        self._tp = mock.patch("task.task_epub.TaskEpub", return_value=self.fake)
        self._tpMock = self._tp.start()
        self.harness = StateHarness()
        Setting.EpubAutoAfterDownload.SetValue(1)

    def tearDown(self):
        self._tp.stop()
        self._cfgPatcher.stop()
        for setting in self.TOUCHED_SETTINGS:
            reset_setting_value(setting)
        shutil.rmtree(self.tmpDir, ignore_errors=True)

    # -- 造数据 ------------------------------------------------------------
    def seed(self, root, title, count, start=1, ext="jpg"):
        chapterDir = os.path.join(root, ToolUtil.GetCanSaveName(title))
        os.makedirs(chapterDir, exist_ok=True)
        fmt = {"jpg": "JPEG", "png": "PNG"}.get(ext, ext.upper())
        for i in range(start, start + count):
            path = os.path.join(chapterDir, "{:04d}.{}".format(i, ext))
            Image.new("RGB", (12, 16), (120, 60, 30)).save(path, format=fmt)
        return chapterDir

    def make_task(self, bookId, specs, title="作品名", author="作者"):
        """specs: [(epsId, epsTitle, picCnt, downloaded, converted), ...]"""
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
        task.tableRow = 0
        return task

    def out_path(self, task, epsId, variant=VARIANT_ORIGINAL):
        return BuildEpubPath(task.savePath, task.epsInfo[epsId].epsTitle, epsId, variant,
                             bookTitle=task.title, bookId=task.bookId)

    def put_file(self, path, data=b"OLD-EPUB"):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)


# =========================================================================
# A. DownloadItem：R11 运行态字段（仅内存）
# =========================================================================

class DownloadItemEpubStateTest(unittest.TestCase):
    def test_new_fields_default_fresh_and_in_memory_only(self):
        a = DownloadItem()
        b = DownloadItem()
        self.assertEqual(a.epubPending, 0)
        self.assertEqual(a.epubFailedKeys, set())
        self.assertIsInstance(a.epubFailedKeys, set)
        self.assertIsNone(a.epubElapsed)
        # 每实例独立（可变 set 不共享），且不是类属性（不落库、不加 DB 列）
        self.assertIsNot(a.epubFailedKeys, b.epubFailedKeys)
        self.assertFalse(hasattr(DownloadItem, "epubPending"))
        self.assertFalse(hasattr(DownloadItem, "epubFailedKeys"))
        self.assertFalse(hasattr(DownloadItem, "epubElapsed"))
        a.epubFailedKeys.add((1, VARIANT_ORIGINAL))
        self.assertEqual(b.epubFailedKeys, set())


# =========================================================================
# B. GetEpubEligibleItems：顺序 / 判定 / 健壮性
# =========================================================================

class GetEpubEligibleItemsTest(EpubStateBase):
    def test_order_and_variants(self):
        task = self.make_task("201", [
            (10, "第10话", 1, 1, 1),
            (2, "第2话", 2, 2, 1),
            (5, "第5话", 1, 0, 1),
        ])
        self.seed(task.savePath, "第10话", 1)
        self.seed(task.convertPath, "第10话", 1, ext="png")
        self.seed(task.savePath, "第2话", 2)
        self.seed(task.convertPath, "第2话", 1, ext="png")   # 缺 0002 → 超分不 eligible
        self.seed(task.convertPath, "第5话", 1, ext="png")   # 仅超分可导
        items = self.harness.GetEpubEligibleItems(task)
        self.assertEqual(items, [
            (2, VARIANT_ORIGINAL),
            (5, VARIANT_WAIFU2X),
            (10, VARIANT_ORIGINAL),
            (10, VARIANT_WAIFU2X),
        ])
        # 纯判定：不入队、不改运行态、不触发下载/超分
        self.assertEqual(self.fake.calls, [])
        self.assertEqual(self.harness.tableUpdates, [])
        self.assertEqual(task.epubPending, 0)
        self.assertEqual(self.harness.downloadList, [])
        self.assertEqual(self.harness.convertList, [])
        self.assertEqual((task.status, task.convertStatus), (task.Pause, task.Pause))

    def test_excludes_incomplete_empty_and_invalid(self):
        task = self.make_task("202", [
            (1, "第1话", 1, 1, 0),    # 原图完成 → orig
            (2, "第2话", 0, 0, 0),    # 空章 → 不导
            (3, "", 1, 1, 1),         # 无章节名 → 不导
            (4, "第4话", 2, 2, 2),    # 超分标记完成但 waifu 图缺 → 仅 orig
            (5, "第5话", 2, 1, 1),    # 原图未完成 → 不导
        ])
        self.seed(task.savePath, "第1话", 1)
        self.seed(task.savePath, "第4话", 2)
        self.seed(task.convertPath, "第4话", 1, ext="png")   # 缺 0002
        task.epsIds.append(6)                                 # epsIds 有但 epsInfo 无 → 忽略
        extra = DownloadEpsItem()
        extra.bookId = "202"
        extra.epsId = 7
        extra.epsTitle = "第7话"
        extra.picCnt = 1
        extra.curPreDownloadIndex = 1
        task.epsInfo[7] = extra                              # epsInfo 有但不在 epsIds → 忽略
        self.assertEqual(self.harness.GetEpubEligibleItems(task), [
            (1, VARIANT_ORIGINAL),
            (4, VARIANT_ORIGINAL),
        ])

    def test_none_and_malformed_do_not_raise(self):
        self.assertEqual(self.harness.GetEpubEligibleItems(None), [])
        self.assertEqual(self.harness.GetEpubEligibleItems(object()), [])
        self.assertEqual(self.harness.GetEpubEligibleItems(
            SimpleNamespace(epsIds=None, epsInfo=None)), [])
        self.assertEqual(self.harness.GetEpubEligibleItems(
            SimpleNamespace(epsIds=["not-int"], epsInfo={})), [])
        task = self.make_task("203", [(2, "第2话", 1, 1, 0)])
        task.epsInfo[2].epsTitle = None
        self.assertEqual(self.harness.GetEpubEligibleItems(task), [])
        self.assertEqual(self.harness.GetEpubEligibleItems(task), [])


# =========================================================================
# C. GetEpubStats：状态机 / 章节口径 / pending / failed / elapsed
# =========================================================================

class GetEpubStatsTest(EpubStateBase):
    def test_none_and_no_eligible_is_none(self):
        self.assertEqual(self.harness.GetEpubStats(None), EMPTY_STATS)
        self.assertEqual(self.harness.GetEpubStats(object()), EMPTY_STATS)
        bare = self.make_task("211", [(2, "第2话", 1, 0, 0), (3, "第3话", 0, 0, 0)])
        bare.epubPending = 2
        bare.epubFailedKeys.add((2, VARIANT_ORIGINAL))
        stats = self.harness.GetEpubStats(bare)
        # totalItems==0 优先级最高 → none（即使 pending/failed 非零也原样返回）
        self.assertEqual(stats["totalItems"], 0)
        self.assertEqual(stats["doneItems"], 0)
        self.assertEqual(stats["totalChapters"], 0)
        self.assertEqual(stats["doneChapters"], 0)
        self.assertEqual(stats["pending"], 2)
        self.assertEqual(stats["failed"], 0, "无 eligible 项时失败 key 不计入")
        self.assertIsNone(stats["elapsed"])
        self.assertEqual(stats["state"], "none")

    def test_idle_partial_done_progression_and_chapter_counts(self):
        task = self.make_task("212", [
            (2, "第2话", 1, 1, 1),   # orig + waifu
            (3, "第3话", 1, 1, 0),   # orig only
            (4, "第4话", 1, 0, 0),   # 未完成 → 不计
        ])
        self.seed(task.savePath, "第2话", 1)
        self.seed(task.convertPath, "第2话", 1, ext="png")
        self.seed(task.savePath, "第3话", 1)
        s = self.harness.GetEpubStats(task)
        self.assertEqual((s["totalItems"], s["doneItems"], s["totalChapters"], s["doneChapters"]),
                         (3, 0, 2, 0))
        self.assertEqual(set(s.keys()), set(EMPTY_STATS.keys()))
        self.assertEqual((s["pending"], s["failed"], s["state"]), (0, 0, "idle"))
        self.assertIsNone(s["elapsed"])

        # 只完成第2话原图：doneItems 1、doneChapters 1（章级不要求原图+超分全齐）→ partial
        self.put_file(self.out_path(task, 2, VARIANT_ORIGINAL))
        s = self.harness.GetEpubStats(task)
        self.assertEqual((s["doneItems"], s["doneChapters"], s["state"]), (1, 1, "partial"))

        # 第2话两版齐：doneItems 2，但 doneChapters 仍 1（同章两种版本算 1 章）
        self.put_file(self.out_path(task, 2, VARIANT_WAIFU2X))
        s = self.harness.GetEpubStats(task)
        self.assertEqual((s["doneItems"], s["doneChapters"], s["state"]), (2, 1, "partial"))

        # 第3话原图文件 → 3/3、2/2 → done
        self.put_file(self.out_path(task, 3, VARIANT_ORIGINAL))
        s = self.harness.GetEpubStats(task)
        self.assertEqual((s["doneItems"], s["doneChapters"], s["state"]), (3, 2, "done"))
        self.assertEqual((s["totalItems"], s["totalChapters"]), (3, 2))

    def test_pending_running_priority(self):
        task = self.make_task("213", [(2, "第2话", 1, 1, 0)])
        self.seed(task.savePath, "第2话", 1)
        out = self.out_path(task, 2, VARIANT_ORIGINAL)
        self.put_file(out)  # 磁盘上已全完成
        task.epubPending = 1
        s = self.harness.GetEpubStats(task)
        self.assertEqual((s["doneItems"], s["pending"], s["state"]), (1, 1, "running"),
                         "pending>0 时即使文件全在也是 running")
        task.epubFailedKeys.add((2, VARIANT_ORIGINAL))
        s = self.harness.GetEpubStats(task)
        self.assertEqual((s["failed"], s["pending"], s["state"]), (1, 1, "running"),
                         "pending 优先于 failed")
        task.epubPending = 0
        s = self.harness.GetEpubStats(task)
        self.assertEqual((s["state"], s["failed"]), ("partial_failed", 1))
        task.epubFailedKeys.discard((2, VARIANT_ORIGINAL))
        s = self.harness.GetEpubStats(task)
        self.assertEqual((s["state"], s["failed"]), ("done", 0))

    def test_failed_partial_failed_and_failed_key_filtering(self):
        task = self.make_task("214", [(2, "第2话", 1, 1, 0), (3, "第3话", 1, 1, 0)])
        self.seed(task.savePath, "第2话", 1)
        self.seed(task.savePath, "第3话", 1)
        task.epubFailedKeys = {(2, VARIANT_ORIGINAL), (3, VARIANT_ORIGINAL)}
        s = self.harness.GetEpubStats(task)
        self.assertEqual((s["totalItems"], s["doneItems"], s["failed"], s["state"]),
                         (2, 0, 2, "failed"))
        # 第2话文件出现（例如上次成功）而第3话失败 → partial_failed
        self.put_file(self.out_path(task, 2, VARIANT_ORIGINAL))
        s = self.harness.GetEpubStats(task)
        self.assertEqual((s["doneItems"], s["failed"], s["state"]), (1, 2, "partial_failed"))
        # 非 eligible / 失效 key 不计入 failed
        task.epubFailedKeys = {(2, VARIANT_ORIGINAL), (3, VARIANT_WAIFU2X), (99, VARIANT_ORIGINAL)}
        self.put_file(self.out_path(task, 3, VARIANT_ORIGINAL))
        s = self.harness.GetEpubStats(task)
        self.assertEqual((s["doneItems"], s["failed"], s["state"]), (2, 1, "partial_failed"))
        # 清除失败 key → done
        task.epubFailedKeys = set()
        s = self.harness.GetEpubStats(task)
        self.assertEqual((s["doneItems"], s["failed"], s["state"]), (2, 0, "done"))

    def test_waifu_only_chapter_counts_done_chapter(self):
        task = self.make_task("217", [(6, "第6话", 1, 0, 1)])
        self.seed(task.convertPath, "第6话", 1, ext="png")
        s = self.harness.GetEpubStats(task)
        self.assertEqual((s["totalItems"], s["doneItems"], s["totalChapters"], s["doneChapters"]),
                         (1, 0, 1, 0))
        self.assertEqual(s["state"], "idle")
        self.put_file(self.out_path(task, 6, VARIANT_WAIFU2X))
        s = self.harness.GetEpubStats(task)
        self.assertEqual((s["doneItems"], s["doneChapters"], s["state"]), (1, 1, "done"))

    def test_elapsed_passthrough(self):
        task = self.make_task("215", [(2, "第2话", 1, 1, 0)])
        for value in (None, 0.0, 2.35, 12.5):
            task.epubElapsed = value
            self.assertEqual(self.harness.GetEpubStats(task)["elapsed"], value)

    def test_exception_returns_empty_stats(self):
        task = self.make_task("216", [(2, "第2话", 1, 1, 0)])
        with mock.patch.object(self.harness, "GetEpubEligibleItems", side_effect=RuntimeError("boom")), \
                mock.patch.object(Log, "Error") as log_err:
            self.assertEqual(self.harness.GetEpubStats(task), EMPTY_STATS)
            self.assertTrue(log_err.called)


# =========================================================================
# D. _QueueEpubExport：job 上下文 / pending 登记 / 返回 0 不污染状态
# =========================================================================

class QueueTrackingTest(EpubStateBase):
    def test_auto_queue_builds_job_and_tracks_pending(self):
        self.assertFalse(hasattr(self.harness, "_epubJobs"),
                         "Harness 绕过 __init__：_QueueEpubExport 必须懒初始化 _epubJobs")
        task = self.make_task("301", [(2, "第2话", 1, 1, 0)])
        self.seed(task.savePath, "第2话", 1)
        self.harness.downloadDict[task.bookId] = task
        with mock.patch("view.download.download_status.time.monotonic", return_value=1000.5):
            queued = self.harness._OnEpsProgress(task, 2)
        self.assertEqual(len(queued), 1)
        taskId = queued[0]
        self.assertEqual(taskId, self.fake.nextId)
        self.assertEqual(len(self.fake.calls), 1)
        call = self.fake.calls[0]
        self.assertEqual(call["callBack"], self.harness._OnAutoEpubBack)
        self.assertIs(call["auto"], True)
        self.assertIs(call["overwrite"], False)
        job = call["backParam"]
        self.assertIsInstance(job, dict)
        self.assertEqual(job["bookId"], "301")
        self.assertEqual(job["epsId"], 2)
        self.assertEqual(job["variant"], VARIANT_ORIGINAL)
        self.assertIs(job["auto"], True)
        self.assertEqual(job["taskId"], taskId)
        self.assertEqual(job["startedAt"], 1000.5)
        self.assertIs(self.harness._epubJobs[taskId], job)
        self.assertEqual(len(self.harness._epubJobs), 1)
        self.assertEqual(task.epubPending, 1)
        self.assertEqual(task.epubFailedKeys, set())
        self.assertIsNone(task.epubElapsed)
        self.assertEqual(self.harness.tableUpdates, [task])
        stats = self.harness.GetEpubStats(task)
        self.assertEqual((stats["pending"], stats["state"], stats["totalItems"]), (1, "running", 1))

    def test_auto_queue_zero_return_does_not_touch_pending_or_jobs(self):
        task = self.make_task("302", [(2, "第2话", 1, 1, 0)])
        self.seed(task.savePath, "第2话", 1)
        self.harness.downloadDict[task.bookId] = task
        self.fake.forceZero = True
        self.assertEqual(self.harness._OnEpsProgress(task, 2), [])
        self.assertEqual(len(self.fake.calls), 1)
        self.assertEqual(task.epubPending, 0)
        self.assertEqual(getattr(self.harness, "_epubJobs", {}), {})
        self.assertEqual(self.harness.tableUpdates, [])
        self.assertEqual(self.harness.GetEpubStats(task)["state"], "idle")

    def test_duplicate_active_key_does_not_double_count_pending(self):
        task = self.make_task("303", [(2, "第2话", 1, 1, 0)])
        self.seed(task.savePath, "第2话", 1)
        self.harness.downloadDict[task.bookId] = task
        queued = self.harness._OnEpsProgress(task, 2)
        self.assertEqual(len(queued), 1)
        # 同 key 仍在 active：第二次入队被替身返回 0
        self.assertEqual(self.harness._OnEpsProgress(task, 2), [])
        self.assertEqual(len(self.fake.calls), 2)
        self.assertEqual(task.epubPending, 1)
        self.assertEqual(len(self.harness._epubJobs), 1)
        self.assertEqual(self.harness.tableUpdates, [task])

    def test_auto_existing_file_returns_zero_without_tracking(self):
        task = self.make_task("304", [(2, "第2话", 1, 1, 0)])
        self.seed(task.savePath, "第2话", 1)
        self.harness.downloadDict[task.bookId] = task
        self.put_file(self.out_path(task, 2, VARIANT_ORIGINAL))
        self.assertEqual(self.harness._OnEpsProgress(task, 2), [])
        self.assertEqual(self.fake.calls, [], "自动导出已有输出在入队前就应跳过")
        self.assertEqual(task.epubPending, 0)
        self.assertEqual(getattr(self.harness, "_epubJobs", {}), {})
        self.assertEqual(self.harness.tableUpdates, [])

    def test_manual_queue_fills_job_in_place_and_keeps_batch_identity(self):
        task = self.make_task("305", [(2, "第2话", 1, 1, 1)])
        self.seed(task.savePath, "第2话", 1)
        self.seed(task.convertPath, "第2话", 1, ext="png")
        self.harness.downloadDict[task.bookId] = task
        batch = {"total": 1, "done": 0, "okOriginal": 0, "okWaifu": 0, "failed": 0}
        job = {"batch": batch, "variant": VARIANT_WAIFU2X}
        with mock.patch("view.download.download_status.time.monotonic", return_value=2000.0):
            taskId = self.harness._QueueEpubExport(
                task, 2, VARIANT_WAIFU2X, auto=False, overwrite=True,
                backParam=job, callBack=self.harness._OnManualEpubBack)
        self.assertEqual(taskId, self.fake.nextId)
        self.assertEqual(len(self.fake.calls), 1)
        call = self.fake.calls[0]
        self.assertIs(call["backParam"], job)
        self.assertIs(job["batch"], batch)
        self.assertEqual(job["variant"], VARIANT_WAIFU2X)
        self.assertEqual(job["bookId"], "305")
        self.assertEqual(job["epsId"], 2)
        self.assertEqual(job["taskId"], taskId)
        self.assertEqual(job["startedAt"], 2000.0)
        self.assertEqual(batch, {"total": 1, "done": 0, "okOriginal": 0, "okWaifu": 0, "failed": 0},
                         "入队不得改 batch 计数")
        self.assertEqual(call["callBack"], self.harness._OnManualEpubBack)
        self.assertIs(call["auto"], False)
        self.assertIs(call["overwrite"], True)
        self.assertIs(self.harness._epubJobs[taskId], job)
        self.assertEqual(task.epubPending, 1)
        self.assertEqual(self.harness.tableUpdates, [task])

    def test_manual_overwrite_true_replaces_existing(self):
        task = self.make_task("306", [(2, "第2话", 1, 1, 0)])
        self.seed(task.savePath, "第2话", 1)
        self.harness.downloadDict[task.bookId] = task
        out = self.out_path(task, 2, VARIANT_ORIGINAL)
        self.put_file(out)
        job = {"batch": {"total": 1, "done": 0, "okOriginal": 0, "okWaifu": 0, "failed": 0},
               "variant": VARIANT_ORIGINAL}
        taskId = self.harness._QueueEpubExport(task, 2, VARIANT_ORIGINAL, auto=False, overwrite=True,
                                               backParam=job, callBack=self.harness._OnManualEpubBack)
        self.assertTrue(taskId > 0)
        self.assertEqual(len(self.fake.calls), 1)
        self.assertEqual(task.epubPending, 1)

    def test_manual_existing_without_overwrite_returns_zero_without_tracking(self):
        task = self.make_task("307", [(2, "第2话", 1, 1, 0)])
        self.seed(task.savePath, "第2话", 1)
        self.harness.downloadDict[task.bookId] = task
        self.put_file(self.out_path(task, 2, VARIANT_ORIGINAL))
        job = {"batch": {"total": 1, "done": 0, "okOriginal": 0, "okWaifu": 0, "failed": 0},
               "variant": VARIANT_ORIGINAL}
        taskId = self.harness._QueueEpubExport(task, 2, VARIANT_ORIGINAL, auto=False, overwrite=False,
                                               backParam=job, callBack=self.harness._OnManualEpubBack)
        self.assertEqual(taskId, 0)
        self.assertEqual(self.fake.calls, [])
        self.assertEqual(task.epubPending, 0)
        self.assertEqual(getattr(self.harness, "_epubJobs", {}), {})
        self.assertEqual(self.harness.tableUpdates, [])

    def test_manual_zero_return_does_not_track(self):
        task = self.make_task("308", [(2, "第2话", 1, 1, 0)])
        self.seed(task.savePath, "第2话", 1)
        self.harness.downloadDict[task.bookId] = task
        self.fake.forceZero = True
        batch = {"total": 1, "done": 0, "okOriginal": 0, "okWaifu": 0, "failed": 0}
        job = {"batch": batch, "variant": VARIANT_ORIGINAL}
        taskId = self.harness._QueueEpubExport(task, 2, VARIANT_ORIGINAL, auto=False, overwrite=True,
                                               backParam=job, callBack=self.harness._OnManualEpubBack)
        self.assertEqual(taskId, 0)
        self.assertEqual(task.epubPending, 0)
        self.assertEqual(getattr(self.harness, "_epubJobs", {}), {})
        self.assertEqual(self.harness.tableUpdates, [])
        self.assertNotIn("taskId", job)
        self.assertNotIn("startedAt", job)
        self.assertEqual(batch, {"total": 1, "done": 0, "okOriginal": 0, "okWaifu": 0, "failed": 0})

    def test_task_without_new_attrs_falls_back(self):
        task = self.make_task("309", [(2, "第2话", 1, 1, 0)])
        self.seed(task.savePath, "第2话", 1)
        self.harness.downloadDict[task.bookId] = task
        del task.epubPending
        del task.epubFailedKeys
        del task.epubElapsed
        self.assertEqual(self.harness.GetEpubStats(task)["state"], "idle")
        taskId = self.harness._QueueEpubExport(task, 2, VARIANT_ORIGINAL, auto=True)
        self.assertTrue(taskId > 0)
        self.assertEqual(task.epubPending, 1)
        job = self.fake.calls[0]["backParam"]
        with mock.patch.object(QtOwner, "ShowErrOne"):
            self.harness._OnAutoEpubBack(Status.Error, job, "x")
        self.assertEqual(task.epubPending, 0)
        self.assertIn((2, VARIANT_ORIGINAL), task.epubFailedKeys)
        self.assertIsNotNone(task.epubElapsed)

    def test_queue_when_paused_resumes_then_queues(self):
        task = self.make_task("310", [(2, "第2话", 1, 1, 0)])
        self.seed(task.savePath, "第2话", 1)
        self.harness.downloadDict[task.bookId] = task
        self.harness._epubPaused = True
        taskId = self.harness._QueueEpubExport(task, 2, VARIANT_ORIGINAL, auto=True)
        self.assertTrue(taskId > 0)
        self.assertFalse(self.harness._epubPaused)
        self.assertEqual(self.fake.resumeCalls, 1)
        self.assertEqual(task.epubPending, 1)
        self.assertEqual(len(self.harness._epubJobs), 1)


# =========================================================================
# E. _FinalizeEpubJob / 回调：成功、失败、幂等、task 删除、paused、旧 2 参
# =========================================================================

class FinalizeEpubJobTest(EpubStateBase):
    def test_success_then_failure_transitions_and_idempotent_finalize(self):
        task = self.make_task("401", [(2, "第2话", 1, 1, 1)])
        self.seed(task.savePath, "第2话", 1)
        self.seed(task.convertPath, "第2话", 1, ext="png")
        self.harness.downloadDict[task.bookId] = task
        with mock.patch("view.download.download_status.time.monotonic", return_value=100.0):
            idO = self.harness._QueueEpubExport(task, 2, VARIANT_ORIGINAL, auto=True)
            idW = self.harness._QueueEpubExport(task, 2, VARIANT_WAIFU2X, auto=True)
        self.assertEqual(task.epubPending, 2)
        self.assertEqual(len(self.harness._epubJobs), 2)
        jobO = self.fake.calls[0]["backParam"]
        jobW = self.fake.calls[1]["backParam"]
        task.epubFailedKeys = {(2, VARIANT_ORIGINAL), (2, VARIANT_WAIFU2X)}
        task.epubElapsed = 9.9
        s = self.harness.GetEpubStats(task)
        self.assertEqual((s["totalItems"], s["doneItems"], s["pending"], s["failed"], s["state"], s["elapsed"]),
                         (2, 0, 2, 2, "running", 9.9))

        outO = self.out_path(task, 2, VARIANT_ORIGINAL)
        outW = self.out_path(task, 2, VARIANT_WAIFU2X)
        self.put_file(outO)
        with mock.patch.object(QtOwner, "ShowErrOne") as show_err, \
                mock.patch.object(Log, "Info") as log_info, \
                mock.patch("view.download.download_status.time.monotonic", return_value=102.5):
            self.harness._OnAutoEpubBack(Status.Ok, jobO, outO)
            show_err.assert_not_called()
            log_info.assert_any_call("EPUB 自动导出完成: {}".format(outO))
        self.assertEqual(task.epubPending, 1)
        self.assertEqual(task.epubFailedKeys, {(2, VARIANT_WAIFU2X)})
        self.assertEqual(task.epubElapsed, 2.5)
        self.assertNotIn(idO, self.harness._epubJobs)
        self.assertIn(idW, self.harness._epubJobs)
        self.assertEqual(len(self.harness.tableUpdates), 3)  # 2 次入队 + 1 次结算
        s = self.harness.GetEpubStats(task)
        self.assertEqual((s["doneItems"], s["doneChapters"], s["pending"], s["failed"], s["state"], s["elapsed"]),
                         (1, 1, 1, 1, "running", 2.5))

        # 同一 job 重复结算：不重复扣 pending / 不重算 elapsed / 不再刷新表格
        updatesBefore = len(self.harness.tableUpdates)
        self.harness._FinalizeEpubJob(jobO, Status.Ok)
        self.assertEqual(task.epubPending, 1)
        self.assertEqual(task.epubElapsed, 2.5)
        self.assertEqual(len(self.harness.tableUpdates), updatesBefore)

        # 第 2 项失败：pending 0、失败 key 写入、elapsed 更新 → partial_failed
        with mock.patch.object(QtOwner, "ShowErrOne") as show_err, \
                mock.patch.object(Log, "Info") as log_info, \
                mock.patch("view.download.download_status.time.monotonic", return_value=103.0):
            self.harness._OnAutoEpubBack(Status.Error, jobW, "磁盘已满")
            show_err.assert_called_once_with("EPUB 自动导出失败：磁盘已满")
            log_info.assert_not_called()
        self.assertEqual(task.epubPending, 0)
        self.assertEqual(task.epubFailedKeys, {(2, VARIANT_WAIFU2X)})
        self.assertEqual(task.epubElapsed, 3.0)
        self.assertEqual(self.harness._epubJobs, {})
        s = self.harness.GetEpubStats(task)
        self.assertEqual((s["doneItems"], s["pending"], s["failed"], s["state"], s["elapsed"]),
                         (1, 0, 1, "partial_failed", 3.0))

    def test_failure_then_retry_success_clears_failed_key(self):
        task = self.make_task("402", [(2, "第2话", 1, 1, 0)])
        self.seed(task.savePath, "第2话", 1)
        self.harness.downloadDict[task.bookId] = task
        out = self.out_path(task, 2, VARIANT_ORIGINAL)
        with mock.patch("view.download.download_status.time.monotonic", return_value=200.0):
            id1 = self.harness._QueueEpubExport(task, 2, VARIANT_ORIGINAL, auto=True)
        job1 = self.fake.calls[0]["backParam"]
        with mock.patch.object(QtOwner, "ShowErrOne") as show_err, \
                mock.patch.object(Log, "Info") as log_info, \
                mock.patch("view.download.download_status.time.monotonic", return_value=203.25):
            self.harness._OnAutoEpubBack(Status.Error, job1, "坏图")
        show_err.assert_called_once_with("EPUB 自动导出失败：坏图")
        log_info.assert_not_called()
        self.assertEqual(task.epubPending, 0)
        self.assertEqual(task.epubFailedKeys, {(2, VARIANT_ORIGINAL)})
        self.assertEqual(task.epubElapsed, 3.25)
        self.assertEqual(self.harness.GetEpubStats(task)["state"], "failed")
        self.assertNotIn(id1, self.harness._epubJobs)

        # 重试：暂停后恢复或手动重导同一 key → 成功应清除失败 key
        self.fake.active.clear()
        with mock.patch("view.download.download_status.time.monotonic", return_value=300.0):
            id2 = self.harness._QueueEpubExport(task, 2, VARIANT_ORIGINAL, auto=True)
        self.assertTrue(id2 > 0)
        self.assertEqual(task.epubPending, 1)
        s = self.harness.GetEpubStats(task)
        self.assertEqual((s["pending"], s["failed"], s["state"]), (1, 1, "running"))
        self.put_file(out)
        job2 = self.fake.calls[1]["backParam"]
        with mock.patch.object(Log, "Info"), \
                mock.patch("view.download.download_status.time.monotonic", return_value=301.0):
            self.harness._OnAutoEpubBack(Status.Ok, job2, out)
        self.assertEqual(task.epubPending, 0)
        self.assertEqual(task.epubFailedKeys, set())
        self.assertEqual(task.epubElapsed, 1.0)
        s = self.harness.GetEpubStats(task)
        self.assertEqual((s["doneItems"], s["failed"], s["state"]), (1, 0, "done"))

    def test_task_missing_clears_job_without_error(self):
        task = self.make_task("403", [(2, "第2话", 1, 1, 0)])
        self.seed(task.savePath, "第2话", 1)
        self.harness.downloadDict[task.bookId] = task
        with mock.patch("view.download.download_status.time.monotonic", return_value=400.0):
            taskId = self.harness._QueueEpubExport(task, 2, VARIANT_ORIGINAL, auto=True)
        job = self.fake.calls[0]["backParam"]
        self.harness.downloadDict.pop(task.bookId)  # 记录已删
        with mock.patch.object(Log, "Info") as log_info:
            self.harness._OnAutoEpubBack(Status.Ok, job, "x")
            log_info.assert_any_call("EPUB 自动导出完成: x")
        self.assertEqual(self.harness._epubJobs, {})
        self.assertEqual(task.epubPending, 1, "task 不存在时只剩 job 记录被清理")
        self.assertIsNone(task.epubElapsed)
        self.assertNotIn(taskId, self.harness._epubJobs)

    def test_non_dict_job_noop(self):
        with mock.patch.object(Log, "Error") as log_err:
            self.harness._FinalizeEpubJob(None, Status.Ok)
            self.harness._FinalizeEpubJob("abc", Status.Error)
            self.harness._FinalizeEpubJob(123, Status.Ok)
        log_err.assert_not_called()
        self.assertEqual(getattr(self.harness, "_epubJobs", {}), {})

    def test_paused_job_does_not_change_counters(self):
        task = self.make_task("404", [(2, "第2话", 1, 1, 1)])
        self.seed(task.savePath, "第2话", 1)
        self.seed(task.convertPath, "第2话", 1, ext="png")
        self.harness.downloadDict[task.bookId] = task
        with mock.patch("view.download.download_status.time.monotonic", return_value=500.0):
            idO = self.harness._QueueEpubExport(task, 2, VARIANT_ORIGINAL, auto=True)
            idW = self.harness._QueueEpubExport(task, 2, VARIANT_WAIFU2X, auto=True)
        jobO = self.fake.calls[0]["backParam"]
        jobW = self.fake.calls[1]["backParam"]
        task.epubElapsed = 4.2
        task.epubFailedKeys = {(2, VARIANT_ORIGINAL)}
        jobO["paused"] = True
        with mock.patch.object(Log, "Info") as log_info, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err, \
                mock.patch("view.download.download_status.time.monotonic", return_value=999.0):
            self.harness._OnAutoEpubBack(Status.Ok, jobO, "x")
            log_info.assert_not_called()
            show_err.assert_not_called()
        self.assertEqual(task.epubPending, 2, "paused job 不得扣 pending")
        self.assertEqual(task.epubFailedKeys, {(2, VARIANT_ORIGINAL)})
        self.assertEqual(task.epubElapsed, 4.2)
        self.assertNotIn(idO, self.harness._epubJobs)
        self.assertIn(idW, self.harness._epubJobs)
        jobW["paused"] = True
        with mock.patch.object(Log, "Info") as log_info, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err, \
                mock.patch("view.download.download_status.time.monotonic", return_value=999.0):
            self.harness._OnAutoEpubBack(Status.Error, jobW, "late")
            log_info.assert_not_called()
            show_err.assert_not_called()
        self.assertEqual(self.harness._epubJobs, {})
        self.assertEqual(task.epubPending, 2)
        self.assertEqual(task.epubElapsed, 4.2)

    def test_auto_back_old_two_arg_signature_compatible(self):
        with mock.patch.object(Log, "Info") as log_info:
            self.harness._OnAutoEpubBack(Status.Ok, "旧式消息")
            log_info.assert_called_once_with("EPUB 自动导出完成: 旧式消息")
        with mock.patch.object(QtOwner, "ShowErrOne") as show_err:
            self.harness._OnAutoEpubBack(Status.Error, "旧式失败")
            show_err.assert_called_once_with("EPUB 自动导出失败：旧式失败")
        self.assertEqual(getattr(self.harness, "_epubJobs", {}), {})

    def test_auto_back_three_arg_with_non_dict_job_is_legacy_msg(self):
        # 3 参调用但 job=None：第二参按旧式 msg 处理，不应把 None 当 job 出错
        with mock.patch.object(Log, "Info") as log_info:
            self.harness._OnAutoEpubBack(Status.Ok, None, "消息")
            log_info.assert_called_once_with("EPUB 自动导出完成: 消息")

    def test_manual_paused_callback_does_not_update_batch(self):
        batch = {"total": 1, "done": 0, "okOriginal": 0, "okWaifu": 0, "failed": 0}
        job = {"batch": batch, "variant": VARIANT_ORIGINAL, "paused": True}
        with mock.patch.object(QtOwner, "ShowErrOne") as show_err, \
                mock.patch.object(QtOwner, "ShowMsg") as show_msg:
            self.harness._OnManualEpubBack(Status.Error, job, "late")
            show_err.assert_not_called()
            show_msg.assert_not_called()
        self.assertEqual(batch, {"total": 1, "done": 0, "okOriginal": 0, "okWaifu": 0, "failed": 0})
        self.assertFalse(batch.get("finished", False))


# =========================================================================
# F. PauseEpubExports / ResumeEpubExports
# =========================================================================

class PauseResumeTest(EpubStateBase):
    def test_resume_is_noop_when_not_paused(self):
        self.assertEqual(self._tpMock.call_count, 0)
        self.assertFalse(self.harness.ResumeEpubExports())
        self.assertEqual(self._tpMock.call_count, 0, "未暂停时不得实例化/调用 TaskEpub")
        self.assertEqual(self.fake.resumeCalls, 0)
        self.assertFalse(getattr(self.harness, "_epubPaused", False))

    def test_pause_resets_pending_marks_jobs_and_clears_records(self):
        task1 = self.make_task("501", [(2, "第2话", 1, 1, 1)])
        task2 = self.make_task("502", [(3, "第3话", 1, 1, 0)])
        task3 = self.make_task("503", [(4, "第4话", 1, 1, 0)])
        task4 = self.make_task("504", [(5, "第5话", 1, 1, 0)])
        for task in (task1, task2, task3, task4):
            self.seed(task.savePath, task.epsInfo[task.epsIds[0]].epsTitle, 1)
            self.harness.downloadDict[task.bookId] = task
        self.seed(task1.convertPath, "第2话", 1, ext="png")
        with mock.patch("view.download.download_status.time.monotonic", return_value=600.0):
            idO = self.harness._QueueEpubExport(task1, 2, VARIANT_ORIGINAL, auto=True)
            idW = self.harness._QueueEpubExport(task1, 2, VARIANT_WAIFU2X, auto=True)
            batch = {"total": 1, "done": 0, "okOriginal": 0, "okWaifu": 0, "failed": 0}
            jobM = {"batch": batch, "variant": VARIANT_ORIGINAL}
            idM = self.harness._QueueEpubExport(task2, 3, VARIANT_ORIGINAL, auto=False, overwrite=True,
                                                backParam=jobM, callBack=self.harness._OnManualEpubBack)
        self.assertTrue(idO > 0 and idW > 0 and idM > 0)
        jobO = self.fake.calls[0]["backParam"]
        jobW = self.fake.calls[1]["backParam"]
        task4.epubPending = 2           # 模拟缺失 job 记录的 pending（也须归零）
        task4.epubFailedKeys = {(5, VARIANT_ORIGINAL)}
        task1.epubElapsed = 7.5
        self.put_file(self.out_path(task1, 2, VARIANT_ORIGINAL))  # 磁盘：第2话原图已完成 → partial
        self.assertEqual((task1.epubPending, task2.epubPending), (2, 1))
        self.assertEqual(len(self.harness._epubJobs), 3)
        s = self.harness.GetEpubStats(task1)
        self.assertEqual((s["doneItems"], s["pending"], s["state"]), (1, 2, "running"))

        self.fake.pauseCount = 3
        before = len(self.harness.tableUpdates)
        count = self.harness.PauseEpubExports()
        self.assertEqual(count, 3)
        self.assertEqual(self.fake.pauseCalls, 1)
        self.assertIs(self.harness._epubPaused, True)
        self.assertEqual(self.harness._epubJobs, {})
        for job in (jobO, jobW, jobM):
            self.assertIs(job.get("paused"), True)
        self.assertIs(batch.get("paused"), True)
        self.assertEqual((batch["done"], batch["failed"]), (0, 0))
        self.assertEqual(task1.epubPending, 0)
        self.assertEqual(task2.epubPending, 0)
        self.assertEqual(task4.epubPending, 0)
        self.assertEqual(task3.epubPending, 0)
        # 不新增 failedKeys、不改 epubElapsed
        self.assertEqual(task1.epubFailedKeys, set())
        self.assertEqual(task1.epubElapsed, 7.5)
        self.assertEqual(task4.epubFailedKeys, {(5, VARIANT_ORIGINAL)})
        self.assertEqual(task2.epubFailedKeys, set())
        self.assertIsNone(task2.epubElapsed)
        # 只刷新 pending>0 的 task（task1/task2/task4），pending=0 的 task3 不刷新
        updated = self.harness.tableUpdates[before:]
        self.assertEqual(len(updated), 3)
        self.assertEqual({id(t) for t in updated}, {id(task1), id(task2), id(task4)})
        # 暂停后状态列按磁盘真实情况：partial / idle / failed，无“已暂停”状态
        s1 = self.harness.GetEpubStats(task1)
        self.assertEqual((s1["doneItems"], s1["pending"], s1["failed"], s1["elapsed"], s1["state"]),
                         (1, 0, 0, 7.5, "partial"))
        s2 = self.harness.GetEpubStats(task2)
        self.assertEqual((s2["doneItems"], s2["pending"], s2["failed"], s2["state"]),
                         (0, 0, 0, "idle"))
        s4 = self.harness.GetEpubStats(task4)
        self.assertEqual((s4["doneItems"], s4["failed"], s4["state"]), (0, 1, "failed"))

        # 暂停后迟到的回调：不扣 pending、不加 failed、不改 elapsed、不弹提示、不更新 batch
        with mock.patch.object(Log, "Info") as log_info, \
                mock.patch.object(Log, "Error") as log_err, \
                mock.patch.object(QtOwner, "ShowErrOne") as show_err, \
                mock.patch.object(QtOwner, "ShowMsg") as show_msg, \
                mock.patch("view.download.download_status.time.monotonic", return_value=999.0):
            self.harness._OnAutoEpubBack(Status.Ok, jobO, "x")
            self.harness._OnAutoEpubBack(Status.Error, jobW, "late")
            self.harness._OnAutoEpubBack(Status.Error, jobM, "late")
            self.harness._OnManualEpubBack(Status.Error, jobM, "late")
            self.harness._OnAutoEpubBack(Status.Ok, jobM, "late")
            log_info.assert_not_called()
            log_err.assert_not_called()
            show_err.assert_not_called()
            show_msg.assert_not_called()
        self.assertEqual(task1.epubPending, 0)
        self.assertEqual(task1.epubFailedKeys, set())
        self.assertEqual(task1.epubElapsed, 7.5)
        self.assertEqual(task2.epubPending, 0)
        self.assertIsNone(task2.epubElapsed)
        self.assertEqual(batch["done"], 0)
        self.assertFalse(batch.get("finished", False))
        self.assertEqual(self.harness._epubJobs, {})

    def test_paused_auto_hook_does_not_queue_until_resumed(self):
        task = self.make_task("510", [(2, "第2话", 1, 1, 0)])
        self.seed(task.savePath, "第2话", 1)
        self.harness.downloadDict[task.bookId] = task
        self.fake.pauseCount = 0
        self.assertEqual(self.harness.PauseEpubExports(), 0)
        self.assertEqual(self.harness.PauseEpubExports(), 0, "重复暂停安全")
        self.assertEqual(self.fake.pauseCalls, 2)
        self.assertIs(self.harness._epubPaused, True)
        # 暂停期间自动导出钩子不排队、不增 pending、不刷新表格
        self.assertEqual(self.harness._OnEpsProgress(task, 2), [])
        self.assertEqual(self.fake.calls, [])
        self.assertEqual(task.epubPending, 0)
        self.assertEqual(self.harness.tableUpdates, [])
        s = self.harness.GetEpubStats(task)
        self.assertEqual((s["totalItems"], s["pending"], s["state"]), (1, 0, "idle"))
        # 恢复：首次 True、再次 False；恢复后自动导出重新正常排队
        self.assertTrue(self.harness.ResumeEpubExports())
        self.assertEqual(self.fake.resumeCalls, 1)
        self.assertIs(self.harness._epubPaused, False)
        self.assertFalse(self.harness.ResumeEpubExports())
        self.assertEqual(self.fake.resumeCalls, 1)
        queued = self.harness._OnEpsProgress(task, 2)
        self.assertEqual(len(queued), 1)
        self.assertEqual(task.epubPending, 1)
        self.assertEqual(len(self.harness._epubJobs), 1)
        s = self.harness.GetEpubStats(task)
        self.assertEqual((s["pending"], s["state"]), (1, "running"))
        # 恢复后自动导出回调正常结算
        job = self.fake.calls[0]["backParam"]
        out = self.out_path(task, 2, VARIANT_ORIGINAL)
        self.put_file(out)
        with mock.patch.object(Log, "Info") as log_info:
            self.harness._OnAutoEpubBack(Status.Ok, job, out)
            log_info.assert_any_call("EPUB 自动导出完成: {}".format(out))
        self.assertEqual(task.epubPending, 0)
        s = self.harness.GetEpubStats(task)
        self.assertEqual((s["doneItems"], s["state"]), (1, "done"))

    def test_auto_switch_off_blocks_auto_queue(self):
        task = self.make_task("511", [(2, "第2话", 1, 1, 0)])
        self.seed(task.savePath, "第2话", 1)
        self.harness.downloadDict[task.bookId] = task
        Setting.EpubAutoAfterDownload.SetValue(0)
        self.assertEqual(self.harness._OnEpsProgress(task, 2), [])
        self.assertEqual(self.fake.calls, [])
        self.assertEqual(task.epubPending, 0)
        Setting.EpubAutoAfterDownload.SetValue(1)
        self.assertEqual(len(self.harness._OnEpsProgress(task, 2)), 1)

    def test_pause_taskepub_exception_still_pauses_safely(self):
        task = self.make_task("520", [(2, "第2话", 1, 1, 0)])
        self.seed(task.savePath, "第2话", 1)
        self.harness.downloadDict[task.bookId] = task
        self.harness._QueueEpubExport(task, 2, VARIANT_ORIGINAL, auto=True)
        job = self.fake.calls[0]["backParam"]
        self.assertEqual(task.epubPending, 1)
        self.fake.pauseError = RuntimeError("pause failed")
        with mock.patch.object(Log, "Error") as log_err:
            count = self.harness.PauseEpubExports()
            self.assertTrue(log_err.called)
        self.assertEqual(count, 0)
        self.assertIs(self.harness._epubPaused, True)
        self.assertIs(job.get("paused"), True)
        self.assertEqual(self.harness._epubJobs, {})
        self.assertEqual(task.epubPending, 0)
        self.assertEqual(self.harness.GetEpubStats(task)["state"], "idle")
        # Resume 异常也不能崩：仍清暂停标志并返回 True
        self.fake.resumeError = RuntimeError("resume failed")
        with mock.patch.object(Log, "Error") as log_err:
            self.assertTrue(self.harness.ResumeEpubExports())
            self.assertTrue(log_err.called)
        self.assertIs(self.harness._epubPaused, False)
        self.assertEqual(self.fake.resumeCalls, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
