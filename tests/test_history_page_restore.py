# -*- coding: utf-8 -*-
"""R13 页面级历史恢复测试（SearchView / OpenSearch / OpenMainJmID / SubCommentView / someDownButton）。

全离线、offscreen：不启动主程序、不联网、不读写真实配置/数据库。
覆盖设计 §6、§7：
- SearchView.CaptureHistoryExtra / RestoreHistoryExtra：windowTitle + searchTab 文案，searchView2 由
  OpenSearch2Author / OpenSearch2Tag / OpenRecomment 设置的标题与标签可捕获/还原；
- SearchView.SwitchCurrent：JM 前缀文本不再在 SwitchCurrent 内重定向导航，普通关键词仍走 SendSearch，
  recoment 路径不变；
- QtOwner.OpenSearch：纯数字≤7、JM/jm 前缀、超 7 位数字/普通文本分流；
- BookInfoView.OpenMainJmID：bookInfoView → OpenBookInfo；bookInfoView2 → OpenBookInfo2；无 owner 回退 OpenBook；
- SubCommentView：头部快照为纯数据 + QPixmap 值拷贝，源 widget 销毁后仍可恢复；A→B→Back A 正确；
  commentList=None / 缺省不崩；SwitchCurrent 的 bookId guard 保持；
- DownloadView.someDownButton：点击不再把 checked(bool) 传给 OpenSomeDownload。

运行（仓库根目录）：
    $env:QT_QPA_PLATFORM='offscreen'; .\.venv\Scripts\python.exe -X utf8 -m unittest tests.test_history_page_restore -v
或：
    $env:QT_QPA_PLATFORM='offscreen'; .\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -p 'test_history_page_restore.py' -v
"""
import ast
import logging
import os
import shutil
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import QApplication

APP = QApplication.instance() or QApplication([])
logging.getLogger().addHandler(logging.NullHandler())

try:
    import images_rc  # noqa: F401  (图标资源，真实 CommentItemWidget 初始化需要)
except Exception:
    images_rc = None

try:
    from shiboken6 import isValid as _isCppValid
except Exception:  # pragma: no cover - 正常 PySide6 环境都有 shiboken6
    def _isCppValid(obj):
        return True

from config.setting import Setting
from qt_owner import QtOwner
from tools.book import CommentInfo
from tools.str import Str
from view.comment import sub_comment_view as sub_comment_view_module
from view.comment.sub_comment_view import SubCommentView
from view.info import book_info_view as book_info_view_module
from view.info.book_info_view import BookInfoView
from view.search import search_view as search_view_module
from view.search.search_view import SearchView

Str.Reload()


class QtViewCase(unittest.TestCase):
    """真实 Qt 视图（offscreen）公共基类：准备图标/应用引用，用例结束回收控件。"""

    @classmethod
    def setUpClass(cls):
        cls._prevApp = getattr(QtOwner(), "_app", None)
        cls._prevOwner = getattr(QtOwner(), "_owner", None)
        QtOwner().SetApp(APP)
        QtOwner().InitIcons()

    @classmethod
    def tearDownClass(cls):
        try:
            QtOwner()._app = cls._prevApp
            QtOwner()._owner = cls._prevOwner
        except Exception:
            pass

    def setUp(self):
        self._qtObjects = []

    def tearDown(self):
        for obj in reversed(self._qtObjects):
            try:
                obj.deleteLater()
            except Exception:
                pass
        self._qtObjects = []
        QCoreApplication.processEvents()

    def _newView(self, cls):
        view = cls()
        self._qtObjects.append(view)
        return view

    def _track(self, obj):
        self._qtObjects.append(obj)
        return obj

    def _destroyNow(self, obj):
        obj.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QCoreApplication.processEvents()


# ==========================================================================
# 1. SearchView：页面级标题/标签快照
# ==========================================================================

