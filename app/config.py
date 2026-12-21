# -*- coding: utf-8 -*-
"""Paths, settings and small shared helpers."""
from __future__ import annotations

import base64
import ctypes
import json
import logging
import os
import sys
import tempfile
import threading

APP_NAME = "划词词典"
APP_EN = "Lexi"
VERSION = "1.7.3"

_log = logging.getLogger(__name__)
_SECRET_KEYS = ("translate_key", "mw_collegiate_key", "mw_learners_key")


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_byte))]


if sys.platform == "win32":
    try:
        _crypt32 = ctypes.windll.crypt32
        _kernel32 = ctypes.windll.kernel32
        _crypt32.CryptProtectData.argtypes = [
            ctypes.POINTER(_DataBlob), ctypes.c_wchar_p, ctypes.POINTER(_DataBlob),
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(_DataBlob),
        ]
        _crypt32.CryptProtectData.restype = ctypes.c_int
        _crypt32.CryptUnprotectData.argtypes = [
            ctypes.POINTER(_DataBlob), ctypes.c_void_p, ctypes.POINTER(_DataBlob),
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(_DataBlob),
        ]
        _crypt32.CryptUnprotectData.restype = ctypes.c_int
        _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        _kernel32.LocalFree.restype = ctypes.c_void_p
    except Exception:
        pass


def _protect_text(text: str) -> str:
    """Encrypt a secret with Windows DPAPI; returns dpapi:<base64>."""
    if not text:
        return ""
    if sys.platform != "win32":
        return text
    try:
        raw = text.encode("utf-8")
        buf = ctypes.create_string_buffer(raw)
        in_blob = _DataBlob(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte)))
        out_blob = _DataBlob()
        if not ctypes.windll.crypt32.CryptProtectData(
            ctypes.byref(in_blob), None, None, None, None, 1, ctypes.byref(out_blob)
        ):
            _log.warning("CryptProtectData failed; secret not encrypted")
            return text
        try:
            data = ctypes.string_at(out_blob.pbData, out_blob.cbData)
            return "dpapi:" + base64.b64encode(data).decode("ascii")
        finally:
            ctypes.windll.kernel32.LocalFree(out_blob.pbData)
    except Exception as exc:
        _log.warning("DPAPI protect failed: %s", exc)
        return text


def _unprotect_text(text: str) -> str:
    if not text or not text.startswith("dpapi:"):
        return text
    try:
        raw = base64.b64decode(text[6:])
        buf = ctypes.create_string_buffer(raw)
        in_blob = _DataBlob(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte)))
        out_blob = _DataBlob()
        if not ctypes.windll.crypt32.CryptUnprotectData(
            ctypes.byref(in_blob), None, None, None, None, 1, ctypes.byref(out_blob)
        ):
            return ""
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData).decode("utf-8")
        finally:
            ctypes.windll.kernel32.LocalFree(out_blob.pbData)
    except Exception:
        return ""


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_root() -> str:
    """Folder that holds the exe (portable install root)."""
    env = os.environ.get("LEXI_HOME")
    if env:
        return os.path.abspath(env)
    if is_frozen():
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


ROOT = app_root()
DATA_DIR = os.path.join(ROOT, "data")
DICT_DIR = os.path.join(DATA_DIR, "dict")
CACHE_DIR = os.path.join(DATA_DIR, "cache")
TTS_CACHE = os.path.join(CACHE_DIR, "tts")
LOG_DIR = os.path.join(DATA_DIR, "logs")
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")
USER_DB = os.path.join(DATA_DIR, "user.db")


def ensure_dirs():
    for d in (DATA_DIR, DICT_DIR, CACHE_DIR, TTS_CACHE, LOG_DIR):
        os.makedirs(d, exist_ok=True)


def resource_path(*parts) -> str:
    base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, *parts)


