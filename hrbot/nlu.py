"""แยกเจตนา (intent) และข้อมูลในคำถามภาษาไทยแบบกฎ (regex) — ไม่ใช้ LLM เพื่อให้สาธิตได้ผลคงที่."""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field

from grapheval.thai import normalize
from grapheval.thaidate import find_dates, months_in

LEAVE_ALIASES = [  # ตรวจตามลำดับ: คำเฉพาะก่อนคำทั่วไป
    ("spouse", r"ภรรยาคลอด|เมียคลอด|แฟนคลอด|คู่สมรส(?:ที่)?คลอด|ช่วยเหลือคู่สมรส|ช่วยภรรยา|ช่วยเมีย|ลูกเพิ่งเกิด|ลูกเกิด"),
    ("childcare", r"ดูแลบุตร|ดูแลลูก"),
    ("maternity", r"ลาคลอด|คลอดบุตร|คลอดลูก|ตั้งครรภ์|ตรวจครรภ์"),
    ("sterilization", r"ทำหมัน"),
    ("religious", r"บวช|อุปสมบท|ฮัจญ์|ประกอบพิธีทางศาสนา|พิธีทางศาสนา"),
    ("marriage", r"แต่งงาน|ลาสมรส|ลาเพื่อสมรส|จดทะเบียนสมรส"),
    ("funeral", r"งานศพ|จัดการศพ"),
    ("birthday", r"วันเกิด"),
    ("military", r"ทหาร"),
    ("training", r"ฝึกอบรม|ลาอบรม|ไปอบรม|ลาไปเรียน"),
    ("unpaid", r"ไม่รับค่าจ้าง|ลาโดยไม่ได้รับค่าจ้าง"),
    ("sick", r"ลาป่วย|(?<!ผู้)ป่วย(?!นอก|ใน)|ไม่สบาย|ลาไปหาหมอ|ลาไปโรงพยาบาล"),
    ("business", r"ลากิจ|กิจธุระ|ลาธุระ|ติดธุระ"),
    ("annual", r"พักร้อน|พักผ่อนประจำปี|ลาพักผ่อน|ลาพัก(?!ฟื้น)|เที่ยว"),
]
PRONOUN = re.compile(r"ฉัน|ผม|ดิฉัน|หนู|ตัวเอง|กู|ข้าพเจ้า|ของเรา|เราจะ|เรายัง|เราลา|เรามี")
SOFT_PERSONAL = re.compile(r"ปีนี้|ตอนนี้|เหลือ|คงเหลือ")
GENERIC = re.compile(r"พนักงาน|ระเบียบ|หลักเกณฑ์|ทั่วไป|กรณี|ผู้ที่|ผู้ใด|สมาชิก|ลูกจ้าง|บริษัท(?:กำหนด|จ่าย|จะ|มี|ให้)|"
                     r"ผู้จัดการฝ่าย|หัวหน้างาน|ผู้บังคับบัญชา")


HOLIDAY_ALIASES = [  # ชื่อเรียกทั่วไป -> ชื่อในประกาศวันหยุด (HR-LV-02)
    (r"ปีใหม่|วันขึ้นปีใหม่", "วันขึ้นปีใหม่"), (r"มาฆ", "วันมาฆบูชา"), (r"จักรี", "วันจักรี"), (r"สงกรานต์", "วันสงกรานต์"),
    (r"วันแรงงาน", "วันแรงงานแห่งชาติ"), (r"ฉัตรมงคล", "วันฉัตรมงคล"), (r"วิสาข", "วันวิสาขบูชา"),
    (r"วันแม่", "วันแม่แห่งชาติ"), (r"วันพ่อ", "วันพ่อแห่งชาติ"), (r"อาสาฬห", "วันอาสาฬหบูชา"), (r"ปิยมหาราช|วันปิยะ", "วันปิยมหาราช"),
    (r"วันสิ้นปี|สิ้นปี", "วันสิ้นปี"), (r"พระราชินี|ราชินี", "วันเฉลิมพระชนมพรรษาสมเด็จพระนางเจ้าฯ พระบรมราชินี"),
    (r"วันเฉลิม(?!.*ราชินี)|พระเจ้าอยู่หัว|ในหลวง", "วันเฉลิมพระชนมพรรษาพระบาทสมเด็จพระเจ้าอยู่หัว"),
]


