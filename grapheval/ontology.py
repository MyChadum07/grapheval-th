"""HR domain ontology (seed gazetteer) used for entity resolution.

* Offline extractor: longest-match lookup of these surface forms.
* LLM extractor: entities the LLM returns are normalised against these canonical names
  (exact alias or fuzzy match); unknown entities are kept as new nodes.

Extend this file when adding new policy documents (or let the LLM extractor discover entities).
"""
from __future__ import annotations

import copy
import difflib
import json
import re
from dataclasses import dataclass
from pathlib import Path

# entity type -> {canonical: [aliases...]}
BENEFIT = "BENEFIT"        # สิทธิ / สวัสดิการ / ค่าตอบแทน
CONCEPT = "CONCEPT"        # ฐานการคำนวณ / แนวคิดที่ถูกอ้างถึงข้ามเอกสาร
GROUP = "GROUP"            # กลุ่มพนักงาน / ผู้รับสิทธิ์
DOCUMENT = "DOCUMENT"      # เอกสารประกอบ
AUTHORITY = "AUTHORITY"    # ผู้อนุมัติ / หน่วยงานที่ยื่นเรื่อง
CHANNEL = "CHANNEL"        # ช่องทาง / ระบบ
CONDITION = "CONDITION"    # เงื่อนไข (สกัดด้วย regex)
QUANTITY = "QUANTITY"      # จำนวน / วงเงิน / ระยะเวลา

ENTITY_TYPES_TH = {
    BENEFIT: "สิทธิ/สวัสดิการ", CONCEPT: "ฐานการคำนวณ", GROUP: "กลุ่มพนักงาน", DOCUMENT: "เอกสารประกอบ",
    AUTHORITY: "ผู้อนุมัติ/หน่วยงาน", CHANNEL: "ช่องทาง", CONDITION: "เงื่อนไข", QUANTITY: "จำนวน/วงเงิน",
}

