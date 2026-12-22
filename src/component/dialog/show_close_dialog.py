from PySide6.QtCore import QCoreApplication

from component.dialog.base_mask_dialog import BaseMaskDialog
from config.setting import Setting
from interface.ui_exit import Ui_Exit
from qt_owner import QtOwner


class ShowCloseDialog(BaseMaskDialog, Ui_Exit):
    """关闭主窗口时的选择框：最小化到系统托盘 / 退出。

    - 默认选中“最小化到系统托盘”（ShowCloseType 默认 1；为 0 时选中“退出”）。
    - 勾选“不再询问”并确定后：记住本次动作并关闭询问（CloseAskOnClose=0、
      IsNotShowCloseTip=1），下次点关闭直接执行该动作；设置页可重新开启询问。
    - 取消 / Esc / 关闭选择框：只关闭选择框，不改设置、不退出也不隐藏主窗口。
    """

    def __init__(self, parent=None):
        BaseMaskDialog.__init__(self, parent)
        Ui_Exit.__init__(self)
        self.widget.adjustSize()
        self.setupUi(self.widget)
        # retranslateUi 作用在内层 widget 上；外层无边框对话框同步窗口标题（便于任务栏/测试识别）
        self.setWindowTitle(QCoreApplication.translate("Exit", "关闭确认", None))
        self.buttonGroup.setId(self.radioButton1, 0)
        self.buttonGroup.setId(self.radioButton2, 1)
        self.button.clicked.connect(self.Click)
        self.cancelButton.clicked.connect(self.Cancel)

    def LoadSetting(self):
        """按当前设置回填：是否已关闭询问 + 动作默认选中项。"""
        self.checkBox.setChecked(not bool(Setting.CloseAskOnClose.value))
        showType = 1 if int(Setting.ShowCloseType.value) == 1 else 0
        (self.radioButton2 if showType == 1 else self.radioButton1).setChecked(True)
        return

    def Cancel(self):
        """取消：只关闭选择框（Esc / 关闭窗口同走此路径），不改设置、不动主窗口。"""
        self.close()

    def Click(self):
        """确定：保存所选动作与“不再询问”，关闭选择框后执行动作。"""
        action = 1 if self.radioButton2.isChecked() else 0  # 1=最小化到系统托盘，0=退出
        dontAsk = bool(self.checkBox.isChecked())
        Setting.ShowCloseType.SetValue(action)
        Setting.CloseAskOnClose.SetValue(0 if dontAsk else 1)
        Setting.IsNotShowCloseTip.SetValue(1 if dontAsk else 0)
        self.close()
        try:
            owner = QtOwner().owner
        except Exception:
            owner = None
        if owner is None:
            owner = self.parent()
        if owner is None:
            return
        if action == 1:
            owner.MinimizeToTray()
        else:
            QtOwner().closeType = 2
            owner.close()
