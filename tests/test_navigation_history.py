# -*- coding: utf-8 -*-
"""R13 主界面访问历史（浏览器式）测试。

覆盖：
- NavigationHistory 纯逻辑：reset/push 截断/back/forward/go/替换/上限裁剪；
- MainView 历史核心（真实未绑定方法 + fake stack）：用户 bug 序列、同 widget 重复项、
  跳过未变状态、root 吸收、面包屑不截断、登出重置、历史权重；
- 顶栏（真实 QToolButton/QButtonGroup/QMenu + FakeLayout）：entry.id、折叠窗口、elide、
  tooltip、菜单全量列表与跳转；
- AnimationStackWidget：显式方向、onFinished、旧调用兼容、latest-wins；
- MainView + 真实动画栈的快速连点；源码接线断言。

不启动完整 MainView / 真实主程序、不联网、不读写真实配置（只写 offscreen 内存控件）。
运行（仓库根目录）：
    $env:QT_QPA_PLATFORM='offscreen'; .\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -p 'test_navigation_history.py' -v
"""
import inspect
import logging
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from PySide6.QtCore import QAbstractAnimation, QCoreApplication, QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QLabel, QMenu, QStackedWidget, QToolButton, QWidget,
)

APP = QApplication.instance() or QApplication([])
logging.getLogger().addHandler(logging.NullHandler())

try:
    import shiboken6
except Exception:  # pragma: no cover - 环境缺 shiboken6 时跳过删除校验
    shiboken6 = None

from component.widget import navigation_widget as nav_module
from component.widget.animation_stack_widget import AnimationEnum, AnimationStackWidget
import view.main.main_view as main_view_module
from view.main.main_view import FORWARD, BACKWARD, MainView
from view.main.navigation_history import NavEntry, NavigationHistory


# ---------------------------------------------------------------------------
# 测试替身
# ---------------------------------------------------------------------------
class Page(QWidget):
    """最小页面：只记录 SwitchCurrent 调用。"""

    def __init__(self, title=""):
        super().__init__()
        self.setWindowTitle(title)
        self.calls = []
        self.events = []

    def SwitchCurrent(self, **kwargs):
        self.calls.append(dict(kwargs))
        self.events.append(("switch", dict(kwargs)))


class ExtraPage(Page):
    """实现 §6 可选快照协议（CaptureHistoryExtra / RestoreHistoryExtra）的页面。"""

    def __init__(self, title=""):
        super().__init__(title)
        self.extra = {}
        self.restoreCalls = []

    def CaptureHistoryExtra(self):
        self.events.append(("capture",))
        return dict(self.extra)

    def RestoreHistoryExtra(self, extra):
        self.restoreCalls.append(dict(extra))
        self.events.append(("restore", dict(extra)))


class FakeLayout:
    """menuLayout 的轻量替身：记录 addWidget / removeWidget。"""

    def __init__(self):
        self.widgets = []
        self.addCalls = []
        self.removeCalls = []

    def addWidget(self, widget):
        self.widgets.append(widget)
        self.addCalls.append(widget)

    def removeWidget(self, widget):
        self.removeCalls.append(widget)
        try:
            self.widgets.remove(widget)
        except ValueError:
            pass


class SyncStack(QStackedWidget):
    """同步 fake：等价于“无动画的 AnimationStackWidget”。

    onFinished 非 None 时只调回调（由 MainView 的 _OnStackSwitchFinished 应用 entry）；
    为 None 时保留旧式 SwitchCurrent(**kwargs)。
    """

    def __init__(self):
        super().__init__()
        self.dispatch = []

    def SwitchWidgetByIndex(self, index, animationType=None, onFinished=None, **kwargs):
        self.dispatch.append(SimpleNamespace(
            index=index, animationType=animationType,
            onFinished=onFinished, kwargs=dict(kwargs)))
        self.setCurrentIndex(index)
        if onFinished is not None:
            onFinished()
            return
        widget = self.widget(index)
        if widget is not None:
            widget.SwitchCurrent(**kwargs)


class FakeMain:
    """真实 MainView 未绑定方法的轻量宿主；属性与 MainView.__init__ 对齐。"""

    subStackList = MainView.subStackList
    ClearTabBar = MainView.ClearTabBar
    UpdateTabBar = MainView.UpdateTabBar
    SwitchWidgetByIndex = MainView.SwitchWidgetByIndex
    SwitchWidgetAndClear = MainView.SwitchWidgetAndClear
    SwitchWidgetNext = MainView.SwitchWidgetNext
    SwitchWidgetLast = MainView.SwitchWidgetLast
    SwitchWidget = MainView.SwitchWidget
    _IsStackAnimating = MainView._IsStackAnimating
    _SearchRootIndex = MainView._SearchRootIndex
    _BuildHistoryTitle = MainView._BuildHistoryTitle
    _EntryWeight = MainView._EntryWeight
    _CaptureHistoryExtra = MainView._CaptureHistoryExtra
    _RestoreHistoryExtra = MainView._RestoreHistoryExtra
    _MakeEntryData = MainView._MakeEntryData
    _InitHistoryRoot = MainView._InitHistoryRoot
    _GoEntry = MainView._GoEntry
    _OnStackSwitchFinished = MainView._OnStackSwitchFinished
    _ApplyEntry = MainView._ApplyEntry
    _OnHistoryButtonClicked = MainView._OnHistoryButtonClicked
    _OnHistoryMenuTriggered = MainView._OnHistoryMenuTriggered
    ResetHistoryForLogout = MainView.ResetHistoryForLogout

    def __init__(self, pages, searchView=None, stack=None,
                 max_entries=50, max_weight=32 * 1024 * 1024):
        self.pages = list(pages)
        if stack is None:
            stack = SyncStack()
            for page in pages:
                stack.addWidget(page)
        self.subStackWidget = stack
        self.menuLayout = FakeLayout()
        self.toolButtons = []
        self.toolLabels = []
        self.toolEllipsisButtons = []
        self.toolButtonGroup = QButtonGroup()
        self.toolButtonGroup.idClicked.connect(self._OnHistoryButtonClicked)
        self._navHistory = NavigationHistory(max_entries=max_entries, max_weight=max_weight)
        self._widgetEntryId = {}
        self._pendingEntry = None
        self._pendingForce = False
        self.searchView = searchView
        self.helpView = pages[0] if pages else None


class WidgetTestCase(unittest.TestCase):
    """跟踪并清理本用例创建的 Qt 控件。"""

    def setUp(self):
        self._widgets = []

    def tearDown(self):
        for widget in reversed(self._widgets):
            try:
                widget.close()
                widget.deleteLater()
            except Exception:
                pass
        self._widgets = []
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QCoreApplication.processEvents()

    def track(self, widget):
        if widget is not None and all(widget is not w for w in self._widgets):
            self._widgets.append(widget)
        return widget

    def makePages(self, *titles, cls=Page):
        pages = [cls(title) for title in titles]
        for page in pages:
            self.track(page)
        return pages

    def makeMain(self, pages, searchView=None, stack=None, **kwargs):
        if stack is None:
            stack = SyncStack()
            for page in pages:
                stack.addWidget(page)
        self.track(stack)
        return FakeMain(pages, searchView=searchView, stack=stack, **kwargs)


