"""Question generation by walking the Knowledge Graph.

The graph decides WHAT to ask (which facts, which path, which topic is still uncovered);
the template layer (offline) or the LLM decides HOW to phrase it.

Single-hop (1 clause)  : value / deadline / condition / period / date / document / authority / channel / yesno
Multi-hop  (>=2 clauses):
  comparison  - two numeric facts with the same unit & period, compared + difference
  bridge      - clause A links to entity Y (cross-reference / shared concept), clause B states a fact about Y
  aggregation - one document / approver / employee group shared by several benefits
  procedure   - document + approver + deadline of one benefit spread over several clauses
"""
from __future__ import annotations

import random
import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field

import networkx as nx

from grapheval import ontology as O
from grapheval.corpus import Corpus
from grapheval.extract import ClauseFacts, _fallback_subject, _subject_at
from grapheval.kg import clauses_mentioning, nid
from grapheval.thai import jaccard, tokenize


@dataclass
class Candidate:
    question: str
    answer: str
    key_facts: list
    hop: str
    qtype: str
    category: str
    evidence: list
    sections: list
    docs: list
    path: list
    score: float = 0.0
    qid: str = ""
    template_question: str = ""
    generator: str = "template"
    status: str = "draft"
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


# ----------------------------------------------------------------- slot helpers
UNIT_COMPARE = {"วัน": "จำนวนวัน", "วันทำการ": "จำนวนวันทำการ", "บาท": "วงเงิน", "ดอลลาร์สหรัฐ": "วงเงิน",
                "เท่า": "อัตรา", "ร้อยละ": "อัตรา", "ครั้ง": "จำนวนครั้ง", "เดือน": "จำนวนเดือน",
                "ชั่วโมง": "จำนวนชั่วโมง", "คน": "จำนวนคน", "ชุด": "จำนวนชุด", "ปี": "ระยะเวลา"}
CONNECTOR = re.compile(r"^\s*(?:และ|หรือ|,|พร้อม(?:แนบ)?)\s*$")


def qword_for_unit(unit: str) -> str:
    if unit == "ร้อยละ":
        return "ร้อยละเท่าไร"
    if unit == "หารด้วย":
        return "เท่าไร"
    return "กี่" + unit


def fmt_num(x: float) -> str:
    return f"{x:,.0f}" if float(x).is_integer() else f"{x:,.2f}".rstrip("0").rstrip(".")


def fmt_qty(v: float, unit: str) -> str:
    return f"ร้อยละ {fmt_num(v)}" if unit == "ร้อยละ" else f"{fmt_num(v)} {unit}"


def _merge_spans(items: list[dict], text: str) -> list[list[dict]]:
    groups: list[list[dict]] = []
    for it in sorted(items, key=lambda x: x["start"]):
        if groups and CONNECTOR.match(text[groups[-1][-1]["end"] : it["start"]]):
            groups[-1].append(it)
        else:
            groups.append([it])
    return groups


def clause_slots(cf: ClauseFacts, corpus: Corpus) -> list[dict]:
    """Every askable span in a clause, with its question word and the facts that answer it."""
    text, slots = cf.text, []
    fb = _fallback_subject(corpus, corpus.clauses[cf.clause_id])
    subj = lambda pos: _subject_at([m for m in cf.mentions if m["start"] >= 0], pos, fb)[0]  # noqa: E731

    def subjects(pos: int) -> list[str]:
        """Nearest benefit before `pos` plus benefits coordinated with it ("ค่าเดินทางและเบี้ยเลี้ยงเดินทาง")."""
        bens = [m for m in cf.mentions if m["type"] == O.BENEFIT and 0 <= m["end"] <= pos]
        if not bens:
            return [subj(pos)]
        out = [bens[-1]]
        for prev in reversed(bens[:-1]):
            if CONNECTOR.match(text[prev["end"] : out[-1]["start"]]):
                out.append(prev)
            else:
                break
        return list(dict.fromkeys(m["canonical"] for m in reversed(out)))
    for i, q in enumerate(cf.quantities):
        if q["is_range"] or q["unit"] == "เกรด":
            continue
        div = q["unit"] == "หารด้วย"  # a bare "8" would match any 8 in the answer
        slots.append({"kind": q["role"].lower(), "start": q["start"], "end": q["end"], "qword": qword_for_unit(q["unit"]),
                      "answer": f"หารด้วย {q['surface']}" if div else q["surface"],
                      "facts": [{"any": [f"หารด้วย {q['surface']}", f"หาร {q['surface']}", f"÷ {q['surface']}"]
                                 if div else [q["surface"]]}], "subject": subj(q["start"]), "qty": i,
                      "unit": q["unit"], "value": q["lo"], "period": q["period"]})
    for grp in _merge_spans(cf.dates, text):
        has_month = all(d["has_month"] for d in grp)
        kind = "month" if all(d["kind"] == "month" for d in grp) else "date"
        qw = "เดือนใด" if kind == "month" else ("วันใด" if has_month else "วันที่เท่าไร")
        if len(grp) > 1:
            qw += "บ้าง"
        slots.append({"kind": "date", "start": grp[0]["start"], "end": grp[-1]["end"], "qword": qw,
                      "answer": text[grp[0]["start"] : grp[-1]["end"]],
                      "facts": [{"any": [d["surface"], d["surface"].replace("วันที่ ", "")]} for d in grp],
                      "subject": subj(grp[0]["start"])})
    real = [m for m in cf.mentions if m["start"] >= 0]
    for grp in _merge_spans([m for m in real if m["type"] == O.DOCUMENT], text):
        slots.append({"kind": "document", "start": grp[0]["start"], "end": grp[-1]["end"],
                      "qword": "เอกสารใด" + ("บ้าง" if len(grp) > 1 else ""),
                      "answer": " และ ".join(m["canonical"] for m in grp),
                      "facts": [{"any": O.aliases_of(m["canonical"])} for m in grp], "subject": subj(grp[0]["start"]),
                      "subjects": subjects(grp[0]["start"]), "entities": [m["canonical"] for m in grp]})
    for m in real:
        if m["type"] == O.AUTHORITY and m.get("rel") not in ("DEFINED_BY", None):
            slots.append({"kind": "authority", "start": m["start"], "end": m["end"],
                          "qword": "ใคร" if m.get("kind") == "person" else "หน่วยงานใด", "answer": m["canonical"],
                          "facts": [{"any": O.aliases_of(m["canonical"])}], "subject": subj(m["start"]),
                          "subjects": subjects(m["start"]), "rel": m.get("rel"), "entities": [m["canonical"]]})
        elif m["type"] == O.CHANNEL:
            slots.append({"kind": "channel", "start": m["start"], "end": m["end"], "qword": "ช่องทางใด",
                          "answer": m["canonical"], "facts": [{"any": O.aliases_of(m["canonical"])}],
                          "subject": subj(m["start"]), "entities": [m["canonical"]]})
    return slots


