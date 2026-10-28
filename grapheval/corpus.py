"""Load HR policy documents (Markdown, or .docx/.pdf converted to text) into Document/Section/Clause objects.

Expected layout (the convention used by most Thai HR regulations):

    # <ชื่อระเบียบ>
    - รหัสเอกสาร: HR-LV-01
    - หมวด: การลา
    ## 2. <หัวข้อ>
    2.1 <ข้อความข้อย่อย>
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from grapheval.thai import normalize

CATEGORY_MAP = {
    "การลา": "leave",
    "สวัสดิการ": "welfare",
    "เงินเดือนและค่าตอบแทน": "salary",
    "เงินเดือน": "salary",
    "ค่าตอบแทน": "salary",
}
CATEGORY_TH = {"leave": "การลา", "welfare": "สวัสดิการ", "salary": "เงินเดือนและค่าตอบแทน"}

_H1 = re.compile(r"^#\s+(.+)$")
_H2 = re.compile(r"^##\s+(?:(\d+)\.\s*)?(.+)$")
_META = re.compile(r"^[-*]\s*([^:]+):\s*(.+)$")
_CLAUSE = re.compile(r"^(\d+\.\d+)\s+(.+)$")


@dataclass
class Clause:
    id: str
    doc_id: str
    section_id: str
    num: str
    text: str


@dataclass
class Section:
    id: str
    doc_id: str
    num: str
    title: str
    clauses: list[Clause] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(f"{c.num} {c.text}" for c in self.clauses)


@dataclass
class Document:
    doc_id: str
    title: str
    category: str
    path: str
    meta: dict
    sections: list[Section]
    raw_text: str


@dataclass
class Corpus:
    docs: dict[str, Document]
    sections: dict[str, Section]
    clauses: dict[str, Clause]

    def doc_of(self, clause_or_section_id: str) -> Document:
        return self.docs[clause_or_section_id.split("#")[0]]

    def section_of(self, clause_id: str) -> Section:
        return self.sections[self.clauses[clause_id].section_id]

    def category_of(self, any_id: str) -> str:
        return self.doc_of(any_id).category


def _read_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in (".md", ".txt"):
        return path.read_text(encoding="utf-8")
    if suffix == ".docx":
        try:
            import docx  # python-docx
        except ImportError as e:  # pragma: no cover
            raise RuntimeError("อ่าน .docx ต้องติดตั้ง python-docx") from e
        d = docx.Document(str(path))
        lines = []
        for p in d.paragraphs:
            style = (p.style.name or "").lower()
            if style.startswith("heading 1") or style == "title":
                lines.append(f"# {p.text}")
            elif style.startswith("heading"):
                lines.append(f"## {p.text}")
            else:
                lines.append(p.text)
        return "\n".join(lines)
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as e:  # pragma: no cover
            raise RuntimeError("อ่าน .pdf ต้องติดตั้ง pypdf") from e
        return "\n".join((pg.extract_text() or "") for pg in PdfReader(str(path)).pages)
    raise ValueError(f"ไม่รองรับไฟล์ชนิด {suffix}: {path}")


def parse_document(text: str, path: str = "") -> Document:
    text = normalize(text.replace("\r\n", "\n"))
    title, meta, sections = "", {}, []
    current: Section | None = None
    doc_id = ""
    for raw in text.split("\n"):
        line = raw.strip()
        if not line or line.startswith(">"):
            continue
        if m := _H2.match(line):
            if not doc_id:
                raise ValueError(f"{path}: ไม่พบ 'รหัสเอกสาร' ก่อนหัวข้อแรก")
            num = m.group(1) or str(len(sections) + 1)
            current = Section(id=f"{doc_id}#{num}", doc_id=doc_id, num=num, title=m.group(2).strip())
            sections.append(current)
            continue
        if m := _H1.match(line):
            title = m.group(1).strip()
            continue
        if current is None and (m := _META.match(line)):
            meta[m.group(1).strip()] = m.group(2).strip()
            if m.group(1).strip() == "รหัสเอกสาร":
                doc_id = m.group(2).strip()
            continue
        if current is not None:
            if m := _CLAUSE.match(line):
                num = m.group(1)
                current.clauses.append(
                    Clause(id=f"{doc_id}#{num}", doc_id=doc_id, section_id=current.id, num=num, text=m.group(2).strip())
                )
            elif current.clauses:  # wrapped line -> continuation of previous clause
                current.clauses[-1].text += " " + line
    cat_th = meta.get("หมวด", "")
    category = CATEGORY_MAP.get(cat_th, "other")
    return Document(doc_id=doc_id, title=title, category=category, path=path, meta=meta, sections=sections, raw_text=text)


def load_corpus(docs_dir: str | Path) -> Corpus:
    docs, sections, clauses = {}, {}, {}
    paths = sorted(p for p in Path(docs_dir).rglob("*") if p.suffix.lower() in (".md", ".txt", ".docx", ".pdf"))
    if not paths:
        raise FileNotFoundError(f"ไม่พบเอกสารใน {docs_dir}")
    for p in paths:
        doc = parse_document(_read_text(p), str(p))
        if doc.doc_id in docs:
            raise ValueError(f"รหัสเอกสารซ้ำ: {doc.doc_id}")
        docs[doc.doc_id] = doc
        for s in doc.sections:
            sections[s.id] = s
            for c in s.clauses:
                clauses[c.id] = c
    return Corpus(docs=docs, sections=sections, clauses=clauses)


def content_sections(corpus: Corpus, exclude_headings: list[str]) -> list[str]:
    """Sections that count as 'topics' for coverage (administrative headings excluded)."""
    out = []
    for sid, s in corpus.sections.items():
        if any(h in s.title for h in exclude_headings):
            continue
        if s.clauses:
            out.append(sid)
    return out