BENEFITS: dict[str, list[str]] = {
    # --- การลา ---
    "ลาพักผ่อนประจำปี": ["ลาพักผ่อนประจำปี", "วันลาพักผ่อนประจำปี", "ลาพักร้อน"],
    "ค่าจ้างแทนวันลาพักผ่อนประจำปี": ["ค่าจ้างแทนวันลาพักผ่อนประจำปี"],
    "ลาป่วย": ["ลาป่วย", "วันลาป่วย"],
    "ลากิจธุระ": ["ลากิจธุระ", "วันลากิจธุระ", "ลากิจ"],
    "ลาอุปสมบท": ["ลาอุปสมบท", "ลาบวช"],
    "ลาเพื่อสมรส": ["ลาเพื่อสมรส", "ลาแต่งงาน"],
    "ลาเพื่อจัดการงานศพ": ["ลาเพื่อจัดการงานศพ", "ลางานศพ"],
    "ลาคลอดบุตร": ["ลาคลอดบุตร", "วันลาคลอดบุตร", "ลาคลอด"],
    "ค่าจ้างระหว่างลาคลอดบุตร": ["ค่าจ้างระหว่างลาคลอดบุตร"],
    "เงินสงเคราะห์กรณีคลอดบุตร": ["เงินสงเคราะห์กรณีคลอดบุตร"],
    "ลาเพื่อตรวจครรภ์": ["ลาเพื่อตรวจครรภ์"],
    "ลาเพื่อช่วยเหลือภรรยาที่คลอดบุตร": ["ลาเพื่อช่วยเหลือภรรยาที่คลอดบุตร", "ลาช่วยภรรยาคลอด"],
    "ลาเพื่อเลี้ยงดูบุตร": ["ลาเพื่อเลี้ยงดูบุตร"],
    "ห้องให้นมบุตร": ["ห้องให้นมบุตร"],
    "ลาเพื่อฝึกอบรม": ["ลาเพื่อฝึกอบรม"],
    "ทุนฝึกอบรม": ["ทุนฝึกอบรม"],
    "ลาเพื่อรับราชการทหาร": ["ลาเพื่อรับราชการทหาร"],
    "ค่าจ้างระหว่างลาเพื่อรับราชการทหาร": ["ค่าจ้างระหว่างลาเพื่อรับราชการทหาร"],
    "ลาโดยไม่รับค่าจ้าง": ["ลาโดยไม่รับค่าจ้าง", "วันลาโดยไม่รับค่าจ้าง"],
    # --- สวัสดิการ ---
    "ค่ารักษาพยาบาล": ["ค่ารักษาพยาบาล"],
    "ค่ารักษาพยาบาลผู้ป่วยนอก": ["ค่ารักษาพยาบาลผู้ป่วยนอก", "ค่ารักษาผู้ป่วยนอก"],
    "ค่ารักษาพยาบาลผู้ป่วยใน": ["ค่ารักษาพยาบาลผู้ป่วยใน", "ค่ารักษาผู้ป่วยใน"],
    "ค่าห้องผู้ป่วยใน": ["ค่าห้องผู้ป่วยใน"],
    "ค่าทันตกรรม": ["ค่าทันตกรรม", "ค่าทำฟัน"],
    "ค่าแว่นสายตา": ["ค่าแว่นสายตา", "ค่าแว่นตา"],
    "ค่ารักษาพยาบาลกรณีประสบอันตรายจากการทำงาน": ["ค่ารักษาพยาบาลกรณีประสบอันตรายจากการทำงาน"],
    "ประกันชีวิตกลุ่ม": ["ประกันชีวิตกลุ่ม", "ทุนประกันชีวิตกลุ่ม"],
    "ประกันอุบัติเหตุกลุ่ม": ["ประกันอุบัติเหตุกลุ่ม", "ทุนประกันอุบัติเหตุกลุ่ม"],
    "สินไหมทดแทน": ["สินไหมทดแทน"],
    "เงินช่วยเหลือกรณีสมรส": ["เงินช่วยเหลือกรณีสมรส"],
    "เงินช่วยเหลือกรณีคลอดบุตร": ["เงินช่วยเหลือกรณีคลอดบุตร"],
    "เงินช่วยเหลือกรณีครอบครัวเสียชีวิต": ["เงินช่วยเหลือกรณีครอบครัวเสียชีวิต"],
    "เงินช่วยเหลือกรณีพนักงานเสียชีวิต": ["เงินช่วยเหลือกรณีพนักงานเสียชีวิต"],
    "เงินช่วยเหลือกรณีประสบภัยพิบัติ": ["เงินช่วยเหลือกรณีประสบภัยพิบัติ"],
    "เงินช่วยเหลือกรณีต่าง ๆ": ["เงินช่วยเหลือ"],
    "กองทุนสำรองเลี้ยงชีพ": ["กองทุนสำรองเลี้ยงชีพ"],
    "เงินสะสมกองทุนสำรองเลี้ยงชีพ": ["เงินสะสมกองทุนสำรองเลี้ยงชีพ", "อัตราเงินสะสม", "เงินสะสม"],
    "เงินสมทบกองทุนสำรองเลี้ยงชีพ": ["เงินสมทบกองทุนสำรองเลี้ยงชีพ", "เงินสมทบ"],
    "ทุนการศึกษาบุตร": ["ทุนการศึกษาบุตร"],
    "ตรวจสุขภาพประจำปี": ["ตรวจสุขภาพประจำปี", "ตรวจสุขภาพ"],
    "เครื่องแบบพนักงาน": ["เครื่องแบบพนักงาน", "ชุดฟอร์ม"],
    "รถรับส่งพนักงาน": ["รถรับส่งพนักงาน", "รถรับส่ง"],
    "เงินกู้สวัสดิการ": ["เงินกู้สวัสดิการ"],
    # --- เงินเดือนและค่าตอบแทน ---
    "การจ่ายเงินเดือน": ["จ่ายเงินเดือน", "วันจ่ายเงินเดือน"],
    "เงินสมทบประกันสังคม": ["เงินสมทบประกันสังคม"],
    "ภาษีเงินได้บุคคลธรรมดา": ["ภาษีเงินได้บุคคลธรรมดา"],
    "สลิปเงินเดือน": ["สลิปเงินเดือน"],
    "บัญชีรับเงินเดือน": ["บัญชีรับเงินเดือน"],
    "ค่าล่วงเวลา": ["ค่าล่วงเวลา", "การทำงานล่วงเวลา", "ทำงานล่วงเวลา", "ค่าโอที"],
    "ค่าทำงานในวันหยุด": ["ค่าทำงานในวันหยุด", "การทำงานในวันหยุด", "ทำงานในวันหยุด"],
    "ค่าล่วงเวลาในวันหยุด": ["ค่าล่วงเวลาในวันหยุด", "การทำงานล่วงเวลาในวันหยุด", "ทำงานล่วงเวลาในวันหยุด"],
    "ค่าอาหารระหว่างทำงานล่วงเวลา": ["ค่าอาหารระหว่างทำงานล่วงเวลา", "ค่าอาหาร"],
    "การปรับเงินเดือนประจำปี": ["การปรับเงินเดือนประจำปี", "ปรับเงินเดือนประจำปี", "ขึ้นเงินเดือน"],
    "การปรับเงินเดือนกรณีเลื่อนตำแหน่ง": ["การปรับเงินเดือนกรณีเลื่อนตำแหน่ง", "การเลื่อนตำแหน่ง", "เลื่อนตำแหน่ง"],
    "โบนัสประจำปี": ["โบนัสประจำปี", "โบนัส"],
    "เบี้ยเลี้ยงเดินทางในประเทศ": ["เบี้ยเลี้ยงเดินทางในประเทศ"],
    "เบี้ยเลี้ยงเดินทางต่างประเทศ": ["เบี้ยเลี้ยงเดินทางต่างประเทศ"],
    "เบี้ยเลี้ยงเดินทาง": ["เบี้ยเลี้ยงเดินทาง", "เบี้ยเลี้ยง"],
    "ค่าเดินทาง": ["ค่าเดินทาง"],
    "ค่าชดเชยน้ำมัน": ["ค่าชดเชยน้ำมัน", "ค่าน้ำมัน"],
    "ค่าตำแหน่ง": ["ค่าตำแหน่ง"],
    "ค่ากะ": ["ค่ากะ"],
}

