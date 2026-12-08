# -*- coding: utf-8 -*-
"""Wordbook and FSRS review page."""
from __future__ import annotations

import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QLineEdit, QMessageBox, QPushButton,
    QScrollArea, QVBoxLayout, QWidget,
)

from .page_common import PageHeader
from .widgets import Card, EmptyState, IconButton, clear_layout, label


class WordbookPage(QWidget):
    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        lay = QVBoxLayout(self)
        lay.setContentsMargins(30, 24, 30, 24)
        lay.setSpacing(14)
        head = QHBoxLayout()
        head.addWidget(PageHeader("生词本", "收藏的单词都在这里，点击即可重新查询"))
        head.addStretch(1)
        self.count_lb = label("", "faint")
        head.addWidget(self.count_lb)
        self.review_btn = QPushButton("开始复习")
        self.review_btn.setObjectName("chip")
        self.review_btn.clicked.connect(self.start_review)
        head.addWidget(self.review_btn)
        self.list_btn = QPushButton("返回列表")
        self.list_btn.setObjectName("chip")
        self.list_btn.clicked.connect(self.end_review)
        self.list_btn.hide()
        head.addWidget(self.list_btn)
        exp = QPushButton("导出 CSV")
        exp.setObjectName("chip")
        exp.clicked.connect(self.export)
        head.addWidget(exp)
        lay.addLayout(head)

        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索生词…")
        self.search.setFixedHeight(38)
        self.search.textChanged.connect(self.refresh)
        lay.addWidget(self.search)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.inner = QWidget()
        self.list_lay = QVBoxLayout(self.inner)
        self.list_lay.setContentsMargins(0, 0, 6, 0)
        self.list_lay.setSpacing(8)
        self.scroll.setWidget(self.inner)
        lay.addWidget(self.scroll, 1)
        self.review_mode = False
        self.review_queue = []
        self.review_index = 0
        self.review_revealed = False
        self.refresh()

    # ------------------------------------------------------------------ review
    def start_review(self):
        self.review_queue = self.app.store.due_words(60)
        if not self.review_queue:
            self._show_review_empty()
            return
        self.review_mode = True
        self.review_index = 0
        self.review_revealed = False
        self.search.hide()
        self.review_btn.hide()
        self.list_btn.show()
        self.count_lb.setText("待复习 %d 个" % len(self.review_queue))
        self._show_review()

    def end_review(self):
        self.review_mode = False
        self.search.show()
        self.list_btn.hide()
        self.review_btn.show()
        self.refresh()

    def _show_review_empty(self):
        clear_layout(self.list_lay)
        card = Card()
        card.body().addWidget(label("今天没有到期的生词", "h2"))
        card.body().addWidget(label("新加入的单词会立即进入复习队列。", "sub"))
        self.list_lay.addWidget(card)
        self.list_lay.addStretch(1)

    def _show_review(self):
        clear_layout(self.list_lay)
        if self.review_index >= len(self.review_queue):
            card = Card()
            card.body().addWidget(label("这一轮复习完成", "h2"))
            card.body().addWidget(label("剩下的到期单词会排到下一轮。", "sub"))
            back = QPushButton("返回生词本")
            back.setObjectName("primary")
            back.clicked.connect(self.end_review)
            card.body().addWidget(back, 0, Qt.AlignLeft)
            self.list_lay.addWidget(card)
            self.list_lay.addStretch(1)
            return
        w = self.review_queue[self.review_index]
        card = Card()
        card.body().addWidget(label("%d / %d" % (self.review_index + 1, len(self.review_queue)), "faint"))
        word = label(w["word"], "word")
        f = word.font()
        f.setPixelSize(34)
        word.setFont(f)
        card.body().addWidget(word)
        if w.get("phonetic"):
            card.body().addWidget(label("/%s/" % w["phonetic"].strip("/"), "phonetic"))
        if not self.review_revealed:
            reveal = QPushButton("显示释义")
            reveal.setObjectName("primary")
            reveal.setMinimumHeight(42)
            reveal.clicked.connect(self._reveal_review)
            card.body().addWidget(reveal, 0, Qt.AlignLeft)
            card.body().addWidget(label("先自己回忆一遍，再显示释义并评分。", "faint"))
            self.list_lay.addWidget(card)
            self.list_lay.addStretch(1)
            return
        if w.get("brief"):
            card.body().addWidget(label(w["brief"], "def", wrap=True))
        preview = self.app.store.preview_word(w["word"])
        hint = QHBoxLayout()
        for text, rating, obj in (
            ("忘记", 1, "chip"), ("模糊", 2, "chip"), ("记得", 3, "primary"), ("简单", 4, "chip")
        ):
            btn = QPushButton(self._review_label(text, preview.get(rating)))
            btn.setObjectName(obj)
            btn.setMinimumHeight(42)
            btn.clicked.connect(lambda _=False, r=rating: self._grade(r))
            hint.addWidget(btn)
        card.body().addLayout(hint)
        card.body().addWidget(label("只有本轮第一次作答计入记忆；答错会按 FSRS 排到稍后复习。", "faint"))
        self.list_lay.addWidget(card)
        self.list_lay.addStretch(1)

    def _reveal_review(self):
        self.review_revealed = True
        self._show_review()

    @staticmethod
    def _review_label(text: str, seconds) -> str:
        if seconds is None:
            return text
        m = int(seconds // 60)
        if m < 1:
            span = "<1分"
        elif m < 60:
            span = "%d分" % m
        else:
            h = m // 60
            if h < 24:
                span = "%d小时" % h
            else:
                d = h // 24
                span = "%d天" % d if d < 31 else "%d个月" % max(1, d // 30)
        return "%s · %s" % (text, span)

    def _grade(self, rating: int):
        if self.review_index >= len(self.review_queue):
            return
        word = self.review_queue[self.review_index]["word"]
        self.app.store.review_word(word, rating)
        self.app.update_ball_badge()
        self.review_revealed = False
        self.review_index += 1
        self._show_review()

    def refresh(self):
        clear_layout(self.list_lay)
        words = self.app.store.words(self.search.text().strip())
        self.count_lb.setText("%d 个单词" % len(words))
        due = self.app.store.due_count()
        self.review_btn.setText("开始复习（%d）" % due if due else "开始复习")
        if not words:
            self.list_lay.addWidget(EmptyState("生词本还是空的", "查词时点一下「+ 生词本」，单词就会收在这里。", "star"))
            self.list_lay.addStretch(1)
            return
        for w in words:
            self.list_lay.addWidget(self._row(w))
        self.list_lay.addStretch(1)

    def _row(self, w: dict) -> QWidget:
        card = Card()
        card.body().setContentsMargins(18, 12, 14, 12)
        row = QHBoxLayout()
        row.setSpacing(12)
        info = QVBoxLayout()
        info.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(8)
        word = QPushButton(w["word"])
        word.setObjectName("wordlink")
        word.setCursor(Qt.PointingHandCursor)
        f = word.font()
        f.setFamily("Georgia")
        f.setPixelSize(18)
        f.setWeight(QFont.DemiBold)
        word.setFont(f)
        word.clicked.connect(lambda _=False, x=w["word"]: self.app.lookup_word(x))
        top.addWidget(word)
        if w.get("phonetic"):
            top.addWidget(label(w["phonetic"], "phonetic"))
        top.addStretch(1)
        info.addLayout(top)
        if w.get("brief"):
            info.addWidget(label(w["brief"], "sub", wrap=True))
        row.addLayout(info, 1)
        row.addWidget(label(time.strftime("%m-%d", time.localtime(w["ts"])), "faint"))
        del_btn = IconButton("trash", card, 15, "移除", box=30)
        del_btn.clicked.connect(lambda _=False, x=w["word"]: self._remove(x))
        row.addWidget(del_btn)
        card.body().addLayout(row)
        return card

    def _remove(self, word: str):
        self.app.store.remove_word(word)
        self.app.wordbook_changed.emit()
        self.refresh()

    def export(self):
        path, _ = QFileDialog.getSaveFileName(self, "导出生词本", "生词本.csv", "CSV (*.csv)")
        if not path:
            return
        n = self.app.store.export_words(path)
        QMessageBox.information(self, "导出完成", "已导出 %d 个单词到：\n%s" % (n, path))