class SearchHistoryExtraTests(QtViewCase):

    def test_capture_and_restore_window_title_and_search_tab(self):
        view = self._newView(SearchView)
        view.setWindowTitle("TAG: 测试标签")
        view.searchTab.setText("标签正文")

        extra = view.CaptureHistoryExtra()
        self.assertEqual(extra, {"windowTitle": "TAG: 测试标签", "searchTabText": "标签正文"})
        self.assertIsInstance(extra, dict)
        # 纯数据快照：不随页面当前值联动
        view.setWindowTitle("其他标题")
        view.searchTab.setText("其他标签")
        view.RestoreHistoryExtra(dict(extra))
        self.assertEqual(view.windowTitle(), "TAG: 测试标签")
        self.assertEqual(view.searchTab.text(), "标签正文")

        # None / 缺键 / 空 dict 忽略，不破坏现有文本
        view.RestoreHistoryExtra(None)
        view.RestoreHistoryExtra({})
        view.RestoreHistoryExtra({"windowTitle": None, "searchTabText": None})
        self.assertEqual(view.windowTitle(), "TAG: 测试标签")
        self.assertEqual(view.searchTab.text(), "标签正文")

        # 非字符串值按 str 还原
        view.RestoreHistoryExtra({"windowTitle": 123, "searchTabText": 456})
        self.assertEqual(view.windowTitle(), "123")
        self.assertEqual(view.searchTab.text(), "456")

    def test_search_view2_owner_titles_captured_and_restored(self):
        view = self._newView(SearchView)
        view.isSearch2 = True
        owner = SimpleNamespace(searchView2=view, switchCalls=[])

        def switchWidget(widget, **kwargs):
            owner.switchCalls.append((widget, kwargs))

        owner.SwitchWidget = switchWidget
        fakeSelf = SimpleNamespace(owner=owner)

        # OpenSearch2Author：调用方先设 title/标签，再 SwitchWidget；Capture 拿到的就是它们
        QtOwner.OpenSearch2Author(fakeSelf, "作者甲")
        authorTitle = view.windowTitle()
        authorTab = view.searchTab.text()
        self.assertEqual(authorTab, authorTitle)
        self.assertIn("作者甲", authorTitle)
        extraAuthor = view.CaptureHistoryExtra()
        self.assertEqual(extraAuthor, {"windowTitle": authorTitle, "searchTabText": authorTab})

        # 页面被其他访问改写后，Back 恢复作者标题/标签
        view.setWindowTitle("加工后标题")
        view.searchTab.setText("加工后标签")
        view.RestoreHistoryExtra(extraAuthor)
        self.assertEqual(view.windowTitle(), authorTitle)
        self.assertEqual(view.searchTab.text(), authorTab)

        # OpenSearch2Tag：TAG 标题与标签一致
        QtOwner.OpenSearch2Tag(fakeSelf, "标签乙")
        extraTag = view.CaptureHistoryExtra()
        self.assertEqual(extraTag, {"windowTitle": "TAG: 标签乙", "searchTabText": "TAG: 标签乙"})

        # OpenRecomment：TAG 页标题/标签为“更多相关”，kwargs 为 recoment 参数
        QtOwner.OpenRecomment(fakeSelf, "100", [])
        extraRel = view.CaptureHistoryExtra()
        self.assertEqual(extraRel, {"windowTitle": "更多相关", "searchTabText": "更多相关"})
        self.assertEqual(len(owner.switchCalls), 3)
        self.assertEqual(owner.switchCalls[0][1], {"text": "作者甲"})
        self.assertEqual(owner.switchCalls[1][1], {"text": "标签乙"})
        self.assertEqual(owner.switchCalls[2][1], {"recoment": 1, "bookId": "100", "relatedList": []})

    def test_switch_current_treats_jm_text_as_plain_search_without_navigation(self):
        for text in ("JM12345", "jm12345"):
            view = self._newView(SearchView)
            calls = []
            view.SendSearch = lambda page, _calls=calls: _calls.append(("search", page))
            view.lineEdit.AddCacheWord = lambda word, _calls=calls: _calls.append(("cache", word))
            view.bookList.clear = lambda _calls=calls: _calls.append(("clear",))
            with mock.patch.object(search_view_module, "QtOwner") as ownerCls:
                view.SwitchCurrent(text=text)
            self.assertEqual(ownerCls.call_count, 0, "SwitchCurrent 内不得再经 QtOwner 重定向")
            self.assertEqual(view.text, text)
            self.assertEqual(view.lineEdit.text(), text)
            self.assertEqual(calls, [("clear",), ("cache", text), ("search", 1)])

        # 普通关键词仍按原逻辑：清列表 → 缓存词 → SendSearch(1)
        view = self._newView(SearchView)
        calls = []
        view.SendSearch = lambda page, _calls=calls: _calls.append(("search", page))
        view.lineEdit.AddCacheWord = lambda word, _calls=calls: _calls.append(("cache", word))
        view.bookList.clear = lambda _calls=calls: _calls.append(("clear",))
        with mock.patch.object(search_view_module, "QtOwner") as ownerCls:
            view.SwitchCurrent(text="普通关键词")
        self.assertEqual(ownerCls.call_count, 0)
        self.assertEqual(view.text, "普通关键词")
        self.assertEqual(view.lineEdit.text(), "普通关键词")
        self.assertEqual(calls, [("clear",), ("cache", "普通关键词"), ("search", 1)])

    def test_switch_current_recoment_path_unchanged(self):
        view = self._newView(SearchView)
        view.isSearch2 = True
        calls = []
        added = []
        view.bookList.clear = lambda: calls.append("clear")
        view.bookList.AddBookItemByBook = lambda book: added.append(book)
        view.SendSearch = lambda page: calls.append(("search", page))
        with mock.patch.object(search_view_module, "QtOwner") as ownerCls:
            view.SwitchCurrent(recoment=1, bookId="1", relatedList=["b1", "b2"])
        self.assertEqual(ownerCls.call_count, 0)
        self.assertEqual(calls, ["clear"])
        self.assertEqual(added, ["b1", "b2"])
        self.assertTrue(view.sortCombox.isHidden())
        self.assertTrue(view.label.isHidden())
        self.assertTrue(view.spinBox.isHidden())
        self.assertTrue(view.jumpPage.isHidden())


