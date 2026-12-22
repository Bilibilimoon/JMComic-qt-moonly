# -*- coding: utf-8 -*-
"""R4 MCP HTTP 服务测试：真实起 Streamable HTTP 服务，验证 initialize / tools/list / tools/call、
401 鉴权、Host/Origin 拒绝、重启与端口占用。

不联网（仅 127.0.0.1 临时端口）、不写盘；tearDown 停掉所有服务线程。
"""
import asyncio
import http.client
import json
import os
import socket
import sys
import threading
import time
import unittest
from typing import Any
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from mcp import Client
from mcp.client.oauth import BearerAuth
from mcp.server import MCPServer

from server.mcp.server import (
    BearerAuthMiddleware,
    EmbeddedMcpServer,
    McpServerError,
    PickFreePort,
    THREAD_NAME,
)
from server.mcp import tools as tools_mod
from server.mcp.tools import McpToolContext, create_mcp_server

TOKEN = "unit-test-token-0123456789abcdef"
PROTOCOL_VERSION = "2026-07-28"

EXPECTED_TOOLS = [
    "get_status", "search", "list_categories", "search_category", "get_book",
    "get_book_comments", "start_download", "get_downloads", "list_local_library", "get_settings",
]


def make_echo_mcp():
    mcp = MCPServer("jmcomic-test", instructions="R4 test server", version="1.0.0", log_level=None)

    @mcp.tool(name="echo", description="测试回显工具")
    def echo(text: str = "hi") -> dict[str, Any]:
        return {"ok": True, "data": {"text": text}}

    return mcp


def http_request(port, method="POST", path="/mcp", auth=None, body=None, host=None, origin=None, timeout=8.0):
    """直连 127.0.0.1 发原始 HTTP 请求；返回 (status, 小写 headers, 文本 body)。"""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    if auth is not None:
        headers["Authorization"] = auth
    if host is not None:
        headers["Host"] = host
    if origin is not None:
        headers["Origin"] = origin
    payload = json.dumps(body).encode("utf-8") if body is not None else None
    try:
        conn.request(method, path, body=payload, headers=headers)
        resp = conn.getresponse()
        data = resp.read(200000)
        status = resp.status
        out_headers = {k.lower(): v for k, v in resp.getheaders()}
    finally:
        conn.close()
    return status, out_headers, data.decode("utf-8", "replace")


