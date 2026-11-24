"""PDPA pre-ingest scanner: flag personal data in source documents before they enter the pipeline.

Severity
  high   : Thai national ID (checksum-validated), bank account no., person name with honorific
  medium : personal mobile number, personal-looking e-mail
  low    : organisational phone / e-mail (e.g. HR helpdesk) - reported but not blocking
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass

_ORG_EMAIL_HINTS = ("hr", "helpdesk", "info", "contact", "support", "admin", "noreply", "example")

PATTERNS = [
    ("thai_national_id", re.compile(r"(?<!\d)(\d)[- ]?(\d{4})[- ]?(\d{5})[- ]?(\d{2})[- ]?(\d)(?!\d)"), "high"),
    ("bank_account", re.compile(r"(?<!\d)\d{3}-\d-\d{5}-\d(?!\d)"), "high"),
    ("person_name", re.compile(r"(?<!พระ)(?:นางสาว|น\.ส\.|นาง|นาย(?!จ้าง))\s*[ก-๙]{2,20}\s+[ก-๙]{2,25}"), "high"),
    ("mobile_phone", re.compile(r"(?<!\d)0[689]\d[- ]?\d{3}[- ]?\d{4}(?!\d)"), "medium"),
    ("landline_phone", re.compile(r"(?<!\d)0[2-7][- ]?\d{3}[- ]?\d{4}(?!\d)"), "low"),
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), None),
]


@dataclass
class Finding:
    doc: str
    line: int
    kind: str
    severity: str
    masked: str


def _thai_id_valid(digits: str) -> bool:
    if len(digits) != 13 or not digits.isdigit():
        return False
    s = sum(int(digits[i]) * (13 - i) for i in range(12))
    return (11 - s % 11) % 10 == int(digits[12])


def _mask(s: str) -> str:
    if len(s) <= 4:
        return "*" * len(s)
    return s[:2] + "*" * (len(s) - 4) + s[-2:]


def scan_text(text: str, doc: str = "") -> list[Finding]:
    findings = []
    for ln, line in enumerate(text.splitlines(), 1):
        for kind, pat, sev in PATTERNS:
            for m in pat.finditer(line):
                hit = m.group(0)
                severity = sev
                if kind == "thai_national_id" and not _thai_id_valid(re.sub(r"\D", "", hit)):
                    continue
                if kind == "email":
                    local = hit.split("@")[0].lower()
                    severity = "low" if any(h in local for h in _ORG_EMAIL_HINTS) else "medium"
                findings.append(Finding(doc=doc, line=ln, kind=kind, severity=severity, masked=_mask(hit)))
    return findings


def scan_corpus(corpus) -> dict:
    findings = []
    for doc in corpus.docs.values():
        findings += scan_text(doc.raw_text, doc.doc_id)
    by_sev = {"high": 0, "medium": 0, "low": 0}
    for f in findings:
        by_sev[f.severity] += 1
    return {"findings": [asdict(f) for f in findings], "by_severity": by_sev, "n_docs": len(corpus.docs)}
