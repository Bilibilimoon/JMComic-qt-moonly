import base64
import time

from PySide6 import QtWidgets
from PySide6.QtCore import Qt, QTimer, QCoreApplication

from component.dialog.base_mask_dialog import BaseMaskDialog
from component.label.gif_label import GifLabel
from config.global_config import GlobalConfig
from config.setting import Setting
from interface.ui_login_new import Ui_LoginNew
from qt_owner import QtOwner
from server import req
from server.login_route import IsLoginProbeHealthy
from task.qt_task import TaskBase, QtTaskBase
from tools.log import Log
from tools.str import Str
from view.user.login_new_widget import LoginNewWidget
from view.user.login_proxy_new_widget import LoginProxyNewWidget
from view.user.register_new_widget import RegisterNewWidget
from view.user.user_manager_new_widget import UserManagerNewWidget


class LoginNewView(QtWidgets.QWidget, Ui_LoginNew, QtTaskBase):

    def __init__(self):
        super(self.__class__, self).__init__()
        Ui_LoginNew.__init__(self)
        QtTaskBase.__init__(self)
        # R14：全局超时自动切换分流成功后由核心任务对象通知 UI 同步
        TaskBase.taskObj.routeAutoSwitched.connect(self.OnRouteAutoSwitched)
        self.setupUi(self)
        self.widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.widget.setMinimumWidth(340)
        self.widget.setMaximumWidth(400)
        self.tabWidget.setCurrentIndex(0)
        self.tabWidget.currentChanged.connect(self.CheckInit)
        self.loginWidget = LoginNewWidget(self)
        self.proxyWidget = LoginProxyNewWidget(self)
        self.registerWidget = RegisterNewWidget(self)
        self.userManagerWidget = UserManagerNewWidget(self)
        self.isInit = False
        self.echConfigIndex = 0
        self.dohDomainList = []
        # R12：登录线路启动健康探测的状态
        self._loginRouteProbeGen = 0
        self._loginRouteProbeResults = {}
        self._loginRouteProbeExpected = 0
        # 每5分钟更新echconfig
        self.timer = QTimer(self)
        self.timer.setInterval(1000*(15*60))
        self.timer.timeout.connect(self.HourTimeOut)

    def retranslateUi(self, Nas):
        self.tab_4.setStyleSheet("")
        Ui_LoginNew.retranslateUi(self, self)
        if hasattr(self, "proxyWidget") and self.proxyWidget:
            self.proxyWidget.RefreshRouteBaseTexts()

    def SwitchCurrent(self, **kwargs):
        if not self.isInit:
            self.isInit = True
            self.Init()
        refresh = kwargs.get("refresh")
        index = kwargs.get("page")
        if not refresh:
            return
        if index != None:
            self.tabWidget.setCurrentIndex(index)
        self.CheckInit()
        pass

    def CheckInit(self):
        if self.tabWidget.currentIndex() == 3:
            self.proxyWidget.Init()
        elif self.tabWidget.currentIndex() == 1:
            self.registerWidget.Init()
        elif self.tabWidget.currentIndex() == 0:
            self.loginWidget.Init()

    def Init(self):
        self.timer.start()
        self.InitEchConfig()
        self.proxyWidget.InitDohDns(force=True)
        self.StartLoginRouteProbe()

    # R12：登录线路启动健康探测（GET /login，不带账号）
    def StartLoginRouteProbe(self):
        if Setting.LoginRouteHealthCheck.value == 0:
            return
        try:
            selected = int(Setting.ProxySelectIndex.value)
        except (TypeError, ValueError):
            return
        urls = list(GlobalConfig.Url2List.value or [])
        # 仅当前分流 1..N 探测；5(CDN)/6(US 反代)/>=7 尊重手动选择，不探测也不改动
        if not (1 <= selected <= len(urls)):
            return
        self._loginRouteProbeGen += 1
        self._loginRouteProbeResults = {}
        self._loginRouteProbeExpected = len(urls)
        gen = self._loginRouteProbeGen
        Log.Info("start login route probe, gen:{}, selected:{}, count:{}".format(
            gen, selected, len(urls)))
        for i in range(1, len(urls) + 1):
            request = req.LoginRouteProbeReq(GlobalConfig.GetApiUrl2(i))
            self.AddHttpTask(request, self.OnLoginRouteProbeBack, backParam=(gen, i))

    def CancelLoginRouteProbe(self):
        self._loginRouteProbeGen += 1
        self._loginRouteProbeResults = {}
        self._loginRouteProbeExpected = 0

    def OnLoginRouteProbeBack(self, raw, backParam=None):
        if not isinstance(backParam, (tuple, list)) or len(backParam) != 2:
            return
        try:
            gen, index = int(backParam[0]), int(backParam[1])
        except (TypeError, ValueError):
            return
        if gen != self._loginRouteProbeGen:
            return
        if self._loginRouteProbeExpected <= 0:
            return
        self._loginRouteProbeResults[index] = IsLoginProbeHealthy(raw)
        if len(self._loginRouteProbeResults) < self._loginRouteProbeExpected:
            return
        self._loginRouteProbeExpected = 0  # 本批次已收齐，忽略重复/迟到回调
        results = dict(self._loginRouteProbeResults)
        try:
            selected = int(Setting.ProxySelectIndex.value)
        except (TypeError, ValueError):
            return
        if not (1 <= selected <= len(results)):
            return
        if results.get(selected) is True:
            Log.Info("login route probe done, current route {} is healthy".format(selected))
            return
        healthy = sorted(i for i in results if results.get(i) is True)
        if not healthy:
            Log.Warn("login route probe done, all routes unreachable, keep current route")
            return
        newIndex = healthy[0]
        Setting.ProxySelectIndex.SetValue(newIndex)
        radio = getattr(self, "radioButton_{}".format(newIndex), None)
        if radio is not None:
            radio.setChecked(True)
        QtOwner().UpdateProxyName()
        QtOwner().ShowMsg(QCoreApplication.translate("LoginNewWidget", "已自动切换至{}", None).format(
            Str.GetStr(Str.Route).format(newIndex)))
        Log.Info("login route probe auto switch route:{} -> {}".format(selected, newIndex))

    # R14：全局超时自动切换分流成功后同步 radio 高亮、顶栏与提示文案
    def OnRouteAutoSwitched(self, kind, index):
        # 防用户已手动改选后收到过时的后台成功信号：后台先提交 Setting 并 emit（事件排队），
        # 用户在此期间改选其它分流后，队列里的旧信号不得把 radio/顶栏/提示改回旧线路。
        # 正常路径 ReportRouteSuccess 先写 Setting 再 emit，二者一致，不会挡住正常提示。
        if kind == "image":
            current = Setting.ProxyImgSelectIndex.value
        elif kind == "api":
            current = Setting.ProxySelectIndex.value
        else:
            return
        if current != index:
            return
        self.proxyWidget.SyncAutoRouteRadio(kind, index)
        QtOwner().UpdateProxyName()
        if kind == "image":
            msg = QCoreApplication.translate("LoginNewWidget", "图片分流已自动切换至{}", None).format(Str.GetStr(Str.Route).format(index))
        else:
            msg = QCoreApplication.translate("LoginNewWidget", "已自动切换至{}", None).format(Str.GetStr(Str.Route).format(index))
        QtOwner().ShowMsg(msg)

    def HourTimeOut(self):
        self.InitEchConfig()
        self.proxyWidget.InitDohDns(force=True)

    def InitEchConfig(self):
        # self.echConfigIndex = 0
        self.dohDomainList = GlobalConfig.DohUrlList.value[:]
        if Setting.DohAddress.value and Setting.DohAddress.value in self.dohDomainList:
            self.dohDomainList.remove(Setting.DohAddress.value)
        if Setting.DohAddress.value:
            self.dohDomainList.insert(0, Setting.DohAddress.value)
        if not self.dohDomainList:
            return
        request = req.GetEchConfigReq(GlobalConfig.EchDomain.value, self.dohDomainList)
        self.AddHttpTask(request, self.InitEchConfigBack)

    def InitEchConfigBack(self, raw):
        try:
            st = raw.get("st")
            data = raw.get('data')
            if st != Str.Ok or not data:
                self.echTick.setText("error")
                self.echTick.setStyleSheet("background-color:transparent;color:{}".format("#d71345"))
                Log.Warn("not fetch ech config")
                self.timer.stop()
                self.timer.setInterval(1000*(1*60))
                self.timer.start()
            else:
                QtOwner().echConfig = data
                day = time.strftime(Str.GetStr(Str.UpdateTime)+'：%Y-%m-%d-%H:%M:%S', time.localtime(time.time()))
                self.echTick.setText(day),
                self.echTick.setStyleSheet("background-color:transparent;color:{}".format(QtOwner().GetThemeColor()))
                Log.Info(f"update ech config, {data}")
                self.timer.stop()
                self.timer.setInterval(1000 * (15 * 60))
                self.timer.start()
        except Exception as es:
            Log.Error(es)
