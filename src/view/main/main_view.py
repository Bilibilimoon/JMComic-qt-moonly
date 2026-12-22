import sys
from functools import partial

from PySide6.QtCore import Qt, QEvent, QPoint, QSize, Signal
from PySide6.QtGui import QIcon, QMouseEvent, QGuiApplication, QFont, QImageReader
from PySide6.QtWidgets import QButtonGroup, QToolButton, QLabel

from component.dialog.loading_dialog import LoadingDialog
from component.dialog.show_close_dialog import ShowCloseDialog
from component.label.gif_label import GifLabel
from component.label.msg_label import MsgLabel
from component.system_tray_icon.my_system_tray_icon import MySystemTrayIcon
from component.widget.main_widget import Main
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


class MainView(Main, QtTaskBase):
    """ 主窗口 """
    WindowsSizeChange = Signal()

    def __init__(self):
        QtOwner().SetOwner(self)
        Main.__init__(self)
        QtTaskBase.__init__(self)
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
        from view.user.author_update_view import AuthorUpdateView
        self.authorUpdateView = AuthorUpdateView()
        self.subStackWidget.addWidget(self.authorUpdateView)
        self.__initWidget()

        # 窗口切换相关
        self.toolButtons = []
        self.toolLabels = []
        self.toolButtonGroup = QButtonGroup()
        self.toolButtonGroup.idClicked.connect(self.SwitchWidgetByIndex)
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
        return self.subStackWidget.subStackList

    @subStackList.setter
    def subStackList(self, value):
        self.subStackWidget.subStackList = value

    def __initWidget(self):
        self.navigationWidget.indexButton.clicked.connect(partial(self.SwitchWidgetAndClear, self.subStackWidget.indexOf(self.indexView)))
        self.navigationWidget.settingButton.clicked.connect(partial(self.SwitchWidgetByIndex, self.subStackWidget.indexOf(self.settingView)))
        self.navigationWidget.searchButton.clicked.connect(partial(self.SwitchWidgetAndClear, self.subStackWidget.indexOf(self.searchView)))
        self.navigationWidget.collectButton.clicked.connect(partial(self.SwitchWidgetAndClear, self.subStackWidget.indexOf(self.favoriteView)))
        self.navigationWidget.authorUpdateButton.clicked.connect(partial(self.SwitchWidgetAndClear, self.subStackWidget.indexOf(self.authorUpdateView)))
        self.navigationWidget.helpButton.clicked.connect(partial(self.SwitchWidgetByIndex, self.subStackWidget.indexOf(self.helpView)))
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

        if Setting.IsUpdate.value:
            self.helpView.InitUpdate()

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
        for toolButton in self.toolButtons:
            self.menuLayout.removeWidget(toolButton)
            toolButton.setParent(None)
        for label in self.toolLabels:
            self.menuLayout.removeWidget(label)
            label.setParent(None)
        self.toolButtons = []
        self.toolLabels = []
        self.subStackList = []
        return

    def UpdateTabBar(self):
        for index, i in enumerate(self.subStackList):
            if index >= len(self.toolButtons):
                button = QToolButton()
                button.setCheckable(True)
                button.setText(self.subStackWidget.widget(i).windowTitle())

                if index == 0:
                    button.setChecked(True)
                else:
                    label = QLabel(">")
                    label.setProperty("role", "breadcrumbSep")
                    self.menuLayout.addWidget(label)
                    self.toolLabels.append(label)

                button.setCursor(Qt.PointingHandCursor)
                self.toolButtonGroup.addButton(button)
                self.toolButtonGroup.setId(button, i)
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
        index = self.subStackWidget.currentIndex()
        if index in self.subStackList:
            subIndex = self.subStackList.index(index)
            if subIndex >= len(self.subStackList) -1:
                return
            self.SwitchWidgetByIndex(self.subStackList[subIndex+1])

    def SwitchWidgetLast(self):
        index = self.subStackWidget.currentIndex()
        if index in self.subStackList:
            subIndex = self.subStackList.index(index)
            if subIndex <= 0:
                return
            self.SwitchWidgetByIndex(self.subStackList[subIndex-1])

    def SwitchWidget(self, widget, **kwargs):
        return self.SwitchWidgetByIndex(self.subStackWidget.indexOf(widget), **kwargs)

    def SwitchWidgetByIndex(self, index, **kwargs):
        if index == self.subStackWidget.currentIndex():
            self.subStackWidget.widget(index).SwitchCurrent(**kwargs)
            return
        if index not in self.subStackList:
            # 需要清除後面的界面
            currrentListIndex = self.subStackList.index(self.subStackWidget.currentIndex())
            subStackList = self.subStackList[:currrentListIndex+1]

            self.ClearTabBar()
            self.subStackList = subStackList
            self.subStackList.append(index)
            self.UpdateTabBar()
        self.subStackWidget.SwitchWidgetByIndex(index, **kwargs)
        # self.toolButtonGroup.id()
        for button in self.toolButtons:
            if self.toolButtonGroup.id(button) == index:
                button.setChecked(True)
                button.setText(self.subStackWidget.widget(index).windowTitle())
        return

    def SwitchWidgetAndClear(self, index):
        self.ClearTabBar()
        self.subStackList = [index]
        kwargs = {"refresh": True}
        self.subStackWidget.SwitchWidgetByIndex(index, **kwargs)
        self.UpdateTabBar()
        return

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
