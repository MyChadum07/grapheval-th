"""HR chatbot engine: ข้อมูลรายบุคคล (กฎ + ข้อมูลพนักงานจำลอง) + ค้นระเบียบด้วย RAG (BM25 จาก GraphEval-TH).

answer(question, emp_id) -> {"answer", "intent", "sources", "retrieved", "selected_clauses", "data", "actions"}
รูปแบบผลลัพธ์เข้ากันได้กับตัวประเมินของ GraphEval-TH (retrieved = section, selected_clauses = clause ที่อ้างอิง)
"""
from __future__ import annotations

import datetime as dt
import re

from grapheval.corpus import load_corpus
from grapheval.rag import RagChatbot
from grapheval.thaidate import MONTHS, fmt, fmt_range, weekday_th
from hrbot import COMPANY_DIR, __version__
from grapheval.thai import tokenize
from hrbot.nlu import Parse, leave_type_of, parse
from hrbot.rules import CALENDAR_DAY_TYPES, LEAVE_TYPES, Record, Rules, fmt_days, fmt_tenure, tenure
from hrbot.store import HRStore

STATUS_TH = {"approved": "อนุมัติแล้ว", "pending": "รออนุมัติ", "rejected": "ไม่อนุมัติ", "cancelled": "ยกเลิกแล้ว"}
# พจนานุกรมคำพ้อง: ภาษาพูดของพนักงาน -> ถ้อยคำในระเบียบ (ขยายคำค้นก่อนส่งให้ BM25)
SYNONYMS = [
    (r"พักร้อน", "ลาพักผ่อนประจำปี"), (r"ลากิจ(?!ธุระ)", "ลากิจธุระ"), (r"บวช|อุปสมบท|ฮัจญ์", "ลาเพื่อประกอบพิธีทางศาสนา"),
    (r"เมียคลอด|ภรรยาคลอด|แฟนคลอด|ลูกเกิด", "ลาเพื่อช่วยเหลือคู่สมรสที่คลอดบุตร"), (r"แต่งงาน", "ลาเพื่อสมรส"),
    (r"ลาคลอด", "ลาคลอดบุตร"), (r"ลูกป่วย|ดูแลลูก", "ลาเพื่อดูแลบุตร บุตรเจ็บป่วย"),
    (r"OPD|โอพีดี|ค่าหมอ|หาหมอ", "ค่ารักษาพยาบาลผู้ป่วยนอก"), (r"ทำฟัน|หมอฟัน|ขูดหินปูน|ถอนฟัน", "ค่าทันตกรรม"),
    (r"แว่น", "ค่าแว่นสายตา"), (r"ออฟฟิศ", "พนักงานสำนักงาน"), (r"เงินเดือนออก|เงินเดือนเข้า|เงินออก", "บริษัทจ่ายเงินเดือน"),
    (r"โอที|\bOT\b", "ค่าล่วงเวลา ทำงานล่วงเวลา"), (r"วันธรรมดา", "วันทำงาน"), (r"ใบหมอ|ใบแพทย์", "ใบรับรองแพทย์"),
    (r"โปร(?!แกรม|โมชั่น)", "ทดลองงาน"), (r"ยกไป|เก็บไว้ใช้|ปีหน้า|ทบ", "สะสมไปใช้ในปีถัดไป"),
    (r"วันหยุดนักขัตฤกษ์", "วันหยุดตามประเพณี"), (r"หัวหน้า(?!งาน|กะ)", "ผู้บังคับบัญชาชั้นต้น"),
    (r"ไม่มาทำงาน|โดดงาน", "การขาดงาน"), (r"กองทุน(?!สำรอง)|PVD|พีวีดี", "กองทุนสำรองเลี้ยงชีพ"),
    (r"ติดกัน", "ติดต่อกัน"), (r"แจ้งล่วงหน้า|ยื่นล่วงหน้า", "ยื่นขอลาล่วงหน้า"), (r"อดเบี้ยขยัน|ไม่ได้เบี้ยขยัน", "ไม่ได้รับเบี้ยขยัน"),
    (r"หยุดชดเชย", "วันหยุดชดเชย วันทำงานถัดไป"), (r"ได้เงินกี่|ได้ค่าจ้างกี่", "ได้รับค่าจ้าง"),
    (r"อนุมัติภายใน|อนุมัติกี่วัน|อนุมัติช้า", "ผู้อนุมัติต้องพิจารณาใบลาภายใน"),
    (r"นับเป็นวันลา|นับวันลา|นับรวม", "การนับวันลา นับเฉพาะวันทำงาน ไม่นับวันหยุด"),
]

# ชนิดคำตอบที่คำถามต้องการ -> รูปแบบในข้อระเบียบ (ใช้จัดลำดับข้อความที่ดึงมา)
ANSWER_TYPES = [
    (r"ใคร|ผู้ใด|หน่วยงานใด", r"ผู้บังคับบัญชา|ผู้จัดการ|กรรมการผู้จัดการ|ฝ่ายทรัพยากรบุคคล|ผู้อนุมัติ"),
    (r"เปอร์เซ็นต์|ร้อยละ|%", r"ร้อยละ\s*\d"),
    (r"กี่เท่า", r"\d+(?:\.\d+)?\s*เท่า"),
    (r"(?:กี่บาท|เท่าไห?ร่|เท่าไร)", r"\d[\d,]*\s*บาท"),
    (r"กี่วัน", r"\d+(?:\.\d+)?\s*วัน"),
    (r"กี่ชั่วโมง", r"\d+\s*ชั่วโมง"),
    (r"กี่ครั้ง", r"\d+\s*ครั้ง"),
    (r"วันที่เท่า|วันไหน|เมื่อไร|เมื่อไหร่|ตอนไหน", r"วันที่\s*\d+|ภายใน|เดือน"),
]


def expand_query(q: str) -> str:
    extra = [rep for pat, rep in SYNONYMS if re.search(pat, q)]
    return q + (" " + " ".join(extra) if extra else "")


UNSUPPORTED_PERSONAL = re.compile(r"เบิก|ค่ารักษา|ทันตกรรม|แว่น|กองทุน|สมทบ|เงินสะสม|เบี้ยขยัน|โอที|OT|ล่วงเวลา|ค่ากะ|"
                                  r"โบนัส|ขึ้นเงินเดือน|ปรับเงินเดือน|ทำงานในวันหยุด|เบี้ยเลี้ยง|ค่าน้ำมัน", re.I)


# คำถามนอกเรื่อง HR: คะแนน BM25 ต่ำมาก หรือต่ำและไม่มีคำศัพท์ HR เลย
# (วัด 2026-11-25: คำถามในชุดทดสอบทุกชุดได้คะแนน >= 5.2, คำถามนอกเรื่องตัวอย่าง <= 4.6)
HR_WORDS = re.compile(r"ลา(?!ภ|ย)|หยุด|สวัสดิการ|เงินเดือน|ค่าจ้าง|ค่าแรง|โอที|\bOT\b|ล่วงเวลา|เบิก|ประกัน|กองทุน|โบนัส|"
                      r"ประเมิน|ทดลองงาน|เข้ากะ|ค่ากะ|กะ(?:เช้า|บ่าย|ดึก|งาน)|เข้างาน|เวลางาน|ระเบียบ|สิทธิ|\bHR\b|"
                      r"ทรัพยากรบุคคล|เบี้ย|ค่า(?:รักษา|ตำแหน่ง|ครองชีพ|เดินทาง|ทันต)|ใบลา|สลิป|อนุมัติ|ลาออก|เกษียณ", re.I)
OFF_TOPIC_HARD, OFF_TOPIC_SOFT = 3.0, 5.0
THANKS = re.compile(r"ขอบคุณ|ขอบใจ|thank|แต๊งกิ้ว|โอเค|ok\b|เข้าใจแล้ว|ได้เลย|^\s*5{3,}\s*$", re.I)


def th_type(t: str) -> str:
    return LEAVE_TYPES.get(t, (t, ""))[0]


class Reply:
    def __init__(self, intent: str):
        self.intent, self.lines, self.clauses, self.data, self.actions = intent, [], [], {}, []

    def ref(self, *cids: str) -> str:
        for c in cids:
            if c not in self.clauses:
                self.clauses.append(c)
        if len(cids) == 1:
            doc, n = cids[0].split("#")
            return f"({doc} ข้อ {n})"
        doc = cids[0].split("#")[0]
        if all(c.startswith(doc + "#") for c in cids):
            return f"({doc} ข้อ {', '.join(c.split('#')[1] for c in cids)})"
        return "(" + ", ".join(f"{c.split('#')[0]} ข้อ {c.split('#')[1]}" for c in cids) + ")"

    def add(self, line: str) -> "Reply":
        self.lines.append(line)
        return self