# ===========================================================================
# 1. NavigationHistory 纯逻辑
# ===========================================================================
class NavigationHistoryLogicTest(unittest.TestCase):

    def test_reset_creates_single_root_entry(self):
        h = NavigationHistory()
        e = h.reset(3, {"a": 1}, "标题", {"k": "v"}, isRoot=True, weight=7)
        self.assertEqual(e.id, 1)
        self.assertEqual(e.widgetIndex, 3)
        self.assertEqual(e.kwargs, {"a": 1})
        self.assertEqual(e.title, "标题")
        self.assertTrue(e.isRoot)
        self.assertEqual(e.extra, {"k": "v"})
        self.assertEqual(e.weight, 7)
        self.assertEqual(len(h), 1)
        self.assertEqual(h.index, 0)
        self.assertIs(h.current, e)
        self.assertIs(h.entries[0], e)
        self.assertFalse(h.can_back)
        self.assertFalse(h.can_forward)
        self.assertEqual(h.position_of(1), 0)
        self.assertIs(h.find(1), e)
        self.assertIsNone(h.find(999))

    def test_push_truncates_forward_and_ids_increase(self):
        h = NavigationHistory()
        h.reset(0)
        for i in (1, 2, 3):
            h.push(i, {"i": i}, "t{}".format(i))
        self.assertEqual([e.widgetIndex for e in h.entries], [0, 1, 2, 3])
        self.assertEqual(h.index, 3)
        self.assertEqual(h.back().widgetIndex, 2)
        self.assertEqual(h.back().widgetIndex, 1)
        self.assertTrue(h.can_forward)
        new = h.push(9, {"x": 1}, "new")
        self.assertEqual(new.id, 5)
        self.assertEqual([e.widgetIndex for e in h.entries], [0, 1, 9])
        self.assertEqual([e.id for e in h.entries], [1, 2, 5])
        self.assertEqual(h.index, 2)
        self.assertIs(h.current, new)
        self.assertFalse(h.can_forward)

    def test_kwargs_and_extra_are_copied(self):
        h = NavigationHistory()
        kw = {"a": 1}
        extra = {"k": "v"}
        e = h.reset(0, kw, "t", extra)
        kw["a"] = 2
        extra["k"] = "changed"
        self.assertEqual(e.kwargs, {"a": 1})
        self.assertEqual(e.extra, {"k": "v"})

        kw2 = {"b": 2}
        extra2 = {"x": [1]}
        e2 = h.push(1, kw2, "t2", extra2)
        kw2["b"] = 9
        kw2["new"] = 1
        extra2["new"] = 1
        self.assertEqual(e2.kwargs, {"b": 2})
        self.assertNotIn("new", e2.kwargs)
        self.assertNotIn("new", e2.extra)
        self.assertEqual(e2.extra, {"x": [1]})

        e3 = h.push(2, None, extra=None)
        self.assertEqual(e3.kwargs, {})
        self.assertEqual(e3.extra, {})

    def test_back_forward_go_boundaries(self):
        h = NavigationHistory()
        self.assertIsNone(h.current)
        self.assertEqual(h.index, -1)
        self.assertEqual(len(h), 0)
        self.assertFalse(h.can_back)
        self.assertFalse(h.can_forward)
        self.assertIsNone(h.back())
        self.assertIsNone(h.forward())
        self.assertIsNone(h.go(0))
        self.assertIsNone(h.go(None))
        self.assertIsNone(h.go("x"))

        h.reset(0)
        self.assertIsNone(h.back())
        self.assertIsNone(h.forward())
        self.assertIsNone(h.go(0))
        self.assertIsNone(h.go(5))
        self.assertIsNone(h.go(-1))
        self.assertIsNone(h.go(None))
        self.assertEqual(h.index, 0)

        h.push(1)
        h.push(2)
        h.push(3)
        self.assertEqual(h.go(0).id, 1)
        self.assertEqual(h.index, 0)
        self.assertIsNone(h.go(0))
        self.assertEqual(h.index, 0)
        self.assertEqual(h.go(2).id, 3)
        self.assertEqual(h.index, 2)
        self.assertIsNone(h.go(4))
        self.assertIsNone(h.go(-1))
        self.assertEqual(h.index, 2)

    def test_position_of_and_find_after_truncate_and_reset(self):
        h = NavigationHistory()
        h.reset(0)
        h.push(1)
        h.push(2)
        h.back()
        e4 = h.push(3)
        self.assertEqual([e.id for e in h.entries], [1, 2, 4])
        self.assertEqual(h.position_of(1), 0)
        self.assertEqual(h.position_of(2), 1)
        self.assertEqual(h.position_of(4), 2)
        self.assertEqual(h.position_of(3), -1)
        self.assertIsNone(h.find(3))
        self.assertIs(h.find(4), e4)
        self.assertEqual(h.position_of(999), -1)
        self.assertIsNone(h.find(999))
        e5 = h.reset(5)
        self.assertEqual(h.position_of(e5.id), 0)
        self.assertEqual(h.position_of(e4.id), -1)
        self.assertIsNone(h.find(e4.id))

    def test_replace_current_keeps_id_updates_fields_and_isroot(self):
        h = NavigationHistory()
        e = h.reset(0, {"old": 1}, "旧", {"a": 1}, isRoot=True, weight=5)
        r = h.replace_current(kwargs={"text": "foo"}, title="搜索: foo",
                              extra={"label": "x"}, isRoot=False, weight=9)
        self.assertIs(r, e)
        self.assertEqual(e.id, 1)
        self.assertEqual(h.index, 0)
        self.assertEqual(len(h), 1)
        self.assertEqual(e.kwargs, {"text": "foo"})
        self.assertEqual(e.title, "搜索: foo")
        self.assertEqual(e.extra, {"label": "x"})
        self.assertFalse(e.isRoot)
        self.assertEqual(e.weight, 9)

        r2 = h.replace_current(title="新标题")
        self.assertIs(r2, e)
        self.assertEqual(e.title, "新标题")
        self.assertEqual(e.kwargs, {"text": "foo"})
        self.assertEqual(e.extra, {"label": "x"})
        self.assertEqual(e.weight, 9)

        kw = {"a": 2}
        ex = {"b": 2}
        h.replace_current(kwargs=kw, extra=ex)
        kw["a"] = 3
        ex["b"] = 3
        self.assertEqual(e.kwargs, {"a": 2})
        self.assertEqual(e.extra, {"b": 2})

    def test_replace_current_without_current_returns_none(self):
        h = NavigationHistory()
        self.assertIsNone(h.replace_current(kwargs={"a": 1}))
        self.assertEqual(len(h), 0)
        self.assertEqual(h.index, -1)
        self.assertIsNone(h.current)

    def test_truncate_forward_drops_entries_after_current(self):
        h = NavigationHistory()
        self.assertEqual(h.truncate_forward(), 0)
        h.reset(0)
        h.push(1)
        h.push(2)
        h.push(3)
        self.assertIsNotNone(h.go(1))
        cur = h.current
        self.assertEqual(h.truncate_forward(), 2)
        self.assertEqual([e.widgetIndex for e in h.entries], [0, 1])
        self.assertEqual(h.index, 1)
        self.assertIs(h.current, cur)
        self.assertFalse(h.can_forward)
        self.assertTrue(h.can_back)
        self.assertEqual(h.truncate_forward(), 0)
        h.push(4)
        h.push(5)
        self.assertEqual([e.widgetIndex for e in h.entries], [0, 1, 4, 5])
        self.assertEqual(h.truncate_forward(), 0)
        self.assertEqual(len(h), 4)

        # root 有 Forward 时：只保留 root 本身，index 仍为 0
        h2 = NavigationHistory()
        root = h2.reset(7)
        h2.push(8)
        h2.push(9)
        h2.back()
        self.assertEqual(h2.index, 1)
        self.assertEqual(h2.truncate_forward(), 1)
        self.assertEqual([e.widgetIndex for e in h2.entries], [7, 8])
        self.assertEqual(h2.index, 1)
        h2.back()
        self.assertEqual(h2.index, 0)
        self.assertEqual(h2.truncate_forward(), 1)
        self.assertEqual(h2.entries, [root])
        self.assertEqual(h2.index, 0)
        self.assertIs(h2.current, root)
        self.assertFalse(h2.can_forward)

    def test_push_on_empty_history_starts_first_entry(self):
        h = NavigationHistory()
        e = h.push(2, {"a": 1}, "t")
        self.assertEqual(e.id, 1)
        self.assertEqual(h.index, 0)
        self.assertEqual(len(h), 1)
        self.assertFalse(e.isRoot)
        self.assertEqual([x.widgetIndex for x in h.entries], [2])

    def test_max_entries_drops_oldest_and_keeps_current(self):
        h = NavigationHistory(max_entries=3)
        h.reset(0, title="r")
        for i in (1, 2, 3, 4):
            h.push(i, title="t{}".format(i))
        self.assertEqual([e.widgetIndex for e in h.entries], [2, 3, 4])
        self.assertEqual(h.index, 2)
        self.assertEqual(h.current.widgetIndex, 4)
        self.assertEqual(h.back().widgetIndex, 3)
        self.assertEqual(h.back().widgetIndex, 2)
        self.assertIsNone(h.back())
        self.assertEqual(h.index, 0)

    def test_max_weight_drops_oldest_until_budget(self):
        h = NavigationHistory(max_entries=50, max_weight=100)
        h.reset(0, weight=40)
        e2 = h.push(1, weight=40)
        self.assertEqual(len(h), 2)
        e3 = h.push(2, weight=40)
        self.assertEqual([e.id for e in h.entries], [e2.id, e3.id])
        self.assertEqual(h.index, 1)
        self.assertIs(h.current, e3)
        e4 = h.push(3, weight=0)
        self.assertEqual([e.id for e in h.entries], [e2.id, e3.id, e4.id])
        e5 = h.push(4, weight=100)
        self.assertEqual([e.id for e in h.entries], [e4.id, e5.id])
        self.assertEqual(h.index, 1)
        self.assertIs(h.current, e5)

    def test_max_weight_never_drops_current(self):
        h = NavigationHistory(max_entries=50, max_weight=10)
        e1 = h.reset(0, weight=50)
        e2 = h.push(1, weight=50)
        self.assertEqual([e.id for e in h.entries], [e2.id])
        self.assertEqual(h.index, 0)
        self.assertIs(h.current, e2)
        self.assertGreater(h.entries[0].weight, h.max_weight)
        e3 = h.push(2, weight=0)
        self.assertEqual([e.id for e in h.entries], [e3.id])
        self.assertEqual(h.index, 0)
        self.assertIs(h.current, e3)

    def test_reset_does_not_trim(self):
        h = NavigationHistory(max_entries=2, max_weight=5)
        e = h.reset(0, weight=100)
        self.assertEqual(len(h), 1)
        self.assertEqual(h.index, 0)
        self.assertIs(h.current, e)
        e2 = h.reset(1, weight=999)
        self.assertEqual(h.entries, [e2])
        self.assertEqual(len(h), 1)
        self.assertEqual(h.index, 0)

    def test_can_back_can_forward_len_and_entries_readonly(self):
        h = NavigationHistory()
        self.assertEqual(len(h), 0)
        self.assertFalse(h.can_back)
        self.assertFalse(h.can_forward)
        h.reset(0)
        self.assertEqual(len(h), 1)
        self.assertFalse(h.can_back)
        h.push(1)
        self.assertTrue(h.can_back)
        self.assertFalse(h.can_forward)
        h.push(2)
        h.back()
        self.assertTrue(h.can_back)
        self.assertTrue(h.can_forward)
        h.forward()
        self.assertTrue(h.can_back)
        self.assertFalse(h.can_forward)
        entries = h.entries
        entries.clear()
        self.assertEqual(len(h), 3)
        with self.assertRaises(AttributeError):
            h.entries = []

    def test_default_limits_trim_to_50_entries(self):
        h = NavigationHistory()
        self.assertEqual(h.max_entries, 50)
        self.assertEqual(h.max_weight, 0)
        h.reset(0)
        for i in range(1, 61):
            h.push(i)
        self.assertEqual(len(h), 50)
        self.assertEqual(h.index, 49)
        self.assertEqual(h.entries[0].widgetIndex, 11)
        self.assertEqual(h.current.widgetIndex, 60)