def tidy(q: str, doc_title: str) -> str:
    q = re.sub(r"\s*\(HR-[A-Z]{2}-\d{2}\)", "", q)
    q = q.replace("ระเบียบนี้", doc_title)
    q = re.sub(r"ๆ(?=[ก-๙A-Za-z0-9])", "ๆ ", q)  # "ต่าง ๆต้อง" -> "ต่าง ๆ ต้อง"
    q = re.sub(r"\s+", " ", q).strip()
    return q


def cloze(cf: ClauseFacts, slot: dict, doc_title: str) -> str:
    """Thai is wh-in-situ: replace the answer span with its question word ("6 วัน" -> "กี่วัน")."""
    before, after = cf.text[: slot["start"]], cf.text[slot["end"] :]
    surface = cf.text[slot["start"] : slot["end"]]
    if surface[:1].isdigit():
        before = before.rstrip()                  # "ไม่เกิน 60 วัน" -> "ไม่เกินกี่วัน" (keep "ณ วันใด")
    if surface[-1:].isdigit():                    # "วันที่ 25 ของเดือน" -> "วันที่เท่าไรของเดือน"
        after = after.lstrip()
    if m := re.search(r"\sและต้อง", after):      # drop a second, unrelated obligation after the asked span
        after = after[: m.start()]
    return tidy(before + slot["qword"] + after, doc_title)


def yesno(cf: ClauseFacts, doc_title: str) -> tuple[str, str] | None:
    p = cf.polarity
    if not p:
        return None
    text = cf.text
    after = [m for m in cf.mentions if m["type"] == O.BENEFIT and m["start"] >= p["end"]]
    if after:
        cut = after[0]["end"]
    else:
        exc = re.search(r"\s(?:ยกเว้น|เว้นแต่|แต่)", text[p["end"] :])
        cut = p["end"] + exc.start() if exc else len(text)
    core = (text[: p["start"]] + p["flip"] + text[p["end"] : cut]).rstrip()
    tail = "ได้หรือไม่" if p["flip"] == "สามารถ" and not core.endswith("ได้") else "หรือไม่"
    answer = p["marker"]
    exc = re.search(r"(?:ยกเว้น|เว้นแต่)\S*(?:\s\S+)*", text[cut:])
    if exc:  # keep the exception in the reference answer ("ไม่มีสิทธิ์ ยกเว้น...")
        answer += " " + tidy(exc.group(0), doc_title)
    return tidy(core + tail, doc_title), answer


def ref(corpus: Corpus, clause_id: str) -> str:
    d = corpus.doc_of(clause_id)
    return f"{d.title} ข้อ {clause_id.split('#')[1]}"


def _ev(corpus: Corpus, clause_ids: list[str]) -> dict:
    ids = list(dict.fromkeys(clause_ids))
    return {"evidence": ids, "sections": list(dict.fromkeys(corpus.clauses[c].section_id for c in ids)),
            "docs": list(dict.fromkeys(corpus.clauses[c].doc_id for c in ids))}


def _qualifiers(cf: ClauseFacts) -> list[str]:
    quals = [c["canonical"] for c in cf.conditions]
    quals += [m["canonical"] for m in cf.mentions if m["type"] == O.GROUP and m["canonical"] not in ("พนักงานทุกคน",)]
    return list(dict.fromkeys(quals))


def describe(cf: ClauseFacts, slot: dict) -> str:
    quals = _qualifiers(cf)
    return f"{slot['subject']} ({', '.join(quals)})" if quals else slot["subject"]



