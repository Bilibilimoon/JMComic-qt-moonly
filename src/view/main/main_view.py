import sys
from functools import partial

from PySide6.QtCore import Qt, QEvent, QPoint, QSize, Signal, QAbstractAnimation
from PySide6.QtGui import QIcon, QMouseEvent, QGuiApplication, QFont, QImageReader
from PySide6.QtWidgets import QButtonGroup, QToolButton, QLabel, QMenu

from component.dialog.loading_dialog import LoadingDialog
from component.dialog.show_close_dialog import ShowCloseDialog
from component.label.gif_label import GifLabel
from component.label.msg_label import MsgLabel
from component.system_tray_icon.my_system_tray_icon import MySystemTrayIcon
from component.widget.main_widget import Main
from component.widget.animation_stack_widget import AnimationEnum
from config import config
from config.setting import Setting
from qt_owner import QtOwner
from server import req, GlobalConfig
from server.server import Server
from task.qt_task import QtTaskBase
from task.task_cache import TaskCache
from task.task_epub import TaskEpub
from task.task_multi import TaskMulti
from task.task_qimage import TaskQImage
from task.task_waifu2x import TaskWaifu2x
from tools.log import Log
from tools.svg_icon import RenderSvgIcon
from view.download.download_dir_view import DownloadDirView
from view.main.navigation_history import NavigationHistory, FORWARD, BACKWARD


