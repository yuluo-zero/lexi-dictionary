# -*- coding: utf-8 -*-
"""Application settings page."""
from __future__ import annotations

import os
import time

from PySide6.QtCore import Qt, QThreadPool, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QFileDialog, QHBoxLayout, QInputDialog, QLabel,
    QLineEdit, QListWidgetItem, QMessageBox, QProgressDialog, QPushButton,
    QVBoxLayout, QWidget,
)

from . import icons
from .. import local_translate, online
from ..custom_dict import friendly_source
from .page_common import PageHeader, SettingRow, scroll_page
from .tasks import _CustomImportSignals, _CustomImportTask, _ModelTask, _UpdateJob, _UpdateSignals
from .theme import theme
from .widgets import (
    Card, FlowLayout, NoWheelComboBox, OrderListWidget, ToggleSwitch, hline, label,
)


class SettingsPage(QWidget):
    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self.s = app.settings
        self.section_widgets = {}
        self._cat_widgets: dict[str, list[QWidget]] = {}
        self._cat_buttons: dict[str, QPushButton] = {}
        self._active_cat = getattr(getattr(app, "window", None), "_settings_tab", "all") or "all"
        area, inner, lay = scroll_page()
        self.scroll = area
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(area)
        lay.addWidget(PageHeader("设置", "所有选项都会立即生效"))

        nav_widget = QWidget()
        nav = FlowLayout(nav_widget, hspacing=6, vspacing=6)
        self._cat_group = QButtonGroup(self)
        for cat_key, text in (
            ("all", "全部"),
            ("selection", "划词与小窗"),
            ("dict", "词典与翻译"),
            ("local", "本地词库"),
            ("system", "外观与系统"),
        ):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setChecked(self._active_cat == cat_key)
            b.clicked.connect(lambda _=False, k=cat_key: self._set_category(k))
            self._cat_group.addButton(b)
            self._cat_buttons[cat_key] = b
            nav.addWidget(b)
        self._style_cat_tabs()
        lay.addWidget(nav_widget)
        search = QLineEdit()
        search.setPlaceholderText("搜索设置，按回车跳到相关区块…")
        search.setClearButtonEnabled(True)
        search.returnPressed.connect(lambda: self._search_settings(search.text()))
        lay.addWidget(search)

        def add_cat(cat: str, w: QWidget):
            self._cat_widgets.setdefault(cat, []).append(w)
            lay.addWidget(w)

        # ---- 快速配置（词典分组雏形）
        add_cat("dict", self._section_label("快速配置"))
        preset_card = Card()
        preset_row = QWidget()
        pr = QHBoxLayout(preset_row)
        pr.setContentsMargins(0, 0, 0, 0)
        pr.setSpacing(8)
        presets = (
            ("阅读", {"source_ecdict": True, "source_cedict": True,
                      "source_wordnet": False, "source_youdao": True,
                      "source_datamuse": False}),
            ("考试", {"source_ecdict": True, "source_cedict": True,
                      "source_wordnet": True, "source_youdao": False,
                      "source_datamuse": True}),
            ("全部", {"source_ecdict": True, "source_cedict": True,
                      "source_wordnet": True, "source_youdao": True,
                      "source_datamuse": True}),
        )
        for name, flags in presets:
            btn = QPushButton(name)
            btn.setObjectName("chip")
            btn.clicked.connect(lambda _=False, f=flags: self._apply_preset(f))
            pr.addWidget(btn)
        pr.addStretch(1)
        preset_card.body().addWidget(SettingRow(
            "词典模式", "一键切换常用来源组合；本地词典不受影响", preset_row))
        add_cat("dict", preset_card)

        # ---- 划词
        add_cat("selection", self._section_label("划词与悬浮球"))
        card = Card()
        card.body().setSpacing(0)
        card.body().addWidget(SettingRow(
            "启用划词", "选中文字后，在鼠标旁边显示一个小标志；点它才打开释义卡片",
            self._switch("selection_enabled", card)))
        card.body().addWidget(hline())
        card.body().addWidget(SettingRow(
            "显示悬浮球", "屏幕边缘的圆形按钮，随时唤起查词窗口",
            self._switch("ball_enabled", card)))
        card.body().addWidget(hline())
        card.body().addWidget(SettingRow(
            "在终端里也启用划词", "部分终端里发送复制可能中断正在运行的程序，默认关闭",
            self._switch("selection_in_terminals", card)))
        card.body().addWidget(hline())
        card.body().addWidget(SettingRow(
            "恢复剪贴板", "划词后把原来的文字放回剪贴板；如果剪贴板里是图片/文件，会跳过这次划词以免覆盖",
            self._switch("restore_clipboard", card)))
        card.body().addWidget(hline())
        combo = NoWheelComboBox()
        for sec in (5, 8, 12, 20):
            combo.addItem("%d 秒" % sec, sec)
        combo.setCurrentIndex(max(0, combo.findData(self.s.get("bubble_timeout_s", 8))))
        combo.currentIndexChanged.connect(lambda: self._set("bubble_timeout_s", combo.currentData()))
        card.body().addWidget(SettingRow("气泡停留时间", "鼠标移开后气泡自动消失的时间", combo))
        card.body().addWidget(hline())
        hk_host = QWidget()
        hkl = QHBoxLayout(hk_host)
        hkl.setContentsMargins(0, 0, 0, 0)
        hkl.setSpacing(8)
        hk_combo = NoWheelComboBox()
        for code, title in (
            ("", "关闭"),
            ("Ctrl+Alt+Q", "Ctrl + Alt + Q"),
            ("Ctrl+Alt+D", "Ctrl + Alt + D"),
            ("Alt+Q", "Alt + Q"),
            ("Ctrl+Shift+Q", "Ctrl + Shift + Q"),
            ("Ctrl+Alt+Space", "Ctrl + Alt + Space"),
        ):
            hk_combo.addItem(title, code)
        hk_combo.setCurrentIndex(max(0, hk_combo.findData(self.s.get("global_hotkey", "Ctrl+Alt+Q"))))
        hk_status_fn = getattr(self.app, "hotkey_status", None)
        hk_status_lb = label(hk_status_fn() if callable(hk_status_fn) else "", "faint")
        def _on_hk_changed():
            self._set("global_hotkey", hk_combo.currentData())
            if callable(hk_status_fn):
                hk_status_lb.setText(hk_status_fn())
        hk_combo.currentIndexChanged.connect(_on_hk_changed)
        hkl.addWidget(hk_combo)
        hkl.addWidget(hk_status_lb)
        card.body().addWidget(SettingRow("全局快捷查词", "随时随地按下快捷键呼出便携搜索框", hk_host))
        reset_sel = QPushButton("恢复默认")
        reset_sel.setObjectName("chip")
        reset_sel.clicked.connect(self._reset_selection_defaults)
        card.body().addWidget(reset_sel, 0, Qt.AlignLeft)
        add_cat("selection", card)

        # ---- 小窗
        add_cat("selection", self._section_label("小窗"))
        card = Card()
        card.body().setSpacing(0)
        bubble_src = NoWheelComboBox()
        for code, name in (
            ("auto", "自动：本地 → ECDICT → WordNet"),
            ("local", "仅本地词典"),
            ("ecdict", "仅 ECDICT"),
            ("wordnet", "仅 WordNet"),
            ("youdao", "在线：有道"),
            ("youdao_first", "在线优先：有道 → 无网回退 ECDICT"),
        ):
            bubble_src.addItem(name, code)
        try:
            for src in self.app.store.custom_sources():
                name = src.get("source") or "本地词库"
                bubble_src.addItem("本地 · " + name, "local:" + name)
        except Exception:
            pass
        bubble_src.setCurrentIndex(max(0, bubble_src.findData(
            self.s.get("bubble_source", "auto")
        )))
        bubble_src.currentIndexChanged.connect(
            lambda: self._set("bubble_source", bubble_src.currentData())
        )
        card.body().addWidget(SettingRow(
            "紧凑小窗来源",
            "只决定紧凑小窗优先显示哪一本；展开后的来源和顺序在下方单独设置",
            bubble_src,
        ))
        card.body().addWidget(hline())
        bubble_side = NoWheelComboBox()
        for code, name in (
            ("right", "选中文字右侧"),
            ("left", "选中文字左侧"),
            ("above", "选中文字上方"),
            ("below", "选中文字下方"),
        ):
            bubble_side.addItem(name, code)
        bubble_side.setCurrentIndex(max(0, bubble_side.findData(
            self.s.get("bubble_side", "right")
        )))
        bubble_side.currentIndexChanged.connect(
            lambda: self._set("bubble_side", bubble_side.currentData())
        )
        card.body().addWidget(SettingRow(
            "小窗出现方向",
            "以松开鼠标的位置为基准；空间不足时自动翻到另一侧",
            bubble_side,
        ))
        card.body().addWidget(hline())
        card.body().addWidget(SettingRow(
            "本地无结果时在线补全",
            "开启后，离线查不到时才请求有道；默认关闭，保证小窗秒开",
            self._switch("bubble_online_fallback", card),
        ))
        card.body().addWidget(hline())
        expand_row = QWidget()
        er = QHBoxLayout(expand_row)
        er.setContentsMargins(0, 0, 0, 0)
        er.setSpacing(12)
        selected = self.s.get("bubble_expand_sources")
        if not isinstance(selected, list):
            selected = ["local", "ecdict", "wordnet"]
        for code, text in (
            ("local", "本地词典"), ("ecdict", "ECDICT"),
            ("wordnet", "WordNet"), ("youdao", "有道·在线"),
        ):
            cb = QCheckBox(text)
            cb.setChecked(code in selected)
            cb.stateChanged.connect(
                lambda state, c=code: self._toggle_bubble_expand_source(c, bool(state))
            )
            er.addWidget(cb)
        er.addStretch(1)
        card.body().addWidget(SettingRow(
            "小窗展开来源",
            "只控制展开小窗；顺序在下面单独调整",
            expand_row,
        ))
        card.body().addWidget(hline())
        card.body().addWidget(label("小窗展开顺序", "faint"))
        bubble_labels = {
            "local": "本地词典",
            "ecdict": "ECDICT",
            "wordnet": "WordNet",
            "youdao": "有道 · 在线",
        }
        bubble_defaults = ["local", "ecdict", "wordnet", "youdao"]
        bubble_order = [k for k in (self.s.get("bubble_order") or []) if k in bubble_labels]
        for k in bubble_defaults:
            if k not in bubble_order:
                bubble_order.append(k)
        for key in bubble_order:
            row_widget = QWidget()
            bl = QHBoxLayout(row_widget)
            bl.setContentsMargins(0, 0, 0, 0)
            bl.setSpacing(6)
            up = QPushButton("↑")
            up.setObjectName("chip")
            up.setFixedWidth(30)
            up.clicked.connect(lambda _=False, k=key: self._move_bubble_order(k, -1))
            bl.addWidget(up)
            down = QPushButton("↓")
            down.setObjectName("chip")
            down.setFixedWidth(30)
            down.clicked.connect(lambda _=False, k=key: self._move_bubble_order(k, 1))
            bl.addWidget(down)
            card.body().addWidget(SettingRow(bubble_labels[key], "", row_widget))
        reset_bubble = QPushButton("恢复默认")
        reset_bubble.setObjectName("chip")
        reset_bubble.clicked.connect(self._reset_bubble_defaults)
        card.body().addWidget(reset_bubble, 0, Qt.AlignLeft)
        add_cat("selection", card)

        # ---- 词典
        add_cat("dict", self._section_label("词典与翻译"))
        card = Card()
        card.body().setSpacing(0)
        card.body().addWidget(SettingRow(
            "中英互译", "英文词显示中文释义，中文词查英文；关闭后只保留英英释义",
            self._switch("cn_en", card)))
        card.body().addWidget(hline())
        card.body().addWidget(SettingRow(
            "英英互译", "显示 WordNet 英文释义、例句和同义词",
            self._switch("en_en", card)))
        card.body().addWidget(hline())
        card.body().addWidget(SettingRow(
            "在线词典增强", "联网补充有道词典的释义、例句与 Datamuse 同义词，失败时不影响离线结果",
            self._switch("online_dict", card)))
        card.body().addWidget(hline())
        card.body().addWidget(SettingRow(
            "在线优先", "有网络时优先显示有道释义；离线词典只做兜底", self._switch("online_first", card)))
        card.body().addWidget(hline())
        card.body().addWidget(SettingRow(
            "完整模式", "打开后释义/例句不截断；关闭时卡片保持紧凑", self._switch("full_content", card)))
        card.body().addWidget(hline())
        card.body().addWidget(SettingRow(
            "并列显示所有来源", "「全部」时同时列出 ECDICT、WordNet、柯林斯、有道，便于对照",
            self._switch("parallel_sources", card)))
        card.body().addWidget(hline())
        card.body().addWidget(SettingRow(
            "全文搜索", "开启后额外搜索释义和例句；关闭时完全保持原来的查词行为",
            self._switch("fulltext_enabled", card)))
        provider = NoWheelComboBox()
        for code, name in (
            ("mymemory", "MyMemory 免费"), ("google", "Google 免费"),
            ("deepl", "DeepL（需 Key）"), ("local", "本地离线模型（需安装）"),
        ):
            provider.addItem(name, code)
        provider.setCurrentIndex(max(0, provider.findData(self.s.get("translate_provider", "mymemory"))))
        provider.currentIndexChanged.connect(self._provider_changed)
        card.body().addWidget(hline())
        card.body().addWidget(SettingRow(
            "整句翻译服务", "首选引擎失败时会自动尝试其他免费服务；MyMemory 每日有额度", provider))
        self.key_row = QWidget()
        key_lay = QHBoxLayout(self.key_row)
        key_lay.setContentsMargins(0, 0, 0, 0)
        key_host, self.key_edit = self._secret_edit(
            "translate_key", "DeepL API Key"
        )
        key_lay.addWidget(key_host)
        test = QPushButton("测试")
        test.setObjectName("chip")
        test.clicked.connect(self._test_translate)
        key_lay.addWidget(test)
        self.key_row.setVisible(self.s.get("translate_provider") == "deepl")
        card.body().addWidget(self.key_row)
        add_cat("dict", card)

        # ---- 离线翻译模型
        add_cat("dict", self._section_label("离线翻译"))
        card = Card()
        card.body().setSpacing(0)
        card.body().addWidget(SettingRow(
            "标准离线包",
            "OPUS-MT · 英中双向 · 断网也能翻译整句；只下载需要的方向",
            QLabel("CC-BY 4.0"),
        ))
        pairs = (("en_zh", "英 → 中", "约 70 MB"), ("zh_en", "中 → 英", "约 74 MB"))
        for pair, title, size in pairs:
            if local_translate.installed(pair):
                controls = QWidget()
                cl = QHBoxLayout(controls)
                cl.setContentsMargins(0, 0, 0, 0)
                cl.setSpacing(8)
                enabled = bool(self.s.get("offline_enabled_" + pair, True))
                sw = ToggleSwitch(controls, enabled)
                sw.toggled.connect(
                    lambda v, p=pair: self._set("offline_enabled_" + p, bool(v))
                )
                cl.addWidget(sw)
                cl.addWidget(label("已启用" if enabled else "已停用", "faint"))
                remove = QPushButton("卸载")
                remove.setObjectName("chip")
                remove.clicked.connect(lambda _=False, p=pair: self._remove_offline(p))
                cl.addWidget(remove)
                card.body().addWidget(SettingRow(
                    title + " · 已安装",
                    "%s · %s" % (size, "断网可用" if enabled else "文件保留，不参与翻译"),
                    controls,
                ))
            else:
                install = QPushButton("安装 " + size)
                install.setObjectName("chip")
                install.clicked.connect(lambda _=False, p=pair: self._install_offline([p]))
                card.body().addWidget(SettingRow(title, size, install))
        if not local_translate.installed("en_zh") and not local_translate.installed("zh_en"):
            both = QPushButton("一键安装标准双向包 · 约 145 MB")
            both.setObjectName("primary")
            both.clicked.connect(lambda: self._install_offline(["en_zh", "zh_en"]))
            card.body().addWidget(both, 0, Qt.AlignLeft)
        card.body().addWidget(hline())
        if local_translate.high_installed():
            high_row = QWidget()
            hl = QHBoxLayout(high_row)
            hl.setContentsMargins(0, 0, 0, 0)
            hl.setSpacing(8)
            model_combo = NoWheelComboBox()
            model_combo.addItem("标准包", "standard")
            model_combo.addItem("Hy-MT2 高质量", "high")
            model_combo.setCurrentIndex(max(0, model_combo.findData(
                self.s.get("offline_model", "standard")
            )))
            model_combo.currentIndexChanged.connect(
                lambda: self._set("offline_model", model_combo.currentData())
            )
            hl.addWidget(model_combo)
            remove = QPushButton("卸载")
            remove.setObjectName("chip")
            remove.clicked.connect(self._remove_high_offline)
            hl.addWidget(remove)
            card.body().addWidget(SettingRow(
                "Hy-MT2 高质量包 · 已安装",
                "约 1.1 GB · CPU 较慢 · 比标准包更准",
                high_row,
            ))
        else:
            high_btn = QPushButton("安装 · 约 1.1 GB")
            high_btn.setObjectName("chip")
            high_btn.clicked.connect(self._install_high_offline)
            card.body().addWidget(SettingRow(
                "Hy-MT2 高质量包",
                "质量更高，CPU 较慢；在线下载，不随安装包分发",
                high_btn,
            ))
        card.body().addWidget(hline())
        import_btn = QPushButton("导入本地模型包")
        import_btn.setObjectName("chip")
        import_btn.clicked.connect(self._import_offline)
        card.body().addWidget(SettingRow(
            "没有网络？", "支持从 U 盘或其他电脑导入 .argosmodel / .zip 模型包", import_btn))
        add_cat("dict", card)

        # ---- 词典来源
        add_cat("dict", self._section_label("词典来源"))
        card = Card()
        card.body().setSpacing(0)
        sources = [
            ("英汉词典 · ECDICT", "77 万英汉词条，含音标、词形变化和考试标签", "source_ecdict"),
            ("中英词典 · CC-CEDICT", "12.5 万条中英双向词条，带拼音", "source_cedict"),
            ("英英词典 · WordNet", "英文释义、例句和同义词", "source_wordnet"),
            ("在线释义 · 有道", "补充例句、网络释义和音标（需要联网）", "source_youdao"),
            ("在线同义词 · Datamuse", "补充英文同义词（需要联网）", "source_datamuse"),
        ]
        for i, (title, desc, key) in enumerate(sources):
            if i:
                card.body().addWidget(hline())
            card.body().addWidget(SettingRow(title, desc, self._switch(key, card)))
        card.body().addWidget(hline())
        exam = NoWheelComboBox()
        for code, name in (("", "不限"), ("zk", "中考"), ("gk", "高考"), ("cet4", "四级"),
                           ("cet6", "六级"), ("ky", "考研"), ("toefl", "托福"),
                           ("ielts", "雅思"), ("gre", "GRE")):
            exam.addItem(name, code)
        exam.setCurrentIndex(max(0, exam.findData(self.s.get("target_exam", ""))))
        exam.currentIndexChanged.connect(lambda: self._set("target_exam", exam.currentData()))
        card.body().addWidget(SettingRow("目标考试", "显示该词是否在词表内，并给出对应的考法例句", exam))
        card.body().addWidget(hline())
        mw1_host, _mw1 = self._secret_edit("mw_collegiate_key", "Collegiate API Key")
        card.body().addWidget(SettingRow("韦氏 Collegiate Key", "dictionaryapi.com 申请；留空不启用", mw1_host))
        card.body().addWidget(hline())
        mw2_host, _mw2 = self._secret_edit("mw_learners_key", "Learner's API Key")
        card.body().addWidget(SettingRow("韦氏 Learner's Key", "dictionaryapi.com 申请；留空不启用", mw2_host))
        card.body().addWidget(hline())
        mwv = NoWheelComboBox()
        for code, name in (("collegiate", "Collegiate"), ("learners", "Learner's")):
            mwv.addItem(name, code)
        mwv.setCurrentIndex(max(0, mwv.findData(self.s.get("mw_variant", "collegiate"))))
        mwv.currentIndexChanged.connect(lambda: self._set("mw_variant", mwv.currentData()))
        card.body().addWidget(SettingRow("韦氏版本", "选择用哪一部在线查询", mwv))
        add_cat("dict", card)

        # ---- 显示顺序
        add_cat("dict", self._section_label("显示顺序"))
        order_card = Card()
        labels = {
            "ecdict": "ECDICT · 离线",
            "wordnet": "WordNet · 离线",
            "local": "本地词典",
            "collins": "柯林斯 · 在线",
            "youdao": "有道 · 在线",
            "merriam": "韦氏 · 在线",
        }
        keys = [k for k in (self.s.get("source_order") or []) if k in labels]
        for k in labels:
            if k not in keys:
                keys.append(k)
        order_list = OrderListWidget()
        order_list.setMinimumHeight(190)
        for key in keys:
            item = QListWidgetItem(labels[key])
            item.setData(Qt.UserRole, key)
            order_list.addItem(item)
        order_list.order_changed.connect(self._apply_source_order)
        order_card.body().addWidget(SettingRow(
            "来源顺序", "拖动调整；从上到下就是结果里的显示顺序", order_list))
        order_card.body().addWidget(hline())
        order_card.body().addWidget(SettingRow(
            "右侧栏固定",
            "开启后右侧辅助栏固定在右边；关闭后跟随整页一起滚动",
            self._switch(
                "right_fixed", order_card,
                callback=lambda _v: self.app.window.search_page.rerender(),
            ),
        ))
        order_card.body().addWidget(SettingRow(
            "左右联动滚动",
            "两边一起滚；一方到底后停住，另一方继续滚动；反向时同样",
            self._switch(
                "linked_scroll", order_card,
                callback=lambda _v: self.app.window.search_page.rerender(),
            ),
        ))
        order_card.body().addWidget(SettingRow(
            "右侧栏透明画风",
            "开启后右侧辅助栏使用透明背景；关闭后使用普通面板背景",
            self._switch(
                "right_transparent", order_card,
                callback=lambda _v: (
                    self.app.window.search_page._apply_right_style(),
                    self.app.window.search_page.rerender(),
                ),
            ),
        ))
        order_card.body().addWidget(hline())
        order_card.body().addWidget(label("右侧栏顺序", "faint"))
        right_labels = {
            "rel_words": "同根词与词缀",
            "phrs": "有道搭配",
            "web": "网络释义",
            "forms": "词形变化",
            "synonyms": "同义词",
            "frequency": "词频",
        }
        right_defaults = ["rel_words", "phrs", "web", "forms", "synonyms", "frequency"]
        right_keys = [k for k in (self.s.get("right_order") or []) if k in right_labels]
        if "rel_words" not in right_keys:
            right_keys.insert(0, "rel_words")
        for k in right_defaults:
            if k not in right_keys:
                right_keys.append(k)
        for key in right_keys:
            row_widget = QWidget()
            rl = QHBoxLayout(row_widget)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(6)
            up = QPushButton("↑")
            up.setObjectName("chip")
            up.setFixedWidth(30)
            up.clicked.connect(lambda _=False, k=key: self._move_right_order(k, -1))
            rl.addWidget(up)
            down = QPushButton("↓")
            down.setObjectName("chip")
            down.setFixedWidth(30)
            down.clicked.connect(lambda _=False, k=key: self._move_right_order(k, 1))
            rl.addWidget(down)
            order_card.body().addWidget(SettingRow(right_labels[key], "", row_widget))
        order_card.body().addWidget(hline())
        reset = QPushButton("恢复默认顺序")
        reset.setObjectName("chip")
        reset.clicked.connect(self._reset_source_order)
        order_card.body().addWidget(reset, 0, Qt.AlignLeft)
        add_cat("dict", order_card)

        # ---- 本地词典
        add_cat("local", self._section_label("本地词典"))
        card = Card()
        card.body().setSpacing(0)
        custom_row = QWidget()
        cr = QHBoxLayout(custom_row)
        cr.setContentsMargins(0, 0, 0, 0)
        cr.setSpacing(8)
        import_btn = QPushButton("导入 CSV / JSON / MDX")
        import_btn.setObjectName("primary")
        import_btn.clicked.connect(self._import_custom)
        cr.addWidget(import_btn)
        export_btn = QPushButton("导出本地词典")
        export_btn.setObjectName("chip")
        export_btn.clicked.connect(self._export_custom)
        cr.addWidget(export_btn)
        clear_btn = QPushButton("清空本地词典")
        clear_btn.setObjectName("chip")
        clear_btn.clicked.connect(self._clear_custom)
        cr.addWidget(clear_btn)
        self.custom_count_lb = label("", "faint")
        cr.addWidget(self.custom_count_lb)
        card.body().addWidget(SettingRow(
            "导入自己的词库",
            "支持 CSV / TSV / JSON / TXT / MDX；只保存在本机 user.db，不会上传。LD2 需先导出为这些格式。",
            custom_row,
        ))
        sources = self.app.store.custom_sources()
        if len(sources) > 1:
            local_order = OrderListWidget()
            local_order.setMinimumHeight(min(220, 34 * len(sources)))
            for src in sources:
                item = QListWidgetItem(src.get("source", "本地词库"))
                item.setData(Qt.UserRole, src.get("source", "本地词库"))
                local_order.addItem(item)
            local_order.order_changed.connect(self._apply_custom_source_order)
            card.body().addWidget(SettingRow(
                "本地词典顺序", "拖动排序；从上到下就是结果里的显示顺序", local_order))
        for src in sources:
            card.body().addWidget(hline())
            name = src.get("source", "本地词库")
            controls = QWidget()
            cl = QHBoxLayout(controls)
            cl.setContentsMargins(0, 0, 0, 0)
            cl.setSpacing(6)
            sw = ToggleSwitch(controls, bool(src.get("enabled", 1)))
            sw.setToolTip("关闭：不参与查词，但不会删除词条")
            sw.toggled.connect(
                lambda v, n=name: self._toggle_custom_source(n, v)
            )
            cl.addWidget(sw)
            state_lb = label("启用" if src.get("enabled", 1) else "关闭", "faint")
            sw.toggled.connect(
                lambda v, lb=state_lb: lb.setText("启用" if v else "关闭")
            )
            cl.addWidget(state_lb)
            rename_btn = QPushButton("重命名")
            rename_btn.setObjectName("chip")
            rename_btn.clicked.connect(lambda _=False, n=name: self._rename_custom_source(n))
            cl.addWidget(rename_btn)
            del_btn = QPushButton("删除")
            del_btn.setObjectName("chip")
            del_btn.clicked.connect(lambda _=False, n=name: self._delete_custom_source(n))
            cl.addWidget(del_btn)
            card.body().addWidget(SettingRow(
                name,
                "%d 条 · 关闭后不参与查词" % int(src.get("count", 0)),
                controls,
            ))
        add_cat("local", card)
        self._refresh_custom_count()

        # ---- 发音
        add_cat("dict", self._section_label("发音"))
        card = Card()
        card.body().setSpacing(0)
        card.body().addWidget(SettingRow(
            "在线真人发音（英文优先）",
            "英文优先从有道下载真人读音并缓存；断网或关闭时回退系统语音",
            self._switch("tts_online", card)))
        card.body().addWidget(hline())
        card.body().addWidget(SettingRow(
            "系统语音（中文优先 / 离线兜底）",
            "Windows 自带语音，中文直接朗读，英文在线不可用时兜底",
            self._switch("tts_system", card)))
        add_cat("dict", card)

        # ---- 数据与备份
        add_cat("system", self._section_label("数据与备份"))
        card = Card()
        card.body().setSpacing(0)
        btn_row = QWidget()
        br = QHBoxLayout(btn_row)
        br.setContentsMargins(0, 0, 0, 0)
        br.setSpacing(8)
        backup_btn = QPushButton("备份学习数据")
        backup_btn.setObjectName("primary")
        backup_btn.clicked.connect(self._backup_data)
        br.addWidget(backup_btn)
        restore_btn = QPushButton("恢复备份")
        restore_btn.setObjectName("chip")
        restore_btn.clicked.connect(self._restore_data)
        br.addWidget(restore_btn)
        card.body().addWidget(SettingRow(
            "备份与恢复",
            "备份生词、FSRS 复习状态和查询历史；不包含 API Key。恢复前会自动保留当前数据库副本。",
            btn_row,
        ))
        card.body().addWidget(hline())
        card.body().addWidget(SettingRow(
            "允许合并恢复",
            "开启后恢复时可选择「合并」：只补充缺失生词，保留当前 FSRS 进度；关闭时只能替换。",
            self._switch("merge_restore_enabled", card),
        ))
        card.body().addWidget(hline())
        card.body().addWidget(SettingRow(
            "隐私",
            "生词本、历史、设置只保存在本机，不上传。"
            "在线查词/翻译时，当前词句会发送给所选在线服务；本地离线翻译不联网。",
            QLabel("本机优先"),
        ))
        add_cat("system", card)

        # ---- 外观
        add_cat("system", self._section_label("外观"))
        card = Card()
        card.body().setSpacing(0)
        seg_host = QWidget()
        self.seg_host = seg_host
        seg = QHBoxLayout(seg_host)
        seg.setContentsMargins(0, 0, 0, 0)
        seg.setSpacing(0)
        self.theme_group = QButtonGroup(self)
        for _i, (mode, name, icon) in enumerate((
            ("system", "跟随系统", "monitor"), ("light", "浅色", "sun"), ("dark", "深色", "moon")
        )):
            b = QPushButton(name)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setProperty("seg", True)
            b.setIcon(icons.svg_icon(icon, theme["sub"], 15))
            b.setChecked(self.s.get("theme", "system") == mode)
            b.clicked.connect(lambda _=False, m=mode: self._set_theme(m))
            self.theme_group.addButton(b)
            seg.addWidget(b)
        self._seg_styles()
        card.body().addWidget(SettingRow("主题", "浅色 / 深色 / 跟随系统", seg_host))
        add_cat("system", card)
        self._build_system_and_data(lay, add_cat)
        self._apply_category_visibility()

    def _seg_styles(self):
        self.seg_host.setStyleSheet(
            f"QPushButton[seg=\"true\"] {{ background:transparent;border:1px solid {theme['border']};"
            f"padding:6px 14px;color:{theme['sub']}; }}"
            f"QPushButton[seg=\"true\"]:checked {{ background:{theme['accent']};color:#fff;border-color:{theme['accent']}; }}"
        )

    def on_theme_changed(self):
        self._seg_styles()
        self._style_cat_tabs()
        try:
            for b in self.theme_group.buttons():
                b.setIcon(icons.svg_icon(
                    {"跟随系统": "monitor", "浅色": "sun", "深色": "moon"}.get(b.text(), "sun"),
                    theme["sub"], 15))
        except Exception:
            pass

    def _style_cat_tabs(self):
        for code, b in self._cat_buttons.items():
            active = self._active_cat == code
            b.setStyleSheet(
                f"QPushButton{{border:1px solid {theme['border']};border-radius:14px;padding:5px 14px;"
                f"background:{theme['accent'] if active else theme['surface2']};"
                f"color:{theme['accentText'] if active else theme['sub']};font-size:12px;font-weight:600;}}"
                f"QPushButton:hover{{border-color:{theme['accent']};}}"
            )

    def _set_category(self, cat: str):
        self._active_cat = cat
        win = getattr(self.app, "window", None)
        if win is not None:
            win._settings_tab = cat
        self._style_cat_tabs()
        self._apply_category_visibility()

    def _apply_category_visibility(self):
        for cat, widgets in self._cat_widgets.items():
            show = self._active_cat == "all" or self._active_cat == cat
            for w in widgets:
                w.setVisible(show)

    def _secret_edit(self, key: str, placeholder: str, width: int = 300):
        host = QWidget()
        lay = QHBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        edit = QLineEdit(self.s.get(key, ""))
        edit.setPlaceholderText(placeholder)
        edit.setEchoMode(QLineEdit.Password)
        edit.setFixedWidth(width)
        edit.editingFinished.connect(lambda: self._set(key, edit.text().strip()))
        eye = QPushButton()
        eye.setObjectName("chip")
        eye.setFixedWidth(34)
        eye.setCheckable(True)
        eye.setToolTip("显示 / 隐藏")
        eye.setIcon(icons.svg_icon("eye", theme["sub"], 15))
        eye.toggled.connect(
            lambda shown: edit.setEchoMode(QLineEdit.Normal if shown else QLineEdit.Password)
        )
        lay.addWidget(edit)
        lay.addWidget(eye)
        return host, edit

    def _build_system_and_data(self, lay, add_cat=None):
        put = add_cat or (lambda _cat, w: lay.addWidget(w))
        put("system", self._section_label("启动与系统"))
        card = Card()
        card.body().setSpacing(0)
        self.autostart_switch = self._switch("autostart", card, self._autostart_changed)
        try:
            active = self.app.autostart_active()
            if self.autostart_switch.isChecked() != active:
                self.autostart_switch.blockSignals(True)
                self.autostart_switch.setChecked(active)
                self.autostart_switch.blockSignals(False)
        except Exception:
            pass
        card.body().addWidget(SettingRow(
            "开机自启", "只写入当前用户的注册表启动项（HKCU），随时可以在这里关掉", self.autostart_switch))
        card.body().addWidget(hline())
        autostart_mode = NoWheelComboBox()
        autostart_mode.addItem("仅悬浮球（托盘保留）", "ball")
        autostart_mode.addItem("显示主窗口", "window")
        mode = self.s.get("autostart_mode") or (
            "window" if self.s.get("autostart_show_window") else "ball"
        )
        autostart_mode.setCurrentIndex(max(0, autostart_mode.findData(mode)))
        autostart_mode.currentIndexChanged.connect(
            lambda: self._set("autostart_mode", autostart_mode.currentData())
        )
        card.body().addWidget(SettingRow(
            "开机自启后",
            "只显示悬浮球时，不会弹出主窗口；请确保「显示悬浮球」已开启",
            autostart_mode))
        card.body().addWidget(hline())
        update_btn = QPushButton("检查更新")
        update_btn.setObjectName("chip")
        update_btn.clicked.connect(self._check_update)
        card.body().addWidget(SettingRow(
            "版本更新", "检查 GitHub Releases；不会静默替换正在运行的程序", update_btn))
        card.body().addWidget(hline())
        card.body().addWidget(SettingRow(
            "关闭窗口时最小化到托盘", "关闭主窗口但不退出，悬浮球和划词继续工作",
            self._switch("close_to_tray", card)))
        put("system", card)

        put("system", self._section_label("数据"))
        card = Card()
        card.body().setSpacing(0)
        path_row = QWidget()
        pr = QHBoxLayout(path_row)
        pr.setContentsMargins(0, 0, 0, 0)
        self.path_lb = label(self.app.config_module.DATA_DIR, "faint")
        self.path_lb.setWordWrap(True)
        pr.addWidget(self.path_lb)
        open_btn = QPushButton("打开")
        open_btn.setObjectName("chip")
        open_btn.clicked.connect(self.app.open_data_dir)
        pr.addWidget(open_btn)
        card.body().addWidget(SettingRow("数据目录", "词典、缓存、生词本和设置都保存在这里", path_row))
        card.body().addWidget(hline())
        count, size = online.translate_cache_stats()
        self.translate_cache_lb = label(
            "%d 条 · %.1f KB" % (count, size / 1024.0), "faint"
        )
        clear_tr = QPushButton("清理")
        clear_tr.setObjectName("chip")
        clear_tr.clicked.connect(self._clear_translate_cache)
        cache_row = QWidget()
        cr = QHBoxLayout(cache_row)
        cr.setContentsMargins(0, 0, 0, 0)
        cr.setSpacing(8)
        cr.addWidget(self.translate_cache_lb)
        cr.addWidget(clear_tr)
        card.body().addWidget(SettingRow("翻译缓存", "已翻译过的句子，断网时可复用", cache_row))
        card.body().addWidget(hline())
        clear_tts = QPushButton("清理")
        clear_tts.setObjectName("chip")
        clear_tts.clicked.connect(self._clear_tts)
        card.body().addWidget(SettingRow("发音缓存", "离线保存的读音文件", clear_tts))
        card.body().addWidget(hline())
        stats = self.app.lexicon.stats()
        info = "%s 词条 · %s 中文词条 · %s 英文义项" % (
            f"{stats['words']:,}", f"{stats['cedict']:,}", f"{stats['synsets']:,}"
        )
        card.body().addWidget(SettingRow("离线词典", info, label("就绪" if stats["ready"] else "缺失", "ok" if stats["ready"] else "error")))
        put("system", card)

        lay.addWidget(label("划词词典 v%s · Python + PySide6 · 离线数据来自 ECDICT / CC-CEDICT / WordNet" % self.app.version, "faint"))
        lay.addStretch(1)

    # ------------------------------------------------------------------ helpers
    def _apply_custom_source_order(self, names):
        try:
            current = [s.get("source") for s in self.app.store.custom_sources()]
            ordered = [n for n in names if n in current]
            ordered += [n for n in current if n not in ordered]
            self.app.store.set_custom_source_order(ordered)
            QTimer.singleShot(0, self.app.window.refresh_settings)
        except Exception:
            pass

    def _apply_source_order(self, keys):
        valid = [k for k in keys if k in ("ecdict", "local", "wordnet", "collins", "youdao", "merriam")]
        if len(valid) != 6:
            return
        self._set("source_order", valid)
        self.app.window.search_page.rerender()

    def _reset_selection_defaults(self):
        for key, value in (
            ("selection_enabled", True),
            ("ball_enabled", True),
            ("selection_in_terminals", False),
            ("restore_clipboard", True),
            ("bubble_timeout_s", 8),
            ("global_hotkey", "Ctrl+Alt+Q"),
        ):
            self._set(key, value)
        QTimer.singleShot(0, self.app.window.refresh_settings)

    def _reset_bubble_defaults(self):
        for key, value in (
            ("bubble_source", "auto"),
            ("bubble_side", "right"),
            ("bubble_online_fallback", False),
            ("bubble_expand_sources", ["local", "ecdict", "wordnet"]),
            ("bubble_order", ["local", "ecdict", "wordnet", "youdao"]),
        ):
            self._set(key, value)
        QTimer.singleShot(0, self.app.window.refresh_settings)

    def _apply_preset(self, flags):
        for key, value in flags.items():
            self._set(key, value)
        QTimer.singleShot(0, self.app.window.refresh_settings)

    def _search_settings(self, text: str):
        q = (text or "").strip()
        if not q:
            return
        if self._active_cat != "all":
            self._set_category("all")
            if "all" in self._cat_buttons:
                self._cat_buttons["all"].setChecked(True)
        low = q.lower()
        for lb in self.findChildren(QLabel):
            try:
                if lb.isVisible() and low in (lb.text() or "").lower():
                    self.scroll.ensureWidgetVisible(lb, 0, 36)
                    return
            except RuntimeError:
                continue
        aliases = {
            "悬浮球": "划词与悬浮球", "划词": "划词与悬浮球",
            "小窗": "小窗", "气泡": "小窗",
            "翻译": "词典与翻译", "词典": "词典与翻译",
            "离线": "离线翻译", "模型": "离线翻译",
            "来源": "词典来源", "顺序": "显示顺序",
            "本地": "本地词典", "自启": "启动与系统",
            "启动": "启动与系统", "缓存": "数据",
            "数据": "数据", "外观": "外观",
        }
        target = aliases.get(q)
        if not target:
            for name in self.section_widgets:
                if q in name:
                    target = name
                    break
        if target:
            self._jump_to_section(target)
        else:
            QMessageBox.information(self, "搜索设置", "没有找到相关的设置区块。")

    def _jump_to_section(self, text: str):
        w = self.section_widgets.get(text)
        if w is not None:
            self.scroll.ensureWidgetVisible(w, 0, 12)

    def _section_label(self, text: str) -> QWidget:
        w = QWidget()
        self.section_widgets[text] = w
        lay = QVBoxLayout(w)
        lay.setContentsMargins(2, 10, 0, 2)
        lay.addWidget(label(text, "section"))
        return w

    def _switch(self, key: str, parent, callback=None) -> ToggleSwitch:
        sw = ToggleSwitch(parent, bool(self.s.get(key)))
        def on(v):
            self._set(key, v)
            if callback:
                callback(v)
        sw.toggled.connect(on)
        return sw

    def _refresh_custom_count(self):
        try:
            n = self.app.store.custom_count()
        except Exception:
            n = 0
        self.custom_count_lb.setText("已导入 %d 条" % n if n else "还没有导入")

    def _toggle_custom_source(self, source: str, enabled: bool):
        try:
            self.app.store.set_custom_source_enabled(source, enabled)
            page = self.app.window.search_page
            query = page.search_box.text().strip()
            if query:
                page.search(query)
        except Exception:
            pass

    def _move_custom_source(self, source: str, delta: int):
        if self.app.store.move_custom_source(source, delta):
            self._refresh_search()
            QTimer.singleShot(0, self.app.window.refresh_settings)

    def _rename_custom_source(self, source: str):
        new, ok = QInputDialog.getText(
            self, "重命名本地词典", "新的来源名称：", text=source
        )
        if not ok:
            return
        new = new.strip()
        if not new or new == source:
            return
        n = self.app.store.rename_custom_source(source, new)
        if n < 0:
            QMessageBox.warning(self, "重命名失败", "这个名称已经存在，请换一个。")
            return
        self._refresh_search()
        QTimer.singleShot(0, self.app.window.refresh_settings)

    def _delete_custom_source(self, source: str):
        if QMessageBox.question(
            self,
            "删除本地词典",
            "确定删除「%s」的全部词条吗？\n不会影响其他来源。" % source,
        ) != QMessageBox.Yes:
            return
        self.app.store.delete_custom_source(source)
        self._refresh_search()
        QTimer.singleShot(0, self.app.window.refresh_settings)

    def _refresh_search(self):
        page = self.app.window.search_page
        query = page.search_box.text().strip()
        if query:
            page.search(query)

    def _cleanup_model_dialog(self):
        dlg = getattr(self, "_model_dialog", None)
        if dlg is not None:
            dlg.close()
        self._model_dialog = None
        self._model_task = None

    def _install_high_offline(self):
        if QMessageBox.question(
            self, "Hy-MT2 高质量包",
            "Hy-MT2 高质量包约 1.1 GB，需要联网下载。\n"
            "质量更高，但 CPU 单句约 4 秒，低配置电脑不建议安装。",
        ) != QMessageBox.Yes:
            return
        dialog = QProgressDialog("正在准备 Hy-MT2 高质量包…", "取消", 0, 100, self)
        dialog.setWindowTitle("Hy-MT2 高质量包")
        dialog.setWindowModality(Qt.WindowModal)
        dialog.setMinimumDuration(0)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        dialog.setValue(0)
        task = _ModelTask(high=True)
        self._model_task = task
        self._model_dialog = dialog
        task.signals.progress.connect(
            lambda value, text: (
                dialog.setValue(value), dialog.setLabelText(text)
            ) if dialog.isVisible() else None
        )
        task.signals.failed.connect(
            lambda message: (
                self._cleanup_model_dialog(),
                QMessageBox.warning(self, "安装失败", message),
            )
        )
        task.signals.cancelled.connect(self._cleanup_model_dialog)
        task.signals.done.connect(
            lambda _pairs: (
                self._cleanup_model_dialog(),
                QMessageBox.information(self, "安装完成", "Hy-MT2 高质量包已安装。"),
                QTimer.singleShot(0, self.app.window.refresh_settings),
            )
        )
        dialog.canceled.connect(task.cancel)
        dialog.show()
        QThreadPool.globalInstance().start(task)

    def _remove_high_offline(self):
        if QMessageBox.question(
            self, "卸载 Hy-MT2 高质量包", "确定卸载 Hy-MT2 高质量包吗？标准包不受影响。"
        ) != QMessageBox.Yes:
            return
        local_translate.remove_high()
        if self.s.get("offline_model") == "high":
            self._set("offline_model", "standard")
        QTimer.singleShot(0, self.app.window.refresh_settings)

    def _install_offline(self, pairs):
        if not pairs:
            return
        dialog = QProgressDialog("正在准备离线模型…", "取消", 0, 100, self)
        dialog.setWindowTitle("离线翻译模型")
        dialog.setWindowModality(Qt.WindowModal)
        dialog.setMinimumDuration(0)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        dialog.setValue(0)
        task = _ModelTask(pairs=pairs)
        self._model_task = task
        self._model_dialog = dialog
        task.signals.progress.connect(
            lambda value, text: (
                dialog.setValue(value), dialog.setLabelText(text)
            ) if dialog.isVisible() else None
        )
        task.signals.failed.connect(
            lambda message: (
                self._cleanup_model_dialog(),
                QMessageBox.warning(self, "安装失败", message),
            )
        )
        task.signals.cancelled.connect(self._cleanup_model_dialog)
        task.signals.done.connect(
            lambda _pairs: (
                self._cleanup_model_dialog(),
                QMessageBox.information(self, "安装完成", "离线翻译模型已安装，可以断网翻译整句了。"),
                QTimer.singleShot(0, self.app.window.refresh_settings),
            )
        )
        dialog.canceled.connect(task.cancel)
        dialog.show()
        QThreadPool.globalInstance().start(task)

    def _import_offline(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "导入离线模型包", "", "模型包 (*.argosmodel *.zip);;所有文件 (*)"
        )
        if not path:
            return
        dialog = QProgressDialog("正在导入模型…", "", 0, 100, self)
        dialog.setWindowTitle("导入离线模型")
        dialog.setWindowModality(Qt.WindowModal)
        dialog.setMinimumDuration(0)
        dialog.setAutoClose(False)
        task = _ModelTask(files=[path])
        self._model_task = task
        self._model_dialog = dialog
        task.signals.progress.connect(
            lambda value, text: (
                dialog.setValue(value), dialog.setLabelText(text)
            ) if dialog.isVisible() else None
        )
        task.signals.failed.connect(
            lambda message: (
                self._cleanup_model_dialog(),
                QMessageBox.warning(self, "导入失败", message),
            )
        )
        task.signals.done.connect(
            lambda _pairs: (
                self._cleanup_model_dialog(),
                QMessageBox.information(self, "导入完成", "离线模型已安装。"),
                QTimer.singleShot(0, self.app.window.refresh_settings),
            )
        )
        dialog.show()
        QThreadPool.globalInstance().start(task)

    def _remove_offline(self, pair):
        name = "英 → 中" if pair == "en_zh" else "中 → 英"
        if QMessageBox.question(
            self, "卸载离线模型", "确定卸载「%s」吗？\n卸载后断网将无法翻译这个方向。" % name
        ) != QMessageBox.Yes:
            return
        local_translate.remove(pair)
        QTimer.singleShot(0, self.app.window.refresh_settings)

    def _import_custom(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "导入本地词典",
            "",
            "词典文件 (*.csv *.tsv *.json *.txt *.mdx);;所有文件 (*)",
        )
        if not path:
            return

        dialog = QProgressDialog("正在准备导入...", "取消", 0, 100, self)
        dialog.setWindowTitle("导入本地词典")
        dialog.setWindowModality(Qt.WindowModal)
        dialog.setMinimumDuration(0)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        dialog.setValue(0)

        signals = _CustomImportSignals(self)
        task = _CustomImportTask(path, self.app.store, friendly_source(os.path.basename(path)), signals)
        self._import_task = task
        self._import_dialog = dialog

        def on_progress(value, message):
            if dialog.isVisible():
                dialog.setValue(max(0, min(100, value)))
                dialog.setLabelText(message)

        def cleanup():
            dialog.close()
            self._import_task = None
            self._import_dialog = None

        def on_done(count, source):
            cleanup()
            self._refresh_custom_count()
            QMessageBox.information(
                self,
                "导入完成",
                "已导入 %d 条词条，只保存在本机。\n文件：%s" % (count, source),
            )
            QTimer.singleShot(0, self.app.window.refresh_settings)

        def on_failed(message):
            cleanup()
            QMessageBox.warning(self, "导入失败", message)

        def on_cancelled():
            cleanup()

        signals.progress.connect(on_progress)
        signals.done.connect(on_done)
        signals.failed.connect(on_failed)
        signals.cancelled.connect(on_cancelled)
        dialog.canceled.connect(task.cancel)
        dialog.show()
        QThreadPool.globalInstance().start(task)

    def _export_custom(self):
        default = os.path.join(
            os.path.dirname(self.app.store.path),
            "local-dict-" + time.strftime("%Y%m%d-%H%M%S") + ".json",
        )
        path, _ = QFileDialog.getSaveFileName(
            self, "导出本地词典", default, "JSON (*.json);;所有文件 (*)"
        )
        if not path:
            return
        try:
            n = self.app.store.export_custom(path)
        except Exception as exc:
            QMessageBox.warning(self, "导出失败", str(exc))
            return
        QMessageBox.information(
            self,
            "导出完成",
            "已导出 %d 条本地词条到：\n%s\n\n"
            "文件可能包含商业词典内容，请只在本机使用，不要上传。" % (n, path),
        )

    def _clear_custom(self):
        try:
            n = self.app.store.custom_count()
        except Exception:
            n = 0
        if not n:
            QMessageBox.information(self, "本地词典", "还没有导入词条。")
            return
        if QMessageBox.question(
            self,
            "清空本地词典",
            "确定删除本机导入的 %d 条词条吗？\n不会影响 ECDICT / WordNet / CC-CEDICT。" % n,
        ) != QMessageBox.Yes:
            return
        self.app.store.clear_custom()
        self._refresh_custom_count()
        QMessageBox.information(self, "已清空", "本机导入的词条已删除。")
        QTimer.singleShot(0, self.app.window.refresh_settings)

    def _backup_data(self):
        default = os.path.join(
            os.path.dirname(self.app.store.path),
            "backup-" + time.strftime("%Y%m%d-%H%M%S") + ".json",
        )
        path, _ = QFileDialog.getSaveFileName(self, "备份学习数据", default, "JSON 备份 (*.json)")
        if not path:
            return
        try:
            counts = self.app.store.export_backup(path)
        except Exception as exc:
            QMessageBox.warning(self, "备份失败", str(exc))
            return
        QMessageBox.information(
            self, "备份完成",
            "已备份 %d 个生词、%d 条历史记录。\n\n%s" % (counts["words"], counts["history"], path),
        )

    def _restore_data(self):
        path, _ = QFileDialog.getOpenFileName(self, "恢复备份", os.path.dirname(self.app.store.path), "JSON 备份 (*.json)")
        if not path:
            return
        try:
            info = self.app.store.inspect_backup(path)
        except Exception as exc:
            QMessageBox.warning(self, "恢复失败", "备份未通过校验或无法读取：\n%s" % exc)
            return
        summary = (
            "备份包含 %d 个生词、%d 条历史记录。\n"
            "当前已有 %d 个同名生词，可新增 %d 个。\n\n"
            "恢复前会自动保留当前数据库副本。"
            % (info["words"], info["history"], info["overlap"], info["new_words"])
        )
        mode = "replace"
        if self.s.get("merge_restore_enabled", False):
            box = QMessageBox(self)
            box.setWindowTitle("恢复备份")
            box.setText(summary)
            box.setInformativeText("请选择恢复方式：")
            replace_btn = box.addButton("替换恢复", QMessageBox.AcceptRole)
            merge_btn = box.addButton("合并恢复", QMessageBox.ActionRole)
            box.addButton("取消", QMessageBox.RejectRole)
            box.exec()
            clicked = box.clickedButton()
            if clicked is replace_btn:
                mode = "replace"
            elif clicked is merge_btn:
                mode = "merge"
            else:
                return
        else:
            if QMessageBox.question(
                self, "恢复备份",
                summary + "\n\n当前未开启「允许合并恢复」，将替换当前生词本和历史。确定继续吗？",
            ) != QMessageBox.Yes:
                return
        try:
            counts = self.app.store.import_backup(path, mode=mode)
        except Exception as exc:
            QMessageBox.warning(self, "恢复失败", "备份未通过校验或无法读取：\n%s" % exc)
            return
        self.app.window.wordbook_page.refresh()
        self.app.window.history_page.refresh()
        self.app.update_ball_badge()
        if mode == "merge":
            text = "已合并：新增 %d 个生词、%d 条历史记录；同名生词保留当前进度。" % (
                counts["added_words"], counts["added_history"])
        else:
            text = "已替换：恢复 %d 个生词、%d 条历史记录。" % (counts["words"], counts["history"])
        QMessageBox.information(self, "恢复完成", text)

    def _toggle_bubble_expand_source(self, key: str, enabled: bool):
        selected = self.s.get("bubble_expand_sources")
        if not isinstance(selected, list):
            selected = ["local", "ecdict", "wordnet"]
        selected = [k for k in selected if k != key]
        if enabled:
            selected.append(key)
        self._set("bubble_expand_sources", selected)

    def _reset_source_order(self):
        defaults = ["ecdict", "local", "wordnet", "collins", "youdao", "merriam"]
        self._set("source_order", defaults)
        self._set("right_order", ["rel_words", "phrs", "web", "forms", "synonyms", "frequency"])
        self._set("bubble_order", ["local", "ecdict", "wordnet", "youdao"])
        self.app.window.search_page.rerender()
        QTimer.singleShot(0, self.app.window.refresh_settings)

    def _move_bubble_order(self, key: str, delta: int):
        defaults = ["local", "ecdict", "wordnet", "youdao"]
        order = [k for k in (self.s.get("bubble_order") or []) if k in defaults]
        for k in defaults:
            if k not in order:
                order.append(k)
        if key not in order:
            return
        i = order.index(key)
        j = max(0, min(len(order) - 1, i + delta))
        if i == j:
            return
        order[i], order[j] = order[j], order[i]
        self._set("bubble_order", order)
        QTimer.singleShot(0, self.app.window.refresh_settings)

    def _move_right_order(self, key: str, delta: int):
        defaults = ["rel_words", "phrs", "web", "forms", "synonyms", "frequency"]
        order = [k for k in (self.s.get("right_order") or []) if k in defaults]
        for k in defaults:
            if k not in order:
                order.append(k)
        if key not in order:
            return
        i = order.index(key)
        j = max(0, min(len(order) - 1, i + delta))
        if i == j:
            return
        order[i], order[j] = order[j], order[i]
        self._set("right_order", order)
        self.app.window.search_page.rerender()
        QTimer.singleShot(0, self.app.window.refresh_settings)

    def _move_source_order(self, key: str, delta: int):
        defaults = ["ecdict", "local", "wordnet", "collins", "youdao", "merriam"]
        order = [k for k in (self.s.get("source_order") or []) if k in defaults]
        for k in defaults:
            if k not in order:
                order.append(k)
        if key not in order:
            return
        i = order.index(key)
        j = max(0, min(len(order) - 1, i + delta))
        if i == j:
            return
        order[i], order[j] = order[j], order[i]
        self._set("source_order", order)
        self.app.window.search_page.rerender()
        QTimer.singleShot(0, self.app.window.refresh_settings)

    def _set(self, key: str, value):
        self.app.set_setting(key, value)
        self.s = self.app.settings

    def _set_theme(self, mode: str):
        self._set("theme", mode)

    def _provider_changed(self, idx: int):
        code = self.sender().itemData(idx)
        self._set("translate_provider", code)
        self.key_row.setVisible(code == "deepl")

    def _check_update(self):
        if getattr(self, "_update_task", None) is not None:
            return
        dlg = QProgressDialog("正在检查更新…", "", 0, 0, self)
        dlg.setWindowTitle("检查更新")
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.setCancelButton(None)
        dlg.show()
        signals = _UpdateSignals(self)
        task = _UpdateJob("check", "", signals)
        self._update_task = task
        self._update_dialog = dlg

        def finish():
            dlg.close()
            self._update_task = None
            self._update_dialog = None

        def on_checked(info):
            finish()
            latest = (info.get("tag") or "").strip()
            current = self.app.version
            def key(v):
                return tuple(int(x) for x in v.split(".") if x.isdigit())
            if not latest or key(latest) <= key(current):
                QMessageBox.information(self, "检查更新", "当前已是最新版本：v%s" % current)
                return
            box = QMessageBox(self)
            box.setWindowTitle("发现新版本")
            body = (info.get("body") or "").strip()
            if len(body) > 900:
                body = body[:900] + "…"
            box.setText("发现新版本 v%s\n当前版本 v%s" % (latest, current))
            box.setInformativeText(body)
            auto = box.addButton("自动更新", QMessageBox.AcceptRole)
            manual = box.addButton("手动下载", QMessageBox.ActionRole)
            skip = box.addButton("放弃本次更新", QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is manual:
                QDesktopServices.openUrl(QUrl(info.get("url") or ""))
            elif box.clickedButton() is auto:
                self._start_update_download(info)
            elif box.clickedButton() is skip:
                pass

        def on_failed(message):
            finish()
            QMessageBox.warning(self, "检查更新失败", message)

        signals.checked.connect(on_checked)
        signals.failed.connect(on_failed)
        QThreadPool.globalInstance().start(task)

    def _start_update_download(self, info):
        url = info.get("setup_url") or ""
        if not url:
            QDesktopServices.openUrl(QUrl(info.get("url") or ""))
            return
        name = url.rsplit("/", 1)[-1] or "LexiDictionary-Setup.exe"
        dlg = QProgressDialog("正在下载安装包…", "取消", 0, 100, self)
        dlg.setWindowTitle("自动更新")
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        dlg.show()
        signals = _UpdateSignals(self)
        task = _UpdateJob("download", url, signals, name)
        self._update_task = task
        self._update_dialog = dlg

        def finish():
            dlg.close()
            self._update_task = None
            self._update_dialog = None

        def on_progress(value, message):
            if dlg.isVisible():
                dlg.setValue(value)
                dlg.setLabelText(message)

        def on_done(path):
            finish()
            QMessageBox.information(
                self, "下载完成",
                "安装包已下载到：\n%s\n\n即将打开安装程序。" % path,
            )
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

        def on_failed(message):
            finish()
            QMessageBox.warning(self, "自动更新失败", message + "\n请改用手动下载。")

        signals.progress.connect(on_progress)
        signals.downloaded.connect(on_done)
        signals.failed.connect(on_failed)
        signals.cancelled.connect(finish)
        dlg.canceled.connect(task.cancel)
        QThreadPool.globalInstance().start(task)

    def _autostart_changed(self, on: bool):
        ok, msg = self.app.set_autostart(on)
        if not ok:
            self.autostart_switch.blockSignals(True)
            self.autostart_switch.setChecked(not on)
            self.autostart_switch.blockSignals(False)
            QMessageBox.warning(self, "开机自启", msg)

    def _clear_translate_cache(self):
        count, size = online.translate_cache_stats()
        if count <= 0:
            QMessageBox.information(self, "翻译缓存", "翻译缓存已经是空的。")
            return
        if QMessageBox.question(
            self, "清理翻译缓存",
            "确定删除 %d 条翻译缓存吗？\n只影响断网复用，不影响生词本和本地词典。" % count,
        ) != QMessageBox.Yes:
            return
        online.clear_translate_cache()
        self.translate_cache_lb.setText("0 条 · 0.0 KB")
        QMessageBox.information(self, "清理完成", "已清理翻译缓存。")

    def _clear_tts(self):
        n = self.app.clear_tts_cache()
        QMessageBox.information(self, "清理完成", "已删除 %d 个发音缓存文件。" % n)

    def _test_translate(self):
        result = self.app.test_translate()
        QMessageBox.information(self, "翻译测试", result)