# ===========================================================================
# 2. MainView 历史核心 + fake stack（同步）
# ===========================================================================
class MainViewHistoryFlowTest(WidgetTestCase):

    def _buildLongHistory(self, total):
        """返回 main：root='首页' + (total-1) 条同 widget（页面标题 书0..）。"""
        pages = self.makePages("首页", "书")
        main = self.makeMain(pages)
        main.SwitchWidgetAndClear(0)
        page = pages[1]
        for i in range(total - 1):
            page.setWindowTitle("书{}".format(i))
            main.SwitchWidgetByIndex(1, bookId="b{}".format(i))
        return main, pages

    # ---- root / 初始化 ----
    def test_init_root_history_helper_and_initial_tabbar(self):
        pages = self.makePages("帮助", "首页", "漫画详情")
        main = self.makeMain(pages)
        entry = main._InitHistoryRoot(0)
        main.UpdateTabBar()
        self.assertIsNotNone(entry)
        self.assertEqual(len(main._navHistory), 1)
        self.assertEqual(main._navHistory.index, 0)
        self.assertIs(main._navHistory.current, entry)
        self.assertEqual(entry.widgetIndex, 0)
        self.assertEqual(entry.id, 1)
        self.assertEqual(entry.kwargs, {"refresh": True})
        self.assertEqual(entry.title, "帮助")
        self.assertTrue(entry.isRoot)
        self.assertEqual(entry.extra, {})
        self.assertEqual(main._widgetEntryId[0], entry.id)
        self.assertEqual(pages[0].calls, [])  # 只建 root，不 apply
        self.assertEqual(main.subStackWidget.currentIndex(), 0)
        self.assertEqual(main.subStackList, [0])
        self.assertEqual(len(main.toolButtons), 1)
        button = main.toolButtons[0]
        self.assertEqual(main.toolButtonGroup.id(button), entry.id)
        self.assertTrue(button.isChecked())
        self.assertEqual(main.toolLabels, [])
        self.assertEqual(main.toolEllipsisButtons, [])

        main2 = self.makeMain(self.makePages("帮助"))
        self.assertIsNone(main2._InitHistoryRoot(-1))
        self.assertEqual(len(main2._navHistory), 0)
        self.assertIsNone(main2._InitHistoryRoot(None))

    def test_sidebar_andclear_resets_history_and_forces_refresh(self):
        pages = self.makePages("首页", "书A", "设置")
        main = self.makeMain(pages)
        main.SwitchWidgetAndClear(0)
        self.assertEqual(pages[0].calls, [{"refresh": True}])
        firstId = main._navHistory.current.id
        main.SwitchWidgetByIndex(1, bookId="A")
        main.SwitchWidgetByIndex(2)
        self.assertEqual(len(main._navHistory), 3)
        main.SwitchWidgetAndClear(0)
        self.assertEqual(len(main._navHistory), 1)
        cur = main._navHistory.current
        self.assertEqual(cur.widgetIndex, 0)
        self.assertTrue(cur.isRoot)
        self.assertEqual(cur.kwargs, {"refresh": True})
        self.assertGreater(cur.id, firstId)
        self.assertEqual(main._navHistory.index, 0)
        self.assertFalse(main._navHistory.can_back)
        self.assertFalse(main._navHistory.can_forward)
        self.assertEqual(main.subStackList, [0])
        self.assertEqual(len(main.toolButtons), 1)
        self.assertTrue(main.toolButtons[0].isChecked())
        self.assertEqual(pages[0].calls[-1], {"refresh": True})
        self.assertEqual(len(pages[0].calls), 2)
        self.assertEqual(main.subStackWidget.currentIndex(), 0)
        # 同 index 的侧栏 root 再次点击：仍清空并强制 refresh（老 AndClear 语义）
        main.SwitchWidgetAndClear(0)
        self.assertEqual(len(main._navHistory), 1)
        self.assertEqual(len(pages[0].calls), 3)

    # ---- 用户 bug 序列 ----
    def test_bug_sequence_back_three_reopen_download_back_forward(self):
        pages = self.makePages("首页", "漫画详情", "章节下载", "评论", "下载页")
        main = self.makeMain(pages)
        main.SwitchWidgetAndClear(0)
        for idx, kw in [(1, {"bookId": "A"}), (2, {"bookId": "A"}),
                        (3, {"bookId": "A"}), (4, {"bookList": ["A"]})]:
            main.SwitchWidgetByIndex(idx, **kw)
        self.assertEqual(main.subStackList, [0, 1, 2, 3, 4])
        for _ in range(3):
            main.SwitchWidgetLast()
        self.assertEqual(main.subStackWidget.currentIndex(), 1)
        self.assertEqual(main._navHistory.index, 1)
        self.assertEqual(main._navHistory.current.widgetIndex, 1)
        self.assertEqual(len(main._navHistory), 5)
        self.assertTrue(main._navHistory.can_forward)
        self.assertEqual(pages[1].calls, [{"bookId": "A"}])

        main.SwitchWidgetByIndex(4, bookList=["A"])
        self.assertEqual([e.widgetIndex for e in main._navHistory.entries], [0, 1, 4])
        self.assertEqual(main._navHistory.index, 2)
        self.assertEqual(main.subStackWidget.currentIndex(), 4)
        self.assertEqual(pages[4].calls, [{"bookList": ["A"]}, {"bookList": ["A"]}])

        main.SwitchWidgetLast()
        self.assertEqual(main.subStackWidget.currentIndex(), 1)
        self.assertEqual(main._navHistory.index, 1)
        self.assertEqual(pages[1].calls, [{"bookId": "A"}])
        main.SwitchWidgetNext()
        self.assertEqual(main.subStackWidget.currentIndex(), 4)
        self.assertEqual(main._navHistory.index, 2)
        self.assertEqual(pages[4].calls, [{"bookList": ["A"]}, {"bookList": ["A"]}])
        self.assertFalse(main._navHistory.can_forward)

    def test_opening_new_page_after_back_discards_forward(self):
        pages = self.makePages("首页", "A", "B", "C", "D")
        main = self.makeMain(pages)
        main.SwitchWidgetAndClear(0)
        for i in (1, 2, 3):
            main.SwitchWidgetByIndex(i)
        main.SwitchWidgetLast()
        main.SwitchWidgetLast()
        self.assertEqual(main._navHistory.index, 1)
        self.assertTrue(main._navHistory.can_forward)
        main.SwitchWidgetByIndex(4)
        self.assertEqual([e.widgetIndex for e in main._navHistory.entries], [0, 1, 4])
        self.assertEqual(main._navHistory.index, 2)
        self.assertFalse(main._navHistory.can_forward)
        self.assertEqual(len(main.toolButtons), 3)
        self.assertEqual(main.subStackWidget.currentIndex(), 4)
        before = len(main._navHistory)
        main.SwitchWidgetNext()
        self.assertEqual(len(main._navHistory), before)
        self.assertEqual(main._navHistory.index, 2)
        self.assertEqual(main.subStackWidget.currentIndex(), 4)
        self.assertEqual(main.subStackList, [0, 1, 4])

    def test_same_widget_different_books_ids_highlight_and_back_forward(self):
        pages = self.makePages("首页", "漫画详情")
        main = self.makeMain(pages)
        main.SwitchWidgetAndClear(0)
        main.SwitchWidgetByIndex(1, bookId="A")
        main.SwitchWidgetByIndex(1, bookId="B")
        self.assertEqual(len(main._navHistory), 3)
        self.assertEqual([e.widgetIndex for e in main._navHistory.entries], [0, 1, 1])
        self.assertEqual([e.id for e in main._navHistory.entries], [1, 2, 3])
        self.assertEqual(pages[1].calls, [{"bookId": "A"}, {"bookId": "B"}])
        ids = [main.toolButtonGroup.id(b) for b in main.toolButtons]
        self.assertEqual(ids, [1, 2, 3])
        self.assertEqual(len(set(ids)), 3)
        self.assertEqual([b.isChecked() for b in main.toolButtons], [False, False, True])
        self.assertIs(main.toolButtonGroup.checkedButton(), main.toolButtons[2])

        main.SwitchWidgetLast()
        self.assertEqual(main._navHistory.index, 1)
        self.assertEqual(main.subStackWidget.currentIndex(), 1)
        self.assertEqual(pages[1].calls[-1], {"bookId": "A"})
        self.assertIs(main._navHistory.current, main._navHistory.entries[1])
        self.assertEqual([b.isChecked() for b in main.toolButtons], [False, True, False])

        main.SwitchWidgetLast()
        self.assertEqual(main._navHistory.index, 0)
        self.assertEqual(main.subStackWidget.currentIndex(), 0)
        self.assertEqual(len(pages[0].calls), 1)  # root 状态未变 -> 跳过
        main.SwitchWidgetNext()
        self.assertEqual(main._navHistory.index, 1)
        self.assertEqual(main.subStackWidget.currentIndex(), 1)
        self.assertEqual(pages[1].calls[-1], {"bookId": "A"})  # A 已应用 -> 跳过
        self.assertEqual(len(pages[1].calls), 3)
        main.SwitchWidgetNext()
        self.assertEqual(main._navHistory.index, 2)
        self.assertEqual(pages[1].calls[-1], {"bookId": "B"})  # B 需重放
        self.assertEqual(len(pages[1].calls), 4)

    # ---- 跳过未变 / 同参数 / root 吸收 ----
    def test_back_to_unchanged_widget_skips_SwitchCurrent(self):
        pages = self.makePages("首页", "书A", "书B")
        main = self.makeMain(pages)
        main.SwitchWidgetAndClear(0)
        main.SwitchWidgetByIndex(1, bookId="A")
        main.SwitchWidgetByIndex(2, bookId="B")
        self.assertEqual(pages[1].calls, [{"bookId": "A"}])
        main.SwitchWidgetLast()
        self.assertEqual(main.subStackWidget.currentIndex(), 1)
        self.assertEqual(main._navHistory.index, 1)
        self.assertEqual(pages[1].calls, [{"bookId": "A"}])
        main.SwitchWidgetNext()
        self.assertEqual(main.subStackWidget.currentIndex(), 2)
        self.assertEqual(pages[2].calls, [{"bookId": "B"}])

    def test_back_to_same_widget_other_entry_replays(self):
        pages = self.makePages("首页", "书")
        main = self.makeMain(pages)
        main.SwitchWidgetAndClear(0)
        main.SwitchWidgetByIndex(1, bookId="A")
        main.SwitchWidgetByIndex(1, bookId="B")
        self.assertEqual(pages[1].calls, [{"bookId": "A"}, {"bookId": "B"}])
        main.SwitchWidgetLast()
        self.assertEqual(main.subStackWidget.currentIndex(), 1)
        self.assertEqual(main._navHistory.index, 1)
        self.assertEqual(pages[1].calls, [{"bookId": "A"}, {"bookId": "B"}, {"bookId": "A"}])
        main.SwitchWidgetLast()
        self.assertEqual(main._navHistory.index, 0)
        self.assertEqual(main.subStackWidget.currentIndex(), 0)
        main.SwitchWidgetNext()
        main.SwitchWidgetNext()
        self.assertEqual(main._navHistory.index, 2)
        self.assertEqual(main.subStackWidget.currentIndex(), 1)
        self.assertEqual(pages[1].calls[-1], {"bookId": "B"})

    def test_same_widget_different_params_direct_apply_no_animation_call(self):
        pages = self.makePages("首页", "书")
        main = self.makeMain(pages)
        main.SwitchWidgetAndClear(0)
        main.SwitchWidgetByIndex(1, bookId="A")
        self.assertEqual(len(main.subStackWidget.dispatch), 1)
        main.SwitchWidgetByIndex(1, bookId="B")
        self.assertEqual(len(main.subStackWidget.dispatch), 1)  # 直达，未走 stack
        self.assertEqual(pages[1].calls, [{"bookId": "A"}, {"bookId": "B"}])
        main.SwitchWidgetLast()
        self.assertEqual(len(main.subStackWidget.dispatch), 1)  # 同 index 直达
        self.assertEqual(pages[1].calls[-1], {"bookId": "A"})
        main.SwitchWidgetLast()
        self.assertEqual(len(main.subStackWidget.dispatch), 2)  # 不同 index -> 走 stack
        self.assertEqual(main.subStackWidget.dispatch[-1].animationType, AnimationEnum.RightToLeft)
        self.assertEqual(main.subStackWidget.dispatch[-1].index, 0)

    def test_same_kwargs_reopen_forces_reapply_without_new_entry(self):
        pages = self.makePages("首页", "书")
        main = self.makeMain(pages)
        main.SwitchWidgetAndClear(0)
        main.SwitchWidgetByIndex(1, bookId="A")
        e = main._navHistory.current
        main.SwitchWidgetByIndex(1, bookId="A")
        self.assertEqual(len(main._navHistory), 2)
        self.assertIs(main._navHistory.current, e)
        self.assertEqual(pages[1].calls, [{"bookId": "A"}, {"bookId": "A"}])

        main.SwitchWidgetAndClear(0)
        rid = main._navHistory.current.id
        main.SwitchWidgetByIndex(0, refresh=True)
        self.assertEqual(len(main._navHistory), 1)
        self.assertEqual(main._navHistory.current.id, rid)
        self.assertEqual(pages[0].calls[-1], {"refresh": True})

    def test_root_absorption_search_first_text_then_push(self):
        pages = self.makePages("帮助", "搜索", "书")
        main = self.makeMain(pages, searchView=pages[1])
        main.SwitchWidgetAndClear(1)
        root = main._navHistory.current
        self.assertTrue(root.isRoot)
        self.assertEqual(root.title, "搜索")
        self.assertEqual(root.kwargs, {"refresh": True})

        main.SwitchWidgetByIndex(1, text="foo")
        self.assertEqual(len(main._navHistory), 1)
        self.assertIs(main._navHistory.current, root)
        self.assertEqual(root.id, 1)
        self.assertFalse(root.isRoot)
        self.assertEqual(root.kwargs, {"text": "foo"})
        self.assertEqual(root.title, "搜索: foo")
        self.assertEqual(pages[1].calls, [{"refresh": True}, {"text": "foo"}])
        self.assertEqual(len(main.toolButtons), 1)
        self.assertEqual(main.toolButtonGroup.id(main.toolButtons[0]), root.id)
        self.assertTrue(main.toolButtons[0].isChecked())

        main.SwitchWidgetByIndex(1, text="bar")
        self.assertEqual(len(main._navHistory), 2)
        self.assertEqual([e.widgetIndex for e in main._navHistory.entries], [1, 1])
        self.assertEqual(main._navHistory.index, 1)
        self.assertNotEqual(main._navHistory.current.id, root.id)
        self.assertEqual(main._navHistory.current.title, "搜索: bar")
        self.assertEqual(pages[1].calls[-1], {"text": "bar"})

        main.SwitchWidgetLast()
        self.assertEqual(main._navHistory.index, 0)
        self.assertEqual(main.subStackWidget.currentIndex(), 1)
        self.assertEqual(pages[1].calls[-1], {"text": "foo"})
        self.assertFalse(main._navHistory.can_back)
        self.assertTrue(main._navHistory.can_forward)
        main.SwitchWidgetNext()
        self.assertEqual(main._navHistory.index, 1)
        self.assertEqual(pages[1].calls[-1], {"text": "bar"})

    def test_root_absorption_accepts_empty_string_text(self):
        pages = self.makePages("帮助", "搜索")
        main = self.makeMain(pages, searchView=pages[1])
        main.SwitchWidgetAndClear(1)
        root = main._navHistory.current
        main.SwitchWidgetByIndex(1, text="")
        self.assertEqual(len(main._navHistory), 1)
        self.assertIs(main._navHistory.current, root)
        self.assertFalse(root.isRoot)
        self.assertEqual(root.kwargs, {"text": ""})
        self.assertEqual(root.title, "搜索")
        self.assertEqual(pages[1].calls[-1], {"text": ""})

    def test_root_absorption_only_for_search_root(self):
        pages = self.makePages("帮助", "搜索")
        main = self.makeMain(pages, searchView=pages[1])
        main.SwitchWidgetAndClear(0)
        main.SwitchWidgetByIndex(0, text="x")
        self.assertEqual(len(main._navHistory), 2)
        self.assertEqual([e.widgetIndex for e in main._navHistory.entries], [0, 0])
        self.assertTrue(main._navHistory.entries[0].isRoot)
        self.assertFalse(main._navHistory.entries[1].isRoot)
        self.assertEqual(main._navHistory.entries[0].kwargs, {"refresh": True})
        self.assertEqual(main._navHistory.entries[1].kwargs, {"text": "x"})
        self.assertEqual(pages[0].calls[-1], {"text": "x"})

        pages2 = self.makePages("帮助", "搜索")
        main2 = self.makeMain(pages2, searchView=pages2[1])
        main2.SwitchWidgetAndClear(1)
        main2.SwitchWidgetByIndex(1, foo=1)
        self.assertEqual(len(main2._navHistory), 2)
        self.assertTrue(main2._navHistory.entries[0].isRoot)
        self.assertEqual(main2._navHistory.entries[1].kwargs, {"foo": 1})

    def test_root_absorption_after_back_truncates_forward(self):
        home, search, detail = self.makePages("首页", "搜索", "漫画详情")
        main = self.makeMain([home, search, detail], searchView=search)
        main.SwitchWidgetAndClear(1)
        root = main._navHistory.current
        self.assertTrue(root.isRoot)
        main.SwitchWidgetByIndex(2, bookId="X")
        self.assertEqual(len(main._navHistory), 2)
        self.assertEqual(main._navHistory.index, 1)
        main.SwitchWidgetLast()
        self.assertEqual(main._navHistory.index, 0)
        self.assertTrue(main._navHistory.current.isRoot)
        self.assertTrue(main._navHistory.can_forward)
        forwardEntry = main._navHistory.entries[1]

        main.SwitchWidgetByIndex(1, text="foo")  # Back 回搜索 root 后输入新词

        self.assertEqual(main._navHistory.index, 0)
        self.assertEqual(len(main._navHistory), 1)  # Forward 被丢弃
        cur = main._navHistory.current
        self.assertIs(cur, root)  # 同一 id 原地替换
        self.assertEqual(cur.id, root.id)
        self.assertFalse(cur.isRoot)
        self.assertEqual(cur.kwargs, {"text": "foo"})
        self.assertEqual(cur.title, "搜索: foo")
        self.assertFalse(main._navHistory.can_forward)
        self.assertFalse(main._navHistory.can_back)
        self.assertIsNone(main._navHistory.find(forwardEntry.id))
        self.assertEqual(main.subStackList, [1])
        self.assertEqual(main.subStackWidget.currentIndex(), 1)
        self.assertEqual(search.calls, [{"refresh": True}, {"text": "foo"}])
        self.assertEqual(len(main.toolButtons), 1)
        self.assertEqual(main.toolButtonGroup.id(main.toolButtons[0]), root.id)
        self.assertTrue(main.toolButtons[0].isChecked())

        # Forward 已无路，SwitchWidgetNext 不变
        main.SwitchWidgetNext()
        self.assertEqual(main._navHistory.index, 0)
        self.assertEqual(main.subStackWidget.currentIndex(), 1)
        self.assertEqual(search.calls, [{"refresh": True}, {"text": "foo"}])

        # 从吸收后的搜索页再开详情是正常 push（仍无 Forward）
        main.SwitchWidgetByIndex(2, bookId="Y")
        self.assertEqual([e.widgetIndex for e in main._navHistory.entries], [1, 2])
        self.assertEqual(main._navHistory.index, 1)
        main.SwitchWidgetLast()
        self.assertEqual(main._navHistory.index, 0)
        self.assertEqual(main.subStackWidget.currentIndex(), 1)
        self.assertEqual(search.calls[-1], {"text": "foo"})  # 已是非 root 搜索条目，回退不重调
        self.assertEqual(len(search.calls), 2)

        # 对照：普通 root（无 Forward）第一次吸收仍保持单条、isRoot False
        pages2 = self.makePages("帮助", "搜索")
        main2 = self.makeMain(pages2, searchView=pages2[1])
        main2.SwitchWidgetAndClear(1)
        root2 = main2._navHistory.current
        main2.SwitchWidgetByIndex(1, text="hello")
        self.assertEqual(len(main2._navHistory), 1)
        self.assertIs(main2._navHistory.current, root2)
        self.assertFalse(root2.isRoot)
        self.assertEqual(root2.kwargs, {"text": "hello"})
        self.assertFalse(main2._navHistory.can_forward)
        self.assertEqual(main2._navHistory.index, 0)

    # ---- 标题 / 权重 / extra ----
    def test_search_title_short_and_long_text(self):
        pages = self.makePages("搜索", "书A")
        main = self.makeMain(pages, searchView=pages[0])
        main.SwitchWidgetAndClear(0)
        main.SwitchWidgetByIndex(0, text="abcdefghijklmnop")
        e1 = main._navHistory.current
        self.assertEqual(e1.title, "搜索: abcdefghijklmnop")
        main.SwitchWidgetByIndex(0, text="abcdefghijklmnopq")
        e2 = main._navHistory.current
        self.assertEqual(e2.title, "搜索: abcdefghijklmno…")
        self.assertNotEqual(e2.id, e1.id)
        main.SwitchWidgetByIndex(1, text="hello")
        self.assertEqual(main._navHistory.current.title, "书A")  # 非 searchView 不带 text 后缀
        main.SwitchWidgetByIndex(0, text="")
        self.assertEqual(main._navHistory.current.title, "搜索")

    def test_entry_weight_uses_bytes_data_only(self):
        main, _ = self._buildShortMain()
        self.assertEqual(main._EntryWeight({"data": b"12345"}), 5)
        self.assertEqual(main._EntryWeight({"data": bytearray(b"123")}), 3)
        self.assertEqual(main._EntryWeight({"data": "12345"}), 0)
        self.assertEqual(main._EntryWeight({"data": None}), 0)
        self.assertEqual(main._EntryWeight({}), 0)
        self.assertEqual(main._EntryWeight(None), 0)

    def _buildShortMain(self):
        pages = self.makePages("首页")
        main = self.makeMain(pages)
        main.SwitchWidgetAndClear(0)
        return main, pages

    def test_weight_budget_applied_through_MainView_push(self):
        pages = self.makePages("首页", "图A", "图B")
        main = self.makeMain(pages, max_weight=10)
        main.SwitchWidgetAndClear(0)
        main.SwitchWidgetByIndex(1, data=b"12345678")
        self.assertEqual(len(main._navHistory), 2)
        main.SwitchWidgetByIndex(2, data=b"12345")
        self.assertEqual([e.widgetIndex for e in main._navHistory.entries], [2])
        self.assertEqual(main._navHistory.index, 0)
        self.assertEqual(main._navHistory.current.widgetIndex, 2)
        self.assertEqual(main.subStackList, [2])

    def test_capture_extra_before_switch_and_restore_after_switch(self):
        pages = self.makePages("首页", "详情", cls=ExtraPage)
        main = self.makeMain(pages)
        main.SwitchWidgetAndClear(0)
        pages[1].extra = {"label": "详情A", "cid": "123"}
        pages[1].events.clear()
        main.SwitchWidgetByIndex(1)
        entry = main._navHistory.current
        self.assertEqual(entry.extra, {"label": "详情A", "cid": "123"})
        self.assertEqual(pages[1].events, [
            ("capture",),
            ("switch", {}),
            ("restore", {"label": "详情A", "cid": "123"}),
        ])
        self.assertEqual(pages[1].calls, [{}])  # extra 不传给 SwitchCurrent
        pages[1].extra["label"] = "后来改的"
        self.assertEqual(entry.extra["label"], "详情A")  # 快照是拷贝

    def test_restore_extra_on_same_widget_replay(self):
        pages = self.makePages("首页", "详情", cls=ExtraPage)
        main = self.makeMain(pages)
        main.SwitchWidgetAndClear(0)
        pages[1].extra = {"label": "one"}
        main.SwitchWidgetByIndex(1, bookId="A")
        eA = main._navHistory.current
        pages[1].extra = {"label": "two"}
        main.SwitchWidgetByIndex(1, bookId="B")
        eB = main._navHistory.current
        self.assertEqual(eA.extra, {"label": "one"})
        self.assertEqual(eB.extra, {"label": "two"})
        pages[1].events.clear()
        main.SwitchWidgetLast()
        self.assertEqual(main._navHistory.current, eA)
        self.assertEqual(pages[1].calls[-1], {"bookId": "A"})
        self.assertEqual(pages[1].restoreCalls[-1], {"label": "one"})
        self.assertEqual([ev[0] for ev in pages[1].events], ["switch", "restore"])

    def test_plain_page_without_protocol_gets_empty_extra(self):
        pages = self.makePages("首页", "无协议页")
        main = self.makeMain(pages)
        main.SwitchWidgetAndClear(0)
        main.SwitchWidgetByIndex(1, foo="bar")
        entry = main._navHistory.current
        self.assertEqual(entry.extra, {})
        self.assertEqual(pages[1].calls, [{"foo": "bar"}])

    def test_capture_exception_is_swallowed_and_logged(self):
        class BadCapturePage(Page):
            def CaptureHistoryExtra(self):
                raise RuntimeError("capture boom")

        pages = self.makePages("首页")
        bad = self.track(BadCapturePage("坏页"))
        pages.append(bad)
        main = self.makeMain(pages)
        main.SwitchWidgetAndClear(0)
        with mock.patch.object(main_view_module.Log, "Error") as logErr:
            main.SwitchWidgetByIndex(1, x=1)
        self.assertEqual(main._navHistory.current.extra, {})
        self.assertEqual(bad.calls, [{"x": 1}])
        self.assertTrue(logErr.called)

    def test_restore_exception_is_swallowed_and_logged(self):
        class BadRestorePage(Page):
            def CaptureHistoryExtra(self):
                return {"x": 1}

            def RestoreHistoryExtra(self, extra):
                raise RuntimeError("restore boom")

        pages = self.makePages("首页")
        bad = self.track(BadRestorePage("坏页"))
        pages.append(bad)
        main = self.makeMain(pages)
        main.SwitchWidgetAndClear(0)
        with mock.patch.object(main_view_module.Log, "Error") as logErr:
            main.SwitchWidgetByIndex(1)
        entry = main._navHistory.current
        self.assertEqual(entry.extra, {"x": 1})
        self.assertEqual(main._widgetEntryId[1], entry.id)
        self.assertTrue(logErr.called)

    # ---- 边界 / 包装 ----
    def test_invalid_indices_are_ignored(self):
        pages = self.makePages("首页", "详情")
        main = self.makeMain(pages)
        main.SwitchWidgetAndClear(0)
        beforeEntries = list(main._navHistory.entries)
        beforeCalls = list(pages[0].calls)
        for bad in (-1, 2, 99, None, "abc"):
            self.assertIsNone(main.SwitchWidgetByIndex(bad))
            self.assertIsNone(main.SwitchWidgetAndClear(bad))
        self.assertEqual(main._navHistory.entries, beforeEntries)
        self.assertEqual(main._navHistory.index, 0)
        self.assertEqual(main.subStackWidget.currentIndex(), 0)
        self.assertEqual(pages[0].calls, beforeCalls)
        self.assertIsNone(main.SwitchWidget(None))
        self.assertEqual(len(main._navHistory), 1)

    def test_switch_last_next_noop_at_boundaries(self):
        pages = self.makePages("首页", "详情")
        main = self.makeMain(pages)
        main.SwitchWidgetAndClear(0)
        main.SwitchWidgetLast()
        main.SwitchWidgetNext()
        self.assertEqual(main._navHistory.index, 0)
        self.assertEqual(main.subStackWidget.currentIndex(), 0)
        self.assertEqual(pages[0].calls, [{"refresh": True}])
        main.SwitchWidgetByIndex(1)
        main.SwitchWidgetNext()
        self.assertEqual(main._navHistory.index, 1)
        self.assertEqual(main.subStackWidget.currentIndex(), 1)
        main.SwitchWidgetLast()
        main.SwitchWidgetLast()
        self.assertEqual(main._navHistory.index, 0)
        self.assertEqual(main.subStackWidget.currentIndex(), 0)
        self.assertEqual(len(pages[0].calls), 1)  # 跳过未变

    def test_switch_widget_maps_widget_to_index(self):
        pages = self.makePages("首页", "详情")
        main = self.makeMain(pages)
        main.SwitchWidgetAndClear(0)
        main.SwitchWidget(pages[1], bookId="W")
        self.assertEqual(main._navHistory.index, 1)
        self.assertEqual(main.subStackWidget.currentIndex(), 1)
        self.assertEqual(pages[1].calls, [{"bookId": "W"}])
        self.assertEqual(main.subStackList, [0, 1])

    def test_stale_finished_without_entry_compensates_only_when_landed_on_current_root(self):
        pages = self.makePages("首页", "书A")
        main = self.makeMain(pages)
        main.SwitchWidgetAndClear(0)
        root = main._navHistory.current
        self.assertIsNone(main._pendingEntry)

        # 模拟迟到 onFinished：历史里找不到旧 id、pending 为 None；落点 == 当前 root -> 强制补偿
        main._OnStackSwitchFinished(999999)
        self.assertEqual(pages[0].calls, [{"refresh": True}, {"refresh": True}])
        self.assertEqual(main._widgetEntryId.get(0), root.id)
        self.assertIs(main._navHistory.current, root)

        # 落点与当前 root widget 不一致 -> 不补偿（不能把别的页面当 root 应用）
        pages2 = self.makePages("首页", "书A")
        main2 = self.makeMain(pages2)
        main2.SwitchWidgetAndClear(0)
        main2.subStackWidget.setCurrentIndex(1)  # 模拟动画落在别的 widget
        main2._OnStackSwitchFinished(999999)
        self.assertEqual(pages2[0].calls, [{"refresh": True}])
        self.assertEqual(pages2[1].calls, [])
        self.assertIsNone(main2._widgetEntryId.get(1))

    # ---- 面包屑 ----
    def test_breadcrumb_click_current_is_noop(self):
        pages = self.makePages("首页", "A", "B")
        main = self.makeMain(pages)
        main.SwitchWidgetAndClear(0)
        main.SwitchWidgetByIndex(1)
        main.SwitchWidgetByIndex(2)
        calls = [len(p.calls) for p in pages]
        cur = main._navHistory.current
        main._OnHistoryButtonClicked(cur.id)
        main._OnHistoryButtonClicked(999999)
        main._OnHistoryMenuTriggered(cur.id)
        self.assertEqual(main._navHistory.index, 2)
        self.assertEqual(calls, [len(p.calls) for p in pages])
        self.assertEqual(main.subStackWidget.currentIndex(), 2)
        self.assertTrue(all(b.isChecked() == (i == 2) for i, b in enumerate(main.toolButtons)))

    def test_breadcrumb_click_old_keeps_forward_and_direction(self):
        pages = self.makePages("首页", "A", "B", "C")
        main = self.makeMain(pages)
        main.SwitchWidgetAndClear(0)
        for i in (1, 2, 3):
            main.SwitchWidgetByIndex(i)
        entry1 = main._navHistory.entries[1]
        main._OnHistoryButtonClicked(entry1.id)
        self.assertEqual(main._navHistory.index, 1)
        self.assertEqual(len(main._navHistory), 4)
        self.assertTrue(main._navHistory.can_forward)
        self.assertEqual(main.subStackWidget.currentIndex(), 1)
        self.assertEqual(main.subStackWidget.dispatch[-1].animationType, AnimationEnum.RightToLeft)
        self.assertEqual(main.subStackWidget.dispatch[-1].index, 1)
        self.assertEqual(pages[1].calls, [{}])
        self.assertEqual([b.isChecked() for b in main.toolButtons],
                         [False, True, False, False])

        main.SwitchWidgetNext()
        self.assertEqual(main._navHistory.index, 2)
        self.assertEqual(main.subStackWidget.currentIndex(), 2)
        self.assertEqual(main.subStackWidget.dispatch[-1].animationType, AnimationEnum.LeftToRight)
        self.assertEqual(main.subStackWidget.dispatch[-1].index, 2)

        main._OnHistoryButtonClicked(main._navHistory.entries[3].id)
        self.assertEqual(main._navHistory.index, 3)
        self.assertEqual(main.subStackWidget.currentIndex(), 3)
        self.assertEqual(main.subStackWidget.dispatch[-1].animationType, AnimationEnum.LeftToRight)
        self.assertEqual([e.widgetIndex for e in main._navHistory.entries], [0, 1, 2, 3])
        self.assertEqual(len(main._navHistory), 4)

    def test_history_menu_triggered_behaves_like_breadcrumb(self):
        pages = self.makePages("首页", "A", "B", "C")
        main = self.makeMain(pages)
        main.SwitchWidgetAndClear(0)
        for i in (1, 2, 3):
            main.SwitchWidgetByIndex(i)
        main._OnHistoryMenuTriggered(main._navHistory.entries[1].id)
        self.assertEqual(main._navHistory.index, 1)
        self.assertEqual(len(main._navHistory), 4)
        self.assertTrue(main._navHistory.can_forward)
        main._OnHistoryMenuTriggered(main._navHistory.entries[2].id, False)
        self.assertEqual(main._navHistory.index, 2)
        self.assertEqual(main.subStackWidget.currentIndex(), 2)
        self.assertEqual(len(main._navHistory), 4)

    def test_breadcrumb_button_click_goes_through_button_group_id(self):
        pages = self.makePages("首页", "A", "B")
        main = self.makeMain(pages)
        main.SwitchWidgetAndClear(0)
        main.SwitchWidgetByIndex(1)
        main.SwitchWidgetByIndex(2)
        self.assertEqual(main.toolButtonGroup.id(main.toolButtons[0]),
                         main._navHistory.entries[0].id)
        main.toolButtons[0].click()
        self.assertEqual(main._navHistory.index, 0)
        self.assertEqual(main.subStackWidget.currentIndex(), 0)
        self.assertEqual(len(main._navHistory), 3)
        self.assertTrue(main._navHistory.can_forward)
        # 重建后重新取按钮，再点最后一项（entry.id == QButtonGroup id）
        lastBtn = main.toolButtons[2]
        self.assertEqual(main.toolButtonGroup.id(lastBtn),
                         main._navHistory.entries[2].id)
        lastBtn.click()
        self.assertEqual(main._navHistory.index, 2)
        self.assertEqual(main.subStackWidget.currentIndex(), 2)
        self.assertEqual(len(main._navHistory), 3)

    # ---- 登出重置 ----
    def test_reset_history_for_logout_keeps_current_as_root_no_switch(self):
        pages = self.makePages("首页", "A", "B", "C")
        main = self.makeMain(pages)
        main.SwitchWidgetAndClear(0)
        for i in (1, 2, 3):
            main.SwitchWidgetByIndex(i)
        main.SwitchWidgetLast()  # pointer 2
        main.SwitchWidgetLast()  # pointer 1 (A); 保留 forward 供验证被清掉
        cur = main._navHistory.current
        self.assertEqual(cur.widgetIndex, 1)
        self.assertEqual(main._navHistory.index, 1)
        self.assertTrue(main._navHistory.can_forward)
        page1Calls = list(pages[1].calls)
        allCalls = [len(p.calls) for p in pages]

        newEntry = main.ResetHistoryForLogout()
        self.assertEqual(len(main._navHistory), 1)
        self.assertEqual(main._navHistory.index, 0)
        self.assertIs(main._navHistory.current, newEntry)
        self.assertTrue(newEntry.isRoot)
        self.assertEqual(newEntry.widgetIndex, cur.widgetIndex)
        self.assertEqual(newEntry.kwargs, cur.kwargs)
        self.assertEqual(newEntry.title, cur.title)
        self.assertEqual(newEntry.extra, cur.extra)
        self.assertEqual(newEntry.weight, cur.weight)
        self.assertGreater(newEntry.id, cur.id)
        self.assertEqual(main._widgetEntryId[cur.widgetIndex], newEntry.id)
        self.assertFalse(main._navHistory.can_back)
        self.assertFalse(main._navHistory.can_forward)
        self.assertEqual(allCalls, [len(p.calls) for p in pages])  # 不 SwitchCurrent
        self.assertEqual(pages[1].calls, page1Calls)
        self.assertIsNone(main._pendingEntry)
        self.assertFalse(main._pendingForce)
        self.assertEqual(len(main.toolButtons), 1)
        self.assertEqual(main.toolButtonGroup.id(main.toolButtons[0]), newEntry.id)
        self.assertTrue(main.toolButtons[0].isChecked())
        # 原 Forward 已丢弃
        self.assertIsNone(main._navHistory.forward())
        main.SwitchWidgetNext()
        self.assertEqual(main._navHistory.index, 0)
        self.assertEqual(main.subStackWidget.currentIndex(), 1)

    def test_reset_history_for_logout_with_none_current_is_noop(self):
        main = self.makeMain(self.makePages("首页"))
        self.assertIsNone(main.ResetHistoryForLogout())
        self.assertEqual(len(main._navHistory), 0)

    # ---- 顶栏 ----
    def test_topbar_entry_ids_checked_and_separators(self):
        pages = self.makePages("首页", "漫画详情")
        main = self.makeMain(pages)
        main.SwitchWidgetAndClear(0)
        main.SwitchWidgetByIndex(1, bookId="A")
        main.SwitchWidgetByIndex(1, bookId="B")
        self.assertEqual(len(main.toolButtons), 3)
        ids = [main.toolButtonGroup.id(b) for b in main.toolButtons]
        self.assertEqual(ids, [e.id for e in main._navHistory.entries])
        self.assertEqual(main.subStackList, [0, 1, 1])
        self.assertEqual(len(set(ids)), 3)
        self.assertNotEqual(ids[1], ids[2])
        self.assertEqual([b.isChecked() for b in main.toolButtons], [False, False, True])
        self.assertTrue(all(b.isCheckable() for b in main.toolButtons))
        self.assertEqual(len(main.toolLabels), 2)
        self.assertTrue(all(isinstance(lb, QLabel) for lb in main.toolLabels))
        self.assertTrue(all(lb.text() == ">" for lb in main.toolLabels))
        self.assertTrue(all(lb.property("role") == "breadcrumbSep" for lb in main.toolLabels))
        self.assertEqual(len(main.menuLayout.widgets), 5)
        self.assertEqual(main.toolEllipsisButtons, [])

    def test_topbar_collapse_window_for_all_positions(self):
        for total in (1, 6, 7, 8, 10, 14):
            main, _ = self._buildLongHistory(total)
            entries = main._navHistory.entries
            self.assertEqual(len(entries), total)
            for cur in range(total):
                if main._navHistory.index != cur:
                    self.assertIsNotNone(main._navHistory.go(cur))
                main.UpdateTabBar()
                btns = main.toolButtons
                ell = main.toolEllipsisButtons
                labels = main.toolLabels
                entryIds = [e.id for e in entries]
                btnIds = [main.toolButtonGroup.id(b) for b in btns]
                self.assertEqual(len(btnIds), len(set(btnIds)))
                self.assertTrue(set(btnIds).issubset(set(entryIds)))
                self.assertEqual(btnIds[0], entries[0].id)  # 根永远显示
                self.assertIn(entries[cur].id, btnIds)  # 当前始终可见
                checked = [b for b in btns if b.isChecked()]
                self.assertEqual(len(checked), 1)
                self.assertEqual(main.toolButtonGroup.id(checked[0]), entries[cur].id)
                self.assertEqual(len(labels), len(btns) + len(ell) - 1)
                self.assertEqual(len(main.menuLayout.widgets), len(btns) + len(ell) + len(labels))
                if total <= 6:
                    self.assertEqual(ell, [])
                    self.assertEqual(btnIds, entryIds)
                    self.assertEqual(len(btns), total)
                else:
                    self.assertGreaterEqual(len(ell), 1)
                    self.assertLessEqual(len(btns), 5)
                    self.assertLessEqual(len(btns) + len(ell), 7)

    def test_topbar_ellipsis_menu_lists_all_entries_and_trigger_navigates(self):
        main, pages = self._buildLongHistory(10)
        entries = main._navHistory.entries
        self.assertEqual(main._navHistory.index, 9)
        ell = main.toolEllipsisButtons
        self.assertEqual(len(ell), 1)
        button = ell[0]
        self.assertEqual(button.text(), "…")
        self.assertNotIn(button, main.toolButtons)
        self.assertEqual(button.popupMode(), QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = button.menu()
        self.assertIsInstance(menu, QMenu)
        actions = menu.actions()
        self.assertEqual(len(actions), len(entries))
        self.assertEqual([a.text() for a in actions], [e.title for e in entries])
        self.assertEqual([a.isChecked() for a in actions], [i == 9 for i in range(10)])
        self.assertTrue(all(a.isCheckable() for a in actions))

        actions[3].trigger()
        self.assertEqual(main._navHistory.index, 3)
        self.assertEqual(len(main._navHistory), 10)
        self.assertTrue(main._navHistory.can_forward)
        self.assertEqual(main.subStackWidget.currentIndex(), 1)
        self.assertEqual(pages[1].calls[-1], {"bookId": "b2"})
        self.assertEqual(sum(1 for b in main.toolButtons if b.isChecked()), 1)
        newEll = main.toolEllipsisButtons[0]
        self.assertIsNot(newEll, button)
        self.assertEqual([a.isChecked() for a in newEll.menu().actions()],
                         [i == 3 for i in range(10)])

    def test_menu_current_action_trigger_restores_checked_without_navigation(self):
        main, pages = self._buildLongHistory(10)
        entries = main._navHistory.entries
        self.assertEqual(main._navHistory.index, 9)
        button = main.toolEllipsisButtons[0]
        actions = button.menu().actions()
        self.assertEqual([a.isChecked() for a in actions], [i == 9 for i in range(10)])
        callsBefore = len(pages[1].calls)
        stackCallsBefore = list(main.subStackWidget.dispatch)

        actions[9].trigger()  # 点当前菜单项：QAction 会先把 checked 翻成 False

        self.assertEqual(main._navHistory.index, 9)
        self.assertEqual(len(main._navHistory), 10)
        self.assertIs(main.toolEllipsisButtons[0], button)  # 未重建菜单
        self.assertTrue(actions[9].isChecked())  # 已恢复勾选
        self.assertEqual([a.isChecked() for a in actions], [i == 9 for i in range(10)])
        self.assertEqual(len(pages[1].calls), callsBefore)  # 无重复导航
        self.assertEqual(main.subStackWidget.dispatch, stackCallsBefore)
        self.assertEqual(sum(1 for b in main.toolButtons if b.isChecked()), 1)

        # 非当前项：仍跳转；重建后仅目标项 checked
        actions[3].trigger()
        self.assertEqual(main._navHistory.index, 3)
        self.assertEqual(len(main._navHistory), 10)
        self.assertTrue(main._navHistory.can_forward)
        self.assertEqual(main.subStackWidget.currentIndex(), 1)
        self.assertEqual(pages[1].calls[-1], {"bookId": "b2"})
        newEll = main.toolEllipsisButtons[0]
        self.assertIsNot(newEll, button)
        newActions = newEll.menu().actions()
        self.assertEqual(len(newActions), 10)
        self.assertEqual([a.isChecked() for a in newActions], [i == 3 for i in range(10)])
        checkedButtons = [b for b in main.toolButtons if b.isChecked()]
        self.assertEqual(len(checkedButtons), 1)
        self.assertEqual(main.toolButtonGroup.id(checkedButtons[0]), entries[3].id)

    def test_topbar_long_title_elided_with_full_tooltip_and_max_width(self):
        longTitle = "作者：" + "很长的作者名字" * 12
        pages = self.makePages("首页", "书")
        main = self.makeMain(pages)
        main.SwitchWidgetAndClear(0)
        pages[1].setWindowTitle(longTitle)
        main.SwitchWidgetByIndex(1)
        entry = main._navHistory.current
        self.assertEqual(entry.title, longTitle)
        button = main.toolButtons[-1]
        self.assertEqual(button.toolTip(), longTitle)
        self.assertNotEqual(button.text(), longTitle)
        self.assertLess(len(button.text()), len(longTitle))
        self.assertIn("…", button.text())
        self.assertEqual(button.maximumWidth(), 160)
        self.assertEqual(button.text(),
                         button.fontMetrics().elidedText(longTitle, Qt.ElideRight, 112))
        rootButton = main.toolButtons[0]
        self.assertEqual(rootButton.toolTip(), "首页")
        self.assertEqual(rootButton.text(), "首页")

    def test_clear_tabbar_removes_group_buttons_and_keeps_history(self):
        main, _ = self._buildLongHistory(9)
        self.assertEqual(len(main._navHistory), 9)
        self.assertGreaterEqual(len(main.toolEllipsisButtons), 1)
        oldButtons = list(main.toolButtons)
        oldLabels = list(main.toolLabels)
        oldEllipsis = list(main.toolEllipsisButtons)
        historyBefore = list(main._navHistory.entries)
        indexBefore = main._navHistory.index

        main.ClearTabBar()
        self.assertEqual(main.toolButtons, [])
        self.assertEqual(main.toolLabels, [])
        self.assertEqual(main.toolEllipsisButtons, [])
        self.assertEqual(main.menuLayout.widgets, [])
        self.assertEqual(main.toolButtonGroup.buttons(), [])
        self.assertEqual(list(main._navHistory.entries), historyBefore)
        self.assertEqual(main._navHistory.index, indexBefore)
        self.assertEqual(main.subStackList, [e.widgetIndex for e in historyBefore])
        for button in oldButtons + oldEllipsis:
            self.assertNotIn(button, main.menuLayout.widgets)
        for label in oldLabels:
            self.assertNotIn(label, main.menuLayout.widgets)
        if shiboken6 is not None:
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            for widget in oldButtons + oldLabels + oldEllipsis:
                self.assertFalse(shiboken6.isValid(widget), "ClearTabBar 应 deleteLater 旧控件")

        main.UpdateTabBar()
        self.assertGreater(len(main.toolButtons), 0)
        self.assertEqual(len(main.toolButtonGroup.buttons()), len(main.toolButtons))
        self.assertEqual(sum(1 for b in main.toolButtons if b.isChecked()), 1)

    def test_tabbar_on_empty_history_is_empty_and_clear_is_idempotent(self):
        main = self.makeMain(self.makePages("首页"))
        main.UpdateTabBar()
        self.assertEqual(main.toolButtons, [])
        self.assertEqual(main.toolLabels, [])
        self.assertEqual(main.toolEllipsisButtons, [])
        main.ClearTabBar()
        main.ClearTabBar()
        self.assertEqual(main.toolButtons, [])


# ===========================================================================
# 3. AnimationStackWidget：方向 / onFinished / 兼容 / latest-wins
# ===========================================================================
class AnimationStackWidgetTest(WidgetTestCase):

    def makeStack(self, *titles):
        stack = self.track(AnimationStackWidget())
        stack.resize(400, 300)
        pages = [Page(title) for title in titles]
        for page in pages:
            stack.addWidget(page)
        stack.setCurrentIndex(0)
        return stack, pages

    def test_explicit_left_to_right_sets_start_end_duration_and_callback(self):
        stack, pages = self.makeStack("A", "B")
        called = []
        stack.SwitchWidgetByIndex(
            1, animationType=AnimationEnum.LeftToRight,
            onFinished=lambda: called.append("done"), bookId="x")
        self.assertEqual(stack.nextIndex, 1)
        self.assertEqual(stack.animationType, AnimationEnum.LeftToRight)
        width = stack.geometry().width()
        self.assertGreater(width, 0)
        self.assertEqual(stack.animation.startValue(), width)
        self.assertEqual(stack.animation.endValue(), 0)
        self.assertEqual(stack.animation.duration(), 250)
        self.assertEqual(stack.currentIndex(), 0)
        self.assertEqual(called, [])
        self.assertEqual(pages[1].calls, [])
        QTest.qWait(400)
        self.assertEqual(called, ["done"])
        self.assertEqual(stack.currentIndex(), 1)
        self.assertIsNone(stack._onFinished)
        self.assertEqual(stack.switchArg, {})
        self.assertEqual(pages[1].calls, [])  # 回调路径不额外调 SwitchCurrent

    def test_explicit_right_to_left_is_not_forced_forward(self):
        stack, pages = self.makeStack("A", "B", "C")
        stack.subStackList = [0]  # 旧推断在 currentIndex=1 / target=1 会得到 LeftToRight
        stack.setCurrentIndex(1)
        called = []
        stack.SwitchWidgetByIndex(
            1, animationType=AnimationEnum.RightToLeft,
            onFinished=lambda: called.append("first"), text="back")
        self.assertEqual(stack.animationType, AnimationEnum.RightToLeft)
        width = stack.geometry().width()
        self.assertEqual(stack.animation.startValue(), 0)
        self.assertEqual(stack.animation.endValue(), width)
        QTest.qWait(400)
        self.assertEqual(called, ["first"])
        self.assertEqual(stack.currentIndex(), 1)

        stack.SwitchWidgetByIndex(
            1, animationType=AnimationEnum.RightToLeft,
            onFinished=lambda: called.append("second"), text="again")
        self.assertEqual(stack.animationType, AnimationEnum.RightToLeft)
        self.assertEqual(stack.animation.startValue(), 0)
        self.assertEqual(stack.animation.endValue(), width)
        QTest.qWait(400)
        self.assertEqual(called, ["first", "second"])
        self.assertEqual(pages[1].calls, [])

    def test_latest_wins_only_last_callback_fires(self):
        stack, pages = self.makeStack("A", "B", "C")
        called = []
        stack.SwitchWidgetByIndex(
            1, animationType=AnimationEnum.LeftToRight,
            onFinished=lambda: called.append("one"), bookId="A")
        stack.SwitchWidgetByIndex(
            2, animationType=AnimationEnum.LeftToRight,
            onFinished=lambda: called.append("two"), bookId="B")
        self.assertEqual(stack.nextIndex, 2)
        QTest.qWait(450)
        self.assertEqual(called, ["two"])
        self.assertEqual(stack.currentIndex(), 2)
        self.assertEqual(pages[1].calls, [])
        self.assertEqual(pages[2].calls, [])
        self.assertIsNone(stack._onFinished)
        self.assertEqual(stack.switchArg, {})

    def test_legacy_without_onfinished_calls_SwitchCurrent_with_kwargs(self):
        stack, pages = self.makeStack("A", "B")
        stack.SwitchWidgetByIndex(1, bookId="legacy", page=2)
        self.assertIsNone(stack._onFinished)
        self.assertEqual(stack.animationType, AnimationEnum.LeftToRight)
        QTest.qWait(400)
        self.assertEqual(stack.currentIndex(), 1)
        self.assertEqual(pages[1].calls, [{"bookId": "legacy", "page": 2}])
        self.assertEqual(stack.switchArg, {})

    def test_legacy_direction_inference_still_uses_subStackList(self):
        stack, pages = self.makeStack("A", "B", "C")
        stack.subStackList = [0, 1, 2]
        stack.setCurrentIndex(1)
        stack.SwitchWidgetByIndex(0, text="go0")
        self.assertEqual(stack.animationType, AnimationEnum.RightToLeft)
        self.assertEqual(stack.animation.startValue(), 0)
        self.assertEqual(stack.animation.endValue(), stack.geometry().width())
        QTest.qWait(400)
        self.assertEqual(stack.currentIndex(), 0)
        self.assertEqual(pages[0].calls, [{"text": "go0"}])
        stack.SwitchWidgetByIndex(2, text="go2")
        self.assertEqual(stack.animationType, AnimationEnum.LeftToRight)
        self.assertEqual(stack.animation.startValue(), stack.geometry().width())
        self.assertEqual(stack.animation.endValue(), 0)
        QTest.qWait(400)
        self.assertEqual(stack.currentIndex(), 2)
        self.assertEqual(pages[2].calls, [{"text": "go2"}])

    def test_reentrant_callback_navigation_state_survives(self):
        stack, pages = self.makeStack("A", "B", "C")
        called = []

        def first():
            called.append("first")
            stack.SwitchWidgetByIndex(
                2, animationType=AnimationEnum.LeftToRight,
                onFinished=lambda: called.append("second"), bookId="C")

        stack.SwitchWidgetByIndex(
            1, animationType=AnimationEnum.LeftToRight,
            onFinished=first, bookId="B")
        QTest.qWait(800)
        self.assertEqual(called, ["first", "second"])
        self.assertEqual(stack.currentIndex(), 2)
        self.assertIsNone(stack._onFinished)
        self.assertEqual(stack.switchArg, {})
        self.assertEqual(pages[1].calls, [])
        self.assertEqual(pages[2].calls, [])


# ===========================================================================
# 4. MainView + 真实 AnimationStackWidget：快速连点 latest-wins
# ===========================================================================
class MainViewAnimationIntegrationTest(WidgetTestCase):

    def makeRealMain(self, *titles):
        pages = self.makePages(*titles)
        stack = self.track(AnimationStackWidget())
        stack.resize(400, 300)
        for page in pages:
            stack.addWidget(page)
        stack.setCurrentIndex(0)
        main = self.makeMain(pages, stack=stack)
        return main, pages, stack

    def test_rapid_push_latest_wins_and_previous_entry_is_not_marked_applied(self):
        main, pages, stack = self.makeRealMain("首页", "书A", "书B")
        main.SwitchWidgetAndClear(0)
        self.assertEqual(pages[0].calls, [{"refresh": True}])
        self.assertEqual(stack.currentIndex(), 0)

        main.SwitchWidgetByIndex(1, bookId="A")
        entryA = main._navHistory.current
        self.assertEqual(stack.currentIndex(), 0)  # 动画中 currentIndex 未切
        self.assertEqual(stack.animationType, AnimationEnum.LeftToRight)
        self.assertEqual(stack.animation.state(), QAbstractAnimation.State.Running)

        main.SwitchWidgetByIndex(2, bookId="B")
        entryB = main._navHistory.current
        self.assertEqual(main._navHistory.index, 2)
        self.assertEqual(stack.nextIndex, 2)
        self.assertEqual(stack.animationType, AnimationEnum.LeftToRight)

        QTest.qWait(450)
        self.assertEqual(stack.currentIndex(), 2)
        self.assertEqual(stack.animation.state(), QAbstractAnimation.State.Stopped)
        self.assertEqual(main._navHistory.index, 2)
        self.assertIs(main._navHistory.current, entryB)
        self.assertEqual(pages[1].calls, [])  # 被覆盖的中间目标从未 SwitchCurrent
        self.assertEqual(pages[2].calls, [{"bookId": "B"}])
        self.assertIsNone(main._pendingEntry)
        self.assertFalse(main._pendingForce)
        self.assertEqual(main._widgetEntryId.get(2), entryB.id)
        self.assertIsNone(main._widgetEntryId.get(1))
        self.assertEqual([e.widgetIndex for e in main._navHistory.entries], [0, 1, 2])
        self.assertEqual(len(main.toolButtons), 3)
        self.assertTrue(main.toolButtons[2].isChecked())

        # Back 到被跳过的 A：必须重放
        main.SwitchWidgetLast()
        self.assertEqual(main._navHistory.index, 1)
        self.assertEqual(stack.animationType, AnimationEnum.RightToLeft)
        self.assertEqual(stack.currentIndex(), 2)  # 动画中仍旧
        QTest.qWait(450)
        self.assertEqual(stack.currentIndex(), 1)
        self.assertEqual(pages[1].calls, [{"bookId": "A"}])
        self.assertEqual(main._widgetEntryId.get(1), entryA.id)
        self.assertIsNone(main._pendingEntry)
        self.assertTrue(main.toolButtons[1].isChecked())

        # Forward 回 B：B 状态未变 -> 跳过 SwitchCurrent
        main.SwitchWidgetNext()
        self.assertEqual(main._navHistory.index, 2)
        self.assertEqual(stack.animationType, AnimationEnum.LeftToRight)
        QTest.qWait(450)
        self.assertEqual(stack.currentIndex(), 2)
        self.assertEqual(pages[2].calls, [{"bookId": "B"}])
        self.assertEqual(stack.subStackList, [0])  # MainView 不写旧 subStackList

    def test_rapid_back_back_latest_wins(self):
        main, pages, stack = self.makeRealMain("首页", "A", "B", "C")
        main.SwitchWidgetAndClear(0)
        for idx, kw in [(1, {"bookId": "A"}), (2, {"bookId": "B"}), (3, {"bookId": "C"})]:
            main.SwitchWidgetByIndex(idx, **kw)
            QTest.qWait(400)
        self.assertEqual(stack.currentIndex(), 3)
        self.assertEqual(main._navHistory.index, 3)
        self.assertEqual([len(p.calls) for p in pages], [1, 1, 1, 1])

        main.SwitchWidgetLast()
        main.SwitchWidgetLast()
        self.assertEqual(main._navHistory.index, 1)
        self.assertEqual(stack.animationType, AnimationEnum.RightToLeft)
        self.assertEqual(stack.currentIndex(), 3)
        QTest.qWait(450)
        self.assertEqual(stack.currentIndex(), 1)
        self.assertIsNone(main._pendingEntry)
        # 中间目标 B 没有重新 SwitchCurrent；落点 A 原本就已应用 -> 也跳过
        self.assertEqual(len(pages[2].calls), 1)
        self.assertEqual(len(pages[1].calls), 1)
        self.assertTrue(main.toolButtons[1].isChecked())
        self.assertEqual(sum(1 for b in main.toolButtons if b.isChecked()), 1)
        self.assertEqual([e.widgetIndex for e in main._navHistory.entries], [0, 1, 2, 3])

    def test_rapid_back_then_forward_latest_wins(self):
        main, pages, stack = self.makeRealMain("首页", "A", "B")
        main.SwitchWidgetAndClear(0)
        main.SwitchWidgetByIndex(1, bookId="A")
        QTest.qWait(400)
        main.SwitchWidgetByIndex(2, bookId="B")
        QTest.qWait(400)
        self.assertEqual(stack.currentIndex(), 2)
        self.assertEqual(main._navHistory.index, 2)

        main.SwitchWidgetLast()
        self.assertEqual(main._navHistory.index, 1)
        self.assertEqual(stack.animationType, AnimationEnum.RightToLeft)
        main.SwitchWidgetNext()
        self.assertEqual(main._navHistory.index, 2)
        self.assertEqual(stack.animationType, AnimationEnum.LeftToRight)
        QTest.qWait(450)
        self.assertEqual(stack.currentIndex(), 2)
        self.assertEqual(main._navHistory.index, 2)
        self.assertIsNone(main._pendingEntry)
        self.assertEqual(pages[1].calls, [{"bookId": "A"}])  # 中间目标未重放
        self.assertEqual(pages[2].calls, [{"bookId": "B"}])  # 落点已应用 -> 跳过
        self.assertTrue(main.toolButtons[2].isChecked())

    def test_logout_during_animation_compensates_root_and_back_stays_applied(self):
        main, pages, stack = self.makeRealMain("首页", "书A", "评论B")
        main.SwitchWidgetAndClear(0)
        self.assertEqual(pages[0].calls, [{"refresh": True}])

        main.SwitchWidgetByIndex(1, bookId="A")  # 250ms 动画进行中
        self.assertEqual(main._navHistory.index, 1)
        self.assertEqual(stack.animation.state(), QAbstractAnimation.State.Running)
        self.assertEqual(stack.currentIndex(), 0)
        self.assertEqual(pages[1].calls, [])
        oldEntry = main._navHistory.current

        newEntry = main.ResetHistoryForLogout()  # 动画中登出
        self.assertEqual(len(main._navHistory), 1)
        self.assertTrue(newEntry.isRoot)
        self.assertEqual(newEntry.widgetIndex, 1)
        self.assertEqual(newEntry.kwargs, {"bookId": "A"})
        self.assertNotEqual(newEntry.id, oldEntry.id)
        # 动画中登出不提前写 mapping（等补偿 _ApplyEntry(force=True) 成功后才写）
        self.assertIsNone(main._widgetEntryId.get(1))
        self.assertIsNone(main._pendingEntry)
        self.assertEqual(pages[1].calls, [])  # 登出瞬间尚未补偿

        QTest.qWait(450)
        self.assertEqual(stack.currentIndex(), 1)
        self.assertEqual(stack.animation.state(), QAbstractAnimation.State.Stopped)
        self.assertEqual(main._navHistory.index, 0)
        self.assertEqual(main._navHistory.current.id, newEntry.id)
        self.assertEqual(pages[1].calls, [{"bookId": "A"}])  # 补偿 _ApplyEntry(root, force=True)
        self.assertEqual(main._widgetEntryId.get(1), newEntry.id)
        self.assertIsNone(main._pendingEntry)
        self.assertFalse(main._pendingForce)
        self.assertEqual(len(main.toolButtons), 1)
        self.assertTrue(main.toolButtons[0].isChecked())

        # 从该 root 再开新页，再 Back 回 root：内容保持已正确应用（非空），mapping 仍指向 root
        main.SwitchWidgetByIndex(2, bookId="B")
        self.assertEqual([e.widgetIndex for e in main._navHistory.entries], [1, 2])
        self.assertEqual(main._navHistory.index, 1)
        QTest.qWait(450)
        self.assertEqual(stack.currentIndex(), 2)
        self.assertEqual(pages[2].calls, [{"bookId": "B"}])

        main.SwitchWidgetLast()
        self.assertEqual(main._navHistory.index, 0)
        self.assertEqual(stack.animationType, AnimationEnum.RightToLeft)
        QTest.qWait(450)
        self.assertEqual(stack.currentIndex(), 1)
        self.assertEqual(main._navHistory.index, 0)
        self.assertEqual(main._navHistory.current.id, newEntry.id)
        self.assertEqual(pages[1].calls, [{"bookId": "A"}])
        self.assertEqual(main._widgetEntryId.get(1), newEntry.id)
        self.assertIsNone(main._pendingEntry)
        self.assertTrue(main.toolButtons[0].isChecked())

    def test_logout_during_animation_preempted_by_other_widget_recovers_on_back(self):
        """L2：动画中登出后立刻开另一个 widget（旧 onFinished 被 latest-wins 抢占）。"""
        main, pages, stack = self.makeRealMain("首页", "书A", "评论B")
        main.SwitchWidgetAndClear(0)
        main.SwitchWidgetByIndex(1, bookId="A")  # 0→1 动画
        self.assertEqual(stack.animation.state(), QAbstractAnimation.State.Running)
        self.assertIsNone(main._widgetEntryId.get(1))

        root = main.ResetHistoryForLogout()  # 动画中登出：不得提前写 mapping[1]
        self.assertEqual(len(main._navHistory), 1)
        self.assertEqual(root.widgetIndex, 1)
        self.assertEqual(root.kwargs, {"bookId": "A"})
        self.assertIsNone(main._widgetEntryId.get(1))
        self.assertIsNone(main._pendingEntry)

        # 250ms 结束前立刻开另一个 widget：旧 onFinished 被 latest-wins 覆盖，不会补偿
        main.SwitchWidgetByIndex(2, bookId="B")
        self.assertEqual([e.widgetIndex for e in main._navHistory.entries], [1, 2])
        self.assertEqual(main._navHistory.index, 1)
        entryB = main._navHistory.current
        self.assertEqual(main._pendingEntry, entryB)
        self.assertEqual(stack.nextIndex, 2)
        self.assertEqual(stack.currentIndex(), 0)  # 动画重启中

        QTest.qWait(450)
        self.assertEqual(stack.currentIndex(), 2)
        self.assertEqual(stack.animation.state(), QAbstractAnimation.State.Stopped)
        self.assertEqual(main._navHistory.index, 1)
        self.assertEqual(pages[2].calls, [{"bookId": "B"}])  # 新导航正常生效
        self.assertEqual(pages[1].calls, [])  # A 从未被应用（旧回调被抢占）
        self.assertEqual(main._widgetEntryId.get(2), entryB.id)
        self.assertIsNone(main._widgetEntryId.get(1))  # 关键：旧 root 的 mapping 未被提前命中
        self.assertIsNone(main._pendingEntry)
        self.assertFalse(main._pendingForce)

        # Back 回登出后的 root(widget1)：mapping 不匹配 -> 必须 SwitchCurrent 恢复 A
        main.SwitchWidgetLast()
        self.assertEqual(main._navHistory.index, 0)
        self.assertEqual(main.subStackWidget.currentIndex(), 2)  # 动画中
        self.assertEqual(stack.animationType, AnimationEnum.RightToLeft)
        QTest.qWait(450)
        self.assertEqual(stack.currentIndex(), 1)
        self.assertEqual(main._navHistory.index, 0)
        self.assertEqual(main._navHistory.current.id, root.id)
        self.assertEqual(pages[1].calls, [{"bookId": "A"}])  # 只重放一次
        self.assertEqual(main._widgetEntryId.get(1), root.id)
        self.assertIsNone(main._pendingEntry)
        self.assertTrue(main.toolButtons[0].isChecked())
        self.assertEqual(sum(1 for b in main.toolButtons if b.isChecked()), 1)

        # 动画已停止的普通登出：照旧写 mapping，且不再次 SwitchCurrent
        settled = main.ResetHistoryForLogout()
        self.assertFalse(main._IsStackAnimating())
        self.assertEqual(len(main._navHistory), 1)
        self.assertEqual(main._widgetEntryId.get(1), settled.id)
        self.assertEqual(pages[1].calls, [{"bookId": "A"}])
        self.assertIsNone(main._pendingEntry)

    def test_logout_during_animation_preempted_by_same_widget_push(self):
        """L2 变体：动画中登出后立刻对同一 widget 以新参数 push（latest-wins 抢占）。"""
        main, pages, stack = self.makeRealMain("首页", "书A", "评论B")
        main.SwitchWidgetAndClear(0)
        main.SwitchWidgetByIndex(1, bookId="A")
        root = main.ResetHistoryForLogout()
        self.assertIsNone(main._widgetEntryId.get(1))

        main.SwitchWidgetByIndex(1, bookId="B")  # 同一 widget 不同参数 -> push 新条目
        self.assertEqual([e.widgetIndex for e in main._navHistory.entries], [1, 1])
        self.assertEqual(main._navHistory.index, 1)
        self.assertTrue(main._navHistory.entries[0].isRoot)
        entryB = main._navHistory.current
        QTest.qWait(450)
        self.assertEqual(stack.currentIndex(), 1)
        self.assertEqual(pages[1].calls, [{"bookId": "B"}])
        self.assertEqual(main._widgetEntryId.get(1), entryB.id)

        # Back 回 root：当前 index 相同 -> 直达，但 mapping 指向 B 条目，必须重放 A
        main.SwitchWidgetLast()
        self.assertEqual(main._navHistory.index, 0)
        self.assertEqual(stack.currentIndex(), 1)
        self.assertEqual(pages[1].calls, [{"bookId": "B"}, {"bookId": "A"}])
        self.assertEqual(main._widgetEntryId.get(1), root.id)
        self.assertIsNone(main._pendingEntry)

    def test_reset_history_for_logout_mapping_guard_source(self):
        src = inspect.getsource(MainView.ResetHistoryForLogout)
        self.assertIn("if not self._IsStackAnimating():", src)
        self.assertLess(src.index("if not self._IsStackAnimating():"),
                        src.index("self._widgetEntryId[cur.widgetIndex] = entry.id"))


# ===========================================================================
# 5. 源码接线 / 登出钩子
# ===========================================================================
class WiringSourceTest(unittest.TestCase):

    def test_mainview_init_initializes_history_and_wires_ids_source(self):
        src = inspect.getsource(MainView.__init__)
        self.assertIn(
            "self._navHistory = NavigationHistory(max_entries=50, max_weight=32 * 1024 * 1024)", src)
        self.assertIn("self._widgetEntryId = {}", src)
        self.assertIn("self._pendingEntry = None", src)
        self.assertIn("self._pendingForce = False", src)
        self.assertIn("self.toolEllipsisButtons = []", src)
        self.assertIn("self.toolButtonGroup.idClicked.connect(self._OnHistoryButtonClicked)", src)
        self.assertIn("self._InitHistoryRoot(self.subStackWidget.indexOf(self.helpView))", src)
        self.assertLess(src.index("self._navHistory = "), src.index("self._InitHistoryRoot("))
        self.assertLess(src.index("self._InitHistoryRoot("), src.index("self.toolButtonGroup = QButtonGroup()"))
        self.assertLess(src.index("self.toolEllipsisButtons = []"), src.index("self.UpdateTabBar()"))
        self.assertNotIn("idClicked.connect(self.SwitchWidgetByIndex)", src)
        # MCP 懒加载块顺序保持不变（与 test_mcp_ui 的断言一致）
        self.assertLess(src.index("self.mcpHost = None"),
                        src.index("from server.mcp.host import McpHost"))
        self.assertLess(src.index("from server.mcp.host import McpHost"),
                        src.index("McpHost(self)"))

    def test_mainview_initwidget_setting_and_help_are_andclear(self):
        src = inspect.getsource(getattr(MainView, "_MainView__initWidget"))
        self.assertIn(
            "partial(self.SwitchWidgetAndClear, self.subStackWidget.indexOf(self.settingView))", src)
        self.assertIn(
            "partial(self.SwitchWidgetAndClear, self.subStackWidget.indexOf(self.helpView))", src)
        self.assertNotIn("SwitchWidgetByIndex", src)
        self.assertEqual(src.count("partial(self.SwitchWidgetAndClear"), 18)

    def test_mainview_init_keeps_help_andclear_and_does_not_touch_new_history(self):
        src = inspect.getsource(MainView.Init)
        self.assertIn("self.SwitchWidgetAndClear(self.subStackWidget.indexOf(self.helpView))", src)
        self.assertNotIn("_navHistory", src)
        self.assertNotIn("_InitHistoryRoot", src)
        self.assertNotIn("_pendingEntry", src)

    def test_mainview_substacklist_property_readonly_from_history(self):
        prop = MainView.subStackList
        self.assertIsInstance(prop, property)
        self.assertIsNone(prop.fset)

    def test_mainview_root_absorption_truncates_and_menu_binds_action_source(self):
        src = inspect.getsource(MainView.SwitchWidgetByIndex)
        self.assertIn("self._navHistory.truncate_forward()", src)
        self.assertLess(src.index("truncate_forward()"), src.index("replace_current("))
        src2 = inspect.getsource(MainView.UpdateTabBar)
        self.assertIn("partial(self._OnHistoryMenuTriggered, entry.id, action)", src2)
        src3 = inspect.getsource(MainView._OnStackSwitchFinished)
        self.assertLess(src3.index("self._pendingEntry = None"), src3.index("if entry is None:"))
        self.assertIn("self._ApplyEntry(cur, force=True)", src3)

    def test_navigation_widget_logout_source_has_reset_hook_after_clear_account_views(self):
        src = inspect.getsource(nav_module.NavigationWidget.Logout)
        idxClear = src.index("ClearAccountViews()")
        idxReset = src.index("ResetHistoryForLogout")
        self.assertLess(idxClear, idxReset)
        self.assertIn('getattr(QtOwner(), "_owner", None)', src)
        self.assertIn("owner_ref() if owner_ref else None", src)
        self.assertIn("if callable(fn):", src)

    def _run_logout(self, resetHook):
        events = []
        owner = SimpleNamespace()
        owner.ClearAccountViews = lambda: events.append("clearAccountViews")
        owner.ResetHistoryForLogout = resetHook

        class FakeUser:
            def Logout(self):
                events.append("userLogout")

        fakeQtOwner = SimpleNamespace(
            user=FakeUser(),
            NewRequestGeneration=lambda: events.append("newGen"),
            owner=owner,
            _owner=lambda: owner,
        )
        fakeSelf = SimpleNamespace(
            nameLabel=mock.MagicMock(), titleLabel=mock.MagicMock(),
            levelLabel=mock.MagicMock(), favorite=mock.MagicMock(),
            coins=mock.MagicMock(), signButton=mock.MagicMock(),
            pushButton=mock.MagicMock(), picLabel=mock.MagicMock(),
            _SetUserInfoVisible=mock.MagicMock(), tmpSignView=None,
            picData="x", pictureData="x", _avatarBytes=b"x",
            signId=1, signMap={"a": 1}, canResign=True, isDailySign=True,
            useReSignNum=2, maxReSignNum=5, resetDailySign=1,
        )
        with mock.patch.object(nav_module, "QtOwner", return_value=fakeQtOwner), \
                mock.patch.object(nav_module, "Setting", mock.MagicMock()), \
                mock.patch.object(nav_module, "config", mock.MagicMock()):
            nav_module.NavigationWidget.Logout(fakeSelf)
        return events

    def test_navigation_widget_logout_invokes_owner_reset_hook(self):
        calls = []

        def hook():
            calls.append("resetHistory")

        events = self._run_logout(hook)
        self.assertEqual(calls, ["resetHistory"])
        self.assertEqual(events, ["userLogout", "newGen", "clearAccountViews"])

    def test_navigation_widget_logout_swallows_reset_hook_exception(self):
        def hook():
            raise RuntimeError("reset boom")

        with mock.patch.object(nav_module.Log, "Error") as logErr:
            events = self._run_logout(hook)
        self.assertIn("clearAccountViews", events)
        self.assertTrue(logErr.called)


if __name__ == "__main__":
    unittest.main(verbosity=2)
