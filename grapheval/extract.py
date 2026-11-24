"""Entity / relation extraction from policy clauses -> ClauseFacts.

Two extractors share the same deterministic layer:
  * entities  : offline = ontology longest-match; llm = LLM JSON output resolved against the ontology
  * numbers, dates, conditions, cross-references, polarity : always regex (more reliable than an LLM for digits)
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field

from grapheval import ontology as O
from grapheval.corpus import Clause, Corpus

# ---------------------------------------------------------------- regexes
NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
RANGE = rf"(?:{NUM})\s*–\s*(?:{NUM})"
UNITS = ["วันทำการ", "ดอลลาร์สหรัฐ", "ชั่วโมง", "สัปดาห์", "กิโลเมตร", "เดือน", "ครั้ง", "บาท", "เท่า",
         "เกรด", "งวด", "วัน", "ปี", "คน", "ชุด"]
RE_QTY = re.compile(rf"(?P<num>{RANGE}|{NUM})\s*(?P<unit>{'|'.join(UNITS)})")
RE_PCT = re.compile(rf"ร้อยละ\s*(?P<num>{NUM})")
RE_DIV = re.compile(rf"หารด้วย\s*(?P<num>{NUM})")
MONTHS = "มกราคม|กุมภาพันธ์|มีนาคม|เมษายน|พฤษภาคม|มิถุนายน|กรกฎาคม|สิงหาคม|กันยายน|ตุลาคม|พฤศจิกายน|ธันวาคม"
RE_DATE = re.compile(rf"วันที่\s*\d{{1,2}}(?:\s*(?:{MONTHS}))?")
RE_MONTH = re.compile(rf"เดือน(?:{MONTHS})")
RE_REF = re.compile(r"HR-[A-Z]{2}-\d{2}")

CONDITION_PATTERNS = [
    (re.compile(r"ผ่านการทดลองงาน(?:แล้ว)?"), lambda m: "ผ่านการทดลองงาน"),
    (re.compile(r"(?:มี)?(?:บุตร)?อายุ(?:งาน|สมาชิก|สัญญา)?(?:ตั้งแต่|ไม่ถึง|ครบ|ไม่เกิน)\s*\d+\s*(?:ปี|เดือน)"
                r"(?:\s*(?:แต่)?ไม่ถึง\s*\d+\s*(?:ปี|เดือน))?(?:ขึ้นไป)?"),
     lambda m: re.sub(r"^มี", "", re.sub(r"\s+", " ", m.group(0)))),
    (re.compile(r"ผลการประเมิน(?:การปฏิบัติงาน)?เกรด\s*[A-E](?:\s*หรือ\s*[A-E])?"),
     lambda m: "ผลการประเมินเกรด " + " หรือ ".join(re.findall(r"[A-E]", m.group(0)))),
    (re.compile(r"ได้รับหนังสือเตือนเป็นลายลักษณ์อักษร"), lambda m: m.group(0)),
    (re.compile(r"เฉพาะกรณี[ก-๙]+"), lambda m: m.group(0)),
    (re.compile(r"ลาออกก่อนวันจ่ายโบนัส"), lambda m: m.group(0)),
]

# predicate markers (order matters only for tie-breaking; earliest occurrence wins)
NEG_MARKERS = {"ไม่มีสิทธิ์": "มีสิทธิ์", "ไม่ได้รับ": "ได้รับ", "ไม่สามารถ": "สามารถ", "ไม่จ่าย": "จ่าย",
               "ไม่ถือเป็น": "ถือเป็น", "ไม่นับ": "นับ", "ไม่ถูกหัก": "ถูกหัก", "ไม่นำมารวม": "นำมารวม"}
POS_MARKERS = ["มีสิทธิ์", "สามารถ"]

PERIOD_BEFORE = re.compile(r"(ปี|ครั้ง|วัน|เดือน|สัปดาห์|บุตร|คน|ราย|กิโลเมตร|ครรภ์)ละ\s*(?:ไม่เกิน|ไม่น้อยกว่า|ได้)?\s*$")
PERIOD_AFTER = re.compile(r"^\s*(?:ต่อ(ปี|ครั้ง|คน|เดือน|วัน))")
PERIOD_NORMAL = {"บุตร": "คน", "ราย": "คน"}


@dataclass
class ClauseFacts:
    clause_id: str
    doc_id: str
    section_id: str
    category: str
    text: str
    mentions: list = field(default_factory=list)
    quantities: list = field(default_factory=list)
    dates: list = field(default_factory=list)
    conditions: list = field(default_factory=list)
    refs: list = field(default_factory=list)
    polarity: dict | None = None
    primary: str = ""
    primary_type: str = ""
    triples: list = field(default_factory=list)
    extractor: str = "offline"

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------- deterministic layer
def _num(s: str) -> float:
    return float(s.replace(",", ""))


def _quantity_role(text: str, start: int, end: int, prev: dict | None) -> str:
    before = text[max(0, start - 20) : start]
    if re.search(r"อายุ(?:งาน|สมาชิก|สัญญา)?\s*(?:ตั้งแต่|ไม่ถึง|ครบ|ไม่เกิน)?\s*$", before):
        return "CONDITION"
    if prev and prev["role"] == "CONDITION" and re.fullmatch(r"\s*(?:แต่)?ไม่ถึง\s*", text[prev["end"] : start]):
        return "CONDITION"
    if re.search(r"(?:ล่วงหน้า(?:อย่างน้อย)?|ภายใน)\s*$", before):
        return "DEADLINE"
    if re.search(r"(?:ตั้งแต่|(?<!ไม่)เกิน|ไม่ถึง)\s*$", before):
        return "CONDITION"
    if re.search(r"ทุก\s*$", before):
        return "PERIOD"
    return "VALUE"


def _period(text: str, start: int, end: int) -> str:
    before, after = text[max(0, start - 20) : start], text[end : end + 30]
    if m := PERIOD_BEFORE.search(before):
        unit = PERIOD_NORMAL.get(m.group(1), m.group(1))
        return f"ต่อ{unit}"
    if m := PERIOD_AFTER.match(after):
        return f"ต่อ{m.group(1)}"
    if m := re.match(r"^\s*(ทุก\s*\d+\s*(?:ปี|เดือน))", after):
        return re.sub(r"\s+", " ", m.group(1))
    if "ตลอดอายุงาน" in after[:15]:
        return "ตลอดอายุงาน"
    return ""


def find_quantities(text: str) -> list[dict]:
    raw = []
    for m in RE_QTY.finditer(text):
        num = m.group("num")
        is_range = "–" in num
        lo, hi = (map(_num, re.split(r"\s*–\s*", num)) if is_range else (_num(num), _num(num)))
        raw.append({"surface": m.group(0), "start": m.start(), "end": m.end(), "num": num, "lo": lo, "hi": hi,
                    "unit": m.group("unit"), "is_range": is_range})
    for m in RE_PCT.finditer(text):
        v = _num(m.group("num"))
        raw.append({"surface": m.group(0), "start": m.start(), "end": m.end(), "num": m.group("num"), "lo": v,
                    "hi": v, "unit": "ร้อยละ", "is_range": False})
    for m in RE_DIV.finditer(text):
        v = _num(m.group("num"))
        s = m.start("num")
        raw.append({"surface": m.group("num"), "start": s, "end": m.end(), "num": m.group("num"), "lo": v, "hi": v,
                    "unit": "หารด้วย", "is_range": False})
    raw.sort(key=lambda q: q["start"])
    out, prev = [], None
    for q in raw:
        q["role"] = _quantity_role(text, q["start"], q["end"], prev)
        q["period"] = _period(text, q["start"], q["end"]) if q["role"] == "VALUE" else ""
        out.append(q)
        prev = q
    return out


def find_dates(text: str) -> list[dict]:
    out = []
    for m in RE_DATE.finditer(text):
        out.append({"surface": m.group(0), "start": m.start(), "end": m.end(), "kind": "date",
                    "has_month": bool(re.search(MONTHS, m.group(0)))})
    for m in RE_MONTH.finditer(text):
        if not any(d["start"] <= m.start() < d["end"] for d in out):
            out.append({"surface": m.group(0), "start": m.start(), "end": m.end(), "kind": "month", "has_month": True})
    return sorted(out, key=lambda d: d["start"])


def find_conditions(text: str, quantities: list[dict]) -> list[dict]:
    out = []
    for pat, canon in CONDITION_PATTERNS:
        for m in pat.finditer(text):
            if any(c["start"] <= m.start() < c["end"] for c in out):
                continue
            out.append({"canonical": canon(m), "surface": m.group(0), "start": m.start(), "end": m.end()})
    for q in quantities:  # thresholds such as "ตั้งแต่ 3 วันทำการติดต่อกันขึ้นไป"
        if q["role"] != "CONDITION" or any(c["start"] <= q["start"] < c["end"] for c in out):
            continue
        before = text[max(0, q["start"] - 12) : q["start"]]
        cue = re.search(r"(ติดต่อกัน)?(ตั้งแต่|เกิน|ไม่ถึง)\s*$", before)
        s = q["start"] - (len(cue.group(0)) if cue else 0)
        tail = re.match(r"(?:ติดต่อกัน)?(?:ขึ้นไป)?", text[q["end"] :])
        e = q["end"] + (len(tail.group(0)) if tail else 0)
        out.append({"canonical": re.sub(r"\s+", " ", text[s:e]).strip(), "surface": text[s:e], "start": s, "end": e})
    return sorted(out, key=lambda c: c["start"])


def find_polarity(text: str) -> dict | None:
    """Main-predicate polarity. Markers inside relative clauses ("ที่ไม่ได้รับอนุมัติ") are skipped."""
    best = None
    for neg, pos in NEG_MARKERS.items():
        for m in re.finditer(neg, text):
            i = m.start()
            if text[max(0, i - 3) : i] == "ที่":
                continue
            if best is None or i < best["start"]:
                best = {"marker": neg, "flip": pos, "negative": True, "start": i, "end": i + len(neg)}
            break
    for pos in POS_MARKERS:
        for m in re.finditer(pos, text):
            i = m.start()
            if text[max(0, i - 3) : i] in ("ไม่", "ที่"):
                continue
            if best is None or i < best["start"]:
                best = {"marker": pos, "flip": pos, "negative": False, "start": i, "end": i + len(pos)}
            break
    return best


# ---------------------------------------------------------------- relation assembly
def _authority_relation(text: str, start: int) -> str:
    before = text[max(0, start - 25) : start]
    if "อนุมัติ" in before:
        return "APPROVED_BY"
    if re.search(r"กำหนด", text[start : start + 40]) and re.search(r"ตามที่\s*$", before):
        return "DEFINED_BY"
    if re.search(r"จาก\s*$", before):
        return "PROVIDED_BY"
    if re.search(r"(แจ้ง|ยื่น|ส่ง|ต่อ)[^\s]*\s*$", before) or "ต่อ" in before[-6:]:
        return "SUBMIT_TO"
    if start <= 2:
        return "RESPONSIBLE"
    return "SUBMIT_TO"


def _fallback_subject(corpus: Corpus, clause: Clause) -> tuple[str, str]:
    sec = corpus.sections[clause.section_id]
    for src in (sec.title, corpus.docs[clause.doc_id].title):
        for m in O.find_mentions(src):
            if m["type"] == O.BENEFIT:
                return m["canonical"], O.BENEFIT
    return sec.title, O.BENEFIT  # heading becomes a topic entity


def _subject_at(mentions: list[dict], pos: int, fallback: tuple[str, str]) -> tuple[str, str]:
    before = [m for m in mentions if m["type"] == O.BENEFIT and m["end"] <= pos]
    if before:
        return before[-1]["canonical"], O.BENEFIT
    first = [m for m in mentions if m["type"] in (O.BENEFIT, O.CONCEPT)]
    if first:
        return first[0]["canonical"], first[0]["type"]
    return fallback


def _mask_titles(corpus: Corpus, text: str, mentions: list[dict]) -> list[dict]:
    """Drop entity mentions that are only part of a cited regulation title ("ตามระเบียบเบี้ยเลี้ยง ค่าเดินทาง ...")."""
    spans = []
    for d in corpus.docs.values():
        i = text.find(d.title)
        while i >= 0:
            spans.append((i, i + len(d.title)))
            i = text.find(d.title, i + 1)
    return [m for m in mentions if not any(a <= m["start"] < b for a, b in spans)]


def build_facts(corpus: Corpus, clause: Clause, mentions: list[dict], extractor: str) -> ClauseFacts:
    text = clause.text
    mentions = _mask_titles(corpus, text, mentions)
    qty = find_quantities(text)
    cf = ClauseFacts(
        clause_id=clause.id, doc_id=clause.doc_id, section_id=clause.section_id,
        category=corpus.docs[clause.doc_id].category, text=text, mentions=mentions, quantities=qty,
        dates=find_dates(text), conditions=find_conditions(text, qty),
        refs=sorted(set(RE_REF.findall(text)) - {clause.doc_id}), polarity=find_polarity(text), extractor=extractor,
    )
    fb = _fallback_subject(corpus, clause)
    anchor = cf.polarity["start"] if cf.polarity else (qty[0]["start"] if qty else len(text))
    cf.primary, cf.primary_type = _subject_at(mentions, anchor, fb)
    if not any(m["canonical"] == cf.primary for m in mentions):
        cf.mentions = mentions + [{"type": cf.primary_type, "canonical": cf.primary, "surface": "", "start": -1,
                                   "end": -1, "kind": "", "derived": True}]

    type_of = {m["canonical"]: m["type"] for m in cf.mentions}

    def T(head, rel, tail, ttype, **attrs):
        cf.triples.append({"head": head, "head_type": type_of.get(head, O.BENEFIT), "rel": rel, "tail": tail,
                           "tail_type": ttype, "clause": clause.id, **attrs})

    for m in mentions:
        subj, _ = _subject_at(mentions, m["start"], fb)
        if m["type"] == O.GROUP:
            if cf.polarity and m["start"] < cf.polarity["start"]:
                T(cf.primary, "ELIGIBLE_GROUP", m["canonical"], O.GROUP, negative=cf.polarity["negative"])
            else:
                T(cf.primary, "APPLIES_TO", m["canonical"], O.GROUP)
        elif m["type"] == O.DOCUMENT:
            T(subj, "REQUIRES_DOCUMENT", m["canonical"], O.DOCUMENT)
        elif m["type"] == O.AUTHORITY:
            m["rel"] = _authority_relation(text, m["start"])
            T(subj if m["start"] > 2 else cf.primary, m["rel"], m["canonical"], O.AUTHORITY)
        elif m["type"] == O.CHANNEL:
            T(subj, "VIA_CHANNEL", m["canonical"], O.CHANNEL)
        elif m["type"] == O.CONCEPT and m["canonical"] != cf.primary:
            T(cf.primary, "USES_CONCEPT", m["canonical"], O.CONCEPT)
        elif m["type"] == O.BENEFIT and m["canonical"] != cf.primary:
            T(cf.primary, "RELATED_TO", m["canonical"], O.BENEFIT)
    for c in cf.conditions:
        T(cf.primary, "REQUIRES_CONDITION", c["canonical"], O.CONDITION)
    rel_of_role = {"VALUE": "HAS_VALUE", "DEADLINE": "HAS_DEADLINE", "CONDITION": "HAS_THRESHOLD", "PERIOD": "HAS_PERIOD"}
    for i, q in enumerate(qty):
        subj, _ = _subject_at(mentions, q["start"], fb)
        label = q["surface"] if q["unit"] != "หารด้วย" else f"หารด้วย {q['surface']}"
        if q["period"]:
            label += f" ({q['period']})"
        T(subj, rel_of_role[q["role"]], label, O.QUANTITY, qty_index=i)
    for d in cf.dates:
        subj, _ = _subject_at(mentions, d["start"], fb)
        T(subj, "HAS_DATE", d["surface"], O.QUANTITY)
    for r in cf.refs:
        T(cf.primary, "GOVERNED_BY", r, "POLICY")
    return cf


# ---------------------------------------------------------------- extractors
def extract_offline(corpus: Corpus) -> list[ClauseFacts]:
    return [build_facts(corpus, c, O.find_mentions(c.text), "offline") for c in corpus.clauses.values()]


LLM_EXTRACT_PROMPT = """คุณเป็นผู้เชี่ยวชาญด้านนโยบายทรัพยากรบุคคล ทำหน้าที่สกัด Knowledge Graph จากข้อความระเบียบ HR ภาษาไทย

