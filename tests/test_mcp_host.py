# -*- coding: utf-8 -*-
"""R4 MCP 宿主测试：McpHost 的 token 生成/持久化、200ms 防抖、启停、端口切换、状态文本与失败保留设置。

临时配置目录 + 临时端口（127.0.0.1）；不联网，tearDown 停掉所有 host / 临时端口。
"""
import http.client
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from PySide6.QtCore import QCoreApplication, QSettings
from PySide6.QtWidgets import QApplication

APP = QApplication.instance() or QApplication([])

from config.setting import Setting, SettingValue
from server.mcp import tools as tools_mod
from server.mcp.bridge import McpClosedError
from server.mcp.host import McpHost
import server.mcp.host as host_mod
from server.mcp.server import PickFreePort, THREAD_NAME
from server.mcp.tools import create_tools


def snapshot_settings():
    return {
        name: (getattr(Setting, name)._value, getattr(Setting, name).setV, getattr(Setting, name).autoValue)
        for name in dir(Setting) if isinstance(getattr(Setting, name), SettingValue)
    }


def restore_settings(snap):
    for name, (value, setV, autoValue) in snap.items():
        item = getattr(Setting, name)
        item._value = value
        item.setV = setV
        item.autoValue = autoValue


def port_open(port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(0.5)
    try:
        return sock.connect_ex(("127.0.0.1", port)) == 0
    finally:
        sock.close()


def post_initialize(port, token=None, timeout=5.0):
    """向运行中的 MCP 服务发原始 initialize；返回 (status, text)。"""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    body = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2026-07-28", "capabilities": {},
                       "clientInfo": {"name": "host-test", "version": "1.0"}}}
    try:
        conn.request("POST", "/mcp", body=json.dumps(body).encode("utf-8"), headers=headers)
        resp = conn.getresponse()
        data = resp.read(200000)
        return resp.status, data.decode("utf-8", "replace")
    finally:
        conn.close()


class FakeSettingView:
    def __init__(self, error=None):
        self.calls = 0
        self.error = error

    def UpdateMcpStatus(self):
        self.calls += 1
        if self.error is not None:
            raise self.error


class FakeOwner:
    def __init__(self, error=None):
        self.settingView = FakeSettingView(error=error)


class _BadToken:
    """模拟写盘失败/读回不一致的 McpToken 设置项。"""

    def __init__(self, readback=None):
        self._value = ""
        self.setV = ""
        self.readback = readback

    @property
    def value(self):
        return self._value

    def SetValue(self, value):
        if self.readback is None:
            raise RuntimeError("disk full")
        self._value = self.readback


class _BoomServer:
    def __init__(self, *args, **kwargs):
        self.stopped = 0

    def start(self, timeout=15.0):
        raise RuntimeError("boom-start")

    def stop(self, timeout=3.0):
        self.stopped += 1

    def is_alive(self):
        return False


