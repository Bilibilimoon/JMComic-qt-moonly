import os
import shutil
import sys

from config import config


class SettingValue:
    def __init__(self, tag, defaultV, isNeedReset, des=None, minV=None, maxV=None):
        self.tag = tag                 # 分类
        self._value = defaultV          # 生效值
        self.setV = defaultV           # 设置的值
        self.defaultV = defaultV       # 默认值
        self.isNeedReset = isNeedReset       # 是否重启生效
        self.des = des          # 描述
        self.autoValue = 0      # 选自动时，自动生效的值
        self.name = ""
        self.minV = minV        # 可选下限（仅数值类型设置生效）
        self.maxV = maxV        # 可选上限（仅数值类型设置生效）

    def __lt__(self, other):
        raise OverflowError

    def __gt__(self, other):
        raise OverflowError

    def __eq__(self, other):
        if isinstance(other, SettingValue):
            return id(self) == id(other)
        raise OverflowError

    @property
    def value(self):
        return self._value

    def _ClampValue(self, value):
        # 只有显式声明了上下限的设置才参与数值夹取；无界设置保持原值与原类型（如 bool 开关）
        if self.minV is None and self.maxV is None:
            return value
        if isinstance(value, bool):
            value = int(value)
        if isinstance(value, int):
            if self.minV is not None and value < self.minV:
                value = self.minV
            if self.maxV is not None and value > self.maxV:
                value = self.maxV
        return value

    def InitValue(self, value, name):
        value = self.GetSettingV(value, self.defaultV)
        value = self._ClampValue(value)
        self._value = value
        self.setV = value
        self.name = name
        return

    @staticmethod
    def GetSettingV(v, defV=None):
        try:
            if v is not None:
                if isinstance(defV, bool):
                    if isinstance(v, bool):
                        return v
                    if isinstance(v, str):
                        low = v.strip().lower()
                        if low in ("true", "1"):
                            return True
                        if low in ("false", "0"):
                            return False
                        return defV
                    return bool(v)
                elif isinstance(defV, int):
                    if isinstance(v, bool):
                        return 1 if v else 0
                    if isinstance(v, str):
                        if v == "":
                            return defV
                        if v == "true" or v == "True":
                            return 1
                        elif v == "false" or v == "False":
                            return 0
                    return int(v)
                elif isinstance(defV, float):
                    if v == "":
                        return defV
                    return float(v)
                elif isinstance(defV, list) and isinstance(v, str):
                    return [v] if v else defV
                else:
                    return v
            return defV
        except Exception as es:
            from tools.log import Log
            Log.Error(es)
        return defV

    def GetIndexV(self):
        if not isinstance(self.des, list):
            return ""
        if self._value >= len(self.des):
            return ""
        return self.des[self._value]

    def SetValue(self, value):
        # R14 LOW-01：仅挂了共享提交锁的 Setting（ProxySelectIndex/ProxyImgSelectIndex）
        # 把整个 SetValue（含相等早退）与后台 CAS 写入串行化；其它 Setting 无 _commitLock，照旧。
        lock = getattr(self, "_commitLock", None)
        if lock is None:
            self._SetValueCore(value)
        else:
            with lock:
                self._SetValueCore(value)

    def _SetValueCore(self, value):
        value = self._ClampValue(value)
        if self.setV == value and self._value == value:
            return

        self.setV = value
        if not self.isNeedReset:
            self._value = value
            self.autoValue = 0
        Setting.SaveSettingV(self)