def holiday_of(t: str) -> str | None:
    for pat, name in HOLIDAY_ALIASES:
        if re.search(pat, t):
            return name
    return None


@dataclass
class Parse:
    text: str
    intent: str
    leave_type: str | None = None
    dates: list[tuple[dt.date, dt.date]] = field(default_factory=list)
    half: str | None = None
    months: list[int] = field(default_factory=list)
    others: list[dict] = field(default_factory=list)
    personal: bool = False
    days_hint: float | None = None
    holiday: str | None = None


def leave_type_of(t: str) -> str | None:
    if re.search(r"ค่ารักษา|เบิก", t) and not re.search(r"ลา(?!ภ)|หยุด", t):
        return None   # "เบิกค่ารักษาพยาบาลผู้ป่วยนอก" ไม่ใช่เรื่องการลา
    for typ, pat in LEAVE_ALIASES:
        if re.search(pat, t):
            return typ
    return None


def _half(t: str) -> str | None:
    if re.search(r"ครึ่งวัน(?:เช้า)?|ครึ่งเช้า|ช่วงเช้า", t):
        return "PM" if re.search(r"ครึ่งวันบ่าย|ครึ่งบ่าย|ช่วงบ่าย", t) else "AM"
    if re.search(r"ครึ่งวันบ่าย|ครึ่งบ่าย|ช่วงบ่าย", t):
        return "PM"
    return None


def _days_hint(t: str) -> float | None:
    m = re.search(r"(\d+(?:\.\d)?)\s*วัน", t)
    return float(m.group(1)) if m else None