# ==========================================================================
# 2. QtOwner.OpenSearch：JM 前缀入口识别与旧分流
# ==========================================================================

class FakeSearchOwner(object):
    def __init__(self):
        self.searchView = object()
        self.switchCalls = []
        self.openBookInfoCalls = []

    def SwitchWidget(self, widget, **kwargs):
        self.switchCalls.append((widget, kwargs))

    def OpenBookInfo(self, bookId, bookName=""):
        self.openBookInfoCalls.append((bookId, bookName))


def _call_open_search(text):
    owner = FakeSearchOwner()
    fakeSelf = SimpleNamespace(owner=owner, OpenBookInfo=owner.OpenBookInfo)
    result = QtOwner.OpenSearch(fakeSelf, text)
    return owner, result


class OpenSearchEntryTests(QtViewCase):

    def test_numeric_and_plain_text_preserve_legacy_behaviour(self):
        # 纯数字 ≤7 位：直接开详情（int 转换，含前导 0）
        for text, expected in (("1", 1), ("12345", 12345), ("1234567", 1234567), ("0000123", 123)):
            owner, _ = _call_open_search(text)
            self.assertEqual(owner.openBookInfoCalls, [(expected, "")], text)
            self.assertEqual(owner.switchCalls, [], text)

        # 超 7 位数字 / 普通文本 / 非完整 JM 前缀：仍打开搜索页（kwargs 只有 text）
        for text in ("12345678", "1234567890", "hello", "关键词", "JM123x", " 12345"):
            owner, _ = _call_open_search(text)
            self.assertEqual(owner.openBookInfoCalls, [], text)
            self.assertEqual(owner.switchCalls, [(owner.searchView, {"text": text})], text)

    def test_jm_prefix_opens_book_info_directly(self):
        for text, expected in (
            ("JM12345", 12345),
            ("jm12345", 12345),
            ("Jm12345", 12345),
            ("jM12345", 12345),
            ("JM12345678", 12345678),  # JM 后数字不受 7 位限制
            ("jm0067", 67),
            ("JM1", 1),
        ):
            owner, result = _call_open_search(text)
            self.assertEqual(owner.openBookInfoCalls, [(expected, "")], text)
            self.assertEqual(owner.switchCalls, [], text)
            self.assertIsNone(result)

    def test_jm_like_nonmatching_text_still_opens_search(self):
        for text in ("JM", "jm", "JMabc", "JM12abc", "xJM123", "jm 123", "JM-123"):
            owner, _ = _call_open_search(text)
            self.assertEqual(owner.openBookInfoCalls, [], text)
            self.assertEqual(owner.switchCalls, [(owner.searchView, {"text": text})], text)


