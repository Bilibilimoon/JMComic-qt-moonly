from PySide6.QtGui import QIcon, QAction
from PySide6.QtWidgets import QSystemTrayIcon, QMenu

from qt_owner import QtOwner
from tools.str import Str


class MySystemTrayIcon(QSystemTrayIcon):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.count = 0
        self.setIcon(QIcon(":/png/icon/logo_round.png"))
        self.setToolTip("JMComic")
        self.menu = QMenu()
        mainUi = QAction(Str.GetStr(Str.MainUi), self)
        mainUi.triggered.connect(self.ShowMainUi)

        showMin = QAction(Str.GetStr(Str.ShowMin), self)
        showMin.triggered.connect(self.ShowMin)

        quit = QAction(Str.GetStr(Str.Exit), self)
        quit.triggered.connect(self.Close)

        self.menu.addAction(mainUi)
        self.menu.addAction(showMin)
        self.menu.addAction(quit)
        self.setContextMenu(self.menu)
        self.activated.connect(self.OnActive)

    def ShowMainUi(self):
        """恢复并置前主窗口：托盘单击/双击或菜单“显示主界面”。"""
        QtOwner().closeType = 1
        owner = QtOwner().owner
        if owner.isMinimized():
            owner.showNormal()
        else:
            owner.show()
        owner.raise_()
        owner.activateWindow()

    def ShowMin(self):
        QtOwner().owner.MinimizeToTray()

    def Close(self):
        """托盘菜单“退出”：绕过关闭询问，直接走正常退出清理路径。"""
        QtOwner().owner.ExitFromTray()

    def OnActive(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.ShowMainUi()
            return
        pass
