# -*- coding: utf-8 -*-
"""Lightweight English morphological stem & affix derivative generator."""
from __future__ import annotations

import re

WORD_RE = re.compile(r"^[a-z]{3,32}$")

PREFIXES: list[tuple[str, str]] = [
    ("un", "反义 un-"),
    ("in", "否定 in-"),
    ("im", "否定 im-"),
    ("il", "否定 il-"),
    ("ir", "否定 ir-"),
    ("dis", "否定 dis-"),
    ("non", "非 non-"),
    ("mis", "误 mis-"),
    ("re", "再/重 re-"),
    ("pre", "前/预 pre-"),
    ("post", "后 post-"),
    ("over", "过度 over-"),
    ("under", "不足 under-"),
    ("sub", "次/下 sub-"),
    ("super", "超 super-"),
    ("inter", "相互 inter-"),
    ("anti", "反 anti-"),
    ("co", "共同 co-"),
    ("de", "去除 de-"),
    ("out", "超过 out-"),
    ("en", "使… en-"),
    ("em", "使… em-"),
    ("auto", "自 auto-"),
    ("semi", "半 semi-"),
    ("multi", "多 multi-"),
    ("micro", "微 micro-"),
    ("macro", "宏 macro-"),
    ("pro", "前/支持 pro-"),
    ("trans", "跨/转 trans-"),
    ("counter", "反 counter-"),
]

# (suffix, label, vowel_initial)
SUFFIXES: list[tuple[str, str, bool]] = [
    ("ation", "名词 -ation", True),
    ("ition", "名词 -ition", True),
    ("ion", "名词 -ion", True),
    ("ative", "形容词 -ative", True),
    ("tion", "名词 -tion", False),
    ("sion", "名词 -sion", False),
    ("ment", "名词 -ment", False),
    ("ness", "名词 -ness", False),
    ("ity", "名词 -ity", True),
    ("ty", "名词 -ty", False),
    ("ance", "名词 -ance", True),
    ("ence", "名词 -ence", True),
    ("ship", "名词 -ship", False),
    ("hood", "名词 -hood", False),
    ("ism", "主义/现象 -ism", True),
    ("ist", "人/家 -ist", True),
    ("er", "人/物 -er", True),
    ("or", "人/物 -or", True),
    ("ee", "被动者 -ee", True),
    ("age", "名词 -age", True),
    ("ure", "名词 -ure", True),
    ("ial", "形容词 -ial", True),
    ("al", "形容词/名词 -al", True),
    ("able", "可…的 -able", True),
    ("ible", "可…的 -ible", True),
    ("ful", "充满…的 -ful", False),
    ("less", "无…的 -less", False),
    ("ious", "…的 -ious", True),
    ("ous", "…的 -ous", True),
    ("ive", "…的 -ive", True),
    ("ical", "…的 -ical", True),
    ("ic", "…的 -ic", True),
    ("ish", "略…的 -ish", True),
    ("ly", "副词 -ly", False),
    ("y", "…的 -y", True),
    ("ize", "动词化 -ize", True),
    ("ise", "动词化 -ise", True),
    ("ify", "使…化 -ify", True),
    ("ate", "动词/形容词 -ate", True),
    ("en", "使… -en", True),
]

_VOWELS = set("aeiou")


def _stem_variants(raw: str) -> list[str]:
    """Generate plausible English base spelling restorations for a stripped stem."""
    if len(raw) < 2:
        return []
    out = [raw]
    if not raw.endswith("e"):
        out.append(raw + "e")
    if raw.endswith("i") and len(raw) >= 3:
        out.append(raw[:-1] + "y")
    if len(raw) >= 4 and raw[-1] == raw[-2] and raw[-1] not in "lsz":
        out.append(raw[:-1])
    if raw.endswith("at") and len(raw) >= 4:
        out.append(raw + "e")
    return out