# ==========================================================================
# 3. BookInfoView.OpenMainJmID：走 Open* 入口，按所在 widget 分流
# ==========================================================================

class FakeButton(object):
    def __init__(self, text):
        self._text = text

    def text(self):
        return self._text


class FakeMainOwnerQtOwner(object):
    """模拟 QtOwner 单例：_owner 为 weakref 调用；记录 OpenBookInfo/OpenBookInfo2。"""

    def __init__(self, owner, withOwnerAttr=True):
        if withOwnerAttr:
            self._owner = (lambda: owner) if owner is not None else None
        self.openBookInfoCalls = []
        self.openBookInfo2Calls = []

    def OpenBookInfo(self, bookId, bookName=""):
        self.openBookInfoCalls.append((bookId, bookName))

    def OpenBookInfo2(self, bookId):
        self.openBookInfo2Calls.append(bookId)


def _make_book_info_probe(text):
    view = SimpleNamespace(mainButton=FakeButton(text), opened=[])
    view.OpenBook = lambda bookId: view.opened.append(bookId)
    return view


def _call_open_main_jm_id(view, fakeQtOwner):
    with mock.patch.object(book_info_view_module, "QtOwner", return_value=fakeQtOwner):
        BookInfoView.OpenMainJmID(view)


class OpenMainJmIDTests(QtViewCase):

    def test_book_info_view_routes_to_open_book_info(self):
        for text, expected in (("JM12345", "12345"), ("jm678", "678"), ("JM123456789", "123456789")):
            view = _make_book_info_probe(text)
            owner = SimpleNamespace(bookInfoView2=object())  # 当前不是 bookInfoView2
            fakeQtOwner = FakeMainOwnerQtOwner(owner)
            _call_open_main_jm_id(view, fakeQtOwner)
            self.assertEqual(fakeQtOwner.openBookInfoCalls, [(expected, "")], text)
            self.assertEqual(fakeQtOwner.openBookInfo2Calls, [], text)
            self.assertEqual(view.opened, [], text)

        # 旧 owner 没有 bookInfoView2 属性：按“不是 bookInfoView2”处理，走 OpenBookInfo
        view = _make_book_info_probe("JM321")
        fakeQtOwner = FakeMainOwnerQtOwner(SimpleNamespace())
        _call_open_main_jm_id(view, fakeQtOwner)
        self.assertEqual(fakeQtOwner.openBookInfoCalls, [("321", "")])
        self.assertEqual(fakeQtOwner.openBookInfo2Calls, [])
        self.assertEqual(view.opened, [])

    def test_book_info_view2_routes_to_open_book_info2(self):
        for text, expected in (("JM12345", "12345"), ("jm999", "999")):
            view = _make_book_info_probe(text)
            owner = SimpleNamespace(bookInfoView2=view)
            fakeQtOwner = FakeMainOwnerQtOwner(owner)
            _call_open_main_jm_id(view, fakeQtOwner)
            self.assertEqual(fakeQtOwner.openBookInfo2Calls, [expected], text)
            self.assertEqual(fakeQtOwner.openBookInfoCalls, [], text)
            self.assertEqual(view.opened, [], text)

    def test_without_owner_falls_back_to_open_book(self):
        # _owner 为 None（纯单测环境）
        view = _make_book_info_probe("JM12345")
        fakeQtOwner = FakeMainOwnerQtOwner(None)
        _call_open_main_jm_id(view, fakeQtOwner)
        self.assertEqual(view.opened, ["12345"])
        self.assertEqual(fakeQtOwner.openBookInfoCalls, [])
        self.assertEqual(fakeQtOwner.openBookInfo2Calls, [])

        # weakref 已失效（_owner() → None）同样回退
        view2 = _make_book_info_probe("jm246")
        fakeQtOwner2 = FakeMainOwnerQtOwner(SimpleNamespace(bookInfoView2=view2))
        fakeQtOwner2._owner = lambda: None
        _call_open_main_jm_id(view2, fakeQtOwner2)
        self.assertEqual(view2.opened, ["246"])
        self.assertEqual(fakeQtOwner2.openBookInfoCalls, [])
        self.assertEqual(fakeQtOwner2.openBookInfo2Calls, [])

    def test_non_jm_text_does_not_navigate(self):
        for text in ("普通标题", "JM", "jm", "jmx123", "xJM123", "JM 123", "12345", ""):
            view = _make_book_info_probe(text)
            owner = SimpleNamespace(bookInfoView2=view)
            fakeQtOwner = FakeMainOwnerQtOwner(owner)
            _call_open_main_jm_id(view, fakeQtOwner)
            self.assertEqual(fakeQtOwner.openBookInfoCalls, [], text)
            self.assertEqual(fakeQtOwner.openBookInfo2Calls, [], text)
            self.assertEqual(view.opened, [], text)


