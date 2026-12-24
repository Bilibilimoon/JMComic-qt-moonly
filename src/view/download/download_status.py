import os
import time

from config import config
from config.setting import Setting
from qt_owner import QtOwner
from task.qt_task import QtTaskBase
from tools.epub_export import (
    BuildEpubPath,
    EpubExportMeta,
    HasCompleteChapterImages,
    ScanChapterImages,
    VARIANT_ORIGINAL,
    VARIANT_WAIFU2X,
)
from tools.log import Log
from tools.status import Status
from tools.str import Str
from tools.tool import ToolUtil
from view.download.download_db import DownloadDb
from view.download.download_item import DownloadItem


class DownloadStatus(QtTaskBase):
    def __init__(self):
        QtTaskBase.__init__(self)
        self.db = DownloadDb()
        self.downloadingList = []  # 正在下载列表
        self.downloadList = []  # 下载队列
        self.downloadDict : dict[int, DownloadItem] = {}  # bookId ：downloadInfo
        self.convertList = []
        self.convertingList = []
        # R11：EPUB 导出运行态（仅内存）。_epubJobs: taskId -> 导出 job（与回调 backParam 同一 dict）
        self._epubJobs = {}
        self._epubPaused = False

    def SetNewStatus(self, task: DownloadItem, status, statusMsg=""):
        if status == task.status:
            return
        task.status = status
        task.statusMsg = statusMsg
        task.dirty = True
        assert isinstance(task, DownloadItem)
        if status == task.Waiting:
            self._SetTaskWait(task)
        elif status == task.Pause:
            self._SetTaskPause(task)
        elif status == task.Error:
            self._SetDownloadTaskNone(task)
            Log.Warn("Download error, bookId:{}, epsId:{}, index:{}, stMsg:{}".format(task.bookId, task.curDownloadEpsId, task.curDownloadPic, task.statusMsg))
        elif status == task.Downloading:
            self._SetTaskDownloading(task)
        elif status == task.Success:
            self._SetDownloadTaskNone(task)
        else:
            assert False
        self.UpdateTableItem(task)

    def SetNewCovertStatus(self, task, status, msg=""):
        assert isinstance(task, DownloadItem)
        if task.convertStatus == status:
            return
        task.convertStatus = status
        task.convertMsg = msg
        if status == task.Waiting:
            self._SetTaskConvertWait(task)
        elif status == task.Pause:
            self._SetTaskConvertPause(task)
        elif status == task.Error:
            self._SetTaskConvertNone(task)
            Log.Warn("Convert error, bookId:{}, epsId:{}, index:{}, stMsg:{}".format(task.bookId, task.curConvertEpsId, task.curConvertCnt, task.convertMsg))
        elif status == task.Converting:
            self._SetTaskConverting(task)
        elif status == task.ConvertSuccess:
            self._SetTaskConvertNone(task)
        else:
            assert False
        self.UpdateTableItem(task)

    def _SetTaskWait(self, task):
        if task in self.downloadingList:
            self.downloadingList.remove(task)
        if task not in self.downloadList:
            self.downloadList.append(task)
        return

    def _SetTaskConvertWait(self, task):
        task.convertStatus = task.Waiting
        if task in self.convertingList:
            self.convertingList.remove(task)
        if task not in self.convertList:
            self.convertList.append(task)
        return

    def _SetTaskDownloading(self, task):
        if task not in self.downloadingList:
            self.downloadingList.append(task)
        if task in self.downloadList:
            self.downloadList.remove(task)
        return

    def _SetTaskConverting(self, task):
        if task not in self.convertingList:
            self.convertingList.append(task)
        if task in self.convertList:
            self.convertList.remove(task)
        return

    def _SetTaskPause(self, task2):
        from task.task_download import TaskDownload
        TaskDownload().Cancel(task2.cleanFlag)
        self._SetDownloadTaskNone(task2)
        return

    def _SetTaskConvertPause(self, task2):
        task2.convertStatus = task2.Pause
        from task.task_waifu2x import TaskWaifu2x
        TaskWaifu2x().Cancel(task2.cleanFlag)
        self._SetTaskConvertNone(task2)
        return

    def _SetDownloadTaskNone(self, task):
        if task in self.downloadingList:
            self.downloadingList.remove(task)
        if task in self.downloadList:
            self.downloadList.remove(task)
        return

    def _SetTaskConvertNone(self, task):
        if task in self.convertingList:
            self.convertingList.remove(task)
        if task in self.convertList:
            self.convertList.remove(task)
        return

    def UpdateTableItem(self, task):
        return

    def UpdateTaskDB(self, task):
        assert isinstance(task, DownloadItem)
        if task.dirty:
            task.dirty = False
            self.db.AddDownloadDB(task)
        for info in task.epsInfo.values():
            if info.dirty:
                info.dirty = False
                self.db.AddDownloadEpsDB(info)

    def TimeOutHandler(self):
        downloadNum = max(1, Setting.MultiNum.value)
        addNum = downloadNum - len(self.downloadingList)
        if addNum > 0:
            for task in list(self.downloadList):
                assert isinstance(task, DownloadItem)
                if task.status != task.Waiting:
                    self.downloadList.remove(task)
                    continue
                self.StartItemDownload(task)
                if task.status == task.Downloading:
                    addNum -= 1
                if addNum <= 0:
                    break

        convertNum = config.ConvertThreadNum
        addNum = convertNum - len(self.convertingList)
        if addNum > 0:
            for task in list(self.convertList):
                assert isinstance(task, DownloadItem)
                if task.convertStatus != task.Waiting:
                    self.convertList.remove(task)
                    continue

                self.StartItemConvert(task)
                if task.convertStatus == task.Converting:
                    addNum -= 1
                if addNum <= 0:
                    break

        for task in self.downloadingList:
            assert isinstance(task, DownloadItem)
            task.speedStr = ToolUtil.GetDownloadSize(task.speed) + "/s"
            task.speed = 0
            self.UpdateTableItem(task)
        return

    def StartItemDownload(self, task):
        assert isinstance(task, DownloadItem)
        newStatus = task.DownloadInit()
        self.SetNewStatus(task, newStatus)
        if newStatus != task.Downloading:
            return
        epsIndex, index, savePath, isInit = task.GetDownloadPath()
        task.lastSize = 0
        self.AddDownloadBook(task.bookId, epsIndex, index, self.DownloadStCallBack, self.DownloadCallBack, self.DownloadCompleteCallBack, task.bookId, savePath=savePath, cleanFlag=task.cleanFlag, isInit=isInit)
        self.UpdateTaskDB(task)
        return

    def DownloadStCallBack(self, data, taskId):
        task = self.downloadDict.get(taskId)
        if not task:
            return
        assert isinstance(task, DownloadItem)
        if task.status != task.Downloading:
            return
        st = data.get("st")
        task.statusMsg = st

        # 获取信息成功， 正式开始下载
        if st == Str.Success:
            maxPic = data.get("maxPic")
            title = data.get("title")
            bookName = data.get("bookName")
            author = data.get("author")
            task.DownloadInitCallBack(bookName, author, title, maxPic)
            self.StartItemDownload(task)
        elif st == Str.SpaceEps:
            # 空白章节
            newStatus = task.SkipCurEps()
            self.SetNewStatus(task, newStatus)
            if newStatus == task.Downloading:
                self.StartItemDownload(task)
        elif st == Str.Cache:
            # 进行下一个图片
            # 命中缓存的图片不经过 DownloadCompleteCallBack，故在 DownloadSucCallBack 前记下当前章节，
            # 状态更新后由 _OnEpsProgress 判断该章是否首达“下载完成”→ 自动导出原图版 EPUB。
            epsId = task.curDownloadEpsId
            newStatus = task.DownloadSucCallBack()
            self.SetNewStatus(task, newStatus)
            if newStatus == task.Downloading:
                epsIndex, index, savePath, isInit = task.GetDownloadPath()
                task.lastSize = 0
                self.AddDownloadBook(task.bookId, epsIndex, index, self.DownloadStCallBack, self.DownloadCallBack, self.DownloadCompleteCallBack, task.bookId, savePath=savePath, cleanFlag=task.cleanFlag, isInit=isInit)
            self._OnEpsProgress(task, epsId)
            return
        elif st in [Str.Reading, Str.ReadingEps, Str.ReadingPicture, Str.Downloading]:
            task.statusMsg = st
            self.UpdateTableItem(task)
        else:
            self.SetNewStatus(task, task.Error)
        return

    def DownloadCallBack(self, downloadSize, _, taskId):
        task = self.downloadDict.get(taskId)
        if not task:
            return
        if task.status != task.Downloading:
            return
        addSize = max(0, downloadSize - task.lastSize)
        # task.downloadLen = addSize
        task.speed += addSize
        task.lastSize = downloadSize
        return

    def DownloadCompleteCallBack(self, data, msg, taskId):
        task = self.downloadDict.get(taskId)
        if not task:
            return
        if task.status != task.Downloading:
            return
        if msg == Status.Ok:
            # 在 DownloadSucCallBack 前记下本页所属章节（回调内可能把 curDownloadEpsId 推进到下一章）
            finishedEpsId = task.curDownloadEpsId
            newStatus = task.DownloadSucCallBack()
            self.SetNewStatus(task, newStatus)
            if newStatus == task.Downloading:
                nextEpsId, index, savePath, isInit = task.GetDownloadPath()
                task.lastSize = 0
                self.AddDownloadBook(task.bookId, nextEpsId, index, self.DownloadStCallBack, self.DownloadCallBack, self.DownloadCompleteCallBack, task.bookId, savePath=savePath, cleanFlag=task.cleanFlag, isInit=isInit)
            self.UpdateTableItem(task)
            self.UpdateTaskDB(task)
            # 下载状态/DB 更新后，该章首达完成 → 自动导出原图版 EPUB（失败不影响下载状态）
            self._OnEpsProgress(task, finishedEpsId)
        elif msg == Str.SpacePic:
            newStatus = task.DownloadFailCallBack()
            self.SetNewStatus(task, newStatus)
            if newStatus == task.Downloading:
                epsIndex, index, savePath, isInit = task.GetDownloadPath()
                task.lastSize = 0
                self.AddDownloadBook(task.bookId, epsIndex, index, self.DownloadStCallBack, self.DownloadCallBack,
                                     self.DownloadCompleteCallBack, task.bookId, savePath=savePath,
                                     cleanFlag=task.cleanFlag, isInit=isInit)
            self.UpdateTableItem(task)
            self.UpdateTaskDB(task)
        else:
            self.SetNewStatus(task, task.Error)
        return

    def StartItemConvert(self, task):
        assert isinstance(task, DownloadItem)
        newStatus = task.ConvertInit()
        self.SetNewCovertStatus(task, newStatus)
        if newStatus != task.Converting:
            return
        loadPath, savePath = task.GetConvertPath()
        otherParams = {"bookId": task.bookId, "type": "download"}
        self.AddConvertTaskByPath(loadPath, savePath, self.AddItemConvertBack, task.bookId, cleanFlag=task.cleanFlag, otherParams=otherParams)
        self.UpdateTaskDB(task)
        return

    def AddItemConvertBack(self, data, st, backParam, tick):
        task = self.downloadDict.get(backParam)
        if not task:
            return
        if task.convertStatus != task.Converting:
            return

        assert isinstance(task, DownloadItem)
        if st == Status.Ok:
            # 在 ConvertSucCallBack 前记下当前转换章节（回调内可能把 curConvertEpsId 推进到下一章）；
            # 不能用 newState == ConvertSuccess 判章完成（那是整本所有章都转换完才返回）。
            epsId = task.curConvertEpsId
            newState = task.ConvertSucCallBack(tick)
            self.SetNewCovertStatus(task, newState)
            if newState == task.Converting:
                loadPath, savePath = task.GetConvertPath()

                otherParams = {"bookId": task.bookId, "type": "download"}
                self.AddConvertTaskByPath(loadPath, savePath, self.AddItemConvertBack, task.bookId, cleanFlag=task.cleanFlag, otherParams=otherParams)
            self.UpdateTableItem(task)
            self.UpdateTaskDB(task)
            # 超分状态/DB 更新后，该章首达转换完成且 waifu2x 图齐全 → 自动导出超分版 EPUB
            self._OnEpsProgress(task, epsId)
        else:
            self.SetNewCovertStatus(task, task.Error, st)

    # ------------------------------------------------------------------
    # R11：EPUB 进度统计 / 暂停恢复（状态层）
    # ------------------------------------------------------------------

    def GetEpubEligibleItems(self, task):
        """R11：返回该书可导出的 [(epsId, variant), ...]（顺序同 ClickExportEpub）。

        - 原图版：info.isDownloadComplete()；
        - 超分版：info.isConvertComplete() 且 waifu2x 该章 0001..picCnt 齐全；
        - 按 epsId 的 int 值升序，每章先原图后超分；空章 / 未完成章不返回；
        - 纯判定，不触发下载/超分，不抛异常（异常时返回已收集部分或空列表）。
        """
        items = []
        try:
            if not task:
                return items
            epsInfo = getattr(task, "epsInfo", None) or {}
            try:
                epsIds = sorted(getattr(task, "epsIds", None) or [], key=int)
            except Exception:
                epsIds = list(getattr(task, "epsIds", None) or [])
            for epsId in epsIds:
                try:
                    info = epsInfo.get(epsId)
                    if not info or not info.epsTitle:
                        continue
                    try:
                        picCnt = int(info.picCnt or 0)
                    except Exception:
                        picCnt = 0
                    if picCnt <= 0:
                        continue
                    if info.isDownloadComplete():
                        items.append((epsId, VARIANT_ORIGINAL))
                    if info.isConvertComplete() and self._HasWaifu2xImages(task, info, picCnt):
                        items.append((epsId, VARIANT_WAIFU2X))
                except Exception as es:
                    Log.Error(es)
                    continue
        except Exception as es:
            Log.Error(es)
        return items

    def GetEpubRetryItems(self, task):
        """R12：返回本次运行中导出失败、且当前仍可导出的 [(epsId, variant), ...]。

        - eligible 沿用 GetEpubEligibleItems（顺序保持不变）；
        - 只保留本次运行记录在 task.epubFailedKeys 中的 key；
        - 无 failed（含旧对象无 epubFailedKeys 属性）/无 eligible → []；
        - 纯判定：不触发下载/超分/导出，不修改任何状态。
        """
        try:
            eligible = self.GetEpubEligibleItems(task)
            if not eligible:
                return []
            failedKeys = getattr(task, "epubFailedKeys", None)
            if not failedKeys:
                return []
            items = []
            for item in eligible:
                try:
                    if item in failedKeys:
                        items.append(item)
                except Exception:
                    continue
            return items
        except Exception as es:
            Log.Error(es)
            return []

    @staticmethod
    def _EmptyEpubStats():
        """R11：无 task / 异常时的空 EPUB 统计。"""
        return {
            "totalItems": 0, "doneItems": 0, "totalChapters": 0, "doneChapters": 0,
            "pending": 0, "failed": 0, "elapsed": None, "state": "none",
        }

    def GetEpubStats(self, task):
        """R11：汇总该书 EPUB 导出统计（磁盘事实 + 内存运行态），任何异常返回空统计。

        键：totalItems / doneItems / totalChapters / doneChapters / pending / failed /
            elapsed / state（none|idle|running|done|partial|partial_failed|failed）。
        口径见 build/_r11_design.md §2：done 只看 BuildEpubPath 成功且 os.path.isfile；
        totalChapters=至少 1 个 eligible 项的章数；doneChapters=至少 1 个 eligible 版本
        已存在文件的章数；failed 只统计当前 eligible key 中出现在 task.epubFailedKeys 的个数。
        """
        try:
            if not task:
                return self._EmptyEpubStats()
            items = self.GetEpubEligibleItems(task)
            epsInfo = getattr(task, "epsInfo", None) or {}
            savePath = getattr(task, "savePath", "") or ""
            title = getattr(task, "title", "") or ""
            bookId = getattr(task, "bookId", "")
            doneItems = 0
            totalChapters = set()
            doneChapters = set()
            for epsId, variant in items:
                totalChapters.add(epsId)
                info = epsInfo.get(epsId)
                if not info:
                    continue
                outPath = ""
                try:
                    outPath = BuildEpubPath(savePath, info.epsTitle, epsId, variant,
                                            bookTitle=title, bookId=bookId)
                except Exception as es:
                    Log.Error(es)
                    outPath = ""
                if outPath and os.path.isfile(outPath):
                    doneItems += 1
                    doneChapters.add(epsId)
            try:
                pending = int(getattr(task, "epubPending", 0) or 0)
            except Exception:
                pending = 0
            if pending < 0:
                pending = 0
            failedKeys = getattr(task, "epubFailedKeys", None) or ()
            failed = 0
            for key in items:
                try:
                    if key in failedKeys:
                        failed += 1
                except Exception:
                    pass
            elapsed = getattr(task, "epubElapsed", None)
            totalItems = len(items)
            if totalItems == 0:
                state = "none"
            elif pending > 0:
                state = "running"
            elif failed > 0:
                state = "partial_failed" if doneItems > 0 else "failed"
            elif doneItems >= totalItems:
                state = "done"
            elif doneItems > 0:
                state = "partial"
            else:
                state = "idle"
            return {
                "totalItems": totalItems, "doneItems": doneItems,
                "totalChapters": len(totalChapters), "doneChapters": len(doneChapters),
                "pending": pending, "failed": failed, "elapsed": elapsed, "state": state,
            }
        except Exception as es:
            Log.Error(es)
            return self._EmptyEpubStats()

    # ------------------------------------------------------------------
    # R3：EPUB 自动 / 手动导出（GUI 线程构建快照，worker 只读快照）
    # ------------------------------------------------------------------

    def _OnEpsProgress(self, task, epsId):
        """章节完成后的自动 EPUB 导出钩子（GUI 线程）。

        原图版/超分版对称判断：
        - info.isDownloadComplete() → 原图版（只读 task.savePath，不要求图片齐全，缺图跳过）；
        - info.isConvertComplete() 且 waifu2x 该章图齐全 → 超分版；
        - Setting.EpubAutoAfterDownload 为 0 直接返回；空章（picCnt<=0）或已从 epsIds 移除的
          空白章节（SkipCurEps）不导；不主动启动下载/超分。
        仅在下载/转换完成回调里调用（LoadDownload/RepairData 不挂钩）→ 旧书重启不会自动补导。
        返回本次入队的 taskId 列表（测试/诊断用）。
        """
        queued = []
        try:
            if getattr(self, "_epubPaused", False):
                # R11：暂停期间不自动排新任务（恢复由“全部导出 EPUB”/右键导出入口触发）。
                return queued
            if not bool(Setting.EpubAutoAfterDownload.value):
                return queued
            if not task:
                return queued
            info = task.epsInfo.get(epsId) if getattr(task, "epsInfo", None) else None
            if not info or not info.epsTitle:
                return queued
            if epsId not in (task.epsIds or ()):
                # SkipCurEps 已把空章从 epsIds 移除，不导
                return queued
            try:
                picCnt = int(info.picCnt or 0)
            except Exception:
                picCnt = 0
            if picCnt <= 0:
                return queued
            if info.isDownloadComplete():
                taskId = self._QueueEpubExport(task, epsId, VARIANT_ORIGINAL, auto=True)
                if taskId:
                    queued.append(taskId)
            if info.isConvertComplete() and self._HasWaifu2xImages(task, info, picCnt):
                taskId = self._QueueEpubExport(task, epsId, VARIANT_WAIFU2X, auto=True)
                if taskId:
                    queued.append(taskId)
        except Exception as es:
            Log.Error(es)
        return queued

    @staticmethod
    def _HasWaifu2xImages(task, info, picCnt):
        """超分版必须 waifu2x/<safe epsTitle>/0001..picCnt 齐全。"""
        try:
            convertPath = getattr(task, "convertPath", "") or ""
            if not convertPath and getattr(task, "savePath", ""):
                convertPath = os.path.join(os.path.dirname(task.savePath), "waifu2x")
            if not convertPath:
                return False
            return HasCompleteChapterImages(convertPath, info.epsTitle, picCnt)
        except Exception:
            return False

    @staticmethod
    def _BuildEpubMeta(task, epsId, variant=VARIANT_ORIGINAL):
        """GUI 线程构建不可变元数据快照：task 内存字段 + 本轮内存 BookMgr（不联网）。"""
        info = task.epsInfo.get(epsId)
        chapterTitle = info.epsTitle if info else ""
        title = task.title or ""
        author = task.author or ""
        description = ""
        tags = ()
        try:
            from tools.book import BookMgr
            book = BookMgr().GetBook(task.bookId)
            if book:
                if not title:
                    title = book.baseInfo.title or ""
                if not author:
                    author = book.baseInfo.author or ""
                description = book.pageInfo.des or ""
                tags = tuple(book.baseInfo.tagList or ())
        except Exception as es:
            Log.Error(es)
        return EpubExportMeta(
            title=title, chapterTitle=chapterTitle, author=author,
            description=description, tags=tags,
            bookId=str(task.bookId), epsId=epsId, variant=variant,
        )

    def _QueueEpubExport(self, task, epsId, variant=VARIANT_ORIGINAL, auto=True, overwrite=None,
                         backParam=None, callBack=None):
        """GUI 线程：扫描该章图片、计算输出路径、建快照并交给 TaskEpub；返回 taskId（0=跳过/去重）。

        R11：
        - 入口若处于暂停态先 ResumeEpubExports()（防直接调用卡在暂停态）；
        - 自动路径（backParam is None）构造 job 并作为 backParam 回传；
        - 手动路径 backParam is dict：原地补 bookId/epsId（不改 batch/variant）；
        - AddEpubTask 返回 taskId>0 后登记 _epubJobs、task.epubPending += 1 并刷新表格；
          返回 0 的路径（已存在/去重/图片不齐等）不增 pending、不登记 job。
        """
        try:
            if getattr(self, "_epubPaused", False):
                self.ResumeEpubExports()
            from task.task_epub import TaskEpub
            info = task.epsInfo.get(epsId) if task else None
            if not info or not info.epsTitle:
                return 0
            if auto and epsId not in (task.epsIds or ()):
                return 0
            try:
                picCnt = int(info.picCnt or 0)
            except Exception:
                picCnt = 0
            if picCnt <= 0:
                return 0
            savePath = getattr(task, "savePath", "") or ""
            if not savePath:
                Log.Warn("EPUB 导出跳过：缺少保存路径，bookId={}, epsId={}, variant={}".format(
                    getattr(task, "bookId", ""), epsId, variant))
                return 0
            if variant == VARIANT_WAIFU2X:
                root = getattr(task, "convertPath", "") or os.path.join(os.path.dirname(savePath), "waifu2x")
            else:
                root = savePath
            imagePaths, missingPages = ScanChapterImages(root, info.epsTitle, picCnt)
            if variant == VARIANT_WAIFU2X:
                # 超分版必须该章 waifu2x 图齐全，不完整不导
                if missingPages or len(imagePaths) != picCnt:
                    Log.Warn("超分版图片不完整，跳过导出：bookId={}, epsId={}, 缺{}张".format(
                        task.bookId, epsId, len(missingPages) + max(0, picCnt - len(imagePaths))))
                    return 0
            outPath = BuildEpubPath(savePath, info.epsTitle, epsId, variant,
                                    bookTitle=task.title, bookId=task.bookId)
            if not outPath:
                return 0
            if overwrite is None:
                overwrite = not auto
            if not overwrite and os.path.isfile(outPath):
                Log.Info("EPUB 已存在，跳过自动导出: {}".format(outPath))
                return 0
            meta = self._BuildEpubMeta(task, epsId, variant)
            dedupeKey = (str(task.bookId), epsId, variant)
            if callBack is None and auto:
                callBack = self._OnAutoEpubBack
            job = None
            if isinstance(backParam, dict):
                job = backParam
                # 手动路径：原地补 bookId/epsId，不改 batch/variant（batch 对象同一性保持）
                job["bookId"] = str(task.bookId)
                job["epsId"] = epsId
                job.setdefault("variant", variant)
            elif backParam is None:
                job = {"bookId": str(task.bookId), "epsId": epsId, "variant": variant, "auto": bool(auto)}
            taskId = TaskEpub().AddEpubTask(
                outPath, imagePaths, meta,
                bookId=str(task.bookId), epsId=epsId, variant=variant,
                missingPages=missingPages, auto=bool(auto), overwrite=bool(overwrite),
                dedupeKey=dedupeKey, callBack=callBack,
                backParam=job if job is not None else backParam,
            )
            if taskId:
                if job is not None:
                    job["taskId"] = taskId
                    job["startedAt"] = time.monotonic()
                    jobs = getattr(self, "_epubJobs", None)
                    if not isinstance(jobs, dict):
                        jobs = {}
                        self._epubJobs = jobs
                    jobs[taskId] = job
                    try:
                        task.epubPending = int(getattr(task, "epubPending", 0) or 0) + 1
                    except Exception:
                        task.epubPending = 1
                    try:
                        self.UpdateTableItem(task)
                    except Exception as es:
                        Log.Error(es)
            return taskId
        except Exception as es:
            Log.Error(es)
            return 0

    def _OnAutoEpubBack(self, st, job=None, msg=None):
        """自动导出完成回调（信号投递回主线程）：成功只记日志，失败弹提示。

        兼容旧 2 参调用 (st, msg)；R11 主路径为 (st, job, msg)。
        """
        try:
            if msg is None and not isinstance(job, dict):
                job, msg = None, job
            self._FinalizeEpubJob(job, st)
            if isinstance(job, dict) and job.get("paused"):
                return
            if st == Status.Ok:
                Log.Info("EPUB 自动导出完成: {}".format(msg))
            else:
                QtOwner().ShowErrOne("EPUB 自动导出失败：{}".format(msg))
        except Exception as es:
            Log.Error(es)

    def _OnManualEpubBack(self, st, job, msg):
        """手动批量导出完成回调（主线程）：失败逐条 ShowErrOne，全部完成后汇总 ShowMsg。"""
        try:
            self._FinalizeEpubJob(job, st)
            if isinstance(job, dict) and job.get("paused"):
                # R11：暂停后迟到的回调不更新 batch、不弹汇总/错误
                return
            batch = job.get("batch") if isinstance(job, dict) else None
            if batch is None:
                return
            batch["done"] = batch.get("done", 0) + 1
            if st == Status.Ok:
                if job.get("variant") == VARIANT_WAIFU2X:
                    batch["okWaifu"] = batch.get("okWaifu", 0) + 1
                else:
                    batch["okOriginal"] = batch.get("okOriginal", 0) + 1
            else:
                batch["failed"] = batch.get("failed", 0) + 1
                QtOwner().ShowErrOne("EPUB 导出失败：{}".format(msg))
            if batch["done"] >= batch.get("total", 0):
                batch["finished"] = True
                okOriginal = batch.get("okOriginal", 0)
                okWaifu = batch.get("okWaifu", 0)
                if okOriginal + okWaifu > 0:
                    QtOwner().ShowMsg("EPUB 导出完成（原图 {} / 超分 {}）".format(okOriginal, okWaifu))
        except Exception as es:
            Log.Error(es)

    def _FinalizeEpubJob(self, job, st):
        """R11：结算一次 EPUB 导出完成（成功或失败）；一次回调只结算一次。

        - job 非 dict → return；job.get("paused") → 只清理 _epubJobs 记录（不改 pending/failed/elapsed）；
        - task 存在：epubPending = max(0, epubPending-1)；st==Status.Ok → discard 失败 key，
          否则 add；epubElapsed = round(最近 startedAt 到现在的 wall time, 2)；UpdateTableItem；
        - 删除 _epubJobs[taskId]；task 不存在（记录已删）仅清理 job 记录，不报错。
        """
        try:
            if not isinstance(job, dict):
                return
            jobs = getattr(self, "_epubJobs", None)
            if not isinstance(jobs, dict):
                jobs = {}
                self._epubJobs = jobs
            taskId = job.get("taskId")
            if job.get("paused"):
                if taskId in jobs:
                    jobs.pop(taskId, None)
                return
            if job.get("_finalized"):
                return
            job["_finalized"] = True
            rec = jobs.pop(taskId, None) if taskId is not None else None
            downloadDict = getattr(self, "downloadDict", None) or {}
            task = downloadDict.get(str(job.get("bookId", "")))
            if not task:
                return
            try:
                task.epubPending = max(0, int(getattr(task, "epubPending", 0) or 0) - 1)
            except Exception:
                task.epubPending = 0
            failedKeys = getattr(task, "epubFailedKeys", None)
            if not isinstance(failedKeys, set):
                failedKeys = set(failedKeys or ())
                task.epubFailedKeys = failedKeys
            key = (job.get("epsId"), job.get("variant"))
            try:
                if st == Status.Ok:
                    failedKeys.discard(key)
                else:
                    failedKeys.add(key)
            except Exception as es:
                Log.Error(es)
            startedAt = None
            if isinstance(rec, dict):
                startedAt = rec.get("startedAt")
            if startedAt is None:
                startedAt = job.get("startedAt")
            if startedAt is not None:
                try:
                    task.epubElapsed = round(max(0.0, time.monotonic() - float(startedAt)), 2)
                except Exception:
                    pass
            try:
                self.UpdateTableItem(task)
            except Exception as es:
                Log.Error(es)
        except Exception as es:
            Log.Error(es)

    # ------------------------------------------------------------------
    # R11：EPUB 导出暂停 / 恢复（状态层）
    # ------------------------------------------------------------------

    def PauseEpubExports(self) -> int:
        """R11：暂停 EPUB 导出（取消所有已排队任务；正在写的章在下一页检查点停下）。

        - 置 _epubPaused=True（暂停期间 _OnEpsProgress 不再自动排队）；
        - 调 TaskEpub().PauseAll() 取消任务（异常只记日志，按 0，不崩）；
        - 给在途 job / batch 标 paused；清空 _epubJobs；
        - 所有 epubPending>0 的 task 归零并刷新表格；不新增 failedKeys、不改 epubElapsed；
        - 返回 TaskEpub().PauseAll() 的取消数。
        """
        self._epubPaused = True
        count = 0
        try:
            from task.task_epub import TaskEpub
            count = TaskEpub().PauseAll()
            try:
                count = int(count or 0)
            except Exception:
                count = 0
        except Exception as es:
            Log.Error(es)
            count = 0
        jobs = getattr(self, "_epubJobs", None)
        if isinstance(jobs, dict):
            for job in list(jobs.values()):
                if isinstance(job, dict):
                    job["paused"] = True
                    batch = job.get("batch")
                    if isinstance(batch, dict):
                        batch["paused"] = True
            jobs.clear()
        else:
            self._epubJobs = {}
        downloadDict = getattr(self, "downloadDict", None) or {}
        for task in list(downloadDict.values()):
            try:
                if int(getattr(task, "epubPending", 0) or 0) > 0:
                    task.epubPending = 0
                    try:
                        self.UpdateTableItem(task)
                    except Exception as es:
                        Log.Error(es)
            except Exception as es:
                Log.Error(es)
        return count

    def ResumeEpubExports(self) -> bool:
        """R11：恢复 EPUB 导出。未暂停时是 no-op 返回 False（不实例化/不碰 TaskEpub）。"""
        if not getattr(self, "_epubPaused", False):
            return False
        self._epubPaused = False
        try:
            from task.task_epub import TaskEpub
            TaskEpub().Resume()
        except Exception as es:
            Log.Error(es)
        return True