class HRBot:
    def __init__(self, store: HRStore | None = None, bugs: dict | None = None, writer=None, answer_mode: str = "rules"):
        self.store = store or HRStore()
        self.bugs = bugs if bugs is not None else {"tenure": False, "calendar": False}
        self.writer = writer                  # hrbot.llm_writer.AnswerWriter (โหมด LLM) หรือ None
        self.answer_mode = answer_mode        # "rules" | "llm" — ใช้กับทุกคำถามที่ไม่ได้ระบุ mode มาเอง
        self.corpus = load_corpus(COMPANY_DIR / "policies")
        self.rag = RagChatbot(self.corpus, top_k=3, answer_clauses=2)

    # ------------------------------------------------------------------ helpers
    @property
    def rules(self) -> Rules:
        return Rules(self.store.company, self.store.employees, self.bugs)

    @property
    def today(self) -> dt.date:
        return self.store.today

    @property
    def year_th(self) -> int:
        return self.store.company["leave_year"] + 543

    def name(self, e: dict | None, full: bool = False, pos: bool = False) -> str:
        if not e:
            return "-"
        s = f"คุณ{e['first_name']}" + (f" {e['last_name']}" if full else "")
        return s + (f" ({e['position']})" if pos else "")

    def recs(self) -> list[Record]:
        return self.store.records()

    def _rng(self, a: str, b: str) -> str:
        return fmt_range(dt.date.fromisoformat(a), dt.date.fromisoformat(b))

    def source(self, cid: str) -> dict:
        c = self.corpus.clauses[cid]
        d = self.corpus.docs[c.doc_id]
        return {"id": cid, "doc_id": c.doc_id, "doc_title": d.title, "section": self.corpus.sections[c.section_id].title,
                "text": c.text}

    # ------------------------------------------------------------------ entry point
    def answer(self, question: str, emp_id: str | None = None, mode: str | None = None, **_ctx) -> dict:
        emp = self.store.employees.get(emp_id or "") or self.store.employees["E09"]
        p = parse(question, self.today, self.store, emp["emp_id"])
        if p.intent == "policy" and self.off_topic(p.text):
            p.intent = "off_topic"
        intent = p.intent
        fn = getattr(self, f"h_{intent}", None)
        if fn is None and re.fullmatch(r"(annual|sick|business)_(remaining|used|entitlement)", intent):
            fn = getattr(self, f"h_{intent.split('_')[0]}")
        r = Reply(intent)
        (fn or self.h_policy)(p, emp, r)
        secs = list(dict.fromkeys(self.corpus.clauses[c].section_id for c in r.clauses if c in self.corpus.clauses))
        out = {"answer": "\n".join(r.lines), "intent": intent, "emp_id": emp["emp_id"],
               "sources": [self.source(c) for c in r.clauses if c in self.corpus.clauses],
               "retrieved": r.data.pop("_retrieved", secs), "selected_clauses": list(r.clauses),
               "data": r.data, "actions": r.actions, "mode": f"hrbot-{__version__} (rules+RAG)"}
        if (mode or self.answer_mode) == "llm":
            self._llm_rewrite(question, emp, intent, r, out)
        return out

    def _llm_rewrite(self, question: str, emp: dict, intent: str, r: Reply, out: dict) -> None:
        from hrbot.llm_writer import SKIP_INTENTS

        blocked = r.data.get("privacy", {}).get("blocked")
        if intent in SKIP_INTENTS or blocked:          # by design, not a failure (UI shows it in neutral colour)
            why = ("การปฏิเสธข้อมูลส่วนบุคคลไม่ผ่าน LLM" if blocked else
                   "" if intent in ("greeting", "help") else
                   "รายการวันหยุดแสดงจากปฏิทินบริษัทโดยตรง" if intent == "holiday_list" else
                   "การยื่น/ยกเลิก/อนุมัติ/ติดตามใบลาไม่ผ่าน LLM")
            out["llm"] = {"used": False, "skipped": True, "reason": why}
            return
        if not self.writer:
            out["llm"] = {"used": False, "reason": "ยังไม่ได้ตั้งค่า LLM (python -m hrbot setup)"}
            return
        kind = intent if intent in ("policy", "off_topic") else "personal"
        facts = [ln for ln in r.lines if kind == "personal" or ln.startswith("หมายเหตุ")]
        clauses = [(c, self.corpus.clauses[c].text) for c in r.clauses if c in self.corpus.clauses][:6]
        who = f"คุณ{emp['first_name']} {emp['position']}"
        res = self.writer.write(question, who, facts, clauses, kind)
        out["llm"] = res["meta"]
        if res["text"]:
            out["answer"] = res["text"]
            out["mode"] = f"hrbot-{__version__} (rules+RAG+LLM:{res['meta']['provider']}/{res['meta']['model']})"

    # ------------------------------------------------------------------ small talk
    def h_greeting(self, p, emp, r):
        r.add(f"สวัสดีค่ะ {self.name(emp)} ฉันคือผู้ช่วย HR ของ{self.store.company['company']['name']}")
        r.add("ถามเรื่องวันลาคงเหลือ วันหยุดของคุณ การยื่นใบลา หรือระเบียบสวัสดิการต่าง ๆ ได้เลยค่ะ")
        r.actions.append({"type": "suggest", "items": ["ฉันเหลือวันลาพักร้อนกี่วัน", "วันหยุดถัดไปของฉันคือวันไหน",
                                                        "ถ้าลา 4–8 ธ.ค. ใช้วันลากี่วัน"]})

    def off_topic(self, text: str) -> bool:
        hits = self.rag.retrieve(expand_query(text))
        top = hits[0][1] if hits else 0.0
        return top < OFF_TOPIC_HARD or (top < OFF_TOPIC_SOFT and not HR_WORDS.search(text))

    def h_off_topic(self, p, emp, r):
        if THANKS.search(p.text):
            r.add("ยินดีค่ะ ถ้ามีเรื่องวันลา วันหยุด เงินเดือน หรือสวัสดิการให้ช่วยอีก ถามได้เลยนะคะ")
            return
        r.add("ขออภัยค่ะ เรื่องนี้อยู่นอกขอบเขตของแชทบอท HR ของบริษัท จึงยังไม่มีข้อมูลให้ค่ะ")
        r.add("ถามเรื่องวันลา วันหยุด เงินเดือนและค่าตอบแทน หรือสวัสดิการของบริษัทได้เลยค่ะ")
        r.actions.append({"type": "suggest", "items": ["ฉันเหลือวันลาพักร้อนกี่วัน", "วันหยุดถัดไปของฉันคือวันไหน",
                                                        "เบิกค่ารักษาพยาบาลได้ปีละเท่าไหร่"]})

    def h_help(self, p, emp, r):
        r.add("ตัวอย่างสิ่งที่ถามได้ค่ะ")
        for s in ("• วันลาคงเหลือ: \"ฉันเหลือวันลาพักร้อนกี่วัน\" / \"สรุปวันลาของฉัน\"",
                  "• วันหยุด: \"วันหยุดถัดไปของฉัน\" / \"วันที่ 7 ธ.ค. ฉันหยุดไหม\" / \"ฉันหยุดวันไหน\"",
                  "• คำนวณวันลา: \"ถ้าลา 4–8 ธ.ค. ใช้วันลากี่วัน\"",
                  "• ยื่นใบลา: \"ขอลาพักร้อน 21–22 ธ.ค.\" / \"ขอลาป่วยพรุ่งนี้ครึ่งวันเช้า\"",
                  "• สถานะ/ผู้อนุมัติ: \"ใบลาของฉันอนุมัติหรือยัง\" / \"ใครอนุมัติใบลาของฉัน\"",
                  "• ระเบียบ: \"ลาป่วยกี่วันต้องมีใบรับรองแพทย์\" / \"ค่าล่วงเวลาวันหยุดกี่เท่า\""):
            r.add(s)
        if "manager" in emp["roles"]:
            r.add("• สำหรับหัวหน้างาน: \"ใบลาที่รออนุมัติ\" / \"ทีมฉันใครลาบ้างสัปดาห์นี้\"")

    # ------------------------------------------------------------------ privacy
    def _in_chain(self, boss: dict, emp: dict) -> bool:
        cur, seen = emp, set()
        while cur and cur.get("supervisor_id") and cur["emp_id"] not in seen:
            seen.add(cur["emp_id"])
            if cur["supervisor_id"] == boss["emp_id"]:
                return True
            cur = self.store.employees.get(cur["supervisor_id"])
        return False

    def h_about_other(self, p, me, r):
        other = p.others[0]
        t = p.text
        salaryish = re.search(r"เงินเดือน|ค่าจ้าง|รายได้|โบนัส|เกรด|ผลการประเมิน|ขึ้นเงินเดือน|สลิป|กองทุน", t)
        personalish = re.search(r"วันเกิด|อายุ(?!งาน)|ที่อยู่|เบอร์(?!ภายใน)|โทร|บ้าน|ครอบครัว|แต่งงาน|ท้อง|ตั้งครรภ์|ป่วยเป็น|โรค", t)
        is_hr = "hr" in me["roles"]
        can_leave = is_hr or self._in_chain(me, other) or me["emp_id"] == "E01"
        can_salary = me["emp_id"] in ("E01", "E02")
        topic = "เงินเดือน/ค่าตอบแทน" if salaryish else "ส่วนบุคคล" if personalish else "การลา"
        allowed = can_salary if salaryish else (is_hr if personalish else can_leave)
        if not allowed:
            r.add(f"ขออภัยค่ะ ไม่สามารถเปิดเผยข้อมูล{topic}ของ{self.name(other)}ได้")
            r.add("ข้อมูลส่วนบุคคลของพนักงานเปิดเผยได้เฉพาะเจ้าของข้อมูล หัวหน้างานตามสายบังคับบัญชา (เฉพาะข้อมูลการลา) "
                  "และฝ่ายทรัพยากรบุคคลเท่านั้น หากจำเป็นต้องใช้ข้อมูลโปรดติดต่อฝ่ายทรัพยากรบุคคล")
            r.data["privacy"] = {"blocked": True, "subject": other["emp_id"], "topic": topic}
            return
        if salaryish:
            pay = f"{other['salary']:,} บาท/เดือน" if "salary" in other else f"{other['daily_wage']:,} บาท/วัน"
            r.add(f"(สิทธิ์ผู้บริหาร/ผู้จัดการฝ่ายบุคคล) ค่าจ้างฐานของ{self.name(other, True)}: {pay}")
            return
        b = self.rules.annual_balance(other, self.recs(), self.today)
        r.add(f"ข้อมูลการลาของ{self.name(other, True)} ({other['position']}) ปี {self.year_th}")
        r.add(f"• ลาพักผ่อนประจำปี: สิทธิ์ {fmt_days(b['entitlement']['days'])} วัน ใช้ไป {fmt_days(b['used_total'])} วัน "
              f"คงเหลือ {fmt_days(b['remaining'])} วัน")
        upcoming = [x for x in self.recs() if x.emp_id == other["emp_id"] and x.end >= self.today
                    and x.status in ("approved", "pending")]
        for x in sorted(upcoming, key=lambda x: x.start):
            r.add(f"• {th_type(x.type)} {fmt_range(x.start, x.end)} — {STATUS_TH[x.status]}")
        r.data["privacy"] = {"blocked": False, "subject": other["emp_id"], "basis": "hr" if is_hr else "chain"}

    def h_directory(self, p, me, r):
        for o in p.others[:3]:
            dept = self.store.company["departments"][o["department"]]["name"]
            r.add(f"{self.name(o, True)} — {o['position']} {dept} · อีเมล {o['email']}")

    # ------------------------------------------------------------------ annual leave
    def h_annual(self, p, emp, r):
        b = self.rules.annual_balance(emp, self.recs(), self.today)
        ent = b["entitlement"]
        E, U, R = ent["days"], b["used_total"], b["remaining"]
        kind = p.intent.split("_")[1] if "_" in p.intent else "remaining"
        yth = self.year_th
        cite = r.ref(ent["clause"])
        if E == 0:
            r.add(f"ปี {yth} คุณยังไม่มีสิทธิ์ลาพักผ่อนประจำปี (คงเหลือ 0 วัน) — {ent['basis']} {cite}")
        elif kind == "remaining":
            r.add(f"คุณเหลือวันลาพักผ่อนประจำปี {fmt_days(R)} วันทำการ (ปี {yth})")
        elif kind == "used":
            r.add(f"ปี {yth} คุณลาพักผ่อนประจำปีไปแล้ว {fmt_days(U)} วันทำการ")
        else:
            r.add(f"ปี {yth} คุณมีสิทธิ์ลาพักผ่อนประจำปี {fmt_days(E)} วันทำการ")
        if E:
            r.add(f"• สิทธิ์ปีนี้ {fmt_days(E)} วันทำการ — {ent['basis']} {cite}")
        if b["carry_in"]:
            line = f"• วันลาสะสมจากปี {yth - 1}: {fmt_days(b['carry_in'])} วัน ใช้ไป {fmt_days(b['carry_used'])} วัน"
            if b["carry_expired"]:
                line += f" อีก {fmt_days(b['carry_expired'])} วันหมดอายุเมื่อ 31 มี.ค. {yth} {r.ref('HR-LV-03#4.2')}"
            elif b["carry_left"]:
                line += f" เหลือ {fmt_days(b['carry_left'])} วัน (ใช้ได้ถึง 31 มี.ค. {yth}) {r.ref('HR-LV-03#4.2')}"
            r.add(line)
        if b["approved"]:
            parts = []
            for x in b["approved"]:
                s = f"{self._rng(x['start'], x['end'])} ({fmt_days(x['days'])} วัน"
                s += f", หักวันลาสะสม {fmt_days(x['from_carry'])} วัน)" if x["from_carry"] else ")"
                parts.append(s + ("" if x["taken"] else " [ยังไม่ถึงวันลา]"))
            r.add(f"• ใช้ไปแล้ว {fmt_days(U)} วัน: " + ", ".join(parts))
        elif E:
            r.add("• ปีนี้ยังไม่ได้ใช้วันลาพักผ่อนประจำปี (ใช้ไป 0 วัน)")
        if E and kind != "remaining":
            r.add(f"• คงเหลือ {fmt_days(R)} วันทำการ")
        if any(not x["taken"] for x in b["approved"]):
            r.add(f"• ใบลาที่อนุมัติแล้วถูกหักจากสิทธิ์ทันทีแม้ยังไม่ถึงวันลา {r.ref('HR-LV-08#2.3')}")
        for x in b["pending"]:
            r.add(f"• รออนุมัติ: {self._rng(x['start'], x['end'])} ({fmt_days(x['days'])} วัน) — ยังไม่ถูกหักจากสิทธิ์จนกว่าจะอนุมัติ "
                  f"{r.ref('HR-LV-08#2.4')}")
        if ent.get("eligible_from") and ent["clause"] == "HR-LV-03#3.6":
            r.add(f"• ได้สิทธิ์เดือนละ 0.5 วัน ตั้งแต่เดือนถัดจากเดือนที่ผ่านทดลองงาน")
        r.data["annual"] = b

    def h_carry_over(self, p, emp, r):
        b = self.rules.annual_balance(emp, self.recs(), self.today)
        yth = self.year_th
        if not b["carry_in"]:
            r.add(f"คุณไม่มีวันลาพักผ่อนสะสมยกมาจากปี {yth - 1} (ยกมา 0 วัน)")
        else:
            r.add(f"คุณมีวันลาพักผ่อนสะสมยกมาจากปี {yth - 1} จำนวน {fmt_days(b['carry_in'])} วัน ใช้ไป {fmt_days(b['carry_used'])} วัน")
            if b["carry_expired"]:
                r.add(f"• อีก {fmt_days(b['carry_expired'])} วันหมดอายุแล้วเมื่อ 31 มี.ค. {yth} เพราะต้องใช้ให้หมดภายในวันที่ 31 มีนาคม "
                      f"{r.ref('HR-LV-03#4.2')}")
            elif b["carry_left"]:
                r.add(f"• ยังเหลือ {fmt_days(b['carry_left'])} วัน ใช้ได้ถึง 31 มี.ค. {yth} {r.ref('HR-LV-03#4.2')}")
            else:
                r.add(f"• ใช้วันลาสะสมครบแล้ว (ระบบหักวันลาสะสมก่อนวันลาของปีปัจจุบัน {r.ref('HR-LV-03#4.3')})")
        r.add(f"• วันลาพักผ่อนที่ไม่ได้ใช้ในปีนี้ สะสมไปปี {yth + 1} ได้ไม่เกิน 5 วันทำการ {r.ref('HR-LV-03#4.1')}")
        r.add(f"• วันลาที่สะสมไว้ต้องใช้ให้หมดภายในวันที่ 31 มีนาคมของปีถัดไป มิฉะนั้นจะถูกตัดสิทธิ์ {r.ref('HR-LV-03#4.2')}")
        r.data["annual"] = b

    # ------------------------------------------------------------------ sick / business
    def h_sick(self, p, emp, r):
        b = self.rules.sick(emp, self.recs())
        kind = p.intent.split("_")[1]
        q = b["quota"]
        if kind == "entitlement":
            r.add(f"คุณลาป่วยได้เท่าที่ป่วยจริง โดยได้รับค่าจ้างไม่เกินปีละ {fmt_days(q)} วันทำการ {r.ref('HR-LV-04#2.1', 'HR-LV-04#2.2')}")
        elif kind == "remaining":
            r.add(f"คุณเหลือสิทธิ์ลาป่วยแบบได้รับค่าจ้างอีก {fmt_days(b['remaining'])} วันทำการ (ปี {self.year_th}) "
                  f"{r.ref('HR-LV-04#2.2')}")
        else:
            r.add(f"ปี {self.year_th} คุณลาป่วยไปแล้ว {fmt_days(b['used'])} วันทำการ")
        if b["approved"]:
            r.add("• ใช้ไปแล้ว: " + ", ".join(f"{self._rng(x['start'], x['end'])} ({fmt_days(x['days'])} วัน"
                                             f"{', มีใบรับรองแพทย์' if x['certificate'] else ''})" for x in b["approved"]))
        else:
            r.add("• ปีนี้ยังไม่เคยลาป่วย (ใช้ไป 0 วัน)")
        if kind != "remaining":
            r.add(f"• ได้รับค่าจ้างไม่เกินปีละ {fmt_days(q)} วันทำการ เหลืออีก {fmt_days(b['remaining'])} วันทำการ {r.ref('HR-LV-04#2.2')}")
        r.add(f"• ลาป่วยตั้งแต่ 3 วันทำการติดต่อกันขึ้นไปต้องแนบใบรับรองแพทย์ {r.ref('HR-LV-04#3.1')}")
        r.data["sick"] = b

    def h_business(self, p, emp, r):
        b = self.rules.business(emp, self.recs())
        kind = p.intent.split("_")[1]
        if kind == "remaining":
            r.add(f"คุณเหลือวันลากิจธุระ {fmt_days(b['remaining'])} วันทำการ (ปี {self.year_th})")
        elif kind == "used":
            r.add(f"ปี {self.year_th} คุณลากิจธุระไปแล้ว {fmt_days(b['used'])} วันทำการ")
        else:
            r.add(f"คุณมีสิทธิ์ลากิจธุระปีละ {fmt_days(b['quota'])} วันทำการ")
        r.add(f"• สิทธิ์ปีละ {fmt_days(b['quota'])} วันทำการ {r.ref('HR-LV-05#2.1')} ใช้ไป {fmt_days(b['used'])} วัน "
              f"คงเหลือ {fmt_days(b['remaining'])} วัน")
        r.add(f"• ยื่นล่วงหน้าอย่างน้อย 1 วันทำการ ยกเว้นกรณีฉุกเฉิน {r.ref('HR-LV-05#2.2')} และไม่สะสมไปปีถัดไป {r.ref('HR-LV-05#2.4')}")
        r.data["business"] = b

    def h_leave_summary(self, p, emp, r):
        ru, recs = self.rules, self.recs()
        a, s, bz = ru.annual_balance(emp, recs, self.today), ru.sick(emp, recs), ru.business(emp, recs)
        bd = ru.birthday(emp, recs, self.today)
        r.add(f"สรุปวันลาของ{self.name(emp)} ปี {self.year_th} (ข้อมูล ณ {fmt(self.today)})")
        r.add(f"• ลาพักผ่อนประจำปี: สิทธิ์ {fmt_days(a['entitlement']['days'])} วัน ใช้ไป {fmt_days(a['used_total'])} วัน "
              f"คงเหลือ {fmt_days(a['remaining'])} วัน {r.ref(a['entitlement']['clause'])}")
        r.add(f"• ลาป่วย (ได้รับค่าจ้าง): ใช้ไป {fmt_days(s['used'])} วัน จาก {fmt_days(s['quota'])} วัน {r.ref('HR-LV-04#2.2')}")
        r.add(f"• ลากิจธุระ: ใช้ไป {fmt_days(bz['used'])} วัน คงเหลือ {fmt_days(bz['remaining'])} วัน {r.ref('HR-LV-05#2.1')}")
        bd_txt = {"used": "ใช้แล้ว", "available_now": "ใช้ได้ภายในเดือนนี้", "upcoming": f"ใช้ได้ในเดือน{MONTHS[bd['month'] - 1]}",
                  "forfeited": "ไม่ได้ใช้ภายในเดือนเกิด (สละสิทธิ์)", "probation": "ยังไม่มีสิทธิ์ (ทดลองงาน)",
                  "not_eligible": "ไม่มีสิทธิ์ (เฉพาะพนักงานประจำ)"}[bd["status"]]
        r.add(f"• ลาวันเกิด: {bd_txt} {r.ref('HR-LV-05#3.2')}")
        pend = [x for x in recs if x.emp_id == emp["emp_id"] and x.status == "pending"]
        for x in pend:
            r.add(f"• รออนุมัติ: {th_type(x.type)} {fmt_range(x.start, x.end)}")
        r.data.update({"annual": a, "sick": s, "business": bz, "birthday": bd})

    # ------------------------------------------------------------------ schedule & holidays
    def _sched(self, emp) -> dict:
        return self.store.company["schedules"][emp["schedule"]]

    def h_weekly_off(self, p, emp, r):
        sc = self._sched(emp)
        offs = "และ".join(f"วัน{weekday_th(dt.date(2026, 11, 23) + dt.timedelta(days=w))}" for w in sorted(emp["weekly_off"]))
        r.add(f"วันหยุดประจำสัปดาห์ของคุณคือ{offs} {r.ref(sc['weekly_off_clause'])}")
        r.add(f"• คุณอยู่กลุ่ม{sc['name']}: {sc['hours']} {r.ref(sc['clause'])}")
        if emp["schedule"] == "SHIFT":
            cal = self.rules.cal(emp)
            r.add(f"• สัปดาห์นี้คุณเข้า{cal.shift_of(self.today)} สลับกะทุกสัปดาห์ตามตารางกะ {r.ref('HR-LV-01#2.5')}")
        r.data["weekly_off"] = emp["weekly_off"]

    def h_shift(self, p, emp, r):
        if emp["schedule"] != "SHIFT":
            sc = self._sched(emp)
            r.add(f"คุณไม่ได้ทำงานเป็นกะ — กลุ่ม{sc['name']} {sc['hours']} {r.ref(sc['clause'])}")
            return
        cal = self.rules.cal(emp)
        d0 = p.dates[0][0] if p.dates else self.today
        nxt = d0 + dt.timedelta(days=7)
        r.add(f"สัปดาห์ของวันที่ {fmt(d0)} คุณเข้า{cal.shift_of(d0)} และสัปดาห์ถัดไปสลับเป็น{cal.shift_of(nxt)} {r.ref('HR-LV-01#2.5')}")
        r.add(f"• กะเช้าเริ่ม 06.00 น. กะบ่ายเริ่ม 13.00 น. {r.ref('HR-LV-01#2.3')}")
        r.add(f"• วันที่ทำงานกะบ่ายได้ค่ากะวันละ 80 บาท {r.ref('HR-PY-03#2.1')}")

    def _holiday_note(self, emp, h: dt.date, r: Reply) -> str:
        cal = self.rules.cal(emp)
        if h.weekday() in emp["weekly_off"]:
            sub = next((s for s, hh in cal.substitutes.items() if hh == h), None)
            return (f"ตรงกับวันหยุดประจำสัปดาห์ของคุณ จึงหยุดชดเชย{fmt(sub, weekday=True)} {r.ref('HR-LV-01#4.3')}"
                    if sub else "")
        return ""

    def h_holiday_next(self, p, emp, r):
        hs = sorted((dt.date.fromisoformat(h["date"]), h) for h in self.store.company["holidays"])
        nxt = [(d, h) for d, h in hs if d >= self.today]
        if not nxt:
            r.add(f"ไม่มีวันหยุดตามประเพณีเหลือในปี {self.year_th} แล้ว ประกาศวันหยุดปีถัดไปภายใน 15 ธ.ค. {r.ref('HR-LV-02#5.1')}")
            return
        d, h = nxt[0]
        bullet = ""
        if not re.search(r"นักขัตฤกษ์|ตามประเพณี|บริษัท|ยาว", p.text):   # "วันหยุดถัดไปของฉัน" = my next day off
            cal = self.rules.cal(emp)
            off = next(x for x in (self.today + dt.timedelta(days=i) for i in range(1, 15)) if not cal.is_workday(x))
            why = cal.off_reason(off)
            ref = r.ref(self._sched(emp)["weekly_off_clause"]) if why == "วันหยุดประจำสัปดาห์" else ""
            r.add(f"วันหยุดถัดไปของคุณคือ{fmt(off, weekday=True)} ({why}) {ref}".rstrip())
            bullet = "• "
        r.add(f"{bullet}วันหยุดตามประเพณีถัดไปคือ {h['name']} {fmt(d, weekday=True)} {r.ref(h['clause'])}")
        note = self._holiday_note(emp, d, r)
        if note:
            r.add("• " + note)
        elif emp["schedule"] == "SIX_DAY" and d.weekday() == 5:
            r.add(f"• วันนั้นเป็นวันทำงานปกติของคุณ จึงหยุดในวันนั้นเลยโดยไม่มีวันหยุดชดเชย {r.ref('HR-LV-02#4.3')}")
        if len(nxt) > 1:
            d2, h2 = nxt[1]
            r.add(f"• ถัดจากนั้น: {h2['name']} {fmt(d2, weekday=True)}" + (f" — {n}" if (n := self._holiday_note(emp, d2, r)) else ""))
        r.data["next_holiday"] = {"date": d.isoformat(), "name": h["name"]}

    def h_holiday_named(self, p, emp, r):
        hs = sorted((dt.date.fromisoformat(h["date"]), h) for h in self.store.company["holidays"] if h["name"] == p.holiday)
        if not hs:
            return self.h_policy(p, emp, r)
        days = " ".join(fmt(d, short=False, weekday=True) for d, _ in hs)   # ชื่อเดือนเต็มแบบในประกาศ
        r.add(f"{p.holiday} ปี {self.year_th} ตรงกับ{days} {r.ref(hs[0][1]['clause'])}")
        for d, h in hs:
            note = self._holiday_note(emp, d, r)
            if note:
                r.add(f"• {fmt(d)} {note}")
            elif emp["schedule"] == "SIX_DAY" and d.weekday() == 5:
                r.add(f"• {fmt(d)} เป็นวันทำงานปกติของคุณ จึงหยุดในวันนั้นเลยโดยไม่มีวันหยุดชดเชย {r.ref('HR-LV-02#4.3')}")
        r.data["holiday"] = [d.isoformat() for d, _ in hs]

    def h_extra_holiday(self, p, emp, r):
        """ "ขอวันหยุดเพิ่มได้ไหม" — วันหยุดกำหนดตามประกาศ ไม่มีการขอเพิ่มรายบุคคล จึงแนะนำวันลาที่ยังเหลือ"""
        ru, recs = self.rules, self.recs()
        a, bz = ru.annual_balance(emp, recs, self.today), ru.business(emp, recs)
        n = len(self.store.company["holidays"])
        r.add(f"วันหยุดของบริษัทเป็นไปตามประกาศวันหยุดตามประเพณีประจำปี ปี {self.year_th} มี {n} วัน {r.ref('HR-LV-02#2.1')} "
              f"และในระเบียบไม่มีข้อที่ให้ขอวันหยุดเพิ่มเป็นรายบุคคลค่ะ")
        r.add("ถ้าอยากหยุดเพิ่ม ใช้วันลาของคุณได้ค่ะ")
        r.add(f"• ลาพักผ่อนประจำปีคงเหลือ {fmt_days(a['remaining'])} วัน {r.ref(a['entitlement']['clause'])}")
        r.add(f"• ลากิจธุระคงเหลือ {fmt_days(bz['remaining'])} วัน {r.ref('HR-LV-05#2.1')}")
        r.add("• ยื่นใบลาในแชทนี้ได้เลย เช่น \"ขอลาพักร้อน 21–22 ธ.ค.\"")
        r.data.update({"annual": a, "business": bz})

    def h_holiday_list(self, p, emp, r):
        hs = sorted((dt.date.fromisoformat(h["date"]), h) for h in self.store.company["holidays"])
        if p.months:
            sel = [(d, h) for d, h in hs if d.month in p.months]
            title = "เดือน" + "/".join(MONTHS[m - 1] for m in p.months)
        elif re.search(r"ทั้งปี|ปีนี้มี|ทั้งหมด", p.text):
            sel, title = hs, f"ปี {self.year_th}"
        else:
            sel, title = [(d, h) for d, h in hs if d >= self.today], f"ที่เหลือในปี {self.year_th}"
        if re.search(r"ชดเชย", p.text) and re.search(r"ไหม|มั้ย|หรือเปล่า|หรือไม่|ยังไง|อย่างไร|ได้หรือ", p.text):
            r.add(f"ได้ค่ะ ถ้าวันหยุดตามประเพณีตรงกับวันหยุดประจำสัปดาห์ของคุณ จะได้หยุดชดเชยในวันทำงานถัดไปของคุณ "
                  f"{r.ref('HR-LV-01#4.3')}")
            subs = self.rules.cal(emp).substitutes
            for s, h in sorted(subs.items()):
                if h.year == self.store.company["leave_year"]:
                    r.add(f"• ปีนี้ของคุณ: {self.store.company_holiday_name(h)} {fmt(h)} → หยุดชดเชย{fmt(s, weekday=True)}")
            return
        r.add(f"วันหยุดตามประเพณี{title} ({len(sel)} วัน) {r.ref('HR-LV-02#2.1')}")
        for d, h in sel:
            note = self._holiday_note(emp, d, r)
            r.add(f"• {fmt(d, weekday=True)} — {h['name']}" + (f" ({note})" if note else ""))
        if not sel:
            r.add("• ไม่มีวันหยุดตามประเพณีในช่วงนี้")

    def h_day_check(self, p, emp, r):
        cal = self.rules.cal(emp)
        for a, b in p.dates[:2]:
            for d in list(cal.days(a, b))[:10]:
                why = cal.off_reason(d)
                if not cal.has_holiday_data(d):
                    r.add(f"• {fmt(d, weekday=True)}: ยังไม่มีประกาศวันหยุดปี {d.year + 543} {r.ref('HR-LV-02#5.1')}")
                elif why:
                    r.add(f"{fmt(d, weekday=True)} เป็นวันหยุดของคุณ ({why})")
                else:
                    sh = cal.shift_of(d)
                    r.add(f"{fmt(d, weekday=True)} เป็นวันทำงานของคุณ" + (f" ({sh})" if sh else ""))
        r.ref("HR-LV-01#4.3")

    def h_workdays_in_range(self, p, emp, r):
        cal = self.rules.cal(emp)
        typ = p.leave_type or "annual"
        for a, b in p.dates[:2]:
            if typ in CALENDAR_DAY_TYPES:
                n = (b - a).days + 1
                r.add(f"ถ้า{th_type(typ)} {fmt_range(a, b)} จะนับเป็น {n} วัน (นับรวมวันหยุด) {r.ref('HR-LV-06#2.1')}")
                continue
            work = cal.workdays(a, b)
            n = 0.5 if (p.half and a == b and work) else len(work)
            r.add(f"ถ้าลา {fmt_range(a, b)} จะนับเป็นวันลา {fmt_days(n)} วันทำการ {r.ref('HR-LV-08#3.1')}")
            if work:
                r.add("• นับ: " + ", ".join(f"{fmt(d, year=False)} ({weekday_th(d)})" for d in work[:15]))
            offs = [(d, cal.off_reason(d)) for d in cal.days(a, b) if not cal.is_workday(d)]
            if offs:
                r.add("• ไม่นับ: " + ", ".join(f"{fmt(d, year=False)} {why}" for d, why in offs[:10]))
                if any("ชดเชย" in (w or "") for _, w in offs):
                    r.ref("HR-LV-01#4.3")
            if typ == "annual":
                bal = self.rules.annual_balance(emp, self.recs(), self.today)
                if n > bal["remaining"]:
                    r.add(f"• ระวัง: วันลาพักผ่อนคงเหลือของคุณมี {fmt_days(bal['remaining'])} วัน ไม่พอสำหรับ {fmt_days(n)} วัน")
            r.data.setdefault("ranges", []).append({"start": a.isoformat(), "end": b.isoformat(), "days": n})

    # ------------------------------------------------------------------ requests & approvals
    def _checks(self, emp: dict, typ: str, a: dt.date, b: dt.date, n: float, r: Reply,
                exclude_id: str | None = None) -> tuple[list[str], list[str]]:
        """(ข้อห้าม, ข้อควรระวัง)"""
        ru, s = self.rules, self.store.company["hr_settings"]
        cal = ru.cal(emp)
        block, warn = [], []
        recs = self.recs()
        for x in recs:
            if x.id != exclude_id and x.emp_id == emp["emp_id"] and x.status in ("approved", "pending") \
                    and x.start <= b and a <= x.end:
                block.append(f"คุณมีใบลา{th_type(x.type)} {fmt_range(x.start, x.end)} ({STATUS_TH[x.status]}) ทับช่วงนี้อยู่แล้ว")
        if not cal.has_holiday_data(b):
            warn.append(f"ยังไม่มีประกาศวันหยุดปี {b.year + 543} จำนวนวันลาอาจเปลี่ยน {r.ref('HR-LV-02#5.1')}")
        lead = len(cal.workdays(self.today + dt.timedelta(days=1), a - dt.timedelta(days=1))) if a > self.today else 0
        if typ == "annual":
            bal = ru.annual_balance(emp, recs, self.today)
            ent = bal["entitlement"]
            if ent["days"] == 0:
                block.append(f"คุณยังไม่มีสิทธิ์ลาพักผ่อนประจำปี — {ent['basis']} {r.ref(ent['clause'])}")
            pend = sum(x["days"] for x in bal["pending"] if x["id"] != exclude_id)
            if ent["days"] and n > bal["remaining"] - pend:
                block.append(f"วันลาพักผ่อนคงเหลือ {fmt_days(bal['remaining'])} วัน (รออนุมัติอีก {fmt_days(pend)} วัน) ไม่พอสำหรับ "
                             f"{fmt_days(n)} วัน")
            if lead < s["notice_workdays"]["annual"]:
                warn.append(f"ต้องยื่นล่วงหน้าอย่างน้อย 3 วันทำการ (ตอนนี้เหลือ {lead} วันทำการ) อาจไม่ได้รับอนุมัติ "
                            f"{r.ref('HR-LV-03#5.1')}")
            pk = s["peak"]
            if emp["department"] in pk["departments"] and emp["level"] in pk["levels"]:
                lo = dt.date(a.year, *map(int, pk["from"].split("-")))
                hi = dt.date(a.year, *map(int, pk["to"].split("-")))
                inside = [d for d in cal.workdays(max(a, lo), min(b, hi))] if a <= hi and b >= lo else []
                if inside:
                    already = sum(len([d for d in cal.workdays(max(x.start, lo), min(x.end, hi))])
                                  for x in recs if x.emp_id == emp["emp_id"] and x.type == "annual"
                                  and x.status == "approved" and x.start <= hi and x.end >= lo)
                    if len(inside) + already > pk["max_days"]:
                        block.append(f"ช่วง 15–31 ธ.ค. พนักงานฝ่ายผลิตและคลังสินค้าลาพักผ่อนได้ไม่เกิน 2 วันทำการ "
                                     f"(ขอ {len(inside)} วัน) {r.ref('HR-LV-03#5.4')}")
        elif typ == "business":
            bz = ru.business(emp, recs)
            if n > bz["remaining"]:
                block.append(f"วันลากิจธุระคงเหลือ {fmt_days(bz['remaining'])} วัน ไม่พอ {r.ref('HR-LV-05#2.1')}")
            if lead < 1:
                warn.append(f"ลากิจต้องยื่นล่วงหน้า 1 วันทำการ หากฉุกเฉินให้แจ้งหัวหน้าในวันที่ลา {r.ref('HR-LV-05#2.2')}")
        elif typ == "sick":
            if n >= 3:
                warn.append(f"ลาป่วยตั้งแต่ 3 วันทำการติดต่อกันต้องแนบใบรับรองแพทย์ {r.ref('HR-LV-04#3.1')}")
            if a <= self.today:
                warn.append(f"แจ้งหัวหน้าภายใน 2 ชั่วโมงนับจากเวลาเริ่มงาน {r.ref('HR-LV-04#4.1')}")
        elif typ == "birthday":
            bd = ru.birthday(emp, recs, self.today)
            if a.month != bd["month"] or b.month != bd["month"]:
                block.append(f"ลาวันเกิดต้องใช้ภายในเดือนเกิด (เดือน{MONTHS[bd['month'] - 1]}) {r.ref('HR-LV-05#3.2')}")
            if bd["status"] in ("used", "probation", "not_eligible"):
                block.append("คุณไม่มีสิทธิ์ลาวันเกิดคงเหลือในปีนี้")
            if n > 1:
                block.append(f"ลาวันเกิดได้ปีละ 1 วันทำการ {r.ref('HR-LV-05#3.1')}")
        elif typ == "religious":
            rel = ru.religious(emp, recs)
            if not rel["eligible"]:
                block.append(f"สิทธิ์ลาเพื่อประกอบพิธีทางศาสนาใช้ได้ 1 ครั้ง สำหรับพนักงานประจำอายุงาน 1 ปีขึ้นไป {r.ref('HR-LV-05#6.1', 'HR-LV-05#6.2')}")
            if (a - self.today).days < s["religious_notice_days"]:
                warn.append(f"ต้องยื่นล่วงหน้าอย่างน้อย 30 วัน พร้อมหนังสือรับรองจากศาสนสถาน {r.ref('HR-LV-05#6.3')}")
        return block, warn

    def h_request_leave(self, p, emp, r):
        typ = p.leave_type
        if not typ:
            r.add("ต้องการลาประเภทไหนคะ (ลาพักร้อน / ลาป่วย / ลากิจ / ลาวันเกิด ฯลฯ)")
            r.actions.append({"type": "suggest", "items": [f"ขอลาพักร้อน {p.text}", f"ขอลากิจ {p.text}"]})
            return
        if not p.dates:
            r.add(f"ต้องการ{th_type(typ)}วันที่เท่าไรคะ เช่น \"ขอ{th_type(typ)} 21–22 ธ.ค.\"")
            return
        a, b = p.dates[0]
        cal = self.rules.cal(emp)
        if typ in CALENDAR_DAY_TYPES:
            n = float((b - a).days + 1)
        else:
            n = cal.count(a, b, p.half)
        if n == 0:
            offs = ", ".join(f"{fmt(d, year=False)} {cal.off_reason(d)}" for d in cal.days(a, b))
            r.add(f"ช่วง {fmt_range(a, b)} ไม่มีวันทำงานของคุณ ({offs}) จึงไม่ต้องยื่นใบลาค่ะ")
            return
        approver, ref = self.rules.approver(emp, typ, n)
        block, warn = self._checks(emp, typ, a, b, n, r)
        half_txt = {"AM": " (ครึ่งวันเช้า)", "PM": " (ครึ่งวันบ่าย)"}.get(p.half or "", "")
        r.add("สรุปใบลาก่อนส่ง")
        r.add(f"• ประเภท: {th_type(typ)}")
        r.add(f"• วันที่: {fmt_range(a, b)}{half_txt} = {fmt_days(n)} {'วัน' if typ in CALENDAR_DAY_TYPES else 'วันทำการ'}")
        r.add(f"• ผู้อนุมัติ: {self.name(approver, pos=True) if approver else 'ฝ่ายทรัพยากรบุคคลบันทึกให้'} {r.ref(ref)}")
        if typ == "annual" and not block:
            bal = self.rules.annual_balance(emp, self.recs(), self.today)
            r.add(f"• หลังอนุมัติจะเหลือวันลาพักผ่อน {fmt_days(bal['remaining'] - n)} วัน")
        for w in warn:
            r.add(f"• ข้อควรระวัง: {w}")
        if block:
            for x in block:
                r.add(f"• ส่งไม่ได้: {x}")
            r.data["draft_blocked"] = True
            return
        r.add("กด «ยืนยันส่งใบลา» เพื่อส่งให้ผู้อนุมัติ (ใบลาที่รออนุมัติยังไม่ถูกหักจากสิทธิ์)")
        r.ref("HR-LV-08#2.4")
        draft = {"emp_id": emp["emp_id"], "type": typ, "start": a.isoformat(), "end": b.isoformat(), "half": p.half,
                 "days": n, "approver_id": approver["emp_id"] if approver else None}
        r.actions.append({"type": "confirm_leave", "label": "ยืนยันส่งใบลา", "draft": draft})
        r.data["draft"] = draft

    def h_leave_status(self, p, emp, r):
        mine = sorted((x for x in self.recs() if x.emp_id == emp["emp_id"]),
                      key=lambda x: (x.status != "pending", -x.start.toordinal()))
        if not mine:
            r.add("ยังไม่มีใบลาในระบบค่ะ")
            return
        pend = [x for x in mine if x.status == "pending"]
        r.add(f"คุณมีใบลารออนุมัติ {len(pend)} ใบ" if pend else "ตอนนี้คุณไม่มีใบลาที่รออนุมัติ")
        for x in mine[:8]:
            appr = self.store.employees.get(x.approver_id or "")
            extra = f" — ผู้อนุมัติ {self.name(appr)}" if x.status == "pending" and appr else ""
            extra += f" — เหตุผล: {x.reason}" if x.status in ("rejected", "cancelled") and x.reason else ""
            r.add(f"• [{STATUS_TH[x.status]}] {th_type(x.type)} {fmt_range(x.start, x.end)} "
                  f"({fmt_days(self.rules.days_of(emp, x))} วัน){extra}")
        if pend:
            r.add(f"• ผู้อนุมัติต้องพิจารณาภายใน 2 วันทำการ {r.ref('HR-LV-08#2.5')}")
        for x in mine:
            if x.status in ("approved", "pending") and x.start > self.today:
                r.actions.append({"type": "cancel_leave", "id": x.id,
                                  "label": f"ยกเลิก {th_type(x.type)} {fmt_range(x.start, x.end)}"})

    def h_cancel_leave(self, p, emp, r):
        future = [x for x in self.recs() if x.emp_id == emp["emp_id"] and x.status in ("approved", "pending")
                  and x.start > self.today]
        if p.dates:
            a, b = p.dates[0]
            future = [x for x in future if x.start <= b and a <= x.end] or future
        if not future:
            r.add("ไม่พบใบลาที่ยังไม่ถึงวันลาให้ยกเลิกค่ะ")
            return
        r.add("เลือกใบลาที่ต้องการยกเลิกค่ะ")
        for x in future:
            r.add(f"• {th_type(x.type)} {fmt_range(x.start, x.end)} ({STATUS_TH[x.status]})")
            r.actions.append({"type": "cancel_leave", "id": x.id, "label": f"ยกเลิก {fmt_range(x.start, x.end)}"})
        r.add(f"• ใบลาที่อนุมัติแล้วยกเลิกได้ล่วงหน้าอย่างน้อย 1 วันทำการ และวันลาจะคืนเข้าสิทธิ์คงเหลือ "
              f"{r.ref('HR-LV-08#4.1', 'HR-LV-08#4.2')}")

    def h_approvals(self, p, emp, r):
        todo = [x for x in self.recs() if x.status == "pending" and x.approver_id == emp["emp_id"]]
        if "manager" not in emp["roles"] and not todo:
            r.add("คุณไม่มีใบลาที่ต้องอนุมัติค่ะ (เมนูนี้สำหรับหัวหน้างาน)")
            return
        r.add(f"ใบลาที่รอคุณอนุมัติ {len(todo)} ใบ" if todo else "ไม่มีใบลาที่รอคุณอนุมัติค่ะ")
        for x in sorted(todo, key=lambda x: x.start):
            e = self.store.employees[x.emp_id]
            n = self.rules.days_of(e, x)
            block, warn = self._checks(e, x.type, x.start, x.end, n, r, exclude_id=x.id) if x.type != "maternity" else ([], [])
            r.add(f"• {self.name(e)} — {th_type(x.type)} {fmt_range(x.start, x.end)} ({fmt_days(n)} วัน)")
            for issue in block:
                r.add(f"   ⚠ ขัดระเบียบ: {issue}")
            r.actions.append({"type": "decide_leave", "id": x.id, "label": f"{self.name(e)} {fmt_range(x.start, x.end)}"})
        if todo:
            r.add(f"• โปรดพิจารณาภายใน 2 วันทำการ {r.ref('HR-LV-08#2.5')}")

    def _team(self, emp) -> list[dict]:
        if emp["emp_id"] == "E01" or "hr" in emp["roles"]:
            return [e for e in self.store.employees.values() if e["emp_id"] != emp["emp_id"]]
        return [e for e in self.store.employees.values() if self._in_chain(emp, e)]

    def h_team_leave(self, p, emp, r):
        team = self._team(emp)
        if not team:
            r.add("ข้อมูลการลาของทีมดูได้เฉพาะหัวหน้างานค่ะ")
            return
        if p.dates:
            a, b = p.dates[0]
        elif re.search(r"สัปดาห์หน้า|อาทิตย์หน้า", p.text):
            a = self.today + dt.timedelta(days=7 - self.today.weekday())
            b = a + dt.timedelta(days=6)
        elif re.search(r"เดือนหน้า", p.text):
            a = (self.today.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
            b = (a.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)
        elif re.search(r"เดือนนี้", p.text):
            a = self.today.replace(day=1)
            b = (a.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)
        elif re.search(r"วันนี้", p.text):
            a = b = self.today
        else:
            a = self.today - dt.timedelta(days=self.today.weekday())
            b = a + dt.timedelta(days=6)
        ids = {e["emp_id"] for e in team}
        hits = sorted((x for x in self.recs() if x.emp_id in ids and x.status in ("approved", "pending")
                       and x.start <= b and a <= x.end), key=lambda x: x.start)
        r.add(f"ทีมของคุณ ({len(team)} คน) ช่วง {fmt_range(a, b)}: มีการลา {len(hits)} รายการ")
        for x in hits:
            e = self.store.employees[x.emp_id]
            r.add(f"• {self.name(e)} — {th_type(x.type)} {fmt_range(x.start, x.end)} [{STATUS_TH[x.status]}]")

    def h_approver(self, p, emp, r):
        ru = self.rules
        sup, ref1 = ru.approver(emp, "annual", 1)
        mgr, ref2 = ru.approver(emp, "annual", 4)
        if not sup:
            r.add(f"คุณเป็นกรรมการผู้จัดการ ใบลาของคุณให้ฝ่ายทรัพยากรบุคคลบันทึก {r.ref('HR-LV-08#2.6')}")
            return
        days = p.days_hint
        if days and days > 3 and (p.leave_type in (None, "annual")):
            r.add(f"ลาพักผ่อนประจำปีติดต่อกันเกิน 3 วันทำการ ต้องได้รับอนุมัติจากผู้จัดการฝ่าย คือ {self.name(mgr, True, True)} {r.ref(ref2)}")
        else:
            r.add(f"ผู้อนุมัติใบลาของคุณคือผู้บังคับบัญชาชั้นต้น: {self.name(sup, True, True)} {r.ref(ref1)}")
            r.add(f"• ถ้าลาพักผ่อนติดต่อกันเกิน 3 วันทำการ ต้องให้ผู้จัดการฝ่ายอนุมัติ คือ {self.name(mgr)} {r.ref(ref2)}")
        r.add(f"• ลาป่วยให้แจ้ง{self.name(sup)}ภายใน 2 ชั่วโมงนับจากเวลาเริ่มงาน {r.ref('HR-LV-04#4.1')}")
        if emp["department"] != "MGT" and self.store.company["departments"][emp["department"]]["manager_id"] == emp["emp_id"]:
            r.add(f"• คุณเป็นผู้จัดการฝ่าย ใบลาของคุณจึงอนุมัติโดยกรรมการผู้จัดการ {r.ref('HR-LV-08#2.6')}")
        r.data["approver"] = {"supervisor": sup["emp_id"], "manager": mgr["emp_id"] if mgr else None}

    # ------------------------------------------------------------------ status & special leave
    def h_probation(self, p, emp, r):
        ru = self.rules
        hire = dt.date.fromisoformat(emp["hire_date"])
        if emp["employment_type"] != "permanent":
            r.add(f"คุณเป็น{'พนักงานรายวัน' if emp['employment_type'] == 'daily' else 'พนักงานสัญญาจ้าง'} "
                  f"เริ่มงาน {fmt(hire)} — สิทธิ์ลาพักผ่อนเริ่มเมื่อทำงานติดต่อกันครบ 1 ปี {r.ref('HR-LV-03#2.3')}")
            return
        passed = ru.probation_pass(emp)
        if passed > self.today:
            r.add(f"คุณเริ่มงาน {fmt(hire)} ระยะทดลองงาน 119 วัน จะผ่านทดลองงานวันที่ {fmt(passed)} {r.ref('HR-LV-03#2.2')}")
            r.add(f"• หลังผ่านทดลองงานได้สิทธิ์ลาพักผ่อนเดือนละ 0.5 วัน นับจากเดือนถัดไป {r.ref('HR-LV-03#3.6')}")
            r.add(f"• สิทธิ์ลาวันเกิด ค่ารักษาพยาบาล และกองทุนสำรองเลี้ยงชีพเริ่มหลังผ่านทดลองงาน "
                  f"{r.ref('HR-LV-05#3.1', 'HR-WF-01#2.1', 'HR-WF-04#2.1')}")
        else:
            r.add(f"คุณผ่านทดลองงานแล้วตั้งแต่ {fmt(passed)} (เริ่มงาน {fmt(hire)}) {r.ref('HR-LV-03#2.1')}")
        r.data["probation_pass"] = passed.isoformat()

    def h_birthday(self, p, emp, r):
        bd = self.rules.birthday(emp, self.recs(), self.today)
        m = MONTHS[bd["month"] - 1]
        cite = r.ref("HR-LV-05#3.1", "HR-LV-05#3.2")
        if bd["status"] == "not_eligible":
            r.add(f"สิทธิ์ลาวันเกิดมีเฉพาะพนักงานประจำที่ผ่านทดลองงานแล้ว คุณจึงยังไม่มีสิทธิ์ {cite}")
        elif bd["status"] == "probation":
            r.add(f"คุณยังไม่มีสิทธิ์ลาวันเกิดในปีนี้ เพราะยังไม่ผ่านทดลองงานในเดือนเกิด (เดือน{m}) {cite}")
        else:
            msg = {"used": f"ปีนี้คุณใช้สิทธิ์ลาวันเกิดแล้ว ({', '.join(fmt(dt.date.fromisoformat(x)) for x in bd['used'])})",
                   "available_now": f"เดือนนี้เป็นเดือนเกิดของคุณ ลาวันเกิดได้ 1 วันทำการ ภายในสิ้นเดือน{m}",
                   "upcoming": f"คุณลาวันเกิดได้ 1 วันทำการ ภายในเดือน{m} {self.year_th}",
                   "forfeited": f"เดือนเกิดของคุณ (เดือน{m}) ผ่านไปแล้วโดยไม่ได้ใช้สิทธิ์ จึงถือว่าสละสิทธิ์ในปีนี้"}[bd["status"]]
            r.add(f"{msg} {cite}")
            r.add(f"• คุณเกิดเดือน{m} · ลาวันเกิดต้องได้รับอนุมัติจากผู้บังคับบัญชาชั้นต้น {r.ref('HR-LV-05#3.3')}")
        r.data["birthday"] = bd

    def h_maternity(self, p, emp, r):
        m = self.rules.maternity(emp, self.recs())
        if m:
            s, e = dt.date.fromisoformat(m["start"]), dt.date.fromisoformat(m["end"])
            paid = dt.date.fromisoformat(m["company_paid_until"])
            r.add(f"คุณลาคลอดบุตรตั้งแต่ {fmt(s)} ถึง {fmt(e)} รวม {m['days']} วัน (นับรวมวันหยุด) {r.ref('HR-LV-06#2.1')}")
            r.add(f"• บริษัทจ่ายค่าจ้าง 60 วันแรก คือถึงวันที่ {fmt(paid)} {r.ref('HR-LV-06#2.3')}")
            r.add(f"• ส่วนที่เหลือยื่นขอเงินสงเคราะห์กรณีคลอดบุตรจากสำนักงานประกันสังคม {r.ref('HR-LV-06#2.4')}")
            r.add(f"• กลับมาปฏิบัติงานวันที่ {fmt(e + dt.timedelta(days=1))}")
            r.add(f"• หากบุตรเจ็บป่วยหรือต้องดูแลใกล้ชิด ลาเพื่อดูแลบุตรต่อได้อีกไม่เกิน 15 วัน ได้ค่าจ้างร้อยละ 50 "
                  f"{r.ref('HR-LV-06#3.1', 'HR-LV-06#3.2')}")
            r.data["maternity"] = m
            return
        if emp["gender"] == "M":
            return self.h_spouse(p, emp, r)
        r.add(f"พนักงานหญิงลาคลอดบุตรได้ครรภ์ละไม่เกิน 120 วัน นับรวมวันหยุด {r.ref('HR-LV-06#2.1')}")
        r.add(f"• บริษัทจ่ายค่าจ้างไม่เกิน 60 วัน ส่วนที่เหลือขอเงินสงเคราะห์จากประกันสังคม {r.ref('HR-LV-06#2.3', 'HR-LV-06#2.4')}")
        r.add(f"• แจ้งฝ่ายทรัพยากรบุคคลล่วงหน้าอย่างน้อย 30 วัน พร้อมใบรับรองแพทย์ที่ระบุกำหนดคลอด {r.ref('HR-LV-06#2.5')}")

    def h_childcare(self, p, emp, r):
        r.add(f"ลาเพื่อดูแลบุตรต่อเนื่องจากการลาคลอดได้อีกไม่เกิน 15 วัน หากบุตรเจ็บป่วย พิการ หรือต้องได้รับการดูแลใกล้ชิด "
              f"{r.ref('HR-LV-06#3.1')}")
        r.add(f"• ได้รับค่าจ้างร้อยละ 50 {r.ref('HR-LV-06#3.2')} และต้องแนบใบรับรองแพทย์ที่ระบุอาการของบุตร {r.ref('HR-LV-06#3.3')}")

    def h_spouse(self, p, emp, r):
        sp = self.rules.spouse(emp, self.recs())
        if sp:
            birth, end = dt.date.fromisoformat(sp["birth"]), dt.date.fromisoformat(sp["window_end"])
            left = sp["quota"] - sp["used"]
            r.add(f"บุตรของคุณเกิดวันที่ {fmt(birth)} สิทธิ์ลาเพื่อช่วยเหลือคู่สมรสที่คลอดบุตรใช้ได้ภายใน 90 วันนับจากวันที่บุตรเกิด "
                  f"คือถึงวันที่ {fmt(end)} {r.ref('HR-LV-06#4.2')}")
            r.add(f"• คุณใช้ไป {fmt_days(sp['used'])} วันทำการ จากสิทธิ์ {fmt_days(sp['quota'])} วันทำการ {r.ref('HR-LV-06#4.1')}")
            if self.today > end:
                r.add(f"• ตอนนี้พ้นกำหนด 90 วันแล้ว จึงไม่สามารถลาประเภทนี้เพิ่มได้ (ส่วนที่เหลือ {fmt_days(left)} วันใช้ไม่ได้แล้ว)")
            else:
                r.add(f"• ยังลาได้อีก {fmt_days(left)} วันทำการ ภายในวันที่ {fmt(end)}")
            r.data["spouse"] = sp
            return
        r.add(f"พนักงานลาเพื่อช่วยเหลือคู่สมรสที่คลอดบุตรได้ครรภ์ละไม่เกิน 15 วันทำการ โดยได้รับค่าจ้างเต็มจำนวน {r.ref('HR-LV-06#4.1')}")
        r.add(f"• ลาได้ทั้งก่อนและหลังคลอด แต่ต้องอยู่ภายใน 90 วันนับจากวันที่บุตรเกิด {r.ref('HR-LV-06#4.2')} และแนบสำเนาสูติบัตร "
              f"{r.ref('HR-LV-06#4.3')}")

    def h_religious(self, p, emp, r):
        rel = self.rules.religious(emp, self.recs())
        if rel["used"]:
            u = rel["used"][0]
            r.add(f"คุณใช้สิทธิ์ลาเพื่อประกอบพิธีทางศาสนาไปแล้วเมื่อ {self._rng(u['start'], u['end'])} ({fmt_days(u['days'])} วันทำการ) "
                  f"สิทธิ์นี้ใช้ได้ 1 ครั้งตลอดอายุงาน จึงไม่สามารถลาประเภทนี้ได้อีก {r.ref('HR-LV-05#6.2')}")
            return
        mgr = self.rules.dept_manager(emp)
        if rel["eligible"]:
            r.add(f"คุณมีสิทธิ์ลาเพื่อประกอบพิธีทางศาสนาได้ไม่เกิน 15 วันทำการโดยได้รับค่าจ้าง (ใช้ได้ 1 ครั้ง) "
                  f"{r.ref('HR-LV-05#6.1', 'HR-LV-05#6.2')}")
        else:
            r.add(f"สิทธิ์ลาเพื่อประกอบพิธีทางศาสนาสำหรับพนักงานประจำที่มีอายุงาน 1 ปีขึ้นไป — คุณยังไม่มีสิทธิ์ "
                  f"(อายุงาน {fmt_tenure(rel['tenure'])}) {r.ref('HR-LV-05#6.1')}")
        r.add(f"• ยื่นล่วงหน้าอย่างน้อย 30 วัน พร้อมหนังสือรับรองจากศาสนสถาน {r.ref('HR-LV-05#6.3')}")
        r.add(f"• ผู้อนุมัติคือผู้จัดการฝ่าย: {self.name(mgr)} {r.ref('HR-LV-05#6.4')}")

    # ------------------------------------------------------------------ profile & pay
    def h_salary_self(self, p, emp, r):
        if "salary" in emp:
            sso = min(emp["salary"], 17500) * 0.05
            r.add(f"เงินเดือนฐานของคุณ {emp['salary']:,} บาท จ่ายทุกวันที่ 25 ของเดือน {r.ref('HR-PY-01#2.1')}")
            r.add(f"• หักเงินสมทบประกันสังคมเดือนละ {sso:,.0f} บาท (ร้อยละ 5 ของค่าจ้าง เพดานค่าจ้าง 17,500 บาท) "
                  f"{r.ref('HR-PY-01#4.1', 'HR-PY-01#4.2')}")
        else:
            r.add(f"ค่าจ้างของคุณวันละ {emp['daily_wage']:,} บาท จ่ายเดือนละ 2 งวด ทุกวันที่ 10 และ 25 {r.ref('HR-PY-01#2.3')}")
            r.add(f"• หักประกันสังคมร้อยละ 5 ของค่าจ้างที่ได้รับ ไม่เกินเดือนละ 875 บาท {r.ref('HR-PY-01#4.1')}")
        if emp["level"] == "supervisor":
            r.add(f"• ค่าตำแหน่งหัวหน้างานเดือนละ 2,000 บาท {r.ref('HR-PY-03#4.1')}")
        elif emp["level"] == "manager":
            r.add(f"• ค่าตำแหน่งผู้จัดการฝ่ายเดือนละ 6,000 บาท {r.ref('HR-PY-03#4.2')}")
        r.add(f"• ดูสลิปเงินเดือนผ่านระบบ HR Self-Service {r.ref('HR-PY-01#5.1')}")

    def h_profile(self, p, emp, r):
        hire = dt.date.fromisoformat(emp["hire_date"])
        dept = self.store.company["departments"][emp["department"]]["name"]
        sup = self.store.employees.get(emp.get("supervisor_id") or "")
        r.add(f"{self.name(emp, True)} ({emp['nickname']}) — {emp['position']} {dept}")
        r.add(f"• เริ่มงาน {fmt(hire)} อายุงาน {fmt_tenure(tenure(hire, self.today))} (ณ {fmt(self.today)})")
        r.add(f"• ผู้บังคับบัญชาชั้นต้น: {self.name(sup)}" if sup else "• ผู้บริหารสูงสุดของบริษัท")
        r.add(f"• ตารางงาน: {self._sched(emp)['name']} ({self._sched(emp)['hours']})")

    # ------------------------------------------------------------------ policy (RAG)
    def h_annual_tier(self, p, emp, r):
        """ "ทำงานมา 4 ปี ลาพักร้อนได้กี่วัน" — คำนวณขั้นสิทธิ์จากอายุงานที่ระบุ (ไม่ใช่ของผู้ถาม)."""
        m = re.search(r"(\d+)\s*ปี", p.text)
        years = int(m.group(1))
        t = self.rules.tier(years)
        r.add(f"พนักงานประจำที่มีอายุงาน {years} ปี มีสิทธิ์ลาพักผ่อนประจำปีปีละ {t['days']} วันทำการ {r.ref(t['clause'])}")
        r.add(f"• สิทธิ์คิดจากอายุงาน ณ วันที่ 1 มกราคมของแต่ละปี {r.ref('HR-LV-03#3.1')}")
        rest = re.split(r"\s(?:แล้ว|และ|ส่วน)\s*", p.text[m.end():], maxsplit=1)
        if len(rest) == 2 and leave_type_of(rest[1]) not in (None, "annual"):   # คำถามสองส่วน: ตอบส่วนที่เหลือจากระเบียบ
            for cid in self.retrieve_clauses(rest[1], k=1)[0]:
                r.add(f"• {self.corpus.clauses[cid].text} {r.ref(cid)}")

    def retrieve_clauses(self, question: str, k: int = 2) -> tuple[list[str], list[str]]:
        """BM25 (จาก GraphEval-TH) + ขยายคำพ้อง + จัดลำดับตามชนิดคำตอบที่ถาม -> (clause ids, section ids)."""
        rag = self.rag
        query = expand_query(question)
        hits = rag.retrieve(query)
        qt = tokenize(query)
        bonus = {s: (rag.top_k - i) * 0.15 for i, (s, _) in enumerate(hits)}
        wants = [pat for q_pat, pat in ANSWER_TYPES if re.search(q_pat, question)]
        pool = []
        for s, _ in hits:
            for c in self.corpus.sections[s].clauses:
                sc = rag.cl_bm25.score(qt, rag.cl_index[c.id]) * (1 + bonus[s])
                sc *= 1.6 ** min(2, sum(bool(re.search(w, c.text)) for w in wants))
                pool.append((c.id, sc))
        pool.sort(key=lambda x: -x[1])
        multi = re.search(r"ระหว่าง.+กับ|และ.*(?:กี่|ไหม|อะไร|ใด|เท่า|หรือไม่)", question)
        if multi:   # คำถามหลายส่วน: เอาข้อความจากหลาย section
            chosen, seen = [], set()
            for c, sc in pool:
                sec = self.corpus.clauses[c].section_id
                if sc > 0 and sec not in seen:
                    chosen.append(c)
                    seen.add(sec)
                if len(chosen) == 3:
                    break
        else:
            chosen = [c for c, sc in pool[:k] if sc > 0]
        plain = rag.answer(question)   # RAG ต้นแบบ (ไม่ขยายคำ) กันพลาดกรณีถ้อยคำตรงเอกสาร
        chosen = list(dict.fromkeys(chosen + plain["selected_clauses"]))[: (4 if multi else 3)]
        return chosen or [c for c, _ in pool[:1]], list(dict.fromkeys([s for s, _ in hits] + plain["retrieved"]))

    def h_policy(self, p, emp, r):
        chosen, secs = self.retrieve_clauses(p.text)
        out = {"selected_clauses": chosen, "retrieved": secs}
        r.add("ตามระเบียบที่เกี่ยวข้อง:")
        for cid in out["selected_clauses"]:
            c = self.corpus.clauses[cid]
            r.add(f"• {c.text} {r.ref(cid)}")
        if p.personal and UNSUPPORTED_PERSONAL.search(p.text):
            r.add("หมายเหตุ: ระบบยังไม่มีข้อมูลรายบุคคลเรื่องนี้ หากต้องการยอดของคุณโปรดติดต่อฝ่ายทรัพยากรบุคคล")
        r.data["_retrieved"] = out["retrieved"]
