# -*- coding: utf-8 -*-
"""下载页表头列宽自适应回归测试（1.3.10 用户反馈：表头文字被截断）。

全离线（offscreen + 临时配置目录），不读写真实 data/、不碰真实配置；不联网。
覆盖：
- 默认字体：15 列表头文本所需宽度 <= 实际列宽；原设计列宽（标题 220、时间 140 等）不缩小；
- 主题 QSS（padding 14px/20px + font-weight 600）在视图构造后应用（真实启动顺序：
  MainView 构造 DownloadView 后 SettingView.SetTheme 才 setStyleSheet）时列宽自适应；
- 应用字体放大（9..20pt，模拟字号/DPI 放大）与单独放大 header 字体：列宽变大、表头字体不被缩小；
- 排序指示显示时预留箭头余量；
- 宽窗口最后列仍拉伸、窄窗口最后列不截断；
- 用户拖动调整列宽不被重置、表头点击排序仍生效；
- QT_SCALE_FACTOR=1.5 子进程（DPI 缩放）下仍全部完整显示。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import QApplication, QHeaderView, QStyle, QTableWidgetItem

APP = QApplication.instance() or QApplication([])
DEFAULT_FONT = QFont(APP.font())

from config import config
from config.setting import Setting
from tools.str import Str
from view.download.download_view import DownloadView

THEME_DIR = os.path.join(ROOT, "res", "theme")
PINK_THEME = "dark_pink.qss"   # QHeaderView::section padding: 0 14px
TEAL_THEME = "dark_teal.qss"   # QHeaderView::section padding: 0 20px（最宽）
ALL_THEMES = ("dark_pink.qss", "light_pink.qss", "dark_orange.qss",
              "light_orange.qss", "dark_teal.qss", "light_teal.qss")


def reset_setting_value(setting):
    setting._value = setting.defaultV
    setting.setV = setting.defaultV
    setting.autoValue = 0


def apply_theme(name):
    """模拟 SettingView.SetTheme：app.setStyleSheet(主题 qss)。"""
    with open(os.path.join(THEME_DIR, name), encoding="utf-8") as fp:
        APP.setStyleSheet(fp.read())
    QCoreApplication.processEvents()
    QCoreApplication.processEvents()


class DownloadHeaderWidthBase(unittest.TestCase):
    """真实 DownloadView（offscreen）+ 临时配置目录。"""

    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-header-width-")
        self._cfgPatcher = mock.patch.object(Setting, "GetConfigPath", return_value=self.tmpDir)
        self._cfgPatcher.start()
        APP.setStyleSheet("")
        APP.setFont(QFont(DEFAULT_FONT))
        QCoreApplication.processEvents()
        Setting.InitLoadSetting()
        Str.Reload()
        self._oldCanWaifu2x = getattr(config, "CanWaifu2x", True)
        config.CanWaifu2x = False
        self._views = []
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        for view in self._views:
            self._closeView(view)
        APP.setStyleSheet("")
        APP.setFont(QFont(DEFAULT_FONT))
        QCoreApplication.processEvents()
        config.CanWaifu2x = self._oldCanWaifu2x
        try:
            self._cfgPatcher.stop()
        except Exception:
            pass
        for setting in (Setting.DownloadAuto, Setting.SavePath, Setting.IsReDownload,
                        Setting.IsSkipPic, Setting.EpubAutoAfterDownload,
                        Setting.FontName, Setting.FontSize, Setting.FontStyle):
            reset_setting_value(setting)
        shutil.rmtree(self.tmpDir, ignore_errors=True)

    def _closeView(self, view):
        try:
            view.Close()
        except Exception:
            pass
        try:
            view.deleteLater()
        except Exception:
            pass
        if view in self._views:
            self._views.remove(view)
        QCoreApplication.processEvents()

    def _makeView(self, width=1130, height=560, font=None, theme=None):
        """按真实启动顺序创建：先设 app 字体 → 构造 DownloadView → 最后应用 QSS。"""
        APP.setStyleSheet("")
        APP.setFont(QFont(DEFAULT_FONT))
        QCoreApplication.processEvents()
        if font is not None:
            APP.setFont(QFont(font))
            QCoreApplication.processEvents()
        with mock.patch("view.download.download_status.DownloadDb") as dbCls:
            dbCls.return_value.LoadDownload.return_value = {}
            view = DownloadView()
        view.db = mock.MagicMock()
        self._views.append(view)
        view.resize(width, height)
        view.show()
        QCoreApplication.processEvents()
        if theme:
            apply_theme(theme)
        return view

    # -- 独立于被测实现的“所需宽度”测量（QFontMetrics + 样式边距 + 排序箭头）----
    def _requiredWidth(self, view, column):
        table = view.tableWidget
        header = table.horizontalHeader()
        style = header.style()
        fm = QFontMetrics(header.font())
        text = table.horizontalHeaderItem(column).text()
        margin = style.pixelMetric(QStyle.PixelMetric.PM_HeaderMargin, None, header)
        mark = 0
        if header.isSortIndicatorShown():
            mark = style.pixelMetric(QStyle.PixelMetric.PM_HeaderMarkSize, None, header)
        byFont = fm.horizontalAdvance(text) + 2 * margin + mark
        # sectionSizeFromContents 会把主题 QSS 的 padding / font-weight 算进去
        byStyle = header.sectionSizeFromContents(column).width()
        return max(byFont, byStyle)

    def _assertAllHeadersFit(self, view):
        table = view.tableWidget
        header = table.horizontalHeader()
        self.assertEqual(table.columnCount(), 15)
        for column in range(table.columnCount()):
            text = table.horizontalHeaderItem(column).text()
            self.assertTrue(text, "第 %d 列表头文本为空" % column)
            need = self._requiredWidth(view, column)
            actual = header.sectionSize(column)
            self.assertGreaterEqual(
                actual, need,
                "第 %d 列 %r 被截断：实际 %dpx < 所需 %dpx（header=%s/%spt, QSS padding 等）"
                % (column, text, actual, need, header.font().family(), header.font().pointSizeF()))
            self.assertGreaterEqual(table.columnWidth(column), need)


class DownloadHeaderWidthTest(DownloadHeaderWidthBase):

    def test_default_font_all_headers_fit_and_design_widths_kept(self):
        view = self._makeView()
        self._assertAllHeadersFit(view)
        widths = [view.tableWidget.columnWidth(i) for i in range(15)]
        # 默认 9pt 下原设计列宽（含 标题 220 / 时间 140）保持不变
        self.assertEqual(widths[:10], [72, 140, 220, 78, 78, 82, 86, 78, 78, 78])
        # R11 新列 10..13（转换状态 + EPUB 进度/章节/耗时）不截断；最后列 14 由 stretch+required 处理
        for column in range(10, 14):
            self.assertGreaterEqual(widths[column], self._requiredWidth(view, column))
        self.assertGreaterEqual(widths[14], self._requiredWidth(view, 14))

    def test_theme_qss_applied_after_view_init_adapts_all_headers(self):
        """真实启动顺序：DownloadView 先构造，随后 SettingView.SetTheme 才 setStyleSheet。"""
        for theme in ALL_THEMES:
            with self.subTest(theme=theme):
                view = self._makeView(theme=theme)
                self._assertAllHeadersFit(view)
                widths = [view.tableWidget.columnWidth(i) for i in range(15)]
                # 4 字表头列被主题 padding（14/20px）撑宽，而不是截断；设计宽不缩小
                self.assertGreater(widths[3], 78)
                self.assertGreaterEqual(widths[1], 140)
                self.assertGreaterEqual(widths[2], 220)
                if theme == PINK_THEME:
                    self.assertGreaterEqual(min(widths[3:10]), 80)   # 14px padding + bold
                if theme == TEAL_THEME:
                    self.assertGreaterEqual(min(widths[3:10]), 93)   # 20px padding + bold
                self._closeView(view)

    def test_theme_qss_applied_before_view_init_also_adapts(self):
        for theme in (PINK_THEME, TEAL_THEME):
            with self.subTest(theme=theme):
                apply_theme(theme)
                with mock.patch("view.download.download_status.DownloadDb") as dbCls:
                    dbCls.return_value.LoadDownload.return_value = {}
                    view = DownloadView()
                view.db = mock.MagicMock()
                self._views.append(view)
                view.resize(1130, 560)
                view.show()
                QCoreApplication.processEvents()
                self._assertAllHeadersFit(view)
                self._closeView(view)

    def test_enlarged_app_font_adapts_widths_and_keeps_font_size(self):
        """字号/DPI 放大：列宽随文字变宽，表头字体不缩小。"""
        widths = []
        for pt in (9, 12, 14, 16, 18, 20):
            with self.subTest(pointSize=pt):
                font = QFont("Microsoft YaHei")
                font.setPointSize(pt)
                view = self._makeView(font=font, theme=PINK_THEME)
                header = view.tableWidget.horizontalHeader()
                self.assertEqual(APP.font().pointSizeF(), float(pt))
                self.assertEqual(header.font().pointSizeF(), float(pt), "表头字体不得被缩小")
                self._assertAllHeadersFit(view)
                w = view.tableWidget.columnWidth(3)
                widths.append(w)
                if pt >= 12:
                    self.assertGreater(w, 78)
                self._closeView(view)
        self.assertEqual(widths, sorted(widths))
        self.assertGreater(widths[-1], widths[0] * 1.5)
        # 20pt + pink QSS 时“下载进度”所需 140px（不再固定 78/96）
        self.assertGreaterEqual(widths[-1], 140)

    def test_enlarged_header_font_only_adapts_and_keeps_font_size(self):
        """仅放大 header 字体（FontChange 事件）也触发列宽自适应，字体保持放大值。"""
        view = self._makeView(theme=PINK_THEME)
        header = view.tableWidget.horizontalHeader()
        before = header.sectionSize(3)
        hf = QFont("Microsoft YaHei")
        hf.setPointSize(16)
        header.setFont(hf)
        QCoreApplication.processEvents()
        self.assertEqual(header.font().pointSizeF(), 16.0, "表头字体不得被缩小")
        self._assertAllHeadersFit(view)
        self.assertGreater(header.sectionSize(3), before)
        self.assertGreaterEqual(header.sectionSize(3), 116)

    def test_sort_indicator_reserves_arrow_space(self):
        view = self._makeView(theme=PINK_THEME)
        header = view.tableWidget.horizontalHeader()
        before = header.sectionSize(3)
        header.setSortIndicatorShown(True)
        header.setSortIndicator(3, Qt.AscendingOrder)
        QCoreApplication.processEvents()
        self.assertTrue(header.isSortIndicatorShown())
        self._assertAllHeadersFit(view)
        need = self._requiredWidth(view, 3)
        self.assertGreater(need, before)   # 箭头余量生效（98 > 80）
        self.assertGreaterEqual(header.sectionSize(3), need)

    def test_window_resize_keeps_last_column_readable_and_wide_stretches(self):
        # R11：15 列总宽约 1544px（pink 主题），宽窗口需 >= 1900 才无横向滚动条
        view = self._makeView(width=2000, theme=PINK_THEME)
        table = view.tableWidget
        header = table.horizontalHeader()
        lastColumn = table.columnCount() - 1
        self.assertEqual(lastColumn, 14)
        requiredLast = self._requiredWidth(view, lastColumn)
        self._assertAllHeadersFit(view)
        self.assertGreater(header.sectionSize(lastColumn), requiredLast, "宽窗口最后列应拉伸")
        self.assertFalse(table.horizontalScrollBar().isVisible())
        self.assertEqual(header.length(), table.viewport().width())
        # 拉窄到“剩余宽度 < 最后一列所需宽度”的区间：最后一列不能被挤到文字宽度以下
        view.resize(1040, 560)
        QCoreApplication.processEvents()
        QCoreApplication.processEvents()
        self._assertAllHeadersFit(view)
        self.assertGreaterEqual(header.sectionSize(lastColumn), requiredLast)
        self.assertTrue(table.horizontalScrollBar().isVisible())
        # 更窄：仍全部完整（横向滚动条兜底）
        view.resize(900, 560)
        QCoreApplication.processEvents()
        QCoreApplication.processEvents()
        self._assertAllHeadersFit(view)
        # 再拉宽：恢复拉伸且不出现滚动条
        view.resize(2000, 560)
        QCoreApplication.processEvents()
        QCoreApplication.processEvents()
        self._assertAllHeadersFit(view)
        self.assertGreater(header.sectionSize(lastColumn), requiredLast)
        self.assertFalse(table.horizontalScrollBar().isVisible())

    def test_user_resize_and_header_sort_still_work(self):
        view = self._makeView(theme=PINK_THEME)
        table = view.tableWidget
        header = table.horizontalHeader()
        self.assertEqual(header.sectionResizeMode(0), QHeaderView.Interactive)
        self.assertTrue(header.stretchLastSection())
        # 用户拖动调整列宽：等宽后不被自适应回写
        table.setColumnWidth(4, 150)
        QCoreApplication.processEvents()
        self.assertEqual(table.columnWidth(4), 150)
        # 窗口变化后也不重置用户调宽
        view.resize(1200, 560)
        QCoreApplication.processEvents()
        self.assertEqual(table.columnWidth(4), 150)
        self._assertAllHeadersFit(view)
        # 表头点击排序：sectionClicked 仍连到 Sort，能真正排序并更新 order 状态
        for row, bookId in enumerate(("200", "100")):
            table.insertRow(row)
            table.setItem(row, 0, QTableWidgetItem(bookId))
        header.sectionClicked.emit(0)
        QCoreApplication.processEvents()
        self.assertEqual(table.item(0, 0).text(), "100")
        self.assertEqual(table.item(1, 0).text(), "200")
        self.assertIn(0, view.order)
        self._assertAllHeadersFit(view)


_DPI_SUBPROCESS_SCRIPT = r'''
import json, os, sys, tempfile, shutil
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
root = os.environ["JM_HEADER_ROOT"]
src = os.path.join(root, "src")
if src not in sys.path:
    sys.path.insert(0, src)
from unittest import mock
from PySide6.QtCore import QCoreApplication
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import QApplication, QStyle
app = QApplication.instance() or QApplication([])
from config import config
from config.setting import Setting
from tools.str import Str
from view.download.download_view import DownloadView
tmp = tempfile.mkdtemp(prefix="jm-header-dpi-")
patcher = mock.patch.object(Setting, "GetConfigPath", return_value=tmp)
patcher.start()
Setting.InitLoadSetting(); Str.Reload(); config.CanWaifu2x = False
font = QFont("Microsoft YaHei"); font.setPointSize(9)
app.setFont(font)
with open(os.path.join(root, "res", "theme", "dark_pink.qss"), encoding="utf-8") as fp:
    app.setStyleSheet(fp.read())
with mock.patch("view.download.download_status.DownloadDb") as dbCls:
    dbCls.return_value.LoadDownload.return_value = {}
    view = DownloadView()
view.db = mock.MagicMock()
view.resize(1130, 560); view.show(); QCoreApplication.processEvents()
header = view.tableWidget.horizontalHeader()
style = header.style(); fm = QFontMetrics(header.font())
margin = style.pixelMetric(QStyle.PixelMetric.PM_HeaderMargin, None, header)
result = {"dpr": app.devicePixelRatio(), "fontPt": header.font().pointSizeF(), "widths": [], "needs": [], "bad": []}
for i in range(view.tableWidget.columnCount()):
    text = view.tableWidget.horizontalHeaderItem(i).text()
    need = max(fm.horizontalAdvance(text) + 2 * margin, header.sectionSizeFromContents(i).width())
    actual = header.sectionSize(i)
    result["widths"].append(actual); result["needs"].append(need)
    if actual < need:
        result["bad"].append([i, actual, need])
print("HEADER_DPI_JSON=" + json.dumps(result))
view.Close(); view.deleteLater(); QCoreApplication.processEvents()
patcher.stop(); shutil.rmtree(tmp, ignore_errors=True)
'''


class DownloadHeaderDpiTest(DownloadHeaderWidthBase):
    """QT_SCALE_FACTOR=1.5（DPI 缩放 150%）子进程：独立进程环境，验证仍不截断。"""

    def test_scale_factor_150_all_headers_fit(self):
        env = os.environ.copy()
        env["QT_QPA_PLATFORM"] = "offscreen"
        env["QT_SCALE_FACTOR"] = "1.5"
        env["JM_HEADER_ROOT"] = ROOT
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", "-c", _DPI_SUBPROCESS_SCRIPT],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(proc.returncode, 0, "DPI 子进程失败：\n%s\n%s" % (proc.stdout[-2000:], proc.stderr[-2000:]))
        payload = None
        for line in proc.stdout.splitlines():
            if line.startswith("HEADER_DPI_JSON="):
                payload = json.loads(line.split("=", 1)[1])
        self.assertIsNotNone(payload, "子进程未输出结果：\n%s\n%s" % (proc.stdout[-1000:], proc.stderr[-1000:]))
        self.assertAlmostEqual(payload["dpr"], 1.5, places=2)
        self.assertEqual(payload["fontPt"], 9.0, "DPI 缩放不得靠缩小字体解决")
        self.assertEqual(payload["bad"], [], "DPI 150%% 下表头仍被截断：%r" % (payload,))
        self.assertTrue(all(w >= n for w, n in zip(payload["widths"], payload["needs"])))


if __name__ == "__main__":
    unittest.main()
