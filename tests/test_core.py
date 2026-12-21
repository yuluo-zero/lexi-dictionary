# -*- coding: utf-8 -*-
"""Core unit & smoke tests for LexiDictionary v1.7.1."""
from __future__ import annotations

import importlib
import os
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


class ConfigTests(unittest.TestCase):
    def test_defaults_and_roundtrip(self):
        from app import config

        self.assertEqual(config.VERSION, "1.7.3")
        for key in ("offline_model", "offline_enabled_en_zh", "offline_enabled_zh_en"):
            self.assertIn(key, config.DEFAULTS)

        with tempfile.TemporaryDirectory() as tmp:
            old_data = config.DATA_DIR
            old_dict = config.DICT_DIR
            old_cache = config.CACHE_DIR
            old_tts = config.TTS_CACHE
            old_log = config.LOG_DIR
            old_settings = config.SETTINGS_FILE
            try:
                config.DATA_DIR = tmp
                config.DICT_DIR = os.path.join(tmp, "dict")
                config.CACHE_DIR = os.path.join(tmp, "cache")
                config.TTS_CACHE = os.path.join(config.CACHE_DIR, "tts")
                config.LOG_DIR = os.path.join(tmp, "logs")
                config.SETTINGS_FILE = os.path.join(tmp, "settings.json")

                s = dict(config.DEFAULTS)
                s["offline_model"] = "high"
                s["offline_enabled_en_zh"] = False
                s["translate_key"] = "secret-deepl-key-123"
                config.save_settings(s)

                loaded = config.load_settings()
                self.assertEqual(loaded["offline_model"], "high")
                self.assertFalse(loaded["offline_enabled_en_zh"])
                self.assertTrue(loaded["offline_enabled_zh_en"])
                self.assertEqual(loaded["translate_key"], "secret-deepl-key-123")
            finally:
                config.DATA_DIR = old_data
                config.DICT_DIR = old_dict
                config.CACHE_DIR = old_cache
                config.TTS_CACHE = old_tts
                config.LOG_DIR = old_log
                config.SETTINGS_FILE = old_settings


class LocalTranslateTests(unittest.TestCase):
    def test_validate_gguf_and_install_move_and_remove(self):
        from app import local_translate

        with tempfile.TemporaryDirectory() as tmp:
            old_root = local_translate.MODEL_ROOT
            old_high = local_translate._HIGH_DIR
            try:
                local_translate.MODEL_ROOT = tmp
                local_translate._HIGH_DIR = os.path.join(tmp, "hy_mt2")

                ok, free = local_translate.check_disk_space(1024, tmp)
                self.assertTrue(ok)
                self.assertGreater(free, 0)

                bad = os.path.join(tmp, "bad.gguf")
                with open(bad, "wb") as f:
                    f.write(b"NOTG" + b"\x00" * 100)
                self.assertFalse(local_translate.validate_gguf(bad))
                with self.assertRaises(ValueError):
                    local_translate.install_high_model(bad)

                good = os.path.join(tmp, "good.gguf")
                with open(good, "wb") as f:
                    f.write(b"GGUF" + b"\x00" * (1024 * 1024 + 16))
                self.assertTrue(local_translate.validate_gguf(good))

                local_translate.install_high_model(good, move=True)
                self.assertFalse(os.path.exists(good))
                target_model = os.path.join(local_translate._HIGH_DIR, local_translate._HIGH_MODEL)
                self.assertTrue(os.path.isfile(target_model))

                # Build a minimal llama runtime zip and install it atomically.
                rt_zip = os.path.join(tmp, "rt.zip")
                with zipfile.ZipFile(rt_zip, "w") as zf:
                    zf.writestr("bin/llama-completion.exe", b"MZ")
                local_translate.install_high_runtime(rt_zip)
                self.assertTrue(local_translate.high_installed())

                local_translate.remove_high()
                self.assertFalse(local_translate.high_installed())
            finally:
                local_translate.MODEL_ROOT = old_root
                local_translate._HIGH_DIR = old_high

    def test_install_archive_atomic_swap(self):
        from app import local_translate

        with tempfile.TemporaryDirectory() as tmp:
            old_root = local_translate.MODEL_ROOT
            try:
                local_translate.MODEL_ROOT = tmp
                pkg = os.path.join(tmp, "en_zh.argosmodel")
                with zipfile.ZipFile(pkg, "w") as zf:
                    zf.writestr("pkg/metadata.json", '{"from_code":"en","to_code":"zh","package_version":"1.9"}')
                    zf.writestr("pkg/sentencepiece.model", b"sp")
                    zf.writestr("pkg/model/model.bin", b"bin")
                pair = local_translate.install_archive(pkg)
                self.assertEqual(pair, "en_zh")
                self.assertTrue(local_translate.installed("en_zh"))
            finally:
                local_translate.MODEL_ROOT = old_root


