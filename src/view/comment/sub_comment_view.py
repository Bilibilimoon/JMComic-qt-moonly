from PySide6 import QtWidgets
from PySide6.QtGui import QPixmap

from component.widget.comment_widget import CommentWidget
from interface.ui_sub_comment import Ui_SubComment
from qt_owner import QtOwner
from task.qt_task import QtTaskBase
from tools.log import Log
from tools.status import Status


class SubCommentView(QtWidgets.QWidget, Ui_SubComment, QtTaskBase):
    def __init__(self, parent=None):
        QtWidgets.QWidget.__init__(self, parent)
        Ui_SubComment.__init__(self)
        QtTaskBase.__init__(self)
        self.setupUi(self)
        self.commentList.SendCommentBack = self.SendCommentBack

    def SwitchCurrent(self, **kwargs):
        self.update()
        bookId = kwargs.get("bookId")
        if not bookId:
            return
        commentList = kwargs.get("commentList") or []
        self.bookId = bookId
        self.commentList.ClearCommentList()
        for index, info in enumerate(commentList):
            self.commentList.listWidget.AddUserItem(info, "")

        pass

    def CaptureHistoryExtra(self):
        """R13：子评论页头部快照（纯数据 + QPixmap 值拷贝，不持有源 CommentItemWidget）。"""
        comment = self.comment
        picIcon = getattr(comment, "picIcon", None)
        pixmap = QPixmap(picIcon.pixmap()) if picIcon is not None else None
        return {
            "cid": str(getattr(self.commentList, "cid", "") or ""),
            "indexText": comment.indexLabel.text(),
            "dateText": comment.dateLabel.text(),
            "titleText": comment.titleLabel.text(),
            "nameText": comment.nameLabel.text(),
            "text": comment.commentLabel.text(),
            "levelText": comment.levelLabel.text(),
            "pixmap": pixmap,
        }

    def RestoreHistoryExtra(self, extra):
        """R13：重放历史条目后恢复子评论页头部（cid / 隐藏按钮 / 文本 / 头像）。"""
        if not isinstance(extra, dict):
            return
        self.commentList.cid = str(extra.get("cid", "") or "")
        self.commentList.skipButton.hide()
        self.comment.commentButton.hide()
        self.comment.indexLabel.setText(str(extra.get("indexText", "")))
        self.comment.dateLabel.setText(str(extra.get("dateText", "")))
        self.comment.titleLabel.setText(str(extra.get("titleText", "")))
        self.comment.nameLabel.setText(str(extra.get("nameText", "")))
        self.comment.commentLabel.setText(str(extra.get("text", "")))
        self.comment.levelLabel.setText(str(extra.get("levelText", "")))
        pixmap = extra.get("pixmap")
        if pixmap is not None:
            self.comment.picIcon.setPixmap(pixmap)

    def SetWidget(self, widget):
        self.commentList.cid = widget.id
        self.commentList.skipButton.hide()
        self.comment.commentButton.hide()
        self.comment.indexLabel.setText(widget.indexLabel.text())
        self.comment.dateLabel.setText(widget.dateLabel.text())
        self.comment.titleLabel.setText(widget.titleLabel.text())
        self.comment.nameLabel.setText(widget.nameLabel.text())
        self.comment.picIcon.setPixmap(widget.picIcon.pixmap())
        self.comment.commentLabel.setText(widget.commentLabel.text())
        self.comment.levelLabel.setText(widget.levelLabel.text())

    def SendCommentBack(self, raw):
        try:
            QtOwner().CloseLoading()
            st = raw["st"]
            if st == Status.Ok:
                self.commentList.commentLine.setText("")
                QtOwner().CheckShowMsg( raw)
            else:
                QtOwner().CheckShowMsg( raw)

        except Exception as es:
            QtOwner().CloseLoading()
            Log.Error(es)
