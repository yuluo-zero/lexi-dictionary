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

        self.assertEqual(config.VERSION, "1.7.2")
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


if __name__ == "__main__":
    unittest.main()