def _family(benefit: str) -> str:
    """Benefits that are meaningful to compare with each other."""
    if benefit.startswith(("ลา", "ค่าจ้างระหว่างลา")):
        return "leave"
    if benefit.startswith(("ค่ารักษาพยาบาล", "ค่าห้องผู้ป่วยใน", "ค่าทันตกรรม", "ค่าแว่นสายตา")):
        return "medical"
    if benefit.startswith("เงินช่วยเหลือ"):
        return "assistance"
    if benefit.startswith("เบี้ยเลี้ยง"):
        return "allowance"
    if benefit in ("ค่าล่วงเวลา", "ค่าทำงานในวันหยุด", "ค่าล่วงเวลาในวันหยุด"):
        return "overtime"
    if benefit in ("เงินสะสมกองทุนสำรองเลี้ยงชีพ", "เงินสมทบกองทุนสำรองเลี้ยงชีพ"):
        return "provident"
    if benefit.startswith("การปรับเงินเดือน"):
        return "raise"
    return benefit

def _verb_for(benefit: str) -> str:
    if benefit.startswith("ลา"):
        return ""
    if benefit.startswith("สินไหม"):
        return "เรียกร้อง"
    if benefit.startswith("ค่า"):
        return "เบิก"
    if benefit.startswith(("เงิน", "ทุน")):
        return "ขอ"
    if benefit.startswith("เบี้ยเลี้ยง"):
        return "เบิก"
    return "ใช้สิทธิ์"


def _noun_for(categories: set) -> str:
    if categories == {"leave"}:
        return "การลาประเภทใดบ้าง"
    if categories == {"welfare"}:
        return "สวัสดิการใดบ้าง"
    if categories == {"salary"}:
        return "รายการใดบ้างในหมวดเงินเดือนและค่าตอบแทน"
    return "เรื่องใดบ้าง"



PER = {"ต่อปี": "ปีละ", "ต่อครั้ง": "ครั้งละ", "ต่อวัน": "วันละ", "ต่อเดือน": "เดือนละ", "ต่อคน": "คนละ",
       "ต่อสัปดาห์": "สัปดาห์ละ", "ต่อครรภ์": "ครรภ์ละ", "ต่อกิโลเมตร": "กิโลเมตรละ"}
FILLER = re.compile(r"โดยได้รับค่าจ้าง|ล่วงหน้า|อย่างน้อย|ไม่เกิน|สูงสุด|ตามจริง|คำขอ|อนุมัติ|ต้อง|แนบ|ได้รับ|ได้|รับ|"
                    r"เบิก|ขอ|ยื่น|ภายใน|จาก|(?:ปี|ครั้ง|วัน|เดือน|คน|บุตร|ราย|ครรภ์|กิโลเมตร)ละ|จำนวน|บริษัท|จ่าย|"
                    r"เท่ากับ|แล้ว|ของ|และ|ใน|การ|ที่|มีสิทธิ์|มี|พนักงาน|ให้|เป็น|\s")
SHORT_UNITS = {"วัน", "วันทำการ", "บาท", "เท่า", "ครั้ง", "เดือน", "ดอลลาร์สหรัฐ", "ร้อยละ"}


def _cond_phrase(cf: ClauseFacts) -> str:
    parts = []
    for c in cf.conditions:
        t = c["canonical"]
        if t.startswith(("ตั้งแต่", "เกิน", "ติดต่อกัน", "ไม่ถึง")):
            parts.append(f"กรณี{t}")
        elif t.startswith("ผลการประเมิน"):
            parts.append(f"ถ้าได้{t}")
        else:
            parts.append(f"ถ้า{t}")
    groups = [m["canonical"] for m in cf.mentions if m["type"] == O.GROUP and m["start"] >= 0
              and m["canonical"] not in ("พนักงานทุกคน", "สมาชิกกองทุน")]
    if groups:
        parts.insert(0, f"ถ้าเป็น{groups[0]}")
    return " ".join(parts[:2])


def short_form(cf: ClauseFacts, slot: dict) -> str | None:
    """Colloquial short question built from the KG triple (subject + qualifiers + slot), as employees type it."""
    S = slot["subject"]
    if not S.startswith(("ลา", "ค่า", "เงิน", "เบี้ยเลี้ยง", "ทุน")):
        return None
    if not any(m["canonical"] == S and m["start"] >= 0 for m in cf.mentions):
        return None  # subject only inferred from the heading -> clause context matters
    # refuse if the clause carries a qualifier the KG did not capture (it would be lost -> ambiguous question)
    head = list(cf.text[: slot["start"]])
    for sp in [m for m in cf.mentions if m["start"] >= 0] + cf.conditions:
        for i in range(max(0, sp["start"]), min(len(head), sp["end"])):
            head[i] = " "
    residual = re.sub(FILLER, "", "".join(head))
    if len(re.sub(r"[^ก-๙]", "", residual)) > 2:
        return None
    pre = _cond_phrase(cf)
    pre = (pre + " ") if pre else ""
    if slot["kind"] == "value" and slot["unit"] in SHORT_UNITS:
        verb = _verb_for(S) if slot["unit"] in ("บาท", "ดอลลาร์สหรัฐ") else ""
        return f"{pre}{verb}{S}ได้{PER.get(slot['period'], '')}{slot['qword']}"
    if slot["kind"] == "deadline":
        how = "ล่วงหน้า" if "ล่วงหน้า" in cf.text[max(0, slot["start"] - 25): slot["start"]] else "ภายใน"
        return f"{pre}{_verb_for(S)}{S} ต้องยื่น{how}{slot['qword']}"
    if slot["kind"] == "document":
        return f"{pre}{_verb_for(S)}{S} ต้องใช้{slot['qword']}"
    if slot["kind"] == "authority" and slot.get("rel") == "APPROVED_BY":
        return f"{pre}{_verb_for(S)}{S} ต้องให้{slot['qword']}อนุมัติ"
    return None

