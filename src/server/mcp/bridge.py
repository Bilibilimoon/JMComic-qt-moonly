# -*- coding: utf-8 -*-
"""MCP 跨线程桥：工作线程把可调用对象投递到 Qt 主线程执行并同步等待结果。"""
from __future__ import annotations

import concurrent.futures
import threading
from typing import Any, Callable, Optional, TypeVar

from PySide6.QtCore import QObject, Signal

T = TypeVar("T")


class McpError(Exception):
    """MCP 核心异常基类。"""


class McpClosedError(McpError):
    """桥已关闭（MCP 服务正在停止），不能再投递或等待主线程调用。"""


class McpTimeoutError(McpError):
    """等待主线程执行或等待上游响应超时。"""


class McpBridge(QObject):
    """Qt 主线程执行桥。

    必须在 Qt 主线程构造。工作线程通过 ``Call`` 把函数投递到主线程执行并阻塞等待结果；
    同线程（主线程）调用则直接执行。``Close`` 会立即唤醒所有等待中的工作线程，
    即使主线程退出后不再泵 Qt 事件也不会卡住。
    """

    # 载荷为 (可调用对象, 位置参数元组, concurrent.futures.Future)
    dispatch = Signal(object)

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._owner_tid = threading.get_ident()
        self._lock = threading.Lock()
        self._pending: set[concurrent.futures.Future[Any]] = set()
        self._closed = False
        # Close() 时立即置位：工具层等待上游回调时据此快速唤醒（不必等满 20s）
        self._closed_event = threading.Event()
        # 跨线程 emit 时由 Qt 自动排队到主线程的事件循环
        self.dispatch.connect(self._OnDispatch)

    @property
    def closed(self) -> bool:
        """桥是否已关闭。"""
        return self._closed

    @property
    def closed_event(self) -> threading.Event:
        """Close() 时立即置位的 threading.Event（工具层等待上游时轮询它快速返回）。"""
        return self._closed_event

    @property
    def pending_count(self) -> int:
        """仍在等待主线程执行的工作线程调用数量（诊断/测试用）。"""
        with self._lock:
            return len(self._pending)

    def Call(self, fn: Callable[..., T], *args: Any, timeout: Optional[float] = 15.0) -> T:
        """在 Qt 主线程执行 ``fn(*args)`` 并返回结果。

        - 主线程调用：直接同步执行，异常原样透传；
        - 其他线程调用：经 Signal 排队到主线程执行，等待结果；
          超时抛 ``McpTimeoutError``，桥已关闭抛 ``McpClosedError``；
        - 主线程 ``fn`` 抛出的异常（含 BaseException）原样透传给工作线程。
        """
        if self._closed:
            raise McpClosedError("MCP 桥已关闭")
        if threading.get_ident() == self._owner_tid:
            return fn(*args)

        future: concurrent.futures.Future[Any] = concurrent.futures.Future()
        with self._lock:
            if self._closed:
                raise McpClosedError("MCP 桥已关闭")
            self._pending.add(future)
        try:
            self.dispatch.emit((fn, args, future))
        except BaseException:
            with self._lock:
                self._pending.discard(future)
            raise
        try:
            if timeout is None:
                return future.result()
            return future.result(timeout=max(0.0, float(timeout)))
        except concurrent.futures.TimeoutError:
            # 若结果刚好在超时边界抵达，直接取走结果，不误报超时
            if future.done() and not future.cancelled():
                return future.result()
            future.cancel()
            raise McpTimeoutError("等待主线程执行超时（{} 秒）".format(timeout)) from None
        finally:
            with self._lock:
                self._pending.discard(future)

    def Close(self) -> None:
        """关闭桥并立即让所有挂起调用失败；幂等，可在不泵事件时调用。"""
        with self._lock:
            self._closed = True
            pending = list(self._pending)
            self._pending.clear()
        self._closed_event.set()
        for future in pending:
            if future.done():
                continue
            # 每个 Future 用独立异常实例，避免多线程 traceback 交叉污染
            try:
                future.set_exception(McpClosedError("MCP 桥已关闭"))
            except concurrent.futures.InvalidStateError:
                pass

    def _OnDispatch(self, payload: Any) -> None:
        """主线程槽：执行投递的函数（包括超时后才迟到的调用），绝不向 Qt 事件循环抛异常。"""
        fn, args, future = payload
        if self._closed:
            # 关闭后不再执行主线程回调；唤醒可能仍挂起的等待者
            self._SetException(future, McpClosedError("MCP 桥已关闭"))
            return
        try:
            result = fn(*args)
        except BaseException as exc:  # 包括 SystemExit 等，全部透传给工作线程
            self._SetException(future, exc)
        else:
            self._SetResult(future, result)

    @staticmethod
    def _SetResult(future: concurrent.futures.Future[Any], result: Any) -> None:
        try:
            future.set_result(result)
        except concurrent.futures.InvalidStateError:
            # 工作线程已超时取消该 Future：迟到结果直接丢弃
            pass

    @staticmethod
    def _SetException(future: concurrent.futures.Future[Any], exc: BaseException) -> None:
        try:
            future.set_exception(exc)
        except concurrent.futures.InvalidStateError:
            pass