def parse(text: str, today: dt.date, store=None, me: str | None = None) -> Parse:
    t = normalize(text).strip()
    low = t.lower()
    p = Parse(text=t, intent="policy", leave_type=leave_type_of(t), dates=find_dates(t, today), half=_half(t),
              months=months_in(t), others=store.mentioned(t, exclude=me) if store else [])
    pron, generic = bool(PRONOUN.search(t)), bool(GENERIC.search(t))
    p.personal = pron or (bool(SOFT_PERSONAL.search(t)) and not generic)
    policy_like = generic and not pron      # "พนักงานฝ่ายผลิตลาได้กี่วันช่วง 15–31 ธ.ค." = คำถามระเบียบ
    p.days_hint = _days_hint(t)
    asks_count = re.search(r"กี่วัน|ใช้วันลา|หักวันลา|นับเป็น|นับกี่|เสียวันลา|ใช้สิทธิ์กี่|คิดเป็นกี่", t)
    wants_request = re.search(r"ขอลา|ยื่นลา|ยื่นใบลา|ส่งใบลา|ขอยื่น|อยากลา|จะลา|ขอหยุด|ลาให้หน่อย|บันทึกลา|บันทึกใบลา|แจ้งลา", t)
    asks_q = re.search(r"ไหม|มั้ย|หรือเปล่า|หรือไม่|รึเปล่า|เปล่า|ได้หรือ|\?|กี่|เท่าไร|เท่าไหร่|อะไร|ไหน|เมื่อไร|เมื่อไหร่|ยังไง|อย่างไร", t)

    def intent(name: str) -> Parse:
        p.intent = name
        return p

    if re.fullmatch(r"(?:สวัสดี|หวัดดี|ดีจ้า|ดีครับ|ดีค่ะ|hello|hi|hey)\s*(?:ครับ|ค่ะ|คะ|จ้า|นะ)?\s*[!.]*", low):
        return intent("greeting")
    if re.search(r"ทำอะไรได้|ช่วยอะไรได้|ถามอะไรได้|วิธีใช้|ใช้งานยังไง|เมนู|help", low):
        return intent("help")
    if p.others and not re.search(r"อีเมล|email|ติดต่อ|ตำแหน่ง|อยู่ฝ่าย|เบอร์ภายใน", t):
        return intent("about_other")
    if p.others:
        return intent("directory")
    if policy_like and not wants_request:
        return p   # คำถามระเบียบทั่วไป ("พนักงานที่...", "บริษัทกำหนด...") -> ค้นระเบียบ (RAG)
    if re.search(r"ยกเลิก(?:ใบ)?ลา|ยกเลิกใบ|ขอยกเลิก", t):
        return intent("cancel_leave")
    if re.search(r"ใบลา(?:ที่)?รอ(?:ฉัน|ผม|ดิฉัน)?\s*อนุมัติ|รายการ(?:ที่)?รออนุมัติ|ที่(?:ฉัน|ผม|ดิฉัน)ต้องอนุมัติ|อนุมัติใบลา(?:ให้)?(?:ลูก|ทีม|น้อง)|"
                 r"ใบลาของลูกทีม|ใบลาลูกทีม|คำขอลา(?:ที่)?รอ", t) and not re.search(r"ของ(?:ฉัน|ผม|ดิฉัน)|ภายใน|กี่วัน", t):
        return intent("approvals")
    if re.search(r"ลูกทีม|ลูกน้อง|ทีม(?:ของ)?(?:ฉัน|ผม|เรา)|คนในทีม|ในแผนก|ใครลา|ใครหยุด", t):
        return intent("team_leave")
    if pron and re.search(r"ใคร(?:เป็น)?(?:คน|ผู้)?อนุมัติ|ผู้อนุมัติ|อนุมัติโดยใคร|ขออนุมัติ(?:จาก|กับ)ใคร|ให้ใครอนุมัติ|หัวหน้า(?:ของ)?(?:ฉัน|ผม|ดิฉัน)(?:คือ)?ใคร|ใครคือหัวหน้า", t):
        return intent("approver")
    if re.search(r"สถานะ|อนุมัติ(?:หรือ)?ยัง|อนุมัติแล้วหรือ|ใบลา(?:ของ)?(?:ฉัน|ผม|ดิฉัน)|ใบลาล่าสุด|ประวัติการลา|ใบลาที่ยื่น", t):
        return intent("leave_status")
    if p.dates and policy_like:
        p.dates = []
    if wants_request and p.dates and not asks_count and not re.search(r"ได้ไหม|ได้มั้ย|ได้หรือเปล่า|ได้หรือไม่", t):
        return intent("request_leave")
    if p.dates and (asks_count or (wants_request and asks_q)):
        return intent("workdays_in_range")
    if p.dates and re.search(r"หยุด|ทำงาน|เข้างาน|วันหยุด|เข้ากะ|กะอะไร|ต้องมา", t):
        return intent("day_check")
    if wants_request and not p.dates and p.leave_type and not asks_q:
        return intent("request_leave")
    p.holiday = holiday_of(t)
    if p.holiday and not p.dates and not p.leave_type and re.search(r"วันไหน|วันอะไร|วันที่|เมื่อไร|เมื่อไหร่|ตรงกับ|หยุด|ชดเชย", t):
        return intent("holiday_named")
    if re.search(r"(?:นับ(?:เป็น)?วันลา|นับรวม|นับด้วย|นับไหม|นับหรือ)", t) and not p.dates:
        return p   # หลักการนับวันลา -> ระเบียบ HR-LV-08
    if re.search(r"(?:อายุงาน|ทำงาน(?:มา)?|อยู่มา|ทำมา)\s*(?:ได้\s*)?(\d+)\s*ปี", t) and re.search(r"พักร้อน|พักผ่อน|ลาพัก", t) \
            and not re.search(r"ฉัน|ผม|ดิฉัน", t):
        return intent("annual_tier")
    if p.personal and re.search(r"ทดลองงาน|ผ่านโปร|โปรบ|พ้นโปร|ติดโปร|\bโปร\b", t):
        return intent("probation")
    if re.search(r"วันหยุด(?:นักขัตฤกษ์|ตามประเพณี|บริษัท|ยาว)?\s*(?:ถัดไป|ครั้งถัดไป|ครั้งหน้า|ต่อไป|ครั้งต่อไป|ที่จะถึง|ใกล้|อันต่อไป|เร็ว)|หยุดยาว|หยุดครั้งต่อไป", t):
        return intent("holiday_next")
    if re.search(r"วันหยุดประจำสัปดาห์|หยุดประจำสัปดาห์|หยุดวัน(?:อะไร|ไหน)|ทำงานวัน(?:อะไร|ไหน)|เวลาทำงาน(?:ของ)?(?:ฉัน|ผม)|เข้างานกี่โมง|เลิกงานกี่โมง|ทำงานกี่โมง", t):
        return intent("weekly_off")
    if re.search(r"กะ(?:อะไร|ไหน)|เข้ากะ|กะเช้า|กะบ่าย|ตารางกะ", t) and not p.leave_type:
        return intent("shift")
    if re.search(r"(?:ขอ|เพิ่ม|อยากได้)วันหยุด(?:เพิ่ม)?|วันหยุด\S*เพิ่ม|หยุดเพิ่ม", t) and not p.dates and not p.leave_type:
        return intent("extra_holiday")
    if re.search(r"วันหยุดนักขัตฤกษ์|วันหยุดตามประเพณี|ปฏิทินวันหยุด|วันหยุดชดเชย|วันหยุด(?:ของ)?บริษัท|วันหยุดปี|วันหยุดเดือน|วันหยุด(?:มี)?อะไรบ้าง|หยุดกี่วัน", t):
        return intent("holiday_list")
    if re.search(r"(?:สะสม|ยกยอด|ยกมา|ยกไป|ปีที่แล้ว|ปีก่อน|ปีหน้า|ปีถัดไป|ค้าง|ทบ)", t) and (p.leave_type in (None, "annual")) \
            and re.search(r"ลา|พักร้อน|พักผ่อน", t):
        return intent("carry_over")
    if re.search(r"สรุปวันลา|สรุปสิทธิ์|วันลา(?:ทั้งหมด)?(?:ของ)?(?:ฉัน|ผม|ดิฉัน)|สิทธิ์(?:การ)?ลา(?:ทั้งหมด|ของฉัน|ของผม)|วันลาคงเหลือ(?:ทั้งหมด)?$|วันลาเหลือเท่าไร", t) \
            and p.leave_type is None:
        return intent("leave_summary")
    if p.leave_type in ("birthday", "maternity", "spouse", "religious", "childcare") and p.personal:
        return intent(p.leave_type)
    if p.leave_type in ("annual", "sick", "business") and p.personal and not policy_like:
        kind = ("remaining" if re.search(r"เหลือ|คงเหลือ|ใช้ได้อีก|ลาได้อีก|ยังลาได้|ยังเหลือ|เหลืออยู่", t) else
                "used" if re.search(r"ใช้ไป|ไปแล้ว|ใช้แล้ว|ลาไป|ใช้สิทธิ์ไป|ลามาแล้ว|(?:ป่วย|กิจ|ร้อน|ผ่อน|ธุระ|ประจำปี)ไป|ไปกี่วัน|ไปทั้งหมด", t) else "entitlement")
        return intent(f"{p.leave_type}_{kind}")
    if re.search(r"เงินเดือน(?:ของ)?(?:ฉัน|ผม|ดิฉัน)|ค่าจ้าง(?:ของ)?(?:ฉัน|ผม|ดิฉัน)|ฉันได้เงินเดือน|ผมได้เงินเดือน|ประกันสังคม(?:ของ)?(?:ฉัน|ผม)|หักประกันสังคม(?:ฉัน|ผม)?(?:เดือนละ)?\s*(?:เท่า|กี่)", t):
        return intent("salary_self")
    if re.search(r"อายุงาน(?:ของ)?(?:ฉัน|ผม|ดิฉัน)|(?:ฉัน|ผม|ดิฉัน)(?:เริ่ม)?(?:ทำ)?งาน(?:มา)?(?:กี่ปี|นานเท่าไร|ตั้งแต่)|ข้อมูล(?:ของ)?(?:ฉัน|ผม|ดิฉัน)|ตำแหน่ง(?:ของ)?(?:ฉัน|ผม)|ฉันคือใคร|ผมคือใคร", t):
        return intent("profile")
    return p