# ----------------------------------------------------------------- generators
class Generator:
    def __init__(self, corpus: Corpus, facts: list[ClauseFacts], G: nx.MultiDiGraph):
        self.corpus, self.G = corpus, G
        self.facts = {cf.clause_id: cf for cf in facts}
        self.slots = {cid: clause_slots(cf, corpus) for cid, cf in self.facts.items()}
        self.title = {d: doc.title for d, doc in corpus.docs.items()}

    def t(self, cid: str) -> str:
        return self.title[self.facts[cid].doc_id]

    # ---- single-hop
    def single_hop(self) -> list[Candidate]:
        out = []
        for cid, cf in self.facts.items():
            if "วัตถุประสงค์" in self.corpus.section_of(cid).title:
                continue
            for s in self.slots[cid]:
                q = cloze(cf, s, self.t(cid))
                if s["answer"].replace(" ", "") in q.replace(" ", ""):
                    continue  # answer still visible in the question
                short = short_form(cf, s)
                out.append(Candidate(
                    question=q, answer=f"{s['answer']} — อ้างอิง {ref(self.corpus, cid)}: “{cf.text}”",
                    key_facts=s["facts"], hop="single", qtype=s["kind"], category=cf.category,
                    path=[nid("CLAUSE", cid), nid(O.BENEFIT, s["subject"])], score=1.0,
                    extra={"short": short} if short else {}, **_ev(self.corpus, [cid])))
            yn = yesno(cf, self.t(cid))
            if yn and (not self.slots[cid] or cf.polarity["negative"]):
                q, marker = yn
                out.append(Candidate(
                    question=q, answer=f"{marker} — อ้างอิง {ref(self.corpus, cid)}: “{cf.text}”",
                    key_facts=[{"polarity": "neg" if cf.polarity["negative"] else "pos", "clause": cid}], hop="single",
                    qtype="yesno", category=cf.category, path=[nid("CLAUSE", cid), nid(O.BENEFIT, cf.primary)],
                    score=1.0, **_ev(self.corpus, [cid])))
        # a short form is only usable if it identifies one answer (otherwise it is ambiguous)
        answers = defaultdict(set)
        for c in out:
            if c.extra.get("short"):
                answers[c.extra["short"]].add(c.answer.split(" — ")[0])
        for c in out:
            if c.extra.get("short") and len(answers[c.extra["short"]]) > 1:
                c.extra.pop("short")
        return out

    # ---- multi-hop: comparison
    def comparison(self) -> list[Candidate]:
        pool = []
        for cid, slots in self.slots.items():
            for s in slots:
                if s["kind"] == "value" and s["unit"] in UNIT_COMPARE:
                    pool.append((cid, s))
        groups = defaultdict(list)
        for cid, s in pool:
            groups[(s["unit"], s["period"])].append((cid, s))
        out = []
        for (unit, period), items in groups.items():
            for i in range(len(items)):
                for j in range(i + 1, len(items)):
                    (ca, sa), (cb, sb) = items[i], items[j]
                    fa, fb = self.facts[ca], self.facts[cb]
                    if fa.clause_id == fb.clause_id or fa.category != fb.category:
                        continue
                    if _family(sa["subject"]) != _family(sb["subject"]):
                        continue  # do not compare apples with oranges (e.g. a grant with a loan)
                    da, db = describe(fa, sa), describe(fb, sb)
                    if da == db:
                        continue
                    va, vb = sa["value"], sb["value"]
                    per = f"{period}" if period else ""
                    q = (f"ระหว่าง{da} กับ{db} อย่างใดได้{UNIT_COMPARE[unit]}{per}มากกว่ากัน "
                         f"และต่างกัน{qword_for_unit(unit)}")
                    if va == vb:
                        verdict = f"เท่ากัน คือ {fmt_qty(va, unit)}"
                    else:
                        (hi_d, hi_v), (lo_d, lo_v) = sorted([(da, va), (db, vb)], key=lambda x: -x[1])
                        verdict = (f"{hi_d} ได้มากกว่า ({fmt_qty(hi_v, unit)} เทียบกับ {fmt_qty(lo_v, unit)}) "
                                   f"ต่างกัน {fmt_qty(hi_v - lo_v, unit)}")
                    ans = f"{verdict} — อ้างอิง {ref(self.corpus, ca)} และ {ref(self.corpus, cb)}"
                    same_subject = sa["subject"] == sb["subject"]
                    score = 1.0 + (2.0 if same_subject else 0.5) + (0.5 if fa.doc_id != fb.doc_id else 0)
                    out.append(Candidate(
                        question=q, answer=ans, key_facts=sa["facts"] + sb["facts"], hop="multi", qtype="comparison",
                        category=fa.category, path=[nid(O.BENEFIT, sa["subject"]), nid("CLAUSE", ca),
                                                    nid("CLAUSE", cb), nid(O.BENEFIT, sb["subject"])],
                        score=score, extra={"values": [va, vb], "unit": unit}, **_ev(self.corpus, [ca, cb])))
        return out

    # ---- multi-hop: bridge
    def bridge(self, per_entity: int = 6) -> list[Candidate]:
        out = []
        for ent, d in self.G.nodes(data=True):
            if d["type"] not in (O.BENEFIT, O.CONCEPT):
                continue
            name = d["label"]
            cids = clauses_mentioning(self.G, ent)
            Bs = [(cb, s) for cb in cids for s in self.slots[cb]
                  if s["subject"] == name and s["kind"] in ("value", "deadline", "document", "authority", "date")]
            As = [ca for ca in cids if self.facts[ca].primary != name or self.facts[ca].refs]
            cands = []
            for ca in As:
                fa = self.facts[ca]
                yn = yesno(fa, self.t(ca))
                a_slot = next((s for s in self.slots[ca] if s["subject"] != name), None)
                if not yn and not a_slot:
                    continue
                for cb, sb in Bs:
                    fb = self.facts[cb]
                    if fb.section_id == fa.section_id:
                        continue
                    if yn:
                        qa, a_ans, a_facts = yn[0], yn[1], [{"polarity": "neg" if fa.polarity["negative"] else "pos",
                                                            "clause": ca}]
                    else:
                        qa, a_ans, a_facts = cloze(fa, a_slot, self.t(ca)), a_slot["answer"], a_slot["facts"]
                    qb = cloze(fb, sb, self.t(cb))
                    if sb["answer"].replace(" ", "") in qb.replace(" ", ""):
                        continue
                    score = 1.0 + (2.0 if fb.doc_id in fa.refs else 0) + (1.0 if fa.doc_id != fb.doc_id else 0)
                    score += (0.5 if d["type"] == O.CONCEPT else 0) + (0.5 if sb["kind"] == "value" else 0)
                    cands.append(Candidate(
                        question=f"{qa} และ{qb}",
                        answer=(f"(1) {a_ans} — อ้างอิง {ref(self.corpus, ca)}; (2) {sb['answer']} — อ้างอิง "
                                f"{ref(self.corpus, cb)}"),
                        key_facts=a_facts + sb["facts"], hop="multi", qtype="bridge", category=fb.category,
                        path=[nid("CLAUSE", ca), ent, nid("CLAUSE", cb)], score=score,
                        extra={"bridge_entity": name, "explicit_reference": fb.doc_id in fa.refs},
                        **_ev(self.corpus, [ca, cb])))
            cands.sort(key=lambda c: -c.score)
            seen_pairs = set()
            kept = 0
            for c in cands:
                key = tuple(c.evidence)
                if key in seen_pairs:
                    continue
                seen_pairs.add(key)
                out.append(c)
                kept += 1
                if kept >= per_entity:
                    break
        return out

    # ---- multi-hop: aggregation
    def aggregation(self) -> list[Candidate]:
        out = []
        index = defaultdict(list)  # (etype, entity, relation) -> [(clause, subject)]
        for cid, slots in self.slots.items():
            for s in slots:
                if s["kind"] == "document":
                    for e in s["entities"]:
                        for sj in s["subjects"]:
                            index[("doc", e)].append((cid, sj))
                elif s["kind"] == "authority" and s.get("rel") == "APPROVED_BY":
                    for sj in s["subjects"]:
                        index[("approver", s["entities"][0])].append((cid, sj))
        for cid, cf in self.facts.items():
            if not cf.polarity:
                continue
            after = [m for m in cf.mentions if m["type"] == O.BENEFIT and m["start"] >= cf.polarity["end"]]
            target = after[0]["canonical"] if after else cf.primary
            for m in cf.mentions:
                if m["type"] == O.GROUP and 0 <= m["start"] < cf.polarity["start"] and m["canonical"] != "พนักงานทุกคน":
                    pol = "neg" if cf.polarity["negative"] else "pos"
                    index[(f"group_{pol}", m["canonical"])].append((cid, target))
        for (kind, ent), pairs in index.items():
            if kind == "group_pos":
                continue  # eligibility is often implicit ("พนักงาน" = everyone) -> answer set not closed; skip
            by_subject: dict[str, str] = {}
            for cid, subj in pairs:
                by_subject.setdefault(subj, cid)
            subsets = [by_subject]
            if len(by_subject) > 5:  # split by category so each answer set stays small and complete
                subsets = [{s: c for s, c in by_subject.items() if self.facts[c].category == cat}
                           for cat in ("leave", "welfare", "salary")]
            for sub in subsets:
                secs = {self.facts[c].section_id for c in sub.values()}
                if len(sub) < 2 or len(sub) > 6 or len(secs) < 2:
                    continue
                cats = {self.facts[c].category for c in sub.values()}
                noun = _noun_for(cats)
                if kind == "doc":
                    q = f"มี{noun}ที่ต้องใช้{ent}"
                elif kind == "approver":
                    q = f"มี{noun}ที่ต้องได้รับอนุมัติจาก{ent}"
                else:  # group_neg: only explicit exclusions are in the graph, so scope the question to them
                    what = {"leave": "การลาประเภทใดบ้าง", "welfare": "สวัสดิการใดบ้าง",
                            "salary": "ค่าตอบแทนใดบ้าง"}.get(next(iter(cats)) if len(cats) == 1 else "",
                                                             "สิทธิ์หรือสวัสดิการใดบ้าง")
                    q = f"ตามระเบียบ HR มี{what}ที่ระบุไว้ชัดเจนว่า{ent}ไม่มีสิทธิ์"
                subjects = list(sub)
                cids = list(sub.values())
                ans = ", ".join(subjects) + " — อ้างอิง " + "; ".join(dict.fromkeys(ref(self.corpus, c) for c in cids))
                out.append(Candidate(
                    question=q, answer=ans, key_facts=[{"any": O.aliases_of(s)} for s in subjects], hop="multi",
                    qtype="aggregation", category=Counter(self.facts[c].category for c in cids).most_common(1)[0][0],
                    path=[f"{kind}:{ent}"] + [nid("CLAUSE", c) for c in cids], score=1.0 + 0.3 * len(secs),
                    extra={"anchor": ent, "anchor_kind": kind}, **_ev(self.corpus, cids)))
        return out

    # ---- multi-hop: procedure
    def procedure(self) -> list[Candidate]:
        out = []
        per_benefit = defaultdict(lambda: defaultdict(list))
        for cid, slots in self.slots.items():
            for s in slots:
                if s["kind"] == "document":
                    for sj in s["subjects"]:
                        per_benefit[sj]["document"].append((cid, s))
                elif s["kind"] == "authority" and s.get("rel") == "APPROVED_BY":
                    for sj in s["subjects"]:
                        per_benefit[sj]["authority"].append((cid, s))
                elif s["kind"] == "deadline":
                    per_benefit[s["subject"]]["deadline"].append((cid, s))
        for ben, kinds in per_benefit.items():
            uniq = {k: v[0] for k, v in kinds.items() if len(v) == 1}
            if len(uniq) < 2 or len({c for c, _ in uniq.values()}) < 2:
                continue
            parts, answers, facts, cids = [], [], [], []
            for k in ("document", "authority", "deadline"):
                if k not in uniq:
                    continue
                cid, s = uniq[k]
                if k == "document":
                    parts.append(f"แนบ{s['qword']}")
                elif k == "authority":
                    parts.append(f"ได้รับอนุมัติจาก{s['qword']}")
                else:
                    before = self.facts[cid].text[max(0, s["start"] - 25) : s["start"]]
                    parts.append(("ยื่นล่วงหน้า" if "ล่วงหน้า" in before else "ดำเนินการภายใน") + s["qword"])
                answers.append(f"{s['answer']} ({ref(self.corpus, cid)})")
                facts += s["facts"]
                cids.append(cid)
            q = f"หากต้องการ{_verb_for(ben)}{ben} ต้อง" + " และต้อง".join(parts)
            out.append(Candidate(
                question=q, answer="; ".join(answers), key_facts=facts, hop="multi", qtype="procedure",
                category=self.facts[cids[0]].category, path=[nid(O.BENEFIT, ben)] + [nid("CLAUSE", c) for c in cids],
                score=1.0 + 0.5 * len(parts), **_ev(self.corpus, cids)))
        return out

    def all_candidates(self) -> list[Candidate]:
        cands = self.single_hop() + self.comparison() + self.bridge() + self.aggregation() + self.procedure()
        return [c for c in cands if self.answerable(c)]

    def answerable(self, c: Candidate) -> bool:
        """Sanity check: every key fact must be findable in the evidence text."""
        from grapheval.thai import contains_fact

        ev = " ".join(self.facts[cid].text + " " + self.corpus.section_of(cid).title for cid in c.evidence)
        for f in c.key_facts:
            if "any" in f and not contains_fact(ev, f["any"]):
                return False
        return True


