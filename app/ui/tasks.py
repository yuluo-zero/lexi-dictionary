# -*- coding: utf-8 -*-
"""Background QRunnable tasks for fulltext search, imports, model downloads and updates."""
from __future__ import annotations

import os
import time
import urllib.error
import urllib.request

from PySide6.QtCore import QObject, QRunnable, Signal

from .. import local_translate, online
from ..custom_dict import ImportCancelled, parse_custom_dictionary


class _DownloadCancelled(Exception):
    """Raised when the user cancels an active download."""


class _FulltextSignals(QObject):
    done = Signal(int, str, list)


class _FulltextJob(QRunnable):
    def __init__(self, token: int, text: str, lexicon, signals: _FulltextSignals, store=None):
        super().__init__()
        self.token = token
        self.text = text
        self.lexicon = lexicon
        self.signals = signals
        self.store = store

    def run(self):
        try:
            data = self.lexicon.fulltext_search(self.text)
        except Exception:
            data = []
        if self.store is not None:
            try:
                data = list(data) + self.store.custom_fulltext(self.text)
            except Exception:
                pass
        try:
            self.signals.done.emit(self.token, self.text, data)
        except RuntimeError:
            pass


class _CustomImportSignals(QObject):
    progress = Signal(int, str)
    done = Signal(int, str)
    failed = Signal(str)
    cancelled = Signal()


class _ModelSignals(QObject):
    progress = Signal(int, str)
    done = Signal(list)
    failed = Signal(str)
    cancelled = Signal()


