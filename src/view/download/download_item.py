import os
import time

from config import config
from config.setting import Setting
from task.qt_task import QtTaskBase
from tools.str import Str
from tools.tool import ToolUtil

class SaveNameType:
    Default = 0
    AuthorAndTitle = 1
    AuthorDir = 2


def BuildBookDirName(title, author, bookId, saveNameType, withJM=False):
    """按 SaveNameType 生成书名目录名（纯函数，不读 Setting）。

    withJM=False 时与旧的 GetDownloadPath 命名逐字一致；
    withJM=True 时把 "[JM{bookId}] " 拼在最前，再整体 GetCanSaveName（前缀不会被 83 字符截断掉）。
    返回相对路径；AuthorDir 模式可能含 "作者/书名" 或 "default/书名" 两层。
    """
    safeTitle = ToolUtil.GetCanSaveName(title) or str(bookId)
    safeAuthor = ToolUtil.GetCanSaveName(author) if author else ""
    jmPrefix = "[JM{}] ".format(bookId) if withJM else ""

    if saveNameType == SaveNameType.AuthorDir:
        # 作者名单独目录：作者|default/<书名目录>
        if withJM:
            bookName = ToolUtil.GetCanSaveName(jmPrefix + title) or safeTitle
        else:
            bookName = safeTitle
        return os.path.join(safeAuthor or "default", bookName)

    if saveNameType == SaveNameType.AuthorAndTitle:
        # 作者和书名同一目录：[作者]书名；带 JM 号时前缀在最前（无作者同 Default）
        if safeAuthor:
            return ToolUtil.GetCanSaveName(jmPrefix + "[{}]".format(author) + title) or safeTitle
        return ToolUtil.GetCanSaveName(jmPrefix + title) or safeTitle

    # Default（以及未知模式，沿用旧逻辑的默认分支）：书名
    return ToolUtil.GetCanSaveName(jmPrefix + title) or safeTitle


