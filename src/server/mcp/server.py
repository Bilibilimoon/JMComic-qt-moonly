# -*- coding: utf-8 -*-
"""MCP Streamable HTTP 内嵌服务（官方 mcp SDK，仅本机 127.0.0.1 + Bearer 鉴权）。

只由 ``server.mcp.host.McpHost`` 在主线程按需启停；导入本模块不会启动线程或写盘。
每次 start() 都会重新调用 ``MCPServer.streamable_http_app()``（session manager 只能 run 一次），
uvicorn 跑在名为 ``jm-mcp-http`` 的后台守护线程的独立 asyncio loop 里。
"""
from __future__ import annotations

import asyncio
import hmac
import socket
import threading
import time
from typing import Any, Optional

import uvicorn
from starlette.datastructures import Headers
from starlette.responses import JSONResponse

from tools.log import Log


MCP_HOST = "127.0.0.1"
MCP_PATH = "/mcp"
THREAD_NAME = "jm-mcp-http"
DEFAULT_START_TIMEOUT = 15.0


class McpServerError(RuntimeError):
    """MCP HTTP 服务启动 / 运行失败（端口占用、线程早退、启动超时等）。"""


class BearerAuthMiddleware:
    """纯 ASGI Bearer 鉴权中间件。

    - 只校验 HTTP scope 的 ``Authorization`` 是否精确等于 ``Bearer <token>``（常数时间比较）；
    - 失败返回 401 + ``WWW-Authenticate: Bearer realm="jmcomic-mcp"`` + JSON；
    - 非 HTTP scope（lifespan）原样放行。
    不使用 BaseHTTPMiddleware，避免破坏 SSE 流式响应。
    """

    def __init__(self, app: Any, token: str) -> None:
        self.app = app
        self.token = str(token or "")
        self._expected = ("Bearer " + self.token).encode("utf-8")

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        got = (headers.get("authorization") or "").encode("utf-8", "replace")
        # token 为空时绝不放行（host 启动前一定 EnsureToken）
        authorized = bool(self.token) and hmac.compare_digest(got, self._expected)
        if not authorized:
            resp = JSONResponse(
                {"error": "unauthorized", "detail": "Authorization: Bearer <token> required"},
                status_code=401,
                headers={"WWW-Authenticate": 'Bearer realm="jmcomic-mcp"'},
            )
            await resp(scope, receive, send)
            return
        await self.app(scope, receive, send)


def _MakeProbeSocket() -> socket.socket:
    """创建用于端口可用性探测的 TCP socket（Windows 上独占地址，避免 SO_REUSEADDR 假可用）。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
    if exclusive is not None:
        try:
            sock.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        except OSError:
            pass
    return sock


def PickFreePort(host: str = MCP_HOST) -> int:
    """让系统挑一个当前空闲的本机端口。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


def EnsurePortAvailable(host: str, port: int) -> None:
    """在真正启动前探测端口；被占用时抛带清晰中文信息的 McpServerError。"""
    if not isinstance(port, int) or isinstance(port, bool) or not (1 <= port <= 65535):
        raise McpServerError("MCP 端口无效: {!r}".format(port))
    sock = _MakeProbeSocket()
    try:
        sock.settimeout(2.0)
        sock.bind((host, int(port)))
    except OSError as exc:
        raise McpServerError("端口 {}:{} 已被占用或不可用（{}）".format(host, port, exc)) from exc
    finally:
        sock.close()