# ----------------------------------------------------------------- selection
def select(cands: list[Candidate], corpus: Corpus, cfg: dict, exclude_headings: list[str]) -> list[Candidate]:
    """Coverage-aware, category-balanced greedy selection with near-duplicate filtering."""
    g = cfg["generation"]
    rng = random.Random(g["seed"])
    total, ratio = int(g["target_total"]), float(g["multi_hop_ratio"])
    shares = g["category_share"]
    s_sum = sum(shares.values())
    quota = {}
    for cat, w in shares.items():
        n_cat = total * w / s_sum
        quota[(cat, "multi")] = round(n_cat * ratio)
        quota[(cat, "single")] = round(n_cat) - quota[(cat, "multi")]
    cells = defaultdict(list)
    for c in cands:
        c.extra["_tok"] = tokenize(c.question)
        c.extra["_rand"] = rng.random()
        cells[(c.category, c.hop)].append(c)
    # move unused quota to cells that still have candidates (same hop first)
    for key in list(quota):
        short = quota[key] - len(cells.get(key, []))
        if short > 0:
            quota[key] -= short
            donors = sorted([k for k in quota if k[1] == key[1] and k != key], key=lambda k: -len(cells.get(k, [])))
            donors += [k for k in quota if k[1] != key[1]]
            for d in donors:
                room = len(cells.get(d, [])) - quota[d]
                give = min(room, short)
                if give > 0:
                    quota[d] += give
                    short -= give
                if short <= 0:
                    break

    covered_sec, covered_cl = set(), set()
    type_count = Counter()
    selected: list[Candidate] = []
    thr = float(g["dedupe_threshold"])
    content = set(s for s in corpus.sections if not any(h in corpus.sections[s].title for h in exclude_headings))

    def gain(c: Candidate, key) -> float:
        new_sec = len(set(c.sections) & content - covered_sec)
        new_cl = len(set(c.evidence) - covered_cl)
        return 10 * new_sec + 2 * new_cl + c.score - 0.7 * type_count[(key, c.qtype)] + c.extra["_rand"]

    def is_dup(c: Candidate) -> bool:
        # duplicate = same question type over the same evidence, or near-identical wording
        ev = set(c.evidence)
        return any((c.qtype == s.qtype and ev == set(s.evidence) and c.hop == "multi")
                   or jaccard(c.extra["_tok"], s.extra["_tok"]) >= thr for s in selected)

    def take(c: Candidate, key) -> None:
        nonlocal covered_sec, covered_cl
        selected.append(c)
        covered_sec |= set(c.sections)
        covered_cl |= set(c.evidence)
        type_count[(key, c.qtype)] += 1

    active = {k for k in quota if quota[k] > 0}
    filled = Counter()
    while active:  # round-robin over (category, hop) cells -> balanced categories (fairness)
        for key in sorted(active):
            pool = [c for c in cells[key] if not c.extra.get("_used")]
            if not pool:
                active.discard(key)
                continue
            best = max(pool, key=lambda c: gain(c, key))
            best.extra["_used"] = True
            if is_dup(best):
                continue
            take(best, key)
            filled[key] += 1
            if filled[key] >= quota[key]:
                active.discard(key)
    # top-up: if some cells ran dry, fill the remaining slots from any cell, keeping the hop ratio
    while len(selected) < total:
        n_multi = sum(c.hop == "multi" for c in selected)
        want = "multi" if n_multi < round(total * ratio) else "single"
        pool = [c for c in cands if not c.extra.get("_used") and c.hop == want] or \
               [c for c in cands if not c.extra.get("_used")]
        if not pool:
            break
        best = max(pool, key=lambda c: gain(c, (c.category, c.hop)))
        best.extra["_used"] = True
        if not is_dup(best):
            take(best, (best.category, best.hop))
    for c in selected:
        c.extra.pop("_tok", None)
        c.extra.pop("_rand", None)
        c.extra.pop("_used", None)
    for c in cands:
        c.extra.pop("_used", None)
    selected.sort(key=lambda c: (["leave", "welfare", "salary"].index(c.category) if c.category in
                                 ("leave", "welfare", "salary") else 9, c.hop != "single", c.evidence[0]))
    for i, c in enumerate(selected, 1):
        c.qid = f"GE-{i:04d}"
    return selected


