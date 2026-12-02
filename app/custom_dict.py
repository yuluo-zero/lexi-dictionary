# -*- coding: utf-8 -*-
"""Import user-provided local dictionaries (CSV / TSV / JSON / TXT / MDX)."""
from __future__ import annotations

import csv
import html
import json
import os
import re

_WORD_KEYS = ("word", "term", "headword", "entry", "词条", "单词")
_TRANS_KEYS = ("translation", "meaning", "chinese", "zh", "释义", "中文", "解释")
_DEF_KEYS = ("definition", "english", "en", "英文释义", "定义")
_PHON_KEYS = ("phonetic", "ipa", "音标", "发音")


def friendly_source(name: str) -> str:
    """Turn known raw MDX filenames into readable source names."""
    raw = (name or "").strip()
    low = raw.lower()
    if "moby" in low:
        return "Moby 同义词库"
    if "webster" in low:
        return "韦氏英语词典（Webster 1913）"
    if raw == "牛津双解.mdx":
        return "牛津双解（本地导入）"
    return raw


class ImportCancelled(Exception):
    """Raised when the user cancels a long-running import."""


def _pick(row: dict, keys) -> str:
    for key in keys:
        for k in (key, key.title(), key.upper()):
            v = row.get(k)
            if v is not None and str(v).strip():
                return str(v).strip()
    return ""


def _normalise(word: str, phonetic: str, translation: str, definition: str,
               source: str = "", enabled=1) -> dict | None:
    word = (word or "").strip()
    translation = (translation or "").strip()
    definition = (definition or "").strip()
    if not word or not (translation or definition):
        return None
    if len(word) > 120:
        return None
    return {
        "word": word,
        "phonetic": (phonetic or "").strip()[:80],
        "translation": translation[:4000],
        "definition": definition[:50000],
        "source": (source or "").strip()[:120],
        "enabled": 1 if enabled else 0,
    }


def _from_rows(rows) -> list[dict]:
    out = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        item = _normalise(
            _pick(row, _WORD_KEYS),
            _pick(row, _PHON_KEYS),
            _pick(row, _TRANS_KEYS),
            _pick(row, _DEF_KEYS),
            str(row.get("source") or "").strip(),
            row.get("enabled", 1),
        )
        if item:
            out.append(item)
    return out


def _parse_csv(path: str, delimiter: str) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter=delimiter)
        rows = list(reader)
    if rows and any(k in (rows[0] or {}) for k in _WORD_KEYS):
        return _from_rows(rows)

    # Headerless CSV/TSV: word, phonetic, translation, definition
    out = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        for line in csv.reader(f, delimiter=delimiter):
            if not line or not line[0].strip():
                continue
            vals = (line + ["", "", ""])[:4]
            item = _normalise(vals[0], vals[1], vals[2], vals[3])
            if item:
                out.append(item)
    return out


def _parse_json(path: str) -> list[dict]:
    with open(path, encoding="utf-8-sig") as f:
        data = json.load(f)
    if isinstance(data, list):
        return _from_rows(data)
    if isinstance(data, dict):
        # Own export format: {"custom": [{...}, ...]}
        if isinstance(data.get("custom"), list):
            return _from_rows(data["custom"])
        # Either one entry, or {"word": "translation", ...}
        if any(k in data for k in _WORD_KEYS):
            return _from_rows([data])
        out = []
        for word, value in data.items():
            if isinstance(value, dict):
                row = dict(value)
                row.setdefault("word", word)
                out.extend(_from_rows([row]))
            elif isinstance(value, str) and value.strip():
                item = _normalise(word, "", value, "")
                if item:
                    out.append(item)
        return out
    return []


def _parse_txt(path: str) -> list[dict]:
    out = []
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        for raw in f:
            line = raw.rstrip("\r\n")
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            if "\t" in line:
                parts = line.split("\t")
            elif "|" in line:
                parts = line.split("|")
            elif "=" in line:
                left, right = line.split("=", 1)
                parts = [left, "", right]
            else:
                continue
            vals = (parts + ["", "", ""])[:4]
            item = _normalise(vals[0], vals[1], vals[2], vals[3])
            if item:
                out.append(item)
    return out


def _html_text(raw: str) -> str:
    # MDict style markers look like `12`; they are not content.
    raw = re.sub(r"`\d+`", " ", raw)
    raw = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
    raw = re.sub(r"(?s)<[^>]+>", " ", raw)
    raw = html.unescape(raw)
    return re.sub(r"\s+", " ", raw).strip()


def _parse_mdx(path: str, progress=None, should_cancel=None, on_batch=None) -> list[dict]:
    # readmdict is vendored next to main.py; lzo.py is a pure-Python
    # decompressor so LZO-compressed MDX files work without python-lzo.
    from readmdict import MDX

    out = []
    batch = []
    mdx = MDX(path)
    try:
        total = len(mdx)
    except Exception:
        total = 0
    for i, (key, body) in enumerate(mdx.items(), 1):
        if should_cancel is not None and should_cancel():
            raise ImportCancelled()
        word = key.decode("utf-8", "replace") if isinstance(key, bytes) else str(key)
        text = body.decode("utf-8", "replace") if isinstance(body, bytes) else str(body)
        text = _html_text(text)
        item = _normalise(word, "", "", text)
        if item:
            if on_batch is None:
                out.append(item)
            else:
                batch.append(item)
                if len(batch) >= 2000:
                    on_batch(batch)
                    batch = []
        if progress is not None and (i % 200 == 0 or i == total):
            progress(i, total)
    if on_batch is not None:
        if batch:
            on_batch(batch)
    return out


def parse_custom_dictionary(path: str, progress=None, should_cancel=None, on_batch=None) -> list[dict]:
    """Parse a user-provided dictionary file.

    Raises ValueError with a user-facing message for unsupported formats.
    """
    ext = os.path.splitext(path)[1].lower()
    if ext in (".mdd", ".ld2", ".ldx"):
        raise ValueError(
            "暂不支持 .mdd / .ld2 专有格式。\n"
            "MDX 可直接导入；Lingvo 请先导出为 CSV、TSV、JSON 或 TXT。"
        )
    if ext == ".mdx":
        return _parse_mdx(path, progress=progress, should_cancel=should_cancel, on_batch=on_batch)
    if ext == ".csv":
        entries = _parse_csv(path, ",")
    elif ext == ".tsv":
        entries = _parse_csv(path, "\t")
    elif ext == ".json":
        entries = _parse_json(path)
    elif ext == ".txt":
        entries = _parse_txt(path)
    else:
        raise ValueError("只支持 CSV、TSV、JSON、TXT 文件。")
    if on_batch is not None and entries:
        on_batch(entries)
        return []
    return entries
