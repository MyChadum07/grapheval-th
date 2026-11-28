"""Accuracy of live runs on the held-out split only (questions and employees never used for fine-tuning).

  python scripts/finetune/heldout_report.py RUN_ID [RUN_ID ...]   # -> reports/finetune_heldout.md

Reads outputs/company/eval/live_runs/<id>.json and outputs/company/sft/eval_qids.json (from make_sft_data.py export).
Personal question ids (P0001...) come from the current HR data: the runs must use the same data/company state.
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "outputs" / "company" / "eval" / "live_runs"
OUT = ROOT / "reports" / "finetune_heldout.md"


def label(run: dict) -> str:
    models = run["summary"]["llm"]["models"]
    return max(models, key=models.get) if models else "rules"


def pct(ok: int, n: int) -> str:
    return f"{ok / n * 100:.1f}% ({ok}/{n})" if n else "–"


def main(ids: list[str]) -> int:
    held = set(json.loads((ROOT / "outputs/company/sft/eval_qids.json").read_text("utf-8")))
    runs = [json.loads((RUNS / f"{i}.json").read_text("utf-8")) for i in ids]
    names = [f"{label(r)} (`{r['id']}`)" for r in runs]
    cols = {}
    for r in runs:
        c = defaultdict(lambda: [0, 0])
        for x in r["results"]:
            for key in (("all", x["qid"] in held), (x["group"], x["qid"] in held)):
                if key[1]:
                    c[key[0]][0] += x["correct"]
                    c[key[0]][1] += 1
            if x["qid"] in held and x["group"] == "persona":
                c["t:" + x["template"]][0] += x["correct"]
                c["t:" + x["template"]][1] += 1
        cols[r["id"]] = c
    keys = ["all", "single", "multi", "persona"] + sorted({k for c in cols.values() for k in c if k.startswith("t:")})
    th = {"all": "ทั้งชุด held-out", "single": "single-hop", "multi": "multi-hop", "persona": "รายบุคคล"}
    lines = ["# Fine-tune: ผลบนชุด held-out (ไม่เคยใช้เทรน)", "",
             f"สร้างเมื่อ {datetime.now():%Y-%m-%d %H:%M} ด้วย `scripts/finetune/heldout_report.py` จาก live runs "
             + ", ".join(f"`{i}`" for i in ids), "",
             f"held-out = {len(held)} ข้อ: คำถามรายบุคคลของพนักงานเลขคู่ (E02, E04, …, E26) ทั้งหมด "
             "และคำถามระเบียบที่ถูกสุ่มแยกไว้ (hash ของรหัสข้อ) — ข้อมูลเทรนไม่มีพนักงานหรือคำถามเหล่านี้เลย", "",
             "| | " + " | ".join(names) + " |", "|---|" + "---:|" * len(runs)]
    for k in keys:
        lines.append(f"| {th.get(k, k[2:])} | " + " | ".join(pct(*cols[r['id']].get(k, [0, 0])) for r in runs) + " |")
    secs = [r["summary"]["llm"].get("avg_llm_seconds") for r in runs]
    lines.append("| เวลา LLM เฉลี่ยต่อคำตอบ (วินาที, ทั้งรอบ) | " + " | ".join("–" if s is None else f"{s:.2f}" for s in secs) + " |")
    OUT.write_text("\n".join(lines) + "\n", "utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