class OnlineCacheTests(unittest.TestCase):
    def test_provider_name_and_cache_isolation(self):
        from app import online

        self.assertNotIn("Haidass", online.provider_name("local-high"))
        self.assertIn("Hy-MT2", online.provider_name("local-high"))

        with tempfile.TemporaryDirectory() as tmp:
            old_cache_file = online.TRANSLATE_CACHE_FILE
            try:
                online.TRANSLATE_CACHE_FILE = os.path.join(tmp, "translations.json")
                online.clear_translate_cache()

                def fake_local(text, settings=None):
                    mode = (settings or {}).get("offline_model", "standard")
                    return {
                        "source": text,
                        "text": f"[{mode}] {text}",
                        "src": "en",
                        "tgt": "zh",
                        "provider": "local-high" if mode == "high" else "local",
                        "error": "",
                        "cached": False,
                    }

                with mock.patch("app.local_translate.translate", side_effect=fake_local):
                    r1 = online.translate("Hello", {"translate_provider": "local", "offline_model": "standard"})
                    r2 = online.translate("Hello", {"translate_provider": "local", "offline_model": "high"})
                    self.assertEqual(r1["text"], "[standard] Hello")
                    self.assertEqual(r2["text"], "[high] Hello")
                    r2_cached = online.translate("Hello", {"translate_provider": "local", "offline_model": "high"})
                    self.assertTrue(r2_cached["cached"])
                    self.assertEqual(r2_cached["text"], "[high] Hello")
            finally:
                online.clear_translate_cache()
                online.TRANSLATE_CACHE_FILE = old_cache_file


class StoreTests(unittest.TestCase):
    def test_wal_and_history_trim(self):
        from app import config
        from app.store import Store

        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "user.db")
            st = Store(db_path)
            try:
                mode = st.con.execute("PRAGMA journal_mode").fetchone()[0]
                self.assertEqual(str(mode).lower(), "wal")
                with mock.patch.object(config, "load_settings", side_effect=AssertionError("should not read disk")):
                    for i in range(5):
                        st.add_history(f"word{i}", "en", "brief", max_history=3)
                rows = st.history(10)
                self.assertEqual(len(rows), 3)
            finally:
                st.con.close()


