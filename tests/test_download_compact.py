# -*- coding: utf-8 -*-
"""R12 下载页紧凑模式测试（真实 DownloadView + offscreen + 临时配置）。

覆盖：
- 第一行新增 combo 第 4 项 / compactCheckBox / epubRetryButton 的文案、最小宽度与排序；
- 1020×560 默认/暗粉/暗青三主题下第一行不挤压、不重叠、搜索框可用；
- 紧凑模式恰隐藏 (1,4,5,8,9,13)、行高 34→28、Setting 持久化、1020 三主题横向滚动条 maximum==0；
- 关闭后恢复原列宽/行高/列可见性与 Setting=0；用户拖动列宽保留；
- 启动时按 Setting.DownloadCompactMode=1 直接恢复紧凑；_HEADER_BASE_WIDTHS 不变。
"""
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from PySide6.QtCore import QCoreApplication
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import QApplication, QStyle, QTableWidgetItem

APP = QApplication.instance() or QApplication([])
DEFAULT_FONT = QFont(APP.font())

from config import config
from config.setting import Setting
from tools.str import Str
from view.download.download_view import DownloadView

THEME_DIR = os.path.join(ROOT, "res", "theme")
BASE_WIDTHS = (72, 140, 220, 78, 78, 82, 86, 78, 78, 78, 78, 88, 88, 88)
HIDDEN_COLUMNS = [1, 4, 5, 8, 9, 13]
VISIBLE_COLUMNS = [0, 2, 3, 6, 7, 10, 11, 12, 14]
THEMES = (None, "dark_pink.qss", "dark_teal.qss")
TOUCHED_SETTINGS = (
    Setting.DownloadCompactMode, Setting.DownloadAuto, Setting.SavePath,
    Setting.IsReDownload, Setting.IsSkipPic, Setting.EpubAutoAfterDownload,
    Setting.FontName, Setting.FontSize, Setting.FontStyle,
)


def reset_setting_value(setting):
    setting._value = setting.defaultV
    setting.setV = setting.defaultV
    setting.autoValue = 0


def apply_theme(name):
    """模拟 SettingView.SetTheme：app.setStyleSheet(主题 qss)。"""
    if not name:
        APP.setStyleSheet("")
    else:
        with open(os.path.join(THEME_DIR, name), encoding="utf-8") as fp:
            APP.setStyleSheet(fp.read())
    QCoreApplication.processEvents()
    QCoreApplication.processEvents()


class DownloadCompactBase(unittest.TestCase):
    """真实 DownloadView（offscreen）+ 临时配置目录，不读写真实 data/。"""

    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-r12-compact-")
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
        for view in list(self._views):
            self._closeView(view)
        APP.setStyleSheet("")
        APP.setFont(QFont(DEFAULT_FONT))
        QCoreApplication.processEvents()
        config.CanWaifu2x = self._oldCanWaifu2x
        try:
            self._cfgPatcher.stop()
        except Exception:
            pass
        for setting in TOUCHED_SETTINGS:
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

    def _makeView(self, width=1020, height=560, theme=None, rows=0):
        """按真实启动顺序创建：先设 app 字体 → 构造 DownloadView → 最后应用 QSS。"""
        APP.setStyleSheet("")
        APP.setFont(QFont(DEFAULT_FONT))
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
        if rows:
            table = view.tableWidget
            table.setRowCount(rows)
            for row in range(rows):
                table.setItem(row, 0, QTableWidgetItem(str(row)))
            QCoreApplication.processEvents()
            QCoreApplication.processEvents()
        return view

    def _hiddenColumns(self, view):
        table = view.tableWidget
        return [col for col in range(table.columnCount()) if table.isColumnHidden(col)]

    def _requiredWidth(self, view, column):
        """独立于被测实现的“表头文字完整显示所需宽度”（与表头宽度测试同算法）。"""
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
        byStyle = header.sectionSizeFromContents(column).width()
        return max(byFont, byStyle)

    def _assertVisibleHeadersFit(self, view):
        table = view.tableWidget
        header = table.horizontalHeader()
        for column in range(table.columnCount()):
            if table.isColumnHidden(column):
                continue
            need = self._requiredWidth(view, column)
            self.assertGreaterEqual(
                header.sectionSize(column), need,
                "第 %d 列表头被截断：%d < 所需 %d" % (column, header.sectionSize(column), need))
            self.assertGreaterEqual(table.columnWidth(column), need)

    def _assertAllHeadersFit(self, view):
        table = view.tableWidget
        header = table.horizontalHeader()
        for column in range(table.columnCount()):
            need = self._requiredWidth(view, column)
            self.assertGreaterEqual(header.sectionSize(column), need)
            self.assertGreaterEqual(table.columnWidth(column), need)