# ==========================================================================
# 4. SubCommentView：头部纯数据快照 / 恢复 / commentList 容错
# ==========================================================================

def _make_comment_info(cid, content, name="用户", level=3, title="作品", date="2026-12-25"):
    info = CommentInfo()
    info.id = cid
    info.content = content
    info.name = name
    info.level = level
    info.title = title
    info.date = date
    info.like = 1
    info.linkBookId = ""
    info.linkBookName = ""
    info.subComments = []
    return info


class SubCommentHistoryExtraTests(QtViewCase):

    def _make_source(self, tag, cid, color):
        from component.widget.comment_item_widget import CommentItemWidget
        widget = CommentItemWidget(None)
        widget.id = cid
        widget.indexLabel.setText("#" + tag)
        widget.dateLabel.setText("2026-01-" + tag)
        widget.titleLabel.setText("标题" + tag)
        widget.nameLabel.setText("用户" + tag)
        widget.commentLabel.setText("正文" + tag)
        widget.levelLabel.setText("Lv" + tag)
        pixmap = QPixmap(24, 18)
        pixmap.fill(QColor(*color))
        widget.picIcon.setPixmap(pixmap)
        self._track(widget)
        return widget

    def _rendered_comments(self, view):
        listWidget = view.commentList.listWidget
        return [
            listWidget.itemWidget(listWidget.item(i)).commentLabel.text()
            for i in range(listWidget.count())
        ]

    def _assertHeader(self, view, tag, cid):
        self.assertEqual(view.commentList.cid, cid)
        self.assertEqual(view.comment.indexLabel.text(), "#" + tag)
        self.assertEqual(view.comment.dateLabel.text(), "2026-01-" + tag)
        self.assertEqual(view.comment.titleLabel.text(), "标题" + tag)
        self.assertEqual(view.comment.nameLabel.text(), "用户" + tag)
        self.assertEqual(view.comment.commentLabel.text(), "正文" + tag)
        self.assertEqual(view.comment.levelLabel.text(), "Lv" + tag)

    def test_capture_restore_header_and_pixmap_value_snapshot_survives_source_destroy(self):
        view = self._newView(SubCommentView)
        src = self._make_source("A", "cid-A", (200, 30, 40))
        view.SetWidget(src)

        # SetWidget 既有语义保持
        self._assertHeader(view, "A", "cid-A")
        self.assertTrue(view.commentList.skipButton.isHidden())
        self.assertTrue(view.comment.commentButton.isHidden())
        self.assertEqual(view.comment.picIcon.pixmap().toImage().pixelColor(0, 0).name(), "#c81e28")

        extra = view.CaptureHistoryExtra()
        self.assertEqual(
            set(extra.keys()),
            {"cid", "indexText", "dateText", "titleText", "nameText", "text", "levelText", "pixmap"},
        )
        self.assertEqual(extra["cid"], "cid-A")
        self.assertEqual(extra["indexText"], "#A")
        self.assertEqual(extra["dateText"], "2026-01-A")
        self.assertEqual(extra["titleText"], "标题A")
        self.assertEqual(extra["nameText"], "用户A")
        self.assertEqual(extra["text"], "正文A")
        self.assertEqual(extra["levelText"], "LvA")
        self.assertIsInstance(extra["pixmap"], QPixmap)
        self.assertEqual(extra["pixmap"].toImage().pixelColor(0, 0).name(), "#c81e28")
        # 纯数据：文本全是 str，不持有 QWidget/源对象
        for key in ("cid", "indexText", "dateText", "titleText", "nameText", "text", "levelText"):
            self.assertIsInstance(extra[key], str, key)

        # 值拷贝：改源 pixmap / 销毁源 widget 不影响已捕获快照
        src.picIcon.setPixmap(QPixmap(8, 8))
        self.assertEqual(extra["pixmap"].toImage().pixelColor(0, 0).name(), "#c81e28")
        self._destroyNow(src)
        self.assertFalse(_isCppValid(src))
        self.assertEqual(extra["pixmap"].toImage().pixelColor(0, 0).name(), "#c81e28")

        # 页面被线程 B 覆盖：显示 B 的头部，按钮重新显示（模拟离开后状态被改）
        srcB = self._make_source("B", "cid-B", (20, 200, 40))
        view.SetWidget(srcB)
        self._assertHeader(view, "B", "cid-B")
        self.assertEqual(view.comment.picIcon.pixmap().toImage().pixelColor(0, 0).name(), "#14c828")
        view.commentList.skipButton.show()
        view.comment.commentButton.show()
        self.assertFalse(view.commentList.skipButton.isHidden())
        self.assertFalse(view.comment.commentButton.isHidden())

        # 源 A 已销毁，恢复快照不得触碰源 widget（否则会 RuntimeError: Internal C++ object already deleted）
        view.RestoreHistoryExtra(dict(extra))
        self._assertHeader(view, "A", "cid-A")
        self.assertEqual(view.comment.picIcon.pixmap().toImage().pixelColor(0, 0).name(), "#c81e28")
        self.assertTrue(view.commentList.skipButton.isHidden())
        self.assertTrue(view.comment.commentButton.isHidden())

        # 同一快照可重复恢复（Back/Forward 多次重放）
        view.RestoreHistoryExtra(dict(extra))
        self._assertHeader(view, "A", "cid-A")
        self.assertEqual(view.comment.picIcon.pixmap().toImage().pixelColor(0, 0).name(), "#c81e28")

    def test_back_to_thread_a_after_switching_to_thread_b(self):
        view = self._newView(SubCommentView)
        srcA = self._make_source("A", "cid-A", (200, 30, 40))
        srcB = self._make_source("B", "cid-B", (20, 200, 40))
        commentsA = [
            _make_comment_info("a1", "线程A第一条"),
            _make_comment_info("a2", "线程A第二条"),
        ]
        commentsB = [_make_comment_info("b1", "线程B唯一一条")]

        # 打开 A：调用方先 SetWidget 再 SwitchCurrent；MainView 随后 Capture
        view.SetWidget(srcA)
        view.SwitchCurrent(bookId="book-A", commentList=list(commentsA))
        extraA = view.CaptureHistoryExtra()
        self.assertEqual(self._rendered_comments(view), ["线程A第一条", "线程A第二条"])

        # 切到线程 B：重新 SetWidget（覆盖头部）+ SwitchCurrent 渲染 B 列表
        view.SetWidget(srcB)
        view.SwitchCurrent(bookId="book-B", commentList=list(commentsB))
        extraB = view.CaptureHistoryExtra()
        self.assertEqual(self._rendered_comments(view), ["线程B唯一一条"])
        self._assertHeader(view, "B", "cid-B")
        self.assertEqual(view.comment.picIcon.pixmap().toImage().pixelColor(0, 0).name(), "#14c828")

        # 源控件都销毁，模拟列表重载/历史条目过期
        self._destroyNow(srcA)
        self._destroyNow(srcB)
        self.assertFalse(_isCppValid(srcA))
        self.assertFalse(_isCppValid(srcB))

        # Back 到 A：MainView 顺序 = SwitchCurrent(**entry.kwargs) → RestoreHistoryExtra(dict(extra))
        view.SwitchCurrent(bookId="book-A", commentList=list(commentsA))
        view.RestoreHistoryExtra(dict(extraA))
        self.assertEqual(view.bookId, "book-A")
        self._assertHeader(view, "A", "cid-A")
        self.assertEqual(view.comment.picIcon.pixmap().toImage().pixelColor(0, 0).name(), "#c81e28")
        self.assertEqual(self._rendered_comments(view), ["线程A第一条", "线程A第二条"])
        self.assertTrue(view.commentList.skipButton.isHidden())
        self.assertTrue(view.comment.commentButton.isHidden())

        # Forward 到 B：再次恢复 B 头部与列表
        view.SwitchCurrent(bookId="book-B", commentList=list(commentsB))
        view.RestoreHistoryExtra(dict(extraB))
        self.assertEqual(view.bookId, "book-B")
        self._assertHeader(view, "B", "cid-B")
        self.assertEqual(view.comment.picIcon.pixmap().toImage().pixelColor(0, 0).name(), "#14c828")
        self.assertEqual(self._rendered_comments(view), ["线程B唯一一条"])

    def test_restore_extra_tolerates_non_dict_and_missing_pixmap(self):
        view = self._newView(SubCommentView)
        src = self._make_source("A", "cid-A", (200, 30, 40))
        view.SetWidget(src)
        view.commentList.skipButton.show()
        view.comment.commentButton.show()

        # 非 dict 一律忽略，不清空/不抛错
        for bad in (None, [], "bad", 123):
            view.RestoreHistoryExtra(bad)
            self._assertHeader(view, "A", "cid-A")
            self.assertEqual(view.comment.picIcon.pixmap().toImage().pixelColor(0, 0).name(), "#c81e28")
            self.assertFalse(view.commentList.skipButton.isHidden())
            self.assertFalse(view.comment.commentButton.isHidden())

        # 缺 pixmap 键：文本/cid 恢复、按钮隐藏，但保留当前 pixmap
        view.RestoreHistoryExtra({"cid": "cid-X", "indexText": "#X"})
        self.assertEqual(view.commentList.cid, "cid-X")
        self.assertEqual(view.comment.indexLabel.text(), "#X")
        self.assertEqual(view.comment.dateLabel.text(), "")
        self.assertEqual(view.comment.picIcon.pixmap().toImage().pixelColor(0, 0).name(), "#c81e28")
        self.assertTrue(view.commentList.skipButton.isHidden())
        self.assertTrue(view.comment.commentButton.isHidden())

        # pixmap=None 也不改当前 pixmap
        view.RestoreHistoryExtra({"cid": "cid-Y", "pixmap": None})
        self.assertEqual(view.commentList.cid, "cid-Y")
        self.assertEqual(view.comment.picIcon.pixmap().toImage().pixelColor(0, 0).name(), "#c81e28")

    def test_switch_current_tolerates_none_or_missing_comment_list(self):
        view = self._newView(SubCommentView)
        comments = [_make_comment_info("a1", "唯一评论")]
        view.SwitchCurrent(bookId="book-A", commentList=list(comments))
        self.assertEqual(self._rendered_comments(view), ["唯一评论"])

        # commentList=None：容错为空列表，清空旧评论，不抛 TypeError
        view.SwitchCurrent(bookId="book-A", commentList=None)
        self.assertEqual(view.commentList.listWidget.count(), 0)
        self.assertEqual(view.bookId, "book-A")

        # 缺 commentList 键：同样容错
        view.SwitchCurrent(bookId="book-A", commentList=list(comments))
        self.assertEqual(view.commentList.listWidget.count(), 1)
        view.SwitchCurrent(bookId="book-A")
        self.assertEqual(view.commentList.listWidget.count(), 0)

        # 空列表：正常清空
        view.SwitchCurrent(bookId="book-A", commentList=list(comments))
        view.SwitchCurrent(bookId="book-A", commentList=[])
        self.assertEqual(view.commentList.listWidget.count(), 0)

        # 既有 bookId guard：无 bookId 直接 return，不动现有列表（即使 commentList=None）
        view.SwitchCurrent(bookId="book-A", commentList=list(comments))
        view.SwitchCurrent(commentList=None)
        view.SwitchCurrent(bookId="", commentList=None)
        self.assertEqual(self._rendered_comments(view), ["唯一评论"])
        self.assertEqual(view.bookId, "book-A")