class MainView(Main, QtTaskBase):
    """ 主窗口 """
    WindowsSizeChange = Signal()

    def __init__(self):
        QtOwner().SetOwner(self)
        Main.__init__(self)
        QtTaskBase.__init__(self)
        # R13 浏览器式访问历史：尽早初始化（后续 __init__ 与 UpdateTabBar 依赖）
        self._navHistory = NavigationHistory(max_entries=50, max_weight=32 * 1024 * 1024)
        self._widgetEntryId = {}
        self._pendingEntry = None
        self._pendingForce = False
        self.resize(600, 600)
        self.setWindowTitle("JMComic")
        self.setWindowIcon(QIcon(":/png/icon/logo_round.png"))
        # self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_QuitOnClose, True)
        # QtOwner().app.lastWindowClosed.connect(self.LastWindowsClose)
        screens = QGuiApplication.screens()
        # print(screens[0].geometry(), screens[1].geometry())
        if Setting.ScreenIndex.value >= len(screens):
            desktop = QGuiApplication.primaryScreen().geometry()
        else:
            desktop = screens[Setting.ScreenIndex.value].geometry()

        self.adjustSize()
        self.resize(desktop.width() // 4 * 3, desktop.height() // 4 * 3)
        self.move(self.width() // 8+desktop.x(), max(0, desktop.height()-self.height()) // 2+desktop.y())
        print(desktop.size(), self.size())
        self.setAttribute(Qt.WA_StyledBackground, True)

        self.loadingDialog = LoadingDialog(self)
        self.navigationWidget.SetCollapsed(False, animate=False)
        self.navigationWidget.helpButton.click()
        self.subStackWidget.setCurrentIndex(self.subStackWidget.indexOf(self.helpView))
        # 初始 root=帮助页：不 apply，仅让顶栏初始化即有「帮助」且 currentIndex 一致
        self._InitHistoryRoot(self.subStackWidget.indexOf(self.helpView))
        from view.user.author_update_view import AuthorUpdateView
        self.authorUpdateView = AuthorUpdateView()
        self.subStackWidget.addWidget(self.authorUpdateView)
        self.__initWidget()

        # 窗口切换相关
        self.toolButtons = []
        self.toolLabels = []
        self.toolEllipsisButtons = []
        self.toolButtonGroup = QButtonGroup()
        self.toolButtonGroup.idClicked.connect(self._OnHistoryButtonClicked)
        self.menuButton.clicked.connect(self.CheckShowMenu)
        self.menuButton.setCursor(Qt.PointingHandCursor)
        self.menuButton.setIconSize(QSize(18, 18))
        self.headerBar.setAttribute(Qt.WA_StyledBackground, True)
        self.UpdateTabBar()
        self.RefreshTheme()

        # self.subStackWidget.setCurrentIndex(0)


        self.settingView.LoadSetting()
        GlobalConfig.LoadSetting()

        self.searchView.searchTab.hide()
        self.searchView2.bookList.isOpen2 = True
        self.searchView2.searchWidget.hide()
        self.searchView2.cateLabel.hide()
        self.searchView2.monthBox.hide()
        self.searchView2.typeBox.hide()
        self.searchView2.yearBox.hide()
        self.searchView2.isSearch2 = True
        self.myTrayIcon = MySystemTrayIcon()
        self.myTrayIcon.show()
        self._closeDialog = None
        self.totalStackWidget.currentChanged.connect(self.SwitchReadView)
        self.waifu2xToolView.headButton.setVisible(False)
        # R4 MCP：懒加载宿主；缺依赖/初始化异常不应崩应用，设置页保持“未启用”
        self.mcpHost = None
        try:
            from server.mcp.host import McpHost
            self.mcpHost = McpHost(self)
            self.settingView.mcpStatusProvider = self.mcpHost.GetStatusText
            self.settingView.mcpSettingChanged = self.mcpHost.ApplySetting
        except Exception as es:
            Log.Error(es)
        # self.readView.LoadSetting()
        # QApplication.instance().installEventFilter(self)
        # QtOwner().app.paletteChanged.connect(self.CheckPaletteChanged)

    @property
    def isMaxSize(self):
        return QtOwner().isMaxSize

    @isMaxSize.setter
    def isMaxSize(self, v):
        QtOwner().isMaxSize = v

    def BackOldSize(self):
        self.isMaxSize = self.isMaximized()
        return

    def SwitchReadView(self, i):
        ## 备份原来的大小
        if i == 0:
            # windows
            if not sys.platform == "darwin":
                if self.isMaxSize and self.windowState() != Qt.WindowState.WindowMaximized:
                    self.showMaximized()
            # Macos只有全屏和非全屏
        return

    def changeEvent(self, event):
        if event.type() == QEvent.WindowStateChange:
            self.WindowsSizeChange.emit()
        return super(self.__class__, self).changeEvent(event)

    # def eventFilter(self, watched, event) -> bool:
    #     if watched == QtOwner().app:
    #         print(event.type(), event)
    #     return False

    # def event(self, ev):
    #     """Catch system events."""
    #     # print(ev)
    #     if ev.type() == QEvent.ApplicationPaletteChange:  # detect theme switches
    #         pass
    #         # style = interface_style()  # light or dark
    #         # if style is not None:
    #         #     QIcon.setThemeName(style)
    #         # else:
    #         #     QIcon.setThemeName("light")  # fallback
    #     return super().event(ev)
    #
    # def CheckPaletteChanged(self, data):
    #     print(data)

    @property
    def subStackList(self):
        history = getattr(self, "_navHistory", None)
        if history is None:
            return []
        return [entry.widgetIndex for entry in history.entries]

    def __initWidget(self):
        self.navigationWidget.indexButton.clicked.connect(partial(self.SwitchWidgetAndClear, self.subStackWidget.indexOf(self.indexView)))
        self.navigationWidget.settingButton.clicked.connect(partial(self.SwitchWidgetAndClear, self.subStackWidget.indexOf(self.settingView)))
        self.navigationWidget.searchButton.clicked.connect(partial(self.SwitchWidgetAndClear, self.subStackWidget.indexOf(self.searchView)))
        self.navigationWidget.collectButton.clicked.connect(partial(self.SwitchWidgetAndClear, self.subStackWidget.indexOf(self.favoriteView)))
        self.navigationWidget.authorUpdateButton.clicked.connect(partial(self.SwitchWidgetAndClear, self.subStackWidget.indexOf(self.authorUpdateView)))
        self.navigationWidget.helpButton.clicked.connect(partial(self.SwitchWidgetAndClear, self.subStackWidget.indexOf(self.helpView)))
        self.navigationWidget.commentButton.clicked.connect(partial(self.SwitchWidgetAndClear, self.subStackWidget.indexOf(self.allCommentView)))
        self.navigationWidget.waifu2xButton.clicked.connect(partial(self.SwitchWidgetAndClear, self.subStackWidget.indexOf(self.waifu2xToolView)))
        self.navigationWidget.downloadButton.clicked.connect(partial(self.SwitchWidgetAndClear, self.subStackWidget.indexOf(self.downloadView)))
        self.navigationWidget.categoryButton.clicked.connect(partial(self.SwitchWidgetAndClear, self.subStackWidget.indexOf(self.categoryView)))
        self.navigationWidget.myCommentButton.clicked.connect(partial(self.SwitchWidgetAndClear, self.subStackWidget.indexOf(self.myCommentView)))
        self.navigationWidget.historyButton.clicked.connect(partial(self.SwitchWidgetAndClear, self.subStackWidget.indexOf(self.historyView)))
        self.navigationWidget.remoteHistoryButton.clicked.connect(partial(self.SwitchWidgetAndClear, self.subStackWidget.indexOf(self.remoteHistoryView)))
        self.navigationWidget.localReadButton.clicked.connect(partial(self.SwitchWidgetAndClear, self.subStackWidget.indexOf(self.localReadView)))
        self.navigationWidget.localCollectButton.clicked.connect(partial(self.SwitchWidgetAndClear, self.subStackWidget.indexOf(self.localFavoriteView)))
        self.navigationWidget.weekButton.clicked.connect(partial(self.SwitchWidgetAndClear, self.subStackWidget.indexOf(self.weekView)))
        self.navigationWidget.nasButton.clicked.connect(partial(self.SwitchWidgetAndClear, self.subStackWidget.indexOf(self.nasView)))
        self.navigationWidget.batchSrButton.clicked.connect(partial(self.SwitchWidgetAndClear, self.subStackWidget.indexOf(self.batchSrView)))

    def RetranslateUi(self):
        #main folder
        Main.retranslateUi(self, self)
        #category folder
        self.categoryView.retranslateUi(self.categoryView)
        #comment folder
        self.allCommentView.retranslateUi(self.allCommentView)
        self.commentView.retranslateUi(self.commentView)
        self.myCommentView.retranslateUi(self.myCommentView)
        self.subCommentView.retranslateUi(self.subCommentView)
        #download folder
        self.downloadAllView.retranslateUi(self.downloadAllView)
        self.downloadView.retranslateUi(self.downloadView)
        self.downloadSomeView.retranslateUi(self.downloadSomeView)
        #help folder
        self.helpView.retranslateUi(self.helpView)
        #history folder
        self.historyView.retranslateUi(self.historyView)
        self.remoteHistoryView.retranslateUi(self.remoteHistoryView)
        #index folder
        self.indexView.retranslateUi(self.indexView)
        self.weekView.retranslateUi(self.weekView)
        #info folder
        self.bookEpsView.retranslateUi(self.bookEpsView)
        self.bookInfoView.retranslateUi(self.bookInfoView)
        #read folder
        self.readView.retranslateUi(self.readView)
        #search folder
        self.searchView.retranslateUi(self.searchView)
        #setting folder
        self.settingView.retranslateUi(self.settingView)
        #tool folder
        self.waifu2xToolView.retranslateUi(self.waifu2xToolView)
        self.batchSrView.retranslateUi(self.batchSrView)
        #user folder
        self.favoriteView.retranslateUi(self.favoriteView)
        self.localFavoriteView.retranslateUi(self.localFavoriteView)
        self.authorUpdateView.retranslateUi(self.authorUpdateView)
        self.localReadView.retranslateUi(self.localReadView)
        self.localReadAllView.retranslateUi(self.localReadAllView)
        self.localReadEpsView.retranslateUi(self.localReadEpsView)
        #widgets
        self.navigationWidget.retranslateUi(self.navigationWidget)
        self.searchView2.retranslateUi(self.searchView2)
        self.nasView.retranslateUi(self.nasView)
        self.localReadView.retranslateUi(self.localReadView)
        self.bookInfoView.retranslateUi(self.bookInfoView)
        self.loginNewView.retranslateUi(self.loginNewView)

    def Init(self):
        IsCanUse = False
        import os
        self.SwitchWidgetAndClear(self.subStackWidget.indexOf(self.helpView))
        formats = QImageReader.supportedImageFormats()
        # "Lib\site-packages\PySide6\plugins\imageformats"
        QtOwner().allSupportFmt.update([f.data().decode() for f in formats])

        self.helpView.Init()
        self.downloadView.Init()
        self.nasView.Init()
        Server().Init()
        if config.CanWaifu2x:
            from sr_vulkan import sr_vulkan as sr
            stat = sr.init()
            if os.environ.get("PYCHARM_HOSTED") == "1":
                sr.setDebug(True)
            if stat < 0:
                pass
                # QtOwner().ShowMsg(self.tr("未发现支持VULKAN的GPU, Waiuf2x当前为CPU模式, " + ", code:{}".format(str(stat))))
                # CPU 模式，暂时不开放看图下的转换
                # config.IsOpenWaifu = 0
                # self.settingForm.checkBox.setEnabled(False)
                # self.qtReadImg.frame.qtTool.checkBox.setEnabled(False)

            IsCanUse = True
            gpuInfo = sr.getGpuInfo()
            cpuNum = sr.getCpuCoreNum()
            gpuNum = sr.getGpuCoreNum()
            if not gpuInfo:
                gpuInfo = []
            self.settingView.SetGpuInfos(gpuInfo, cpuNum)
            if Setting.ProcThreadNum.GetIndexV()> 0:
                procNum = max(1, Setting.ProcThreadNum.GetIndexV())
                encodeThread = max(1, Setting.ProcThreadNum.GetIndexV())
                decodeThread = max(1, Setting.ProcThreadNum.GetIndexV())
                sr.setThreadNum(decodeThread, encodeThread, procNum)
            # if not gpuInfo or (gpuInfo and config.Encode < 0) or (gpuInfo and config.Encode >= len(gpuInfo)):
            #     config.Encode = 0

            sts = sr.initSet(config.Encode, config.UseCpuNum)
            TaskWaifu2x().Start()

            version = sr.getVersion()
            config.Waifu2xVersion = version
            self.helpView.waifu2x.setText(config.Waifu2xVersion)
            Log.Warn("Waifu2x init:{}, encode:{}, version:{}, code:{}, cpuNum:{}/{}, gpuNum:{}, gpuList:{}".format(
                stat, config.Encode, version, sts, config.UseCpuNum, cpuNum, gpuNum, gpuInfo
            ))
        else:
            if not config.CloseWaifu2x:
                QtOwner().ShowError("Waifu2x Error, " + config.ErrorMsg)
            Log.Warn("Waifu2x Error: " + str(config.ErrorMsg))

        if not IsCanUse:
            self.settingView.readCheckBox.setEnabled(False)
            self.settingView.coverCheckBox.setEnabled(False)
            self.settingView.downAuto.setEnabled(False)
            self.readView.frame.qtTool.checkBox.setEnabled(False)
            Setting.DownloadAuto.SetValue(0)
            Setting.CoverIsOpenWaifu.SetValue(0)
            # self.downloadView.radioButton.setEnabled(False)
            self.waifu2xToolView.checkBox.setEnabled(False)
            self.waifu2xToolView.changeButton.setEnabled(False)
            self.waifu2xToolView.changeButton.setEnabled(False)
            self.waifu2xToolView.modelName.setEnabled(False)
            self.waifu2xToolView.ttaModel.setEnabled(False)
            self.waifu2xToolView.changeButton.setEnabled(False)
            self.waifu2xToolView.SetStatus(False)
            Setting.IsOpenWaifu.SetValue(0)

        # R7：检查更新已彻底禁用——启动时不再检查版本（无论新装还是旧配置）。

        TaskMulti().Start()
        self.searchView.InitWord()
        self.msgLabel = MsgLabel(self)
        self.msgLabel.hide()
        # self.AddHttpTask(req.LoginCheck301Req(), callBack=self.LoginCheckBack)
        # QtReadImgPoolManager().Init()

        if not Setting.SavePath.value or not Setting.IsInitSave.value:
            view = DownloadDirView(self)
            view.closed.connect(self.OpenLoginView)
            view.exec()
        else:
            self.OpenLoginView()

        TaskCache().Init()

        mcpHost = getattr(self, "mcpHost", None)
        if mcpHost is not None:
            try:
                mcpHost.AutoStart()
            except Exception as es:
                Log.Error(es)

    # def LoginCheckBack(self, raw):
    #     self.AddHttpTask(req.LoginPreReq())

    def ClearTabBar(self):
        group = getattr(self, "toolButtonGroup", None)
        for toolButton in getattr(self, "toolButtons", []):
            if group is not None:
                group.removeButton(toolButton)
            self.menuLayout.removeWidget(toolButton)
            toolButton.setParent(None)
            toolButton.deleteLater()
        for label in getattr(self, "toolLabels", []):
            self.menuLayout.removeWidget(label)
            label.setParent(None)
            label.deleteLater()
        for button in getattr(self, "toolEllipsisButtons", []):
            self.menuLayout.removeWidget(button)
            button.setParent(None)
            button.deleteLater()
        self.toolButtons = []
        self.toolLabels = []
        self.toolEllipsisButtons = []
        return

    # ------------------------------------------------------------------
    # R13 访问历史核心（纯转移逻辑；动画与页面重放解耦）
    # ------------------------------------------------------------------
    def _IsStackAnimating(self):
        anim = getattr(self.subStackWidget, "animation", None)
        if anim is None:
            return False
        try:
            return anim.state() == QAbstractAnimation.State.Running
        except Exception:
            return False

    def _SearchRootIndex(self):
        searchView = getattr(self, "searchView", None)
        if searchView is None:
            return -1
        try:
            return self.subStackWidget.indexOf(searchView)
        except Exception:
            return -1

    def _BuildHistoryTitle(self, index, kwargs, widget=None):
        if widget is None:
            widget = self.subStackWidget.widget(index)
        base = widget.windowTitle() if widget is not None else ""
        kwargs = kwargs or {}
        searchView = getattr(self, "searchView", None)
        if widget is not None and widget is searchView and kwargs.get("text"):
            text = str(kwargs.get("text"))
            short = text if len(text) <= 16 else text[:15] + "…"
            return base + ": " + short
        return base

    def _EntryWeight(self, kwargs):
        data = (kwargs or {}).get("data")
        if isinstance(data, (bytes, bytearray)):
            return len(data)
        return 0

    def _CaptureHistoryExtra(self, widget):
        fn = getattr(widget, "CaptureHistoryExtra", None)
        if not callable(fn):
            return {}
        try:
            data = fn()
        except Exception as es:
            Log.Error(es)
            return {}
        if isinstance(data, dict):
            return dict(data)
        return {}

    def _RestoreHistoryExtra(self, entry):
        extra = getattr(entry, "extra", None)
        if not extra:
            return
        widget = self.subStackWidget.widget(entry.widgetIndex)
        if widget is None:
            return
        fn = getattr(widget, "RestoreHistoryExtra", None)
        if not callable(fn):
            return
        try:
            fn(dict(extra))
        except Exception as es:
            Log.Error(es)

    def _MakeEntryData(self, index, kwargs):
        """在 SwitchCurrent 之前抓取 title / extra / weight，返回三元组。"""
        widget = self.subStackWidget.widget(index)
        title = self._BuildHistoryTitle(index, kwargs, widget=widget)
        extra = self._CaptureHistoryExtra(widget) if widget is not None else {}
        weight = self._EntryWeight(kwargs)
        return title, extra, weight

    def _InitHistoryRoot(self, helpIndex):
        """启动时只建立初始 root=帮助页（不 apply，不触发页面刷新）。"""
        if helpIndex is None or helpIndex < 0:
            return None
        entry = self._navHistory.reset(
            helpIndex, {"refresh": True}, self.helpView.windowTitle(), {}, isRoot=True, weight=0)
        self._widgetEntryId[helpIndex] = entry.id
        return entry

    def _GoEntry(self, entry, direction, force=False):
        if entry is None:
            return
        widget = self.subStackWidget.widget(entry.widgetIndex)
        if widget is None:
            return
        if not self._IsStackAnimating() and self.subStackWidget.currentIndex() == entry.widgetIndex:
            # 同一页面（同 index 的另一条目 / 根吸收 / 重载）：直达，不播放滑动动画
            self._pendingEntry = None
            self._pendingForce = False
            self._ApplyEntry(entry, force=force)
            return
        self._pendingEntry = entry
        self._pendingForce = bool(force)
        animationType = AnimationEnum.LeftToRight if direction == FORWARD else AnimationEnum.RightToLeft
        self.subStackWidget.SwitchWidgetByIndex(
            entry.widgetIndex,
            animationType=animationType,
            onFinished=partial(self._OnStackSwitchFinished, entry.id),
            **entry.kwargs)

    def _OnStackSwitchFinished(self, entry_id):
        entry = self._navHistory.find(entry_id)
        pending = self._pendingEntry
        if pending is not None and pending.id == entry_id:
            entry = pending
        force = bool(self._pendingForce)
        self._pendingEntry = None
        self._pendingForce = False
        if entry is None:
            # 动画进行中登出：ResetHistoryForLogout 已重设历史并清空 pending，旧 onFinished 迟到。
            # 若动画最终落在当前 root 的 widget 上，强制补偿应用当前 root，保证页面内容与历史一致。
            cur = self._navHistory.current
            if (pending is None and cur is not None
                    and self.subStackWidget.currentIndex() == cur.widgetIndex):
                self._ApplyEntry(cur, force=True)
            return
        # 用局部 entry：SwitchCurrent 内若发生嵌套导航，不得改掉本次应用对象
        self._ApplyEntry(entry, force=force)

    def _ApplyEntry(self, entry, force=False):
        if entry is None:
            return
        widget = self.subStackWidget.widget(entry.widgetIndex)
        if widget is None:
            return
        if not force and self._widgetEntryId.get(entry.widgetIndex) == entry.id:
            # 该页面状态未变：跳过 SwitchCurrent（保留未变状态/省网络）
            return
        widget.SwitchCurrent(**entry.kwargs)
        self._RestoreHistoryExtra(entry)
        self._widgetEntryId[entry.widgetIndex] = entry.id

    def UpdateTabBar(self):
        self.ClearTabBar()
        entries = self._navHistory.entries
        total = len(entries)
        if total == 0:
            return
        cur = self._navHistory.index
        if cur < 0 or cur >= total:
            cur = total - 1

        # 可见序列：每项为 (entry 的 history 位置, entry) 或 None（省略号）
        visible = []
        if total <= 6:
            visible = list(enumerate(entries))
        else:
            visible.append((0, entries[0]))
            start = max(1, cur - 1)
            end = min(total, start + 4)
            start = max(1, end - 4)
            if start > 1:
                visible.append(None)
            for i in range(start, end):
                visible.append((i, entries[i]))
            if end < total:
                visible.append(None)

        for posInBar, item in enumerate(visible):
            if posInBar > 0:
                label = QLabel(">")
                label.setProperty("role", "breadcrumbSep")
                self.menuLayout.addWidget(label)
                self.toolLabels.append(label)
            if item is None:
                button = QToolButton()
                button.setText("…")
                button.setCursor(Qt.PointingHandCursor)
                button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
                menu = QMenu(button)
                for i, entry in enumerate(entries):
                    action = menu.addAction(entry.title)
                    action.setCheckable(True)
                    action.setChecked(i == cur)
                    action.triggered.connect(partial(self._OnHistoryMenuTriggered, entry.id, action))
                button.setMenu(menu)
                self.menuLayout.addWidget(button)
                self.toolEllipsisButtons.append(button)
                continue
            entryPos, entry = item
            widget = self.subStackWidget.widget(entry.widgetIndex)
            button = QToolButton()
            button.setCheckable(True)
            self.toolButtonGroup.addButton(button)
            self.toolButtonGroup.setId(button, entry.id)
            button.setCursor(Qt.PointingHandCursor)
            full = entry.title or (widget.windowTitle() if widget is not None else "")
            short = button.fontMetrics().elidedText(full, Qt.ElideRight, 112)
            button.setText(short)
            button.setToolTip(full)
            button.setMaximumWidth(160)
            button.setChecked(entryPos == cur)
            self.menuLayout.addWidget(button)
            self.toolButtons.append(button)
        return

    def RefreshTheme(self):
        isDark = Setting.ThemeIndex.autoValue == 1
        iconColor = "#CBD5E1" if isDark else "#475569"
        self.menuButton.setIcon(RenderSvgIcon("sidebar", iconColor, 18))

    def OpenLoginView(self):
        self.navigationWidget.OpenLoginView()
        # 如果以前登录过才弹出登录
        # if Setting.Password.value:
        #     self.navigationWidget.OpenLoginView()
        # else:
        #     self.LoginSucBack()

    def LoginSucBack(self):
        self.SwitchWidgetAndClear(self.subStackWidget.indexOf(self.indexView))

    def ClearAccountViews(self):
        """登出时清掉界面上属于该账号已加载的数据

        只清空界面，不删除磁盘上的任何文件（收藏/历史/下载记录都还在）。
        """
        for name in ("favoriteView", "historyView", "remoteHistoryView",
                     "myCommentView", "allCommentView", "favoriteFoldView"):
            view = getattr(self, name, None)
            if view is None:
                continue
            bookList = getattr(view, "bookList", None)
            if bookList is not None:
                bookList.clear()
            if hasattr(view, "ClearCommentList"):
                view.ClearCommentList()
        favoriteView = getattr(self, "favoriteView", None)
        if favoriteView is not None:
            favoriteView.folderDict.clear()
            favoriteView.ClearFolder()
        return

    def SwitchWidgetNext(self):
        entry = self._navHistory.forward()
        if entry is None:
            return
        self.UpdateTabBar()
        self._GoEntry(entry, FORWARD)

    def SwitchWidgetLast(self):
        entry = self._navHistory.back()
        if entry is None:
            return
        self.UpdateTabBar()
        self._GoEntry(entry, BACKWARD)

    def SwitchWidget(self, widget, **kwargs):
        return self.SwitchWidgetByIndex(self.subStackWidget.indexOf(widget), **kwargs)

    def SwitchWidgetByIndex(self, index, **kwargs):
        """内容内打开（Open* / 旧入口）：按浏览器式历史 push，或同页替换/重放。"""
        if index is None:
            return
        try:
            index = int(index)
        except (TypeError, ValueError):
            return
        if index < 0 or index >= self.subStackWidget.count():
            return
        widget = self.subStackWidget.widget(index)
        if widget is None:
            return
        cur = self._navHistory.current
        if cur is not None and cur.widgetIndex == index:
            # a) root 吸收：侧栏搜索 root 上第一次提交关键词，直接替换这一格
            if cur.isRoot and index == self._SearchRootIndex() and kwargs.get("text") is not None:
                title, extra, weight = self._MakeEntryData(index, kwargs)
                # 在搜索 root 上输入新词 = 新发起一次搜索导航：丢弃旧 Forward（后退后再开新页语义）
                self._navHistory.truncate_forward()
                entry = self._navHistory.replace_current(
                    kwargs=dict(kwargs), title=title, extra=extra, isRoot=False, weight=weight)
                self.UpdateTabBar()
                self._GoEntry(entry, FORWARD, force=True)
                return entry
            # b) 同条目同参数再次打开：不新增条目，force 重放（保持旧重载行为）
            if kwargs == cur.kwargs:
                self._GoEntry(cur, FORWARD, force=True)
                return cur
            # c) 同 widget 不同参数（非 root 吸收）：继续走 push
        # push：先在 SwitchCurrent 之前抓 title/extra/weight，再截断 Forward
        title, extra, weight = self._MakeEntryData(index, kwargs)
        entry = self._navHistory.push(index, dict(kwargs), title, extra, isRoot=False, weight=weight)
        self.UpdateTabBar()
        self._GoEntry(entry, FORWARD)
        return entry

    def SwitchWidgetAndClear(self, index):
        """侧栏 / Init / 登录成功：作为新起点 root，清空历史并强制刷新。"""
        if index is None:
            return
        try:
            index = int(index)
        except (TypeError, ValueError):
            return
        if index < 0 or index >= self.subStackWidget.count():
            return
        widget = self.subStackWidget.widget(index)
        if widget is None:
            return
        title, extra, weight = self._MakeEntryData(index, {"refresh": True})
        entry = self._navHistory.reset(index, {"refresh": True}, title, extra, isRoot=True, weight=weight)
        self.UpdateTabBar()
        self._GoEntry(entry, FORWARD, force=True)
        return entry

    def _OnHistoryButtonClicked(self, entry_id):
        """顶栏面包屑 / QButtonGroup.idClicked：按 entry.id 跳转，不截断 Forward。"""
        pos = self._navHistory.position_of(entry_id)
        if pos < 0 or pos == self._navHistory.index:
            return
        old = self._navHistory.index
        entry = self._navHistory.go(pos)
        if entry is None:
            return
        self.UpdateTabBar()
        self._GoEntry(entry, FORWARD if pos > old else BACKWARD)

    def _OnHistoryMenuTriggered(self, entry_id, action=None, *_args):
        """QMenu 历史项：当前项 no-op（并恢复被 QAction.trigger 自动翻转的勾选），其余照面包屑跳转。"""
        pos = self._navHistory.position_of(entry_id)
        if pos >= 0 and pos == self._navHistory.index:
            # QAction(checkable) 在 trigger 时会自动翻转 checked；当前项不重建菜单，必须显式恢复。
            if action is not None and hasattr(action, "setChecked"):
                action.setChecked(True)
            return
        self._OnHistoryButtonClicked(entry_id)

    def ResetHistoryForLogout(self):
        """登出：以当前页为新起点清掉之前历史；不 SwitchCurrent（内容已被登出清空）。"""
        history = getattr(self, "_navHistory", None)
        if history is None:
            return
        cur = history.current
        if cur is None:
            return
        entry = history.reset(
            cur.widgetIndex, dict(cur.kwargs), title=cur.title,
            extra=dict(cur.extra), isRoot=True, weight=cur.weight)
        # 动画中登出先不写 mapping：未被抢占时由旧 onFinished 的补偿
        # _ApplyEntry(new_root, force=True) 在应用成功后写；若旧回调被之后的导航
        # latest-wins 抢占而不会补偿，则 mapping 保留旧值，之后 Back 回 root 时
        # 会因 mapping != root.id 而重放 root，避免页面停在旧内容（L2）。
        if not self._IsStackAnimating():
            self._widgetEntryId[cur.widgetIndex] = entry.id
        self._pendingEntry = None
        self._pendingForce = False
        self.UpdateTabBar()
        return entry

    # def resizeEvent(self, e):
    #     super().resizeEvent(e)
    #     self.adjustWidgetGeometry()

    # def LastWindowsClose(self):
    #     self.window().close()
    #     return

    def _ShouldAskClose(self):
        """关闭主窗口时是否先弹窗询问。

        CloseAskOnClose 是唯一的询问开关（默认 1）：在弹窗中勾选“不再询问”会把它置 0，
        设置页“关闭窗口时先询问”同步显示为未勾选，重新勾选即可恢复询问；
        为 0 时不弹窗，直接按 ShowCloseType 执行（0=退出，1=最小化到系统托盘）。
        """
        return bool(Setting.CloseAskOnClose.value)

    def _ShowCloseDialog(self):
        """弹出关闭询问框；已有一个打开时只置前，避免重复弹窗。"""
        # 复用同一个选择框实例（关闭只是 hide，不 deleteLater）：避免重复创建/泄漏，
        # 也保证外部持有的对话框引用在关闭后仍可安全读取可见状态。
        dlg = getattr(self, "_closeDialog", None)
        if dlg is not None:
            try:
                if dlg.isVisible():
                    dlg.raise_()
                    dlg.activateWindow()
                    return
                dlg.LoadSetting()
                dlg.show()
                dlg.raise_()
                dlg.activateWindow()
                return
            except RuntimeError:
                self._closeDialog = None
        dlg = ShowCloseDialog(self)
        dlg.closed.connect(self._OnCloseDialogClosed)
        self._closeDialog = dlg
        dlg.LoadSetting()
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _OnCloseDialogClosed(self, *_):
        # 选择框关闭（确定/取消/Esc/系统关闭）后保留实例供下次复用；不改任何设置。
        return

    def _CloseActiveCloseDialog(self):
        dlg = getattr(self, "_closeDialog", None)
        if dlg is not None:
            try:
                dlg.close()
            except RuntimeError:
                self._closeDialog = None

    def MinimizeToTray(self):
        """关闭主窗口时选择“最小化到系统托盘”：只隐藏主窗口，不退出应用。

        保留托盘图标并关闭“最后一个窗口关闭即退出”，MCP 服务与下载/超分/EPUB 等
        后台任务继续运行；托盘单击/双击或菜单“显示主界面”可恢复主窗口并置前。
        """
        app = QtOwner().app
        app.setQuitOnLastWindowClosed(False)
        tray = getattr(self, "myTrayIcon", None)
        if tray is not None:
            tray.show()
        # 若关闭确认框正打开（如从托盘菜单点“最小化”），先关闭它，避免主窗口已隐藏而弹窗滞留屏幕；
        # 仅关闭弹窗，不写设置（未保存的选择作废，下次点 X 按已保存设置重新回填）。
        self._CloseActiveCloseDialog()
        self.hide()

    def _ExitMainWindow(self, a0=None):
        """真正退出：恢复“最后窗口关闭即退出”、移除托盘图标、关闭主窗口并退出事件循环。

        app.exec() 返回后由 start.py 调 main.Close() 停止 MCP/线程/服务器并退出进程。
        """
        app = QtOwner().app
        app.setQuitOnLastWindowClosed(True)
        self._CloseActiveCloseDialog()
        tray = getattr(self, "myTrayIcon", None)
        if tray is not None:
            tray.hide()
        if a0 is not None:
            super().closeEvent(a0)
            self.GetExitScreen()
            a0.accept()
        else:
            # 已隐藏到托盘时窗口不在屏幕上：直接隐藏并退出事件循环
            self.hide()
        app.quit()

    def ExitFromTray(self):
        """托盘菜单“退出”：绕过关闭询问与阅读器特例，直接退出。"""
        QtOwner().closeType = 3
        self._CloseActiveCloseDialog()
        if self.isVisible():
            self.close()
            return
        self._ExitMainWindow(None)

    def closeEvent(self, a0) -> None:
        closeType = QtOwner().closeType
        if closeType != 1:
            # 关闭弹窗里选择“退出”(2) 或托盘菜单“退出”(3)：绕过询问直接退出
            self._ExitMainWindow(a0)
            return

        if self.totalStackWidget.currentIndex() == 1:
            # 阅读器子页：只关闭阅读器，不弹关闭询问
            self.readView.Close()
            a0.ignore()
            return

        if not self.isHidden():
            if self._ShouldAskClose():
                self._ShowCloseDialog()
                a0.ignore()
                return
            if int(Setting.ShowCloseType.value) == 1:
                self.MinimizeToTray()
                a0.ignore()
                return

        self._ExitMainWindow(a0)

    def GetExitScreen(self):
        screens = QGuiApplication.screens()
        # print(self.pos())
        # for screen in screens:
        #     print(screen.geometry())
        screen = QGuiApplication.screenAt(self.pos()+QPoint(self.width()//2, self.height()//2))
        if screen in screens:
            index = screens.index(screen)
            Setting.ScreenIndex.SetValue(index)
            Log.Info("Exit screen index:{}".format(str(index)))

    def CheckShowMenu(self):
        self.navigationWidget.ToggleCollapsed()
        return

    def keyReleaseEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            self.SwitchWidgetLast()
        return super(self.__class__, self).keyReleaseEvent(event)

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.ForwardButton:
            self.SwitchWidgetNext()
        elif event.button() == Qt.BackButton:
            self.SwitchWidgetLast()
        self.searchView.lineEdit.CheckClick(event.pos())
        return super(self.__class__, self).mousePressEvent(event)
    #
    # def changeEvent(self, ev):
    #     if sys.platform == 'darwin':
    #         OSX_LIGHT_MODE = 236
    #         OSX_DARK_MODE = 50
    #         if ev.type() == QEvent.PaletteChange:
    #             bg = self.palette().color(QPalette.Active, QPalette.Window)
    #             if bg.lightness() == OSX_LIGHT_MODE:
    #                 print("MacOS light theme")
    #                 return
    #             elif bg.lightness() == OSX_DARK_MODE:
    #                 print("MacOS dark theme")
    #                 return
    #     return super(self.__class__, self).changeEvent(ev)

    def nativeEvent(self, eventType, message):
        # print(eventType, message)
        if eventType == "windows_generic_MSG":
            try:
                from ctypes.wintypes import POINT
                import ctypes.wintypes
            except Exception as es:
                return super(self.__class__, self).nativeEvent(eventType, message)

            msg = ctypes.wintypes.MSG.from_address(message.__int__())
            # print(msg.message, self.GetWinSysColor())
            if msg.message == 26 and Setting.ThemeIndex.value == 0:
                self.settingView.SetTheme()

        return super(self.__class__, self).nativeEvent(eventType, message)

    def Close(self):
        # R4 MCP：先停宿主（先关 bridge 让挂起调用立即失败，再停 HTTP），必须早于 Server().Stop()
        mcpHost = getattr(self, "mcpHost", None)
        if mcpHost is not None:
            try:
                mcpHost.Stop()
            except Exception as es:
                Log.Error(es)
        # TODO 停止所有的定时器以及线程
        self.loadingDialog.close()
        self.downloadView.Close()
        self.nasView.Close()
        self.searchView.Stop()
        self.readView.Stop()
        self.batchSrView.Stop()
        self.navigationWidget.Stop()
        TaskWaifu2x().Stop()
        TaskQImage().Stop()
        TaskEpub().Stop()
        # QtReadImgPoolManager().Stop()
        # TaskDownload().Stop()
        TaskMulti().Stop()
        Server().Stop()
        # QtTask().Stop()

    def OnNewConnection(self):
        socket = QtOwner().localServer.nextPendingConnection()
        socket.readyRead.connect(self.OnReadConnection)
        return

    def OnReadConnection(self):
        conn = self.sender()
        if not conn:
            return
        data = conn.readAll()
        if data == b"restart":
            self.show()
            self.showNormal()