เอกสาร: {title} ({doc_id})
หัวข้อ: {section}

ข้อความแต่ละข้อ:
{clauses}

ให้สกัด entity จากแต่ละข้อ โดยคัดลอกข้อความ "ตรงตามที่ปรากฏในข้อความ" (ห้ามแปลงคำ) และระบุประเภทเป็นหนึ่งใน:
BENEFIT (สิทธิ/สวัสดิการ/ค่าตอบแทน), CONCEPT (ฐานการคำนวณ เช่น เงินเดือนฐาน), GROUP (กลุ่มพนักงาน/ผู้รับสิทธิ์),
DOCUMENT (เอกสารที่ต้องแนบ), AUTHORITY (ผู้อนุมัติ/หน่วยงานที่ต้องยื่นหรือแจ้ง), CHANNEL (ระบบ/ช่องทาง)
ไม่ต้องสกัดตัวเลข วันที่ หรือเงื่อนไขอายุงาน (ระบบจัดการเอง)
ชื่อมาตรฐานที่มีอยู่แล้ว (ใช้ชื่อเดียวกันถ้าตรงความหมาย): {known}

ตอบเป็น JSON เท่านั้น รูปแบบ:
{{"clauses": [{{"num": "2.1", "entities": [{{"text": "...", "type": "BENEFIT", "canonical": "..."}}]}}]}}"""


def extract_llm(corpus: Corpus, llm) -> list[ClauseFacts]:
    """LLM entity extraction, one call per section (run in parallel), merged with the ontology lookup."""
    known = ", ".join(list(O.BENEFITS)[:40])
    sections = list(corpus.sections.values())

    def ask(sec):
        doc = corpus.docs[sec.doc_id]
        prompt = LLM_EXTRACT_PROMPT.format(title=doc.title, doc_id=doc.doc_id, section=sec.title,
                                           clauses="\n".join(f"{c.num} {c.text}" for c in sec.clauses), known=known)
        try:
            data = llm.complete_json(prompt)
            return {str(x.get("num")): x.get("entities", []) for x in data.get("clauses", [])}
        except Exception as e:  # fall back to ontology lookup for this section
            print(f"[extract_llm] {sec.id}: {str(e)[:120]} -> offline fallback")
            return None

    answers = llm.map(ask, sections, label="LLM extract") if hasattr(llm, "map") else [ask(s) for s in sections]
    out: list[ClauseFacts] = []
    for sec, by_num in zip(sections, answers):
        for c in sec.clauses:
            if by_num is None:
                out.append(build_facts(corpus, c, O.find_mentions(c.text), "offline-fallback"))
                continue
            mentions, taken = [], set()
            for ent in by_num.get(c.num, []):
                surface = str(ent.get("text", "")).strip()
                i = c.text.find(surface) if surface else -1
                if i < 0 or any(k in taken for k in range(i, i + len(surface))):
                    continue
                etype = ent.get("type") if ent.get("type") in O.ENTITY_TYPES_TH else None
                canon, etype2, kind = O.resolve_entity(ent.get("canonical") or surface, etype)
                taken.update(range(i, i + len(surface)))
                mentions.append({"type": etype2, "canonical": canon, "surface": surface, "start": i,
                                 "end": i + len(surface), "kind": kind})
            # ontology lookup fills gaps the LLM missed (hybrid = higher recall)
            for m in O.find_mentions(c.text):
                if not any(k in taken for k in range(m["start"], m["end"])):
                    mentions.append(m)
            mentions.sort(key=lambda m: m["start"])
            out.append(build_facts(corpus, c, mentions, "llm"))
    return out


def save_facts(facts: list[ClauseFacts], path) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for cf in facts:
            f.write(json.dumps(cf.to_dict(), ensure_ascii=False) + "\n")


def load_facts(path) -> list[ClauseFacts]:
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            out.append(ClauseFacts(**json.loads(line)))
    return out
