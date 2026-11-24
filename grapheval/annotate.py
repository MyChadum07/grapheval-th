"""Expert review (Objective 2): stratified 20 % sample -> Excel rating sheet -> Cohen's kappa.

Two HR/QA experts rate each sampled synthetic question independently (1 = ผ่าน, 0 = ไม่ผ่าน) on:
  ถูกต้อง        - the reference answer is correct according to the policy
  ตอบได้จากเอกสาร - the question can be answered from the documents alone
  เป็นธรรมชาติ    - phrasing is natural Thai an employee might use
  ใช้งานได้       - overall: keep this question in the test set
Cohen's kappa measures inter-rater agreement (target >= 0.6 = substantial, Landis & Koch 1977);
the approval rate (both experts say ใช้งานได้ = 1) measures quality.
When nearly every question passes, kappa can be low although the experts agree on almost every row
(the "kappa paradox", Feinstein & Cicchetti 1990), so PABAK and Gwet's AC1 are reported next to it.
Each expert also writes the minutes they spent, which replaces the assumed review time of Objective 3.
"""
from __future__ import annotations

import hashlib
import json
import random
from collections import defaultdict
from pathlib import Path

CRITERIA = ["ถูกต้อง", "ตอบได้จากเอกสาร", "เป็นธรรมชาติ", "ใช้งานได้"]
RATERS = ["A", "B"]
RATING_SHEET = "ให้คะแนน"
REVIEWER_SHEET = "ผู้ประเมิน"
REVIEWER_HEAD = ["ผู้ประเมิน", "ชื่อ", "ตำแหน่ง / ประสบการณ์", "เวลาที่ใช้ตรวจทั้งหมด (นาที)", "วันที่ตรวจ"]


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


def export_sheet(sample: list[dict], corpus, path: Path) -> Path:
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
        f"เมื่อตรวจเสร็จ ให้กรอกชื่อและเวลาที่ใช้ตรวจทั้งหมด (นาที) ในชีต “{REVIEWER_SHEET}” "
        "(ใช้คำนวณเวลาจริงของวัตถุประสงค์ 3)",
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

    ws = wb.create_sheet(RATING_SHEET)
    head = ["qid", "หมวด", "ระดับ", "ประเภท", "คำถาม", "คำตอบอ้างอิง", "หลักฐานจากเอกสาร"]
    rate_cols = [f"{r}_{c}" for r in RATERS for c in CRITERIA] + [f"{r}_หมายเหตุ" for r in RATERS]
    ws.append(head + rate_cols)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F3A68")
        c.alignment = Alignment(wrap_text=True, vertical="center")
    for it in sample:
        ev = "\n".join(f"[{cid}] {corpus.clauses[cid].text}" for cid in it["evidence"])
        row = [it["qid"], it["category"], it["hop"], it["qtype"], it["question"], it["answer"], ev]
        row += [None] * len(rate_cols)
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

    wr = wb.create_sheet(REVIEWER_SHEET)
    wr.append(REVIEWER_HEAD)
    for r in RATERS:
        wr.append([r, None, None, None, None])
    for c in wr[1]:
        c.font = Font(bold=True)
    for col, w in zip("ABCDE", (12, 28, 30, 28, 16)):
        wr.column_dimensions[col].width = w
    path = Path(path)
    wb.save(path)
    return path


def sheet_has_ratings(path: Path) -> bool:
    """True if any rater cell (A_*/B_*) is filled, so a rerun must not overwrite the file."""
    from openpyxl import load_workbook

    try:
        rows = list(load_workbook(path, data_only=True)[RATING_SHEET].iter_rows(values_only=True))
    except Exception:  # unreadable or renamed sheet: keep it rather than risk losing ratings
        return True
    cols = [i for i, h in enumerate(rows[0] if rows else []) if isinstance(h, str) and h[:2] in ("A_", "B_")]
    return any(i < len(r) and r[i] not in (None, "") for r in rows[1:] for i in cols)


# ------------------------------------------------------------------ agreement statistics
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


def pabak(a: list, b: list) -> float | None:
    """Prevalence-adjusted bias-adjusted kappa (Byrt et al. 1993) for the 0/1 scale: 2 * agreement - 1."""
    if not a or len(a) != len(b):
        return None
    return 2 * sum(x == y for x, y in zip(a, b)) / len(a) - 1


def gwet_ac1(a: list, b: list) -> float | None:
    """Gwet's AC1 (2008): chance agreement from the average prevalence, stable when nearly all items pass."""
    if not a or len(a) != len(b):
        return None
    n, cats = len(a), sorted(set(a) | set(b) | {0, 1})
    po = sum(x == y for x, y in zip(a, b)) / n
    pe = sum(p * (1 - p) for p in ((a.count(k) + b.count(k)) / (2 * n) for k in cats)) / (len(cats) - 1)
    return (po - pe) / (1 - pe)


def bootstrap_ci(a: list, b: list, stat=cohen_kappa, n_boot: int = 2000, seed: int = 42) -> list | None:
    """95 % percentile interval over rows resampled with replacement (seeded, so reruns agree)."""
    if len(a) < 2 or len(a) != len(b):
        return None
    rng = random.Random(seed)
    vals = []
    for _ in range(n_boot):
        idx = [rng.randrange(len(a)) for _ in a]
        v = stat([a[i] for i in idx], [b[i] for i in idx])
        if v is not None:
            vals.append(v)
    vals.sort()
    return [round(vals[int(0.025 * (len(vals) - 1))], 3), round(vals[int(0.975 * (len(vals) - 1))], 3)] if vals else None