# ----------------------------------------------------------------- phrasing
# formal policy wording -> what employees actually type (each applied with p=0.5, seeded per question)
SYNONYMS = [
    ("ลาพักผ่อนประจำปี", "ลาพักร้อน"), ("ผู้บังคับบัญชาชั้นต้น", "หัวหน้างาน"), ("การทำงานล่วงเวลา", "การทำโอที"),
    ("ค่าล่วงเวลา", "ค่าโอที"), ("ฝ่ายทรัพยากรบุคคล", "ฝ่ายบุคคล"), ("ค่ารักษาพยาบาลผู้ป่วยนอก", "ค่ารักษา OPD"),
    ("ค่ารักษาพยาบาลผู้ป่วยใน", "ค่ารักษา IPD"), ("วันทำการ", "วันทำงาน"), ("ลาอุปสมบท", "ลาบวช"),
    ("ลาเพื่อสมรส", "ลาแต่งงาน"), ("ค่าทันตกรรม", "ค่าทำฟัน"), ("ค่าแว่นสายตา", "ค่าแว่นตา"),
    ("ลาคลอดบุตร", "ลาคลอด"), ("ลากิจธุระ", "ลากิจ"), ("ลาเพื่อจัดการงานศพ", "ลางานศพ"),
    ("กองทุนสำรองเลี้ยงชีพ", "กองทุนสำรองฯ"), ("อัตราค่าจ้างรายชั่วโมง", "ค่าแรงต่อชั่วโมง"),
    ("การปรับเงินเดือนประจำปี", "การขึ้นเงินเดือน"), ("เบี้ยเลี้ยงเดินทางในประเทศ", "เบี้ยเลี้ยงต่างจังหวัด"),
    ("ค่าชดเชยน้ำมัน", "ค่าน้ำมัน"), ("ผ่านการทดลองงาน", "ผ่านโปร"), ("พนักงานทดลองงาน", "พนักงานที่ยังไม่ผ่านโปร"),
    ("ร้อยละเท่าไร", "กี่เปอร์เซ็นต์"), ("หรือไม่", "ไหม"), ("เท่าไร", "เท่าไหร่"),
]
PREFIXES = {"n": ["", "", "อยากทราบว่า", "ขอทราบว่า"], "m": ["สอบถามครับ ", "รบกวนสอบถามครับ "],
            "f": ["สอบถามค่ะ ", "รบกวนสอบถามค่ะ "]}
