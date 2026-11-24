"""Thai text utilities: normalisation, tokenisation (PyThaiNLP with fallback), fact matching."""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

_THAI_DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")
_DASHES = re.compile(r"[‐-―−]")
_ZW = re.compile(r"[​‌‍﻿]")
_PUNCT = re.compile(r"^[\s\.\,\:\;\!\?\(\)\[\]\"'“”‘’/\\\-–—_·•…]+$")

try:  # PyThaiNLP is the preferred tokenizer
    from pythainlp.corpus import thai_stopwords as _thai_stopwords
    from pythainlp.tokenize import word_tokenize as _word_tokenize

    _HAS_PYTHAINLP = True
except Exception:  # pragma: no cover - exercised only without pythainlp
    _HAS_PYTHAINLP = False

# Function words that carry little retrieval signal in HR questions.
_EXTRA_STOP = {
    "อยาก", "ทราบ", "ว่า", "สอบถาม", "ขอ", "รบกวน", "ครับ", "คะ", "ค่ะ", "หน่อย", "หรือไม่",
    "ไหม", "บ้าง", "อะไร", "อย่างไร", "เท่าไร", "เท่าไหร่", "กี่", "ใด", "ใคร", "ที่", "และ", "ของ",
    "ได้", "ให้", "ใน", "จาก", "การ", "ความ", "โดย", "ต้อง", "จะ", "แล้ว", "ตาม", "หรือ",
}


def normalize(text: str) -> str:
    """Unicode NFC, Thai digits -> Arabic, unify dashes, drop zero-width chars, collapse spaces."""
    text = unicodedata.normalize("NFC", text)
    text = text.translate(_THAI_DIGITS)
    text = _DASHES.sub("–", text)
    text = _ZW.sub("", text)
    text = text.replace("ํา", "ำ")  # common PDF artefact: nikhahit + sara aa
    return re.sub(r"[ \t]+", " ", text).strip()


@lru_cache(maxsize=1)
def stopwords() -> frozenset:
    base = set(_EXTRA_STOP)
    if _HAS_PYTHAINLP:
        base |= set(_thai_stopwords())
    # keep words that matter for HR semantics even if PyThaiNLP lists them
    for keep in ("ไม่", "ปี", "วัน", "เดือน", "เกิน", "ไม่เกิน", "ครั้ง", "บาท", "เท่า"):
        base.discard(keep)
    return frozenset(base)


@lru_cache(maxsize=20000)
def _tokenize_cached(text: str) -> tuple:
    if _HAS_PYTHAINLP:
        toks = _word_tokenize(text, engine="newmm", keep_whitespace=False)
    else:  # character trigram fallback
        s = re.sub(r"\s+", "", text)
        toks = [s[i : i + 3] for i in range(max(1, len(s) - 2))]
    return tuple(toks)


def tokenize(text: str, drop_stop: bool = True) -> list[str]:
    toks = [t.strip().lower() for t in _tokenize_cached(normalize(text))]
    toks = [t for t in toks if t and not _PUNCT.match(t)]
    if drop_stop:
        sw = stopwords()
        toks = [t for t in toks if t not in sw]
    return toks


def compact(text: str) -> str:
    """Form used for fact matching: no spaces, no thousands separators, lower-case."""
    t = normalize(text).lower()
    t = re.sub(r"(?<=\d),(?=\d{3})", "", t)
    return re.sub(r"\s+", "", t)


@lru_cache(maxsize=4096)
def _fact_pattern(alt: str) -> re.Pattern | None:
    c = compact(alt)
    if not c:
        return None
    pat = r"\s*".join(map(re.escape, c))
    if c[0].isdigit():   # whole numbers only: "5 วัน" must not match "15 วัน" or "1.5 วัน"
        pat = r"(?<!\d)(?<!\d[.,])" + pat
    if c[-1].isdigit():  # "ร้อยละ 5" must not match "ร้อยละ 50" or "ร้อยละ 5.5"
        pat += r"(?!\d)(?![.,]\d)"
    return re.compile(pat)


def contains_fact(answer: str, alternatives: list[str]) -> bool:
    """Any alternative appears in the answer, ignoring spacing, case and thousands separators."""
    a = re.sub(r"(?<=\d),(?=\d{3})", "", normalize(answer).lower())
    return any((p := _fact_pattern(alt)) is not None and p.search(a) is not None for alt in alternatives if alt)


def _compact_with_map(text: str) -> str:
    return re.sub(r"\s+", "", re.sub(r"(?<=\d),(?=\d{3})", "", normalize(text).lower()))


def contains_fact_near(answer: str, alternatives: list[str], cues: list[str], window: int = 32,
                       direction: str = "after") -> bool:
    """An alternative occurs within `window` characters after (or before) one of the cue words.

    Personal answers mix several numbers ("สิทธิ์ 8 วัน ใช้ไป 4 วัน คงเหลือ 4 วัน"); the cue pins the one asked for.
    Spaces are ignored, so the window counts Thai characters.
    """
    a = _compact_with_map(answer)
    pats = [p for alt in alternatives if alt and (p := _fact_pattern(alt)) is not None]
    for cue in cues:
        c = compact(cue)
        for m in re.finditer(re.escape(c), a):
            if direction in ("after", "both"):
                seg = a[m.end(): m.end() + window]
                if any(p.search(seg) for p in pats):
                    return True
            if direction in ("before", "both"):
                seg = a[max(0, m.start() - window): m.start()]
                if any(p.search(seg) for p in pats):
                    return True
    return False


def jaccard(a: list[str], b: list[str]) -> float:
    sa, sb = set(a), set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[\.!?])\s+|\n+", text)
    return [p.strip() for p in parts if p.strip()]


def has_pythainlp() -> bool:
    return _HAS_PYTHAINLP