# ==========================================================================
# 5. DownloadView.someDownButton：clicked(bool) 不得被当成 bookList 传入
# ==========================================================================

class DownloadSomeDownConnectionTests(unittest.TestCase):

    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-r13-history-")
        self._cfgPatcher = mock.patch.object(Setting, "GetConfigPath", return_value=self.tmpDir)
        self._cfgPatcher.start()
        self._views = []

    def tearDown(self):
        for view in reversed(self._views):
            try:
                view.deleteLater()
            except Exception:
                pass
        self._views = []
        QCoreApplication.processEvents()
        try:
            self._cfgPatcher.stop()
        except Exception:
            pass
        shutil.rmtree(self.tmpDir, ignore_errors=True)

    def test_click_invokes_open_some_download_without_args(self):
        from view.download.download_view import DownloadView
        with mock.patch("view.download.download_status.DownloadDb") as dbCls:
            dbCls.return_value.LoadDownload.return_value = {}
            with mock.patch.object(QtOwner, "OpenSomeDownload") as openSome:
                view = DownloadView()
                self._views.append(view)
                QCoreApplication.processEvents()
                self.assertTrue(view.someDownButton.isEnabled())
                view.someDownButton.click()
                QCoreApplication.processEvents()
                # 旧实现 clicked(bool) 会把 False 传给 OpenSomeDownload → bookList=False；
                # 新实现 lambda 忽略 checked，调用无参 OpenSomeDownload()（bookList=None）。
                self.assertEqual(openSome.call_count, 1)
                self.assertEqual(openSome.call_args, mock.call())
                self.assertEqual(openSome.call_args.args, ())
                self.assertEqual(openSome.call_args.kwargs, {})

    def test_source_connection_line_uses_lambda_ignoring_checked(self):
        sourcePath = os.path.join(SRC, "view", "download", "download_view.py")
        with open(sourcePath, encoding="utf-8") as fp:
            source = fp.read()
        tree = ast.parse(source)
        connects = []
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                continue
            if node.func.attr != "connect":
                continue
            target = node.func.value
            if not (isinstance(target, ast.Attribute) and target.attr == "clicked"):
                continue
            receiver = target.value
            if isinstance(receiver, ast.Attribute) and receiver.attr == "someDownButton":
                connects.append(node)
        self.assertEqual(len(connects), 1, "someDownButton.clicked.connect 应只连接一次")
        slot = connects[0].args[0]
        self.assertIsInstance(slot, ast.Lambda, "someDownButton 应连接 lambda（忽略 checked）")
        args = slot.args
        self.assertEqual(len(args.args), 1)
        self.assertEqual(args.args[0].arg, "checked")
        self.assertTrue(any(isinstance(d, ast.Constant) and d.value is False for d in args.defaults))
        body = slot.body
        self.assertIsInstance(body, ast.Call)
        self.assertIsInstance(body.func, ast.Attribute)
        self.assertEqual(body.func.attr, "OpenSomeDownload")
        self.assertEqual(body.args, [], "OpenSomeDownload() 必须无参调用")
        self.assertEqual(body.keywords, [])
        self.assertIsInstance(body.func.value, ast.Call)
        self.assertEqual(getattr(body.func.value.func, "id", None), "QtOwner")


if __name__ == "__main__":
    unittest.main(verbosity=2)
