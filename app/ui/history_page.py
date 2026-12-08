# -*- coding: utf-8 -*-
"""Search history page."""
from __future__ import annotations

import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QHBoxLayout, QLabel, QMessageBox, QPushButton,
    QScrollArea, QVBoxLayout, QWidget,
)

from . import icons
from .page_common import PageHeader
from .theme import theme
from .widgets import EmptyState, clear_layout, label


class HistoryPage(QWidget):
    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self.selected_ids = set()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(30, 24, 30, 24)
        lay.setSpacing(14)
        head = QHBoxLayout()
        head.addWidget(PageHeader("查询历史", "最近查过的词，点击可以重新查询"))
        head.addStretch(1)
        self.delete_btn = QPushButton("删除选中")
        self.delete_btn.setObjectName("danger")
        self.delete_btn.setEnabled(False)
        self.delete_btn.clicked.connect(self.delete_selected)
        head.addWidget(self.delete_btn)
        clear = QPushButton("清空历史")
        clear.setObjectName("danger")
        clear.clicked.connect(self.clear)
        head.addWidget(clear)
        lay.addLayout(head)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.inner = QWidget()
        self.list_lay = QVBoxLayout(self.inner)
        self.list_lay.setContentsMargins(0, 0, 6, 0)
        self.list_lay.setSpacing(6)
        self.scroll.setWidget(self.inner)
        lay.addWidget(self.scroll, 1)
        self.refresh()

    def refresh(self):
        clear_layout(self.list_lay)
        self.selected_ids.clear()
        self._update_delete_btn()
        rows = self.app.store.history(300)
        if not rows:
            self.list_lay.addWidget(EmptyState("还没有查询记录", "查过的词会自动记在这里。", "clock"))
            self.list_lay.addStretch(1)
            return
        current_day = None
        for r in rows:
            day = time.strftime("%Y-%m-%d", time.localtime(r["ts"]))
            if day != current_day:
                current_day = day
                self.list_lay.addWidget(label(day, "section"))
                self.list_lay.addSpacing(2)
            self.list_lay.addWidget(self._row(r))
        self.list_lay.addStretch(1)

    def _row(self, r: dict) -> QWidget:
        holder = QWidget()
        outer = QHBoxLayout(holder)
        outer.setContentsMargins(2, 0, 2, 0)
        outer.setSpacing(8)
        cb = QCheckBox()
        cb.setCursor(Qt.PointingHandCursor)
        cb.setChecked(r["id"] in self.selected_ids)
        cb.stateChanged.connect(lambda state, rid=r["id"]: self._toggle_selection(rid, state))
        outer.addWidget(cb, 0, Qt.AlignVCenter)

        w = QPushButton()
        w.setObjectName("rowitem")
        w.setCursor(Qt.PointingHandCursor)
        w.setFixedHeight(44)
        lay = QHBoxLayout(w)
        lay.setContentsMargins(12, 0, 10, 0)
        lay.setSpacing(10)
        time_lb = label(time.strftime("%H:%M", time.localtime(r["ts"])), "faint")
        text_lb = label(r["text"], "body")
        lay.addWidget(time_lb)
        lay.addWidget(text_lb)
        if r.get("brief"):
            brief_lb = label(r["brief"][:60], "faint")
            lay.addWidget(brief_lb, 1)
        else:
            brief_lb = None
            lay.addStretch(1)
        chev = QLabel(w)
        chev.setPixmap(icons.svg_icon("chevron", theme["faint"], 14).pixmap(14, 14))
        lay.addWidget(chev, 0, Qt.AlignCenter)
        for child in (time_lb, text_lb, brief_lb, chev):
            if child is not None:
                child.setAttribute(Qt.WA_TransparentForMouseEvents)
        w.clicked.connect(lambda _=False, x=r["text"]: self.app.lookup_word(x))
        outer.addWidget(w, 1)
        return holder

    def _toggle_selection(self, rid: int, state: int):
        if state:
            self.selected_ids.add(int(rid))
        else:
            self.selected_ids.discard(int(rid))
        self._update_delete_btn()

    def _update_delete_btn(self):
        n = len(self.selected_ids)
        self.delete_btn.setText("删除选中（%d）" % n if n else "删除选中")
        self.delete_btn.setEnabled(n > 0)

    def delete_selected(self):
        if not self.selected_ids:
            return
        self.app.store.delete_history_ids(self.selected_ids)
        self.selected_ids.clear()
        self.refresh()

    def clear(self):
        if self.app.store.history(1):
            if QMessageBox.question(self, "清空历史", "确定清空全部查询历史吗？") != QMessageBox.Yes:
                return
        self.app.store.clear_history()
        self.refresh()
