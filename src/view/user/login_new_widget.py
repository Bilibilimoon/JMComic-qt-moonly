import base64
from functools import partial

from PySide6 import QtWidgets
from PySide6.QtCore import Signal, QTimer, Qt, QCoreApplication

from config.setting import Setting, SettingValue
from interface.ui_login_widget import Ui_LoginWidget
from qt_owner import QtOwner
from server import req, Status, config
from server.login_route import GetLoginRouteCandidates, IsLoginRouteFailure
from task.qt_task import QtTaskBase
from tools.log import Log
from tools.str import Str
from tools.user import User


class LoginNewWidget(object):
    def __init__(self, owner):
        self.owner = owner
        self.autoTimer = QTimer()
        self.autoTimer.setInterval(2000)
        self.autoTimer.timeout.connect(self.AutoTimeOut)
        self.owner.autoBox.setChecked(bool(Setting.AutoLogin.value))
        self.owner.autoSign.setChecked(bool(Setting.AutoSign.value))
        self.owner.saveBox.setChecked(bool(Setting.SavePassword.value))
        self.owner.autoBox.clicked.connect(partial(self.CheckButtonEvent, Setting.AutoLogin, self.owner.autoBox))
        self.owner.autoSign.clicked.connect(partial(self.CheckButtonEvent, Setting.AutoSign, self.owner.autoSign))
        self.owner.saveBox.clicked.connect(partial(self.CheckButtonEvent, Setting.SavePassword, self.owner.saveBox))
        self.owner.loginButton.clicked.connect(self.Login)
        userId = Setting.UserId.value
        if userId and isinstance(userId, str):
            self.owner.userEdit_2.setText(userId)

        passwd = Setting.Password.value
        passwd = base64.b64decode(passwd).decode("utf-8") if passwd else ""
        if passwd and isinstance(passwd, str):
            self.owner.passwdEdit_2.setText(passwd)
        self.loginIsInit = False
        self.owner.loginButton.setShortcut(Qt.Key_Return)

        # R12：登录线路自动回退的临时状态（一次 Login 流程结束后清空）
        self._loginInFlight = False
        self._loginCandidates = []
        self._loginAttemptIndex = 0
        self._loginRouteIndex = 0
        self._loginInitRouteIndex = 0
        self._loginUserId = ""
        self._loginPasswd = ""
        self._loginRequestSeq = 0
        self._loginRequestGeneration = None

        # self.buttonGroup = QtWidgets.QButtonGroup(self)
        # self.buttonGroup.addButton(self.selectIp1)
        # self.selectIp1.setChecked(True)

    def CheckButtonEvent(self, setItem, button):
        assert isinstance(setItem, SettingValue)
        setItem.SetValue(int(button.isChecked()))
        return

    def Init(self):
        if self.loginIsInit:
            return
        self.loginIsInit = True
        if Setting.AutoLogin.value:
            self.autoTimer.start()
        # self.userEdit_2.setText()
        # request = req.InitReq()
        # request.proxy = {}
        # self.AddHttpTask(request, self.InitBack)
        return

    def AutoTimeOut(self):
        self.autoTimer.stop()
        self.ClickButton()

    def ClickButton(self):
        self.Login()

    def Login(self):
        if self._loginInFlight:
            curGen = getattr(QtOwner(), "requestGeneration", None)
            if (self._loginRequestGeneration is None or curGen is None
                    or curGen == self._loginRequestGeneration):
                return
            # 登出/切换会话后旧回调会被 TaskHttp 丢弃，不能让旧的在途标记挡住重新登录
            Log.Warn("login in-flight state is stale after request generation changed, reset")
            self._loginInFlight = False
        cancelProbe = getattr(self.owner, "CancelLoginRouteProbe", None)
        if cancelProbe:
            cancelProbe()
        userId = self.owner.userEdit_2.text()
        passwd = self.owner.passwdEdit_2.text()
        # 整个回退过程使用快照，避免用户中途改动输入框导致前后请求账号不一致
        self._loginUserId = userId
        self._loginPasswd = passwd
        selected = Setting.ProxySelectIndex.value
        try:
            selected = int(selected)
        except (TypeError, ValueError):
            pass
        self._loginInitRouteIndex = selected
        candidates = GetLoginRouteCandidates(selected)
        if Setting.LoginRouteAutoFallback.value == 0:
            candidates = candidates[:1]
        if not candidates:
            Log.Warn("login route candidates is empty, cancel login")
            self._loginInFlight = False
            self._ClearLoginState()
            QtOwner().CheckShowMsg({"st": Status.Error, "httpStatus": 0})
            return
        self._loginCandidates = candidates
        self._loginAttemptIndex = 0
        self._loginRouteIndex = candidates[0][0]
        self._loginInFlight = True
        self._loginRequestGeneration = getattr(QtOwner(), "requestGeneration", None)
        QtOwner().ShowLoading()
        self._StartLoginAttempt()

    def _StartLoginAttempt(self):
        routeIndex, _url = self._loginCandidates[self._loginAttemptIndex]
        self._loginRouteIndex = routeIndex
        self._loginRequestSeq += 1
        Log.Info("login attempt {}/{}, route:{}".format(
            self._loginAttemptIndex + 1, len(self._loginCandidates), routeIndex))
        request = req.LoginReq2(self._loginUserId, self._loginPasswd, apiIndex=routeIndex)
        self.owner.AddHttpTask(request, self.LoginBack)

    def LoginBack(self, raw):
        if not self._loginInFlight:
            if self._loginRequestSeq == 0:
                # 兼容旧调用：未经过 Login 的自动回退流程时，按旧逻辑单次处理
                self._LegacyLoginBack(raw)
            else:
                Log.Warn("ignore login callback: no login in flight")
            return
        if not isinstance(raw, dict):
            raw = {"st": Status.Error, "httpStatus": 0}
        if raw.get("st") == Status.Ok:
            self._FinishLoginSuccess(raw)
            return
        isLast = self._loginAttemptIndex >= len(self._loginCandidates) - 1
        if Setting.LoginRouteAutoFallback.value != 0 and not isLast and IsLoginRouteFailure(raw):
            failedIndex = self._loginRouteIndex
            self._loginAttemptIndex += 1
            Log.Warn("login route {} failed, st:{}, httpStatus:{}, try next".format(
                failedIndex, raw.get("st"), raw.get("httpStatus")))
            # 中间失败：不关 Loading、不提示错误、不结束 inFlight，直接尝试下一候选
            self._StartLoginAttempt()
            return
        self._FinishLoginFailure(raw)

    def _LegacyLoginBack(self, raw):
        try:
            QtOwner().CloseLoading()
            QtOwner().CheckShowMsg(raw)
            if isinstance(raw, dict) and raw.get("st") == Status.Ok:
                self._ApplyLoginSuccess(raw, self.owner.userEdit_2.text(),
                                       self.owner.passwdEdit_2.text())
        finally:
            self._loginInFlight = False
            self._ClearLoginState()

    def _FinishLoginSuccess(self, raw):
        routeIndex = self._loginRouteIndex
        switched = self._loginAttemptIndex > 0 and routeIndex != self._loginInitRouteIndex
        switchedRouteIndex = routeIndex if switched else None
        userId = self._loginUserId
        passwd = self._loginPasswd
        try:
            QtOwner().CloseLoading()
            QtOwner().CheckShowMsg(raw)
            self._ApplyLoginSuccess(raw, userId, passwd, switchedRouteIndex)
        finally:
            self._loginInFlight = False
            self._ClearLoginState()
        if switched:
            QtOwner().ShowMsg(QCoreApplication.translate("LoginNewWidget", "已自动切换至{}", None).format(
                Str.GetStr(Str.Route).format(routeIndex)))

    def _ApplyLoginSuccess(self, raw, userId, passwd, switchedRouteIndex=None):
        if switchedRouteIndex is not None:
            Setting.ProxySelectIndex.SetValue(switchedRouteIndex)
            radio = getattr(self.owner, "radioButton_{}".format(switchedRouteIndex), None)
            if radio is not None:
                radio.setChecked(True)
        user = raw.get("user")
        Setting.UserId.SetValue(userId)
        if Setting.SavePassword.value:
            Setting.Password.SetValue(base64.b64encode(passwd.encode("utf-8")))
        else:
            Setting.Password.SetValue("")
        QtOwner().SetUser(user)
        QtOwner().SetLogin()
        QtOwner().OpenIndex()
        QtOwner().owner.navigationWidget.LoginSucBack()

    def _FinishLoginFailure(self, raw):
        try:
            QtOwner().CloseLoading()
            QtOwner().CheckShowMsg(raw)
        finally:
            self._loginInFlight = False
            self._ClearLoginState()

    def _ClearLoginState(self):
        self._loginCandidates = []
        self._loginAttemptIndex = 0
        self._loginRouteIndex = 0
        self._loginInitRouteIndex = 0
        self._loginUserId = ""
        self._loginPasswd = ""
        self._loginRequestGeneration = None
