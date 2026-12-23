# -*- coding: utf-8 -*-
"""R8a：nosr（无超分）环境下下载页超分转换入口的友好降级测试。

全离线（offscreen + 临时配置目录），不联网、不读写真实 data/，不真正启动
TaskWaifu2x / TaskDownload 任务。覆盖：
- nosr：ClickConvertStart / StartConvertAll / 右键单选+多选菜单 → 中文提示、
  不置 Waiting、不产生 AddError 状态或日志、其余菜单项不受影响；
- nosr：ClickStart / StartAll 自动转换分支、AddDownload（DownloadAuto=1 / isWaifu2x）
  不置 Waiting，下载仍照常 Waiting；SetAutoConvert 拒绝开启；Init 清理残留 1；
  StartItemConvert / TimeOutHandler 兜底，不把残留 Waiting 送进 TaskWaifu2x；
- 完整版（CanWaifu2x=True）：上述入口行为保持原样（正常置 Waiting / 入 convertList）。
扩展入口（同属 R8a，lead 授权）：批量超分工具（batch_sr_tool_view）nosr 下“开始转换”
只提示不切状态/不入队；残留 StartConvert 状态与直接调用 TimeOutHandler /
StartItemConvertToTask 也全部拦截；完整版正常入队。另含阅读器当前页超分、
waifu2x 工具（单图超分）的 nosr 友好提示单测。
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
from PySide6.QtWidgets import QApplication, QTableWidgetItem

APP = QApplication.instance() or QApplication([])

from config import config
from config.setting import Setting
from qt_owner import QtOwner
from tools.log import Log
from tools.str import Str
from view.download.download_item import DownloadItem
from view.download.download_status import DownloadStatus
from view.download.download_view import DownloadView, WAIFU2X_NOSR_MSG
from view.tool.batch_sr_tool_view import (
    BatchSrItem,
    BatchSrToolView,
    WAIFU2X_NOSR_MSG as BATCH_SR_NOSR_MSG,
)


def reset_setting_value(setting):
    setting._value = setting.defaultV
    setting.setV = setting.defaultV
    setting.autoValue = 0


class FakeMenu:
    """替换 QMenu：记录弹出的菜单与动作，不真正 exec_ 阻塞。"""

    instances = []

    def __init__(self, *args, **kwargs):
        self.actions = []
        self.execCalled = 0
        FakeMenu.instances.append(self)

    def addAction(self, action):
        self.actions.append(action)
        return action

    def addMenu(self, title):
        sub = FakeMenu()
        self.actions.append(sub)
        return sub

    def exec_(self, *args, **kwargs):
        self.execCalled += 1

    def actionTexts(self):
        return [a.text() for a in self.actions if hasattr(a, "text")]

    def findAction(self, text):
        for action in self.actions:
            if hasattr(action, "text") and action.text() == text:
                return action
        return None


class SrGuardBase(unittest.TestCase):
    """真实 DownloadView（offscreen）+ 临时配置目录；默认配置为 nosr。"""

    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-r8-sr-")
        self._cfgPatcher = mock.patch.object(Setting, "GetConfigPath", return_value=self.tmpDir)
        self._cfgPatcher.start()
        Setting.InitLoadSetting()
        Str.Reload()
        self._oldCanWaifu2x = getattr(config, "CanWaifu2x", True)
        config.CanWaifu2x = False
        FakeMenu.instances = []
        with mock.patch("view.download.download_status.DownloadDb") as dbCls:
            dbCls.return_value.LoadDownload.return_value = {}
            self.view = DownloadView()
        self.view.db = mock.MagicMock()
        self.view.downloadDict = {}
        self.view.downloadList = []
        self.view.downloadingList = []
        self.view.convertList = []
        self.view.convertingList = []
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        view = getattr(self, "view", None)
        if view is not None:
            try:
                view.Close()
            except Exception:
                pass
            try:
                view.deleteLater()
            except Exception:
                pass
        QCoreApplication.processEvents()
        config.CanWaifu2x = self._oldCanWaifu2x
        try:
            self._cfgPatcher.stop()
        except Exception:
            pass
        for setting in (Setting.DownloadAuto, Setting.SavePath, Setting.IsReDownload,
                        Setting.IsSkipPic, Setting.EpubAutoAfterDownload):
            reset_setting_value(setting)
        shutil.rmtree(self.tmpDir, ignore_errors=True)

    # -- 造数据 / 选行 / 右键菜单 ------------------------------------------
    def _make_task(self, bookId="1500742", status=None, convertStatus=None):
        task = DownloadItem()
        task.bookId = str(bookId)
        task.status = DownloadItem.Pause if status is None else status
        task.convertStatus = DownloadItem.Pause if convertStatus is None else convertStatus
        return task

    def _add_row(self, task, row=None):
        tbl = self.view.tableWidget
        if row is None:
            row = tbl.rowCount()
        task.tableRow = row
        tbl.insertRow(row)
        tbl.setItem(row, 0, QTableWidgetItem(str(task.bookId)))
        tbl.setItem(row, 2, QTableWidgetItem(task.title or ""))
        self.view.downloadDict[task.bookId] = task
        return task

    def _select_rows(self, rows):
        tbl = self.view.tableWidget
        tbl.clearSelection()
        for row in rows:
            tbl.item(row, 0).setSelected(True)

    def _menu_for(self, rows):
        self._select_rows(rows)
        tbl = self.view.tableWidget
        pos = tbl.visualItemRect(tbl.item(rows[0], 0)).center()
        with mock.patch("view.download.download_view.QMenu", FakeMenu):
            self.view.SelectMenu(pos)
        return FakeMenu.instances[-1]

    def _assertNoConvertError(self, task):
        self.assertNotEqual(task.convertStatus, task.Error)
        self.assertNotEqual(task.GetConvertStatusMsg(), Str.GetStr(Str.AddError))


class NoSrManualConvertTest(SrGuardBase):
    """nosr：手动“开始转换”入口（按钮 / 右键菜单）优雅降级。"""

    def test_click_convert_start_shows_tip_and_does_not_queue(self):
        t1 = self._add_row(self._make_task("1500742"))
        t2 = self._add_row(self._make_task("1500743", convertStatus=DownloadItem.Error))
        self._select_rows([0, 1])
        with mock.patch.object(QtOwner, "ShowMsg") as show, \
                mock.patch.object(Log, "Warn") as logwarn, \
                mock.patch.object(Log, "Error") as logerr, \
                mock.patch.object(self.view, "SetNewCovertStatus",
                                  wraps=self.view.SetNewCovertStatus) as setcv:
            self.view.ClickConvertStart()
        show.assert_called_once_with(WAIFU2X_NOSR_MSG)
        setcv.assert_not_called()
        logwarn.assert_not_called()
        logerr.assert_not_called()
        self.assertEqual(t1.convertStatus, t1.Pause)
        self.assertEqual(t1.convertMsg, "")
        self.assertEqual(t2.convertStatus, t2.Error, "旧 Error 原样保留，不新增也不改成 AddError")
        self.assertEqual(self.view.convertList, [])
        self.assertEqual(self.view.convertingList, [])
        self._assertNoConvertError(t1)
        # t2 本来就在 Error：只要求原样保留、绝不变成 AddError 文案
        self.assertNotEqual(t2.GetConvertStatusMsg(), Str.GetStr(Str.AddError))

    def test_start_convert_all_shows_tip_and_does_not_queue(self):
        t1 = self._add_row(self._make_task("1500742"))
        t2 = self._add_row(self._make_task("1500743", convertStatus=DownloadItem.Error))
        t3 = self._add_row(self._make_task("1500744", convertStatus=DownloadItem.ConvertSuccess))
        before = [t.convertStatus for t in (t1, t2, t3)]
        with mock.patch.object(QtOwner, "ShowMsg") as show, \
                mock.patch.object(Log, "Warn") as logwarn, \
                mock.patch.object(Log, "Error") as logerr, \
                mock.patch.object(self.view, "SetNewCovertStatus",
                                  wraps=self.view.SetNewCovertStatus) as setcv:
            self.view.StartConvertAll()
        show.assert_called_once_with(WAIFU2X_NOSR_MSG)
        setcv.assert_not_called()
        logwarn.assert_not_called()
        logerr.assert_not_called()
        self.assertEqual([t.convertStatus for t in (t1, t2, t3)], before)
        self.assertEqual(self.view.convertList, [])
        self.assertEqual(self.view.convertingList, [])
        self._assertNoConvertError(t1)

    def test_single_menu_hides_start_convert_but_keeps_other_actions(self):
        t = self._add_row(self._make_task("1500742"))
        menu = self._menu_for([0])
        texts = menu.actionTexts()
        self.assertEqual(menu.execCalled, 1)
        for name in (Str.OpenDir, Str.SelectEps, Str.Start, Str.ImportLocal,
                     Str.CopyIdAndTitle, Str.DeleteRecord, Str.DeleteRecordFile):
            self.assertIn(Str.GetStr(name), texts)
        self.assertIn("导出 EPUB（每章）", texts)
        self.assertNotIn(Str.GetStr(Str.StartConvert), texts)
        self.assertIsNone(menu.findAction(Str.GetStr(Str.StartConvert)))
        # 非转换入口不受影响：“开始”仍可把下载置 Waiting（默认 DownloadAuto=0，不触发转换）
        with mock.patch.object(QtOwner, "ShowMsg") as show:
            menu.findAction(Str.GetStr(Str.Start)).trigger()
        self.assertEqual(t.status, t.Waiting)
        self.assertEqual(t.convertStatus, t.Pause)
        self.assertEqual(self.view.convertList, [])
        show.assert_not_called()

    def test_single_menu_waiting_convert_still_has_pause_convert(self):
        self._add_row(self._make_task("1500742", convertStatus=DownloadItem.Waiting))
        menu = self._menu_for([0])
        texts = menu.actionTexts()
        self.assertIn(Str.GetStr(Str.PauseConvert), texts)
        self.assertNotIn(Str.GetStr(Str.StartConvert), texts)

    def test_multi_menu_hides_start_convert_and_start_still_works(self):
        t1 = self._add_row(self._make_task("1500742"))
        t2 = self._add_row(self._make_task("1500743"))
        menu = self._menu_for([0, 1])
        texts = menu.actionTexts()
        self.assertIn(Str.GetStr(Str.Start), texts)
        self.assertIn(Str.GetStr(Str.Pause), texts)
        self.assertIn(Str.GetStr(Str.PauseConvert), texts)
        self.assertIn("导出 EPUB（每章）", texts)
        self.assertNotIn(Str.GetStr(Str.StartConvert), texts)
        with mock.patch.object(QtOwner, "ShowMsg") as show:
            menu.findAction(Str.GetStr(Str.Start)).trigger()
        self.assertEqual([t1.status, t2.status], [t1.Waiting, t2.Waiting])
        self.assertEqual([t1.convertStatus, t2.convertStatus], [t1.Pause, t2.Pause])
        self.assertIn(t1, self.view.downloadList)
        self.assertIn(t2, self.view.downloadList)
        self.assertEqual(self.view.convertList, [])
        show.assert_not_called()

    def test_timeout_handler_skips_stale_waiting_convert_in_nosr(self):
        t = self._add_row(self._make_task("1500742", status=DownloadItem.Success,
                                          convertStatus=DownloadItem.Waiting))
        self.view.convertList.append(t)
        with mock.patch.object(self.view, "AddConvertTaskByPath") as addconv, \
                mock.patch.object(Log, "Warn") as logwarn, \
                mock.patch.object(Log, "Error") as logerr, \
                mock.patch.object(Log, "Info") as loginfo:
            self.view.TimeOutHandler()
        addconv.assert_not_called()
        logwarn.assert_not_called()
        logerr.assert_not_called()
        self.assertEqual(t.convertStatus, t.Pause)
        self.assertEqual(t.convertMsg, "")
        self.assertEqual(self.view.convertList, [])
        self._assertNoConvertError(t)
        self.assertTrue(any("nosr" in str(c.args[0]) for c in loginfo.call_args_list if c.args))

    def test_start_item_convert_direct_nosr_guard(self):
        t = self._add_row(self._make_task("1500742", status=DownloadItem.Success,
                                          convertStatus=DownloadItem.Waiting))
        self.view.convertList.append(t)
        with mock.patch.object(self.view, "AddConvertTaskByPath") as addconv, \
                mock.patch.object(Log, "Warn") as logwarn:
            self.view.StartItemConvert(t)
        addconv.assert_not_called()
        logwarn.assert_not_called()
        self.assertEqual(t.convertStatus, t.Pause)
        self.assertEqual(self.view.convertList, [])
        self._assertNoConvertError(t)


class NoSrAutoConvertTest(SrGuardBase):
    """nosr：自动转换分支 / AddDownload / 设置开关全部封住，不产生 Waiting 与 AddError。"""

    def test_click_start_auto_does_not_set_convert_waiting_still_starts_download(self):
        Setting.DownloadAuto.SetValue(1)
        t1 = self._add_row(self._make_task("1500742"))
        t2 = self._add_row(self._make_task("1500743"))
        self._select_rows([0, 1])
        with mock.patch.object(QtOwner, "ShowMsg") as show, \
                mock.patch.object(Log, "Warn") as logwarn, \
                mock.patch.object(Log, "Error") as logerr, \
                mock.patch.object(self.view, "SetNewCovertStatus",
                                  wraps=self.view.SetNewCovertStatus) as setcv:
            self.view.ClickStart()
        show.assert_called_once_with(WAIFU2X_NOSR_MSG)
        setcv.assert_not_called()
        logwarn.assert_not_called()
        logerr.assert_not_called()
        for t in (t1, t2):
            self.assertEqual(t.status, t.Waiting)
            self.assertEqual(t.convertStatus, t.Pause)
            self.assertIn(t, self.view.downloadList)
            self.assertNotIn(t, self.view.convertList)
            self._assertNoConvertError(t)
        self.assertEqual(self.view.convertList, [])

    def test_start_all_auto_does_not_set_convert_waiting(self):
        Setting.DownloadAuto.SetValue(1)
        t1 = self._add_row(self._make_task("1500742"))
        t2 = self._add_row(self._make_task("1500743"))
        with mock.patch.object(QtOwner, "ShowMsg") as show, \
                mock.patch.object(Log, "Warn") as logwarn, \
                mock.patch.object(self.view, "SetNewCovertStatus",
                                  wraps=self.view.SetNewCovertStatus) as setcv:
            self.view.StartAll()
        show.assert_called_once_with(WAIFU2X_NOSR_MSG)
        setcv.assert_not_called()
        logwarn.assert_not_called()
        for t in (t1, t2):
            self.assertEqual(t.status, t.Waiting)
            self.assertEqual(t.convertStatus, t.Pause)
            self.assertIn(t, self.view.downloadList)
        self.assertEqual(self.view.convertList, [])

    def test_click_start_without_auto_does_not_show_nosr_tip(self):
        t = self._add_row(self._make_task("1500742"))
        self._select_rows([0])
        with mock.patch.object(QtOwner, "ShowMsg") as show:
            self.view.ClickStart()
        show.assert_not_called()
        self.assertEqual(t.status, t.Waiting)
        self.assertEqual(t.convertStatus, t.Pause)
        self.assertEqual(self.view.convertList, [])

    def test_add_download_auto_does_not_set_convert_waiting_and_tips_once(self):
        Setting.DownloadAuto.SetValue(1)
        with mock.patch.object(QtOwner, "ShowMsg") as show, \
                mock.patch.object(Log, "Warn") as logwarn, \
                mock.patch.object(Log, "Error") as logerr:
            self.assertTrue(self.view.AddDownload("1500742", [0, 2]))
            self.assertTrue(self.view.AddDownload("1500743", [0]))
        self.assertEqual(show.call_count, 1, "批量 AddDownload 自动路径只提示一次")
        show.assert_called_once_with(WAIFU2X_NOSR_MSG)
        logwarn.assert_not_called()
        logerr.assert_not_called()
        for bookId in ("1500742", "1500743"):
            t = self.view.downloadDict[bookId]
            self.assertEqual(t.status, t.Waiting)
            self.assertEqual(t.convertStatus, t.Pause)
            self.assertNotIn(t, self.view.convertList)
            self._assertNoConvertError(t)
        self.assertEqual(self.view.convertList, [])
        self.assertEqual(self.view.db.AddDownloadDB.call_count, 2)
        self.assertEqual(self.view.tableWidget.rowCount(), 2)

    def test_add_download_iswaifu2x_does_not_set_convert_waiting(self):
        with mock.patch.object(QtOwner, "ShowMsg") as show:
            self.assertTrue(self.view.AddDownload("1500742", [0], isWaifu2x=True))
        show.assert_called_once_with(WAIFU2X_NOSR_MSG)
        t = self.view.downloadDict["1500742"]
        self.assertEqual(t.status, t.Waiting)
        self.assertEqual(t.convertStatus, t.Pause)
        self.assertEqual(self.view.convertList, [])
        self._assertNoConvertError(t)

    def test_add_download_existing_convert_success_resets_to_pause_in_nosr(self):
        self.view.AddDownload("1500742", [0])  # DownloadAuto=0：先按普通下载建任务
        t = self.view.downloadDict["1500742"]
        t.status = t.Success
        t.convertStatus = t.ConvertSuccess
        self.view.downloadList.clear()
        self.view.convertList.clear()
        Setting.DownloadAuto.SetValue(1)
        # _SetTaskConvertPause 会 TaskWaifu2x().Cancel(...)；nosr 下不让测试真建该单例
        with mock.patch.object(QtOwner, "ShowMsg") as show, \
                mock.patch("task.task_waifu2x.TaskWaifu2x") as tw:
            self.assertTrue(self.view.AddDownload("1500742", [2]))
        self.assertEqual(t.status, t.Waiting)
        self.assertEqual(t.convertStatus, t.Pause)
        self.assertEqual(self.view.convertList, [])
        self._assertNoConvertError(t)
        show.assert_called_once_with(WAIFU2X_NOSR_MSG)

    def test_set_auto_convert_refuses_to_enable_in_nosr(self):
        self.view.radioButton.setChecked(True)
        with mock.patch.object(QtOwner, "ShowMsg") as show:
            self.view.SetAutoConvert()
        self.assertEqual(Setting.DownloadAuto.value, 0)
        self.assertFalse(self.view.radioButton.isChecked())
        show.assert_called_once_with(WAIFU2X_NOSR_MSG)
        # 取消勾选（保持 0）不提示
        with mock.patch.object(QtOwner, "ShowMsg") as show2:
            self.view.SetAutoConvert()
        self.assertEqual(Setting.DownloadAuto.value, 0)
        show2.assert_not_called()

    def test_init_clears_stale_download_auto_setting_in_nosr(self):
        Setting.DownloadAuto.SetValue(1)
        self.view.radioButton.setChecked(True)
        self.view.Init()
        self.assertEqual(Setting.DownloadAuto.value, 0)
        self.assertFalse(self.view.radioButton.isChecked())


class FullVersionBehaviorTest(SrGuardBase):
    """CanWaifu2x=True：既有行为保持不变。"""

    def setUp(self):
        super().setUp()
        config.CanWaifu2x = True

    def test_click_convert_start_queues_waiting(self):
        t = self._add_row(self._make_task("1500742"))
        self._select_rows([0])
        with mock.patch.object(QtOwner, "ShowMsg") as show:
            self.view.ClickConvertStart()
        show.assert_not_called()
        self.assertEqual(t.convertStatus, t.Waiting)
        self.assertIn(t, self.view.convertList)
        self.assertEqual(t.convertMsg, "")

    def test_start_convert_all_queues_waiting(self):
        t1 = self._add_row(self._make_task("1500742"))
        t2 = self._add_row(self._make_task("1500743"))
        with mock.patch.object(QtOwner, "ShowMsg") as show:
            self.view.StartConvertAll()
        show.assert_not_called()
        self.assertEqual([t1.convertStatus, t2.convertStatus], [t1.Waiting, t2.Waiting])
        self.assertIn(t1, self.view.convertList)
        self.assertIn(t2, self.view.convertList)

    def test_single_menu_has_start_convert_and_triggers_queue(self):
        t = self._add_row(self._make_task("1500742"))
        menu = self._menu_for([0])
        action = menu.findAction(Str.GetStr(Str.StartConvert))
        self.assertIsNotNone(action)
        with mock.patch.object(QtOwner, "ShowMsg") as show:
            action.trigger()
        show.assert_not_called()
        self.assertEqual(t.convertStatus, t.Waiting)
        self.assertIn(t, self.view.convertList)

    def test_multi_menu_has_start_convert_and_triggers_queue(self):
        t1 = self._add_row(self._make_task("1500742"))
        t2 = self._add_row(self._make_task("1500743"))
        menu = self._menu_for([0, 1])
        action = menu.findAction(Str.GetStr(Str.StartConvert))
        self.assertIsNotNone(action)
        with mock.patch.object(QtOwner, "ShowMsg") as show:
            action.trigger()
        show.assert_not_called()
        self.assertEqual([t1.convertStatus, t2.convertStatus], [t1.Waiting, t2.Waiting])
        self.assertIn(t1, self.view.convertList)
        self.assertIn(t2, self.view.convertList)

    def test_click_start_auto_queues_convert_waiting(self):
        Setting.DownloadAuto.SetValue(1)
        t = self._add_row(self._make_task("1500742"))
        self._select_rows([0])
        with mock.patch.object(QtOwner, "ShowMsg") as show:
            self.view.ClickStart()
        show.assert_not_called()
        self.assertEqual(t.status, t.Waiting)
        self.assertEqual(t.convertStatus, t.Waiting)
        self.assertIn(t, self.view.downloadList)
        self.assertIn(t, self.view.convertList)

    def test_start_all_auto_queues_convert_waiting(self):
        Setting.DownloadAuto.SetValue(1)
        t1 = self._add_row(self._make_task("1500742"))
        t2 = self._add_row(self._make_task("1500743"))
        with mock.patch.object(QtOwner, "ShowMsg") as show:
            self.view.StartAll()
        show.assert_not_called()
        for t in (t1, t2):
            self.assertEqual(t.status, t.Waiting)
            self.assertEqual(t.convertStatus, t.Waiting)
            self.assertIn(t, self.view.convertList)

    def test_add_download_auto_and_iswaifu2x_queue_convert_waiting(self):
        Setting.DownloadAuto.SetValue(1)
        with mock.patch.object(QtOwner, "ShowMsg") as show:
            self.view.AddDownload("1500742", [0])
            Setting.DownloadAuto.SetValue(0)
            self.view.AddDownload("1500743", [0], isWaifu2x=True)
        show.assert_not_called()
        t1 = self.view.downloadDict["1500742"]
        t2 = self.view.downloadDict["1500743"]
        self.assertEqual([t1.convertStatus, t2.convertStatus], [t1.Waiting, t2.Waiting])
        self.assertIn(t1, self.view.convertList)
        self.assertIn(t2, self.view.convertList)

    def test_add_download_existing_convert_success_requeues_waiting(self):
        Setting.DownloadAuto.SetValue(1)
        self.view.AddDownload("1500742", [0])
        t = self.view.downloadDict["1500742"]
        t.status = t.Success
        t.convertStatus = t.ConvertSuccess
        self.view.downloadList.clear()
        self.view.convertList.clear()
        self.view.AddDownload("1500742", [1])
        self.assertEqual(t.status, t.Waiting)
        self.assertEqual(t.convertStatus, t.Waiting)
        self.assertIn(t, self.view.convertList)

    def test_start_item_convert_delegates_to_base(self):
        task = self._add_row(self._make_task("1500742"))
        with mock.patch.object(DownloadStatus, "StartItemConvert", return_value=None) as base:
            self.view.StartItemConvert(task)
        base.assert_called_once_with(self.view, task)

    def test_click_start_without_auto_keeps_convert_pause(self):
        t = self._add_row(self._make_task("1500742"))
        self._select_rows([0])
        self.view.ClickStart()
        self.assertEqual(t.status, t.Waiting)
        self.assertEqual(t.convertStatus, t.Pause)
        self.assertEqual(self.view.convertList, [])

    def test_set_auto_convert_still_enables_in_full_version(self):
        self.view.radioButton.setChecked(True)
        with mock.patch.object(QtOwner, "ShowMsg") as show:
            self.view.SetAutoConvert()
        self.assertEqual(Setting.DownloadAuto.value, 1)
        show.assert_not_called()

    def test_init_does_not_clear_download_auto_in_full_version(self):
        Setting.DownloadAuto.SetValue(1)
        self.view.radioButton.setChecked(True)
        self.view.Init()
        self.assertEqual(Setting.DownloadAuto.value, 1)
        self.assertTrue(self.view.radioButton.isChecked())


class BatchSrGuardBase(unittest.TestCase):
    """真实 BatchSrToolView（offscreen）+ 临时配置；BatchSrToolDb 打桩，不碰真实 sqlite。"""

    canConvert = False

    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix="jm-r8-bsr-")
        self._cfgPatcher = mock.patch.object(Setting, "GetConfigPath", return_value=self.tmpDir)
        self._cfgPatcher.start()
        Setting.InitLoadSetting()
        Str.Reload()
        self._oldCanWaifu2x = getattr(config, "CanWaifu2x", True)
        config.CanWaifu2x = self.canConvert
        with mock.patch("view.tool.batch_sr_tool_view.BatchSrToolDb") as dbCls:
            dbCls.return_value.LoadBatchSrItem.return_value = {}
            self.view = BatchSrToolView()
        self.view.db = mock.MagicMock()
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        try:
            self.view.Stop()
        except Exception:
            pass
        try:
            self.view.deleteLater()
        except Exception:
            pass
        QCoreApplication.processEvents()
        config.CanWaifu2x = self._oldCanWaifu2x
        try:
            self._cfgPatcher.stop()
        except Exception:
            pass
        for setting in (Setting.BatchSrState, Setting.BatchSrImportDir, Setting.BatchSrExportDir,
                        Setting.BatchSrFmt, Setting.BatchSrModelName, Setting.BatchSrScale):
            reset_setting_value(setting)
        shutil.rmtree(self.tmpDir, ignore_errors=True)

    def _make_item(self, index=1, fileName="a.png"):
        item = BatchSrItem()
        item.index = index
        item.path = ""
        item.fileName = fileName
        self.view.allItem[index] = item
        row = self.view.tableWidget.rowCount()
        self.view.indexToRow[index] = row
        self.view.tableWidget.insertRow(row)
        self.view.UpdateTableItem(item)
        return item


class BatchSrNoSrGuardTest(BatchSrGuardBase):
    """nosr：批量超分所有能走到 TaskWaifu2x 的路径都必须被拦住。"""

    canConvert = False

    def test_convert_button_shows_tip_and_does_not_change_state(self):
        item = self._make_item(1)
        self.view.curState = self.view.AlreadyImport
        self.view.UpdateEnable()
        self.assertTrue(self.view.startConvertButton.isEnabled())
        with mock.patch.object(QtOwner, "ShowMsg") as show, \
                mock.patch.object(self.view, "StartItemConvertToTask") as toTask, \
                mock.patch.object(self.view, "AddConvertTaskByPathSetModel") as addconv, \
                mock.patch.object(Log, "Warn") as logwarn:
            self.view.startConvertButton.click()
        show.assert_called_once_with(BATCH_SR_NOSR_MSG)
        self.assertEqual(self.view.curState, self.view.AlreadyImport)
        self.assertFalse(self.view.timer.isActive())
        toTask.assert_not_called()
        addconv.assert_not_called()
        logwarn.assert_not_called()
        self.assertEqual(item.status, 0)
        self.assertEqual(self.view.convertingIndex, set())

    def test_timeout_handler_blocks_when_start_convert_state_is_forced(self):
        item = self._make_item(1)
        self.view.curState = self.view.StartConvert
        self.view.timer.start()
        with mock.patch.object(QtOwner, "ShowMsg") as show, \
                mock.patch.object(self.view, "StartItemConvertToTask") as toTask, \
                mock.patch.object(self.view, "AddConvertTaskByPathSetModel") as addconv:
            self.view.TimeOutHandler()
        show.assert_called_once_with(BATCH_SR_NOSR_MSG)
        self.assertFalse(self.view.timer.isActive())
        self.assertEqual(self.view.curState, self.view.PauseConvert)
        toTask.assert_not_called()
        addconv.assert_not_called()
        self.assertEqual(item.status, 0)
        self.assertEqual(self.view.convertingIndex, set())

    def test_start_item_convert_to_task_direct_call_is_blocked(self):
        item = self._make_item(1)
        with mock.patch.object(QtOwner, "ShowMsg") as show, \
                mock.patch.object(self.view, "AddConvertTaskByPathSetModel") as addconv:
            ret = self.view.StartItemConvertToTask(item)
        self.assertFalse(ret)
        show.assert_called_once_with(BATCH_SR_NOSR_MSG)
        addconv.assert_not_called()
        self.assertEqual(item.status, 0)
        self.assertEqual(self.view.convertingIndex, set())
        self.view.db.AddBatchSrItem.assert_not_called()

    def test_init_maps_stale_start_convert_state_to_pause(self):
        Setting.BatchSrState.SetValue(BatchSrToolView.StartConvert)
        self.view.Init()
        self.assertEqual(self.view.curState, self.view.PauseConvert)
        self.assertEqual(self.view.convertingIndex, set())


class BatchSrFullVersionTest(BatchSrGuardBase):
    """完整版：批量超分仍按原行为进入转换队列。"""

    canConvert = True

    def test_convert_button_queues_first_task(self):
        item = self._make_item(1)
        self.view.curState = self.view.AlreadyImport
        self.view.UpdateEnable()
        with mock.patch.object(QtOwner, "ShowMsg") as show, \
                mock.patch.object(self.view, "AddConvertTaskByPathSetModel") as addconv, \
                mock.patch("view.tool.batch_sr_tool_view.ToolUtil.GetModelByIndex", return_value={}):
            self.view.startConvertButton.click()
            self.view.timer.stop()
        show.assert_not_called()
        self.assertEqual(self.view.curState, self.view.StartConvert)
        addconv.assert_called_once()
        self.assertEqual(item.status, item.Converting)
        self.assertEqual(self.view.convertingIndex, {1})
        self.view.db.AddBatchSrItem.assert_called()

    def test_timeout_handler_still_queues(self):
        item = self._make_item(1)
        self.view.curState = self.view.StartConvert
        with mock.patch.object(QtOwner, "ShowMsg") as show, \
                mock.patch.object(self.view, "AddConvertTaskByPathSetModel") as addconv, \
                mock.patch("view.tool.batch_sr_tool_view.ToolUtil.GetModelByIndex", return_value={}):
            self.view.TimeOutHandler()
        show.assert_not_called()
        addconv.assert_called_once()
        self.assertEqual(item.status, item.Converting)
        self.assertEqual(self.view.convertingIndex, {1})


class OtherNoSrEntryGuardTest(unittest.TestCase):
    """其它 nosr 超分入口（阅读器当前页超分 / 单图 waifu2x 工具）只提示、不触发任务。"""

    def setUp(self):
        self._oldCanWaifu2x = getattr(config, "CanWaifu2x", True)
        config.CanWaifu2x = False
        self.addCleanup(lambda: setattr(config, "CanWaifu2x", self._oldCanWaifu2x))

    def test_batch_and_reader_messages_match_download_message(self):
        from view.read.read_new_graphics import WAIFU2X_NOSR_MSG as READ_NOSR_MSG
        self.assertEqual(BATCH_SR_NOSR_MSG, WAIFU2X_NOSR_MSG)
        self.assertEqual(READ_NOSR_MSG, WAIFU2X_NOSR_MSG)

    def test_reader_open_page_waifu2x_is_blocked_in_nosr(self):
        from types import SimpleNamespace
        from view.read.read_new_graphics import ReadNewGraphics, WAIFU2X_NOSR_MSG as READ_NOSR_MSG
        item = SimpleNamespace(_waifu2x_state=0)
        fake = SimpleNamespace(_items=[item], _cur_idx=0)
        fake._load_visible = mock.MagicMock()
        fake.update_cur_waifu2x_state = mock.MagicMock()
        with mock.patch.object(QtOwner, "ShowMsg") as show:
            ReadNewGraphics.open_waifu2x_state(fake, 0)
        show.assert_called_once_with(READ_NOSR_MSG)
        self.assertEqual(item._waifu2x_state, 0, "nosr 不应把单页置为超分开启")
        fake._load_visible.assert_not_called()
        fake.update_cur_waifu2x_state.assert_called_once_with()

    def test_waifu2x_tool_start_shows_tip_in_nosr(self):
        from types import SimpleNamespace
        from view.tool.waifu2x_tool_view import Waifu2xToolView
        fake = SimpleNamespace(data=b"fake-image-bytes")
        with mock.patch.object(QtOwner, "ShowMsg") as show:
            Waifu2xToolView.StartWaifu2x(fake)
        show.assert_called_once_with(WAIFU2X_NOSR_MSG)


if __name__ == "__main__":
    unittest.main()