class McpHostCase(unittest.TestCase):
    def setUp(self):
        self._snap = snapshot_settings()
        self.tmpDir = tempfile.mkdtemp(prefix="jm-r4-mcp-host-")
        self._cfgPatcher = mock.patch.object(Setting, "GetConfigPath", return_value=self.tmpDir)
        self._cfgPatcher.start()
        Setting.InitLoadSetting()
        self.owner = FakeOwner()
        self._hosts = []

    def tearDown(self):
        for host in reversed(self._hosts):
            try:
                host.Stop()
            except Exception:
                pass
        self._cfgPatcher.stop()
        restore_settings(self._snap)
        shutil.rmtree(self.tmpDir, ignore_errors=True)

    # ---- 工具 -----------------------------------------------------------
    def make_host(self, owner="default"):
        if owner == "default":
            owner = self.owner
        host = McpHost(owner)
        self._hosts.append(host)
        return host

    def enable_on(self, port=None):
        if port is None:
            port = PickFreePort()
        Setting.McpPort.SetValue(port)
        Setting.McpEnable.SetValue(1)
        return port

    def pump(self, seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            QCoreApplication.processEvents()
            time.sleep(0.01)

    def pump_until(self, predicate, timeout=5.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            QCoreApplication.processEvents()
            if predicate():
                return True
            time.sleep(0.01)
        return bool(predicate())

    def config_ini_path(self):
        return os.path.join(self.tmpDir, "config.ini")

    def read_config(self, key, default=None):
        s = QSettings(self.config_ini_path(), QSettings.Format.IniFormat)
        value = s.value(key, default)
        del s
        return value


class ConstructAndDisabledTest(McpHostCase):
    def test_construct_does_not_start_or_write(self):
        host = self.make_host()
        self.assertFalse(host.IsRunning())
        self.assertEqual(host.GetStatusText(), "未启用")
        self.assertIsNone(host.server)
        self.assertEqual(host.error, "")
        self.assertFalse(host.timer.isActive())
        self.assertTrue(host.timer.isSingleShot())
        self.assertEqual(host.timer.interval(), 200)
        self.assertFalse(host.bridge.closed)
        self.assertFalse(os.path.exists(self.config_ini_path()))
        self.assertFalse(any(t.name == THREAD_NAME for t in threading.enumerate()))

    def test_autostart_disabled_does_nothing(self):
        host = self.make_host()
        host.AutoStart()
        self.assertFalse(host.IsRunning())
        self.assertIsNone(host.server)
        self.assertEqual(host.GetStatusText(), "未启用")
        self.assertEqual(Setting.McpToken.value, "")
        self.assertFalse(host.timer.isActive())
        self.assertFalse(os.path.exists(self.config_ini_path()))

    def test_no_owner_does_not_crash(self):
        host = self.make_host(owner=None)
        host.AutoStart()  # 未启用
        self.assertEqual(host.GetStatusText(), "未启用")
        host.AutoStart()  # 再调一次也不崩
        host.Stop()

    def test_stop_before_start_blocks_later_auto_start_and_apply(self):
        host = self.make_host()
        host.Stop()
        host.Stop()  # 幂等
        port = PickFreePort()
        Setting.McpPort.SetValue(port)
        Setting.McpEnable.SetValue(1)
        host.AutoStart()
        host.ApplySetting()
        self.pump(0.4)
        self.assertIsNone(host.server)
        self.assertFalse(host.IsRunning())
        self.assertEqual(host.GetStatusText(), "未启用")
        self.assertFalse(port_open(port))


class AutoStartTest(McpHostCase):
    def test_autostart_enabled_generates_token_and_serves(self):
        port = self.enable_on()
        host = self.make_host()
        host.AutoStart()
        self.assertTrue(host.IsRunning())
        self.assertIsNotNone(host.server)
        self.assertEqual(host.server.port, port)
        token = Setting.McpToken.value
        self.assertIsInstance(token, str)
        self.assertGreaterEqual(len(token), 32)
        self.assertNotIn(" ", token)
        self.assertEqual(self.read_config("McpSetting/McpToken"), token)
        self.assertEqual(self.read_config("McpSetting/McpEnable"), 1)
        self.assertEqual(host.GetStatusText(), "运行中：http://127.0.0.1:{}/mcp".format(port))
        self.assertGreaterEqual(self.owner.settingView.calls, 1)
        # 生成的 token 真能鉴权；无 token 401
        status, _ = post_initialize(port, token)
        self.assertEqual(status, 200)
        status, _ = post_initialize(port, None)
        self.assertEqual(status, 401)
        # 再次 AutoStart 不重启（幂等）
        srv = host.server
        host.AutoStart()
        self.assertIs(host.server, srv)
        self.assertTrue(srv.is_alive())

    def test_existing_token_is_not_rewritten(self):
        token = "preset-token-0123456789abcdefghijklmnopqrstuvwxyz"
        Setting.McpToken.SetValue(token)
        port = self.enable_on()
        host = self.make_host()
        host.AutoStart()
        self.assertTrue(host.IsRunning())
        self.assertEqual(Setting.McpToken.value, token)
        self.assertEqual(self.read_config("McpSetting/McpToken"), token)
        status, _ = post_initialize(port, token)
        self.assertEqual(status, 200)

    def test_occupied_port_fails_clearly_keeps_enable_then_recovers(self):
        blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(1)
        port = blocker.getsockname()[1]
        Setting.McpPort.SetValue(port)
        Setting.McpEnable.SetValue(1)
        host = self.make_host()
        try:
            host.AutoStart()
            self.assertFalse(host.IsRunning())
            self.assertIsNone(host.server)
            text = host.GetStatusText()
            self.assertTrue(text.startswith("启动失败："), text)
            self.assertIn("占用", text)
            self.assertEqual(text, "启动失败：" + host.error)
            self.assertEqual(int(Setting.McpEnable.value), 1)  # 失败不改设置
            self.assertTrue(Setting.McpToken.value)  # token 已生成
            self.assertGreaterEqual(self.owner.settingView.calls, 1)
        finally:
            blocker.close()
        host.ApplySetting()
        self.assertTrue(self.pump_until(host.IsRunning, 5.0), host.GetStatusText())
        self.assertEqual(host.GetStatusText(), "运行中：http://127.0.0.1:{}/mcp".format(port))

    def test_unexpected_start_exception_never_raises(self):
        self.enable_on()
        host = self.make_host()
        with mock.patch.object(host_mod, "EmbeddedMcpServer", _BoomServer):
            host.AutoStart()
            self.assertFalse(host.IsRunning())
            self.assertEqual(host.GetStatusText(), "启动失败：boom-start")
            self.assertEqual(host.error, "boom-start")
            self.assertEqual(int(Setting.McpEnable.value), 1)
            self.assertIsNone(host.server)
            self.assertFalse(host._StartServer())
            self.assertEqual(host.error, "boom-start")

    def test_invalid_port_reports_error_and_keeps_enable(self):
        Setting.McpEnable.SetValue(1)
        Setting.McpPort._value = 80  # 绕过 SettingValue 夹取，模拟坏配置
        host = self.make_host()
        host.AutoStart()
        self.assertFalse(host.IsRunning())
        text = host.GetStatusText()
        self.assertTrue(text.startswith("启动失败："), text)
        self.assertIn("1024-65535", text)
        self.assertEqual(int(Setting.McpEnable.value), 1)
        # ApplySetting 同样只记录错误、不外抛
        host.ApplySetting()
        self.pump(0.35)
        self.assertFalse(host.IsRunning())
        self.assertTrue(host.GetStatusText().startswith("启动失败："))
        self.assertEqual(int(Setting.McpEnable.value), 1)

    def test_token_save_failure_is_reported(self):
        self.enable_on()
        host = self.make_host()
        with mock.patch.object(Setting, "McpToken", _BadToken()):
            host.AutoStart()
            self.assertFalse(host.IsRunning())
            text = host.GetStatusText()
            self.assertTrue(text.startswith("启动失败："), text)
            self.assertIn("token 保存失败", text)
            self.assertIn("disk full", text)
            self.assertEqual(int(Setting.McpEnable.value), 1)

    def test_token_readback_mismatch_is_reported(self):
        self.enable_on()
        host = self.make_host()
        with mock.patch.object(Setting, "McpToken", _BadToken(readback="different")):
            host.AutoStart()
            self.assertFalse(host.IsRunning())
            self.assertIn("token 保存失败", host.error)

    def test_notify_status_exception_is_swallowed(self):
        self.owner = FakeOwner(error=RuntimeError("ui boom"))
        port = self.enable_on()
        host = self.make_host()
        host.AutoStart()  # 不应抛
        self.assertTrue(host.IsRunning())
        self.assertEqual(host.GetStatusText(), "运行中：http://127.0.0.1:{}/mcp".format(port))
        host.Stop()  # 不应抛
        self.assertFalse(host.IsRunning())

    def test_owner_without_setting_view_is_ok(self):
        self.owner = SimpleNamespace()
        self.enable_on()
        host = self.make_host()
        host.AutoStart()
        self.assertTrue(host.IsRunning())


class ApplySettingTest(McpHostCase):
    def test_debounce_200ms_single_start(self):
        port = self.enable_on()
        host = self.make_host()
        calls = []
        orig_start = host._StartServer

        def counting_start():
            calls.append(time.monotonic())
            return orig_start()

        with mock.patch.object(host, "_StartServer", side_effect=counting_start):
            for _ in range(3):
                host.ApplySetting()
            self.assertTrue(host.timer.isActive())
            self.assertIsNone(host.server)
            self.pump(0.08)
            self.assertIsNone(host.server)
            self.assertEqual(len(calls), 0)
            self.assertTrue(self.pump_until(lambda: host.server is not None, 5.0), host.GetStatusText())
            self.pump(0.05)
            self.assertEqual(len(calls), 1)
            self.assertFalse(host.timer.isActive())
        self.assertEqual(host.server.port, port)

    def test_same_settings_do_not_restart(self):
        self.enable_on()
        host = self.make_host()
        host.AutoStart()
        srv = host.server
        with mock.patch.object(host, "_StartServer") as start, mock.patch.object(host, "_StopServer") as stop:
            host.ApplySetting()
            self.pump(0.4)
            start.assert_not_called()
            stop.assert_not_called()
        self.assertIs(host.server, srv)
        self.assertTrue(srv.is_alive())

    def test_port_change_restarts_on_new_port(self):
        old_port = self.enable_on()
        host = self.make_host()
        host.AutoStart()
        srv_old = host.server
        new_port = PickFreePort()
        self.assertNotEqual(new_port, old_port)
        Setting.McpPort.SetValue(new_port)
        host.ApplySetting()
        self.assertTrue(self.pump_until(lambda: host.IsRunning() and host.server is not srv_old, 5.0),
                        host.GetStatusText())
        self.assertEqual(host.server.port, new_port)
        self.assertFalse(srv_old.is_alive())
        self.assertFalse(port_open(old_port))
        self.assertTrue(port_open(new_port))
        self.assertEqual(host.GetStatusText(), "运行中：http://127.0.0.1:{}/mcp".format(new_port))
        status, _ = post_initialize(new_port, Setting.McpToken.value)
        self.assertEqual(status, 200)

    def test_disable_stops_http_only_and_reenable_uses_same_bridge(self):
        port = self.enable_on()
        host = self.make_host()
        host.AutoStart()
        bridge = host.bridge
        Setting.McpEnable.SetValue(0)
        host.ApplySetting()
        self.assertTrue(self.pump_until(lambda: not host.IsRunning(), 5.0))
        self.assertIsNone(host.server)
        self.assertEqual(host.GetStatusText(), "未启用")
        self.assertFalse(bridge.closed)
        self.assertFalse(port_open(port))
        self.assertEqual(bridge.Call(lambda: 42), 42)  # 桥仍可用（主线程直连）
        # 重新启用：同一 bridge，新起服务
        Setting.McpEnable.SetValue(1)
        host.ApplySetting()
        self.assertTrue(self.pump_until(host.IsRunning, 5.0), host.GetStatusText())
        self.assertIs(host.bridge, bridge)
        self.assertFalse(bridge.closed)
        self.assertEqual(host.server.port, port)
        self.assertEqual(host.GetStatusText(), "运行中：http://127.0.0.1:{}/mcp".format(port))

    def test_disable_when_not_running_is_friendly(self):
        host = self.make_host()
        Setting.McpEnable.SetValue(0)
        host.ApplySetting()
        self.pump(0.35)
        self.assertEqual(host.GetStatusText(), "未启用")
        self.assertIsNone(host.server)
        self.assertEqual(host.error, "")

    def test_disabled_after_failed_start_clears_error(self):
        Setting.McpEnable.SetValue(1)
        Setting.McpPort._value = 80
        host = self.make_host()
        host.AutoStart()
        self.assertTrue(host.GetStatusText().startswith("启动失败："))
        Setting.McpEnable.SetValue(0)
        host.ApplySetting()
        self.pump(0.35)
        self.assertEqual(host.GetStatusText(), "未启用")
        self.assertEqual(host.error, "")

    def test_occupied_port_on_apply_setting_is_reported_without_raise(self):
        blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(1)
        port = blocker.getsockname()[1]
        try:
            self.enable_on(port)
            host = self.make_host()
            host.ApplySetting()
            self.pump(0.35)
            self.assertFalse(host.IsRunning())
            self.assertTrue(host.GetStatusText().startswith("启动失败："))
            self.assertIn("占用", host.error)
            self.assertEqual(int(Setting.McpEnable.value), 1)
        finally:
            blocker.close()
        host.ApplySetting()
        self.assertTrue(self.pump_until(host.IsRunning, 5.0), host.GetStatusText())


class StopTest(McpHostCase):
    def test_stop_is_idempotent_and_releases_port(self):
        port = self.enable_on()
        host = self.make_host()
        host.AutoStart()
        self.assertTrue(host.IsRunning())
        host.Stop()
        self.assertFalse(host.IsRunning())
        self.assertIsNone(host.server)
        self.assertTrue(host.bridge.closed)
        self.assertFalse(port_open(port))
        self.assertEqual(host.GetStatusText(), "未启用")
        host.Stop()
        host.Stop()
        self.assertFalse(host.IsRunning())
        # Stop 之后 AutoStart/ApplySetting 都不再启动
        host.AutoStart()
        host.ApplySetting()
        self.pump(0.4)
        self.assertIsNone(host.server)
        self.assertFalse(port_open(port))
        self.assertFalse(any(t.name == THREAD_NAME for t in threading.enumerate()))

    def test_stop_wakes_pending_bridge_call_without_event_pumping(self):
        host = self.make_host()
        out = {}

        def worker():
            try:
                host.bridge.Call(lambda: time.sleep(0.05), timeout=30)
            except BaseException as exc:
                out["exc"] = exc

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and host.bridge.pending_count != 1:
            time.sleep(0.005)  # 故意不 processEvents：投递还在队列里，调用处于挂起
        self.assertEqual(host.bridge.pending_count, 1)
        began = time.monotonic()
        host.Stop()
        thread.join(2.0)
        elapsed = time.monotonic() - began
        self.assertFalse(thread.is_alive(), "Stop 未唤醒挂起的 bridge.Call")
        self.assertLess(elapsed, 1.5)
        self.assertIsInstance(out.get("exc"), McpClosedError)
        self.pump(0.05)  # 冲刷残留的 Qt 排队事件（迟到 dispatch 应被安全丢弃）

    def test_stop_survives_bridge_close_error(self):
        host = self.make_host()
        with mock.patch.object(host.bridge, "Close", side_effect=RuntimeError("close boom")):
            host.Stop()  # 不应抛
        self.assertFalse(host.IsRunning())
        self.assertEqual(host.GetStatusText(), "未启用")

    def test_stop_during_active_tool_wait_returns_stopping(self):
        # get_status 走 bridge：worker 等待时 Stop（不泵事件），应迅速以 MCP_STOPPING 结束
        host = self.make_host()
        tools = create_tools(host._context)
        out = {}

        def worker():
            out["env"] = tools.get_status()

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and host.bridge.pending_count != 1:
            time.sleep(0.005)
        self.assertEqual(host.bridge.pending_count, 1)
        host.Stop()
        thread.join(2.0)
        self.assertFalse(thread.is_alive())
        self.assertIs(out["env"]["ok"], False)
        self.assertEqual(out["env"]["error"]["code"], "MCP_STOPPING")


class ServerInfoAndStatusToolTest(McpHostCase):
    def test_server_info_fallback_when_not_running(self):
        Setting.McpPort.SetValue(23456)
        host = self.make_host()
        info = host._context.GetServerInfo()
        self.assertEqual(info, {"server_name": "jmcomic", "port": 23456,
                                "url": "http://127.0.0.1:23456/mcp", "server_version": "1.0.0"})

    def test_server_info_and_get_status_tool_use_actual_port(self):
        port = self.enable_on()
        host = self.make_host()
        host.AutoStart()
        info = host._context.GetServerInfo()
        self.assertEqual(info["port"], host.server.port)
        self.assertEqual(info["url"], "http://127.0.0.1:{}/mcp".format(host.server.port))
        self.assertEqual(info["server_name"], "jmcomic")

        class _User:
            isLogin = False
            jwttoken = ""
            uid = ""
            userName = ""
            level = 0
            token = ""

        class _Owner:
            language = 1
            user = _User()

        class _Runtime(tools_mod.McpRuntime):
            def QtOwner(self):
                return _Owner()

        with mock.patch.object(tools_mod, "runtime", _Runtime()):
            env = create_tools(host._context).get_status()
        self.assertIs(env["ok"], True, env)
        data = env["data"]
        self.assertEqual(data["mcp"]["port"], host.server.port)
        self.assertEqual(data["mcp"]["url"], "http://127.0.0.1:{}/mcp".format(port))
        token = Setting.McpToken.value
        self.assertNotIn(token, json.dumps(env, ensure_ascii=False))
        self.assertIs(data["token_present"], False)


if __name__ == "__main__":
    unittest.main()