CONCEPTS: dict[str, list[str]] = {
    "เงินเดือนฐาน": ["เงินเดือนฐาน"],
    "อัตราค่าจ้างรายวัน": ["อัตราค่าจ้างรายวัน", "ค่าจ้างรายวัน"],
    "อัตราค่าจ้างรายชั่วโมง": ["อัตราค่าจ้างรายชั่วโมง", "ค่าจ้างรายชั่วโมง"],
    "ผลการประเมินการปฏิบัติงาน": ["ผลการประเมินการปฏิบัติงาน", "ประเมินผลการปฏิบัติงาน", "ผลการประเมิน"],
    "กองทุนเงินทดแทน": ["กองทุนเงินทดแทน"],
}

GROUPS: dict[str, list[str]] = {
    "พนักงานประจำ": ["พนักงานประจำ"],
    "พนักงานทดลองงาน": ["พนักงานทดลองงาน"],
    "พนักงานสัญญาจ้าง": ["พนักงานสัญญาจ้าง"],
    "พนักงานรายวัน": ["พนักงานรายวัน"],
    "พนักงานระดับปฏิบัติการ": ["พนักงานระดับปฏิบัติการ"],
    "ผู้บริหารระดับผู้จัดการขึ้นไป": ["ผู้บริหารระดับผู้จัดการขึ้นไป"],
    "ผู้บริหารระดับผู้จัดการแผนก": ["ผู้บริหารระดับผู้จัดการแผนก"],
    "ผู้บริหารระดับผู้จัดการฝ่าย": ["ผู้บริหารระดับผู้จัดการฝ่าย"],
    "พนักงานหญิง": ["พนักงานหญิง"],
    "พนักงานชาย": ["พนักงานชาย"],
    "พนักงานทุกคน": ["พนักงานทุกคน", "พนักงานทุกประเภท"],
    "พนักงานใหม่": ["พนักงานใหม่"],
    "ครอบครัวของพนักงาน": ["ครอบครัวของพนักงาน", "คู่สมรสและบุตร"],
    "สมาชิกกองทุน": ["สมาชิก"],
    "ทายาท": ["ทายาท"],
    "ผู้รับประโยชน์": ["ผู้รับประโยชน์"],
}

