import base64
import pickle

from PySide6.QtCore import QUrl, Qt, QTimer
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QWidget, QMessageBox

from config import config
from config.global_config import GlobalConfig
from config.setting import Setting
from interface.ui_help import Ui_Help
from qt_owner import QtOwner
from server import req
from task.qt_task import QtTaskBase
from task.task_thread import ThreadPrintDns
from tools.log import Log
from tools.str import Str
from view.help.help_log_widget import HelpLogWidget


class HelpView(QWidget, Ui_Help, QtTaskBase):
    """帮助页。

    R7：应用内「检查更新」已彻底禁用——本页没有检测更新/前往更新入口，
    也不会再发起任何版本检查请求。Init() 仍调用 InitUpdateConfig()
    拉取接口配置 config.txt（域名、HeaderVer 等），与版本检查无关。
    """

    def __init__(self, parent=None):
        QWidget.__init__(self, parent)
        Ui_Help.__init__(self)
        QtTaskBase.__init__(self)
        self.setupUi(self)
        # self.dbUpdateUrl = [config.DatabaseUpdate2, config.DatabaseUpdate]
        # self.dbUpdateDbUrl = [config.DatabaseDownload2, config.DatabaseDownload]
        self.curIndex = 0
        self.curSubVersion = 0
        self.curUpdateTick = 0
        self.pushButton.clicked.connect(self.OpenUrl)
        self.version.setText(config.UpdateVersion)
        self.isCheckUp = False
        self.logButton.clicked.connect(self.OpenLogDir)

        # R7：检测更新按钮与 Beta 更新选项已从界面移除，这里只保留接口配置拉取。
        self.configButton.clicked.connect(self.InitUpdateConfig)
        self.checkUpdateIndex = 0
        self.helpLogWidget = HelpLogWidget()
        if Setting.IsShowCmd.value:
            self.helpLogWidget.show()
        else:
            self.helpLogWidget.hide()
        self.openCmd.clicked.connect(self.helpLogWidget.show)
        self.configVer.setText("{}({})".format(GlobalConfig.Ver.value, GlobalConfig.VerTime.value))
        # self.dnsCheck = ThreadPrintDns()
        self.isCheckDns = False
        self.configUrlList = [config.AppUrl, config.AppUrl2, config.AppUrl3]
        self.configUrlIndex = 0
        self.echConfigIndex = 0
        self.dohDomainList = []


    def retranslateUi(self, Help):
        Ui_Help.retranslateUi(self, Help)
        self.upTimeLabel.setText(config.VersionTime)
        if config.CanWaifu2x:
            self.waifu2x.setText(config.Waifu2xVersion)
        else:
            self.waifu2x.setText("")
        self.version.setText(config.RealVersion)
        self.configVer.setText("{}({})".format(GlobalConfig.Ver.value, GlobalConfig.VerTime.value))

    def Init(self):
        # R7：只拉取接口配置 config.txt；版本检查已彻底移除。
        self.InitUpdateConfig()
        # self.UpdateDbInfo()

    def InitUpdateConfig(self):
        # self.configUrlIndex = 0
        self.UpdateText(self.configButton, Str.UpdateConfigIng, "#7fb80e", False)
        self.AddHttpTask(req.CheckUpdateConfigReq(self.configUrlList), self.InitUpdateConfigBack)

    def InitUpdateConfigBack(self, raw):
        try:
            st = raw.get("st")
            if st != Str.Ok:
                self.UpdateText(self.configButton, st, "#d71345", True)
                # self.configUrlIndex += 1
                # if self.configUrlIndex >= len(self.configUrlList):
                    # self.StartCheckDns()
                    # return
                # self.AddHttpTask(req.CheckUpdateConfigReq(self.configUrlList[self.configUrlIndex]), self.InitUpdateConfigBack)
                return
            # self.StartCheckDns()
            data = raw.get("data")
            self.UpdateText(self.configButton, Str.UpdateConfigSuc, QtOwner().GetThemeColor(), True)
            if not data:
                return
            updated = GlobalConfig.UpdateSetting(data)
            self.configVer.setText("{}({})".format(GlobalConfig.Ver.value, GlobalConfig.VerTime.value))
            if updated and Setting.EnableDoh.value:
                QtOwner().loginNewView.proxyWidget.InitDohDns(force=False)
        except Exception as es:
            Log.Error(es)

    # def StartCheckDns(self):
    #     if self.isCheckDns:
    #         return
        # self.dnsCheck.hostList.append(config.AppUrl)
        # self.dnsCheck.hostList.append(config.AppUrl2)
        # self.dnsCheck.hostList.append(config.AppUrl3)
        # self.dnsCheck.hostList.append(GlobalConfig.ProxyApiDomain2.value)
        # self.dnsCheck.hostList.extend(GlobalConfig.Url2List.value)
        # self.dnsCheck.hostList.extend(GlobalConfig.PicUrlList.value)
        # self.dnsCheck.start()
        # self.isCheckDns = True

    def SwitchCurrent(self, **kwargs):
        self.configVer.setText("{}({})".format(GlobalConfig.Ver.value, GlobalConfig.VerTime.value))
        return

    def UpdateText(self, label, text, color, enable):
        label.setStyleSheet("background-color:transparent;color:{}".format(color))
        label.setText("{}".format(Str.GetStr(text)))
        label.setEnabled(enable)
        if enable:
            label.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            label.setCursor(Qt.ArrowCursor)
        return

    def OpenUrl(self):
        UrlList = [config.Issues1]
        url = UrlList[0] if self.checkUpdateIndex >= len(UrlList) else UrlList[self.checkUpdateIndex]
        QDesktopServices.openUrl(QUrl(url))

    def OpenProxyUrl(self):
        UrlList = [config.ProxyUrl1]
        url = UrlList[0] if self.checkUpdateIndex >= len(UrlList) else UrlList[self.checkUpdateIndex]
        QDesktopServices.openUrl(QUrl(url))

    def OpenLogDir(self):
        path = Setting.GetLogPath()
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        return