class PagesSplitSmokeTests(unittest.TestCase):
    def test_pages_imports_and_settings_ui(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication, QPushButton
        from app import config
        from app.store import Store
        from app.lexicon import Lexicon
        from app.search import SearchEngine
        from app.ui import pages

        for attr in ("SearchPage", "WordbookPage", "HistoryPage", "SettingsPage", "_ModelTask"):
            self.assertTrue(hasattr(pages, attr), f"Missing {attr} in pages.py")

        qapp = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            st = Store(os.path.join(tmp, "user.db"))
            lex = Lexicon(tmp)
            eng = SearchEngine(lex, lambda: dict(config.DEFAULTS), store=st)

            class DummyApp:
                version = config.VERSION
                config_module = config
                settings = dict(config.DEFAULTS)
                store = st
                lexicon = lex
                engine = eng
                wordbook_changed = mock.MagicMock()

                def autostart_active(self):
                    return False

                def set_setting(self, k, v, save=True):
                    self.settings[k] = v

                def lookup_word(self, w):
                    pass

                def note_lookup(self, r):
                    pass

                def update_ball_badge(self):
                    pass

                def provider_label(self, code=None):
                    return code or "mymemory"

                def open_data_dir(self):
                    pass

                def clear_tts_cache(self):
                    return 0

                def test_translate(self):
                    return "ok"

                def set_autostart(self, on):
                    return True, ""

            app = DummyApp()
            try:
                sp = pages.SearchPage(app)
                wp = pages.WordbookPage(app)
                hp = pages.HistoryPage(app)
                setp = pages.SettingsPage(app)

                test_btns = [b for b in setp.findChildren(QPushButton) if b.text() == "测试"]
                self.assertEqual(len(test_btns), 1)
                for w in (sp, wp, hp, setp):
                    w.close()
                qapp.processEvents()
            finally:
                st.con.close()


class SelectionClipboardTests(unittest.TestCase):
    def test_unrestorable_clipboard_rules_and_ignore_exes(self):
        from app import selection

        self.assertIn("explorer.exe", selection.IGNORE_EXES)

        # Office rich text (text + metafile) -> restorable (False)
        with mock.patch.object(
            selection, "clipboard_formats",
            return_value=[selection.CF_UNICODETEXT, selection.CF_METAFILEPICT, selection.CF_ENHMETAFILE],
        ):
            self.assertFalse(selection.has_unrestorable_clipboard())

        # Screenshot / WeChat image with CF_HDROP + CF_BITMAP + CF_DIB -> restorable (False)
        with mock.patch.object(
            selection, "clipboard_formats",
            return_value=[selection.CF_BITMAP, selection.CF_HDROP, selection.CF_DIB, selection.CF_DIBV5],
        ):
            self.assertFalse(selection.has_unrestorable_clipboard())

        # File copy (CF_HDROP) -> restorable (False)
        with mock.patch.object(selection, "clipboard_formats", return_value=[selection.CF_HDROP]):
            self.assertFalse(selection.has_unrestorable_clipboard())

        # Pure metafile (no text, no image, no HDROP) -> unrestorable (True)
        with mock.patch.object(selection, "clipboard_formats", return_value=[selection.CF_METAFILEPICT]):
            self.assertTrue(selection.has_unrestorable_clipboard())
        with mock.patch.object(selection, "clipboard_formats", return_value=[selection.CF_ENHMETAFILE]):
            self.assertTrue(selection.has_unrestorable_clipboard())

        # Busy clipboard (None) -> True
        with mock.patch.object(selection, "clipboard_formats", return_value=None):
            self.assertTrue(selection.has_unrestorable_clipboard())


class WordFamilyTests(unittest.TestCase):
    def test_morphology_and_lexicon_word_family(self):
        import sqlite3
        from app.lexicon import Lexicon

        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "ecdict.db")
            con = sqlite3.connect(db_path)
            con.execute(
                "CREATE TABLE words (word TEXT, lword TEXT, phonetic TEXT, definition TEXT, "
                "translation TEXT, tag TEXT, collins INTEGER, oxford INTEGER, bnc INTEGER, "
                "frq INTEGER, exchange TEXT, audio TEXT)"
            )
            con.execute("CREATE TABLE forms (form TEXT, base TEXT)")
            rows = [
                ("create", "create", "", "", "v. 创造", "zk gk", 4, 1, 500, 400, "", ""),
                ("creative", "creative", "", "", "adj. 创造性的", "gk cet4", 3, 1, 1200, 1000, "", ""),
                ("creatively", "creatively", "", "", "adv. 创造性地", "", 1, 0, 5000, 4500, "", ""),
                ("creation", "creation", "", "", "n. 创造；作品", "cet4", 3, 1, 900, 850, "", ""),
                ("uncreative", "uncreative", "", "", "adj. 缺乏创造力的", "", 1, 0, 9000, 8000, "", ""),
                ("recreate", "recreate", "", "", "v. 再创造", "", 2, 0, 6000, 5500, "", ""),
                ("creatixyz", "creatixyz", "", "", "n. 垃圾词", "", 0, 0, 0, 0, "", ""),
                ("predict", "predict", "", "", "v. 预测", "gk cet4", 3, 1, 1500, 1400, "", ""),
                ("prediction", "prediction", "", "", "n. 预测", "cet4", 3, 1, 1800, 1700, "", ""),
                ("act", "act", "", "", "v. 行动", "zk gk", 5, 1, 300, 250, "", ""),
                ("action", "action", "", "", "n. 行动", "zk gk", 5, 1, 200, 180, "", ""),
                ("comfort", "comfort", "", "", "n. 舒适", "gk cet4", 4, 1, 1100, 1050, "", ""),
                ("comfortable", "comfortable", "", "", "adj. 舒适的", "zk gk", 4, 1, 1300, 1200, "", ""),
                ("comfortably", "comfortably", "", "", "adv. 舒适地", "", 2, 0, 6000, 5500, "", ""),
                ("possible", "possible", "", "", "adj. 可能的", "zk gk", 5, 1, 350, 320, "", ""),
                ("posse", "posse", "", "", "n. 民团", "", 0, 0, 22000, 21000, "", ""),
                ("repair", "repair", "", "", "v. 修理", "zk gk", 3, 1, 2000, 1900, "", ""),
                ("pair", "pair", "", "", "n. 一对", "zk gk", 4, 1, 900, 850, "", ""),
            ]
            con.executemany("INSERT INTO words VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows)
            con.commit()
            con.close()

            lex = Lexicon(tmp)
            try:
                fam = lex.lookup_word_family("creative", limit=20)
                self.assertIsNotNone(fam)
                self.assertEqual(fam["stem"], "create")
                words = {item["word"].lower(): item for item in fam["items"]}
                self.assertIn("create", words)
                self.assertEqual(words["create"]["kind"], "root")
                self.assertIn("creation", words)
                self.assertIn("creatively", words)
                self.assertIn("uncreative", words)
                self.assertIn("recreate", words)
                self.assertNotIn("creatixyz", words)

                pred = {item["word"].lower(): item for item in lex.lookup_word_family("predict", 20)["items"]}
                self.assertIn("prediction", pred)
                act = {item["word"].lower(): item for item in lex.lookup_word_family("act", 20)["items"]}
                self.assertIn("action", act)

                comf = {item["word"].lower(): item for item in lex.lookup_word_family("comfortable", 20)["items"]}
                self.assertIn("comfortably", comf)
                self.assertIn("-ly", comf["comfortably"]["relation"])
                self.assertNotIn("-y", comf["comfortably"]["relation"])

                poss_fam = lex.lookup_word_family("possible", 20)
                poss_words = {item["word"].lower() for item in poss_fam["items"]} if poss_fam else set()
                self.assertNotIn("posse", poss_words)

                rep_fam = lex.lookup_word_family("repair", 20)
                rep_words = {item["word"].lower() for item in rep_fam["items"]} if rep_fam else set()
                self.assertNotIn("pair", rep_words)
            finally:
                if lex.ecdict:
                    lex.ecdict.close()

    def test_youdao_rel_word_parsing(self):
        from app import online

        fake_json = {
            "ec": {"word": [{"usphone": "kriˈeɪt", "trs": [{"tr": [{"l": {"i": ["vt. 创造"]}}]}]}]},
            "rel_word": {
                "word": "create",
                "stem": "create",
                "rels": [
                    {"rel": {"pos": "adj.", "words": [{"word": "creative", "tran": " 创造性的"}]}},
                    {"rel": {"pos": "n.", "words": [{"word": "creation", "tran": " 创造"}]}},
                ],
            },
        }
        with mock.patch.object(online, "http_json", return_value=fake_json):
            res = online.youdao_lookup("create_rel_test_word")
        self.assertIsNotNone(res)
        self.assertEqual(res["rel_stem"], "create")
        self.assertEqual(len(res["rel_words"]), 2)
        self.assertEqual(res["rel_words"][0]["word"], "creative")


class BallWordbookHotkeyTests(unittest.TestCase):
    def test_ball_exact_badge_and_paint(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtGui import QImage
        from PySide6.QtWidgets import QApplication
        from app.ui.ball import FloatingBall

        _ = QApplication.instance() or QApplication([])
        ball = FloatingBall()
        try:
            for count, expected in ((128, "128"), (1024, "1024")):
                ball.set_badge(count)
                self.assertIn(expected, ball.toolTip())
                img = QImage(ball.size(), QImage.Format_ARGB32)
                ball.render(img)
        finally:
            ball.close()

    def test_store_notes_status_and_wordbook_ui(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        import time as _time
        from PySide6.QtWidgets import QApplication
        from app import config
        from app.store import Store
        from app.ui.wordbook_page import WordbookPage

        _ = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            st = Store(os.path.join(tmp, "user.db"))
            try:
                st.add_word("serendipity", "ˌserənˈdɪpəti", "意外发现珍奇事物的本领")
                st.update_word_note("serendipity", "记住词根 seren-")
                rows = st.words()
                self.assertEqual(rows[0]["note"], "记住词根 seren-")
                self.assertEqual(Store.word_status(rows[0], now=_time.time() + 10), "due")
                self.assertEqual(Store.word_status({"fsrs_state": 2, "stability": 30, "due": 9999999999}), "mastered")
                self.assertEqual(Store.word_status({"fsrs_state": 2, "stability": 30, "due": 1}, now=100), "due")

                class MiniApp:
                    store = st
                    settings = dict(config.DEFAULTS)
                    wordbook_changed = mock.MagicMock()

                    def update_ball_badge(self):
                        pass

                    def lookup_word(self, _w):
                        pass

                wp = WordbookPage(MiniApp())
                try:
                    wp.show()
                    self.assertTrue(all(not sc.isEnabled() for sc in wp._review_shortcuts))
                    wp._set_filter("due")
                    self.assertIn("待复习 (1)", wp._filter_btns["due"].text())
                    wp.start_review()
                    self.assertTrue(wp.review_mode)
                    self.assertTrue(all(sc.isEnabled() for sc in wp._review_shortcuts))
                    wp._reveal_review()
                    self.assertTrue(wp.review_revealed)
                    wp.refresh()
                    self.assertTrue(wp.review_mode)
                    self.assertTrue(wp.filter_bar.isHidden())
                    wp.end_review()
                    self.assertTrue(all(not sc.isEnabled() for sc in wp._review_shortcuts))
                finally:
                    wp.close()
            finally:
                st.con.close()

    def test_parse_hotkey(self):
        from app import hotkey

        self.assertIsNone(hotkey.parse_hotkey(""))
        self.assertIsNone(hotkey.parse_hotkey("关闭"))
        self.assertIsNone(hotkey.parse_hotkey("Q"))
        mods_vk = hotkey.parse_hotkey("Ctrl+Alt+Q")
        self.assertIsNotNone(mods_vk)
        self.assertEqual(mods_vk[1], ord("Q"))
        self.assertEqual(hotkey.parse_hotkey("Ctrl+Alt+Space")[1], 0x20)


if __name__ == "__main__":
    unittest.main()
