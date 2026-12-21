import os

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
        """GUI 线程：扫描该章图片、计算输出路径、建快照并交给 TaskEpub；返回 taskId（0=跳过/去重）。"""
        try:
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
            return TaskEpub().AddEpubTask(
                outPath, imagePaths, meta,
                bookId=str(task.bookId), epsId=epsId, variant=variant,
                missingPages=missingPages, auto=bool(auto), overwrite=bool(overwrite),
                dedupeKey=dedupeKey, callBack=callBack, backParam=backParam,
            )
        except Exception as es:
            Log.Error(es)
            return 0

    @staticmethod
    def _OnAutoEpubBack(st, msg):
        """自动导出完成回调（信号投递回主线程）：成功只记日志，失败弹提示。"""
        try:
            if st == Status.Ok:
                Log.Info("EPUB 自动导出完成: {}".format(msg))
            else:
                QtOwner().ShowErrOne("EPUB 自动导出失败：{}".format(msg))
        except Exception as es:
            Log.Error(es)

    def _OnManualEpubBack(self, st, job, msg):
        """手动批量导出完成回调（主线程）：失败逐条 ShowErrOne，全部完成后汇总 ShowMsg。"""
        try:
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
