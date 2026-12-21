# -*- coding: utf-8 -*-
"""Windows global hotkey registration for quick search."""
from __future__ import annotations

import ctypes
import logging
import sys

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Signal

log = logging.getLogger(__name__)

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

_MODS = {
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "alt": MOD_ALT,
    "shift": MOD_SHIFT,
    "win": MOD_WIN,
    "meta": MOD_WIN,
}

_SPECIAL_KEYS = {
    "space": 0x20,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "esc": 0x1B,
    "escape": 0x1B,
}
for _i in range(1, 13):
    _SPECIAL_KEYS[f"f{_i}"] = 0x6F + _i


def parse_hotkey(spec: str) -> tuple[int, int] | None:
    """Parse 'Ctrl+Alt+Q' into (win32_mods, virtual_key), or None if disabled/invalid."""
    s = (spec or "").strip()
    if not s or s.lower() in ("off", "none", "disabled", "关闭"):
        return None
    parts = [p.strip().lower() for p in s.split("+") if p.strip()]
    if len(parts) < 2:
        return None
    mods = 0
    for p in parts[:-1]:
        flag = _MODS.get(p)
        if not flag:
            return None
        mods |= flag
    if mods == 0:
        return None
    key = parts[-1]
    if key in _SPECIAL_KEYS:
        vk = _SPECIAL_KEYS[key]
    elif len(key) == 1 and ("a" <= key <= "z" or "0" <= key <= "9"):
        vk = ord(key.upper())
    else:
        return None
    return (mods | MOD_NOREPEAT, vk)


if sys.platform == "win32":
    from ctypes import wintypes

    class _MSG(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("message", wintypes.UINT),
            ("wParam", wintypes.WPARAM),
            ("lParam", wintypes.LPARAM),
            ("time", wintypes.DWORD),
            ("pt", wintypes.POINT),
        ]

    try:
        _user32 = ctypes.windll.user32
        _user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        _user32.RegisterHotKey.restype = wintypes.BOOL
        _user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        _user32.UnregisterHotKey.restype = wintypes.BOOL
    except Exception:
        pass


class _HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, hotkey_id: int, callback):
        super().__init__()
        self._id = hotkey_id
        self._cb = callback

    def nativeEventFilter(self, eventType, message):
        if sys.platform != "win32":
            return False, 0
        try:
            etype = bytes(eventType)
            if etype in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                msg = _MSG.from_address(int(message))
                if msg.message == WM_HOTKEY and int(msg.wParam) == self._id:
                    self._cb()
                    return True, 0
        except Exception:
            pass
        return False, 0


class GlobalHotkey(QObject):
    triggered = Signal()
    _NEXT_ID = 0x4C58  # 'LX'

    def __init__(self, qapp, parent=None):
        super().__init__(parent)
        self._qapp = qapp
        self._id = GlobalHotkey._NEXT_ID
        GlobalHotkey._NEXT_ID += 1
        self._registered = False
        self._spec = ""
        self._status = "未启用"
        self._filter = _HotkeyFilter(self._id, self.triggered.emit)
        try:
            qapp.installNativeEventFilter(self._filter)
        except Exception:
            pass

    @property
    def status_text(self) -> str:
        return self._status

    def unregister(self, remove_filter: bool = False):
        if sys.platform == "win32" and self._registered:
            try:
                ctypes.windll.user32.UnregisterHotKey(None, self._id)
            except Exception:
                pass
        self._registered = False
        if remove_filter:
            try:
                self._qapp.removeNativeEventFilter(self._filter)
            except Exception:
                pass

    def register(self, spec: str) -> tuple[bool, str]:
        self.unregister()
        self._spec = (spec or "").strip()
        parsed = parse_hotkey(self._spec)
        if not parsed:
            self._status = "已关闭"
            return True, self._status
        if sys.platform != "win32":
            self._status = "仅支持 Windows"
            return False, self._status
        mods, vk = parsed
        try:
            ok = bool(ctypes.windll.user32.RegisterHotKey(None, self._id, mods, vk))
        except Exception as exc:
            log.warning("RegisterHotKey failed: %s", exc)
            ok = False
        if ok:
            self._registered = True
            self._status = f"已生效 ({self._spec})"
            return True, self._status
        self._status = f"注册失败，可能与其他程序冲突 ({self._spec})"
        return False, self._status