class DownloadItem(QtTaskBase):
    Success = Str.Success
    Downloading = Str.Downloading
    Waiting = Str.Waiting
    Pause = Str.Pause
    Error = Str.Error

    Converting = Str.Converting
    ConvertSuccess = Str.ConvertSuccess

    def __init__(self):
        QtTaskBase.__init__(self)
        self.bookId = ""             # 书籍id
        self.title = ""              # 标题
        self.tick = int(time.time())                #
        self.author = ""              # 作者名
        self.savePath = ""           # 保存路径
        self.convertPath = ""        # Waifu2x路径
        self.status = self.Pause       # 状态
        self.statusMsg = ""

        self.tableRow = 0                # 索引
        self.epsInfo = {}                # 下载的章节信息
        self.epsIds = []                 # 下载的章节Id
        self.curDownloadEpsId = -1       # 当前正在下载的章节, 不是索引
        self.convertStatus = self.Pause
        self.convertMsg = ""
        self.curConvertEpsId = -1        # 当前正在转换的章节, 不是索引
        self.speedStr = ""

        self.lastSize = 0
        # self.downloadLen = 0
        self.speedDownloadLen = 0
        self.downloadReset = 0
        self.convertReset = 0
        self.cvTick = 0
        self.dirty = True
        self.resetCnt = 0

        # R11：EPUB 导出运行态（仅内存，不落库；进度/章节/已完成文件每次按磁盘现算）
        self.epubPending = 0            # 已入队/在跑的 EPUB 导出项数（原图版、超分版各 1 项）
        self.epubFailedKeys = set()     # 最近完成的失败项 (epsId, variant)
        self.epubElapsed = None         # 最近一次完成（成功或失败）的导出耗时（秒，2 位小数）

    @property
    def curDownloadPic(self):
        if self.status == self.Success:
            return self.maxDownloadPic
        if not self.curDownloadEpsInfo:
            return 0
        return self.curDownloadEpsInfo.curPreDownloadIndex

    @property
    def maxDownloadPic(self):
        if not self.curDownloadEpsInfo:
            return 0
        return self.curDownloadEpsInfo.picCnt

    @property
    def curDownloadEps(self):
        if self.status == self.Success:
            return len(self.epsIds)
        if not self.epsIds or self.curDownloadEpsId not in self.epsIds:
            return 0
        if self.curDownloadEpsInfo.curPreDownloadIndex > 0 and self.curDownloadEpsInfo.curPreDownloadIndex >= self.curDownloadEpsInfo.picCnt:
            return self.epsIds.index(self.curDownloadEpsId) + 1

        return self.epsIds.index(self.curDownloadEpsId)

    @property
    def epsCount(self):
        return len(self.epsIds)

    @property
    def speed(self):
        return self.speedDownloadLen

    @speed.setter
    def speed(self, value):
        self.speedDownloadLen = value

    @property
    def convertTick(self):
        return str(self.cvTick) + 's'

    @property
    def curConvertCnt(self):
        if self.convertStatus == self.ConvertSuccess:
            return self.convertCnt
        if not self.curConvertEpsInfo:
            return 0
        return self.curConvertEpsInfo.curPreConvertId

    @property
    def convertCnt(self):
        if not self.curConvertEpsInfo:
            return 0
        return self.curConvertEpsInfo.picCnt

    @property
    def curConvertEps(self):
        if self.convertStatus == self.ConvertSuccess:
            return len(self.epsIds)
        if not self.epsIds or self.curConvertEpsId not in self.epsIds:
            return 0
        if self.curConvertEpsInfo.curPreConvertId > 0 and self.curConvertEpsInfo.curPreConvertId >= self.curConvertEpsInfo.picCnt:
            return self.epsIds.index(self.curConvertEpsId) + 1
        return self.epsIds.index(self.curConvertEpsId)

    @property
    def convertEpsCnt(self):
        return len(self.epsIds)

    @property
    def curDownloadEpsInfo(self):
        if not self.epsIds:
            return None
        if self.curDownloadEpsId < 0:
            self.curDownloadEpsId = self.epsIds[0]

        epsInfo = self.epsInfo.get(self.curDownloadEpsId)
        if not epsInfo:
            epsInfo = DownloadEpsItem()
            epsInfo.bookId = self.bookId
            epsInfo.epsId = self.curDownloadEpsId
            self.epsInfo[self.curDownloadEpsId] = epsInfo
        return epsInfo

    def IsEpsComplete(self, epsId):
        epsInfo = self.epsInfo.get(epsId)
        if not epsInfo:
            return False
        return epsInfo.isDownloadComplete()

    def IsWaifu2xComplete(self, epsId):
        epsInfo = self.epsInfo.get(epsId)
        if not epsInfo:
            return False
        return epsInfo.isConvertComplete()

    @property
    def curConvertEpsInfo(self):
        if not self.epsIds:
            return None
        if self.curConvertEpsId < 0:
            self.curConvertEpsId = self.epsIds[0]

        epsInfo = self.epsInfo.get(self.curConvertEpsId)
        if not epsInfo:
            epsInfo = DownloadEpsItem()
            epsInfo.bookId = self.bookId
            epsInfo.epsId = self.curConvertEpsId
            self.epsInfo[self.curConvertEpsId] = epsInfo
        return epsInfo

    def GetStatusMsg(self):
        if self.statusMsg:
            return Str.GetStr(self.statusMsg)
        return Str.GetStr(self.status)

    def GetConvertStatusMsg(self):
        if self.convertMsg:
            return Str.GetStr(self.convertMsg)
        return Str.GetStr(self.convertStatus)

    # 初始化下载，检查下载的索引
    def DownloadInit(self):
        self.resetCnt = 0
        if not self.epsIds:
            return self.Error

        if not Setting.SavePath.value:
            return self.Error

        if self.curDownloadEpsId < 0 or self.curDownloadEpsId not in self.epsInfo:
            self.curDownloadEpsId = self.epsIds[0]

        while True:
            if self.curDownloadEpsInfo.isDownloadComplete():
                index = self.epsIds.index(self.curDownloadEpsId)
                if index + 1 >= len(self.epsIds):
                    return self.Success
                self.curDownloadEpsId = self.epsIds[index + 1]
            else:
                break
        return self.Downloading

    # 初始化成功回调
    def DownloadInitCallBack(self, bookName, author, title, maxPic):
        self.resetCnt = 0
        if not self.title:
            self.title = bookName
            self.dirty = True

        if not self.author and author.strip() not in [" ", "无", "無", "N/A"]:
            self.author = author

        self.curDownloadEpsInfo.dirty = True
        self.curDownloadEpsInfo.picCnt = maxPic
        self.curDownloadEpsInfo.epsTitle = title
        return

    def SkipCurEps(self):
        if self.curDownloadEpsId in self.epsIds:
            oldIdx = self.epsIds.index(self.curDownloadEpsId)
            self.epsIds.remove(self.curDownloadEpsId)
        else:
            oldIdx = 0

        self.dirty = True
        if not self.epsIds:
            self.curDownloadEpsId = -1
            return self.Error

        if oldIdx >= len(self.epsIds):
            self.curDownloadEpsId = self.epsIds[-1]
            return self.Success

        self.curDownloadEpsId = self.epsIds[oldIdx]
        self.curDownloadEpsInfo.dirty = True
        return self.Downloading

    # 下载成功回调
    def DownloadSucCallBack(self):
        self.resetCnt = 0
        self.dirty = True
        self.curDownloadEpsInfo.dirty = True
        self.curDownloadEpsInfo.curPreDownloadIndex += 1
        while True:
            if self.curDownloadEpsInfo.isDownloadComplete():
                index = self.epsIds.index(self.curDownloadEpsId)
                if index + 1 >= len(self.epsIds):
                    return self.Success
                self.curDownloadEpsId = self.epsIds[index + 1]
            else:
                break
        self.curDownloadEpsInfo.dirty = True
        return self.Downloading

    # 下载失败回调
    def DownloadFailCallBack(self):
        self.resetCnt += 1
        if self.resetCnt >= 3:
            return self.Error

        while True:
            if self.curDownloadEpsInfo.isDownloadComplete():
                index = self.epsIds.index(self.curDownloadEpsId)
                if index + 1 >= len(self.epsIds):
                    return self.Success
                self.curDownloadEpsId = self.epsIds[index + 1]
            else:
                break
        return self.Downloading

    # 获得下载参数
    def GetDownloadPath(self):
        # 如果没有初始化，先初始化
        if not self.curDownloadEpsInfo.epsTitle:
            return self.curDownloadEpsInfo.epsId, 0, "", True

        # 新记录：两条路径都为空时用同一书名目录一次算出 savePath 与 convertPath
        if not self.savePath and Setting.SavePath.value:
            path = os.path.join(Setting.SavePath.value, config.SavePathDir)
            bookDirName = BuildBookDirName(self.title, self.author, self.bookId,
                                           Setting.SaveNameType.value,
                                           bool(Setting.SaveNameWithJM.value))
            bookPath = os.path.join(path, bookDirName)
            self.savePath = os.path.join(bookPath, "original")
            if not self.convertPath:
                self.convertPath = os.path.join(bookPath, "waifu2x")

        # 旧记录 savePath 已入库但 convertPath 为空：不能按当前开关重拼书名目录，只从父目录推导
        if not self.convertPath and self.savePath:
            self.convertPath = os.path.join(os.path.dirname(self.savePath), "waifu2x")

        convertPath = os.path.join(self.savePath, ToolUtil.GetCanSaveName(self.curDownloadEpsInfo.epsTitle))
        savePath = os.path.join(convertPath, "{:04}".format(self.curDownloadEpsInfo.curPreDownloadIndex + 1))
        return self.curDownloadEpsInfo.epsId, self.curDownloadEpsInfo.curPreDownloadIndex, savePath, False

    def ConvertInit(self):
        if not self.epsIds:
            return self.Error

        if not Setting.SavePath.value:
            return self.Error

        if self.curConvertEpsId < 0 or self.curConvertEpsId not in self.epsIds:
            self.curConvertEpsId = min(self.epsIds)

        while True:
            if self.curConvertEpsInfo.isConvertComplete():
                index = self.epsIds.index(self.curConvertEpsId)
                if index + 1 >= len(self.epsIds):
                    return self.ConvertSuccess
                self.curConvertEpsId = self.epsIds[index + 1]
            else:
                break

        if self.curConvertEpsInfo.curPreConvertId >= self.curConvertEpsInfo.curPreDownloadIndex:
            return self.Waiting

        return self.Converting

    def ConvertSucCallBack(self, cvTick):
        self.dirty = True
        self.cvTick = cvTick
        self.curConvertEpsInfo.dirty = True
        self.curConvertEpsInfo.curPreConvertId += 1
        while True:
            if self.curConvertEpsInfo.isConvertComplete():
                index = self.epsIds.index(self.curConvertEpsId)
                if index + 1 >= len(self.epsIds):
                    return self.ConvertSuccess
                self.curConvertEpsId = self.epsIds[index + 1]
            else:
                break

        self.curConvertEpsInfo.dirty = True
        if self.curConvertEpsInfo.curPreConvertId >= self.curConvertEpsInfo.curPreDownloadIndex:
            return self.Waiting
        else:
            return self.Converting

    def GetConvertPath(self):

        if not self.convertPath and self.savePath:
            # 基于目录推导，避免书名里含 original 时被误替换
            self.convertPath = os.path.join(os.path.dirname(self.savePath), "waifu2x")
            # path = os.path.join(Setting.SavePath.value, config.SavePathDir)
            # path2 = os.path.join(path, ToolUtil.GetCanSaveName(self.title))
            # self.convertPath = os.path.join(path2, "waifu2x")
            # if Setting.SaveNameType.value == SaveNameType.AuthorAndTitle:
            #     if self.author:
            #         path2 = os.path.join(path, ToolUtil.GetCanSaveName("[{}]".format(self.author)+self.title))
            #         self.convertPath = os.path.join(path2, "waifu2x")
            # elif Setting.SaveNameType.value == SaveNameType.AuthorDir:
            #     if self.author:
            #         path2 = os.path.join(path, os.path.join(ToolUtil.GetCanSaveName(self.author), ToolUtil.GetCanSaveName(self.title)))
            #     else:
            #         path2 = os.path.join(path, os.path.join("default", ToolUtil.GetCanSaveName(self.title)))
            #     self.convertPath = os.path.join(path2, "waifu2x")

        downloadPath = os.path.join(self.savePath, ToolUtil.GetCanSaveName(self.curConvertEpsInfo.epsTitle))
        loadPath = os.path.join(downloadPath, "{:04}".format(self.curConvertEpsInfo.curPreConvertId + 1))

        convertPath = os.path.join(self.convertPath, ToolUtil.GetCanSaveName(self.curConvertEpsInfo.epsTitle))
        savePath = os.path.join(convertPath, "{:04}".format(self.curConvertEpsInfo.curPreConvertId + 1))
        return loadPath, savePath


class DownloadEpsItem(QtTaskBase):
    def __init__(self):
        QtTaskBase.__init__(self)
        self.bookId = 0
        self.epsId = 0      # 章节索引
        self.epsTitle = ""  # 章节名
        self.picCnt = 0     # 图片数
        self.curPreDownloadIndex = 0    # 当前要下载的
        self.curPreConvertId = 0        # 当前要转换的

        self.dirty = True

    def isDownloadComplete(self):
        if not self.epsTitle:
            return False
        return self.curPreDownloadIndex >= self.picCnt

    def isConvertComplete(self):
        if not self.epsTitle:
            return False
        return self.curPreConvertId >= self.picCnt
