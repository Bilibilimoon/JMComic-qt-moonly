# -*- coding: utf-8 -*-
"""MCP 宿主：主线程生命周期 / 设置适配（R4 规格 §1.3）。

由 MainView 在 __init__ 末尾创建 ``McpHost(self)``；AutoStart() 在 Init() 末尾调用；
ApplySetting() 是设置页 after_save 回调（200ms 单次 QTimer 防抖）；Stop() 在 Close() 首行调用。
所有公共方法都在 Qt 主线程调用，且永不向外抛异常。
"""
from __future__ import annotations

import secrets
from typing import Any, Optional

from PySide6.QtCore import QObject, QTimer

from config.setting import Setting
from server.mcp.bridge import McpBridge
from server.mcp.server import EmbeddedMcpServer, McpServerError
from server.mcp.tools import (
    McpToolContext,
    SERVER_NAME,
    SERVER_VERSION,
    create_mcp_server,
)
from tools.log import Log


class McpHost(QObject):
    """MCP 服务生命周期管理（主线程）。

    内部持 McpBridge（主线程构造）与 MCPServer/McpToolContext；HTTP 工具层经 bridge 回主线程。
    状态文本：'未启用' / '运行中：http://127.0.0.1:<port>/mcp' / '启动失败：<原因>'。
    """

    DEBOUNCE_MS = 200

    def __init__(self, owner: Any = None, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._owner = owner
        self._bridge = McpBridge(self)
        self._context = McpToolContext(self._bridge, server_info=self._GetServerInfo)
        self._mcp = create_mcp_server(self._context)
        self._server: Optional[EmbeddedMcpServer] = None
        self._running_port = 0
        self._running_token = ""
        self._error = ""
        self._stopped = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(self.DEBOUNCE_MS)
        self._timer.timeout.connect(self._ApplyNow)

    # ---- 诊断/测试只读属性 ------------------------------------------------
    @property
    def bridge(self) -> McpBridge:
        return self._bridge

    @property
    def server(self) -> Optional[EmbeddedMcpServer]:
        return self._server

    @property
    def timer(self) -> QTimer:
        return self._timer

    @property
    def error(self) -> str:
        return self._error

    def IsRunning(self) -> bool:
        server = self._server
        return bool(server is not None and server.is_alive())

    # ---- 公共契约 ------------------------------------------------------
    def AutoStart(self) -> None:
        """MainView.Init() 末尾调用：Setting.McpEnable=1 时先 EnsureToken 再启动。"""
        try:
            if self._stopped:
                return
            if not bool(Setting.McpEnable.value):
                return
            self._StartServer()
        except Exception as es:  # 永不抛到 Init
            self._error = self._FormatError(es)
            Log.Error("MCP AutoStart 失败: {}".format(self._error))
            try:
                self._NotifyStatus()
            except Exception:
                pass

    def ApplySetting(self) -> None:
        """设置页 after_save 回调：200ms 单次防抖后比较并应用 (enabled, port)。永不外抛。"""
        try:
            if self._stopped:
                return
            self._timer.start(self.DEBOUNCE_MS)
        except Exception as es:
            Log.Error(es)

    def Stop(self) -> None:
        """MainView.Close() 首行调用：先关 bridge 唤醒挂起调用，再停 HTTP；幂等、永不外抛。"""
        self._stopped = True
        try:
            self._timer.stop()
        except Exception:
            pass
        try:
            self._bridge.Close()
        except Exception as es:
            Log.Error(es)
        try:
            self._StopServer()
        except Exception as es:
            Log.Error(es)
        self._error = ""
        try:
            self._NotifyStatus()
        except Exception:
            pass

    def GetStatusText(self) -> str:
        try:
            if self.IsRunning():
                return "运行中：http://127.0.0.1:{}/mcp".format(self._server.port)
        except Exception:
            pass
        if self._error:
            return "启动失败：{}".format(self._error)
        return "未启用"

    # ---- 内部实现 ------------------------------------------------------
    def _ApplyNow(self) -> None:
        """防抖到期：比较 (enabled, port) 与当前运行状态，再决定不动作 / 启动 / 停止 / 重启。"""
        try:
            if self._stopped:
                return
            enabled = bool(Setting.McpEnable.value)
            try:
                port = int(Setting.McpPort.value)
            except Exception:
                port = 0
            if not enabled:
                self._StopServer()
                self._error = ""
                self._NotifyStatus()
                return
            if self.IsRunning() and self._running_port == port:
                return  # (enabled, port) 相同：不重启
            if self.IsRunning():
                self._StopServer()  # 端口变：stop 再 start
            self._StartServer()
        except Exception as es:
            self._error = self._FormatError(es)
            Log.Error("MCP ApplySetting 失败: {}".format(self._error))
            try:
                self._NotifyStatus()
            except Exception:
                pass

    def _ReadPort(self) -> int:
        try:
            port = int(Setting.McpPort.value)
        except Exception:
            port = 0
        if not (1024 <= port <= 65535):
            raise McpServerError("MCP 端口必须在 1024-65535 之间（当前 {}）".format(port))
        return port

    def _EnsureToken(self) -> str:
        """首次启用时生成并保存 token（secrets.token_urlsafe(32)）；已存在不重写。"""
        token = str(Setting.McpToken.value or "")
        if token:
            return token
        token = secrets.token_urlsafe(32)
        try:
            Setting.McpToken.SetValue(token)
        except Exception as exc:
            raise McpServerError("MCP token 保存失败: {}".format(exc)) from exc
        saved = str(Setting.McpToken.value or "")
        if saved != token:
            raise McpServerError("MCP token 保存失败（写入后读回不一致）")
        return saved

    def _WarmTaskHttp(self) -> None:
        """在主线程预热 TaskHttp（首次工具调用前确保其已在主线程构造）。失败只记日志。"""
        try:
            from task.task_http import TaskHttp
            TaskHttp()
        except Exception as es:
            Log.Warn("MCP 预热 TaskHttp 失败: {}".format(es))

    def _StartServer(self) -> bool:
        try:
            if self.IsRunning():
                return True
            port = self._ReadPort()
            token = self._EnsureToken()
            self._WarmTaskHttp()
            server = EmbeddedMcpServer(self._mcp, token, port=port)
            started = False
            try:
                server.start()
                started = True
            finally:
                if not started:
                    try:
                        server.stop()
                    except Exception:
                        pass
            self._server = server
            self._running_port = int(server.port)
            self._running_token = token
            self._error = ""
            self._NotifyStatus()
            return True
        except Exception as es:
            self._server = None
            self._running_port = 0
            self._running_token = ""
            self._error = self._FormatError(es)
            Log.Error("MCP 启动失败: {}".format(self._error))
            try:
                self._NotifyStatus()
            except Exception:
                pass
            return False

    def _StopServer(self) -> None:
        server = self._server
        self._server = None
        self._running_port = 0
        self._running_token = ""
        if server is not None:
            try:
                server.stop()
            except Exception as es:
                Log.Error(es)

    def _GetServerInfo(self) -> dict[str, Any]:
        """get_status 的 mcp 段：运行中用实际端口/URL，否则回退设置里的端口。"""
        server = self._server
        if server is not None and server.is_alive():
            return {
                "server_name": SERVER_NAME,
                "port": int(server.port),
                "url": server.url,
                "server_version": SERVER_VERSION,
            }
        try:
            port = int(Setting.McpPort.value or 0)
        except Exception:
            port = 0
        return {
            "server_name": SERVER_NAME,
            "port": port,
            "url": "http://127.0.0.1:{}/mcp".format(port) if port else "",
            "server_version": SERVER_VERSION,
        }

    def _NotifyStatus(self) -> None:
        """刷新设置页状态（owner.settingView.UpdateMcpStatus 存在时）；异常只记日志。"""
        try:
            owner = self._owner
            view = getattr(owner, "settingView", None) if owner is not None else None
            updater = getattr(view, "UpdateMcpStatus", None) if view is not None else None
            if callable(updater):
                updater()
        except Exception as es:
            Log.Error(es)

    @staticmethod
    def _FormatError(exc: BaseException) -> str:
        text = str(exc).strip()
        return text or type(exc).__name__