DEFAULTS = {
    # appearance
    "theme": "system",              # system | light | dark
    "font_scale": 1.0,
    "language": "zh",
    # floating ball
    "ball_enabled": True,
    "ball_pos": None,               # [x, y] top-left (expanded position)
    "ball_docked": False,
    "ball_side": "right",
    "ball_y": None,
    "ball_opacity": 1.0,
    # selection lookup
    "selection_enabled": True,
    "selection_delay_ms": 90,
    "restore_clipboard": True,
    "selection_in_terminals": False,
    "bubble_timeout_s": 8,
    "bubble_side": "right",          # right / left / above / below
    "bubble_source": "auto",         # auto / local / ecdict / wordnet / youdao
    "bubble_online_fallback": False,
    "bubble_expand_sources": ["local", "ecdict", "wordnet"],
    "bubble_order": ["local", "ecdict", "wordnet", "youdao"],
    "bubble_enabled": True,
    # dictionaries
    "cn_en": True,                  # 中英互译
    "en_en": True,                  # 英英互译
    "online_dict": True,
    "offline_first": True,
    "online_first": True,           # 有网时优先用在线释义
    "full_content": False,          # 完整模式：不截断释义/例句
    "parallel_sources": False,      # 「全部」并列显示所有来源
    "source_order": ["ecdict", "local", "wordnet", "collins", "youdao", "merriam"],
    "right_fixed": False,           # 右侧辅助栏固定，不跟随左侧滚动
    "linked_scroll": False,         # 左右联动；一方到底后另一方继续
    "right_transparent": True,      # 右侧栏透明画风
    "right_order": ["rel_words", "phrs", "web", "forms", "synonyms", "frequency"],
    "fulltext_enabled": False,      # 全文搜索（默认关闭）
    "global_hotkey": "Ctrl+Alt+Q",  # 全局呼出快捷搜索
    "mw_collegiate_key": "",
    "mw_learners_key": "",
    "mw_variant": "collegiate",     # collegiate / learners
    "merge_restore_enabled": False, # 恢复备份时允许合并
    "source_ecdict": True,          # 英汉 ECDICT
    "source_cedict": True,          # 中英 CC-CEDICT
    "source_wordnet": True,         # 英英 WordNet
    "source_youdao": True,          # 在线释义/例句
    "source_datamuse": True,        # 在线同义词
    "target_exam": "",              # zk/gk/cet4/cet6/ky/toefl/ielts/gre
    # translation
    "translate_provider": "mymemory",   # mymemory | google | deepl | local
    "translate_key": "",
    "deepl_endpoint": "https://api-free.deepl.com/v2/translate",
    "offline_model": "standard",        # standard | high
    "offline_enabled_en_zh": True,
    "offline_enabled_zh_en": True,
    # pronunciation
    "tts_online": True,
    "tts_system": True,
    "tts_accent": "us",             # us | uk
    # system
    "autostart": False,
    "autostart_mode": "ball",
    "autostart_show_window": False,
    "close_to_tray": True,
    "history_enabled": True,
    "max_history": 800,
    "first_run": True,
    "window_geometry": None,
}


def load_settings() -> dict:
    data = dict(DEFAULTS)
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8-sig") as f:
            saved = json.load(f)
        if isinstance(saved, dict):
            for k, v in saved.items():
                if k in DEFAULTS:
                    data[k] = v
        for key in _SECRET_KEYS:
            if isinstance(data.get(key), str) and data[key].startswith("dpapi:"):
                data[key] = _unprotect_text(data[key])
    except FileNotFoundError:
        pass
    except Exception:
        pass
    return data


def save_settings(settings: dict):
    ensure_dirs()
    stored = dict(settings)
    for key in _SECRET_KEYS:
        value = stored.get(key)
        if isinstance(value, str) and value and not value.startswith("dpapi:"):
            stored[key] = _protect_text(value)
    fd, tmp = tempfile.mkstemp(dir=DATA_DIR, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(stored, f, ensure_ascii=False, indent=2)
        os.replace(tmp, SETTINGS_FILE)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def exe_path() -> str:
    return os.path.abspath(sys.executable) if is_frozen() else ""


def startup_command() -> str:
    if is_frozen():
        return '"%s" --autostart' % os.path.abspath(sys.executable)
    launcher = os.path.join(app_root(), "LexiDictionary.exe")
    if os.path.exists(launcher):
        return '"%s" --autostart' % launcher
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    runner = pyw if os.path.exists(pyw) else sys.executable
    main = os.path.join(app_root(), "main.py")
    return '"%s" "%s" --autostart' % (runner, main)
























