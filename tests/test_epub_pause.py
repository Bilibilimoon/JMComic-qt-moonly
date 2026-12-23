# -*- coding: utf-8 -*-
"""R11 测试：TaskEpub 可恢复暂停（PauseAll / Resume / IsPaused）与 epoch 取消。

真实 TaskEpub 单例 + 真实 BuildEpub（临时目录 + Pillow 造图），只在慢速页处理处
mock epub_export._ProcessChapterImage 来制造“正在写的那一章”。
不读写真实配置/数据，不联网，不启动主程序。

运行（仓库根目录）：
    $env:QT_QPA_PLATFORM='offscreen'
    build\venv-sr\Scripts\python.exe -X utf8 -m unittest tests.test_epub_pause -v
"""
import logging
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from PIL import Image
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

APP = QApplication.instance() or QApplication([])
logging.getLogger().addHandler(logging.NullHandler())

from task.task_epub import TaskEpub
from tools import epub_export
from tools.epub_export import EpubExportMeta, VARIANT_ORIGINAL
from tools.status import Status


def make_image(path, size=(20, 30), color=(200, 30, 30)):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    Image.new("RGB", size, color).save(path, format="JPEG")
    return path


def wait_until(predicate, timeout=10.0, step=0.01):
    deadline = time.time() + timeout
    while time.time() < deadline:
        QCoreApplication.processEvents()
        if predicate():
            return True
        time.sleep(step)
    QCoreApplication.processEvents()
    return bool(predicate())


def run_events(seconds=0.05):
    deadline = time.time() + seconds
    while time.time() < deadline:
        QCoreApplication.processEvents()
        time.sleep(0.005)
    QCoreApplication.processEvents()


def part_files(directory):
    if not os.path.isdir(directory):
        return []
    return [n for n in os.listdir(directory) if n.startswith(".part-")]