SUFFIXES = {"n": ["", "?"], "m": [" ครับ"], "f": [" คะ"]}


def paraphrase_offline(c: Candidate, seed: int) -> str:
    rng = random.Random(f"{seed}-{c.qid}")
    q = c.question
    if c.extra.get("short") and rng.random() < 0.5:
        q = c.extra["short"]
        c.extra["form"] = "short"
    for formal, casual in SYNONYMS:
        if formal in q and rng.random() < 0.5:
            q = q.replace(formal, casual)
    persona = rng.choice(["n", "n", "m", "f"])
    if persona == "n":
        q = rng.choice(PREFIXES["n"]) + q + rng.choice(SUFFIXES["n"])
    elif rng.random() < 0.5:   # one polite particle only: either opening or closing
        q = rng.choice(PREFIXES[persona]) + q
    else:
        q = q + rng.choice(SUFFIXES[persona])
    return q.strip()


LLM_REWRITE_PROMPT = """คุณกำลังช่วยสร้างชุดคำถามทดสอบ (test set) ภาษาไทยสำหรับ HR chatbot

ข้อเท็จจริงจากเอกสารนโยบาย (ห้ามใช้ข้อมูลอื่น):
{evidence}

คำถามต้นแบบที่ระบบสร้างจากการเดิน Knowledge Graph (ประเภท: {qtype}, ระดับ: {hop}):
{template}

คำตอบอ้างอิง: {answer}

จงเขียนคำถามใหม่ 1 ข้อ ให้เป็นภาษาพูดที่พนักงานทั่วไปจะพิมพ์ถาม chatbot อย่างเป็นธรรมชาติ โดย
1) ต้องถามสิ่งเดียวกับคำถามต้นแบบ และต้องใช้ข้อเท็จจริงทุกข้อข้างต้นในการตอบ{multi_hint}
2) ห้ามบอกคำตอบหรือตัวเลขที่เป็นคำตอบไว้ในคำถาม และห้ามยกตัวอย่างรายการที่อยู่ในคำตอบ
3) ห้ามอ้างรหัสเอกสารหรือเลขข้อ และห้ามถามเพิ่มเรื่องอื่นนอกจากคำถามต้นแบบ{type_hint}
แล้วเขียนคำตอบอ้างอิงที่สั้น กระชับ ถูกต้องตามข้อเท็จจริง
ตอบเป็น JSON เท่านั้น: {{"question": "...", "answer": "..."}}"""