DOCUMENTS: dict[str, list[str]] = {
    "ใบรับรองแพทย์": ["ใบรับรองแพทย์"],
    "หนังสือรับรองการนอนโรงพยาบาล": ["หนังสือรับรองการนอนโรงพยาบาล"],
    "ใบเสร็จรับเงิน": ["ใบเสร็จรับเงินฉบับจริง", "ใบเสร็จรับเงิน"],
    "สำเนาทะเบียนสมรส": ["สำเนาทะเบียนสมรส"],
    "สำเนาสูติบัตร": ["สำเนาสูติบัตร"],
    "สำเนาใบมรณบัตร": ["สำเนาใบมรณบัตร"],
    "หนังสือรับรองจากวัด": ["หนังสือรับรองจากวัด"],
    "สำเนาหมายเรียก": ["สำเนาหมายเรียก"],
    "หลักสูตรหรือกำหนดการอบรม": ["หลักสูตรหรือกำหนดการอบรม"],
    "รายงานอุบัติเหตุจากการทำงาน": ["รายงานอุบัติเหตุจากการทำงาน"],
    "หนังสือรับรองความเสียหายจากหน่วยงานราชการ": ["หนังสือรับรองความเสียหายจากหน่วยงานราชการ"],
    "หนังสือรับรองการเป็นนักเรียนหรือนักศึกษา": ["หนังสือรับรองการเป็นนักเรียนหรือนักศึกษา"],
    "รายงานการเดินทาง": ["รายงานการเดินทาง"],
}

# kind: person -> ask "ใคร", unit -> ask "หน่วยงานใด"
AUTHORITIES: dict[str, tuple[str, list[str]]] = {
    "ผู้บังคับบัญชาชั้นต้น": ("person", ["ผู้บังคับบัญชาชั้นต้น", "หัวหน้างาน"]),
    "ผู้จัดการฝ่าย": ("person", ["ผู้จัดการฝ่าย"]),
    "ผู้อำนวยการฝ่ายทรัพยากรบุคคล": ("person", ["ผู้อำนวยการฝ่ายทรัพยากรบุคคล"]),
    "กรรมการผู้จัดการ": ("person", ["กรรมการผู้จัดการ"]),
    "ฝ่ายทรัพยากรบุคคล": ("unit", ["ฝ่ายทรัพยากรบุคคล", "ฝ่ายบุคคล"]),
    "ฝ่ายความปลอดภัย": ("unit", ["ฝ่ายความปลอดภัย"]),
    "คณะกรรมการกองทุน": ("unit", ["คณะกรรมการกองทุน"]),
    "คณะกรรมการบริษัท": ("unit", ["คณะกรรมการบริษัท"]),
    "สำนักงานประกันสังคม": ("unit", ["สำนักงานประกันสังคม"]),
}

CHANNELS: dict[str, list[str]] = {
    "ระบบ HR Self-Service": ["ระบบ HR Self-Service", "HR Self-Service"],
    "เครื่องบันทึกเวลา": ["เครื่องบันทึกเวลา"],
}

# Benefit -> category (fallback when the benefit is mentioned outside its home document)
BENEFIT_CATEGORY: dict[str, str] = {}
_names = list(BENEFITS)
_w0, _s0 = _names.index("ค่ารักษาพยาบาล"), _names.index("การจ่ายเงินเดือน")
for _i, _name in enumerate(_names):
    BENEFIT_CATEGORY[_name] = "leave" if _i < _w0 else ("welfare" if _i < _s0 else "salary")


@dataclass
class Gaz:
    surface: str
    canonical: str
    etype: str
    kind: str = ""


def _build_gazetteer() -> list[Gaz]:
    out: list[Gaz] = []
    for table, etype in ((BENEFITS, BENEFIT), (CONCEPTS, CONCEPT), (GROUPS, GROUP), (DOCUMENTS, DOCUMENT), (CHANNELS, CHANNEL)):
        for canon, aliases in table.items():
            for a in aliases:
                out.append(Gaz(a, canon, etype))
    for canon, (kind, aliases) in AUTHORITIES.items():
        for a in aliases:
            out.append(Gaz(a, canon, AUTHORITY, kind))
    out.sort(key=lambda g: -len(g.surface))  # longest match first
    return out