def port_open(port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(0.5)
    try:
        return sock.connect_ex(("127.0.0.1", port)) == 0
    finally:
        sock.close()


def _schema(tool):
    schema = getattr(tool, "inputSchema", None)
    if schema is None:
        schema = getattr(tool, "input_schema", None)
    return schema or {}


class McpServerTest(unittest.TestCase):
    def setUp(self):
        self._servers = []

    def tearDown(self):
        for srv in self._servers:
            try:
                srv.stop()
            except Exception:
                pass
        self._servers = []

    def _new_echo(self, port=0, token=TOKEN):
        srv = EmbeddedMcpServer(make_echo_mcp(), token, port=port)
        self._servers.append(srv)
        return srv

    def _call_echo(self, url, text):
        async def flow():
            async with Client(url, auth=BearerAuth(TOKEN)) as client:
                return await client.call_tool("echo", {"text": text})
        return asyncio.run(flow())

    # ---- 中间件单测（不启服务） ------------------------------------------
    def test_bearer_middleware_unit(self):
        async def scenario():
            seen = []

            async def app(scope, receive, send):
                seen.append(scope.get("type"))

            mw = BearerAuthMiddleware(app, "tok")

            async def send_capture(scope):
                sent = []

                async def send(message):
                    sent.append(message)

                await mw(scope, None, send)
                return sent

            # 1) 无 Authorization → 401 + WWW-Authenticate + JSON
            sent = await send_capture({"type": "http", "headers": []})
            self.assertEqual(sent[0]["status"], 401)
            hdrs = {k.decode().lower(): v.decode() for k, v in sent[0]["headers"]}
            self.assertEqual(hdrs.get("www-authenticate"), 'Bearer realm="jmcomic-mcp"')
            self.assertIn("application/json", hdrs.get("content-type", ""))
            body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
            payload = json.loads(body.decode("utf-8"))
            self.assertEqual(payload["error"], "unauthorized")
            self.assertEqual(seen, [])

            # 2) 错 token / 多空格 / 大小写差异 → 401
            for raw in (b"Bearer wrong", b"bearer tok", b"Bearer tok ", b"tok", b"Bearer "):
                sent = await send_capture({"type": "http", "headers": [(b"authorization", raw)]})
                self.assertEqual(sent[0]["status"], 401, raw)
            self.assertEqual(seen, [])

            # 3) 正确 token → 放行到 app
            await mw({"type": "http", "headers": [(b"authorization", b"Bearer tok")]}, None, None)
            self.assertEqual(seen, ["http"])

            # 4) 非 HTTP scope（lifespan）直接放行，不校验 auth
            await mw({"type": "lifespan"}, None, None)
            self.assertEqual(seen, ["http", "lifespan"])

            # 5) 空 token 的中间件绝不放行
            empty = BearerAuthMiddleware(app, "")
            sent = []

            async def send2(message):
                sent.append(message)

            await empty({"type": "http", "headers": [(b"authorization", b"Bearer ")]}, None, send2)
            self.assertEqual(sent[0]["status"], 401)

        asyncio.run(scenario())

    # ---- 真实 HTTP 协议 --------------------------------------------------
    def test_initialize_raw_http_returns_sse(self):
        srv = self._new_echo()
        url = srv.start()
        self.assertEqual(url, "http://127.0.0.1:{}/mcp".format(srv.port))
        body = {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                       "clientInfo": {"name": "unit-test", "version": "1.0"}},
        }
        status, headers, text = http_request(srv.port, "POST", auth="Bearer " + TOKEN, body=body)
        self.assertEqual(status, 200, text[:400])
        self.assertIn("text/event-stream", headers.get("content-type", ""))
        self.assertIn('"jsonrpc"', text)
        self.assertIn('"protocolVersion"', text)
        # 服务端按自身支持的最高版本应答（客户端请求较新版本时允许协商到较低版本）
        self.assertIn('"serverInfo"', text)
        # 不正确 token 同一请求 → 401
        status, headers, _ = http_request(srv.port, "POST", auth="Bearer wrong", body=body)
        self.assertEqual(status, 401)

    def test_client_initialize_tools_list_and_call(self):
        srv = self._new_echo()
        url = srv.start()

        async def flow():
            async with Client(url, auth=BearerAuth(TOKEN)) as client:
                self.assertTrue(client.protocol_version)
                tools = await client.list_tools()
                self.assertEqual([t.name for t in tools.tools], ["echo"])
                self.assertEqual(tools.tools[0].description, "测试回显工具")
                result = await client.call_tool("echo", {"text": "你好 MCP"})
                self.assertEqual(result.structured_content, {"ok": True, "data": {"text": "你好 MCP"}})
                text = "".join(getattr(item, "text", "") for item in (result.content or []))
                self.assertIn("你好 MCP", text)

        asyncio.run(flow())

    def test_401_without_or_wrong_token(self):
        srv = self._new_echo()
        srv.start()
        body = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
        for auth in (None, "Bearer wrong-token", "Token " + TOKEN, "Bearer"):
            status, headers, text = http_request(srv.port, "POST", auth=auth, body=body)
            self.assertEqual(status, 401, auth)
            self.assertEqual(headers.get("www-authenticate"), 'Bearer realm="jmcomic-mcp"')
            payload = json.loads(text)
            self.assertEqual(payload.get("error"), "unauthorized")
            self.assertNotIn(TOKEN, text)
        # 无 auth 的 GET 同样 401（鉴权在 SSE/协议处理之前）
        status, headers, _ = http_request(srv.port, "GET", auth=None)
        self.assertEqual(status, 401)
        self.assertEqual(headers.get("www-authenticate"), 'Bearer realm="jmcomic-mcp"')

    def test_bad_host_and_origin_rejected(self):
        srv = self._new_echo()
        srv.start()
        body = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
        status, _, text = http_request(srv.port, "POST", auth="Bearer " + TOKEN,
                                       host="evil.example", body=body)
        self.assertEqual(status, 421, text[:200])
        self.assertIn("Invalid Host", text)
        status, _, text = http_request(srv.port, "POST", auth="Bearer " + TOKEN,
                                       origin="http://evil.example", body=body)
        self.assertEqual(status, 403, text[:200])
        self.assertIn("Invalid Origin", text)
        # 拒绝 Host/Origin 时正确 token 也不能绕过；同时坏 Host 仍先被鉴权拦截（无 token → 401）
        status, _, _ = http_request(srv.port, "POST", host="evil.example", body=body)
        self.assertEqual(status, 401)

    def test_ten_tools_schema_and_descriptions(self):
        context = McpToolContext(_InlineBridge())
        mcp = create_mcp_server(context)

        async def flow():
            return await mcp.list_tools()

        listed = asyncio.run(flow())
        if hasattr(listed, "tools"):
            listed = listed.tools
        names = sorted(t.name for t in listed)
        self.assertEqual(names, sorted(EXPECTED_TOOLS))
        by_name = {t.name: t for t in listed}
        for name, tool in by_name.items():
            self.assertTrue(tool.description, name)
            self.assertLessEqual(len(tool.description), 160, name)
        self.assertEqual(_schema(by_name["search"]).get("required"), ["query"])
        self.assertEqual(_schema(by_name["get_book"]).get("required"), ["book_id"])
        self.assertEqual(_schema(by_name["start_download"]).get("required"), ["book_id"])
        self.assertEqual(_schema(by_name["get_status"]).get("properties"), {})
        self.assertIn("year", _schema(by_name["search"]).get("properties", {}))
        self.assertIn("chapters", _schema(by_name["start_download"]).get("properties", {}))

    def test_real_tool_call_over_http(self):
        context = McpToolContext(_InlineBridge(), server_info=lambda: {
            "server_name": "jmcomic", "port": 12345,
            "url": "http://127.0.0.1:12345/mcp", "server_version": "1.0.0",
        })
        mcp = create_mcp_server(context)
        srv = EmbeddedMcpServer(mcp, TOKEN, port=0)
        self._servers.append(srv)
        srv.start()
        fake_runtime = _FakeRuntime()
        with mock.patch.object(tools_mod, "runtime", fake_runtime):
            async def flow():
                async with Client(srv.url, auth=BearerAuth(TOKEN)) as client:
                    result = await client.call_tool("get_status", {})
                    payload = result.structured_content
                    self.assertTrue(payload["ok"], payload)
                    data = payload["data"]
                    self.assertEqual(data["user_name"], "tester")
                    self.assertEqual(data["mcp"]["port"], 12345)
                    self.assertNotIn("fake-secret-token", json.dumps(payload, ensure_ascii=False))
                    result2 = await client.call_tool("get_settings", {"keys": ["SavePath"]})
                    payload2 = result2.structured_content
                    self.assertTrue(payload2["ok"], payload2)
                    self.assertEqual(list(payload2["data"]["settings"].keys()), ["SavePath"])
                    result3 = await client.call_tool("get_book", {"book_id": "not-a-number"})
                    self.assertEqual(result3.structured_content["error"]["code"], "INVALID_ARGUMENT")
            asyncio.run(flow())

    # ---- 生命周期 / 端口 -------------------------------------------------
    def test_port_zero_assigns_free_port_and_stop_releases_it(self):
        srv = self._new_echo()
        url = srv.start()
        self.assertGreater(srv.port, 0)
        self.assertEqual(url, "http://127.0.0.1:{}/mcp".format(srv.port))
        self.assertTrue(srv.is_alive())
        self.assertEqual(srv._thread.name, THREAD_NAME)
        self.assertTrue(srv._thread.daemon)
        self.assertTrue(port_open(srv.port))
        srv.stop()
        self.assertFalse(srv.is_alive())
        self.assertFalse(port_open(srv.port))
        srv.stop()  # 幂等
        self.assertFalse(srv.is_alive())

    def test_start_twice_raises_and_can_restart_after_stop(self):
        srv = self._new_echo()
        srv.start()
        with self.assertRaises(McpServerError):
            srv.start()
        srv.stop()
        self.assertFalse(srv.is_alive())
        url = srv.start()  # stop 后可重复 start
        self.assertTrue(srv.is_alive())
        self.assertTrue(port_open(srv.port))
        self.assertTrue(url.endswith("/mcp"))
        srv.stop()

    def test_restart_cycles_reuses_port(self):
        srv = self._new_echo()
        url = srv.start()
        port = srv.port
        for cycle in range(3):
            result = self._call_echo(url, "cycle-{}".format(cycle))
            self.assertEqual(result.structured_content, {"ok": True, "data": {"text": "cycle-{}".format(cycle)}})
            srv.stop()
            self.assertFalse(srv.is_alive())
            self.assertFalse(port_open(port))
            url2 = srv.start()
            self.assertEqual(srv.port, port)
            self.assertEqual(url2, url)
            self.assertTrue(srv.is_alive())
            self.assertEqual(srv._thread.name, THREAD_NAME)
        srv.stop()

    def test_port_conflict_gives_clear_error_then_recovers(self):
        blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(1)
        port = blocker.getsockname()[1]
        srv = self._new_echo(port=port)
        try:
            with self.assertRaises(McpServerError) as ctx:
                srv.start()
            message = str(ctx.exception)
            self.assertIn("占用", message)
            self.assertIn(str(port), message)
            self.assertFalse(srv.is_alive())
            self.assertTrue(port_open(port))  # blocker 还占着
        finally:
            blocker.close()
        # 释放后可恢复启动
        url = srv.start()
        self.assertEqual(srv.port, port)
        self.assertEqual(url, "http://127.0.0.1:{}/mcp".format(port))
        self.assertEqual(self._call_echo(url, "recovered").structured_content["data"]["text"], "recovered")
        srv.stop()

    def test_ensure_port_available_helper(self):
        blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(1)
        port = blocker.getsockname()[1]
        try:
            with self.assertRaises(McpServerError):
                from server.mcp.server import EnsurePortAvailable
                EnsurePortAvailable("127.0.0.1", port)
        finally:
            blocker.close()
        free = PickFreePort()
        self.assertGreater(free, 0)
        from server.mcp.server import EnsurePortAvailable
        EnsurePortAvailable("127.0.0.1", free)  # 不抛即通过

    def test_only_loopback_host_allowed(self):
        with self.assertRaises(McpServerError):
            EmbeddedMcpServer(make_echo_mcp(), TOKEN, port=0, host="0.0.0.0")

    def test_stop_leaves_no_http_thread(self):
        srv = self._new_echo()
        srv.start()
        self.assertTrue(any(t.name == THREAD_NAME for t in threading.enumerate()))
        srv.stop()
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and any(t.name == THREAD_NAME for t in threading.enumerate()):
            time.sleep(0.01)
        self.assertFalse(any(t.name == THREAD_NAME for t in threading.enumerate()))


# ---- 简易运行时替身（给真实 HTTP 的 get_status/get_settings 用） ----------
class _FakeUser:
    isLogin = True
    jwttoken = "fake-secret-token"
    uid = "42"
    userName = "tester"
    level = 3

    @property
    def token(self):
        return self.jwttoken


class _FakeOwner:
    language = 1
    user = _FakeUser()


class _FakeRuntime(tools_mod.McpRuntime):
    def QtOwner(self):
        return _FakeOwner()


class _InlineBridge:
    closed = False

    def Call(self, fn, *args, timeout=15.0):
        return fn(*args)


if __name__ == "__main__":
    unittest.main()
