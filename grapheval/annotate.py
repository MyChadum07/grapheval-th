"""Expert review (Objective 2): stratified 20 % sample -> Excel rating sheet -> Cohen's kappa.

Two HR/QA experts rate each sampled synthetic question independently (1 = ผ่าน, 0 = ไม่ผ่าน) on:
  ถูกต้อง        - the reference answer is correct according to the policy
  ตอบได้จากเอกสาร - the question can be answered from the documents alone
  เป็นธรรมชาติ    - phrasing is natural Thai an employee might use
  ใช้งานได้       - overall: keep this question in the test set
Cohen's kappa measures inter-rater agreement (target >= 0.6 = substantial, Landis & Koch 1977);
the approval rate (both experts say ใช้งานได้ = 1) measures quality.
"""
from __future__ import annotations

import random
from collections import defaultdict
from pathlib import Path

CRITERIA = ["ถูกต้อง", "ตอบได้จากเอกสาร", "เป็นธรรมชาติ", "ใช้งานได้"]
RATERS = ["A", "B"]


def stratified_sample(items: list[dict], ratio: float, seed: int) -> list[dict]:
    rng = random.Random(seed)
    strata = defaultdict(list)
    for it in items:
        strata[(it["category"], it["hop"])].append(it)
    n_total = round(len(items) * ratio)
    out = []
    keys = sorted(strata)
    for k in keys:
        share = round(n_total * len(strata[k]) / len(items))
        out += rng.sample(strata[k], min(share, len(strata[k])))
    rest = [it for it in items if it not in out]
    while len(out) < n_total and rest:
        out.append(rest.pop(rng.randrange(len(rest))))
    return sorted(out[:n_total], key=lambda it: it["qid"])


def export_sheet(sample: list[dict], corpus, path: Path, llm_ratings: dict | None = None) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = Workbook()
    ws0 = wb.active
    ws0.title = "คำแนะนำ"
    guide = [
        "แบบประเมินคุณภาพคำถามสังเคราะห์ — GraphEval-TH",
        "",
        "ผู้ประเมิน 2 คน (A และ B) ให้คะแนนแยกกันโดยไม่ปรึกษากัน แล้วส่งไฟล์คืน",
        "ใส่ 1 = ผ่าน, 0 = ไม่ผ่าน ในคอลัมน์ของตนเอง (A_... หรือ B_...)",
        "",
        "ถูกต้อง: คำตอบอ้างอิงถูกต้องตามระเบียบ",
        "ตอบได้จากเอกสาร: ตอบได้จากเอกสารนโยบายเท่านั้น ไม่ต้องใช้ความรู้นอกเอกสาร",
        "เป็นธรรมชาติ: ภาษาไทยอ่านลื่น ใกล้เคียงคำถามที่พนักงานถามจริง",
        "ใช้งานได้: ควรเก็บคำถามนี้ไว้ในชุดทดสอบ",
        "",
        "คำนวณผล: python -m grapheval kappa --file <ไฟล์นี้>",
    ]
    for i, line in enumerate(guide, 1):
        ws0.cell(row=i, column=1, value=line)
    ws0["A1"].font = Font(bold=True, size=14)
    ws0.column_dimensions["A"].width = 100

    ws = wb.create_sheet("ให้คะแนน")
    head = ["qid", "หมวด", "ระดับ", "ประเภท", "คำถาม", "คำตอบอ้างอิง", "หลักฐานจากเอกสาร"]
    rate_cols = [f"{r}_{c}" for r in RATERS for c in CRITERIA] + [f"{r}_หมายเหตุ" for r in RATERS]
    if llm_ratings:
        rate_cols += [f"LLM_{c}" for c in CRITERIA]
    ws.append(head + rate_cols)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F3A68")
        c.alignment = Alignment(wrap_text=True, vertical="center")
    for it in sample:
        ev = "\n".join(f"[{cid}] {corpus.clauses[cid].text}" for cid in it["evidence"])
        row = [it["qid"], it["category"], it["hop"], it["qtype"], it["question"], it["answer"], ev]
        row += [None] * (len(RATERS) * len(CRITERIA) + len(RATERS))
        if llm_ratings:
            row += [llm_ratings.get(it["qid"], {}).get(c) for c in CRITERIA]
        ws.append(row)
    widths = [10, 9, 8, 12, 55, 55, 60] + [11] * len(rate_cols)
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = w
    for row in ws.iter_rows(min_row=2):
        for c in row[:7]:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    dv = DataValidation(type="list", formula1='"1,0"', allow_blank=True)
    ws.add_data_validation(dv)
    first = len(head) + 1
    for j in range(len(RATERS) * len(CRITERIA)):
        col = ws.cell(row=1, column=first + j).column_letter
        dv.add(f"{col}2:{col}{len(sample) + 1}")
    ws.freeze_panes = "E2"
    path = Path(path)
    wb.save(path)
    return path


