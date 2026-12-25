# -*- coding: utf-8 -*-
"""R13 主界面访问历史（浏览器式）的纯逻辑层。

不依赖 Qt，可单独用 unittest 密集测试。MainView 持有 NavigationHistory 实例，
由它维护「访问顺序 + 当前指针」；AnimationStackWidget 只负责动画。

模型：每次打开页面 push 一条新记录（同 widgetIndex 可以有多条）；后退/前进只移动
指针，不截断不新增；在历史中间打开新页面时 push 丢弃当前位置之后的前进记录。
"""


# 导航方向（MainView 用来选择动画方向，不参与数据比较）
FORWARD = 1
BACKWARD = -1


class NavEntry:
    """一条访问历史记录。"""

    def __init__(self, id, widgetIndex, kwargs=None, title='', isRoot=False, extra=None, weight=0):
        self.id = int(id)
        self.widgetIndex = widgetIndex
        self.kwargs = dict(kwargs) if kwargs else {}
        self.title = '' if title is None else str(title)
        self.isRoot = bool(isRoot)
        self.extra = dict(extra) if extra else {}
        self.weight = int(weight or 0)

    def __repr__(self):
        return 'NavEntry(id={!r}, widgetIndex={!r}, title={!r}, isRoot={!r})'.format(
            self.id, self.widgetIndex, self.title, self.isRoot)


class NavigationHistory:
    """浏览器式访问历史。max_weight=0 表示不限制总权重；reset 不触发裁剪。"""

    def __init__(self, max_entries=50, max_weight=0):
        try:
            maxEntries = int(max_entries)
        except (TypeError, ValueError):
            maxEntries = 50
        self.max_entries = maxEntries if maxEntries > 0 else 0
        try:
            maxWeight = int(max_weight)
        except (TypeError, ValueError):
            maxWeight = 0
        self.max_weight = maxWeight if maxWeight > 0 else 0
        self._entries = []
        self._index = -1
        self._nextId = 1

    # ---- 只读视图 ----
    @property
    def entries(self):
        """全部历史项（最旧在前）。返回浅拷贝列表，外部改动不影响内部状态。"""
        return list(self._entries)

    @property
    def index(self):
        return self._index

    @property
    def current(self):
        if 0 <= self._index < len(self._entries):
            return self._entries[self._index]
        return None

    @property
    def can_back(self):
        return self._index > 0

    @property
    def can_forward(self):
        return 0 <= self._index < len(self._entries) - 1

    def __len__(self):
        return len(self._entries)

    def __iter__(self):
        return iter(self._entries)

    # ---- 修改 ----
    def reset(self, widgetIndex, kwargs=None, title='', extra=None, isRoot=True, weight=0):
        """清空历史，建立唯一 root 条目；不触发裁剪。"""
        entry = NavEntry(self._nextId, widgetIndex, kwargs, title, isRoot, extra, weight)
        self._nextId += 1
        self._entries = [entry]
        self._index = 0
        return entry

    def push(self, widgetIndex, kwargs=None, title='', extra=None, isRoot=False, weight=0):
        """截断当前位置之后的前进记录后追加新条目，并把指针指向它。"""
        self._entries = self._entries[:self._index + 1]
        entry = NavEntry(self._nextId, widgetIndex, kwargs, title, isRoot, extra, weight)
        self._nextId += 1
        self._entries.append(entry)
        self._index += 1
        self._Trim()
        return entry

    def replace_current(self, kwargs=None, title=None, extra=None, isRoot=False, weight=None):
        """原地更新当前条目（保持同一 id）；无当前条目返回 None。"""
        cur = self.current
        if cur is None:
            return None
        if kwargs is not None:
            cur.kwargs = dict(kwargs)
        if title is not None:
            cur.title = '' if title is None else str(title)
        if extra is not None:
            cur.extra = dict(extra)
        cur.isRoot = bool(isRoot)
        if weight is not None:
            cur.weight = int(weight or 0)
        self._Trim()
        return cur

    def truncate_forward(self):
        """丢弃当前位置之后的所有 Forward（保留 current 及之前，index 不变）。

        用于 root 吸收新搜索词前丢弃旧 Forward（新搜索视为新导航）。
        返回被丢弃的条目数；空历史返回 0。"""
        if self._index < 0 or not self._entries:
            return 0
        removed = len(self._entries) - self._index - 1
        if removed > 0:
            self._entries = self._entries[:self._index + 1]
        return removed

    def back(self):
        """指针后移一位；已在最旧或空历史时返回 None 且不变。"""
        if self._index <= 0:
            return None
        self._index -= 1
        return self._entries[self._index]

    def forward(self):
        """指针前移一位；已在最新或空历史时返回 None 且不变。"""
        if self._index < 0 or self._index >= len(self._entries) - 1:
            return None
        self._index += 1
        return self._entries[self._index]

    def go(self, pos):
        """跳到指定位置；越界或 pos == index 返回 None 且不变。"""
        try:
            pos = int(pos)
        except (TypeError, ValueError):
            return None
        if pos < 0 or pos >= len(self._entries) or pos == self._index:
            return None
        self._index = pos
        return self._entries[pos]

    # ---- 查询 ----
    def position_of(self, entry_id):
        for i, entry in enumerate(self._entries):
            if entry.id == entry_id:
                return i
        return -1

    def find(self, entry_id):
        pos = self.position_of(entry_id)
        if pos < 0:
            return None
        return self._entries[pos]

    # ---- 上限裁剪 ----
    def _TotalWeight(self):
        return sum(int(e.weight or 0) for e in self._entries)

    def _Trim(self):
        # 条数上限：从最旧端丢，保持 index 指向原 current
        if self.max_entries > 0:
            while len(self._entries) > self.max_entries and self._index > 0:
                self._entries.pop(0)
                self._index -= 1
        # 总权重预算：从最旧端逐个丢，current 是最旧时停止（绝不丢 current）
        if self.max_weight > 0:
            while (len(self._entries) > 1 and self._index > 0
                   and self._TotalWeight() > self.max_weight):
                self._entries.pop(0)
                self._index -= 1