def extract_stems(word: str, exists_fn) -> list[str]:
    """Return up to 2 verified stems (shortest root first, plus query if needed)."""
    w = (word or "").strip().lower()
    if not WORD_RE.match(w):
        return []

    found: list[str] = []

    def check(cand: str):
        if len(cand) >= 3 and cand != w and cand not in found and exists_fn(cand):
            found.append(cand)

    # Strip suffix
    for suf, _lbl, _v in SUFFIXES:
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            raw = w[:-len(suf)]
            for cand in _stem_variants(raw):
                check(cand)
            if suf == "ity":
                if raw.endswith("il"):
                    check(raw[:-2] + "le")
                if raw.endswith("abil") or raw.endswith("ibil"):
                    check(raw[:-4] + ("able" if raw.endswith("abil") else "ible"))
            if suf in ("ation", "ative"):
                check(raw + "ate")

    # Strip prefix (stricter minimum remainder for ambiguous prefixes)
    ambiguous_pre = {"re", "in", "im", "il", "ir", "de", "co", "pro", "en", "em", "out", "pre", "sub", "post"}
    for pre, _lbl in PREFIXES:
        if w.startswith(pre):
            rest = w[len(pre):]
            min_len = 6 if pre == "under" else (5 if pre in ambiguous_pre else 4)
            if len(rest) < min_len:
                continue
            check(rest)
            for suf, _lbl2, _v in SUFFIXES:
                if rest.endswith(suf) and len(rest) - len(suf) >= 3:
                    for cand in _stem_variants(rest[:-len(suf)]):
                        check(cand)

    found.sort(key=lambda s: (-len(s), s))
    stems = found[:1]
    if w not in stems:
        stems.append(w)
    return stems[:2]


def _prefix_forms(stem: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    first = stem[0]
    for pre, lbl in PREFIXES:
        if pre == "in" and first in "bmp":
            continue
        if pre == "im" and first not in "bmp":
            continue
        if pre == "il" and first != "l":
            continue
        if pre == "ir" and first != "r":
            continue
        if pre == "en" and first in "bmp":
            continue
        if pre == "em" and first not in "bmp":
            continue
        if stem.startswith(pre):
            continue
        out.append((pre + stem, lbl))
    return out


def _suffix_forms(stem: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    last = stem[-1]
    can_double = (
        len(stem) >= 3
        and last not in "wxy"
        and last not in _VOWELS
        and stem[-2] in _VOWELS
        and stem[-3] not in _VOWELS
    )
    for suf, lbl, vowel_init in SUFFIXES:
        if stem.endswith(suf):
            continue
        if suf == "ly":
            if stem.endswith("le") and len(stem) >= 4:
                out.append((stem[:-1] + "y", lbl))
                continue
            if stem.endswith("ic"):
                out.append((stem + "ally", lbl))
            out.append((stem + "ly", lbl))
            if last == "y" and len(stem) >= 3 and stem[-2] not in _VOWELS:
                out.append((stem[:-1] + "ily", lbl))
            continue
        # Direct concatenation
        if not (last == "e" and vowel_init):
            out.append((stem + suf, lbl))
        # Silent-e drop before vowel-initial suffix
        if last == "e" and vowel_init and len(stem) >= 4:
            if not stem.endswith(("ee", "oe", "ye")):
                if suf == "y" and stem.endswith("le"):
                    continue
                out.append((stem[:-1] + suf, lbl))
        # y -> i before non-i suffix
        if last == "y" and len(stem) >= 3 and stem[-2] not in _VOWELS and not suf.startswith("i"):
            out.append((stem[:-1] + "i" + suf, lbl))
        # -ate -> -ation / -ative
        if stem.endswith("ate") and suf in ("ation", "ative"):
            out.append((stem[:-3] + suf, lbl))
        # -le -> -ility
        if stem.endswith("le") and len(stem) >= 4 and suf == "ity":
            out.append((stem[:-2] + "ility", lbl))
        # CVC doubling before vowel-initial suffix
        if can_double and vowel_init:
            if suf == "y" and last == "l" and stem.endswith("ful"):
                continue
            out.append((stem + last + suf, lbl))
    return out


def generate_candidates(stems: list[str], query_lower: str) -> dict[str, tuple[str, str]]:
    """Map candidate lowercase word -> (relation_label, kind) where kind in root|prefix|suffix."""
    cands: dict[str, tuple[str, str]] = {}
    q = (query_lower or "").strip().lower()
    for stem in stems:
        if stem != q and stem not in cands:
            cands[stem] = ("词根 / 原词", "root")
        for w, lbl in _prefix_forms(stem):
            if w != q and w not in cands:
                cands[w] = (lbl, "prefix")
        for w, lbl in _suffix_forms(stem):
            if w != q and w not in cands:
                cands[w] = (lbl, "suffix")
    return cands