def cohen_kappa(a: list, b: list) -> float | None:
    if not a or len(a) != len(b):
        return None
    labels = sorted(set(a) | set(b))
    n = len(a)
    po = sum(x == y for x, y in zip(a, b)) / n
    pe = sum((a.count(lab) / n) * (b.count(lab) / n) for lab in labels)
    if pe == 1:
        return 1.0 if po == 1 else 0.0
    return (po - pe) / (1 - pe)


def interpret(k: float | None) -> str:
    if k is None:
        return "ยังไม่มีข้อมูล"
    for lim, txt in ((0, "ต่ำกว่าความบังเอิญ"), (0.2, "เล็กน้อย"), (0.4, "พอใช้"), (0.6, "ปานกลาง"),
                     (0.8, "สูง (substantial)")):
        if k <= lim:
            return txt
    return "สูงมาก (almost perfect)"


def kappa_from_sheet(path: Path) -> dict:
    from openpyxl import load_workbook

    ws = load_workbook(path, data_only=True)["ให้คะแนน"]
    rows = list(ws.iter_rows(values_only=True))
    head, data = list(rows[0]), rows[1:]
    col = {h: i for i, h in enumerate(head)}
    report = {"file": str(path), "criteria": {}}

    def num(v):
        try:
            return int(v)
        except (TypeError, ValueError):
            return None

    for c in CRITERIA:
        pairs = [(num(r[col[f"A_{c}"]]), num(r[col[f"B_{c}"]])) for r in data]
        pairs = [(x, y) for x, y in pairs if x is not None and y is not None]
        a, b = [x for x, _ in pairs], [y for _, y in pairs]
        k = cohen_kappa(a, b)
        entry = {"n_rated": len(pairs), "kappa": None if k is None else round(k, 3), "interpretation": interpret(k),
                 "percent_agreement": round(sum(x == y for x, y in pairs) / len(pairs), 3) if pairs else None,
                 "pass_rate_A": round(sum(a) / len(a), 3) if a else None,
                 "pass_rate_B": round(sum(b) / len(b), 3) if b else None}
        if f"LLM_{c}" in col:  # optional: LLM-as-rater vs expert consensus
            cons = [(num(r[col[f"LLM_{c}"]]), num(r[col[f"A_{c}"]])) for r in data
                    if num(r[col[f"A_{c}"]]) is not None and num(r[col[f"A_{c}"]]) == num(r[col[f"B_{c}"]])]
            cons = [(x, y) for x, y in cons if x is not None]
            kl = cohen_kappa([x for x, _ in cons], [y for _, y in cons])
            entry["kappa_llm_vs_consensus"] = None if kl is None else round(kl, 3)
        report["criteria"][c] = entry
    usable = [(num(r[col["A_ใช้งานได้"]]), num(r[col["B_ใช้งานได้"]])) for r in data]
    usable = [(x, y) for x, y in usable if x is not None and y is not None]
    report["approval_rate_both"] = round(sum(1 for x, y in usable if x == 1 and y == 1) / len(usable), 3) if usable else None
    report["target_met"] = (report["criteria"]["ใช้งานได้"]["kappa"] or 0) >= 0.6 if usable else None
    return report
