# -*- coding: utf-8 -*-
"""R4 MCP 桥测试：worker→主线程执行、异常透传、超时、Close 立即失败、关闭后拒绝。

只用标准库 unittest + 已有 PySide6；不联网、不写盘。
运行： .venv/Scripts/python.exe -X utf8 -m unittest tests.test_mcp_bridge -v
"""
import os
import sys
import threading
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

APP = QApplication.instance() or QApplication([])
MAIN_TID = threading.get_ident()

from server.mcp.bridge import (
    McpBridge,
    McpClosedError,
    McpError,
    McpTimeoutError,
)


def pump_until(predicate, timeout=5.0):
    """在主线程泵 Qt 事件直到 predicate 为真（或超时）。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.003)
    QCoreApplication.processEvents()
    return bool(predicate())


def run_worker(fn):
    """在后台线程执行 fn()，返回 (thread, holder)；holder 里放 result 或 error。"""
    holder = {}

    def target():
        try:
            holder["result"] = fn()
        except BaseException as exc:  # noqa: BLE001 - 测试要看到 worker 捕获的内容
            holder["error"] = exc

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    return thread, holder


class McpBridgeTest(unittest.TestCase):
    def setUp(self):
        self.bridge = McpBridge()

    def tearDown(self):
        self.bridge.Close()
        QCoreApplication.processEvents()

    # ---- 基本：worker → 主线程执行并返回 ---------------------------------
    def test_worker_call_runs_on_main_thread_and_returns(self):
        def job(x, y=0):
            return (threading.get_ident(), x + y)

        thread, holder = run_worker(lambda: self.bridge.Call(job, 40, 2, timeout=3.0))
        self.assertTrue(pump_until(lambda: not thread.is_alive()), "worker 未在超时内结束")
        self.assertNotIn("error", holder, holder.get("error"))
        self.assertEqual(holder["result"], (MAIN_TID, 42))
        self.assertEqual(self.bridge.pending_count, 0)

    def test_same_thread_call_executes_directly(self):
        seen = []

        def job():
            seen.append(threading.get_ident())
            return "direct"

        self.assertEqual(self.bridge.Call(job), "direct")
        self.assertEqual(seen, [MAIN_TID])  # 没有经过事件循环，立即执行
        self.assertEqual(self.bridge.pending_count, 0)

    def test_same_thread_exception_propagates(self):
        def boom():
            raise RuntimeError("direct-boom")

        with self.assertRaises(RuntimeError) as ctx:
            self.bridge.Call(boom)
        self.assertEqual(str(ctx.exception), "direct-boom")

    def test_worker_call_exception_propagates(self):
        def boom():
            raise ValueError("worker-boom")

        thread, holder = run_worker(lambda: self.bridge.Call(boom, timeout=3.0))
        self.assertTrue(pump_until(lambda: not thread.is_alive()))
        self.assertIsInstance(holder.get("error"), ValueError)
        self.assertEqual(str(holder["error"]), "worker-boom")
        self.assertEqual(self.bridge.pending_count, 0)

    def test_worker_call_base_exception_propagates(self):
        class CustomBase(BaseException):
            pass

        def boom():
            raise CustomBase("base-boom")

        thread, holder = run_worker(lambda: self.bridge.Call(boom, timeout=3.0))
        self.assertTrue(pump_until(lambda: not thread.is_alive()))
        self.assertIsInstance(holder.get("error"), CustomBase)
        self.assertEqual(str(holder["error"]), "base-boom")

    # ---- 超时 ------------------------------------------------------------
    def test_timeout_raises_and_pending_removed(self):
        thread, holder = run_worker(lambda: self.bridge.Call(lambda: "never", timeout=0.05))
        thread.join(2.0)  # 主线程不泵事件：worker 直接超时
        self.assertFalse(thread.is_alive())
        self.assertIsInstance(holder.get("error"), McpTimeoutError)
        self.assertEqual(self.bridge.pending_count, 0)
        # 迟到的 dispatch 现在才被主线程执行（结果被丢弃，不应崩）
        self.assertTrue(pump_until(lambda: False, timeout=0.05) is False)
        # 桥仍然可用
        thread2, holder2 = run_worker(lambda: self.bridge.Call(lambda: "after", timeout=2.0))
        self.assertTrue(pump_until(lambda: not thread2.is_alive()))
        self.assertEqual(holder2.get("result"), "after")

    def test_timeout_with_late_main_thread_execution_does_not_crash(self):
        started = threading.Event()
        finished = threading.Event()

        def slow():
            started.set()
            time.sleep(0.25)
            finished.set()
            return "late-result"

        thread, holder = run_worker(lambda: self.bridge.Call(slow, timeout=0.05))
        self.assertTrue(pump_until(lambda: "error" in holder, timeout=2.0))
        self.assertIsInstance(holder["error"], McpTimeoutError)
        # 主线程槽在超时后仍跑完了 slow()（迟到结果被吞掉）
        self.assertTrue(started.is_set() and finished.is_set())
        self.assertTrue(pump_until(lambda: self.bridge.pending_count == 0, timeout=1.0))
        thread2, holder2 = run_worker(lambda: self.bridge.Call(lambda: "ok-again", timeout=2.0))
        self.assertTrue(pump_until(lambda: not thread2.is_alive()))
        self.assertEqual(holder2.get("result"), "ok-again")

    # ---- Close -----------------------------------------------------------
    def test_close_fails_pending_immediately_without_event_loop(self):
        thread, holder = run_worker(lambda: self.bridge.Call(lambda: "never", timeout=10.0))
        deadline = time.monotonic() + 2.0
        while self.bridge.pending_count == 0 and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertEqual(self.bridge.pending_count, 1)
        began = time.monotonic()
        self.bridge.Close()  # 主线程不泵事件也必须立即让 worker 返回
        thread.join(2.0)
        elapsed = time.monotonic() - began
        self.assertFalse(thread.is_alive())
        self.assertIsInstance(holder.get("error"), McpClosedError)
        self.assertLess(elapsed, 2.0)
        self.assertTrue(self.bridge.closed)
        self.assertTrue(self.bridge.closed_event.is_set())
        self.assertEqual(self.bridge.pending_count, 0)
        # 关闭后才被派发的旧 dispatch 不应崩（异常被 InvalidStateError 吞掉）
        pump_until(lambda: False, timeout=0.05)
        self.assertTrue(self.bridge.closed)

    def test_call_after_close_raises_in_main_and_worker(self):
        self.bridge.Close()
        with self.assertRaises(McpClosedError):
            self.bridge.Call(lambda: 1)
        thread, holder = run_worker(lambda: self.bridge.Call(lambda: 1, timeout=1.0))
        thread.join(1.0)
        self.assertIsInstance(holder.get("error"), McpClosedError)
        self.assertEqual(self.bridge.pending_count, 0)

    def test_close_is_idempotent(self):
        self.bridge.Close()
        self.bridge.Close()
        self.bridge.Close()
        self.assertTrue(self.bridge.closed)
        self.assertEqual(self.bridge.pending_count, 0)

    def test_close_error_is_mcp_error_subclass(self):
        self.assertTrue(issubclass(McpClosedError, McpError))
        self.assertTrue(issubclass(McpTimeoutError, McpError))
        try:
            self.bridge.Close()
            self.bridge.Call(lambda: None)
        except McpClosedError as exc:
            self.assertIsInstance(exc, McpError)
        else:
            self.fail("Close 后 Call 应抛 McpClosedError")

    def test_multiple_workers_execute_in_order_and_return(self):
        order = []

        def job(i):
            order.append(i)
            return i * 2

        results = {}
        threads = []
        for i in range(5):
            def target(i=i):
                results[i] = self.bridge.Call(job, i, timeout=3.0)
            t = threading.Thread(target=target, daemon=True)
            t.start()
            threads.append(t)
        self.assertTrue(pump_until(lambda: all(not t.is_alive() for t in threads), timeout=5.0))
        self.assertEqual(results, {i: i * 2 for i in range(5)})
        self.assertEqual(sorted(order), list(range(5)))
        self.assertEqual(self.bridge.pending_count, 0)


if __name__ == "__main__":
    unittest.main()
