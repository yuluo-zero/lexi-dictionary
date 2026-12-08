# -*- coding: utf-8 -*-
"""Thin re-export module for main window pages and background tasks."""
from __future__ import annotations

from .history_page import HistoryPage
from .page_common import (
    EXAM_NAMES, TAG_COLORS, PageHeader, SettingRow, clickable_chip, scroll_page,
    section_card,
)
from .search_page import SearchPage
from .settings_page import SettingsPage
from .tasks import _CustomImportTask, _FulltextJob, _ModelTask, _UpdateJob
from .wordbook_page import WordbookPage

__all__ = [
    "EXAM_NAMES",
    "HistoryPage",
    "PageHeader",
    "SearchPage",
    "SettingRow",
    "SettingsPage",
    "TAG_COLORS",
    "WordbookPage",
    "_CustomImportTask",
    "_FulltextJob",
    "_ModelTask",
    "_UpdateJob",
    "clickable_chip",
    "scroll_page",
    "section_card",
]
