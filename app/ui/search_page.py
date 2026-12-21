# -*- coding: utf-8 -*-
"""Main dictionary search and translation page."""
from __future__ import annotations

import re

from PySide6.QtCore import QEvent, QSize, QStringListModel, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QCursor, QFont, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QCompleter, QFrame, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from . import icons
from .. import custom_format as custom_fmt
from .page_common import EXAM_NAMES, TAG_COLORS, clickable_chip, section_card
from .tasks import _FulltextJob, _FulltextSignals
from .theme import theme
from .widgets import (
    Card, Chip, EmptyState, FlowLayout, IconButton, RangeBadge, SearchBox,
    clear_layout, hline, label,
)


class SearchPage(QWidget):
    searched = Signal(str)

    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self.settings = app.settings
        self.result = None
        self.online_data = None
        self.view_source = "all"
        self._local_open = set()
        self._example_open = set()
        self._linked_offset = 0
        self._syncing_scroll = False
        self._back_stack = []
        self.fulltext_results = []
        self.ft_token = 0
        self.ft_signals = _FulltextSignals(self)
        self.ft_signals.done.connect(self._on_fulltext)
        self._build()
        self._completer_model = QStringListModel(self)
        self._completer = QCompleter(self._completer_model, self)
        self._completer.setCaseSensitivity(Qt.CaseInsensitive)
        self._completer.setFilterMode(Qt.MatchStartsWith)
        self._completer.setMaxVisibleItems(8)
        self.search_box.setCompleter(self._completer)
        self.search_box.textEdited.connect(self._update_completions)
        app.engine.local_ready.connect(self._on_local)
        app.engine.online_ready.connect(self._on_online)

    # ------------------------------------------------------------------ build
    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(30, 22, 30, 18)
        outer.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(10)
        self.title = label("查词", "body")
        f = self.title.font()
        f.setPixelSize(22)
        f.setWeight(QFont.DemiBold)
        self.title.setFont(f)
        head.addWidget(self.title)
        head.addWidget(label("单词 · 短语 · 整句翻译", "faint"))
        head.addStretch(1)
        self.back_btn = QPushButton("← 返回")
        self.back_btn.setObjectName("chip")
        self.back_btn.setCursor(Qt.PointingHandCursor)
        self.back_btn.clicked.connect(self.go_back)
        self.back_btn.hide()
        head.addWidget(self.back_btn)
        self.mode_hint = label("中英互译 开 · 英英互译 开", "faint")
        head.addWidget(self.mode_hint)
        outer.addLayout(head)

        self.search_box = SearchBox("输入单词、中文或整句，回车查询…")
        self.search_box.returnPressed.connect(self._submit)
        self.search_box.textEdited2.connect(self._on_typing)
        outer.addWidget(self.search_box)

        self.chips_row = QWidget()
        chips = QHBoxLayout(self.chips_row)
        chips.setContentsMargins(2, 0, 0, 0)
        chips.setSpacing(8)
        chips.addWidget(label("试试", "faint"))
        for word in ("serendipity", "苹果", "take off", "今天天气真好"):
            b = QPushButton(word)
            b.setObjectName("chip")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, w=word: self.external_search(w))
            chips.addWidget(b)
        chips.addStretch(1)
        outer.addWidget(self.chips_row)

        self.stack_host = QWidget()
        self.stack_layout = QVBoxLayout(self.stack_host)
        self.stack_layout.setContentsMargins(0, 0, 0, 0)
        self.stack_layout.setSpacing(0)
        outer.addWidget(self.stack_host, 1)

        self.empty = EmptyState(
            "选中文字，点小标志查词",
            "在浏览器、Word、PDF 里划选任意文字，旁边会冒出一个小标志；\n点它才打开释义，不点就不会打扰你。也可以直接在上方输入。",
            "book",
        )
        self.stack_layout.addWidget(self.empty, 1)

        self.result_page = QWidget()
        page_layout = QVBoxLayout(self.result_page)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(10)
        self.header_host = QWidget()
        self.header_layout = QVBoxLayout(self.header_host)
        self.header_layout.setContentsMargins(0, 4, 6, 0)
        self.header_layout.setSpacing(8)
        page_layout.addWidget(self.header_host)

        self.result_area = QWidget()
        result_row = QHBoxLayout(self.result_area)
        result_row.setContentsMargins(0, 0, 0, 0)
        result_row.setSpacing(14)

        self.result_scroll = QScrollArea()
        self.result_scroll.setWidgetResizable(True)
        self.result_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.result_inner = QWidget()
        self.result_layout = QVBoxLayout(self.result_inner)
        self.result_layout.setContentsMargins(0, 4, 6, 20)
        self.result_layout.setSpacing(14)
        self.result_scroll.setWidget(self.result_inner)
        self.result_scroll.verticalScrollBar().valueChanged.connect(self._on_left_scroll)
        result_row.addWidget(self.result_scroll, 1)

        self.right_scroll = QScrollArea()
        self.right_scroll.setWidgetResizable(True)
        self.right_scroll.setFrameShape(QFrame.NoFrame)
        self.right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.right_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.right_scroll.setFixedWidth(300)
        self.right_scroll.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        self.right_inner = QWidget()
        self.right_layout = QVBoxLayout(self.right_inner)
        self.right_layout.setContentsMargins(0, 4, 6, 20)
        self.right_layout.setSpacing(14)
        self.right_scroll.setWidget(self.right_inner)
        self._apply_right_style()
        self.right_scroll.hide()
        result_row.addWidget(self.right_scroll, 0)
        page_layout.addWidget(self.result_area, 1)
        self.result_page.hide()
        self.stack_layout.addWidget(self.result_page, 1)
        self._back_shortcut = QShortcut(QKeySequence("Alt+Left"), self)
        self._back_shortcut.activated.connect(self.go_back)
        self.result_scroll.viewport().installEventFilter(self)
        self.right_scroll.viewport().installEventFilter(self)

        self.status = label("", "faint")
        outer.addWidget(self.status)

    # ------------------------------------------------------------------ searching
    def _apply_right_style(self):
        transparent = bool(self.settings.get("right_transparent", True))
        background = "transparent" if transparent else theme["surface"]
        self.right_scroll.setStyleSheet(
            f"QScrollArea{{background:{background};border:none;}}"
            f"QScrollBar:vertical{{width:5px;background:transparent;margin:0;}}"
            f"QScrollBar::handle:vertical{{background:{theme['border']};border-radius:2px;min-height:24px;}}"
            f"QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{{height:0;}}"
        )
        self.right_inner.setStyleSheet(
            "background:transparent;" if transparent else ""
        )

    def focus_search(self):
        self.search_box.setFocus()
        self.search_box.selectAll()

    def external_search(self, text: str):
        self.search_box.setText(text)
        self.search_box.setFocus()
        self._submit()

    def _submit(self):
        text = self.search_box.text().strip()
        if text:
            self.searched.emit(text)

    def _on_typing(self, text: str):
        if not text.strip():
            self._completer_model.setStringList([])
            self.result = None
            self.online_data = None
            self.result_page.hide()
            self.empty.show()
            self.chips_row.show()
            self.title.setText("查词")
            self.status.setText("")

    def _update_completions(self, text: str):
        try:
            words = self.app.store.custom_suggest(text, 12) if text.strip() else []
        except Exception:
            words = []
        self._completer_model.setStringList(words)
        if words:
            self._completer.setCompletionPrefix(text)
            self._completer.complete()

    def eventFilter(self, obj, event):
        try:
            if (
                event.type() == QEvent.Wheel
                and self.settings.get("linked_scroll", False)
                and self.result_page.isVisible()
                and self.right_scroll.isVisible()
            ):
                pos = QCursor.pos()
                over_left = self.result_scroll.rect().contains(
                    self.result_scroll.mapFromGlobal(pos)
                )
                over_right = self.right_scroll.rect().contains(
                    self.right_scroll.mapFromGlobal(pos)
                )
                if over_left or over_right:
                    delta = event.angleDelta().y()
                    if delta:
                        self._linked_wheel(delta)
                        return True
            return super().eventFilter(obj, event)
        except RuntimeError:
            return False

    def _on_left_scroll(self, value: int):
        if (
            self._syncing_scroll
            or not self.settings.get("linked_scroll", False)
            or not self.right_scroll.isVisible()
        ):
            return
        self._syncing_scroll = True
        try:
            self._linked_offset = value
            right = self.right_scroll.verticalScrollBar()
            right.setValue(min(value, right.maximum()))
        finally:
            self._syncing_scroll = False

    def _linked_wheel(self, delta: int):
        left = self.result_scroll.verticalScrollBar()
        right = self.right_scroll.verticalScrollBar()
        step = max(left.singleStep(), right.singleStep(), 20)
        maximum = max(left.maximum(), right.maximum())
        self._linked_offset = max(
            0, min(maximum, self._linked_offset - int(delta / 120) * step * 3)
        )
        self._syncing_scroll = True
        try:
            left.setValue(min(self._linked_offset, left.maximum()))
            right.setValue(min(self._linked_offset, right.maximum()))
        finally:
            self._syncing_scroll = False

    def search(self, text: str, record: bool = True, push: bool = True):
        text = text.strip()
        if not text:
            return
        if push and self.result:
            current = (self.result.get("query") or "").strip()
            if current and current.lower() != text.lower():
                if not self._back_stack or self._back_stack[-1] != current:
                    self._back_stack.append(current)
                    self._back_stack = self._back_stack[-80:]
        self._update_back()
        try:
            self._completer.popup().hide()
        except Exception:
            pass
        self.search_box.setText(text)
        self.view_source = "all"
        self.chips_row.hide()
        self.empty.hide()
        self.result_page.show()
        self.status.setText("正在查询…")
        self.app.engine.search(text)

    def _update_back(self):
        if hasattr(self, "back_btn"):
            self.back_btn.setVisible(bool(self._back_stack))

    def go_back(self):
        if not self._back_stack:
            return
        target = self._back_stack.pop()
        self._update_back()
        self.search(target, record=False, push=False)

    def rerender(self):
        if self.result:
            self._render(keep_scroll=True)

    def _on_local(self, res: dict):
        self.result = res
        if self.view_source == "local" and not res.get("custom"):
            self.view_source = "all"
        self.online_data = None
        self.fulltext_results = []
        self.ft_token += 1
        kind = res.get("kind")
        if kind == "sentence":
            self.title.setText("翻译")
        elif kind == "zh":
            self.title.setText("中英互译")
        else:
            self.title.setText("查词")
        self.app.note_lookup(res)
        self._render()
        if (
            self.settings.get("fulltext_enabled", False)
            and kind in ("en", "zh")
            and len(res.get("query", "").strip()) >= 2
        ):
            token = self.ft_token
            QThreadPool.globalInstance().start(
                _FulltextJob(
                    token, res["query"], self.app.lexicon, self.ft_signals,
                    store=self.app.store,
                )
            )

    def _on_fulltext(self, token: int, text: str, data: list):
        if token != self.ft_token or not self.result or self.result.get("query") != text:
            return
        self.fulltext_results = data or []
        if self.fulltext_results:
            self._render(keep_scroll=True)

    def _on_online(self, data: dict):
        if not self.result:
            return
        self.online_data = data
        self._render(keep_scroll=True)

    # ------------------------------------------------------------------ render
    def _clear(self):
        clear_layout(self.header_layout)
        clear_layout(self.result_layout)
        clear_layout(self.right_layout)
        self.right_scroll.hide()

    def _render_fulltext(self):
        if not self.fulltext_results:
            return
        card = section_card("全文匹配", extra=label("搜索释义/例句", "faint"))
        for hit in self.fulltext_results[:15]:
            btn = QPushButton("%s  ·  %s" % (hit["word"], hit["source"]))
            btn.setObjectName("wordlink")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, w=hit["word"]: self.app.lookup_word(w))
            card.body().addWidget(btn, 0, Qt.AlignLeft)
            if hit.get("snippet"):
                card.body().addWidget(label(hit["snippet"], "sub", wrap=True))
        idx = self.result_layout.count() - 1
        item = self.result_layout.itemAt(idx) if idx >= 0 else None
        if item is not None and item.spacerItem() is not None:
            self.result_layout.insertWidget(idx, card)
        else:
            self.result_layout.addWidget(card)

    def _render(self, keep_scroll: bool = False):
        res = self.result
        if not res:
            return
        bar = self.result_scroll.verticalScrollBar()
        pos = bar.value()
        self._linked_offset = pos if keep_scroll else 0
        self._clear()

        if res.get("error"):
            self.result_layout.addWidget(label(res["error"], "error"))
            self.result_layout.addStretch(1)
            return

        if res["kind"] in ("en", "zh"):
            self._add_source_bar(res["kind"])

        if res["kind"] in ("en", "zh") and not self.settings.get("cn_en", True) and not self.settings.get("en_en", True):
            self._render_disabled("中英互译 / 英英互译")
            self.result_layout.addStretch(1)
            return

        if res["kind"] == "sentence":
            self._render_translation(res)
        elif res["kind"] == "zh":
            if self.settings.get("cn_en", True):
                self._render_chinese(res)
            else:
                self._render_disabled("中英互译")
        elif self._has_english(res):
            self._render_english(res)
        else:
            self._render_missing(res)

        self._render_fulltext()
        self.result_layout.addStretch(1)
        if keep_scroll:
            QTimer.singleShot(0, lambda: bar.setValue(pos))
        else:
            QTimer.singleShot(0, lambda: bar.setValue(0))
        self._update_status(res)

    def _ordered_source_keys(self):
        defaults = ["ecdict", "local", "wordnet", "collins", "youdao", "merriam"]
        raw = self.settings.get("source_order")
        order = [k for k in (raw if isinstance(raw, list) else []) if k in defaults]
        for key in defaults:
            if key not in order:
                order.append(key)
        return order

    def _ordered_right_keys(self):
        defaults = ["rel_words", "phrs", "web", "forms", "synonyms", "frequency"]
        raw = self.settings.get("right_order")
        order = [k for k in (raw if isinstance(raw, list) else []) if k in defaults]
        if "rel_words" not in order:
            order.insert(0, "rel_words")
        for key in defaults:
            if key not in order:
                order.append(key)
        return order

    def _add_source_bar(self, kind: str):
        labels = {
            "ecdict": "ECDICT·离线", "wordnet": "WordNet·离线",
            "local": "本地", "collins": "柯林斯·在线",
            "youdao": "有道·在线", "merriam": "韦氏·在线",
        }
        if kind == "en":
            sources = [("all", "全部")]
            for key in self._ordered_source_keys():
                if key == "local" and not (self.result or {}).get("custom"):
                    continue
                sources.append((key, labels[key]))
        else:
            sources = [("all", "全部"), ("cedict", "CC-CEDICT·离线")]
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 2)
        row.setSpacing(6)
        row.addWidget(label("解释来源", "faint"))
        for key, text in sources:
            btn = QPushButton(text)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFixedHeight(28)
            active = self.view_source == key
            btn.setStyleSheet(
                f"QPushButton{{border:1px solid {theme['border']};border-radius:14px;padding:3px 12px;"
                f"background:{theme['accent'] if active else theme['surface2']};"
                f"color:{theme['accentText'] if active else theme['sub']};font-size:12px;}}"
                f"QPushButton:hover{{border-color:{theme['accent']};}}"
            )
            btn.clicked.connect(lambda _=False, k=key: self._set_view_source(k))
            row.addWidget(btn)
        row.addStretch(1)
        self.header_layout.addWidget(holder)

    def _set_view_source(self, source: str):
        self.view_source = source
        self._render(keep_scroll=True)

    def _toggle_local_source(self, source: str):
        if source in self._local_open:
            self._local_open.discard(source)
        else:
            self._local_open.add(source)
        self._render(keep_scroll=True)

    def _render_thesaurus(self, card, text: str, expanded: bool):
        words = self._thesaurus_words(text)
        if not words:
            return
        shown = words if expanded else words[:12]
        holder = QWidget()
        flow = FlowLayout(holder, hspacing=6, vspacing=6)
        for word in shown[:300]:
            flow.addWidget(Chip(word, "accent", "accentSoft"))
        if expanded and len(words) > 300:
            flow.addWidget(label("还有 %d 个未显示" % (len(words) - 300), "faint"))
        if expanded:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            scroll.setMaximumHeight(230)
            scroll.setWidget(holder)
            card.body().addWidget(scroll)
        else:
            card.body().addWidget(holder)
            if len(words) > len(shown):
                card.body().addWidget(
                    label("还有 %d 个同义词，点「展开」查看" % (len(words) - len(shown)), "faint")
                )

    @staticmethod
    def _custom_display_text(text: str) -> str:
        out = []
        for raw in (text or "").splitlines():
            s = raw.strip()
            if not s:
                continue
            s = s.replace(" | ", "; ")
            s = re.sub(r"^[>?☞\s]+", "", s)
            if "·" in s and re.match(r"^[A-Za-z]+·", s):
                s = re.sub(r"^[A-Za-z]+·[A-Za-z·0-9]*\s*", "", s)
            if s:
                out.append(s)
        return "\n".join(out)

    @staticmethod
    def _is_thesaurus(source: str) -> bool:
        s = (source or "").lower()
        return "moby" in s or "thesaurus" in s or "同义" in source

    @classmethod
    def _thesaurus_words(cls, text: str) -> list[str]:
        words = []
        for part in (text or "").replace("；", ",").split(","):
            w = part.strip(" .;；")
            if w:
                words.append(w)
        return words

    @classmethod
    def _custom_preview(cls, text: str, max_lines: int = 4) -> str:
        lines = cls._custom_display_text(text).splitlines()
        out = []
        for line in lines:
            if re.match(r"^\[\s*(?:Date|Origin|Language):", line, re.I):
                continue
            if re.match(r"^\d*\s*W\d*\s*/", line):
                continue
            if "·" in line and "/" in line:
                continue
            if line == "=":
                continue
            out.append(line)
            if len(out) >= max_lines:
                break
        return "\n".join(out) or cls._custom_display_text(text)[:700]

    @staticmethod
    def _soft_case(text: str) -> str:
        text = (text or "").strip()
        if not text:
            return ""
        letters = [c for c in text if c.isalpha()]
        if letters and sum(c.isupper() for c in letters) / len(letters) > 0.7:
            text = text.lower()
            text = text[:1].upper() + text[1:]
        return text

    @classmethod
    def _category_label(cls, text: str) -> str:
        text = (text or "").strip()
        exact = {
            "ADV.": "Adverbs",
            "PHRASES": "Phrases",
            "PREP.": "Prepositions",
            "NOUN": "Nouns",
            "VERB": "Verbs",
            "ADJ.": "Adjectives",
        }
        if text.upper() in exact:
            return exact[text.upper()]
        if text.upper().startswith("VERB + "):
            return "Verb + " + text[7:].strip().lower()
        return cls._soft_case(text)

    def _render_structured(self, card, data: dict, expanded: bool, source: str = ""):
        kind = data.get("kind")
        senses = data.get("senses") or []
        limit = len(senses) if expanded else min(3, len(senses))
        for si, sense in enumerate(senses[:limit]):
            no = (sense.get("no") or "").strip()
            title = (sense.get("title") or "").strip()
            if no and not title and kind != "collocations":
                defn = (sense.get("def") or "").strip()
                card.body().addWidget(label(no + "  " + defn, "en", wrap=True))
                if expanded:
                    for ex in sense.get("examples") or []:
                        card.body().addWidget(label("• " + ex, "example", wrap=True))
                card.body().addSpacing(4)
                continue
            head = QHBoxLayout()
            head.setSpacing(8)
            if no:
                head.addWidget(label(no, "faint"))
            if title:
                head.addWidget(label(SearchPage._soft_case(title), "body"))
            gram = (sense.get("gram") or "").strip()
            if gram:
                head.addWidget(label(gram, "faint"))
            head.addStretch(1)
            card.body().addLayout(head)

            if kind == "collocations":
                groups = sense.get("groups") or []
                glimit = len(groups) if expanded else min(2, len(groups))
                for gi, group in enumerate(groups[:glimit]):
                    if group.get("label"):
                        card.body().addWidget(
                            label(SearchPage._category_label(group["label"]), "faint")
                        )
                    items = group.get("items") or []
                    ilimit = len(items) if expanded else min(12, len(items))
                    texts = [item.get("text", "") for item in items[:ilimit] if item.get("text")]
                    if texts:
                        card.body().addWidget(label(" · ".join(texts), "body", wrap=True))
                    if expanded:
                        examples = [
                            "%s — %s" % (item.get("text", ""), item["example"])
                            for item in items
                            if item.get("example")
                        ]
                        if examples:
                            if len(examples) <= 3:
                                for ex in examples:
                                    card.body().addWidget(
                                        label("• " + ex, "example", wrap=True)
                                    )
                            else:
                                key = "%s|%s|%s|%s" % (source, si, gi, no)
                                opened = key in self._example_open
                                btn = QPushButton(
                                    "收起例句" if opened else "例句 %d 条" % len(examples)
                                )
                                btn.setObjectName("chip")
                                btn.setCursor(Qt.PointingHandCursor)
                                btn.clicked.connect(
                                    lambda _=False, k=key: self._toggle_examples(k)
                                )
                                card.body().addWidget(btn, 0, Qt.AlignLeft)
                                if opened:
                                    for ex in examples:
                                        card.body().addWidget(
                                            label("• " + ex, "example", wrap=True)
                                        )
            else:
                defn = (sense.get("def") or "").strip()
                if defn:
                    card.body().addWidget(label(defn, "en", wrap=True))
                if expanded:
                    for ex in sense.get("examples") or []:
                        card.body().addWidget(label("• " + ex, "example", wrap=True))
            card.body().addSpacing(4)

        if expanded and data.get("etym"):
            card.body().addSpacing(2)
            card.body().addWidget(hline())
            card.body().addWidget(label("词源", "faint"))
            card.body().addWidget(label(data["etym"], "sub", wrap=True))

    def _toggle_examples(self, key: str):
        if key in self._example_open:
            self._example_open.discard(key)
        else:
            self._example_open.add(key)
        self._render(keep_scroll=True)

    def _update_status(self, res):
        parts = []
        if res.get("entry"):
            parts.append("ECDICT 离线词典")
        if res.get("wordnet"):
            parts.append("WordNet 英英词典")
        if res.get("cedict"):
            parts.append("CC-CEDICT 离线词典")
        if self.online_data and self.online_data.get("youdao"):
            parts.append("有道在线补充")
        if self.online_data and self.online_data.get("merriam"):
            parts.append("Merriam-Webster 在线")
        if self.online_data and self.online_data.get("dictionary"):
            parts.append("Free Dictionary 在线")
        if not parts:
            self.status.setText("")
        else:
            self.status.setText("来源：" + " · ".join(parts))

    def _missing_text(self, res):
        return "没有找到「%s」的释义" % res["query"]

    # ------------------------------------------------------------------ english
    def _render_english(self, res):
        entry = res.get("entry") or {}
        word = entry.get("word") or res["query"]
        online_data = self.online_data or {}
        od = online_data.get("dictionary") or {}
        yd = online_data.get("youdao") or {}
        mw = online_data.get("merriam") or {}

        head = Card()
        top = QHBoxLayout()
        top.setSpacing(12)
        wl = label(word, "word")
        top.addWidget(wl, 0, Qt.AlignBottom)
        phonetic = (
            entry.get("phonetic")
            or yd.get("phonetic_us")
            or yd.get("phonetic_uk")
            or self._online_phonetic(od)
            or ""
        )
        ph_text = f"/{phonetic}/" if phonetic and not phonetic.startswith("/") else phonetic
        ph = label(ph_text, "phonetic")
        if phonetic:
            top.addWidget(ph, 0, Qt.AlignBottom)
        top.addStretch(1)

        uk = QPushButton("英式")
        uk.setObjectName("chip")
        uk.setIcon(icons.svg_icon("volume", theme["sub"], 13))
        uk.setIconSize(QSize(13, 13))
        uk.setToolTip("英式发音")
        uk.setCursor(Qt.PointingHandCursor)
        uk.clicked.connect(lambda: self.app.speak(word, "uk"))
        us = QPushButton("美式")
        us.setObjectName("chip")
        us.setIcon(icons.svg_icon("volume", theme["sub"], 13))
        us.setIconSize(QSize(13, 13))
        us.setToolTip("美式发音")
        us.setCursor(Qt.PointingHandCursor)
        us.clicked.connect(lambda: self.app.speak(word, "us"))
        top.addWidget(uk)
        top.addWidget(us)

        self.add_btn = QPushButton()
        self.add_btn.setObjectName("primary")
        self.add_btn.setCursor(Qt.PointingHandCursor)
        self._sync_add_button(word, entry)
        self.add_btn.clicked.connect(lambda: self._toggle_word(word, entry))
        top.addSpacing(6)
        top.addWidget(self.add_btn)
        head.body().addLayout(top)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(8)
        tags = entry.get("tags") or []
        for i, tag in enumerate(tags[:self._cap(5)]):
            fg, bg = TAG_COLORS[i % len(TAG_COLORS)]
            meta_row.addWidget(Chip(tag, fg, bg))
        if entry.get("oxford"):
            meta_row.addWidget(Chip("牛津核心", "green", "greenSoft"))
        if entry.get("collins"):
            meta_row.addWidget(RangeBadge(entry["collins"]))
            meta_row.addWidget(label("柯林斯 %d 星" % entry["collins"], "faint"))
        if entry.get("bnc"):
            meta_row.addWidget(label("BNC #%d" % entry["bnc"], "faint"))
        target_exam = self.settings.get("target_exam", "")
        if target_exam:
            exam_name = EXAM_NAMES.get(target_exam, target_exam)
            in_list = exam_name in (entry.get("tags") or [])
            meta_row.addWidget(Chip(
                f"{exam_name} 词表" if in_list else f"不在{exam_name}词表",
                "green" if in_list else "amber",
                "greenSoft" if in_list else "amberSoft",
            ))
        meta_row.addStretch(1)
        head.body().addLayout(meta_row)
        self.header_layout.addWidget(head)

        base = res.get("meta", {}).get("base")
        if base:
            self.header_layout.addWidget(
                label("「%s」是「%s」的变化形式，已按原形显示。" % (res["query"], base), "faint")
            )
        lookup_variant = (online_data or {}).get("lookup_variant")
        if lookup_variant:
            self.header_layout.addWidget(
                label("在线词典没有「%s」的词条，已按「%s」查询。" % (res["query"], lookup_variant), "faint")
            )

        custom = res.get("custom") or []
        if custom and self.view_source in ("all", "ecdict", "local"):
            names = []
            for item in custom:
                name = (item.get("source") or "本地词库").strip()
                if name not in names:
                    names.append(name)
            self.header_layout.addWidget(
                label("已加载本地词典：%s" % " / ".join(names), "faint", wrap=True)
            )

        linked = bool(self.settings.get("linked_scroll", False))
        self.right_scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarAlwaysOff if linked else Qt.ScrollBarAsNeeded
        )
        fixed_right = bool(self.settings.get("right_fixed", False)) or linked
        if fixed_right:
            left = self.result_layout
            right = self.right_layout
        else:
            left = QVBoxLayout()
            right = QVBoxLayout()
        left.setSpacing(14)
        right.setSpacing(14)
        cards = {}
        right_cards = {}

        def put_right(key, card):
            card.setMaximumWidth(290)
            card.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
            right_cards.setdefault(key, []).append(card)

        def put(key, card):
            cards.setdefault(key, []).append(card)

        if custom and self.view_source in ("all", "ecdict", "local"):
            card = section_card("本地词典", extra=label("每本可单独展开", "faint"))
            last_source = None
            first_entry = True
            for item in custom[:8]:
                source = (item.get("source") or "本地词库").strip()
                is_open = source in self._local_open
                if source != last_source:
                    if not first_entry:
                        card.body().addSpacing(10)
                        card.body().addWidget(hline())
                        card.body().addSpacing(4)
                    source_row = QHBoxLayout()
                    source_row.setSpacing(8)
                    source_row.addWidget(label(source, "faint", wrap=True), 1)
                    expand_btn = QPushButton("收起" if is_open else "展开")
                    expand_btn.setObjectName("chip")
                    expand_btn.setCursor(Qt.PointingHandCursor)
                    expand_btn.clicked.connect(
                        lambda _=False, s=source: self._toggle_local_source(s)
                    )
                    source_row.addWidget(expand_btn)
                    card.body().addLayout(source_row)
                    last_source = source
                    first_entry = False
                else:
                    card.body().addSpacing(6)
                    card.body().addWidget(hline())
                    card.body().addSpacing(2)
                top = QHBoxLayout()
                top.setSpacing(8)
                top.addWidget(label(item.get("word", ""), "body"))
                if item.get("phonetic"):
                    top.addWidget(label("/%s/" % item["phonetic"].strip("/"), "phonetic"))
                structured = custom_fmt.decode(item.get("definition", ""))
                if structured and structured.get("pos"):
                    top.addWidget(label(structured["pos"], "faint"))
                top.addStretch(1)
                card.body().addLayout(top)
                if structured:
                    self._render_structured(card, structured, is_open, source)
                    card.body().addSpacing(6)
                    continue
                if self._is_thesaurus(source) and item.get("definition"):
                    self._render_thesaurus(
                        card, item.get("definition", ""), is_open
                    )
                    card.body().addSpacing(6)
                    continue
                if item.get("translation"):
                    txt = (
                        self._custom_display_text(item["translation"])
                        if is_open
                        else self._custom_preview(item["translation"], 3)
                    )
                    card.body().addWidget(label(txt, "def", wrap=True))
                if item.get("definition"):
                    txt = (
                        self._custom_display_text(item["definition"])
                        if is_open
                        else self._custom_preview(item["definition"], 5)
                    )
                    card.body().addWidget(label(txt, "en", wrap=True))
                card.body().addSpacing(6)
            put("local", card)

        online_cn = (
            bool(yd.get("cn"))
            and self.settings.get("online_first", True)
            and self.view_source in ("all", "youdao")
        )
        fallback_source = (
            (self.view_source == "collins" and not yd.get("collins"))
            or (self.view_source == "merriam" and not mw.get("entries"))
            or (self.view_source == "youdao" and not yd.get("cn"))
        )
        parallel = bool(self.settings.get("parallel_sources", False) and self.view_source == "all")
        show_offline_cn = (
            bool(entry.get("translation"))
            and (self.view_source in ("all", "ecdict") or fallback_source)
            and (parallel or not online_cn)
        )
        if self.settings.get("cn_en", True):
            if show_offline_cn:
                if fallback_source:
                    left.addWidget(
                        label("当前在线来源没有返回结果，以下为离线 ECDICT 释义。", "faint")
                    )
                card = section_card(
                    "中文释义",
                    extra=label(
                        "离线 · ECDICT · 在线无结果" if fallback_source else "离线 · ECDICT",
                        "faint",
                    ) if (parallel or fallback_source) else None,
                )
                pos_data = entry.get("pos") or {}
                for code, name, text in pos_data.get("groups", []):
                    row = QHBoxLayout()
                    row.setSpacing(10)
                    row.addWidget(Chip(name, "accent", "accentSoft"), 0, Qt.AlignTop)
                    body = label(self._format_senses(text), "def", wrap=True)
                    body.setTextInteractionFlags(Qt.TextSelectableByMouse)
                    row.addWidget(body, 1)
                    card.body().addLayout(row)
                if pos_data.get("network"):
                    card.body().addWidget(hline())
                    net = QHBoxLayout()
                    net.setSpacing(6)
                    net.addWidget(label("网络", "faint"), 0, Qt.AlignTop)
                    net.addWidget(label("；".join(pos_data["network"])[:220], "sub", wrap=True), 1)
                    card.body().addLayout(net)
                if not pos_data.get("groups") and not pos_data.get("network"):
                    card.body().addWidget(label(entry.get("translation", ""), "def", wrap=True))
                put("ecdict", card)
            if online_cn and self.view_source in ("all", "youdao") and (parallel or not show_offline_cn):
                card = section_card("中文释义", extra=label("在线 · 有道", "faint"))
                for line in yd["cn"][:self._cap(4)]:
                    m = re.match(r"^([a-zA-Z]{1,6}\.)\s*(.+)$", line)
                    if m:
                        row = QHBoxLayout()
                        row.setSpacing(10)
                        row.addWidget(Chip(self._pos_cn(m.group(1).rstrip(".")), "accent", "accentSoft"), 0, Qt.AlignTop)
                        row.addWidget(label(self._format_senses(m.group(2)), "def", wrap=True), 1)
                        card.body().addLayout(row)
                    else:
                        card.body().addWidget(label(line, "def", wrap=True))
                put(
                    "ecdict"
                    if self.view_source == "all" and not show_offline_cn
                    else "youdao",
                    card,
                )

        prefer_online = (
            self.view_source in ("all", "youdao")
            and self.settings.get("online_first", True)
            and not parallel
            and bool(yd.get("en") or yd.get("collins"))
        )
        use_online_en = prefer_online and bool(yd.get("en")) and not (
            self.view_source == "all" and yd.get("collins")
        )
        if self.settings.get("en_en", True) and self.view_source in ("all", "wordnet", "youdao"):
            wn = [] if prefer_online else (res.get("wordnet") or [])
            if not wn and yd.get("en") and not (self.view_source == "all" and yd.get("collins")):
                wn = [
                    {"pos": self._pos_cn(item.get("pos", "")), "definition": d, "examples": [], "synonyms": []}
                    for item in yd["en"]
                    for d in item.get("defs", [])[:4]
                ]
            if not wn and od.get("meanings"):
                wn = [
                    {
                        "pos": self._pos_cn(m.get("pos", "")),
                        "definition": d.get("definition", ""),
                        "examples": [d.get("example")] if d.get("example") else [],
                        "synonyms": d.get("synonyms", []),
                    }
                    for m in od.get("meanings", [])
                    for d in m.get("definitions", [])
                ]
            if wn:
                card = section_card(
                    "英英释义",
                    extra=label("在线 · 有道" if use_online_en else "离线 · WordNet", "faint"),
                )
                grouped = {}
                for item in wn:
                    grouped.setdefault(item["pos"], []).append(item)
                for pos, items in grouped.items():
                    chip = Chip(pos, "purple", "purpleSoft")
                    card.body().addWidget(chip, 0, Qt.AlignLeft)
                    for item in items[:self._cap(4)]:
                        d = label(item["definition"], "en", wrap=True)
                        card.body().addWidget(d)
                        for ex in item.get("examples", [])[:self._cap(2)]:
                            ex_lb = label("“%s”" % ex, "example", wrap=True)
                            card.body().addWidget(ex_lb)
                    card.body().addSpacing(4)
                put("wordnet", card)
            if od.get("meanings") and res.get("wordnet"):
                put("youdao", self._online_dict_card(od))

        if mw.get("entries") and self.view_source in ("all", "merriam"):
            variant = "Learner's" if mw.get("variant") == "learners" else "Collegiate"
            card = section_card("韦氏词典", extra=label("Merriam-Webster · " + variant, "faint"))
            for item in mw["entries"][:self._cap(5)]:
                if item.get("pos"):
                    card.body().addWidget(Chip(item["pos"], "green", "greenSoft"), 0, Qt.AlignLeft)
                for definition in item.get("defs", [])[:self._cap(4)]:
                    card.body().addWidget(label(definition, "en", wrap=True))
                card.body().addSpacing(2)
            put("merriam", card)

        if yd.get("collins") and self.view_source in ("all", "collins"):
            card = section_card("柯林斯释义", extra=label("在线 · 柯林斯", "faint"))
            for item in yd["collins"][:self._cap(4)]:
                row = QHBoxLayout()
                row.setSpacing(10)
                if item.get("pos"):
                    row.addWidget(Chip(item["pos"], "purple", "purpleSoft"), 0, Qt.AlignTop)
                row.addWidget(label(item["def"], "en", wrap=True), 1)
                card.body().addLayout(row)
                for ex in item.get("examples", [])[:self._cap(2)]:
                    card.body().addWidget(label("“%s”" % ex["en"], "example", wrap=True))
                    if ex.get("zh"):
                        card.body().addWidget(label(ex["zh"], "sub", wrap=True))
                card.body().addSpacing(2)
            put("collins", card)

        if yd.get("examples") and self.view_source in ("all", "youdao"):
            card = section_card("例句", extra=label("在线 · 有道", "faint"))
            for ex in yd["examples"][:self._cap(5)]:
                card.body().addWidget(label(ex["en"], "en", wrap=True))
                if ex.get("zh"):
                    card.body().addWidget(label(ex["zh"], "sub", wrap=True))
                card.body().addSpacing(2)
            put("youdao", card)

        if yd.get("phrs") and self.view_source in ("all", "youdao"):
            card = section_card("搭配", extra=label("在线 · 有道", "faint"))
            for phr in yd["phrs"][:self._cap(10)]:
                card.body().addWidget(label(phr["en"], "en", wrap=True))
                if phr.get("zh"):
                    card.body().addWidget(label(phr["zh"], "sub", wrap=True))
                card.body().addSpacing(2)
            put_right("phrs", card)

        if self.settings.get("target_exam") and yd.get("exam_sents") and self.view_source in ("all", "youdao"):
            exam_name = EXAM_NAMES.get(self.settings.get("target_exam"), "")
            card = section_card("考法例句", extra=label(f"柯林斯 · {exam_name}", "faint"))
            for sent in yd["exam_sents"][:self._cap(4)]:
                card.body().addWidget(label(sent["en"], "en", wrap=True))
                if sent.get("zh"):
                    card.body().addWidget(label(sent["zh"], "sub", wrap=True))
                card.body().addSpacing(2)
            put("youdao", card)

        order = self._ordered_source_keys()
        for key in order:
            for card in cards.get(key, []):
                left.addWidget(card)
        for key, items in cards.items():
            if key not in order:
                for card in items:
                    left.addWidget(card)

        if not cards and right.count() == 0:
            card = section_card("释义")
            card.body().addWidget(
                label("离线词典里没有找到「%s」。" % res["query"], "sub", wrap=True)
            )
            if res.get("suggestions"):
                row = FlowLayout(hspacing=8, vspacing=8)
                row.addWidget(label("你是不是想查：", "faint"))
                for s in res["suggestions"]:
                    row.addWidget(clickable_chip(s, self.external_search))
                holder = QWidget()
                holder.setLayout(row)
                card.body().addWidget(holder)
            left.addWidget(card)

        if yd.get("web") and self.view_source in ("all", "youdao"):
            card = section_card("网络释义", extra=label("仅供参考", "faint"))
            flow = FlowLayout(hspacing=6, vspacing=6)
            for sense in yd["web"][:self._cap(8)]:
                flow.addWidget(clickable_chip(sense, self.external_search))
            holder = QWidget()
            holder.setLayout(flow)
            card.body().addWidget(holder)
            put_right("web", card)

        forms = entry.get("exchange") or []
        if forms:
            card = section_card("词形变化")
            grid = QVBoxLayout()
            grid.setSpacing(6)
            for name, val in forms[:self._cap(8)]:
                row = QHBoxLayout()
                row.addWidget(label(name, "faint"))
                row.addStretch(1)
                b = QPushButton(val)
                b.setObjectName("chip")
                b.setCursor(Qt.PointingHandCursor)
                b.clicked.connect(lambda _=False, v=val: self.external_search(v))
                row.addWidget(b)
                grid.addLayout(row)
            card.body().addLayout(grid)
            put_right("forms", card)

        family = self._word_family(res, online_data)
        if family and family.get("items"):
            stem = family.get("stem") or ""
            card = section_card(
                "同根词 · 词缀延伸",
                extra=label("词根 " + stem, "faint") if stem else None,
            )
            for item in family["items"][:self._cap(12)]:
                row = QHBoxLayout()
                row.setSpacing(6)
                row.addWidget(clickable_chip(item["word"], self.external_search), 0, Qt.AlignTop)
                info = QVBoxLayout()
                info.setSpacing(1)
                if item.get("relation"):
                    info.addWidget(label(item["relation"], "faint"))
                if item.get("tran"):
                    info.addWidget(label(item["tran"], "sub", wrap=True))
                row.addLayout(info, 1)
                card.body().addLayout(row)
            put_right("rel_words", card)

        syns = self._synonyms(entry, res, online_data)
        if syns:
            card = section_card("同义词")
            flow = FlowLayout(hspacing=6, vspacing=6)
            for s in syns[:self._cap(14)]:
                flow.addWidget(clickable_chip(s, self.external_search))
            holder = QWidget()
            holder.setLayout(flow)
            card.body().addWidget(holder)
            put_right("synonyms", card)

        if entry.get("frq") or entry.get("bnc"):
            card = section_card("词频")
            for name, val in (("当代语料", entry.get("frq")), ("BNC 排名", entry.get("bnc"))):
                if val:
                    row = QHBoxLayout()
                    row.addWidget(label(name, "faint"))
                    row.addStretch(1)
                    row.addWidget(label("#%d" % val, "sub"))
                    card.body().addLayout(row)
            put_right("frequency", card)

        for key in self._ordered_right_keys():
            for card in right_cards.get(key, []):
                right.addWidget(card)
        for key, items in right_cards.items():
            if key not in self._ordered_right_keys():
                for card in items:
                    right.addWidget(card)

        has_right = bool(right_cards)
        left.addStretch(1)
        if fixed_right:
            if has_right:
                right.addStretch(1)
            self.right_scroll.setVisible(has_right)
        else:
            self.right_scroll.hide()
            if has_right:
                holder = QWidget()
                holder.setLayout(right)
                holder.setFixedWidth(300)
                holder.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Maximum)
                columns = QHBoxLayout()
                columns.setSpacing(14)
                columns.addLayout(left, 1)
                columns.addWidget(holder, 0, Qt.AlignTop)
                self.result_layout.addLayout(columns)
            else:
                self.result_layout.addLayout(left)

        if linked:
            QTimer.singleShot(0, self._apply_linked_offset)

    def _apply_linked_offset(self):
        left = self.result_scroll.verticalScrollBar()
        right = self.right_scroll.verticalScrollBar()
        self._linked_offset = max(
            0, min(self._linked_offset, max(left.maximum(), right.maximum()))
        )
        self._syncing_scroll = True
        try:
            left.setValue(min(self._linked_offset, left.maximum()))
            right.setValue(min(self._linked_offset, right.maximum()))
        finally:
            self._syncing_scroll = False

    # ------------------------------------------------------------------ chinese
    def _render_chinese(self, res):
        entries = res.get("cedict") or []
        reverse = res.get("reverse") or []
        word = entries[0]["simp"] if entries else res["query"]
        head = Card()
        top = QHBoxLayout()
        top.setSpacing(12)
        top.addWidget(label(word, "word"), 0, Qt.AlignBottom)
        if entries:
            top.addWidget(label(entries[0].get("pinyin") or "", "phonetic"), 0, Qt.AlignBottom)
            spk = IconButton("volume", None, 16, "朗读", box=30)
            spk.clicked.connect(lambda: self.app.speak(word, "us"))
            top.addWidget(spk)
        top.addStretch(1)
        add = QPushButton("+ 生词本")
        add.setObjectName("primary")
        add.setCursor(Qt.PointingHandCursor)
        add.clicked.connect(lambda: self._toggle_word(word, {"word": word, "translation": ""}))
        top.addWidget(add)
        head.body().addLayout(top)
        if entries and entries[0]["trad"] != entries[0]["simp"]:
            head.body().addWidget(label("繁体：" + entries[0]["trad"], "faint"))
        self.header_layout.addWidget(head)

        if entries:
            card = section_card("英文释义")
            for e in entries[:self._cap(4)]:
                row = QVBoxLayout()
                row.setSpacing(4)
                top_row = QHBoxLayout()
                top_row.addWidget(label(e["simp"], "def"))
                top_row.addWidget(label(e["pinyin"], "phonetic"))
                top_row.addStretch(1)
                row.addLayout(top_row)
                for g in e["glosses"][:self._cap(5)]:
                    row.addWidget(label("· " + g, "en", wrap=True))
                card.body().addLayout(row)
                card.body().addWidget(hline())
            self.result_layout.addWidget(card)
        else:
            card = section_card("英文释义")
            card.body().addWidget(
                label("CC-CEDICT 没有收录「%s」，可以看看下面的候选词或整句翻译。" % res["query"], "sub", wrap=True)
            )
            if reverse:
                for r in reverse[:self._cap(5)]:
                    row = QHBoxLayout()
                    b = QPushButton(r["word"])
                    b.setObjectName("chip")
                    b.clicked.connect(lambda _=False, w=r["word"]: self.external_search(w))
                    row.addWidget(b)
                    row.addWidget(label((r.get("translation") or "").replace("\n", "；")[:90], "faint", wrap=True), 1)
                    card.body().addLayout(row)
            self.result_layout.addWidget(card)

        if res.get("suggestions"):
            card = section_card("相关词")
            flow = FlowLayout(hspacing=6, vspacing=6)
            for s in res["suggestions"][:self._cap(12)]:
                flow.addWidget(clickable_chip(s, self.external_search))
            holder = QWidget()
            holder.setLayout(flow)
            card.body().addWidget(holder)
            self.result_layout.addWidget(card)

        online_data = self.online_data or {}
        if online_data.get("translation"):
            self._translation_card(online_data["translation"])

    # ------------------------------------------------------------------ translation
    def _render_translation(self, res):
        if not self.settings.get("cn_en", True):
            card = section_card("翻译")
            card.body().addWidget(
                label("「中英互译」当前是关闭的。到设置里打开后即可翻译整句。", "sub", wrap=True)
            )
            self.result_layout.addWidget(card)
            return
        online_data = self.online_data or {}
        trans = online_data.get("translation")
        if trans:
            self._translation_card(trans)
            return
        holder = Card()
        holder.body().addWidget(label("正在翻译…", "sub"))
        holder.body().addWidget(label(res["query"], "en", wrap=True))
        self.result_layout.addWidget(holder)

    def _translation_card(self, trans: dict):
        pair = QWidget()
        pr = QHBoxLayout(pair)
        pr.setContentsMargins(0, 0, 0, 0)
        pr.setSpacing(8)
        label_text = "中文 → 英文" if trans.get("src") == "zh" else "英文 → 中文"
        pr.addWidget(Chip(label_text, "accent", "accentSoft"))
        pr.addWidget(label(self.app.provider_label(trans.get("provider")), "faint"))
        card = section_card("翻译", extra=pair)
        src = label(trans.get("source", ""), "en", wrap=True)
        src.setTextInteractionFlags(Qt.TextSelectableByMouse)
        card.body().addWidget(src)
        arrow = QLabel("↓")
        arrow.setStyleSheet(f"color:{theme['accent']};font-size:15px;font-weight:700;")
        card.body().addWidget(arrow)
        if trans.get("error"):
            card.body().addWidget(label(trans["error"], "error", wrap=True))
        else:
            out = label(trans.get("text", ""), "def", wrap=True)
            out.setTextInteractionFlags(Qt.TextSelectableByMouse)
            card.body().addWidget(out)
            row = QHBoxLayout()
            row.addStretch(1)
            copy = QPushButton("复制译文")
            copy.setObjectName("chip")
            copy.clicked.connect(lambda: self._copy(trans.get("text", ""), copy))
            row.addWidget(copy)
            card.body().addLayout(row)
        self.result_layout.addWidget(card)

    def _copy(self, text: str, btn: QPushButton):
        QGuiApplication.clipboard().setText(text)
        old = btn.text()
        btn.setText("已复制")
        QTimer.singleShot(1200, lambda: btn.setText(old))

    def _has_english(self, res) -> bool:
        cn_en = self.settings.get("cn_en", True)
        en_en = self.settings.get("en_en", True)
        entry = res.get("entry")
        if res.get("custom"):
            return True
        if entry and cn_en and entry.get("translation"):
            return True
        if entry and en_en and entry.get("definition"):
            return True
        if en_en and res.get("wordnet"):
            return True
        if en_en and self.online_data and self.online_data.get("dictionary"):
            return True
        if en_en and self.online_data and self.online_data.get("youdao"):
            return True
        if en_en and self.online_data and self.online_data.get("merriam"):
            return True
        return False

    def _render_disabled(self, feature: str):
        card = section_card("功能已关闭")
        card.body().addWidget(
            label("「%s」当前是关闭的，所以这里没有显示结果。" % feature, "sub", wrap=True)
        )
        card.body().addWidget(label("到「设置 → 词典与翻译」里打开即可。", "faint"))
        self.result_layout.addWidget(card)

    def _online_dict_card(self, od: dict):
        card = section_card("在线词典", extra=label("Free Dictionary", "faint"))
        for m in od.get("meanings", [])[:3]:
            pos = self._pos_cn(m.get("pos", ""))
            card.body().addWidget(Chip(pos, "green", "greenSoft"), 0, Qt.AlignLeft)
            for d in m.get("definitions", [])[:3]:
                card.body().addWidget(label(d.get("definition", ""), "en", wrap=True))
                if d.get("example"):
                    card.body().addWidget(label("“%s”" % d["example"], "example", wrap=True))
            card.body().addSpacing(3)
        return card

    def _render_missing(self, res):
        card = section_card("没有找到")
        card.body().addWidget(
            label("离线词典里没有「%s」。可以检查拼写，或者试试别的词。" % res["query"], "sub", wrap=True)
        )
        if res.get("suggestions"):
            flow = FlowLayout(hspacing=6, vspacing=6)
            for s in res["suggestions"]:
                flow.addWidget(clickable_chip(s, self.app.lookup_word))
            holder = QWidget()
            holder.setLayout(flow)
            card.body().addWidget(holder)
        self.result_layout.addWidget(card)

    # ------------------------------------------------------------------ helpers
    def _cap(self, n: int) -> int:
        return 10000 if self.settings.get("full_content") else n

    @staticmethod
    def _format_senses(text: str) -> str:
        parts = [p.strip() for p in text.replace(";", "；").split("；") if p.strip()]
        if len(parts) <= 1:
            return text
        return "\n".join("· " + p for p in parts)

    @staticmethod
    def _pos_cn(pos: str) -> str:
        pos = (pos or "").strip().rstrip(".")
        return {
            "noun": "名词", "verb": "动词", "adjective": "形容词", "adverb": "副词",
            "pronoun": "代词", "preposition": "介词", "conjunction": "连词",
            "interjection": "感叹词", "determiner": "限定词", "numeral": "数词",
            "n": "名词", "v": "动词", "adj": "形容词", "adv": "副词", "prep": "介词",
            "pron": "代词", "conj": "连词", "num": "数词", "art": "冠词", "int": "感叹词",
        }.get(pos, pos or "释义")

    def _online_phonetic(self, od: dict) -> str:
        for ph in od.get("phonetics", []):
            if ph.get("text"):
                return ph["text"]
        return ""

    @staticmethod
    def _word_family(res, online_data):
        yd = (online_data or {}).get("youdao") or {}
        off = res.get("family") or {}
        stem = yd.get("rel_stem") or off.get("stem") or ""
        merged = {}
        order = []
        yd_keys = set()
        for item in off.get("items") or []:
            key = item["word"].lower()
            merged[key] = dict(item)
            order.append(key)
        for item in yd.get("rel_words") or []:
            key = item["word"].lower()
            yd_keys.add(key)
            if key in merged:
                if item.get("tran") and len(item["tran"]) > len(merged[key].get("tran", "")):
                    merged[key]["tran"] = item["tran"]
                if not merged[key].get("relation") and item.get("pos"):
                    merged[key]["relation"] = item["pos"]
            else:
                merged[key] = {
                    "word": item["word"],
                    "relation": item.get("pos", ""),
                    "kind": "youdao",
                    "tran": item.get("tran", ""),
                }
                order.append(key)
        if not order:
            return None

        def _rank(idx_key):
            idx, key = idx_key
            item = merged[key]
            kind = item.get("kind", "")
            in_yd = key in yd_keys
            if kind == "root":
                tier = 0
            elif in_yd and kind in ("prefix", "suffix"):
                tier = 1
            elif in_yd:
                tier = 2
            elif kind == "prefix":
                tier = 3
            else:
                tier = 4
            return (tier, idx)

        ranked_keys = [k for _i, k in sorted(enumerate(order), key=_rank)]
        return {"stem": stem, "items": [merged[k] for k in ranked_keys]}

    def _synonyms(self, entry, res, online_data):
        out = []
        for item in res.get("wordnet") or []:
            for s in item.get("synonyms", []):
                if s not in out and s != res["query"].lower():
                    out.append(s)
        for s in online_data.get("synonyms") or []:
            if s not in out:
                out.append(s)
        return out

    def _sync_add_button(self, word: str, entry):
        exists = self.app.store.has_word(word)
        self.add_btn.setMinimumWidth(100)
        if exists:
            self.add_btn.setText("✓ 已加入")
            self.add_btn.setObjectName("chip")
            self.add_btn.setStyleSheet(
                f"QPushButton{{background:transparent;border:1px solid {theme['border']};"
                f"color:{theme['green']};padding:8px 14px;border-radius:10px;font-weight:600;}}"
                f"QPushButton:hover{{border-color:{theme['green']};}}"
            )
        else:
            self.add_btn.setText("+ 生词本")
            self.add_btn.setObjectName("primary")
            self.add_btn.setStyleSheet("")

    def _toggle_word(self, word: str, entry):
        if self.app.store.has_word(word):
            self.app.store.remove_word(word)
        else:
            phonetic = entry.get("phonetic", "") if entry else ""
            brief = ""
            if entry and entry.get("translation"):
                lines = [l for l in entry["translation"].split("\n") if l.strip()]
                brief = lines[0][:90] if lines else ""
            self.app.store.add_word(word, phonetic, brief)
        if hasattr(self, "add_btn"):
            self._sync_add_button(word, entry)
        self.app.update_ball_badge()
        self.app.wordbook_changed.emit()
