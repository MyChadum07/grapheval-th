"""Thai date helpers: format dates in Thai and find date ranges in Thai questions.

Shared by the HR chatbot (hrbot) and GraphEval-TH's personal-question checks, so both read
"4–8 ธ.ค." the same way.  Only the *parsing of the question* is shared; each side computes
working days and entitlements with its own code.
"""
from __future__ import annotations

import datetime as dt
import re

from grapheval.thai import normalize

MONTHS = ["มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน",
          "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม"]
MONTHS_SHORT = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]
WEEKDAYS = ["จันทร์", "อังคาร", "พุธ", "พฤหัสบดี", "ศุกร์", "เสาร์", "อาทิตย์"]

_MONTH_ALIASES: dict[str, int] = {}
for _i, (_full, _short) in enumerate(zip(MONTHS, MONTHS_SHORT), start=1):
    for _a in (_full, _short, _short.replace(".", ""), _short.replace(".", "").replace(" ", "")):
        _MONTH_ALIASES[_a] = _i
_MONTH_ALIASES.update({"กุมภา": 2, "มีนา": 3, "เมษา": 4, "พฤษภา": 5, "มิถุนา": 6, "กรกฎา": 7, "สิงหา": 8,
                       "กันยา": 9, "ตุลา": 10, "พฤศจิกา": 11, "ธันวา": 12, "มกรา": 1})
_MONTH_RE = "|".join(sorted((re.escape(a) for a in _MONTH_ALIASES), key=len, reverse=True))
_WD_RE = "|".join(WEEKDAYS + ["พฤหัส"])

DASH = r"\s*(?:-|–|—|ถึง|จนถึง|ถึงวันที่|ไปจนถึง|ไปถึง)\s*(?:วันที่\s*)?"
RE_RANGE_SAME_MONTH = re.compile(rf"(\d{{1,2}}){DASH}(\d{{1,2}})\s*({_MONTH_RE})\s*(\d{{2,4}})?")
RE_DAY_MONTH = re.compile(rf"(\d{{1,2}})\s*({_MONTH_RE})\s*(\d{{2,4}})?")
RE_ISO = re.compile(r"(20\d\d|25\d\d)-(\d{1,2})-(\d{1,2})")
RE_SLASH = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?(?![\d/])")
RE_RELATIVE = re.compile(r"วันนี้|พรุ่งนี้|มะรืน(?:นี้)?|เมื่อวาน(?:นี้)?")
RE_WEEKDAY = re.compile(rf"(?:วัน)?({_WD_RE})(?:\s*(นี้|หน้า|ที่จะถึง))")


def fmt(d: dt.date, short: bool = True, year: bool = True, weekday: bool = False) -> str:
    """dt.date(2026, 12, 4) -> '4 ธ.ค. 2569' (Buddhist-era year)."""
    m = (MONTHS_SHORT if short else MONTHS)[d.month - 1]
    s = f"{d.day} {m}" + (f" {d.year + 543}" if year else "")
    return (f"วัน{WEEKDAYS[d.weekday()]}ที่ " + s) if weekday else s


def fmt_range(a: dt.date, b: dt.date) -> str:
    if a == b:
        return fmt(a)
    if (a.year, a.month) == (b.year, b.month):
        return f"{a.day}–{b.day} {MONTHS_SHORT[a.month - 1]} {a.year + 543}"
    return f"{fmt(a, year=a.year != b.year)} – {fmt(b)}"


def weekday_th(d: dt.date) -> str:
    return WEEKDAYS[d.weekday()]


def _year(raw: str | None, month: int, today: dt.date) -> int:
    if raw:
        y = int(raw)
        if y < 100:
            y += 2500 if y >= 50 else 2000   # "69" -> 2569 (B.E.), "26" -> 2026
        return y - 543 if y > 2400 else y
    # no year: the nearest such month from "today" forward (questions are mostly about the coming months)
    return today.year if month >= today.month - 1 else today.year + 1