class _ModelTask(QRunnable):
    URLS = {
        "en_zh": [
            "https://github.com/yuluo-zero/lexi-dictionary/releases/download/v1.6.0/translate-en_zh.argosmodel",
            "https://argos-net.com/v1/translate-en_zh-1_9.argosmodel",
        ],
        "zh_en": [
            "https://github.com/yuluo-zero/lexi-dictionary/releases/download/v1.6.0/translate-zh_en.argosmodel",
            "https://argos-net.com/v1/translate-zh_en-1_9.argosmodel",
        ],
    }

    def __init__(self, pairs=None, files=None, high=False):
        super().__init__()
        self.pairs = list(pairs or [])
        self.files = list(files or [])
        self.high = bool(high)
        self._cancel = False
        self.signals = _ModelSignals()

    def cancel(self):
        self._cancel = True

    @staticmethod
    def _unlink_quiet(path: str):
        try:
            if path and os.path.exists(path):
                os.unlink(path)
        except OSError:
            pass

    def _download_with_resume(self, urls, part_path: str, label: str, base_pct: int, span_pct: int):
        """Download from the first working URL with HTTP Range resume support."""
        os.makedirs(os.path.dirname(part_path), exist_ok=True)
        last_error = None
        for url in urls:
            if self._cancel:
                raise _DownloadCancelled()
            existing = os.path.getsize(part_path) if os.path.isfile(part_path) else 0
            headers = {"User-Agent": "LexiDictionary/1.7.1"}
            if existing > 0:
                headers["Range"] = f"bytes={existing}-"
            req = urllib.request.Request(url, headers=headers)
            try:
                resp = urllib.request.urlopen(req, timeout=90)
            except urllib.error.HTTPError as exc:
                if exc.code == 416:
                    # Stale or oversized .part file: discard and retry from byte 0.
                    self._unlink_quiet(part_path)
                    req = urllib.request.Request(url, headers={"User-Agent": "LexiDictionary/1.7.1"})
                    try:
                        resp = urllib.request.urlopen(req, timeout=90)
                        existing = 0
                    except Exception as exc2:
                        last_error = exc2
                        continue
                else:
                    last_error = exc
                    continue
            except Exception as exc:
                last_error = exc
                continue

            try:
                status = getattr(resp, "status", 200)
                clen = int(resp.headers.get("Content-Length") or 0)
                if status == 206 and existing > 0:
                    mode = "ab"
                    got = existing
                    total_size = (existing + clen) if clen else 0
                else:
                    mode = "wb"
                    got = 0
                    total_size = clen

                last_emit = 0.0
                with open(part_path, mode) as out:
                    while True:
                        if self._cancel:
                            raise _DownloadCancelled()
                        chunk = resp.read(1024 * 256)
                        if not chunk:
                            break
                        out.write(chunk)
                        got += len(chunk)
                        now = time.monotonic()
                        if now - last_emit >= 0.15:
                            last_emit = now
                            frac = (got / total_size) if total_size else 0.0
                            mb_got = got / (1024 * 1024)
                            if total_size:
                                mb_tot = total_size / (1024 * 1024)
                                msg = "正在下载 %s… %.0f / %.0f MB" % (label, mb_got, mb_tot)
                            else:
                                msg = "正在下载 %s… %.0f MB" % (label, mb_got)
                            self.signals.progress.emit(
                                int(base_pct + min(frac, 1.0) * span_pct), msg
                            )
                if total_size and got != total_size:
                    raise IOError("下载不完整（%d / %d 字节），可重试继续" % (got, total_size))
                return
            except _DownloadCancelled:
                raise
            except Exception as exc:
                last_error = exc
            finally:
                try:
                    resp.close()
                except Exception:
                    pass
        if last_error:
            raise last_error

    def run(self):
        try:
            if self.high:
                os.makedirs(local_translate.MODEL_ROOT, exist_ok=True)
                ok, free_bytes = local_translate.check_disk_space(
                    int(1.35 * 1024 * 1024 * 1024), local_translate.MODEL_ROOT
                )
                if not ok:
                    raise RuntimeError(
                        "磁盘空间不足（剩余 %.2f GB，需要至少 1.35 GB）"
                        % (free_bytes / (1024 ** 3))
                    )
                model_path = os.path.join(local_translate.MODEL_ROOT, "hy-mt2.gguf.part")
                runtime_path = os.path.join(local_translate.MODEL_ROOT, "hy-llama.zip.part")
                try:
                    self._download_with_resume(
                        local_translate.HIGH_MODEL_URLS, model_path, "Hy-MT2 模型", 0, 88
                    )
                    self._download_with_resume(
                        local_translate.HIGH_RUNTIME_URLS, runtime_path, "llama.cpp 运行时", 88, 10
                    )
                    if self._cancel:
                        raise _DownloadCancelled()
                    self.signals.progress.emit(98, "正在校验并安装高质量模型…")
                    local_translate.install_high_model(model_path, move=True)
                    local_translate.install_high_runtime(runtime_path)
                    self._unlink_quiet(runtime_path)
                    self.signals.progress.emit(100, "安装完成")
                    self.signals.done.emit(["high"])
                    return
                except _DownloadCancelled:
                    self._unlink_quiet(model_path)
                    self._unlink_quiet(runtime_path)
                    self.signals.cancelled.emit()
                    return

            if self.pairs:
                os.makedirs(local_translate.MODEL_ROOT, exist_ok=True)
                need = len(self.pairs) * 180 * 1024 * 1024
                ok, free_bytes = local_translate.check_disk_space(need, local_translate.MODEL_ROOT)
                if not ok:
                    raise RuntimeError(
                        "磁盘空间不足（剩余 %.0f MB，需要约 %.0f MB）"
                        % (free_bytes / (1024 * 1024), need / (1024 * 1024))
                    )

            total = max(1, len(self.pairs) + len(self.files))
            done = []
            for index, pair in enumerate(self.pairs):
                urls = self.URLS[pair]
                if isinstance(urls, str):
                    urls = [urls]
                part = os.path.join(local_translate.MODEL_ROOT, f"{pair}.argosmodel.part")
                base_pct = int(index / total * 100)
                span_pct = int(100 / total)
                label = "%s 模型" % ("英→中" if pair == "en_zh" else "中→英")
                try:
                    self._download_with_resume(urls, part, label, base_pct, span_pct)
                    if self._cancel:
                        raise _DownloadCancelled()
                    self.signals.progress.emit(
                        int((index + 1) / total * 100), "正在安装模型…"
                    )
                    done.append(local_translate.install_archive(part))
                    self._unlink_quiet(part)
                except _DownloadCancelled:
                    self._unlink_quiet(part)
                    self.signals.cancelled.emit()
                    return

            for index, path in enumerate(self.files):
                if self._cancel:
                    self.signals.cancelled.emit()
                    return
                self.signals.progress.emit(
                    int((len(self.pairs) + index) / total * 100), "正在导入模型…"
                )
                done.append(local_translate.install_archive(path))
            self.signals.done.emit(done)
        except Exception as exc:
            self.signals.failed.emit(str(exc) or "下载或安装失败")