class CompactControlsTest(DownloadCompactBase):

    def test_new_controls_text_order_min_width_and_combo_fourth_item(self):
        view = self._makeView()
        self.assertEqual(view.comboBox.count(), 4)
        self.assertEqual([view.comboBox.itemText(i) for i in range(4)],
                         ["全部", "未完成", "已完成", "只看未完成/失败"])
        self.assertGreaterEqual(view.comboBox.minimumWidth(), 128)
        self.assertEqual(view.comboBox.minimumWidth(), 136)
        self.assertGreaterEqual(view.comboBox.minimumWidth(),
                                view.comboBox.fontMetrics().horizontalAdvance("只看未完成/失败"))
        self.assertEqual(view.compactCheckBox.objectName(), "compactCheckBox")
        self.assertEqual(view.compactCheckBox.text(), "紧凑模式")
        self.assertTrue(view.compactCheckBox.toolTip())
        self.assertGreaterEqual(view.compactCheckBox.minimumWidth(), 70)
        self.assertEqual(view.epubRetryButton.objectName(), "epubRetryButton")
        self.assertEqual(view.epubRetryButton.text(), "重试失败项")
        self.assertEqual(view.epubRetryButton.minimumWidth(), 92)
        self.assertTrue(view.epubRetryButton.toolTip())
        layout = view.horizontalLayout_5
        self.assertEqual(layout.indexOf(view.compactCheckBox),
                         layout.indexOf(view.someDownButton) + 1)
        self.assertEqual(layout.indexOf(view.epubRetryButton),
                         layout.indexOf(view.compactCheckBox) + 1)
        # 新控件不改变表头/15 列与行高初始值
        self.assertEqual(view.tableWidget.columnCount(), 15)
        self.assertEqual(len(view._HEADER_BASE_WIDTHS), 14)
        self.assertEqual(view._HEADER_BASE_WIDTHS, BASE_WIDTHS)
        self.assertEqual(view._COMPACT_HIDDEN_COLUMNS, tuple(HIDDEN_COLUMNS))

    def test_1020_first_row_layout_no_overlap_search_usable_all_themes(self):
        names = ["comboBox", "lineEdit", "formatButton", "someDownButton",
                 "compactCheckBox", "epubRetryButton"]
        for theme in THEMES:
            with self.subTest(theme=theme):
                view = self._makeView(width=1020, height=560, theme=theme)
                self.assertEqual(view.width(), 1020, "1020 宽度不应被新控件撑大")
                self.assertEqual(view.tableWidget.columnCount(), 15)
                topCard = view.topCard
                rects = []
                for name in names:
                    widget = getattr(view, name)
                    self.assertTrue(widget.isVisible(), "%s 不可见" % name)
                    self.assertGreater(widget.width(), 0, "%s 被挤没" % name)
                    self.assertGreaterEqual(widget.width(), widget.minimumWidth(),
                                            "%s 宽 %d < minimumWidth %d" % (name, widget.width(), widget.minimumWidth()))
                    point = widget.mapTo(topCard, widget.rect().topLeft())
                    geo = widget.geometry()
                    rects.append((name, point.x(), point.y(), geo.width(), geo.height()))
                    self.assertGreaterEqual(point.x(), 0, "%s 超出 topCard 左边界" % name)
                    self.assertGreaterEqual(point.y(), 0, "%s 超出 topCard 上边界" % name)
                    self.assertLessEqual(point.x() + geo.width(), topCard.width(),
                                         "%s 超出 topCard 右边界" % name)
                    self.assertLessEqual(point.y() + geo.height(), topCard.height(),
                                         "%s 超出 topCard 下边界" % name)
                row = sorted(rects, key=lambda item: item[1])
                for left, right in zip(row, row[1:]):
                    self.assertLessEqual(left[1] + left[3], right[1],
                                         "%s 与 %s 重叠/压边" % (left[0], right[0]))
                # 第 4 项文本完整显示、搜索框仍宽裕可用
                combo = view.comboBox
                self.assertGreaterEqual(combo.width(), combo.sizeHint().width(),
                                        "combo 被挤窄导致第 4 项截断")
                self.assertGreaterEqual(combo.width(),
                                        combo.fontMetrics().horizontalAdvance("只看未完成/失败") + 24)
                self.assertGreaterEqual(view.lineEdit.width(), 200,
                                        "搜索框被新控件挤到不可用")
                self.assertTrue(view.compactCheckBox.isVisible())
                self.assertTrue(view.epubRetryButton.isVisible())
                self._closeView(view)
                APP.setStyleSheet("")
                QCoreApplication.processEvents()

    def test_toggle_compact_hides_exact_columns_row_height_and_persists(self):
        view = self._makeView(theme="dark_pink.qss")
        table = view.tableWidget
        baseWidths = [table.columnWidth(i) for i in range(15)]
        self.assertFalse(view._compactMode)
        self.assertFalse(view.compactCheckBox.isChecked())
        self.assertEqual(table.verticalHeader().defaultSectionSize(), 34)
        self.assertEqual(self._hiddenColumns(view), [])
        # UI 点击路径：clicked(bool) → ToggleCompactMode → Apply + Setting
        view.compactCheckBox.click()
        QCoreApplication.processEvents()
        QCoreApplication.processEvents()
        self.assertTrue(view._compactMode)
        self.assertTrue(view.compactCheckBox.isChecked())
        self.assertEqual(Setting.DownloadCompactMode.value, 1)
        self.assertEqual(self._hiddenColumns(view), HIDDEN_COLUMNS)
        self.assertEqual([col for col in range(15) if not table.isColumnHidden(col)], VISIBLE_COLUMNS)
        self.assertEqual(table.verticalHeader().defaultSectionSize(), 28)
        self.assertEqual(view._HEADER_BASE_WIDTHS, BASE_WIDTHS)
        # 真实落盘到临时 config.ini；InitLoadSetting 能读回 1
        Setting.InitLoadSetting()
        self.assertEqual(Setting.DownloadCompactMode.value, 1)
        self.assertTrue(os.path.isfile(os.path.join(self.tmpDir, "config.ini")))
        # 取消：恢复全部列/行高/原宽度，Setting=0
        view.compactCheckBox.click()
        QCoreApplication.processEvents()
        QCoreApplication.processEvents()
        self.assertFalse(view._compactMode)
        self.assertFalse(view.compactCheckBox.isChecked())
        self.assertEqual(Setting.DownloadCompactMode.value, 0)
        self.assertEqual(self._hiddenColumns(view), [])
        self.assertEqual(table.verticalHeader().defaultSectionSize(), 34)
        self.assertEqual([table.columnWidth(i) for i in range(15)], baseWidths,
                         "关闭紧凑后原列宽不应缩小")
        self.assertEqual(view._HEADER_BASE_WIDTHS, BASE_WIDTHS)
        Setting.InitLoadSetting()
        self.assertEqual(Setting.DownloadCompactMode.value, 0)

    def test_apply_does_not_persist_and_toggle_accepts_bool_or_none(self):
        view = self._makeView()
        table = view.tableWidget
        baseWidths = [table.columnWidth(i) for i in range(15)]
        # ApplyCompactMode 只改 UI，不写 Setting
        view.ApplyCompactMode(True)
        QCoreApplication.processEvents()
        self.assertTrue(view._compactMode)
        self.assertTrue(view.compactCheckBox.isChecked())
        self.assertEqual(self._hiddenColumns(view), HIDDEN_COLUMNS)
        self.assertEqual(table.verticalHeader().defaultSectionSize(), 28)
        self.assertEqual(Setting.DownloadCompactMode.value, 0)
        view.ApplyCompactMode(False)
        QCoreApplication.processEvents()
        self.assertFalse(view._compactMode)
        self.assertFalse(view.compactCheckBox.isChecked())
        self.assertEqual(self._hiddenColumns(view), [])
        self.assertEqual(table.verticalHeader().defaultSectionSize(), 34)
        self.assertEqual([table.columnWidth(i) for i in range(15)], baseWidths)
        self.assertEqual(Setting.DownloadCompactMode.value, 0)
        # 直接传 bool 的 Toggle 路径
        view.ToggleCompactMode(True)
        QCoreApplication.processEvents()
        self.assertTrue(view._compactMode)
        self.assertTrue(view.compactCheckBox.isChecked())
        self.assertEqual(Setting.DownloadCompactMode.value, 1)
        view.ToggleCompactMode(False)
        QCoreApplication.processEvents()
        self.assertFalse(view._compactMode)
        self.assertFalse(view.compactCheckBox.isChecked())
        self.assertEqual(Setting.DownloadCompactMode.value, 0)
        self.assertEqual([table.columnWidth(i) for i in range(15)], baseWidths)
        # 先 setChecked 再无参调用：读取 checkbox 当前状态
        view.compactCheckBox.setChecked(True)
        view.ToggleCompactMode()
        QCoreApplication.processEvents()
        self.assertTrue(view._compactMode)
        self.assertEqual(Setting.DownloadCompactMode.value, 1)
        self.assertEqual(self._hiddenColumns(view), HIDDEN_COLUMNS)
        view.ToggleCompactMode(False)
        QCoreApplication.processEvents()
        self.assertEqual(Setting.DownloadCompactMode.value, 0)

    def test_compact_1020_all_themes_no_horizontal_scrollbar_with_and_without_rows(self):
        for rows in (0, 40):
            for theme in THEMES:
                with self.subTest(theme=theme, rows=rows):
                    view = self._makeView(width=1020, height=560, theme=theme, rows=rows)
                    table = view.tableWidget
                    header = table.horizontalHeader()
                    baseWidths = [table.columnWidth(i) for i in range(15)]
                    baseMax = table.horizontalScrollBar().maximum()
                    self.assertGreater(baseMax, 0, "非紧凑 1020 基线应有横向滚动条")
                    headerFontPt = header.font().pointSizeF()
                    headerTexts = [table.horizontalHeaderItem(i).text() for i in range(15)]
                    view.compactCheckBox.click()
                    QCoreApplication.processEvents()
                    QCoreApplication.processEvents()
                    self.assertEqual(self._hiddenColumns(view), HIDDEN_COLUMNS)
                    self.assertEqual([col for col in range(15) if not table.isColumnHidden(col)],
                                     VISIBLE_COLUMNS)
                    self.assertEqual(table.horizontalScrollBar().maximum(), 0,
                                     "紧凑模式 1020 %s rows=%d 仍出现横向滚动条" % (theme, rows))
                    self.assertFalse(table.horizontalScrollBar().isVisible())
                    self.assertEqual(header.length(), table.viewport().width(),
                                     "紧凑模式最后一列应拉伸填满视口")
                    self.assertEqual(table.verticalHeader().defaultSectionSize(), 28)
                    self.assertEqual(header.font().pointSizeF(), headerFontPt,
                                     "紧凑模式不得缩小表头字体")
                    self.assertEqual([table.horizontalHeaderItem(i).text() for i in range(15)],
                                     headerTexts, "紧凑模式不得改表头文案")
                    self._assertVisibleHeadersFit(view)
                    self.assertEqual(table.columnWidth(2), 140,
                                     "紧凑模式标题列采用紧凑设计宽")
                    self.assertEqual(view._HEADER_BASE_WIDTHS, BASE_WIDTHS)
                    # 关闭紧凑：恢复原列宽、原滚动条与全部列
                    view.compactCheckBox.click()
                    QCoreApplication.processEvents()
                    QCoreApplication.processEvents()
                    self.assertEqual(self._hiddenColumns(view), [])
                    self.assertEqual([table.columnWidth(i) for i in range(15)], baseWidths)
                    self.assertEqual(table.horizontalScrollBar().maximum(), baseMax)
                    self.assertEqual(table.verticalHeader().defaultSectionSize(), 34)
                    self._assertAllHeadersFit(view)
                    self._closeView(view)
                    APP.setStyleSheet("")
                    QCoreApplication.processEvents()

    def test_wide_window_compact_stretches_and_restores_exact_widths(self):
        view = self._makeView(width=2000, height=560, theme="dark_pink.qss")
        table = view.tableWidget
        baseWidths = [table.columnWidth(i) for i in range(15)]
        self.assertEqual(table.horizontalScrollBar().maximum(), 0)
        self.assertGreater(table.columnWidth(14), 300, "宽窗非紧凑应拉伸最后一列")
        view.compactCheckBox.click()
        QCoreApplication.processEvents()
        QCoreApplication.processEvents()
        self.assertEqual(self._hiddenColumns(view), HIDDEN_COLUMNS)
        self.assertEqual(table.horizontalScrollBar().maximum(), 0)
        self._assertVisibleHeadersFit(view)
        view.compactCheckBox.click()
        QCoreApplication.processEvents()
        QCoreApplication.processEvents()
        self.assertEqual(self._hiddenColumns(view), [])
        self.assertEqual([table.columnWidth(i) for i in range(15)], baseWidths,
                         "宽窗关闭紧凑后应恢复原列宽（含拉伸列）")
        self.assertEqual(table.horizontalScrollBar().maximum(), 0)
        self._assertAllHeadersFit(view)

    def test_user_dragged_widths_survive_compact_toggle(self):
        view = self._makeView(theme="dark_pink.qss")
        table = view.tableWidget
        table.setColumnWidth(4, 150)
        table.setColumnWidth(11, 170)
        QCoreApplication.processEvents()
        baseline = [table.columnWidth(i) for i in range(15)]
        self.assertEqual(baseline[4], 150)
        self.assertEqual(baseline[11], 170)
        view.compactCheckBox.click()
        QCoreApplication.processEvents()
        self.assertTrue(table.isColumnHidden(4))
        self.assertEqual(table.columnWidth(11), 170, "紧凑期间应保留用户拖动宽度")
        # 紧凑期间用户把可见列 11 拖宽
        table.setColumnWidth(11, 220)
        QCoreApplication.processEvents()
        self.assertEqual(table.columnWidth(11), 220)
        view.compactCheckBox.click()
        QCoreApplication.processEvents()
        QCoreApplication.processEvents()
        self.assertEqual(self._hiddenColumns(view), [])
        self.assertEqual(table.columnWidth(4), 150, "用户拖动宽度关闭后应恢复")
        self.assertEqual(table.columnWidth(11), 220, "紧凑期间拖宽的列关闭后应保留")
        for column in range(15):
            if column == 11:
                continue
            self.assertEqual(table.columnWidth(column), baseline[column],
                             "第 %d 列宽度应恢复原值" % column)
        self.assertEqual(table.verticalHeader().defaultSectionSize(), 34)
        self.assertEqual(view._HEADER_BASE_WIDTHS, BASE_WIDTHS)

    def test_construct_restores_compact_mode_from_setting(self):
        Setting.DownloadCompactMode.SetValue(1)
        view = self._makeView(width=1020, height=560, theme="dark_teal.qss")
        table = view.tableWidget
        self.assertTrue(view._compactMode)
        self.assertTrue(view.compactCheckBox.isChecked())
        self.assertEqual(Setting.DownloadCompactMode.value, 1)
        self.assertEqual(self._hiddenColumns(view), HIDDEN_COLUMNS)
        self.assertEqual(table.verticalHeader().defaultSectionSize(), 28)
        self.assertEqual(table.horizontalScrollBar().maximum(), 0)
        self._assertVisibleHeadersFit(view)
        # 初始构造不应改写 Setting（仍为 1；没有额外写 0）
        self.assertEqual(Setting.DownloadCompactMode.value, 1)
        # 取消后正常恢复并写 0
        view.compactCheckBox.click()
        QCoreApplication.processEvents()
        QCoreApplication.processEvents()
        self.assertFalse(view._compactMode)
        self.assertFalse(view.compactCheckBox.isChecked())
        self.assertEqual(Setting.DownloadCompactMode.value, 0)
        self.assertEqual(self._hiddenColumns(view), [])
        self.assertEqual(table.verticalHeader().defaultSectionSize(), 34)
        widthsAfterUncheck = [table.columnWidth(i) for i in range(15)]
        # 再构造（Setting=0）应为普通模式
        view2 = self._makeView(width=1020, height=560, theme="dark_teal.qss")
        self.assertFalse(view2._compactMode)
        self.assertFalse(view2.compactCheckBox.isChecked())
        self.assertEqual(self._hiddenColumns(view2), [])
        self.assertEqual(view2.tableWidget.verticalHeader().defaultSectionSize(), 34)
        self.assertEqual([view2.tableWidget.columnWidth(i) for i in range(15)], widthsAfterUncheck,
                         "启动即紧凑后取消，应恢复到与普通启动一致的列宽")


if __name__ == "__main__":
    unittest.main()