TYPE_HINTS = {
    "aggregation": "\n4) คำถามแบบรวบรวมรายการ: ให้ถามว่ามีอะไรบ้างโดยระบุเพียงเงื่อนไขร่วม (เช่น เอกสารหรือผู้อนุมัติ) "
                   "ห้ามใบ้หรือยกตัวอย่างรายการใด ๆ",
    "comparison": "\n4) คำถามเปรียบเทียบ: ต้องถามทั้งว่าอย่างใดมากกว่าและต่างกันเท่าไร",
    "procedure": "\n4) คำถามขั้นตอน: ต้องถามครบทุกส่วน (เอกสาร ผู้อนุมัติ กำหนดเวลา) ตามคำถามต้นแบบ",
}


def rephrase(selected: list[Candidate], corpus: Corpus, cfg: dict, llm=None, facts=None) -> None:
    """Natural-language layer. LLM rewrites run in parallel; anything rejected falls back to offline paraphrase."""
    from grapheval.thai import contains_fact

    seed = cfg["generation"]["seed"]
    for c in selected:
        c.template_question = c.question

    def ask(c: Candidate):
        evidence = "\n".join(f"- [{ref(corpus, cid)}] {corpus.clauses[cid].text}" for cid in c.evidence)
        hint = " โดยรวมเป็นคำถามเดียวที่ต้องเชื่อมข้อมูลหลายจุด (multi-hop)" if c.hop == "multi" else ""
        try:
            return llm.complete_json(LLM_REWRITE_PROMPT.format(
                evidence=evidence, qtype=c.qtype, hop=c.hop, template=c.question, answer=c.answer, multi_hint=hint,
                type_hint=TYPE_HINTS.get(c.qtype, "")))
        except Exception as e:
            return {"_error": str(e)[:200]}

    use_llm = llm is not None and llm.enabled
    outs = llm.map(ask, selected, label="LLM rephrase") if use_llm else [None] * len(selected)
    for c, out in zip(selected, outs):
        if out is not None:
            if "_error" in out:
                c.extra["llm_error"] = out["_error"]
            else:
                q, a = str(out.get("question", "")).strip(), str(out.get("answer", "")).strip()
                leaks = any("any" in f and contains_fact(q, f["any"]) and not contains_fact(c.question, f["any"])
                            for f in c.key_facts)
                if q and not leaks:
                    c.question = q
                    c.generator = "llm"
                    if a and all(contains_fact(a, f["any"]) for f in c.key_facts if "any" in f):
                        c.answer = a + " — " + c.answer.split(" — ", 1)[-1] if " — " in c.answer else a
                    continue
                c.extra["llm_rejected"] = "leaks_answer" if leaks else "empty"
        if cfg["generation"].get("paraphrase", True):
            c.question = paraphrase_offline(c, seed)