class TaskEpubPauseTest(unittest.TestCase):
    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-r11-pause-")
        self.srcDir = os.path.join(self.tmpDir, "original", "第1话")
        os.makedirs(self.srcDir, exist_ok=True)
        self.p1 = make_image(os.path.join(self.srcDir, "0001.jpg"), color=(200, 30, 30))
        self.p2 = make_image(os.path.join(self.srcDir, "0002.jpg"), color=(30, 30, 200))
        self.p3 = make_image(os.path.join(self.srcDir, "0003.jpg"), color=(30, 200, 30))
        self.outDir = os.path.join(self.tmpDir, "out")
        self.out1 = os.path.join(self.outDir, "book1.epub")
        self.out2 = os.path.join(self.outDir, "book2.epub")
        # 每个用例用新的 TaskEpub 单例（干净的去重集合/暂停状态/线程），沿用旧测试模式。
        TaskEpub._objs.pop(TaskEpub, None)
        self.task = TaskEpub()

    def tearDown(self):
        task = getattr(self, "task", None)
        if task is not None:
            try:
                task.Stop()
            except Exception:
                pass
            try:
                task.thread.join(5)
            except Exception:
                pass
            try:
                task.taskObj.epubBack.disconnect(task.HandlerTask)
            except Exception:
                pass
            TaskEpub._objs.pop(TaskEpub, None)
            self.task = None
        shutil.rmtree(self.tmpDir, ignore_errors=True)

    def _meta(self, **kwargs):
        data = dict(title="作品名", chapterTitle="第1话", author="作者", description="简介",
                    tags=("t1", "t2"), bookId="88", epsId=2, variant=VARIANT_ORIGINAL)
        data.update(kwargs)
        return EpubExportMeta(**data)

    # ------------------------------------------------------------------
    # 运行中 + 排队任务：PauseAll 立即清状态、无回调/无输出，Resume 后同 key 可重跑
    # ------------------------------------------------------------------
    def test_pause_all_cancels_running_and_queued_then_resume_same_key(self):
        origProcess = epub_export._ProcessChapterImage
        processed = []
        entered = threading.Event()
        release = threading.Event()
        calls = []

        def slowProcess(path):
            processed.append(os.path.basename(path))
            entered.set()
            release.wait(5)
            return origProcess(path)

        def cb(st, backParam, msg):
            calls.append((backParam, st, msg))

        try:
            with mock.patch.object(epub_export, "_ProcessChapterImage", slowProcess):
                tA = self.task.AddEpubTask(self.out1, [self.p1, self.p2], self._meta(bookId="A", epsId=1),
                                           bookId="A", epsId=1, backParam="old-A", callBack=cb,
                                           cleanFlag="FLAG-A")
                tB = self.task.AddEpubTask(self.out2, [self.p3], self._meta(bookId="B", epsId=1),
                                           bookId="B", epsId=1, backParam="old-B", callBack=cb,
                                           cleanFlag="FLAG-B")
                self.assertGreater(tA, 0)
                self.assertGreater(tB, 0)
                self.assertTrue(entered.wait(5), "第一页未开始处理")
                self.assertTrue(self.task.IsBusy())
                self.assertTrue(self.task.IsKeyActive(("A", 1, "original")))
                self.assertTrue(self.task.IsKeyActive(("B", 1, "original")))
                self.assertEqual(set(self.task.flagToIds), {"FLAG-A", "FLAG-B"})

                count = self.task.PauseAll()
                self.assertEqual(count, 2, "应返回本次取消的任务数(1 运行 + 1 排队)")
                self.assertTrue(self.task.IsPaused())
                self.assertFalse(self.task.IsBusy())
                self.assertFalse(self.task.IsKeyActive(("A", 1, "original")))
                self.assertFalse(self.task.IsKeyActive(("B", 1, "original")))
                self.assertEqual(self.task.tasks, {})
                self.assertEqual(self.task.flagToIds, {})
                self.assertEqual(self.task._activeKeys, set())
                self.assertEqual(self.task._pauseEpoch, 1)
                self.assertTrue(self.task.thread.is_alive(), "PauseAll 不是 Stop：worker 线程必须存活")

                # 暂停期间 AddEpubTask 返回 0：不登记、不加 key、不占用去重集合
                pausedAdd = self.task.AddEpubTask(self.out1, [self.p2], self._meta(bookId="P", epsId=1),
                                                  bookId="P", epsId=1, backParam="paused", callBack=cb)
                self.assertEqual(pausedAdd, 0)
                self.assertFalse(self.task.IsBusy())
                self.assertEqual(self.task.tasks, {})

                release.set()
                # 队列里还剩旧 B 的 taskId；它被弹出即说明旧 A 的 Build 已取消并完成临时文件清理
                self.assertTrue(wait_until(lambda: self.task._inQueue.empty() and processed == ["0001.jpg"],
                                           timeout=5), "旧任务未在下一页前取消")
                run_events(0.25)
                self.assertEqual(processed, ["0001.jpg"], "只处理已在途的第 1 页，第 2 页与 B 均不得执行")
                self.assertEqual(calls, [], "暂停取消不得回调旧任务")
                self.assertFalse(os.path.exists(self.out1))
                self.assertFalse(os.path.exists(self.out2))
                self.assertEqual(part_files(self.outDir), [])
        finally:
            release.set()

        # Resume 不清 epoch、不复活旧任务；同 key 新任务可入队并成功导出
        self.task.Resume()
        self.assertEqual(self.task._pauseEpoch, 1, "Resume 不得回退 epoch")
        self.assertFalse(self.task.IsPaused())
        tNew = self.task.AddEpubTask(self.out1, [self.p1, self.p2], self._meta(bookId="A", epsId=1),
                                     bookId="A", epsId=1, backParam="new-A", callBack=cb)
        self.assertGreater(tNew, 0, "Resume 后同 key 应可重新入队")
        self.assertTrue(wait_until(lambda: len(calls) >= 1), "恢复后的新任务未回调")
        run_events(0.25)
        self.assertEqual([(bp, st) for bp, st, _ in calls], [("new-A", Status.Ok)])
        self.assertEqual(calls[0][2], os.path.abspath(self.out1))
        self.assertTrue(os.path.isfile(self.out1))
        self.assertFalse(os.path.exists(self.out2))
        self.assertFalse(self.task.IsBusy())
        self.assertFalse(self.task.IsKeyActive(("A", 1, "original")))
        self.assertEqual(part_files(self.outDir), [])
        self.assertTrue(self.task.thread.is_alive())

    # ------------------------------------------------------------------
    # 无任务 / 重复 Pause 安全；暂停期间 AddEpubTask 返回 0；Resume 后可入队
    # ------------------------------------------------------------------
    def test_pause_without_tasks_repeated_safe_and_add_while_paused_returns_zero(self):
        self.assertFalse(self.task.IsPaused())
        self.assertEqual(self.task.PauseAll(), 0)
        self.assertTrue(self.task.IsPaused())
        self.assertEqual(self.task._pauseEpoch, 1)
        self.assertEqual(self.task.PauseAll(), 0, "重复 Pause 必须安全且返回 0")
        self.assertTrue(self.task.IsPaused())
        self.assertEqual(self.task._pauseEpoch, 2)
        self.assertFalse(self.task.IsBusy())
        self.assertEqual(self.task.tasks, {})

        calls = []

        def cb(st, backParam, msg):
            calls.append((backParam, st, msg))

        tid = self.task.AddEpubTask(self.out1, [self.p1], self._meta(bookId="P", epsId=0),
                                    bookId="P", epsId=0, backParam="paused", callBack=cb)
        self.assertEqual(tid, 0, "暂停时 AddEpubTask 必须返回 0")
        self.assertEqual(self.task.tasks, {})
        self.assertFalse(self.task.IsBusy())
        self.assertFalse(self.task.IsKeyActive(("P", 0, "original")))
        run_events(0.15)
        self.assertEqual(calls, [])
        self.assertFalse(os.path.exists(self.out1))

        self.task.Resume()
        self.assertFalse(self.task.IsPaused())
        self.assertEqual(self.task._pauseEpoch, 2)
        self.task.Resume()  # 未暂停时再次 Resume 是 no-op
        self.assertFalse(self.task.IsPaused())
        self.assertEqual(self.task._pauseEpoch, 2)

        tid2 = self.task.AddEpubTask(self.out1, [self.p1], self._meta(bookId="P", epsId=0),
                                     bookId="P", epsId=0, backParam="resumed", callBack=cb)
        self.assertGreater(tid2, 0)
        self.assertTrue(wait_until(lambda: len(calls) >= 1), "Resume 后的任务未完成")
        self.assertEqual([(bp, st) for bp, st, _ in calls], [("resumed", Status.Ok)])
        self.assertTrue(os.path.isfile(self.out1))
        self.assertFalse(self.task.IsPaused())
        self.assertFalse(self.task.IsBusy())

    # ------------------------------------------------------------------
    # 中途暂停：已有 .part-* 被清理、旧 EPUB 保留、下一页不处理、不回调；恢复后覆盖重导成功
    # ------------------------------------------------------------------
    def test_pause_mid_build_keeps_old_epub_cleans_temp_and_stops_before_next_page(self):
        os.makedirs(self.outDir, exist_ok=True)
        with open(self.out1, "wb") as fh:
            fh.write(b"OLD-EPUB-KEEP")
        origProcess = epub_export._ProcessChapterImage
        processed = []
        secondEntered = threading.Event()
        release = threading.Event()
        calls = []

        def slowProcess(path):
            name = os.path.basename(path)
            processed.append(name)
            if name == "0002.jpg":
                secondEntered.set()
                release.wait(5)
            return origProcess(path)

        def cb(st, backParam, msg):
            calls.append((backParam, st, msg))

        try:
            with mock.patch.object(epub_export, "_ProcessChapterImage", slowProcess):
                tid = self.task.AddEpubTask(self.out1, [self.p1, self.p2, self.p3],
                                            self._meta(bookId="M", epsId=1), bookId="M", epsId=1,
                                            overwrite=True, backParam="old", callBack=cb)
                self.assertGreater(tid, 0)
                self.assertTrue(secondEntered.wait(5), "第 2 页未进入处理")
                # 第 1 页已写入 .part-*.epub，此时第 2 页正在处理中被暂停
                self.assertTrue(wait_until(lambda: len(part_files(self.outDir)) == 1, timeout=2),
                                "第 1 页写入后应存在 .part-* 临时文件")
                self.assertEqual(self.task.PauseAll(), 1)
                self.assertTrue(self.task.IsPaused())
                self.assertFalse(self.task.IsBusy())
                release.set()
                self.assertTrue(wait_until(lambda: processed == ["0001.jpg", "0002.jpg"] and
                                                    not part_files(self.outDir), timeout=5),
                                "取消后未清理 .part-*: processed={} tmp={}".format(
                                    processed, part_files(self.outDir)))
                run_events(0.25)
        finally:
            release.set()

        self.assertEqual(processed, ["0001.jpg", "0002.jpg"], "暂停后不得处理下一页(0003)")
        self.assertEqual(calls, [], "暂停取消不得回调旧任务")
        with open(self.out1, "rb") as fh:
            self.assertEqual(fh.read(), b"OLD-EPUB-KEEP", "旧 EPUB 必须保留")
        self.assertEqual(part_files(self.outDir), [], ".part-* 临时文件必须清理")
        self.assertEqual(sorted(os.listdir(self.outDir)), [os.path.basename(self.out1)])
        self.assertFalse(self.task.IsBusy())

        # Resume 后同 key overwrite=True 重新导出完整 3 页（覆盖旧文件）
        self.task.Resume()
        tid2 = self.task.AddEpubTask(self.out1, [self.p1, self.p2, self.p3],
                                     self._meta(bookId="M", epsId=1), bookId="M", epsId=1,
                                     overwrite=True, backParam="new", callBack=cb)
        self.assertGreater(tid2, 0)
        self.assertTrue(wait_until(lambda: len(calls) >= 1), "恢复后的重新导出未回调")
        self.assertEqual([(bp, st) for bp, st, _ in calls], [("new", Status.Ok)])
        with zipfile.ZipFile(self.out1, "r") as zf:
            self.assertEqual(zf.testzip(), None)
            self.assertEqual(len([n for n in zf.namelist() if n.startswith("OEBPS/images/")]), 3)
        self.assertEqual(part_files(self.outDir), [])
        self.assertFalse(self.task.IsBusy())

    # ------------------------------------------------------------------
    # epoch 隔离：Pause 后立刻 Resume，旧任务仍被取消；新任务同 key 正常完成
    # ------------------------------------------------------------------
    def test_resume_does_not_revive_cancelled_task_epoch_isolated(self):
        origProcess = epub_export._ProcessChapterImage
        processed = []
        entered = threading.Event()
        release = threading.Event()
        calls = []

        def slowProcess(path):
            processed.append(os.path.basename(path))
            entered.set()
            release.wait(5)
            return origProcess(path)

        def cb(st, backParam, msg):
            calls.append((backParam, st, msg))

        try:
            with mock.patch.object(epub_export, "_ProcessChapterImage", slowProcess):
                tOld = self.task.AddEpubTask(self.out1, [self.p1, self.p2], self._meta(bookId="E", epsId=1),
                                             bookId="E", epsId=1, backParam="old", callBack=cb)
                self.assertGreater(tOld, 0)
                self.assertTrue(entered.wait(5), "旧任务第 1 页未开始处理")
                self.assertEqual(self.task.PauseAll(), 1)
                # 旧任务还阻塞在第 1 页处理中时立刻 Resume：epoch 保持 1，旧任务仍属 epoch 0
                self.task.Resume()
                self.assertFalse(self.task.IsPaused())
                self.assertEqual(self.task._pauseEpoch, 1)
                tNew = self.task.AddEpubTask(self.out1, [self.p1, self.p2], self._meta(bookId="E", epsId=1),
                                             bookId="E", epsId=1, backParam="new", callBack=cb)
                self.assertGreater(tNew, 0, "Resume 后同 key 应可入队")
                self.assertTrue(self.task.IsKeyActive(("E", 1, "original")))
                release.set()
                self.assertTrue(wait_until(lambda: len(calls) >= 1), "新任务未回调")
                run_events(0.3)
        finally:
            release.set()

        self.assertEqual([(bp, st) for bp, st, _ in calls], [("new", Status.Ok)],
                         "旧任务必须被 epoch 取消且不回调，只有新任务回调")
        # 旧任务已处理第 1 页后取消（1 次）；新任务完整处理 2 页（2 次）
        self.assertEqual(processed, ["0001.jpg", "0001.jpg", "0002.jpg"])
        self.assertTrue(os.path.isfile(self.out1))
        with zipfile.ZipFile(self.out1, "r") as zf:
            self.assertEqual(zf.testzip(), None)
        self.assertFalse(self.task.IsBusy())
        self.assertFalse(self.task.IsKeyActive(("E", 1, "original")))
        self.assertEqual(part_files(self.outDir), [])

    # ------------------------------------------------------------------
    # 迟到回调：任务已写完/已 emit，但主线程尚未投递 epubBack 时 PauseAll，旧回调也不得触发
    # ------------------------------------------------------------------
    def test_pause_after_finish_before_event_delivery_suppresses_old_callback(self):
        calls = []

        def cb(st, backParam, msg):
            calls.append((backParam, st, msg))

        tid = self.task.AddEpubTask(self.out1, [self.p1], self._meta(bookId="D", epsId=1),
                                    bookId="D", epsId=1, backParam="old", callBack=cb)
        self.assertGreater(tid, 0)
        # 只 sleep、不 processEvents：让 worker 完成写盘/emit，但主线程还没投递 epubBack；
        # 任务记录仍在 tasks 中（HandlerTask 尚未 _TakeTask）。
        deadline = time.time() + 5
        while time.time() < deadline and not os.path.isfile(self.out1):
            time.sleep(0.005)
        self.assertTrue(os.path.isfile(self.out1), "worker 未完成导出")
        self.assertEqual(len(self.task.tasks), 1, "epubBack 投递前任务记录应仍在")
        self.assertEqual(self.task.PauseAll(), 1)
        self.assertTrue(self.task.IsPaused())
        self.assertFalse(self.task.IsBusy())
        self.assertEqual(self.task.tasks, {})
        run_events(0.3)
        self.assertEqual(calls, [], "PauseAll 后旧任务的迟到回调不得触发")
        self.assertFalse(self.task.IsKeyActive(("D", 1, "original")))

        # 恢复后同 key 可再次正常导出
        self.task.Resume()
        tid2 = self.task.AddEpubTask(self.out1, [self.p1], self._meta(bookId="D", epsId=1),
                                     bookId="D", epsId=1, backParam="new", callBack=cb)
        self.assertGreater(tid2, 0)
        self.assertTrue(wait_until(lambda: len(calls) >= 1), "恢复后同 key 未完成")
        self.assertEqual([(bp, st) for bp, st, _ in calls], [("new", Status.Ok)])
        self.assertFalse(self.task.IsBusy())

    # ------------------------------------------------------------------
    # 旧语义回归：Stop 仍取消并退出线程；Cancel(cleanFlag) 仍释放排队任务与去重 key
    # ------------------------------------------------------------------
    def test_stop_still_cancels_and_exits_worker(self):
        origProcess = epub_export._ProcessChapterImage
        processed = []
        entered = threading.Event()
        release = threading.Event()
        calls = []

        def slowProcess(path):
            processed.append(os.path.basename(path))
            entered.set()
            release.wait(5)
            return origProcess(path)

        def cb(st, backParam, msg):
            calls.append((backParam, st, msg))

        try:
            with mock.patch.object(epub_export, "_ProcessChapterImage", slowProcess):
                self.task.AddEpubTask(self.out1, [self.p1, self.p2], self._meta(bookId="SA", epsId=1),
                                      bookId="SA", epsId=1, backParam="A", callBack=cb)
                self.task.AddEpubTask(self.out2, [self.p3], self._meta(bookId="SB", epsId=1),
                                      bookId="SB", epsId=1, backParam="B", callBack=cb)
                self.assertTrue(entered.wait(5), "第 1 页未开始处理")
                self.task.Stop()
                release.set()
                self.assertTrue(wait_until(lambda: len(calls) >= 2, timeout=8),
                                "Stop 取消回调未全部到达: {}".format(calls))
                self.task.thread.join(3)
        finally:
            release.set()

        self.assertFalse(self.task.thread.is_alive(), "Stop 后 worker 线程应退出")
        byParam = {bp: (st, msg) for bp, st, msg in calls}
        self.assertEqual(set(byParam), {"A", "B"})
        for bp in ("A", "B"):
            self.assertEqual(byParam[bp][0], Status.Error)
            self.assertIn("取消", byParam[bp][1])
        self.assertEqual(processed, ["0001.jpg"])
        self.assertFalse(os.path.exists(self.out1))
        self.assertFalse(os.path.exists(self.out2))
        self.assertFalse(self.task.IsBusy())

    def test_cancel_clean_flag_still_cancels_queued_task(self):
        origProcess = epub_export._ProcessChapterImage
        entered = threading.Event()
        release = threading.Event()
        calls = []

        def slowProcess(path):
            entered.set()
            release.wait(5)
            return origProcess(path)

        def cb(st, backParam, msg):
            calls.append((backParam, st, msg))

        try:
            with mock.patch.object(epub_export, "_ProcessChapterImage", slowProcess):
                self.task.AddEpubTask(self.out1, [self.p1], self._meta(bookId="CA", epsId=1),
                                      bookId="CA", epsId=1, backParam="A", callBack=cb)
                self.assertTrue(entered.wait(5), "第 1 页未开始处理")
                tB = self.task.AddEpubTask(self.out2, [self.p2], self._meta(bookId="CB", epsId=1),
                                           bookId="CB", epsId=1, backParam="B",
                                           cleanFlag="FLAG", callBack=cb)
                self.assertGreater(tB, 0)
                self.assertTrue(self.task.IsKeyActive(("CB", 1, "original")))
                removed = self.task.Cancel("FLAG")
                self.assertEqual(removed, [tB])
                self.assertFalse(self.task.IsKeyActive(("CB", 1, "original")))
                self.assertTrue(self.task.IsKeyActive(("CA", 1, "original")))
                release.set()
                self.assertTrue(wait_until(lambda: len(calls) >= 1), "A 未回调")
        finally:
            release.set()

        self.assertEqual([(bp, st) for bp, st, _ in calls], [("A", Status.Ok)])
        self.assertTrue(os.path.isfile(self.out1))
        self.assertFalse(os.path.exists(self.out2), "已按 cleanFlag 取消的排队任务不应执行")
        self.assertFalse(self.task.IsBusy())
        self.assertFalse(self.task.IsPaused())


if __name__ == "__main__":
    unittest.main(verbosity=2)