def _safe(y: int, m: int, d: int) -> dt.date | None:
    try:
        return dt.date(y, m, d)
    except ValueError:
        return None


def find_dates(text: str, today: dt.date) -> list[tuple[dt.date, dt.date]]:
    """All date ranges in a Thai question, in order of appearance.  Single days come back as (d, d).

    Understands "4–8 ธ.ค.", "4 ถึง 8 ธันวาคม 69", "4 ธ.ค. – 8 ธ.ค.", "วันที่ 4/12", "2026-12-04",
    "พรุ่งนี้", "วันศุกร์นี้" and "วันจันทร์หน้า".
    """
    t = normalize(text)
    spans: list[tuple[int, dt.date, dt.date]] = []
    used: list[tuple[int, int]] = []

    def free(a, b):
        return not any(a < y and x < b for x, y in used)

    for m in RE_RANGE_SAME_MONTH.finditer(t):
        mon = _MONTH_ALIASES[m.group(3)]
        y = _year(m.group(4), mon, today)
        a, b = _safe(y, mon, int(m.group(1))), _safe(y, mon, int(m.group(2)))
        if a and b and a <= b:
            spans.append((m.start(), a, b))
            used.append(m.span())
    for m in RE_ISO.finditer(t):
        if free(*m.span()):
            y = int(m.group(1))
            d = _safe(y - 543 if y > 2400 else y, int(m.group(2)), int(m.group(3)))
            if d:
                spans.append((m.start(), d, d))
                used.append(m.span())
    for m in RE_DAY_MONTH.finditer(t):
        if free(*m.span()):
            mon = _MONTH_ALIASES[m.group(2)]
            d = _safe(_year(m.group(3), mon, today), mon, int(m.group(1)))
            if d:
                spans.append((m.start(), d, d))
                used.append(m.span())
    for m in RE_SLASH.finditer(t):
        if free(*m.span()):
            day, mon = int(m.group(1)), int(m.group(2))
            if 1 <= mon <= 12:
                d = _safe(_year(m.group(3), mon, today), mon, day)
                if d:
                    spans.append((m.start(), d, d))
                    used.append(m.span())
    for m in RE_RELATIVE.finditer(t):
        if free(*m.span()):
            w = m.group(0)
            off = 0 if w == "วันนี้" else 1 if w == "พรุ่งนี้" else -1 if w.startswith("เมื่อวาน") else 2
            d = today + dt.timedelta(days=off)
            spans.append((m.start(), d, d))
            used.append(m.span())
    for m in RE_WEEKDAY.finditer(t):
        if free(*m.span()):
            name = "พฤหัสบดี" if m.group(1) == "พฤหัส" else m.group(1)
            wd = WEEKDAYS.index(name)
            if m.group(2) == "หน้า":   # "วันจันทร์หน้า" = that weekday in next week
                d = today + dt.timedelta(days=7 - today.weekday() + wd)
            else:                      # "วันศุกร์นี้" = the coming one (today counts)
                d = today + dt.timedelta(days=(wd - today.weekday()) % 7)
            spans.append((m.start(), d, d))
            used.append(m.span())
    spans.sort(key=lambda x: x[0])
    # "4 ธ.ค. ถึง 8 ธ.ค." -> join two single days separated by a range word
    out: list[tuple[dt.date, dt.date]] = []
    i = 0
    while i < len(spans):
        pos, a, b = spans[i]
        if i + 1 < len(spans) and a == b:
            pos2, c, d = spans[i + 1]
            between = t[pos:pos2]
            if c == d and c > a and re.search(r"(?:-|–|—|ถึง)", between) and (c - a).days <= 120:
                out.append((a, c))
                i += 2
                continue
        out.append((a, b))
        i += 1
    return out


def months_in(text: str) -> list[int]:
    """Month numbers mentioned on their own ("วันหยุดเดือนธันวาคม")."""
    t = normalize(text)
    return [_MONTH_ALIASES[m.group(1)] for m in re.finditer(rf"เดือน\s*({_MONTH_RE})", t)]
