# -*- coding: utf-8 -*-
"""R3：EPUB 后台导出任务（单 worker 串行队列）。

照 TaskUpload 的 TaskBase + threading.Thread + Queue 模式：
- GUI 线程只调用 AddEpubTask 入队（传入不可变快照：图片绝对路径、输出路径、EpubExportMeta），
  并在入队时登记去重 key `(bookId, epsId, variant)`；
- 后台 worker 只读任务快照与磁盘文件，不碰 DownloadItem / BookMgr / Setting / QtOwner；
- 完成后通过 QtTaskQObject.epubBack(taskId, st, msg) 回到主线程，由 HandlerTask 调 callBack：
  `callBack(st, msg)`（backParam=None）或 `callBack(st, backParam, msg)`；
- PauseAll()：可恢复暂停——epoch 递增使正在 Build 的章节在下一页前取消（清理 .part-*）；
  清空 tasks/flagToIds/_activeKeys 且不回调旧任务，worker 线程保持存活，Resume() 后可继续入队；
- Stop() 置取消标志并投递哨兵：正在处理的章节在每页前检查取消，排队任务直接取消。
"""
import os
import threading
from queue import Queue

from task.qt_task import TaskBase, QtTaskBase
from tools.epub_export import (
    EpubExportCancelled,
    EpubExportError,
    EpubExportMeta,
    VARIANT_ORIGINAL,
    VARIANT_WAIFU2X,
)
from tools.log import Log
from tools.status import Status


class QtEpubTask:
    """一次 EPUB 导出任务（含 GUI 线程构建的不可变快照引用）。"""

    def __init__(self, taskId=0):
        self.taskId = taskId
        self.bookId = ""
        self.epsId = 0
        self.variant = VARIANT_ORIGINAL
        self.key = None
        self.auto = False
        self.overwrite = True
        self.outPath = ""
        self.imagePaths = ()
        self.missingPages = ()
        self.meta = None
        self.callBack = None
        self.backParam = None
        self.cleanFlag = ""
        self._pauseEpoch = 0


