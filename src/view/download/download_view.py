import os
import shutil
import time
from functools import partial

from PySide6 import QtWidgets
from PySide6.QtCore import Qt, QTimer, QUrl, QEvent, QCoreApplication
from PySide6.QtGui import QCursor, QDesktopServices, QAction, QFontMetrics
from PySide6.QtWidgets import QHeaderView, QAbstractItemView, QMenu, QTableWidgetItem, QMessageBox, QApplication, QStyle

from config import config
from config.setting import Setting
from interface.ui_download import Ui_Download
from qt_owner import QtOwner
from task.qt_task import QtTaskBase
from tools.epub_export import BuildEpubPath, HasCompleteChapterImages, VARIANT_ORIGINAL, VARIANT_WAIFU2X
from tools.langconv import Converter
from tools.log import Log
from tools.status import Status
from tools.str import Str
from tools.tool import ToolUtil
from view.download.download_db import DownloadDb
from view.download.download_format_widget import DownloadFormatWidget
from view.download.download_item import DownloadItem
from view.download.download_status import DownloadStatus


# R8a：无超分（nosr）环境下的友好降级。
# start.py 在 sr_vulkan 导入失败时会置 config.CanWaifu2x=False；此时 TaskWaifu2x.Run
# 跳过 sr.add 直接给 Status.AddError（界面显示“Add错误”）。这里所有会触发下载页
# 超分转换的入口都先经 _CanConvert() 拦截；完整版（CanWaifu2x=True）行为保持不变。
WAIFU2X_NOSR_MSG = "当前为无超分版本（nosr），无法使用超分转换。请安装带超分完整版。"


class SortableTableItem(QTableWidgetItem):
    """R11：EPUB 统计列的可排序表格项（按数值 key 比较，而不是显示文本）。"""

    def __init__(self, text, sortKey):
        super().__init__(text)
        self._sortKey = sortKey

    def sortKey(self):
        return self._sortKey

    def __lt__(self, other):
        if isinstance(other, SortableTableItem):
            return self._sortKey < other._sortKey
        # PySide6 的 QTableWidgetItem.__lt__ 是虚函数：对其他类型直接 super().__lt__(other)
        # 会递归回到本重载（RecursionError，混合类型列 sortItems 会异常终止）。
        # 这里按 QTableWidgetItem 默认语义（文本）回退，保证混合列也能排序。
        return str(self.text()) < str(other.text() if hasattr(other, "text") else "")


# R11：EPUB 4 列（11..14）的状态文案与排序优先级（见 build/_r11_design.md §2）
EPUB_STATE_TEXT = {
    "none": "—",
    "idle": "未导出",
    "running": "导出中",
    "done": "已完成",
    "partial": "部分完成",
    "partial_failed": "部分失败",
    "failed": "导出失败",
}
EPUB_STATE_SORT_PRIORITY = {
    "running": 0,
    "failed": 1,
    "partial_failed": 2,
    "idle": 3,
    "partial": 4,
    "done": 5,
    "none": 6,
}