class _CustomImportTask(QRunnable):
    def __init__(self, path: str, store, source: str, signals: _CustomImportSignals):
        super().__init__()
        self.path = path
        self.store = store
        self.source = source
        self.signals = signals
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            def on_progress(current, total):
                pct = int(current * 90 / total) if total else 0
                self.signals.progress.emit(pct, "正在读取词条 %d/%d" % (current, total))

            count = 0

            def on_batch(batch):
                nonlocal count
                if self._cancel:
                    raise ImportCancelled()
                count += self.store.add_custom_entries(batch, self.source)

            self.signals.progress.emit(2, "正在读取词条...")
            parse_custom_dictionary(
                self.path,
                progress=on_progress,
                should_cancel=lambda: self._cancel,
                on_batch=on_batch,
            )
            if self._cancel:
                self.signals.cancelled.emit()
                return
            if not count:
                self.signals.failed.emit("文件里没有识别到词条。")
                return
            self.signals.progress.emit(100, "完成")
            self.signals.done.emit(count, self.source)
        except ImportCancelled:
            self.signals.cancelled.emit()
        except Exception as exc:
            self.signals.failed.emit(str(exc) or exc.__class__.__name__)


class _UpdateSignals(QObject):
    checked = Signal(dict)
    downloaded = Signal(str)
    failed = Signal(str)
    progress = Signal(int, str)
    cancelled = Signal()


class _UpdateJob(QRunnable):
    def __init__(self, mode: str, url: str, signals: _UpdateSignals, filename: str = ""):
        super().__init__()
        self.mode = mode
        self.url = url
        self.signals = signals
        self.filename = filename
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            if self.mode == "check":
                self.signals.checked.emit(online.latest_release())
                return

            downloads = os.path.join(os.path.expanduser("~"), "Downloads")
            os.makedirs(downloads, exist_ok=True)
            path = os.path.join(downloads, self.filename or "LexiDictionary-Setup.exe")
            part = path + ".part"

            req = urllib.request.Request(self.url, headers={"User-Agent": "LexiDictionary/1.7.1"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                total = int(resp.headers.get("Content-Length") or 0)
                got = 0
                last_emit = 0.0
                with open(part, "wb") as out:
                    while True:
                        if self._cancel:
                            raise _DownloadCancelled()
                        chunk = resp.read(1024 * 128)
                        if not chunk:
                            break
                        out.write(chunk)
                        got += len(chunk)
                        now = time.monotonic()
                        if total and now - last_emit >= 0.15:
                            last_emit = now
                            pct = min(99, int(got * 100 / total))
                            self.signals.progress.emit(pct, "正在下载 %d%%" % pct)
                if total and got != total:
                    raise IOError("安装包下载不完整（%d / %d 字节）" % (got, total))

            os.replace(part, path)
            self.signals.progress.emit(100, "下载完成")
            self.signals.downloaded.emit(path)
        except _DownloadCancelled:
            try:
                if os.path.exists(part):
                    os.remove(part)
            except OSError:
                pass
            self.signals.cancelled.emit()
        except Exception as exc:
            try:
                if "part" in locals() and os.path.exists(part):
                    os.remove(part)
            except OSError:
                pass
            self.signals.failed.emit(str(exc) or exc.__class__.__name__)