class TaskEpub(TaskBase, QtTaskBase):
    """EPUB 导出单后台 worker（串行）。"""

    def __init__(self):
        TaskBase.__init__(self)
        QtTaskBase.__init__(self)
        self._inQueue = Queue()
        self._activeLock = threading.RLock()
        self._activeKeys = set()
        self._stopEvent = threading.Event()
        self._paused = False
        self._pauseEpoch = 0
        self.thread.start()
        self.taskObj.epubBack.connect(self.HandlerTask)

    # ------------------------------------------------------------------
    # GUI 线程接口
    # ------------------------------------------------------------------

    def AddEpubTask(self, outPath, imagePaths, metadata=None, *, bookId="", epsId=0,
                    variant=VARIANT_ORIGINAL, missingPages=(), auto=False, overwrite=True,
                    dedupeKey=None, callBack=None, backParam=None, cleanFlag=""):
        """入队一次导出（GUI 线程）；返回 taskId，0 表示重复/自动跳过。

        Args:
            outPath: 目标 .epub 绝对/相对路径；
            imagePaths: 图片路径序列（会被复制为 tuple 快照）；
            metadata: EpubExportMeta（推荐）或等值 dict；
            bookId/epsId/variant: 去重与标识；
            missingPages: 已知缺失页（1-based）；
            auto: True=自动钩子触发（已有输出则跳过；不覆盖）；
            overwrite:  False=已存在则跳过（自动默认行为）；manual 传 True 强制覆盖；
            dedupeKey: 默认 (bookId, epsId, variant)（bookId 非空时）；
            callBack: 主线程回调 callBack(st, msg) 或 callBack(st, backParam, msg)；
            backParam: 非 None 时回传给 callBack；
            cleanFlag: 兼容 QtTaskBase 任务清理标记。
        """
        try:
            if not outPath:
                return 0
            outPath = os.path.abspath(str(outPath))
        except Exception:
            return 0
        if self._paused:
            Log.Info("EPUB 导出已暂停，跳过入队: {}".format(outPath))
            return 0
        bookId = "" if bookId is None else str(bookId)
        variant = VARIANT_WAIFU2X if str(variant) == VARIANT_WAIFU2X else VARIANT_ORIGINAL
        if dedupeKey is None and bookId != "":
            dedupeKey = (bookId, epsId, variant)
        if isinstance(metadata, EpubExportMeta):
            meta = metadata
            if meta.bookId != bookId or str(meta.epsId) != str(epsId) or meta.variant != variant:
                meta = EpubExportMeta(title=meta.title, chapterTitle=meta.chapterTitle,
                                      author=meta.author, description=meta.description,
                                      tags=tuple(meta.tags), bookId=bookId, epsId=epsId, variant=variant)
        else:
            data = metadata or {}
            meta = EpubExportMeta(
                title=data.get("title", ""), chapterTitle=data.get("chapterTitle", ""),
                author=data.get("author", ""), description=data.get("description", ""),
                tags=tuple(data.get("tags") or ()), bookId=bookId, epsId=epsId, variant=variant,
            )
        if not overwrite and os.path.isfile(outPath):
            Log.Info("EPUB 已存在，跳过导出: {}".format(outPath))
            return 0
        try:
            imageTuple = tuple(os.path.abspath(str(p)) for p in (imagePaths or ()) if p)
            missingTuple = tuple(int(x) for x in (missingPages or ()))
        except Exception as es:
            Log.Error(es)
            return 0
        with self._activeLock:
            # 与 PauseAll 共用 _activeLock：保证暂停判定与 epoch 记录/登记原子，不会在暂停后漏进任务
            if self._paused:
                Log.Info("EPUB 导出已暂停，跳过入队: {}".format(outPath))
                return 0
            if dedupeKey is not None and dedupeKey in self._activeKeys:
                Log.Info("EPUB 导出任务已在进行，忽略重复入队: {}".format(dedupeKey))
                return 0
            task = QtEpubTask(0)
            task.bookId = bookId
            task.epsId = epsId
            task.variant = variant
            task.key = dedupeKey
            task.auto = bool(auto)
            task.overwrite = bool(overwrite)
            task.outPath = outPath
            task.imagePaths = imageTuple
            task.missingPages = missingTuple
            task.meta = meta
            task.callBack = callBack
            task.backParam = backParam
            task.cleanFlag = cleanFlag
            task._pauseEpoch = self._pauseEpoch
            taskId = self._RegisterTask(task, cleanFlag or None)
            if dedupeKey is not None:
                self._activeKeys.add(dedupeKey)
        self._inQueue.put(taskId)
        return taskId

    def IsKeyActive(self, key) -> bool:
        with self._activeLock:
            return key in self._activeKeys

    def IsBusy(self) -> bool:
        with self._activeLock:
            return bool(self._activeKeys)

    def PauseAll(self) -> int:
        """可恢复暂停：取消所有当前 EPUB 导出任务（GUI 线程调用）。

        - self._paused=True 并递增 _pauseEpoch：正在 Build 的旧任务在下一页处理前的
          cancel_check 返回 True（抛 EpubExportCancelled，.part-* 清理、旧 EPUB 保留）；
        - 清空 tasks、flagToIds、_activeKeys；旧任务记录已不存在，worker 收尾时
          _GetTask 返回 None 直接退出，不 emit epubBack、不回调旧任务；
        - 不置 _stopEvent、不投递 "" 哨兵：worker 线程保持存活，Resume() 后可继续入队。

        Returns:
            本次取消的任务数（len(tasks)，含正在执行与排队的任务）。
        """
        with self._activeLock:
            self._paused = True
            self._pauseEpoch += 1
            with self._taskLock:
                count = len(self.tasks)
                self.tasks.clear()
                self.flagToIds.clear()
            self._activeKeys.clear()
        return count

    def Resume(self) -> None:
        """恢复导出（不清 epoch，不复活已取消任务）；未暂停时调用也安全。"""
        with self._activeLock:
            self._paused = False

    def IsPaused(self) -> bool:
        with self._activeLock:
            return self._paused

    def Stop(self):
        """应用关闭：置取消标志并投递哨兵；正在导出的章节在下一页前停止。"""
        self._stopEvent.set()
        self._inQueue.put("")

    def Cancel(self, cleanFlag):
        """按 cleanFlag 取消尚未执行的任务并释放其去重 key。"""
        if not cleanFlag:
            return
        with self._taskLock:
            taskIds = list(self.flagToIds.get(cleanFlag, ()))
            keys = []
            for tid in taskIds:
                info = self.tasks.get(tid)
                if info is not None and info.key is not None:
                    keys.append(info.key)
        removed = self._RemoveTasksByFlag(cleanFlag)
        with self._activeLock:
            for key in keys:
                self._activeKeys.discard(key)
        return removed

    # ------------------------------------------------------------------
    # 后台 worker
    # ------------------------------------------------------------------

    def Run(self):
        while True:
            taskId = self._inQueue.get(True)
            try:
                self._inQueue.task_done()
            except Exception:
                pass
            if taskId == "":
                break
            if self._stopEvent.is_set():
                self._FinishTask(taskId, Status.Error, "EPUB 导出已取消")
                continue
            try:
                self._RunTask(taskId)
            except Exception as es:
                Log.Error(es)
                self._FinishTask(taskId, Status.Error, "导出 EPUB 失败：{}".format(es))

    def _RunTask(self, taskId):
        task = self._GetTask(taskId)
        if not task or not isinstance(task, QtEpubTask):
            return
        result = None
        try:
            def cancelCheck():
                # Stop()：_stopEvent 置位；PauseAll()：epoch 递增，旧任务在下一页检查点退出。
                return (self._stopEvent.is_set() or
                        getattr(task, "_pauseEpoch", -1) != self._pauseEpoch)
            result = task.meta.Build(task.imagePaths, task.outPath,
                                     missingPages=task.missingPages,
                                     cancel_check=cancelCheck)
        except EpubExportCancelled as es:
            Log.Info("EPUB 导出已取消: {}".format(task.outPath))
            for warning in getattr(es, "warnings", ()):
                Log.Warn("EPUB 导出：{}".format(warning))
            self._FinishTask(taskId, Status.Error, "EPUB 导出已取消")
            return
        except EpubExportError as es:
            for warning in getattr(es, "warnings", ()):
                Log.Warn("EPUB 导出：{}".format(warning))
            msg = str(es) or "导出 EPUB 失败"
            Log.Warn("EPUB 导出失败: {} | {}".format(task.outPath, msg))
            self._FinishTask(taskId, Status.Error, msg)
            return
        except Exception as es:
            Log.Error(es)
            self._FinishTask(taskId, Status.Error, "导出 EPUB 失败：{}".format(es))
            return
        for warning in result.warnings:
            Log.Warn("EPUB 导出：{}".format(warning))
        Log.Info("EPUB 导出完成: {} pages={} converted={} skipped={} size={}".format(
            result.path, result.pages, result.converted, result.skipped, result.size))
        self._FinishTask(taskId, Status.Ok, result.path)

    def _ReleaseKey(self, info):
        if info is not None and info.key is not None:
            with self._activeLock:
                self._activeKeys.discard(info.key)

    def _FinishTask(self, taskId, st, msg):
        """worker 收尾：先释放去重 key（允许回调里立刻重排队），再发信号回主线程。"""
        info = self._GetTask(taskId)
        if info is None:
            return
        self._ReleaseKey(info)
        try:
            self.taskObj.epubBack.emit(int(taskId), int(st), str(msg or ""))
        except Exception as es:
            Log.Error(es)

    def HandlerTask(self, taskId, st, msg):
        """主线程槽：取出任务并调用业务回调（异常只记日志，不影响 worker）。"""
        try:
            info = self._TakeTask(taskId)
            if not info:
                return
            assert isinstance(info, QtEpubTask)
            self._ReleaseKey(info)
            if info.callBack:
                if info.backParam is None:
                    info.callBack(st, msg)
                else:
                    info.callBack(st, info.backParam, msg)
        except Exception as es:
            Log.Error(es)