GAZETTEER = _build_gazetteer()


# ---------------------------------------------------------------- per-corpus extensions
# A corpus can bring its own HR vocabulary (JSON with the same tables as above) without touching the built-in
# ontology, so the original experiment on data/raw_docs extracts exactly the same entities as before.
_TABLES = ("BENEFITS", "CONCEPTS", "GROUPS", "DOCUMENTS", "AUTHORITIES", "CHANNELS", "BENEFIT_CATEGORY")
_BASE = {name: copy.deepcopy(globals()[name]) for name in _TABLES}
ACTIVE_EXTRA: str | None = None


def use_extra(path: str | Path | None = None) -> None:
    """Reset to the built-in ontology, then add the entities from `path` (a JSON file), if given."""
    global GAZETTEER, ACTIVE_EXTRA
    for name in _TABLES:  # mutate in place so other modules holding a reference see the change
        table = globals()[name]
        table.clear()
        table.update(copy.deepcopy(_BASE[name]))
    ACTIVE_EXTRA = None
    if path:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        for name in ("BENEFITS", "CONCEPTS", "GROUPS", "DOCUMENTS", "CHANNELS"):
            table = globals()[name]
            for canon, aliases in data.get(name, {}).items():
                merged = table.setdefault(canon, [])
                merged.extend(a for a in [canon, *aliases] if a not in merged)
        for canon, (kind, aliases) in data.get("AUTHORITIES", {}).items():
            AUTHORITIES[canon] = (kind, list(dict.fromkeys([canon, *aliases])))
        BENEFIT_CATEGORY.update(data.get("BENEFIT_CATEGORY", {}))
        ACTIVE_EXTRA = str(path)
    GAZETTEER = _build_gazetteer()


def configure(cfg: dict) -> None:
    """Apply the corpus-specific ontology named in the config (or reset to the built-in one)."""
    use_extra(cfg.get("paths", {}).get("ontology_extra") or None)


def find_mentions(text: str) -> list[dict]:
    """Greedy longest-match, non-overlapping gazetteer lookup."""
    taken = [False] * len(text)
    found = []
    for g in GAZETTEER:
        start = 0
        while True:
            i = text.find(g.surface, start)
            if i < 0:
                break
            j = i + len(g.surface)
            if not any(taken[i:j]):
                for k in range(i, j):
                    taken[k] = True
                found.append({"type": g.etype, "canonical": g.canonical, "surface": g.surface,
                              "start": i, "end": j, "kind": g.kind})
            start = i + 1
    found.sort(key=lambda m: m["start"])
    return found


def aliases_of(canonical: str) -> list[str]:
    for table in (BENEFITS, CONCEPTS, GROUPS, DOCUMENTS, CHANNELS):
        if canonical in table:
            return list(dict.fromkeys([canonical] + table[canonical]))
    if canonical in AUTHORITIES:
        return list(dict.fromkeys([canonical] + AUTHORITIES[canonical][1]))
    return [canonical]


def resolve_entity(name: str, etype: str | None = None, cutoff: float = 0.85) -> tuple[str, str, str]:
    """Map a free-text entity (e.g. from an LLM) to (canonical, type, kind). Unknown -> keep as-is."""
    name = re.sub(r"\s+", " ", name.strip())
    for g in GAZETTEER:
        if g.surface == name and (etype is None or g.etype == etype):
            return g.canonical, g.etype, g.kind
    pool = [g for g in GAZETTEER if etype is None or g.etype == etype]
    best = difflib.get_close_matches(name, [g.surface for g in pool], n=1, cutoff=cutoff)
    if best:
        g = next(g for g in pool if g.surface == best[0])
        return g.canonical, g.etype, g.kind
    return name, (etype or BENEFIT), ("unit" if name.startswith(("ฝ่าย", "คณะ", "สำนักงาน")) else "person")
