import os
from functools import partial

from PySide6 import QtWidgets
from PySide6.QtCore import Signal
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QFileDialog, QHeaderView, QAbstractItemView, QWidget, QMessageBox

from component.dialog.base_mask_dialog import BaseMaskDialog
from config import config
from config.setting import Setting
from interface.ui_download_some import Ui_DownloadSome
from qt_owner import QtOwner
from task.qt_task import QtTaskBase
from tools.str import Str
from server import req, Status
from tools.log import Log
import re
from tools.book import BookMgr
from view.download.download_some_edit_view import DownloadSomeEditView
from view.download.download_some_output_view import DownloadSomeOutputView
from PySide6.QtWidgets import QHeaderView, QAbstractItemView, QMenu, QTableWidgetItem
from PySide6.QtCore import Qt, QTimer, QUrl


# 获取信息失败后的重试间隔基准（毫秒）：第 n 次重试前等待 n * 基准，即 1s、2s、3s……
# 测试可临时改小该值；生产默认必须是 1000。
INFO_RETRY_INTERVAL_STEP_MS = 1000
# “获取信息失败重试次数”设置项的合法范围（对应 Setting.GetInfoRetryCount）
INFO_RETRY_MIN = 0
INFO_RETRY_MAX = 10
INFO_RETRY_DEFAULT = 2
# 确定性失败，重试没有意义：未找到书籍 / 空白章节 / 离线模式
INFO_NO_RETRY_STATUS = (Str.NotFoundBook, Str.SpaceEps, Str.OfflineModel)


class SomeItem:
    def __init__(self) -> None:
        self.bookId = ""
        self.title = ""
        self.rowCount = 0
        self.st = 0
        self.epsLen = 0
        self.retrying = False   # 重试等待/进行中：状态列显示“正在重试 (r/max)”
        self.retryRound = 0     # 当前重试轮次（1 起）
        self.retryMax = 0       # 本次任务允许的最大重试轮数


