# -*- coding: utf-8 -*-
"""Shared UI constants, helpers, and layout widgets for main window pages."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from .theme import theme
from .widgets import Card, label

TAG_COLORS = [
    ("accent", "accentSoft"), ("purple", "purpleSoft"), ("green", "greenSoft"),
    ("amber", "amberSoft"),
]

EXAM_NAMES = {
    "zk": "中考", "gk": "高考", "cet4": "四级", "cet6": "六级",
    "ky": "考研", "toefl": "托福", "ielts": "雅思", "gre": "GRE",
}


def scroll_page() -> tuple[QScrollArea, QWidget, QVBoxLayout]:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    inner = QWidget()
    lay = QVBoxLayout(inner)
    lay.setContentsMargins(30, 24, 30, 30)
    lay.setSpacing(16)
    area.setWidget(inner)
    return area, inner, lay


class PageHeader(QWidget):
    def __init__(self, title: str, subtitle: str = "", parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 4)
        lay.setSpacing(4)
        t = label(title, "body")
        f = t.font()
        f.setPixelSize(22)
        f.setWeight(QFont.DemiBold)
        t.setFont(f)
        lay.addWidget(t)
        if subtitle:
            lay.addWidget(label(subtitle, "faint"))


def section_card(title: str, parent=None, extra: QWidget | None = None) -> Card:
    card = Card(parent)
    head = QHBoxLayout()
    head.setSpacing(8)
    dot = QLabel(card)
    dot.setFixedSize(6, 6)
    dot.setStyleSheet(f"background:{theme['accent']};border-radius:3px;")
    head.addWidget(dot)
    head.addWidget(label(title, "section"))
    head.addStretch(1)
    if extra:
        head.addWidget(extra)
    card.body().addLayout(head)
    return card


def clickable_chip(text: str, on_click, fg="accent", bg="accentSoft") -> QPushButton:
    btn = QPushButton(text)
    btn.setObjectName("chip")
    btn.setCursor(Qt.PointingHandCursor)
    btn.clicked.connect(lambda: on_click(text))
    return btn


class SettingRow(QWidget):
    def __init__(self, title: str, desc: str, control: QWidget, parent=None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 8, 0, 8)
        row.setSpacing(16)
        text = QVBoxLayout()
        text.setSpacing(3)
        t = label(title, "body")
        f = t.font()
        f.setPixelSize(13.5)
        f.setWeight(QFont.DemiBold)
        t.setFont(f)
        text.addWidget(t)
        if desc:
            text.addWidget(label(desc, "faint", wrap=True))
        row.addLayout(text, 1)
        row.addWidget(control, 0, Qt.AlignVCenter)