class Setting:
    # 通用设置
    # R7：检查更新已彻底禁用——原「启动时检查更新」设置已移除；旧 config.ini 中
    # 的旧更新开关键会被忽略，不再有任何开关能重新启用。
    Language = SettingValue("GeneraSetting", 0, False, ["Auto", "zh", "hk", "en"])  # ch-zh ch-hk eu
    ThemeIndex = SettingValue("GeneraSetting", 0, False, ["Auto", "light", "dark"])  #
    ThemeColorIndex = SettingValue("GeneraSetting", 0, False)  #

    LogDirPath = SettingValue("GeneraSetting", "", False)

    LogIndex = SettingValue("GeneraSetting", 0, False, ["warn", "info", "debug"])  # Warn Info Debug
    CoverSize = SettingValue("GeneraSetting", 100, False)  #
    TitleLine = SettingValue("GeneraSetting", 2, False)  #
    NotCategoryShow = SettingValue("GeneraSetting", 0, False)  #
    CategorySize = SettingValue("GeneraSetting", 80, False)  #
    # ScaleLevel = SettingValue("GeneraSetting", 0, True, ["Auto", 100, 125, 150, 175, 200])
    IsUseScaleFactor = SettingValue("GeneraSetting", 0, True)
    ScaleFactor = SettingValue("GeneraSetting", 100, True)

    IsUseTitleBar = SettingValue("GeneraSetting", 1, True)

    FontName = SettingValue("GeneraSetting", "", True)
    FontSize = SettingValue("GeneraSetting", "", True)
    FontStyle = SettingValue("GeneraSetting", 0, True)

    # 关闭主窗口（X / Alt+F4）行为：
    # CloseAskOnClose=1（默认）先弹窗询问“最小化到系统托盘 / 退出”，默认选中最小化到系统托盘；
    # CloseAskOnClose=0 时不询问，直接按 ShowCloseType 执行（0=退出，1=最小化到系统托盘）。
    # IsNotShowCloseTip 为旧“不再询问”键，仅与 CloseAskOnClose 同步保留以兼容旧配置/回显。
    IsNotShowCloseTip = SettingValue("GeneraSetting", 0, False)
    ShowCloseType = SettingValue("GeneraSetting", 1, False)
    CloseAskOnClose = SettingValue("GeneraSetting", 1, False)

    MultiNum = SettingValue("GeneraSetting", 5, True)

    # 代理设置
    IsHttpProxy = SettingValue("ProxySetting", 0, False, ["", "Http", "Sock5", "system"])
    HttpProxy = SettingValue("ProxySetting", "", False)
    Sock5Proxy = SettingValue("ProxySetting", "", False)
    PreferCDNIP = SettingValue("ProxySetting", "104.18.227.172", False)
    PreferCDNList = SettingValue("ProxySetting", "104.18.227.172,104.16.16.230,104.16.108.62,104.24.169.89,104.19.229.139,104.21.73.214", False)
    IsUseHttps = SettingValue("ProxySetting", 1, False)
    ProxySelectIndex = SettingValue("ProxySetting", 1, False)
    # IsOpenDoh = SettingValue("ProxySetting", 0, False)
    # IsOpenDohPicture = SettingValue("ProxySetting", 0, False)
    DohAddress = SettingValue("ProxySetting", "https://parse.jpacg.cc/parse", False)
    EchConfig = SettingValue("ProxySetting", "", False)
    EchProxyIndex = SettingValue("ProxySetting", 0, False, ["Auto", "true", "false"])
    ProxyIpLastList =  SettingValue("ProxySetting", "", False)
    BestCfIpLastList =  SettingValue("ProxySetting", "", False)
    ProxyIpValue =  SettingValue("ProxySetting", "", False)

    EnableEch = SettingValue("ProxySetting", 1, False)
    EnableDoh = SettingValue("ProxySetting", 1, False)
    IsOpenHTTP3 = SettingValue("ProxySetting", 0, False)

    ApiVersion = SettingValue("ProxySetting", 0, False)
    LastProxyResult = SettingValue("ProxySetting", {}, False)
    ProxyImgSelectIndex = SettingValue("ProxySetting", 1, False)
    PreferCDNIPImg = SettingValue("ProxySetting", "104.18.227.172", False)
    LastIpResult = SettingValue("ProxySetting", {}, False)
    ProxyIpCountry = SettingValue("ProxySetting", "", False)

    HostApiDomain = SettingValue("ProxySetting", "www.cdnutc.me", False)
    HostImgDomain = SettingValue("ProxySetting", "cdn-msp.jmapinodeudzn.net", False)

    IsLoginProxy = SettingValue("ProxySetting", 0, False)
    RegisterProsyIndex = SettingValue("ProxySetting", 1, False)
    ApiTimeOut = SettingValue("ProxySetting", 1, False, [2, 5, 7, 10])
    ImgTimeOut = SettingValue("ProxySetting", 1, False, [2, 5, 7, 10, 15])
    # R12：登录失败时按 Url2List 自动回退下一条线路（默认开；即时生效，下一次登录使用）
    LoginRouteAutoFallback = SettingValue("ProxySetting", 1, False)
    # R12：登录页启动时做一次 GET /login 轻量探测，自动切到可用线路（默认开；即时生效，下次启动使用）
    LoginRouteHealthCheck = SettingValue("ProxySetting", 1, False)
    # R14：只读页面 / 图片（含下载图片）请求超时/线路失败时自动切换分流（默认开；即时生效；R12 登录回退由上方两项单独控制）
    GlobalRouteAutoFallback = SettingValue("ProxySetting", 1, False)

    # 下载与缓存
    IsInitSave = SettingValue("DownloadSetting", 0, False)
    SavePath = SettingValue("DownloadSetting", "", False)
    SaveNameType = SettingValue("DownloadSetting", 0, False)
    # 新下载的书名目录是否带 [JM{bookId}] 前缀（默认 1=开；不影响旧记录/旧目录）
    SaveNameWithJM = SettingValue("DownloadSetting", 1, False)
    IsOpenMemCache = SettingValue("DownloadSetting", 1, False)
    MemCacheSize = SettingValue("DownloadSetting", 512, False)
    IsOpenDiskCache = SettingValue("DownloadSetting", 0, False)
    DiskCacheSize = SettingValue("DownloadSetting", 10240, False)
    DiskCacheDay = SettingValue("DownloadSetting", 30, False)
    DownloadConvertFmt = SettingValue("DownloadSetting", "", False)
    # 获取信息失败自动重试次数：0=不重试，默认 2，范围 0..10；无需重启，下次点“获取信息”时生效
    GetInfoRetryCount = SettingValue("DownloadSetting", 2, False, minV=0, maxV=10)
    # 下载完成后自动导出 EPUB（每章一本：原图版 + 超分版各一份；默认 1=开，即时生效）
    EpubAutoAfterDownload = SettingValue("DownloadSetting", 1, False)
    # R12：下载页紧凑模式（隐藏 6 个次要列并降低行高；默认 0=关，即时生效并记住）
    DownloadCompactMode = SettingValue("DownloadSetting", 0, False)

    # MCP 服务（仅本机 127.0.0.1，供本机 DSH 等 MCP 客户端调用；默认关闭，即时生效）
    # McpToken 首次启用时由 McpHost 生成并保存；为空表示尚未生成。
    McpEnable = SettingValue("McpSetting", 0, False)
    McpPort = SettingValue("McpSetting", 18765, False, minV=1024, maxV=65535)
    McpToken = SettingValue("McpSetting", "", False)

    # Waifu2x设置
    SelectEncodeGpu = SettingValue("Waifu2xSetting", "", True)
    Waifu2xCpuCore = SettingValue("Waifu2xSetting", 0, True)
    Waifu2xTileSize = SettingValue("Waifu2xSetting", 0, False, [0, 200, 100, 32])
    ProcThreadNum = SettingValue("Waifu2xSetting", 0, False, [0, 1, 2, 3, 4, 5, 6, 7, 8])

    # 封面 Waifu2x
    CoverIsOpenWaifu = SettingValue("Waifu2xSetting", 0, False)
    CoverMaxNum = SettingValue("Waifu2xSetting", 400, False)
    CoverLookModelName = SettingValue("Waifu2xSetting", "MODEL_WAIFU2X_ANIME_UP2X_DENOISE3X", False)
    # CoverLookModel = SettingValue("Waifu2xSetting", 0, False)
    # CoverLookNoise = SettingValue("Waifu2xSetting", 3, False)
    CoverLookScale = SettingValue("Waifu2xSetting", 2.0, False)

    IsOpenWaifu = SettingValue("Waifu2xSetting", 0, False)
    LookMaxNum = SettingValue("Waifu2xSetting", 4096, False)
    LookModelName = SettingValue("Waifu2xSetting", "MODEL_WAIFU2X_ANIME_UP2X_DENOISE3X", False)
    # LookModel = SettingValue("Waifu2xSetting", 0, False)
    # LookNoise = SettingValue("Waifu2xSetting", 3, False)
    LookScale = SettingValue("Waifu2xSetting", 2.0, False)

    DownloadAuto = SettingValue("Waifu2xSetting", 0, False)
    DownloadModelName = SettingValue("Waifu2xSetting", "MODEL_WAIFU2X_CUNET_UP2X_DENOISE3X", False)
    # DownloadModel = SettingValue("Waifu2xSetting", 1, False)
    # DownloadNoise = SettingValue("Waifu2xSetting", 3, False)
    DownloadScale = SettingValue("Waifu2xSetting", 2.0, False)

    # 看图设置
    LookReadMode = SettingValue("ReadSetting", 1, False)
    LookReadFull = SettingValue("ReadSetting", 0, False)
    ScrollSpeed = SettingValue("ReadSetting", 20, False)
    TurnSpeed = SettingValue("ReadSetting", 5000, False)
    ScrollInitSpeed = SettingValue("ReadSetting", 400, False)
    ScrollTime = SettingValue("ReadSetting", 100, False)
    PreDownWaifu2x = SettingValue("ReadSetting", 1, False)
    IsOpenOpenGL = SettingValue("ReadSetting", 0, True)
    IsOpenReadAnime = SettingValue("ReadSetting", 1, False)

    PicturePrefetchFrontCount = SettingValue("ReadSetting", 3, False)
    PicturePrefetchCount = SettingValue("ReadSetting", 5, False)
    CrossChapterPrefetch = SettingValue("ReadSetting", 1, False)
    PrefetchWholeChapter = SettingValue("ReadSetting", 0, False)
    PictureShowFrontCount = SettingValue("ReadSetting", 2, False)
    PictureShowCount = SettingValue("ReadSetting", 4, False)

    # UpDownScrollSpeed = SettingValue("ReadSetting", 100, False)
    # ScaleCnt = SettingValue("ReadSetting", 0, False)

    # 批量超分
    BatchSrImportDir = SettingValue("BatchSrTool", "", False)
    BatchSrExportDir = SettingValue("BatchSrTool", "", False)
    BatchSrState = SettingValue("BatchSrTool", "", False)
    BatchSrFmt = SettingValue("BatchSrTool", "", False)

    BatchSrModelName = SettingValue("BatchSrTool", "MODEL_WAIFU2X_CUNET_UP2X_DENOISE3X", False)
    BatchSrScale = SettingValue("BatchSrTool", 2.0, False)

    # Other
    UserId = SettingValue("Other", "", False)
    Password = SettingValue("Other", "", False)
    ChatSendAction = SettingValue("Other", 0, False, ["CtrlEnter", "Enter"])
    ScreenIndex = SettingValue("Other", 0, False)
    AutoLogin = SettingValue("Other", 0, False)
    AutoSign = SettingValue("Other", 1, False)
    SavePassword = SettingValue("Other", 1, False)
    IsShowCmd = SettingValue("Other", 0, False)
    IsGrabGesture = SettingValue("Other", 0, True)
    IsReDownload = SettingValue("Other", 0, False)
    # WebpToPng = SettingValue("Other", 0, False)
    UerAgent = SettingValue("Other", "", False)
    GlobalConfig = SettingValue("Other", "", False)
    ForbidWords = SettingValue("Other", [], False)
    AddForbidWords = SettingValue("Other", [], False)
    IsForbidCategory =SettingValue("Other", True, False)
    IsForbidTag = SettingValue("Other", False, False)
    IsForbidTitle = SettingValue("Other", False, False)
    # IpbMemberId = SettingValue("Other", "", False)
    # IpbPassHash = SettingValue("Other", "", False)
    # Igneous = SettingValue("Other", "", False)
    IsSkipPic = SettingValue("Other", 0, False)
    AuthorUpdateLastTick = SettingValue("Other", 0, False)   # 作者更新页上次检查完成的时间

    @staticmethod
    def GetThemeColor():
        if Setting.ThemeColorIndex.value == 0:
            return  "#FF7B00"
        return "#ff4081"

    @staticmethod
    def InitLoadSetting():
        path = os.path.join(Setting.GetConfigPath(), "config.ini")
        from PySide6.QtCore import QSettings
        settings = QSettings(path, QSettings.Format.IniFormat)
        for name in dir(Setting):
            setItem = getattr(Setting, name)
            if isinstance(setItem, SettingValue):
                value = settings.value(setItem.tag + "/" + name, setItem.defaultV)
                setItem.InitValue(value, name)
        from tools.log import Log
        Log.UpdateLoggingLevel()
        if sys.platform.lower() == "linux" and not Setting.SavePath.value:
            Setting.SavePath.SetValue(Setting.GetDataPath())
        return

    @staticmethod
    def SaveSetting():
        path = os.path.join(Setting.GetConfigPath(), "config.ini")
        from PySide6.QtCore import QSettings
        settings = QSettings(path, QSettings.IniFormat)
        for name in dir(Setting):
            setItem = getattr(Setting, name)
            if isinstance(setItem, SettingValue):
                settings.setValue(setItem.tag + "/" + name, setItem.setV)
        return

    @staticmethod
    def SaveSettingV(setItem):
        path = os.path.join(Setting.GetConfigPath(), "config.ini")
        from PySide6.QtCore import QSettings
        settings = QSettings(path, QSettings.IniFormat)
        if isinstance(setItem, SettingValue) and setItem.name:
            settings.setValue(setItem.tag + "/" + setItem.name, setItem.setV)

    @staticmethod
    def Init():
        for path in [
            Setting.GetConfigPath(),
            Setting.GetDataPath(),
            Setting.GetStatePath(),
        ]:
            os.makedirs(path, exist_ok=True)

        Setting.CheckRepair()

        if Setting.SavePath.value:
            for path in [
                Setting.GetCachePath(),
            ]:
                os.makedirs(path, exist_ok=True)
        return

    @staticmethod
    def GetWindowsDataDir():
        """Windows 安装版（PyInstaller frozen）的独立用户数据根目录。

        优先 %LOCALAPPDATA%\\JMComic-qt-moonly；LOCALAPPDATA 缺失或为空时
        回退到 ~\\AppData\\Local\\JMComic-qt-moonly。
        """
        base = os.environ.get("LOCALAPPDATA")
        if not base:
            base = os.path.join(os.path.expanduser("~"), "AppData", "Local")
        return os.path.join(base, "JMComic-qt-moonly")

    @staticmethod
    def InitWindowsDataDir():
        """Windows 安装版启动时把工作目录切到独立用户数据根，返回该目录。

        仅 PyInstaller frozen 的 Windows 生效：data/、logs/ 等相对路径都会
        落在该根下；源码运行与 macOS/Linux 不触发（返回 None，不改 cwd）。
        """
        if sys.platform != "win32" or not getattr(sys, "frozen", False):
            return None
        root = Setting.GetWindowsDataDir()
        os.makedirs(root, exist_ok=True)
        os.chdir(root)
        return root

    @staticmethod
    def GetLegacyConfigPath():
        """v1.3.7 之前，macOS/Linux 把配置放在 ~/.jmcomic，迁移到 XDG 目录时需要沿用旧配置"""
        return os.path.join(os.path.expanduser("~"), ".jmcomic")

    @staticmethod
    def CheckRepair():
        """把旧版目录(~/.jmcomic)里的配置和数据库迁移到新的 XDG 目录

        v1.3.7 之前 macOS/Linux 使用 ~/.jmcomic 作为配置目录，升级后路径变为
        ~/.config/jmcomic-qt、~/.local/state/jmcomic-qt 等，但旧配置不会被自动迁移，
        导致用户升级后账号、代理、下载记录等设置全部丢失。
        """
        if sys.platform == "win32":
            return

        legacyDir = Setting.GetLegacyConfigPath()
        if not os.path.isdir(legacyDir):
            return

        # 旧目录 -> 新目录
        moveMap = [
            (os.path.join(legacyDir, "config.ini"), Setting.GetConfigPath()),
            (os.path.join(legacyDir, "cache_word"), Setting.GetDataPath()),
            (os.path.join(legacyDir, "download.db"), Setting.GetStatePath()),
            (os.path.join(legacyDir, "favorite.db"), Setting.GetStatePath()),
            (os.path.join(legacyDir, "history.db"), Setting.GetStatePath()),
            (os.path.join(legacyDir, "local_read.db"), Setting.GetStatePath()),
            (os.path.join(legacyDir, "nas.db"), Setting.GetStatePath()),
            (os.path.join(legacyDir, "batch_sr_tool.db"), Setting.GetStatePath()),
        ]

        for src, destDir in moveMap:
            if not os.path.isfile(src):
                continue
            dest = os.path.join(destDir, os.path.basename(src))
            # 目标已存在说明用户已有新配置，不覆盖
            if os.path.isfile(dest):
                continue
            try:
                shutil.copyfile(src, dest)
            except Exception as es:
                from tools.log import Log
                Log.Error(es)

    @staticmethod
    def _xdgDir(envName, default, *subdirs):
        if sys.platform == "win32":
            return "data"
        base = os.environ.get(envName, os.path.join(os.path.expanduser("~"), default))
        return os.path.join(base, "jmcomic-qt", *subdirs)

    @staticmethod
    def GetConfigPath():
        return Setting._xdgDir("XDG_CONFIG_HOME", ".config")

    @staticmethod
    def GetDataPath():
        return Setting._xdgDir("XDG_DATA_HOME", ".local/share")

    @staticmethod
    def GetCachePath():
        if sys.platform == "win32":
            return os.path.join(Setting.SavePath.value, config.CachePathDir)
        return Setting._xdgDir("XDG_CACHE_HOME", ".cache")

    @staticmethod
    def GetStatePath():
        return Setting._xdgDir("XDG_STATE_HOME", ".local/state")

    @staticmethod
    def GetLogPath():
        if Setting.LogDirPath.value:
            return Setting.LogDirPath.value

        if sys.platform == "win32":
            return "logs"
        return Setting._xdgDir("XDG_STATE_HOME", ".local/state", "logs")