class DownloadSomeView(QWidget, Ui_DownloadSome, QtTaskBase):
    def __init__(self):
        super(self.__class__, self).__init__()
        Ui_DownloadSome.__init__(self)
        QtTaskBase.__init__(self)

        self.setupUi(self)
        self.inputButton.clicked.connect(self.OpenEdit)
        self.outputButton.clicked.connect(self.OutputJMIndices)
        self.loadInfoButton.clicked.connect(self.Start)
        self.cleanButton.clicked.connect(self.Clean)
        self.downButton.clicked.connect(self.Download)
        
        self.allBookInfo = {}  # bookId: SomeItem
        self.loadingBook = []
        self.completeNum = 0
        self.completeBook = []
        self.order = {}
        # 自动重试状态：_loadSeq 为批次令牌，Start/Clean/SwitchCurrent 递增使旧回调与旧定时器失效
        self._loadSeq = 0
        self._retryMax = 0
        self._retryRound = 0
        self._retryPending = []    # 本轮可重试失败、等待重试决策的 bookId
        self._roundPending = 0     # 本轮已发出、尚未收到回调的请求数
        self._inflight = set()     # 本轮在途请求的 bookId
        self._retryTimerToken = -1
        self._retryTimer = QTimer(self)
        self._retryTimer.setSingleShot(True)
        self._retryTimer.timeout.connect(self._OnRetryTimeout)
        self.tableWidget.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tableWidget.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tableWidget.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tableWidget.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        # self.tableWidget.horizontalHeader().setMinimumSectionSize(120)
        self.tableWidget.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        # self.tableWidget.setColumnWidth(0, 40)
        print(self.width())
        self.tableWidget.setColumnWidth(1, 300)
        self.tableWidget.setColumnWidth(2, 100)
        self.tableWidget.customContextMenuRequested.connect(self.SelectMenu)
        self.tableWidget.doubleClicked.connect(self.OpenBookInfo)
        self.tableWidget.horizontalHeader().sectionClicked.connect(self.Sort)

        self.nasButton.clicked.connect(self.ShowMenu)

    def SwitchCurrent(self, **kwargs):
        refresh = kwargs.get("refresh")
        bookList = kwargs.get("bookList")
        if bookList:
            self.Clean()
            self.AddBookInfo(bookList)
        pass

    def SetEnable(self, enable):
        self.inputButton.setEnabled(enable)
        self.outputButton.setEnabled(enable)
        self.loadInfoButton.setEnabled(enable)
        self.downButton.setEnabled(enable)
        self.nasButton.setEnabled(enable)
        self.cleanButton.setEnabled(enable)
    
    def OpenEdit(self):
        view = DownloadSomeEditView(QtOwner().owner)
        view.SaveLogin.connect(self.AddBookInfo)
        view.show()

    def OutputJMIndices(self):
        self.outputView = DownloadSomeOutputView(QtOwner().owner)
        self.outputView.SwitchSignal.connect(self.ShowOutputJMInfo)
        self.ShowOutputJMInfo(self.outputView.mode)
        self.outputView.show()

    def ShowOutputJMInfo(self, *args, **kwargs):
        mode = self.outputView.mode
        jm_infos = []
        count = self.tableWidget.rowCount()
        for i in range(count):
            bookId = str(self.tableWidget.item(i, 0).text())
            info = self.allBookInfo.get(bookId)
            if not info:
                continue
            if mode == 0:
                msg = f"{bookId}"
            elif mode == 1:
                msg = f"jm{bookId}"
            elif mode == 2:
                msg = f"{bookId}\t\t{info.title}"
            elif mode == 3:
                msg = f"jm{bookId}\t\t{info.title}"
            else:
                raise ValueError(f"ShowOutputJMInfo get wrong mode: {mode}")
            jm_infos.append(msg)
        self.outputView.textEdit.setText("\n".join(jm_infos))
    
    def UpdateTable(self, bookId):
        bookId = str(bookId)
        if bookId not in self.allBookInfo:
            return
        item = self.allBookInfo.get(bookId)
        rowCount = item.rowCount
        title = item.title
        epsLen = item.epsLen
        st = item.st
        
        self.tableWidget.setItem(rowCount, 0, QTableWidgetItem(str(bookId)))
        self.tableWidget.setItem(rowCount, 1, QTableWidgetItem(str(title)))
        if not epsLen:
            epsLen = ""
        self.tableWidget.setItem(rowCount, 2, QTableWidgetItem(str(epsLen)))
        if item.retrying:
            retryWord = Str.GetStr(Str.Resetting) or "正在重试"
            stText = "{} ({}/{})".format(retryWord, item.retryRound, item.retryMax)
        else:
            stText = str(Str.GetStr(st))
        self.tableWidget.setItem(rowCount, 3, QTableWidgetItem(stText))
        pass
    
    def AddTable(self, bookId):
        bookId = str(bookId)
        if bookId not in self.allBookInfo:
            rowCont = self.tableWidget.rowCount()
            item = SomeItem()
            item.bookId = bookId
            item.rowCount = rowCont
            self.allBookInfo[bookId] = item
            self.tableWidget.insertRow(rowCont)
            self.UpdateTable(bookId)
        else:
            self.UpdateTable(bookId)
            
    def AddBookInfo(self, addBookList):
        for k in list(set(str(b) for b in addBookList)):
            self.AddTable(k)
        self.UpdateTotalLabel()
        return
    
    def Start(self):
        self._CancelLoadTasks()
        self._retryMax = self._GetRetryLimit()
        self.SetEnable(False)
        for v in self.allBookInfo.values():
            v.retrying = False
            v.retryRound = 0
            v.retryMax = 0
            self.UpdateTable(v.bookId)
        self.UpdateTotalLabel()
        for v in self.allBookInfo.values():
            if v.epsLen <= 0:
                self.loadingBook.append(v.bookId)
                self.completeNum += 1
        if self.completeNum <= 0:
            # 没有需要获取信息的书：立即恢复空闲态
            self.SetEnable(True)
            self.UpdateTotalLabel()
            return
        self.StartGetBookInfo()
        self.StartGetBookInfo()
        self.StartGetBookInfo()
        return
    
    def Clean(self):
        self._CancelLoadTasks()
        self.SetEnable(True)
        for i in range(self.tableWidget.rowCount(), 0, -1):
            self.tableWidget.removeRow(i-1)
        self.allBookInfo.clear()
        self.UpdateTotalLabel()
        pass
    
    def _GetRetryLimit(self):
        """读取设置的重试轮数并夹在 0..10；读取异常回退默认 2。"""
        try:
            value = int(Setting.GetInfoRetryCount.value)
        except Exception:
            value = INFO_RETRY_DEFAULT
        return max(INFO_RETRY_MIN, min(INFO_RETRY_MAX, value))

    @staticmethod
    def _IsRetryableStatus(st):
        return st not in INFO_NO_RETRY_STATUS

    def _CancelLoadTasks(self):
        """停止定时器并使当前批次在途回调失效，清空加载记账（供 Start/Clean 复用）。"""
        self._loadSeq += 1
        self._retryTimer.stop()
        self._retryTimerToken = -1
        self.loadingBook = []
        self.completeBook = []
        self._retryPending = []
        self._inflight = set()
        self._roundPending = 0
        self._retryRound = 0
        self.completeNum = 0

    def _StartRetryTimer(self, delayMs):
        self._retryTimerToken = self._loadSeq
        self._retryTimer.start(delayMs)

    def _OnRetryTimeout(self):
        if self._retryTimerToken != self._loadSeq:
            return
        self._retryTimerToken = -1
        if not self._retryPending:
            self._OnRoundDrained()
            return
        # 只把上一轮失败的号码重新入队，保持 3 并发
        self.loadingBook = list(self._retryPending)
        self._retryPending = []
        self._inflight = set()
        self._roundPending = 0
        self.StartGetBookInfo()
        self.StartGetBookInfo()
        self.StartGetBookInfo()
        return

    def _OnRoundDrained(self):
        """本轮全部请求已有结果（loadingBook 空、_roundPending 0）后：安排下一轮或收尾。"""
        if self._roundPending > 0 or self.loadingBook or self._retryTimer.isActive():
            return
        if self._retryPending:
            if self._retryRound < self._retryMax:
                self._retryRound += 1
                for bookId in self._retryPending:
                    item = self.allBookInfo.get(bookId)
                    if item:
                        item.retrying = True
                        item.retryRound = self._retryRound
                        item.retryMax = self._retryMax
                        self.UpdateTable(bookId)
                # 第 n 次重试前等待 n * 基准（默认 1s、2s、3s……）
                self._StartRetryTimer(INFO_RETRY_INTERVAL_STEP_MS * self._retryRound)
                return
            # 重试轮次耗尽：失败项进入终态，恢复显示最后错误
            for bookId in self._retryPending:
                item = self.allBookInfo.get(bookId)
                if item:
                    item.retrying = False
                    self.completeNum = max(0, self.completeNum - 1)
                    self.UpdateTable(bookId)
            self._retryPending = []
        if self._roundPending <= 0 and not self.loadingBook and not self._retryPending:
            if self.completeNum != 0:
                Log.Warn("DownloadSomeView completeNum mismatch on finish, reset to 0: {}".format(self.completeNum))
            self.completeNum = 0
            self.UpdateTotalLabel()
            self.SetEnable(True)

    def StartGetBookInfo(self):
        if self.completeNum <= 0 and self._roundPending <= 0 and not self.loadingBook and not self._retryPending:
            self.SetEnable(True)
            self.UpdateTotalLabel()
            return
        if not self.loadingBook:
            self._OnRoundDrained()
            return

        bookId = self.loadingBook.pop(0)
        item = self.allBookInfo.get(bookId)
        if not item:
            self.StartGetBookInfo()
            return
        info = BookMgr().GetBook(bookId)
        if info and info.pageInfo.epsInfo:
            item.st = Str.Ok
            item.title = info.baseInfo.title
            item.epsLen = len(info.pageInfo.epsInfo)
            item.retrying = False
            self.completeNum = max(0, self.completeNum - 1)
            self.UpdateTable(bookId)
            self.UpdateTotalLabel()
            self.StartGetBookInfo()
            return
        self._inflight.add(bookId)
        self._roundPending += 1
        # 用 partial 固定批次令牌：Clean/SwitchCurrent/重新 Start 后旧回调会被丢弃；backParam 仍为 bookId
        self.AddHttpTask(req.GetBookInfoReq2(bookId), partial(self.OpenBookBack, token=self._loadSeq), bookId)
        pass
    
    def OpenBookBack(self, raw, bookId, token=None):
        # 向后兼容直接调用 OpenBookBack(raw, (bookId, token)) 的形式
        if isinstance(bookId, (tuple, list)) and len(bookId) == 2:
            bookId, token = bookId
        if token is not None and token != self._loadSeq:
            # 旧批次 / Clean / SwitchCurrent / 重新 Start 之后的迟到回调：直接丢弃
            return
        bookId = str(bookId)
        if bookId not in self._inflight:
            # 非当前在途请求（重复回调或旧回调）直接丢弃，避免重复扣减
            return
        settled = False
        try:
            st = raw.get("st") if isinstance(raw, dict) else None
            if not isinstance(st, int):
                # 响应缺少合法 st：按解析失败处理，避免 completeNum 永不归零
                st = Str.ParseError
            item = self.allBookInfo.get(bookId)
            if not item:
                self._inflight.discard(bookId)
                self._roundPending = max(0, self._roundPending - 1)
                settled = True
                return
            if st == Status.Ok:
                info = BookMgr().GetBook(bookId)
                if not info:
                    st = Str.NotFoundBook
                elif not info.pageInfo.epsInfo:
                    st = Str.SpaceEps
                else:
                    self._inflight.discard(bookId)
                    self._roundPending = max(0, self._roundPending - 1)
                    item.st = Str.Ok
                    item.title = info.baseInfo.title
                    item.epsLen = len(info.pageInfo.epsInfo)
                    item.retrying = False
                    item.retryRound = 0
                    self.completeNum = max(0, self.completeNum - 1)
                    self.UpdateTable(bookId)
                    self.UpdateTotalLabel()
                    settled = True
                    return
            # 失败（或 Ok 但书目数据缺失 → NotFoundBook/SpaceEps）
            self._inflight.discard(bookId)
            self._roundPending = max(0, self._roundPending - 1)
            item.st = st
            if self._IsRetryableStatus(st):
                # 临时性失败：先记入本轮待重试，只有终态才扣 completeNum
                self._retryPending.append(bookId)
                if self._retryRound < self._retryMax:
                    item.retrying = True
                    item.retryRound = self._retryRound if self._retryRound > 0 else 1
                    item.retryMax = self._retryMax
                else:
                    item.retrying = False
            else:
                item.retrying = False
                self.completeNum = max(0, self.completeNum - 1)
            self.UpdateTable(bookId)
            settled = True
        except Exception as es:
            Log.Error(es)
            if not settled and bookId in self._inflight:
                self._inflight.discard(bookId)
                self._roundPending = max(0, self._roundPending - 1)
                item = self.allBookInfo.get(bookId)
                if item is not None:
                    item.st = Str.ParseError
                    item.retrying = False
                    self.completeNum = max(0, self.completeNum - 1)
                    try:
                        self.UpdateTable(bookId)
                    except Exception:
                        pass
        finally:
            if token is None or token == self._loadSeq:
                try:
                    self.StartGetBookInfo()
                except Exception as es:
                    Log.Error(es)
        return

    def SelectMenu(self, pos):
        pass
    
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
        bookName = self.tableWidget.item(row, 1).text()
        if not bookId:
            return
        QtOwner().OpenBookInfo(bookId, bookName)
    
    def Sort(self, col):
        order = self.order.get(col, 1)
        if order == 1:
            self.tableWidget.sortItems(col, Qt.AscendingOrder)
            self.order[col] = 0
        else:
            self.tableWidget.sortItems(col, Qt.DescendingOrder)
            self.order[col] = 1
        self.UpdateTableRow()
            
    def UpdateTableRow(self):
        count = self.tableWidget.rowCount()
        for i in range(count):
            bookId = str(self.tableWidget.item(i, 0).text())
            info = self.allBookInfo.get(bookId)
            if info:
                info.rowCount = i

    def UpdateTotalLabel(self):
        suc = 0
        total = 0
        for v in self.allBookInfo.values():
            if v.epsLen > 0:
                suc += 1
            total += 1
        self.totalLabel.setText("({}/{})".format(suc, total))
        return

    def Download(self):
        suc = 0
        for v in self.allBookInfo.values():
            if v.epsLen > 0:
                suc += 1
        if suc <= 0:
            return
        isDownload = QMessageBox.information(self, Str.GetStr(Str.Download), Str.GetStr(Str.ConfirmDownloadBooks).format(suc), QtWidgets.QMessageBox.Yes|QtWidgets.QMessageBox.No)
        if isDownload != QtWidgets.QMessageBox.Yes:
            return
        for v in self.allBookInfo.values():
            if v.epsLen > 0:
                bookInfo = BookMgr().GetBook(v.bookId)
                if not bookInfo:
                    continue
                epsIds = list(bookInfo.pageInfo.epsInfo.keys())
                QtOwner().downloadView.AddDownload(v.bookId, epsIds)
        QtOwner().ShowMsg(Str.GetStr(Str.AddDownload))
        pass

    def ShowMenu(self):
        toolMenu = QMenu(self.nasButton)
        toolMenu.clear()
        nasDict = QtOwner().owner.nasView.nasDict
        action = toolMenu.addAction(Str.GetStr(Str.NetNas))
        action.setEnabled(False)

        if not nasDict:
            action = toolMenu.addAction(Str.GetStr(Str.CvSpace))
            action.setEnabled(False)
        else:
            for k, v in nasDict.items():
                action = toolMenu.addAction(v.showTitle)
                action.triggered.connect(partial(self.AddNas, k))
        toolMenu.exec(QCursor().pos())

    def AddNas(self, nasId):
        suc = 0
        for v in self.allBookInfo.values():
            if v.epsLen > 0:
                suc += 1
        if suc <= 0:
            return

        nasDict = QtOwner().owner.nasView.nasDict
        nasInfo = nasDict.get(nasId)
        if not nasInfo:
            return
        nasTitle = nasInfo.showTitle
        isDownload = QMessageBox.information(self, Str.GetStr(Str.Upload), Str.GetStr(Str.ConfirmUploadBooksTo).format(suc, nasTitle), QtWidgets.QMessageBox.Yes|QtWidgets.QMessageBox.No)
        if isDownload != QtWidgets.QMessageBox.Yes:
            return
        for v in self.allBookInfo.values():
            if v.epsLen > 0:
                bookInfo = BookMgr().GetBook(v.bookId)
                if not bookInfo:
                    continue
                QtOwner().nasView.AddNasUploadCache(nasId, v.bookId)
        QtOwner().ShowMsg(Str.GetStr(Str.CvAddUpload))
        pass

    def mousePressEvent(self, event):
        if event.button() == Qt.ForwardButton:
            event.ignore()
        elif event.button() == Qt.BackButton:
            event.ignore()
        return super(self.__class__, self).mousePressEvent(event)
