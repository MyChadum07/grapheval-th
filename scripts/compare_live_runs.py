"""Summarize GraphEval live runs against hrbot (T11) into reports/chatbot_llm_comparison.md.

    python scripts/compare_live_runs.py                 # newest full run per answer writer (rules / each model)
    python scripts/compare_live_runs.py RUN_ID RUN_ID   # these runs, in this order

Reads outputs/company/eval/live_runs/<id>.json (written by the GraphEval-TH service, POST /api/run).
Only numbers from those files are written; nothing is estimated.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "outputs" / "company" / "eval" / "live_runs"
OUT = ROOT / "reports" / "chatbot_llm_comparison.md"


def writer(run: dict) -> str:
    models = run["summary"]["llm"]["models"]
    return max(models, key=models.get) if models else "rules"


def pct(x) -> str:
    return "–" if x is None else f"{x * 100:.1f}%"


def main(ids: list[str]) -> int:
    runs = [json.loads(p.read_text("utf-8")) for p in sorted(RUNS.glob("*.json"), key=lambda p: p.stat().st_mtime)]
    runs = [r for r in runs if r.get("status") == "done"]
    if ids:
        runs = [next(r for r in runs if r["id"] == i) for i in ids]
    else:
        newest: dict[str, dict] = {}
        for r in runs:
            if r["n"] == max(x["n"] for x in runs):
                newest[writer(r)] = r
        runs = sorted(newest.values(), key=lambda r: (writer(r) != "rules", r["started"]))
    if not runs:
        print(f"ไม่พบผลรันใน {RUNS}")
        return 1
    names = [writer(r) for r in runs]
    L = [f"# แชทบอท HR: ระบบกฎ เทียบกับ LLM บนเครื่อง (T11)", "",
         f"สร้างเมื่อ {datetime.now():%Y-%m-%d %H:%M} จาก `outputs/company/eval/live_runs/` "
         "(" + ", ".join(f"`{r['id']}`" for r in runs) + ") ด้วย `scripts/compare_live_runs.py`", "",
         "ทุกรอบยิงชุดทดสอบเดียวกันของบริษัทจำลองผ่าน HTTP (`POST /api/run`, `sample` = 0) ตัดสินด้วย key facts "
         "ของ GraphEval-TH ซึ่งคำนวณเฉลยเองจาก KG + ข้อมูลพนักงาน ไม่ได้ถามบอท", "",
         "## ผลรวม", "",
         "| | " + " | ".join(names) + " |", "|---|" + "---:|" * len(runs)]

    def row(label, f):
        L.append(f"| {label} | " + " | ".join(f(r) for r in runs) + " |")

    s = lambda r: r["summary"]
    row("จำนวนข้อ", lambda r: str(r["n"]))
    row("ตอบถูกรวม", lambda r: f"{pct(s(r)['overall']['accuracy'])} ({s(r)['overall']['correct']})")
    for g, th in (("single", "single-hop"), ("multi", "multi-hop"), ("persona", "รายบุคคล")):
        row(th, lambda r, g=g: pct(s(r)["by_group"].get(g, {}).get("accuracy")))
    row("เวลาทั้งรอบ (วินาที)", lambda r: f"{r['finished'] - r['started']:.1f}")
    row("วินาทีต่อข้อ (ทั้งรอบ ÷ จำนวนข้อ, ยิงพร้อมกัน 8)", lambda r: f"{(r['finished'] - r['started']) / r['n']:.2f}")
    row("ข้อที่ส่งให้ LLM", lambda r: str(s(r)["llm"]["asked"]))
    row("คำตอบที่ LLM เขียน", lambda r: str(s(r)["llm"]["used"]))
    row("ใช้คำตอบระบบกฎแทน (fallback)", lambda r: str(s(r)["llm"]["fallback"]))
    row("  ในนั้นเพราะ guard ตัวเลข", lambda r: str(s(r)["llm"]["guard"]))
    row("ไม่ผ่าน LLM ตามออกแบบ (ยื่นลา/สิทธิ์ส่วนตัว ฯลฯ)", lambda r: str(s(r)["llm"]["skipped"]))
    row("เวลา LLM เฉลี่ยต่อคำตอบ (วินาที)", lambda r: str(s(r)["llm"]["avg_llm_seconds"] or "–"))

    L += ["", "## รายประเภทคำถาม (ชุดสังเคราะห์)", "", "| ประเภท | n | " + " | ".join(names) + " |",
          "|---|---:|" + "---:|" * len(runs)]
    qtypes = sorted({x["qtype"] for r in runs for x in r["results"] if x["group"] != "persona" and x.get("qtype")})
    for q in qtypes:
        cells, n = [], 0
        for r in runs:
            xs = [x for x in r["results"] if x["group"] != "persona" and x.get("qtype") == q]
            n = len(xs)
            cells.append(pct(sum(x["correct"] for x in xs) / n) if n else "–")
        L.append(f"| {q} | {n} | " + " | ".join(cells) + " |")

    L += ["", "## รายเทมเพลตคำถามรายบุคคล", "", "| เทมเพลต | n | " + " | ".join(names) + " |",
          "|---|---:|" + "---:|" * len(runs)]
    for t in s(runs[0])["by_template"]:
        cells = [pct(s(r)["by_template"].get(t, {}).get("accuracy")) for r in runs]
        L.append(f"| {t} | {s(runs[0])['by_template'][t]['n']} | " + " | ".join(cells) + " |")

    # questions the rules got right but an LLM writer got wrong: what the LLM dropped
    base = {x["qid"]: x for x in runs[0]["results"]} if names[0] == "rules" else {}
    for r, name in zip(runs[1:], names[1:]):
        if not base:
            break
        worse = [x for x in r["results"] if base.get(x["qid"], {}).get("correct") and not x["correct"]]
        better = [x for x in r["results"] if base.get(x["qid"]) and not base[x["qid"]]["correct"] and x["correct"]]
        L += ["", f"## {name}: ข้อที่ระบบกฎตอบถูกแต่โหมด LLM ตอบผิด ({len(worse)} ข้อ; กลับกัน {len(better)} ข้อ)", ""]
        for x in worse[:8]:
            L += [f"- `{x['qid']}` {x['question']}", f"  - เฉลย: {x['expected']}",
                  f"  - LLM: {x['answer'][:220].replace(chr(10), ' ')}"]
    OUT.write_text("\n".join(L) + "\n", "utf-8")
    print(OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
