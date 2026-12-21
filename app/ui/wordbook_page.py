# -*- coding: utf-8 -*-
"""Wordbook and FSRS review page."""
from __future__ import annotations

import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QInputDialog, QLineEdit, QMessageBox,
    QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from ..store import Store
from .page_common import PageHeader
from .theme import theme
from .widgets import Card, Chip, EmptyState, IconButton, clear_layout, label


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

        self.filter_bar = QWidget()
        fb = QHBoxLayout(self.filter_bar)
        fb.setContentsMargins(0, 0, 0, 0)
        fb.setSpacing(8)
        self._status_filter = "all"
        self._filter_btns: dict[str, QPushButton] = {}
        for code, title in (
            ("all", "全部"),
            ("due", "待复习"),
            ("learning", "学习中"),
            ("mastered", "已掌握"),
        ):
            btn = QPushButton(title)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFixedHeight(28)
            btn.clicked.connect(lambda _=False, c=code: self._set_filter(c))
            fb.addWidget(btn)
            self._filter_btns[code] = btn
        fb.addStretch(1)
        lay.addWidget(self.filter_bar)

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

        self._bind_shortcuts()
        self.refresh()

    def _bind_shortcuts(self):
        self._review_shortcuts: list[QShortcut] = []
        for seq, fn in (
            ("Space", self._sc_reveal),
            ("Return", self._sc_reveal),
            ("1", lambda: self._sc_grade(1)),
            ("2", lambda: self._sc_grade(2)),
            ("3", lambda: self._sc_grade(3)),
            ("4", lambda: self._sc_grade(4)),
            ("R", self._sc_speak),
        ):
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.WindowShortcut)
            sc.setEnabled(False)
            sc.activated.connect(fn)
            self._review_shortcuts.append(sc)

    def _sync_shortcuts(self):
        enabled = bool(self.review_mode and self.isVisible())
        for sc in getattr(self, "_review_shortcuts", []):
            sc.setEnabled(enabled)

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_shortcuts()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._sync_shortcuts()

    def _sc_reveal(self):
        if self.review_mode and self.isVisible() and not self.review_revealed and self.review_index < len(self.review_queue):
            self._reveal_review()

    def _sc_grade(self, rating: int):
        if self.review_mode and self.isVisible() and self.review_revealed and self.review_index < len(self.review_queue):
            self._grade(rating)

    def _sc_speak(self):
        if self.review_mode and self.isVisible() and self.review_index < len(self.review_queue):
            self._speak_word(self.review_queue[self.review_index]["word"])

    def _speak_word(self, word: str):
        speak = getattr(self.app, "speak", None)
        if callable(speak):
            accent = getattr(self.app, "settings", {}).get("tts_accent", "us")
            speak(word, accent)

    def _set_filter(self, code: str):
        self._status_filter = code
        self.refresh()

    def _style_filter_buttons(self, counts: dict[str, int]):
        titles = {"all": "全部", "due": "待复习", "learning": "学习中", "mastered": "已掌握"}
        for code, btn in self._filter_btns.items():
            active = self._status_filter == code
            btn.setText("%s (%d)" % (titles[code], counts.get(code, 0)))
            btn.setStyleSheet(
                f"QPushButton{{border:1px solid {theme['border']};border-radius:14px;padding:3px 12px;"
                f"background:{theme['accent'] if active else theme['surface2']};"
                f"color:{theme['accentText'] if active else theme['sub']};font-size:12px;}}"
                f"QPushButton:hover{{border-color:{theme['accent']};}}"
            )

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
        self.filter_bar.hide()
        self.review_btn.hide()
        self.list_btn.show()
        self.count_lb.setText("待复习 %d 个" % len(self.review_queue))
        self._sync_shortcuts()
        self._show_review()

    def end_review(self):
        self.review_mode = False
        self._sync_shortcuts()
        self.search.show()
        self.filter_bar.show()
        self.list_btn.hide()
        self.review_btn.show()
        self.refresh()

    def _add_centered_card(self, card: Card):
        card.setMaximumWidth(720)
        wrap = QHBoxLayout()
        wrap.addStretch(1)
        wrap.addWidget(card, 1)
        wrap.addStretch(1)
        self.list_lay.addLayout(wrap)

    def _show_review_empty(self):
        clear_layout(self.list_lay)
        card = Card()
        card.body().addWidget(label("今天没有到期的生词", "h2"))
        card.body().addWidget(label("新加入的单词会立即进入复习队列。", "sub"))
        self._add_centered_card(card)
        self.list_lay.addStretch(1)

    def _show_review(self):
        clear_layout(self.list_lay)
        if self.review_index >= len(self.review_queue):
            card = Card()
            card.body().addWidget(label("这一轮复习完成", "h2"))
            remaining = self.app.store.due_count()
            if remaining > 0:
                card.body().addWidget(label("还有 %d 个到期单词等待复习。" % remaining, "sub"))
            else:
                card.body().addWidget(label("今天的到期单词已全部复习完毕。", "sub"))
            btns = QHBoxLayout()
            btns.setSpacing(10)
            if remaining > 0:
                cont = QPushButton("继续下一轮（剩余 %d 词）" % remaining)
                cont.setObjectName("primary")
                cont.clicked.connect(self.start_review)
                btns.addWidget(cont)
            back = QPushButton("返回生词本")
            back.setObjectName("chip" if remaining > 0 else "primary")
            back.clicked.connect(self.end_review)
            btns.addWidget(back)
            btns.addStretch(1)
            card.body().addLayout(btns)
            self._add_centered_card(card)
            self.list_lay.addStretch(1)
            return

        w = self.review_queue[self.review_index]
        card = Card()
        card.body().addWidget(label("%d / %d" % (self.review_index + 1, len(self.review_queue)), "faint"))

        word_row = QHBoxLayout()
        word_row.setSpacing(10)
        word = label(w["word"], "word")
        f = word.font()
        f.setPixelSize(34)
        word.setFont(f)
        word_row.addWidget(word)
        spk = IconButton("volume", card, 18, "朗读 (R)", box=34)
        spk.clicked.connect(lambda _=False, x=w["word"]: self._speak_word(x))
        word_row.addWidget(spk)
        word_row.addStretch(1)
        card.body().addLayout(word_row)

        if w.get("phonetic"):
            card.body().addWidget(label("/%s/" % w["phonetic"].strip("/"), "phonetic"))

        if not self.review_revealed:
            reveal = QPushButton("显示释义 (Space)")
            reveal.setObjectName("primary")
            reveal.setMinimumHeight(42)
            reveal.clicked.connect(self._reveal_review)
            card.body().addWidget(reveal, 0, Qt.AlignLeft)
            card.body().addWidget(label("先自己回忆一遍，按 Space 显示释义，再用 1-4 评分；按 R 发音。", "faint"))
            self._add_centered_card(card)
            self.list_lay.addStretch(1)
            return

        if w.get("brief"):
            card.body().addWidget(label(w["brief"], "def", wrap=True))
        if (w.get("note") or "").strip():
            card.body().addWidget(label("笔记：" + w["note"].strip(), "sub", wrap=True))
        preview = self.app.store.preview_word(w["word"])
        hint = QHBoxLayout()
        hint.setSpacing(8)
        for text, key_hint, rating, obj in (
            ("忘记", "1", 1, "chip"), ("模糊", "2", 2, "chip"),
            ("记得", "3", 3, "primary"), ("简单", "4", 4, "chip"),
        ):
            btn = QPushButton(f"{self._review_label(text, preview.get(rating))} [{key_hint}]")
            btn.setObjectName(obj)
            btn.setMinimumHeight(42)
            btn.clicked.connect(lambda _=False, r=rating: self._grade(r))
            hint.addWidget(btn)
        card.body().addLayout(hint)
        card.body().addWidget(label("快捷键：1 忘记 · 2 模糊 · 3 记得 · 4 简单 · R 朗读", "faint"))
        self._add_centered_card(card)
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
        if self.review_mode:
            self._show_review()
            return
        clear_layout(self.list_lay)
        all_words = self.app.store.words(self.search.text().strip())
        now = time.time()
        counts = {"all": len(all_words), "due": 0, "learning": 0, "mastered": 0}
        filtered = []
        for w in all_words:
            st = Store.word_status(w, now)
            counts[st] = counts.get(st, 0) + 1
            if self._status_filter == "all" or self._status_filter == st:
                w = dict(w)
                w["_status"] = st
                filtered.append(w)
        self._style_filter_buttons(counts)
        self.count_lb.setText("%d 个单词" % len(all_words))
        due = self.app.store.due_count()
        self.review_btn.setText("开始复习（%d）" % due if due else "开始复习")
        if not all_words:
            self.list_lay.addWidget(EmptyState("生词本还是空的", "查词时点一下「+ 生词本」，单词就会收在这里。", "star"))
            self.list_lay.addStretch(1)
            return
        if not filtered:
            self.list_lay.addWidget(EmptyState("当前筛选下没有生词", "切换上方状态标签即可查看全部生词。", "star"))
            self.list_lay.addStretch(1)
            return
        for w in filtered:
            self.list_lay.addWidget(self._row(w))
        self.list_lay.addStretch(1)

    def _row(self, w: dict) -> QWidget:
        card = Card()
        card.body().setContentsMargins(18, 12, 14, 12)
        row = QHBoxLayout()
        row.setSpacing(12)
        info = QVBoxLayout()
        info.setSpacing(3)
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
        st = w.get("_status") or Store.word_status(w)
        if st == "due":
            top.addWidget(Chip("待复习", "amber", "amberSoft"))
        elif st == "mastered":
            top.addWidget(Chip("已掌握", "green", "greenSoft"))
        else:
            top.addWidget(Chip("学习中", "sub", "surface2"))
        top.addStretch(1)
        info.addLayout(top)
        if w.get("brief"):
            info.addWidget(label(w["brief"], "sub", wrap=True))
        if (w.get("note") or "").strip():
            info.addWidget(label("笔记：" + w["note"].strip(), "faint", wrap=True))
        row.addLayout(info, 1)
        note_btn = QPushButton("笔记")
        note_btn.setObjectName("chip")
        note_btn.setCursor(Qt.PointingHandCursor)
        note_btn.clicked.connect(lambda _=False, item=w: self._edit_note(item))
        row.addWidget(note_btn)
        row.addWidget(label(time.strftime("%m-%d", time.localtime(w["ts"])), "faint"))
        del_btn = IconButton("trash", card, 15, "移除", box=30)
        del_btn.clicked.connect(lambda _=False, x=w["word"]: self._remove(x))
        row.addWidget(del_btn)
        card.body().addLayout(row)
        return card

    def _edit_note(self, item: dict):
        current = (item.get("note") or "").strip()
        text, ok = QInputDialog.getMultiLineText(
            self, "编辑生词笔记 · %s" % item["word"], "写一句记忆法、搭配或例句（留空清除）：", current
        )
        if not ok:
            return
        self.app.store.update_word_note(item["word"], text)
        self.refresh()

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