def interpret(k: float | None) -> str:
    if k is None:
        return "ยังไม่มีข้อมูล"
    if k < 0:
        return "ต่ำกว่าความบังเอิญ"
    for lim, txt in ((0.2, "เล็กน้อย"), (0.4, "พอใช้"), (0.6, "ปานกลาง"), (0.8, "สูง (substantial)")):
        if k <= lim:
            return txt
    return "สูงมาก (almost perfect)"


def _num(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _r(x: float | None) -> float | None:
    return None if x is None else round(x, 3)


def _rated_digest(rows) -> str:
    h = hashlib.sha256()
    for qid, question, answer in rows:
        h.update(f"{qid}\t{question}\t{answer}\n".encode("utf-8"))
    return h.hexdigest()


def kappa_matches_testset(kp: dict | None, testset: list[dict]) -> bool | None:
    """Were these ratings given to the questions in the current test set? None = result file has no record."""
    if not kp or "rated_qids" not in kp:
        return None
    by = {t["qid"]: t for t in testset}
    if any(q not in by for q in kp["rated_qids"]):
        return False
    return _rated_digest((q, by[q]["question"], by[q]["answer"]) for q in kp["rated_qids"]) == kp["rated_digest"]


def kappa_from_sheet(path: Path, llm_review: Path | None = None) -> dict:
    from openpyxl import load_workbook

    wb = load_workbook(path, data_only=True)
    rows = list(wb[RATING_SHEET].iter_rows(values_only=True))
    head, data = list(rows[0]), [r for r in rows[1:] if r and r[0]]
    col = {h: i for i, h in enumerate(head)}
    report = {"file": str(path), "criteria": {}}

    for c in CRITERIA:
        pairs = [(_num(r[col[f"A_{c}"]]), _num(r[col[f"B_{c}"]])) for r in data]
        pairs = [(x, y) for x, y in pairs if x is not None and y is not None]
        a, b = [x for x, _ in pairs], [y for _, y in pairs]
        k = cohen_kappa(a, b)
        report["criteria"][c] = {
            "n_rated": len(pairs), "kappa": _r(k), "kappa_ci95": bootstrap_ci(a, b), "interpretation": interpret(k),
            "pabak": _r(pabak(a, b)), "gwet_ac1": _r(gwet_ac1(a, b)),
            "percent_agreement": round(sum(x == y for x, y in pairs) / len(pairs), 3) if pairs else None,
            "pass_rate_A": round(sum(a) / len(a), 3) if a else None,
            "pass_rate_B": round(sum(b) / len(b), 3) if b else None}
    usable = [(_num(r[col["A_ใช้งานได้"]]), _num(r[col["B_ใช้งานได้"]])) for r in data]
    usable = [(x, y) for x, y in usable if x is not None and y is not None]
    report["approval_rate_both"] = round(sum(1 for x, y in usable if x == 1 and y == 1) / len(usable), 3) if usable else None
    report["target_met"] = (report["criteria"]["ใช้งานได้"]["kappa"] or 0) >= 0.6 if usable else None

    # which questions were rated: lets the report detect ratings that belong to an older test set
    rated = [r for r in data if any(_num(r[col[f"{x}_{c}"]]) is not None for x in RATERS for c in CRITERIA)]
    report["rated_qids"] = [r[col["qid"]] for r in rated]
    report["rated_digest"] = _rated_digest((r[col["qid"]], r[col["คำถาม"]], r[col["คำตอบอ้างอิง"]]) for r in rated)

    # measured review time (Objective 3), if the experts filled in the reviewer sheet
    times = {}
    if REVIEWER_SHEET in wb.sheetnames:
        for r in list(wb[REVIEWER_SHEET].iter_rows(values_only=True))[1:]:
            if not r or r[0] not in RATERS or len(r) < 4:
                continue
            try:
                minutes = float(r[3])
            except (TypeError, ValueError):
                continue
            n = sum(any(_num(x[col[f"{r[0]}_{c}"]]) is not None for c in CRITERIA) for x in data)
            if minutes > 0 and n:
                times[r[0]] = {"minutes": minutes, "questions": n, "minutes_per_question": round(minutes / n, 2)}
    report["review_time"] = ({"by_rater": times, "minutes_per_question":
                              round(sum(t["minutes_per_question"] for t in times.values()) / len(times), 2)}
                             if times else None)
    if llm_review:
        report["llm_review"] = compare_llm_review(data, col, Path(llm_review))
    return report


def compare_llm_review(data: list, col: dict, llm_review: Path) -> dict:
    """Agreement of the LLM pre-check (/review-questions) with each expert and with their consensus.
    The LLM verdicts never enter the A_/B_ columns, so the experts are not anchored by them."""
    llm = {}
    with open(llm_review, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                x = json.loads(line)
                llm[x.get("qid")] = x
    out = {"file": llm_review.name, "criteria": {}}
    for c in CRITERIA:
        trip = [(_num(llm[r[col["qid"]]].get(c)), _num(r[col[f"A_{c}"]]), _num(r[col[f"B_{c}"]]))
                for r in data if r[col["qid"]] in llm]
        trip = [t for t in trip if t[0] is not None]
        va = [(m, x) for m, x, _ in trip if x is not None]
        vb = [(m, y) for m, _, y in trip if y is not None]
        cons = [(m, x) for m, x, y in trip if x is not None and x == y]
        out["criteria"][c] = {
            "n": len(trip),
            "kappa_vs_A": _r(cohen_kappa([m for m, _ in va], [x for _, x in va])),
            "kappa_vs_B": _r(cohen_kappa([m for m, _ in vb], [y for _, y in vb])),
            "kappa_vs_consensus": _r(cohen_kappa([m for m, _ in cons], [x for _, x in cons])),
            "agreement_vs_consensus": round(sum(m == x for m, x in cons) / len(cons), 3) if cons else None}
    return out