class EmbeddedMcpServer:
    """在独立守护线程的独立 asyncio loop 中运行官方 Streamable HTTP MCP 服务。

    ``server`` 是 MCPServer 实例（复用同一个注册表）；每次 ``start()`` 都重新生成
    ``streamable_http_app()`` 并挂上新的 Bearer 中间件。``port=0`` 时自动选择空闲端口，
    启动成功后 ``self.port`` / ``self.url`` 暴露实际值。
    """

    def __init__(self, server: Any, token: str, port: int = 0, host: str = MCP_HOST,
                 path: str = MCP_PATH) -> None:
        self.server = server
        self.token = str(token or "")
        if host != MCP_HOST:
            raise McpServerError("MCP 服务只允许绑定本机回环地址 {}，不接受 host={!r}".format(MCP_HOST, host))
        self.host = host
        self.path = path
        self.port = int(port or 0)
        self._http: Optional[uvicorn.Server] = None
        self._thread: Optional[threading.Thread] = None
        self._app: Any = None
        self._startupError: Any = None
        self._lock = threading.RLock()

    @property
    def url(self) -> str:
        return "http://{}:{}{}".format(self.host, self.port, self.path)

    def is_alive(self) -> bool:
        thread = self._thread
        return bool(thread is not None and thread.is_alive())

    def _ResetAfterFailure(self) -> None:
        self._http = None
        self._thread = None
        self._app = None

    def _serve(self, http: uvicorn.Server) -> None:
        try:
            asyncio.run(http.serve())
        except SystemExit as exc:
            if not getattr(http, "started", False):
                self._startupError = "uvicorn 启动失败（端口可能已被占用，exit code {}）".format(
                    getattr(exc, "code", exc))
        except BaseException as exc:  # noqa: BLE001 - 线程里不能把异常丢给无人接收的 stderr
            if not getattr(http, "started", False):
                self._startupError = "{}: {}".format(type(exc).__name__, exc)
            if not isinstance(exc, (KeyboardInterrupt, SystemExit)):
                Log.Error("MCP HTTP 线程异常: {}".format(exc))

    def start(self, timeout: float = DEFAULT_START_TIMEOUT) -> str:
        """启动后台 HTTP 服务并等待 uvicorn 就绪；返回实际访问 URL。失败抛 McpServerError。"""
        with self._lock:
            if self.is_alive():
                raise McpServerError("MCP HTTP 服务已在运行")
            self._startupError = None
            port = int(self.port or 0)
            if port <= 0:
                try:
                    port = PickFreePort(self.host)
                except OSError as exc:
                    raise McpServerError("无法分配空闲端口: {}".format(exc)) from exc
            EnsurePortAvailable(self.host, port)

            try:
                app = self.server.streamable_http_app(
                    streamable_http_path=self.path,
                    stateless_http=True,
                    host=self.host,
                )
                app.add_middleware(BearerAuthMiddleware, token=self.token)
            except Exception as exc:
                raise McpServerError("创建 MCP HTTP 应用失败: {}".format(exc)) from exc

            try:
                config = uvicorn.Config(
                    app,
                    host=self.host,
                    port=port,
                    loop="asyncio",
                    log_level="warning",
                    log_config=None,
                    access_log=False,
                    timeout_graceful_shutdown=5,
                )
                http = uvicorn.Server(config)
            except Exception as exc:
                raise McpServerError("创建 uvicorn 配置失败: {}".format(exc)) from exc

            thread = threading.Thread(target=self._serve, args=(http,), name=THREAD_NAME, daemon=True)
            self._http = http
            self._thread = thread
            self._app = app
            self.port = port
            try:
                thread.start()
            except Exception as exc:
                self._ResetAfterFailure()
                raise McpServerError("启动 MCP HTTP 线程失败: {}".format(exc)) from exc

            deadline = time.monotonic() + max(0.1, float(timeout))
            while not getattr(http, "started", False):
                if not thread.is_alive():
                    err = self._startupError
                    self._ResetAfterFailure()
                    raise McpServerError("MCP HTTP 服务启动失败: {}".format(err or "uvicorn 线程提前退出"))
                if time.monotonic() > deadline:
                    self._AbortStart(http, thread)
                    raise McpServerError("MCP HTTP 服务启动超时（{} 秒）".format(timeout))
                time.sleep(0.01)
            return self.url

    def _AbortStart(self, http: uvicorn.Server, thread: threading.Thread) -> None:
        try:
            http.should_exit = True
        except Exception:
            pass
        thread.join(1.0)
        if thread.is_alive():
            try:
                http.force_exit = True
            except Exception:
                pass
            thread.join(2.0)
        self._ResetAfterFailure()

    def stop(self, timeout: float = 3.0) -> None:
        """优雅停止（优雅退出最多等 timeout，超时 force_exit）；幂等、可重复 start/stop。"""
        with self._lock:
            http = self._http
            thread = self._thread
            self._http = None
            self._thread = None
            self._app = None
        if http is None or thread is None:
            return
        try:
            http.should_exit = True
        except Exception:
            pass
        if thread is not threading.current_thread():
            thread.join(timeout)
            if thread.is_alive():
                try:
                    http.force_exit = True
                except Exception:
                    pass
                thread.join(2.0)
        if thread.is_alive():
            Log.Warn("MCP HTTP 线程停止超时，仍在运行")

    def join(self, timeout: float = 3.0) -> None:
        """等待后台 HTTP 线程退出（测试用）。"""
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)