class DownloadView(QtWidgets.QWidget, Ui_Download, DownloadStatus):
    # 下载页表头列宽自适应（1.3.10 用户反馈：表头文字被截断）。
    # 前 10 个宽度是原布局的设计下限（标题 220、时间 140 等保持不变），
    # 第 11..14 列为 R11 新增的 EPUB 4 列（EPUB 状态列仍由 stretch + required 处理）。
    # 实际列宽 = max(设计宽度, 表头文本实际所需宽度)，不缩小表头字体。
    _HEADER_BASE_WIDTHS = (72, 140, 220, 78, 78, 82, 86, 78, 78, 78, 78, 88, 88, 88)
    # R12：紧凑模式隐藏的 6 列（时间/下载章节/下载速度/转换章节/转换耗时/EPUB 耗时）。
    _COMPACT_HIDDEN_COLUMNS = (1, 4, 5, 8, 9, 13)
    _COMPACT_ROW_HEIGHT = 28
    _NORMAL_ROW_HEIGHT = 34
    # 紧凑模式仅下调标题列设计宽（220 → 140），使 1020 宽 + dark_teal 无横向滚动条；
    # 表头字体/文案与其他列设计宽不变，关闭紧凑后恢复原宽度。
    _COMPACT_TITLE_COLUMN = 2
    _COMPACT_TITLE_WIDTH = 140
    # R12：第 4 项「只看未完成/失败」视为未完成/失败的状态集合。
    _EPUB_UNFINISHED_STATES = ("idle", "running", "partial", "partial_failed", "failed")
    _HEADER_LAYOUT_EVENTS = {
        QEvent.Type.StyleChange,
        QEvent.Type.FontChange,
        QEvent.Type.ApplicationFontChange,
        QEvent.Type.DevicePixelRatioChange,
        QEvent.Type.ScreenChangeInternal,
    }

    def __init__(self):
        super(self.__class__, self).__init__()
        Ui_Download.__init__(self)
        DownloadStatus.__init__(self)
        self.setupUi(self)
        self._noSrTipShown = False
        self._compactMode = False
        self._compactSavedWidths = None

        # if config.Language == "English":
        #     HorizontalHeaderLabels = ["id", "Title", "Download Status", "Download Progress", "Download Chapters", "Download Speed", "Convert Progress", "Covert Chapters", "Covert Time", "Convert Status"]
        # else:
        #     HorizontalHeaderLabels = ["id", "标题", "下载状态", "下载进度", "下载章节", "下载速度", "转换进度", "转换章节", "转换耗时", "转换状态"]


        self.tableWidget.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tableWidget.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tableWidget.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tableWidget.setAlternatingRowColors(True)
        self.tableWidget.verticalHeader().setVisible(False)
        self.tableWidget.verticalHeader().setDefaultSectionSize(34)
        self.tableWidget.setShowGrid(False)
        self.tableWidget.setColumnCount(15)
        # self.tableWidget.setHorizontalHeaderLabels(HorizontalHeaderLabels)
        self.timer = QTimer(self.tableWidget)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.TimeOutHandler)

        self.failTimer = QTimer(self.tableWidget)
        self.failTimer.setInterval(60*1000)
        self.failTimer.timeout.connect(self.CheckFailReDownload)

        # self.settings = QSettings('download.ini', QSettings.IniFormat)
        # self.InitSetting()

        self.tableWidget.customContextMenuRequested.connect(self.SelectMenu)

        self.tableWidget.doubleClicked.connect(self.OpenBookInfo)

        self.tableWidget.horizontalHeader().sectionClicked.connect(self.Sort)
        self.order = {}
        self.radioButton.setChecked(Setting.DownloadAuto.value)
        datas = self.db.LoadDownload(self)
        self.redownloadRadio.clicked.connect(self.SwitchReDownload)
        self.skipPic.clicked.connect(self.SwitchSkipPic)
        # self.webp2Png.clicked.connect(self.SwitchWebp2png)
        for task in datas.values():
            self.downloadDict[task.bookId] = task
            if not task.epsIds:
                Log.Warn("not fond task, epsIds, bookId:{}, title:{}".format(task.bookId, task.title))
                continue

            rowCont = self.tableWidget.rowCount()
            task.tableRow = rowCont
            self.tableWidget.insertRow(rowCont)
            self.RepairData(task)
            self.UpdateTableItem(task)
        header = self.tableWidget.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setStretchLastSection(True)
        self._headerWidthsReady = False
        for column, width in enumerate(self._HEADER_BASE_WIDTHS):
            self.tableWidget.setColumnWidth(column, width)
        header.installEventFilter(self)
        header.sortIndicatorChanged.connect(self._OnHeaderSortIndicatorChanged)
        self._headerWidthsReady = True
        self._UpdateHeaderColumnWidths()
        self.someDownButton.clicked.connect(lambda checked=False: QtOwner().OpenSomeDownload())
        self.comboBox.currentIndexChanged.connect(self.CheckHideItem)
        self.lineEdit.textChanged.connect(self.SearchTextChange)
        self.searchText = ""
        self.formatButton.clicked.connect(self.OpenFormatWidget)
        # R12：紧凑模式 / 重试失败项（代码连接；既有 .ui 连接保持不变）。
        self.compactCheckBox.clicked.connect(self.ToggleCompactMode)
        self.epubRetryButton.clicked.connect(self.RetryFailedEpub)
        compactEnabled = bool(Setting.DownloadCompactMode.value)
        self.compactCheckBox.setChecked(compactEnabled)
        self.ApplyCompactMode(compactEnabled)

    # ---- 表头列宽自适应 ---------------------------------------------------
    def _HeaderRequiredWidths(self):
        """测量 15 列表头文字完整显示所需的列宽（px）；只读，不改 UI/不改字体。

        所需宽度不是写死的：
        - QFontMetrics.horizontalAdvance(表头文本)：按当前实际字体（字号/DPI/字重）度量；
        - + 左右样式边距（PM_HeaderMargin）与排序指示余量（PM_HeaderMarkSize）；
        - 再与 QHeaderView.sectionSizeFromContents() 取大：后者会把主题 QSS 的
          QHeaderView::section padding 与 font-weight: 600 一并算进去。
        因此字号/DPI 越大，所需宽度越大 → 列宽越大，而不是把表头字体缩小。
        """
        table = self.tableWidget
        header = table.horizontalHeader()
        style = header.style()
        fontMetrics = QFontMetrics(header.font())
        margin = max(0, style.pixelMetric(QStyle.PixelMetric.PM_HeaderMargin, None, header))
        indicator = 0
        if header.isSortIndicatorShown():
            indicator = max(0, style.pixelMetric(QStyle.PixelMetric.PM_HeaderMarkSize, None, header))
        required = []
        for column in range(table.columnCount()):
            item = table.horizontalHeaderItem(column)
            text = item.text() if item is not None else ""
            needed = fontMetrics.horizontalAdvance(text) + 2 * margin + indicator
            try:
                needed = max(needed, header.sectionSizeFromContents(column).width())
            except Exception:
                pass
            required.append(needed)
        return required

    def _UpdateHeaderColumnWidths(self):
        """按表头文本所需宽度放大列宽；不缩小已有/用户拖动后的宽度，不改字体。"""
        table = getattr(self, "tableWidget", None)
        if (table is None or not getattr(self, "_headerWidthsReady", False)
                or not hasattr(table, "horizontalHeader") or not hasattr(table, "columnCount")):
            return
        try:
            columnCount = table.columnCount()
        except Exception:
            return
        if columnCount == 0:
            return
        required = self._HeaderRequiredWidths()
        baseWidths = self._HeaderBaseWidths()
        lastColumn = columnCount - 1
        for column in range(min(len(baseWidths), columnCount)):
            current = table.columnWidth(column)
            target = max(current, baseWidths[column], required[column])
            if target != current:
                table.setColumnWidth(column, target)
        # 最后一列由 stretchLastSection 拉伸；先给它“所需宽度”作为下限。
        # 窗口足够宽时 Qt 拉伸到最后列填满剩余空间；窗口过窄放不下时由横向滚动条
        # 兜底，而不是把“EPUB 状态”挤到文字宽度以下。
        if lastColumn >= len(self._HEADER_BASE_WIDTHS):
            table.setColumnWidth(lastColumn, required[lastColumn])

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in self._HEADER_LAYOUT_EVENTS:
            self._UpdateHeaderColumnWidths()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # 窗口缩放后 stretchLastSection 会把最后一列重新分配到剩余宽度；
        # 剩余宽度小于“EPUB 状态”所需宽度时，把最后一列拉回所需宽度并由横向滚动条兜底。
        self._UpdateHeaderColumnWidths()

    def eventFilter(self, watched, event):
        table = getattr(self, "tableWidget", None)
        headerGetter = getattr(table, "horizontalHeader", None)
        if callable(headerGetter) and event.type() in self._HEADER_LAYOUT_EVENTS:
            try:
                header = headerGetter()
            except Exception:
                header = None
            if header is not None and watched is header:
                self._UpdateHeaderColumnWidths()
        return super().eventFilter(watched, event)

    def _OnHeaderSortIndicatorChanged(self, logicalIndex, order):
        # 排序箭头显示后需要额外宽度（PM_HeaderMarkSize），随之重新自适应。
        self._UpdateHeaderColumnWidths()

    # ---- R12：紧凑模式 -----------------------------------------------------
    def _HeaderBaseWidths(self):
        """当前模式下的表头设计宽度；紧凑模式仅下调标题列，其余沿用 _HEADER_BASE_WIDTHS。"""
        base = self._HEADER_BASE_WIDTHS
        if getattr(self, "_compactMode", False) and len(base) > self._COMPACT_TITLE_COLUMN:
            base = list(base)
            base[self._COMPACT_TITLE_COLUMN] = self._COMPACT_TITLE_WIDTH
        return base

    def ApplyCompactMode(self, enabled):
        """R12：应用/取消紧凑模式（只改 UI，不读写 Setting；持久化由 ToggleCompactMode 负责）。

        - 隐藏列 = _COMPACT_HIDDEN_COLUMNS；行高 34 ↔ 28；表头字体/文案不变；
        - 进入紧凑前保存各列宽（含用户拖动），退出时恢复被缩小过的列，关闭后原宽度不缩小；
        - 1020 宽 + dark_teal 下 15 列总宽超过视口：紧凑模式仅把标题列设计宽 220→140，
          其余可见列仍不小于表头文字所需宽度，因此无横向滚动条；
        - 不清空/重排数据，不改 _HEADER_BASE_WIDTHS。
        """
        enabled = bool(enabled)
        wasCompact = bool(getattr(self, "_compactMode", False))
        self._compactMode = enabled
        checkbox = getattr(self, "compactCheckBox", None)
        if checkbox is not None:
            checkbox.blockSignals(True)
            try:
                checkbox.setChecked(enabled)
            finally:
                checkbox.blockSignals(False)
        table = getattr(self, "tableWidget", None)
        if table is None:
            return
        try:
            columnCount = table.columnCount()
        except Exception:
            return
        saved = getattr(self, "_compactSavedWidths", None)
        if enabled and not wasCompact:
            try:
                self._compactSavedWidths = [table.columnWidth(c) for c in range(columnCount)]
            except Exception:
                self._compactSavedWidths = None
            saved = self._compactSavedWidths
        try:
            verticalHeader = table.verticalHeader()
            if verticalHeader is not None:
                verticalHeader.setDefaultSectionSize(
                    self._COMPACT_ROW_HEIGHT if enabled else self._NORMAL_ROW_HEIGHT)
        except Exception:
            pass
        for column in range(columnCount):
            try:
                table.setColumnHidden(column, enabled and column in self._COMPACT_HIDDEN_COLUMNS)
            except Exception:
                pass
        if enabled:
            try:
                required = self._HeaderRequiredWidths()
                titleColumn = self._COMPACT_TITLE_COLUMN
                if 0 <= titleColumn < min(len(required), columnCount):
                    compactTitle = max(self._COMPACT_TITLE_WIDTH, required[titleColumn])
                    if table.columnWidth(titleColumn) > compactTitle:
                        table.setColumnWidth(titleColumn, compactTitle)
            except Exception:
                pass
        elif wasCompact and isinstance(saved, list):
            # 只恢复被紧凑模式缩小过的列宽；紧凑期间用户拖宽/主题所需变宽的不缩回。
            for column, width in enumerate(saved):
                if column >= columnCount:
                    break
                try:
                    if width > table.columnWidth(column):
                        table.setColumnWidth(column, width)
                except Exception:
                    continue
            self._compactSavedWidths = None
        self._UpdateHeaderColumnWidths()

    def ToggleCompactMode(self, checked=None):
        """R12：勾选/取消「紧凑模式」→ 应用并持久化 Setting.DownloadCompactMode。

        clicked(bool) 会传 checked；无参调用（程序/测试）时读 checkbox 当前状态。
        """
        if checked is None:
            checkbox = getattr(self, "compactCheckBox", None)
            checked = checkbox.isChecked() if checkbox is not None else False
        enabled = bool(checked)
        self.ApplyCompactMode(enabled)
        Setting.DownloadCompactMode.SetValue(int(enabled))

    # ---- R8a：nosr 超分转换入口守门 -------------------------------------
    def _CanConvert(self):
        """当前环境是否支持超分转换（nosr 版 config.CanWaifu2x=False）。"""
        return bool(getattr(config, "CanWaifu2x", False))

    def _ShowNoSrTip(self):
        """nosr 下转换入口的中文提示（硬编码，避免动 Str/多语言文件）。"""
        QtOwner().ShowMsg(WAIFU2X_NOSR_MSG)

    def _ShowNoSrTipOnce(self):
        """自动转换路径只提示一次，避免批量 AddDownload 时反复弹提示。"""
        if getattr(self, "_noSrTipShown", False):
            return
        self._noSrTipShown = True
        self._ShowNoSrTip()

    def OpenFormatWidget(self):
        widget = DownloadFormatWidget(QtOwner().owner)
        widget.exec()

    # 修复下数据
    def RepairData(self, task):
        assert isinstance(task, DownloadItem)
        task.status = self.GetNewStatus(task.status)
        task.convertStatus = self.GetNewStatus(task.convertStatus)
        if task.status != task.Success:
            task.status = task.Pause
        if task.convertStatus != task.ConvertSuccess:
            task.convertStatus = task.Pause

        for info in task.epsInfo.values():
            # 如果下载完成了，要修改下 curPreDownloadIndex和 curPreConvertId
            if task.status == task.Success:
                info.curPreDownloadIndex = info.picCnt
            if task.convertStatus == task.ConvertSuccess:
                info.curPreConvertId = info.picCnt
        return

    def GetNewStatus(self, status):
        if status.isnumeric():
            return int(status)
        # 兼容老數據
        infos = [DownloadItem.Success, DownloadItem.Downloading, DownloadItem.Waiting, Str.ReadingPicture, Str.Reading, Str.ReadingEps, Str.NotFound,
         DownloadItem.Pause, DownloadItem.Error, DownloadItem.ConvertSuccess, DownloadItem.Converting]
        for i in infos:
            if Str.GetStr(i) == status:
                return i
        return DownloadItem.Pause

    def Close(self):
        self.timer.stop()
        self.failTimer.stop()

    def Init(self):
        self.timer.start()
        self.failTimer.start()
        self.redownloadRadio.setCheckable(True)
        self.redownloadRadio.setChecked(bool(Setting.IsReDownload.value))
        # self.webp2Png.setCheckable(True)
        # self.webp2Png.setChecked(bool(Setting.WebpToPng.value))
        self.skipPic.setCheckable(True)
        self.skipPic.setChecked(bool(Setting.IsSkipPic.value))
        # R8a：nosr 不支持超分；旧配置若残留 DownloadAuto=1，启动时对齐 UI 与设置，
        # 避免自动转换继续排队（main_view 也会在 nosr 时置 0，这里兜底）。
        if not self._CanConvert():
            if Setting.DownloadAuto.value:
                Setting.DownloadAuto.SetValue(0)
            self.radioButton.setChecked(False)

    def GetDownloadEpsInfo(self, bookId, epsId) :
        info = self.GetDownloadInfo(bookId)
        if not info:
            return False
        return info.epsInfo.get(epsId)

    def GetDownloadInfo(self, bookId) -> DownloadItem:
        return self.downloadDict.get(bookId)

    def IsDownloadEpsId(self, bookId, epsId):
        info = self.GetDownloadInfo(bookId)
        if not info:
            return False
        return epsId in info.epsIds

    def GetDownloadEpsId(self, bookId):
        if bookId not in self.downloadDict:
            return []
        return self.downloadDict[bookId].epsIds

    # def GetDownloadCompleteEpsId(self, bookId):
    #     if bookId not in self.downloadDict:
    #         return []
    #     return self.downloadDict[bookId].GetDownloadCompleteEpsId()

    def GetDownloadWaifu2xFilePath(self, bookId, epsId, index):
        if bookId not in self.downloadDict:
            return ""
        task = self.downloadDict[bookId]
        if epsId not in task.epsInfo:
            return ""
        epsTitle = task.epsInfo[epsId].epsTitle
        convertPath = os.path.join(task.convertPath, ToolUtil.GetCanSaveName(epsTitle))
        return os.path.join(convertPath, "{:04}".format(index + 1))

    def GetDownloadFilePath(self, bookId, epsId, index):
        if bookId not in self.downloadDict:
            return ""
        task = self.downloadDict[bookId]
        if epsId not in task.epsInfo:
            return ""
        epsTitle = task.epsInfo[epsId].epsTitle
        savePath = os.path.join(task.savePath, ToolUtil.GetCanSaveName(epsTitle))
        return os.path.join(savePath, "{:04}".format(index + 1))

    def SwitchCurrent(self, **kwargs):
        pass

    def AddDownload(self, bookId, downloadIds, isWaifu2x=False):
        if not downloadIds:
            return
        bookId = str(bookId)
        wantConvert = bool(Setting.DownloadAuto.value or isWaifu2x)
        canConvert = self._CanConvert()
        if bookId not in self.downloadDict:
            task = DownloadItem()
            task.bookId = bookId
            self.downloadDict[task.bookId] = task
            for epsId in downloadIds:
                if epsId in task.epsIds:
                    continue
                task.epsIds.append(epsId)

            rowCont = self.tableWidget.rowCount()
            task.tableRow = rowCont
            self.tableWidget.insertRow(rowCont)
            self.SetNewStatus(task, task.Waiting)
            if wantConvert:
                if canConvert:
                    self.SetNewCovertStatus(task, task.Waiting)
                else:
                    self._ShowNoSrTipOnce()
        else:
            task = self.downloadDict.get(bookId)
            downloadIds.sort()
            for epsId in downloadIds:
                if epsId in task.epsIds:
                    continue
                task.epsIds.append(epsId)

            if task.status == task.Success:
                self.SetNewStatus(task, task.Waiting)
            if task.convertStatus == task.ConvertSuccess:
                if wantConvert and canConvert:
                    self.SetNewCovertStatus(task, task.Waiting)
                else:
                    self.SetNewCovertStatus(task, task.Pause)
                if wantConvert and not canConvert:
                    self._ShowNoSrTipOnce()

        self.UpdateTableItem(task)
        self.db.AddDownloadDB(task)
        return True

    def UpdateTableItem(self, info):
        assert isinstance(info, DownloadItem)
        if info.tableRow < 0:
            return

        localTime = time.localtime(info.tick)
        strTime = time.strftime("%Y-%m-%d %H:%M:%S", localTime)

        self.tableWidget.setItem(info.tableRow, 0, QTableWidgetItem(info.bookId))
        self.tableWidget.setItem(info.tableRow, 1, QTableWidgetItem(strTime))
        item = QTableWidgetItem(info.title)
        item.setToolTip(info.title)
        self.tableWidget.setItem(info.tableRow, 2, item)

        self.tableWidget.setItem(info.tableRow, 6, QTableWidgetItem(info.GetStatusMsg()))
        self.tableWidget.setItem(info.tableRow, 3,
                                 QTableWidgetItem("{}/{}".format(str(info.curDownloadPic), str(info.maxDownloadPic))))
        self.tableWidget.setItem(info.tableRow, 4,
                                 QTableWidgetItem("{}/{}".format(str(info.curDownloadEps), str(info.epsCount))))
        self.tableWidget.setItem(info.tableRow, 5, QTableWidgetItem(info.speedStr))
        self.tableWidget.setItem(info.tableRow, 7, QTableWidgetItem("{}/{}".format(str(info.curConvertCnt), str(info.convertCnt))))
        self.tableWidget.setItem(info.tableRow, 8, QTableWidgetItem("{}/{}".format(str(info.curConvertEps), str(info.convertEpsCnt))))
        self.tableWidget.setItem(info.tableRow, 9, QTableWidgetItem("{}".format(str(info.convertTick))))
        self.tableWidget.setItem(info.tableRow, 10, QTableWidgetItem(info.GetConvertStatusMsg()))
        self._UpdateEpubColumns(info)
        return

    def _UpdateEpubColumns(self, info):
        """R11：写入 11..14 列（EPUB 进度 / 章节 / 耗时 / 状态），并按数值 sortKey 排序。"""
        stats = None
        try:
            stats = self.GetEpubStats(info)
        except Exception:
            stats = None
        if not isinstance(stats, dict):
            stats = {}
        try:
            totalItems = int(stats.get("totalItems") or 0)
            doneItems = int(stats.get("doneItems") or 0)
            totalChapters = int(stats.get("totalChapters") or 0)
            doneChapters = int(stats.get("doneChapters") or 0)
        except (TypeError, ValueError):
            totalItems = doneItems = totalChapters = doneChapters = 0
        if totalItems <= 0:
            progressKey = (-1.0, 0, 0)
        else:
            progressKey = (doneItems / float(totalItems), doneItems, totalItems)
        if totalChapters <= 0:
            chapterKey = (-1.0, 0, 0)
        else:
            chapterKey = (doneChapters / float(totalChapters), doneChapters, totalChapters)
        elapsed = stats.get("elapsed")
        try:
            elapsedValue = None if elapsed is None else float(elapsed)
        except (TypeError, ValueError):
            elapsedValue = None
        if elapsedValue is None:
            elapsedText = "—"
            elapsedKey = -1.0
        else:
            elapsedText = "{:.1f}s".format(elapsedValue)
            elapsedKey = elapsedValue
        state = stats.get("state") or "none"
        if state not in EPUB_STATE_TEXT:
            state = "none"
        table = self.tableWidget
        table.setItem(info.tableRow, 11, SortableTableItem("{}/{}".format(doneItems, totalItems), progressKey))
        table.setItem(info.tableRow, 12, SortableTableItem("{}/{}".format(doneChapters, totalChapters), chapterKey))
        table.setItem(info.tableRow, 13, SortableTableItem(elapsedText, elapsedKey))
        table.setItem(info.tableRow, 14, SortableTableItem(EPUB_STATE_TEXT[state], EPUB_STATE_SORT_PRIORITY[state]))
        # R12：第 4 项筛选中时仅刷新本行 hidden（已拿到 stats，不重算全表 I/O）。
        self._UpdateEpubFilterVisibility(info, stats)

    def RemoveRecord(self, bookId):
        task = self.downloadDict.get(bookId)
        if not task:
            return
        assert isinstance(task, DownloadItem)
        from task.task_download import TaskDownload
        from task.task_waifu2x import TaskWaifu2x
        TaskDownload().Cancel(task.cleanFlag)
        TaskWaifu2x().Cancel(task.cleanFlag)
        if task in self.downloadingList:
            self.downloadingList.remove(task)
        if task in self.downloadList:
            self.downloadList.remove(task)
        if task in self.convertList:
            self.convertList.remove(task)
        if task in self.convertingList:
            self.convertingList.remove(task)
        self.downloadDict.pop(bookId)
        if task.tableRow >= 0:
            self.tableWidget.removeRow(task.tableRow)
        self.db.DelDownloadDB(bookId)

    def UpdateTableRow(self):
        count = self.tableWidget.rowCount()
        for i in range(count):
            bookId = self.tableWidget.item(i, 0).text()
            info = self.downloadDict.get(bookId)
            if info:
                info.tableRow = i

    # 右键菜单
    def SelectMenu(self, pos):
        index = self.tableWidget.indexAt(pos)
        openDirAction = QAction(Str.GetStr(Str.OpenDir), self)
        openDirAction.triggered.connect(self.ClickOpenFilePath)

        pauseAction = QAction(Str.GetStr(Str.Pause), self)
        pauseAction.triggered.connect(self.ClickPause)

        removeAction = QAction(Str.GetStr(Str.DeleteRecord), self)
        removeAction.triggered.connect(self.DelRecording)

        copyAction = QAction(Str.GetStr(Str.CopyIdAndTitle), self)
        copyAction.triggered.connect(self.CopyIdAndTitle)

        removeFileAction = QAction(Str.GetStr(Str.DeleteRecordFile), self)
        removeFileAction.triggered.connect(self.DelRecordingAndFile)

        # self.openDirAction = QAction("打开目录", self)
        # self.openDirAction.triggered.connect(self.ClickOpenFilePath)

        selectEpsAction = QAction(Str.GetStr(Str.SelectEps), self)
        selectEpsAction.triggered.connect(self.ClickDownloadEps)

        startAction = QAction(Str.GetStr(Str.Start), self)
        startAction.triggered.connect(self.ClickStart)

        startConvertAction = QAction(Str.GetStr(Str.StartConvert), self)
        startConvertAction.triggered.connect(self.ClickConvertStart)

        pauseConvertAction = QAction(Str.GetStr(Str.PauseConvert), self)
        pauseConvertAction.triggered.connect(self.ClickConvertPause)

        addLocalAction = QAction(Str.GetStr(Str.ImportLocal), self)
        addLocalAction.triggered.connect(self.ClickAddLocalBook)

        # R3：手动导出 EPUB（每章一本，原图版 + 超分版；单选/多选/批量右键均可用）
        exportEpubAction = QAction("导出 EPUB（每章）", self)
        exportEpubAction.triggered.connect(self.ClickExportEpub)

        if index.isValid():
            selected = self.tableWidget.selectedIndexes()
            selectRows = set()
            for index in selected:
                selectRows.add(index.row())
            if not selectRows:
                return
            if len(selectRows) == 1:
                # 单选
                row = selectRows.pop()
                col = 0
                bookId = self.tableWidget.item(row, col).text()
                title = self.tableWidget.item(row, 2).text()
                task = self.downloadDict.get(bookId)
                if not task:
                    return

                menu = QMenu(self.tableWidget)

                menu.addAction(openDirAction)
                menu.addAction(selectEpsAction)
                assert isinstance(task, DownloadItem)
                if task.status in [task.Pause, task.Error]:
                    menu.addAction(startAction)
                elif task.status in [task.Downloading, task.Waiting]:
                    menu.addAction(pauseAction)

                if task.convertStatus in [task.Converting, task.Waiting]:
                    menu.addAction(pauseConvertAction)
                elif task.convertStatus in [task.Pause, task.Error] and self._CanConvert():
                    menu.addAction(startConvertAction)
                if title:
                    nas = QMenu(Str.GetStr(Str.NetNas))
                    nasDict = QtOwner().owner.nasView.nasDict
                    if not nasDict:
                        action = nas.addAction(Str.GetStr(Str.CvSpace))
                        action.setEnabled(False)
                    else:
                        for k, v in nasDict.items():
                            action = nas.addAction(v.showTitle)
                            if QtOwner().nasView.IsInUpload(k, bookId):
                                action.setEnabled(False)
                            action.triggered.connect(partial(self.NasUploadHandler, title, k, bookId))
                    menu.addMenu(nas)

            else:
                menu = QMenu(self.tableWidget)
                menu.addAction(startAction)
                menu.addAction(pauseAction)
                # R8a：nosr 下不提供“开始转换”，其余项（含“开始”等）保持原样。
                if self._CanConvert():
                    menu.addAction(startConvertAction)
                menu.addAction(pauseConvertAction)

            menu.addAction(addLocalAction)
            menu.addAction(exportEpubAction)
            menu.addAction(copyAction)
            menu.addAction(removeAction)
            menu.addAction(removeFileAction)
            menu.exec_(QCursor.pos())
        pass

    def NasUploadHandler(self, title, nasId, bookId):
        QtOwner().nasView.AddNasUpload2(title, nasId, bookId)
        return

    def ClickOpenFilePath(self):
        selected = self.tableWidget.selectedIndexes()
        selectRows = set()
        for index in selected:
            selectRows.add(index.row())
        if not selectRows:
            return
        # 只去第一个
        row = selectRows.pop()
        col = 0
        bookId = self.tableWidget.item(row, col).text()
        task = self.downloadDict.get(bookId)
        assert isinstance(task, DownloadItem)
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(task.savePath)))
        return

    def ClickPause(self):
        selected = self.tableWidget.selectedIndexes()
        selectRows = set()
        for index in selected:
            selectRows.add(index.row())
        if not selectRows:
            return
        for row in selectRows:
            col = 0
            bookId = self.tableWidget.item(row, col).text()
            task = self.downloadDict.get(bookId)
            if not task:
                continue
            if task.status in [task.Success]:
                continue
            self.SetNewStatus(task, task.Pause)
        return

    def ClickConvertPause(self):
        selected = self.tableWidget.selectedIndexes()
        selectRows = set()
        for index in selected:
            selectRows.add(index.row())
        if not selectRows:
            return
        for row in selectRows:
            col = 0
            bookId = self.tableWidget.item(row, col).text()
            task = self.downloadDict.get(bookId)
            if not task:
                continue
            if task.convertStatus in [task.ConvertSuccess]:
                continue
            self.SetNewCovertStatus(task, task.Pause)
        return

    def ClickAddLocalBook(self):
        selected = self.tableWidget.selectedIndexes()
        selectRows = set()
        for index in selected:
            selectRows.add(index.row())
        if not selectRows:
            return
        allFilePath = []
        for row in selectRows:
            col = 0
            bookId = self.tableWidget.item(row, col).text()
            task = self.downloadDict.get(bookId)
            if not task:
                continue
            assert isinstance(task, DownloadItem)
            if task.savePath:
                allFilePath.append(os.path.dirname(task.savePath))
        QtOwner().localReadView.ImportDownloadDirs(allFilePath)
        return

    def ClickExportEpub(self):
        """右键“导出 EPUB（每章）”：遍历选中书籍的全部已完成章节，直接覆盖已有 EPUB。

        - 入口先恢复被暂停的 EPUB 导出（未暂停时 no-op）；
        - 原图版：info.isDownloadComplete()（只读 original/，缺图跳过，无有效图报错）；
        - 超分版：info.isConvertComplete() 且 waifu2x 该章 0001..picCnt 齐全；
        - 未完成章跳过；不触发下载/超分；
        - 主线程提示：开始提示 → 每条失败 ShowErrOne → 全部完成汇总 ShowMsg。
        """
        self.ResumeEpubExports()
        selected = self.tableWidget.selectedIndexes()
        selectRows = set()
        for index in selected:
            selectRows.add(index.row())
        if not selectRows:
            return
        started = []
        for row in sorted(selectRows):
            bookId = self.tableWidget.item(row, 0).text()
            task = self.downloadDict.get(bookId)
            if not task:
                continue
            assert isinstance(task, DownloadItem)
            for epsId in sorted(task.epsIds, key=int):
                info = task.epsInfo.get(epsId)
                if not info or not info.epsTitle:
                    continue
                try:
                    picCnt = int(info.picCnt or 0)
                except Exception:
                    picCnt = 0
                if picCnt <= 0:
                    continue
                if info.isDownloadComplete():
                    started.append((task, epsId, VARIANT_ORIGINAL))
                if info.isConvertComplete() and self._HasWaifu2xImages(task, info, picCnt):
                    started.append((task, epsId, VARIANT_WAIFU2X))
        if not started:
            QtOwner().ShowMsg("没有可导出的已完成章节")
            return
        batch = {"total": 0, "done": 0, "okOriginal": 0, "okWaifu": 0, "failed": 0}
        startedOriginal = 0
        startedWaifu = 0
        for task, epsId, variant in started:
            job = {"batch": batch, "variant": variant}
            taskId = self._QueueEpubExport(task, epsId, variant, auto=False, overwrite=True,
                                           backParam=job, callBack=self._OnManualEpubBack)
            if taskId:
                batch["total"] += 1
                if variant == VARIANT_WAIFU2X:
                    startedWaifu += 1
                else:
                    startedOriginal += 1
        if batch["total"] <= 0:
            from task.task_epub import TaskEpub
            active = any(TaskEpub().IsKeyActive((str(t.bookId), e, v)) for t, e, v in started)
            if active:
                QtOwner().ShowMsg("EPUB 正在导出中，请稍候")
            else:
                QtOwner().ShowErrOne("EPUB 导出失败：未能创建导出任务")
            return
        QtOwner().ShowMsg("已开始导出 EPUB：原图 {} 章、超分 {} 章".format(startedOriginal, startedWaifu))

    def StartAllEpub(self):
        """顶部“全部导出 EPUB”：按当前表行顺序为所有书补缺导出（已有跳过、不覆盖）。

        - 遍历所有表行（含隐藏筛选行，不按选择集）；
        - eligible 沿用 R3 判定（GetEpubEligibleItems），不含未完成章节；
        - outPath 已存在 → skippedExisting += 1 并跳过；否则 overwrite=False 入队同一 batch；
        - 不触发下载/超分，不修改下载/转换状态。
        """
        self.ResumeEpubExports()
        batch = {"total": 0, "done": 0, "okOriginal": 0, "okWaifu": 0, "failed": 0}
        startedOriginal = 0
        startedWaifu = 0
        skippedExisting = 0
        eligibleCount = 0
        eligibleList = []
        candidates = []
        for row in range(self.tableWidget.rowCount()):
            item = self.tableWidget.item(row, 0)
            if item is None:
                continue
            bookId = item.text()
            task = self.downloadDict.get(bookId)
            if not task:
                continue
            assert isinstance(task, DownloadItem)
            try:
                eligibleItems = self.GetEpubEligibleItems(task)
            except Exception:
                eligibleItems = []
            for epsId, variant in eligibleItems:
                eligibleCount += 1
                eligibleList.append((task, epsId, variant))
                info = task.epsInfo.get(epsId) if getattr(task, "epsInfo", None) else None
                if not info or not info.epsTitle:
                    continue
                outPath = BuildEpubPath(task.savePath, info.epsTitle, epsId, variant,
                                        bookTitle=task.title, bookId=task.bookId)
                if outPath and os.path.isfile(outPath):
                    skippedExisting += 1
                    continue
                candidates.append((task, epsId, variant))
        touched = []
        for task, epsId, variant in candidates:
            job = {"batch": batch, "variant": variant}
            taskId = self._QueueEpubExport(task, epsId, variant, auto=False, overwrite=False,
                                           backParam=job, callBack=self._OnManualEpubBack)
            if taskId:
                batch["total"] += 1
                if variant == VARIANT_WAIFU2X:
                    startedWaifu += 1
                else:
                    startedOriginal += 1
                if task not in touched:
                    touched.append(task)
        for task in touched:
            self.UpdateTableItem(task)
        if batch["total"] > 0:
            msg = "已开始导出 EPUB：原图 {} 章、超分 {} 章".format(startedOriginal, startedWaifu)
            if skippedExisting > 0:
                msg += "（跳过已有 {} 项）".format(skippedExisting)
            QtOwner().ShowMsg(msg)
            return
        if eligibleCount > 0:
            from task.task_epub import TaskEpub
            if any(TaskEpub().IsKeyActive((str(t.bookId), e, v)) for t, e, v in eligibleList):
                QtOwner().ShowMsg("EPUB 正在导出中，请稍候")
                return
        if eligibleCount == 0:
            QtOwner().ShowMsg("没有可导出的已完成章节")
            return
        if skippedExisting == eligibleCount:
            QtOwner().ShowMsg("所有可导出的 EPUB 已存在，无需重复导出")
            return
        QtOwner().ShowErrOne("EPUB 导出失败：未能创建导出任务")

    def PauseAllEpub(self):
        """顶部“暂停导出 EPUB”：暂停状态层（取消排队/在跑检查点）并提示。"""
        self.PauseEpubExports()
        QtOwner().ShowMsg("已暂停导出 EPUB")

    def RetryFailedEpub(self):
        """R12：重试本次运行中导出失败的 EPUB 项（eligible ∩ task.epubFailedKeys）。

        - 先 ResumeEpubExports（暂停中恢复）；
        - 按表格全行顺序遍历（含隐藏行，忽略搜索/筛选），只认本进程内存 failed key；
        - 跳过 TaskEpub().IsKeyActive 的 active key；其余以 overwrite=True、auto=False 的
          手动 job 入队同一 batch（backParam=同一 job dict），成功后由 _FinalizeEpubJob 清 key；
        - 不触发下载/超分，不改 epubFailedKeys；每次调用只提示一次（新提示走 translate）。
        """
        self.ResumeEpubExports()
        # 防御：ResumeEpubExports 被 mock/覆盖时也保证后续 _QueueEpubExport 不重复恢复。
        self._epubPaused = False
        from task.task_epub import TaskEpub
        batch = {"total": 0, "done": 0, "okOriginal": 0, "okWaifu": 0, "failed": 0}
        startedOriginal = 0
        startedWaifu = 0
        activeFailed = False
        touched = []
        for row in range(self.tableWidget.rowCount()):
            item = self.tableWidget.item(row, 0)
            if item is None:
                continue
            bookId = item.text()
            task = self.downloadDict.get(bookId)
            if not task:
                continue
            assert isinstance(task, DownloadItem)
            try:
                retryItems = self.GetEpubRetryItems(task)
            except Exception as es:
                Log.Error(es)
                retryItems = []
            for epsId, variant in retryItems:
                key = (str(task.bookId), epsId, variant)
                try:
                    isActive = TaskEpub().IsKeyActive(key)
                except Exception:
                    isActive = False
                if isActive:
                    activeFailed = True
                    continue
                job = {"batch": batch, "variant": variant}
                taskId = self._QueueEpubExport(task, epsId, variant, auto=False, overwrite=True,
                                               backParam=job, callBack=self._OnManualEpubBack)
                if taskId:
                    batch["total"] += 1
                    if variant == VARIANT_WAIFU2X:
                        startedWaifu += 1
                    else:
                        startedOriginal += 1
                    if task not in touched:
                        touched.append(task)
        for task in touched:
            self.UpdateTableItem(task)
        if batch["total"] > 0:
            QtOwner().ShowMsg(QCoreApplication.translate(
                "DownloadView", "已重试失败 EPUB：原图 {} 章、超分 {} 章", None
            ).format(startedOriginal, startedWaifu))
            return
        if activeFailed:
            QtOwner().ShowMsg(QCoreApplication.translate(
                "DownloadView", "EPUB 正在导出中，请稍候", None))
            return
        QtOwner().ShowMsg(QCoreApplication.translate(
            "DownloadView", "没有需要重试的 EPUB 失败项", None))

    def ClickDownloadEps(self):
        selected = self.tableWidget.selectedIndexes()
        selectRows = set()
        for index in selected:
            selectRows.add(index.row())
        if not selectRows:
            return
        for row in selectRows:
            col = 0
            bookId = self.tableWidget.item(row, col).text()
            task = self.downloadDict.get(bookId)
            if not task:
                continue
            QtOwner().OpenEpsInfo(task.bookId)

        return

    def ClickStart(self):
        selected = self.tableWidget.selectedIndexes()
        selectRows = set()
        for index in selected:
            selectRows.add(index.row())
        if not selectRows:
            return
        canConvert = self._CanConvert()
        autoTipShown = False
        for row in selectRows:
            col = 0
            bookId = self.tableWidget.item(row, col).text()
            task = self.downloadDict.get(bookId)
            if not task:
                continue
            if task.status not in [task.Pause, task.Error]:
                continue
            self.SetNewStatus(task, task.Waiting)

            if Setting.DownloadAuto.value:
                if task.convertStatus not in [task.Pause, task.Error]:
                    continue
                if not canConvert:
                    # R8a：nosr 下下载照常开始，但绝不能把转换置 Waiting（否则 AddError）。
                    if not autoTipShown:
                        self._ShowNoSrTip()
                        autoTipShown = True
                    continue
                self.SetNewCovertStatus(task, task.Waiting)

    def ClickConvertStart(self):
        # R8a：nosr 下“开始转换”入口直接中文提示并返回，不排队、不改状态、不会 AddError。
        if not self._CanConvert():
            self._ShowNoSrTip()
            return
        selected = self.tableWidget.selectedIndexes()
        selectRows = set()
        for index in selected:
            selectRows.add(index.row())
        if not selectRows:
            return
        for row in selectRows:
            col = 0
            bookId = self.tableWidget.item(row, col).text()
            task = self.downloadDict.get(bookId)
            if not task:
                continue
            if task.convertStatus not in [task.Pause, task.Error]:
                continue
            self.SetNewCovertStatus(task, task.Waiting)

    def StartItemConvert(self, task):
        """R8a：nosr 下兜底拦住等待中的转换任务，避免它进入 TaskWaifu2x 报 AddError。

        正常入口已在上方守卫，convertList 不会出现新的 Waiting；这里再兜住
        旧内存残留 / 外部直接塞入 convertList 的情况：改回 Pause 并移出转换队列。
        完整版（CanWaifu2x=True）原样走 DownloadStatus.StartItemConvert。
        """
        if not self._CanConvert():
            Log.Info("nosr 无超分环境，跳过转换任务, bookId:{}".format(getattr(task, "bookId", "")))
            if task.convertStatus == task.Waiting:
                task.convertStatus = task.Pause
                task.convertMsg = ""
                self._SetTaskConvertNone(task)
                self.UpdateTableItem(task)
            return
        return DownloadStatus.StartItemConvert(self, task)

    def DelRecording(self):
        selected = self.tableWidget.selectedIndexes()
        selectRows = set()
        for index in selected:
            selectRows.add(index.row())
        if not selectRows:
            return
        isRun = QMessageBox.information(self, Str.GetStr(Str.Delete), Str.GetStr(Str.ConfirmDeleteRecord), QtWidgets.QMessageBox.Yes|QtWidgets.QMessageBox.No)
        if isRun != QtWidgets.QMessageBox.Yes:
            return

        for row in sorted(selectRows, reverse=True):
            col = 0
            bookId = self.tableWidget.item(row, col).text()
            self.RemoveRecord(bookId)
        self.UpdateTableRow()

    def CopyIdAndTitle(self):
        selected = self.tableWidget.selectedIndexes()
        selectRows = set()
        for index in selected:
            selectRows.add(index.row())
        if not selectRows:
            return
        text = ""
        for row in sorted(selectRows, reverse=True):
            col = 0
            bookId = self.tableWidget.item(row, col).text()
            info = self.downloadDict.get(bookId)
            text += "JM{}-{}\r\n".format(bookId, info.title)
        clipboard = QApplication.clipboard()
        data = text.strip("\r\n")
        clipboard.setText(data)
        QtOwner().ShowMsg(Str.GetStr(Str.CopySuc))
        return

    def DelRecordingAndFile(self):
        isClear = QMessageBox.information(self, Str.GetStr(Str.DeleteRecord), Str.GetStr(Str.ConfirmDeleteRecordAndFile), QtWidgets.QMessageBox.Yes|QtWidgets.QMessageBox.No)
        if isClear != QtWidgets.QMessageBox.Yes:
            return
        selected = self.tableWidget.selectedIndexes()
        selectRows = set()
        for index in selected:
            selectRows.add(index.row())
        if not selectRows:
            return
        try:
            saveRoot = os.path.abspath(os.path.join(Setting.SavePath.value, config.SavePathDir)) if Setting.SavePath.value else ""
            for row in sorted(selectRows, reverse=True):
                col = 0
                bookId = self.tableWidget.item(row, col).text()
                bookInfo = self.downloadDict.get(bookId)
                if not bookInfo:
                    continue
                self.RemoveRecord(bookId)
                if not bookInfo.savePath or not saveRoot:
                    continue
                path = os.path.abspath(os.path.dirname(bookInfo.savePath))
                try:
                    isSafeSubdir = os.path.commonpath([saveRoot, path]) == saveRoot and path != saveRoot
                except ValueError:
                    isSafeSubdir = False
                if isSafeSubdir and os.path.isdir(path):
                    shutil.rmtree(path, True)

        except Exception as es:
            Log.Error(es)
        self.UpdateTableRow()

    def OpenBookInfo(self):
        selected = self.tableWidget.selectedIndexes()
        selectRows = set()
        for index in selected:
            selectRows.add(index.row())
        if len(selectRows) > 1:
            return
        if len(selectRows) <= 0:
            return
        row = list(selectRows)[0]
        col = 0
        bookId = self.tableWidget.item(row, col).text()
        bookName = self.tableWidget.item(row, 2).text()
        if not bookId:
            return
        QtOwner().OpenBookInfo(bookId, bookName)

    def StartAll(self):
        canConvert = self._CanConvert()
        autoTipShown = False
        for row in range(self.tableWidget.rowCount()):
            col = 0
            bookId = self.tableWidget.item(row, col).text()
            task = self.downloadDict.get(bookId)
            if not task:
                continue
            if task.status not in [task.Pause, task.Error]:
                continue
            self.SetNewStatus(task, task.Waiting)
            if Setting.DownloadAuto.value:
                if task.convertStatus not in [task.Pause, task.Error]:
                    continue
                if not canConvert:
                    if not autoTipShown:
                        self._ShowNoSrTip()
                        autoTipShown = True
                    continue
                self.SetNewCovertStatus(task, task.Waiting)

    def StopAll(self):
        for row in range(self.tableWidget.rowCount()):
            col = 0
            bookId = self.tableWidget.item(row, col).text()
            task = self.downloadDict.get(bookId)
            if not task:
                continue
            if task.status in [task.Success]:
                continue
            self.SetNewStatus(task, task.Pause)

    def StartConvertAll(self):
        # R8a：nosr 下“开始转换”按钮（全部）直接中文提示并返回，不排队、不产生 AddError。
        if not self._CanConvert():
            self._ShowNoSrTip()
            return
        for row in range(self.tableWidget.rowCount()):
            col = 0
            bookId = self.tableWidget.item(row, col).text()
            task = self.downloadDict.get(bookId)
            if not task:
                continue
            if task.convertStatus not in [task.Pause, task.Error]:
                continue
            self.SetNewCovertStatus(task, task.Waiting)

    def StopConvertAll(self):
        for row in range(self.tableWidget.rowCount()):
            col = 0
            bookId = self.tableWidget.item(row, col).text()
            task = self.downloadDict.get(bookId)
            if not task:
                continue
            if task.convertStatus in [task.ConvertSuccess]:
                continue
            self.SetNewCovertStatus(task, task.Pause)

    def SetAutoConvert(self):
        # R8a：nosr 下不允许打开“下载自动进行超分”，勾上就撤回并中文提示。
        if not self._CanConvert() and self.radioButton.isChecked():
            self.radioButton.setChecked(False)
            Setting.DownloadAuto.SetValue(0)
            self._ShowNoSrTip()
            return
        Setting.DownloadAuto.SetValue(int(self.radioButton.isChecked()))

    def Sort(self, col):
        order = self.order.get(col, 1)
        if order == 1:
            self.tableWidget.sortItems(col, Qt.AscendingOrder)
            self.order[col] = 0
        else:
            self.tableWidget.sortItems(col, Qt.DescendingOrder)
            self.order[col] = 1
        self.UpdateTableRow()

    def SwitchReDownload(self):
        Setting.IsReDownload.SetValue(int(self.redownloadRadio.isChecked()))

    def SwitchSkipPic(self):
        Setting.IsSkipPic.SetValue(int(self.skipPic.isChecked()))

    # def SwitchWebp2png(self):
    #     Setting.WebpToPng.SetValue(int(self.webp2Png.isChecked()))

    def CheckFailReDownload(self):
        if not Setting.IsReDownload.value:
            return
        reDownload = []
        for download in self.downloadDict.values():
            assert isinstance(download, DownloadItem)
            if download.status == download.Error:
                reDownload.append(download)
        for download in reDownload:
            self.SetNewStatus(download, DownloadItem.Waiting)

    # ---- R12：「只看未完成/失败」筛选（第 4 项）与搜索叠加 --------------------
    def _IsSearchMatch(self, info):
        """R12：搜索匹配（bookId / 标题 / 作者，简繁归一）；空搜索恒匹配。"""
        searchText = getattr(self, "searchText", "") or ""
        if not searchText:
            return True
        try:
            if searchText in str(getattr(info, "bookId", "")):
                return True
            if searchText in Converter('zh-hans').convert(str(getattr(info, "title", "") or "")):
                return True
            if searchText in Converter('zh-hans').convert(str(getattr(info, "author", "") or "")):
                return True
        except Exception:
            return False
        return False

    def _IsEpubUnfinishedOrFailed(self, info):
        """R12：第 4 项判定 —— totalItems>0 且 state 属于未完成/失败集合（none/done 为 False）。"""
        try:
            stats = self.GetEpubStats(info)
        except Exception:
            return False
        if not isinstance(stats, dict):
            return False
        try:
            totalItems = int(stats.get("totalItems") or 0)
        except (TypeError, ValueError):
            totalItems = 0
        return totalItems > 0 and stats.get("state") in self._EPUB_UNFINISHED_STATES

    def _UpdateEpubFilterVisibility(self, info, stats):
        """R12：第 4 项筛选激活时只刷新 info 所在行的 hidden（不重算全表 I/O）。

        由 _UpdateEpubColumns 在已取得 stats 后调用：running/partial → done 立即隐藏；
        重新变回未完成/失败（如新任务）重新显示；搜索不匹配同样隐藏。
        无 comboBox / tableWidget 的轻量 harness 直接跳过。
        """
        try:
            comboBox = getattr(self, "comboBox", None)
            if comboBox is None or comboBox.currentIndex() != 3:
                return
            table = getattr(self, "tableWidget", None)
            if table is None:
                return
            row = getattr(info, "tableRow", None)
            if row is None or row < 0 or row >= table.rowCount():
                return
            if not isinstance(stats, dict):
                stats = {}
            try:
                totalItems = int(stats.get("totalItems") or 0)
            except (TypeError, ValueError):
                totalItems = 0
            visible = (self._IsSearchMatch(info) and totalItems > 0
                       and stats.get("state") in self._EPUB_UNFINISHED_STATES)
            table.setRowHidden(int(row), not visible)
        except Exception as es:
            Log.Error(es)

    def SearchTextChange(self, text):
        self.searchText = Converter('zh-hans').convert(text)
        self.CheckHideItem()

    def CheckHideItem(self, tableItem=None):
        sortId = self.comboBox.currentIndex()
        count = self.tableWidget.rowCount()
        for i in range(count):
            item = self.tableWidget.item(i, 0)
            if item is None:
                continue
            bookId = item.text()
            info = self.downloadDict.get(bookId)
            if info:
                assert isinstance(info, DownloadItem)
                isFind = self._IsSearchMatch(info)

                if sortId == 0:
                    if isFind:
                        self.tableWidget.setRowHidden(i, False)
                    else:
                        self.tableWidget.setRowHidden(i, True)
                elif sortId == 1:
                    if info.status == DownloadItem.Success or not isFind:
                        self.tableWidget.setRowHidden(i, True)
                    else:
                        self.tableWidget.setRowHidden(i, False)
                elif sortId == 2:
                    if info.status == DownloadItem.Success and isFind:
                        self.tableWidget.setRowHidden(i, False)
                    else:
                        self.tableWidget.setRowHidden(i, True)
                elif sortId == 3:
                    if isFind and self._IsEpubUnfinishedOrFailed(info):
                        self.tableWidget.setRowHidden(i, False)
                    else:
                        self.tableWidget.setRowHidden(i, True)
