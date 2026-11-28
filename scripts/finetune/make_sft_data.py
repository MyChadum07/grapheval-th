"""Build fine-tuning data for hrbot's LLM writer (rejection sampling from a teacher model, judged by GraphEval-TH).

  python scripts/finetune/make_sft_data.py prompts                 # 1. capture the writer prompt of every test item
  python scripts/finetune/make_sft_data.py sample --teacher scb10x/typhoon2.1-gemma3-12b --k 3
                                                                    # 2. teacher answers for the TRAIN split, keep passes
  python scripts/finetune/make_sft_data.py export                  # 3. outputs/company/sft/train.jsonl (chat format)

Split (no leakage into the held-out evaluation):
  * personal questions: by employee — EVAL_EMPLOYEES never appear in training
  * policy questions: by a stable hash of the question id (about half held out)
The teacher only sees the normal writer prompt; GraphEval's expected answer is used only to accept or reject a sample.
Everything runs on a local Ollama model (free). Output goes to outputs/company/sft/ (gitignored scratch, not a result).
"""
from __future__ import annotations

import argparse
import hashlib
import re
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from grapheval.config import load_config  # noqa: E402
from grapheval.evaluate import score_answer  # noqa: E402
from grapheval.persona import PersonaGenerator, to_rows  # noqa: E402
from grapheval.service import GraphEvalService  # noqa: E402
from hrbot.bot import HRBot  # noqa: E402
from hrbot.llm_writer import SYSTEM, AnswerWriter  # noqa: E402

OUT = ROOT / "outputs" / "company" / "sft"
# every 2nd employee by id is held out (13 of 26: office, six-day and shift staff on both sides)
EVAL_EMPLOYEES = {f"E{i:02d}" for i in range(2, 27, 2)}
AUG_SEEDS = (1, 2, 3, 4)


def split_of(it: dict) -> str:
    emp = (it.get("context") or {}).get("emp_id")
    if it["qid"].startswith("M~"):
        return "train"
    if it["hop"] == "persona":
        return "eval" if emp in EVAL_EMPLOYEES else "train"
    return "eval" if int(hashlib.sha256(it["qid"].encode()).hexdigest(), 16) % 2 else "train"


class Recorder:
    """Stands in for AnswerWriter: records what the bot would send to the LLM, keeps the rule answer."""
    available = True

    def __init__(self):
        self.last = None

    def write(self, question, who, facts, clauses, kind):
        self.last = {"question": question, "who": who, "facts": facts, "clauses": clauses, "kind": kind}
        return {"text": None, "meta": {"used": False}}


def services():
    cfg = load_config(str(ROOT / "config.company.toml"))
    return cfg, GraphEvalService(cfg, build_if_missing=False)


def cmd_prompts(_a) -> None:
    cfg, ge = services()
    rec = Recorder()
    bot = HRBot(writer=rec, answer_mode="llm")
    items = ge.policy + ge.persona_items()
    items += [dict(it, qid=f"M~{it['qid']}") for it in ge.manual]   # hand-written questions: not in /api/run
    seen = {it["question"] for it in items}
    for seed in AUG_SEEDS:   # other phrasings of the personal questions, train employees only
        gen = PersonaGenerator(ge.kb, ge.company(), seed=seed)
        for it in to_rows(gen.all(), ge.corpus):
            if split_of(it) == "train" and it["question"] not in seen:
                seen.add(it["question"])
                items.append(dict(it, qid=f"{it['qid']}~s{seed}"))
    rows = []
    for it in items:
        rec.last = None
        ctx = it.get("context") or {}
        out = bot.answer(it["question"], emp_id=ctx.get("emp_id") or "E09", mode="llm")
        rule_ok = score_answer(it, out, ge.corpus)["correct"]
        rows.append({"qid": it["qid"], "split": split_of(it), "group": it["hop"], "template": it.get("template"),
                     "qtype": it.get("qtype"), "emp_id": ctx.get("emp_id"), "item": it,
                     "writer": rec.last, "rule_answer": out["answer"], "rule_correct": rule_ok,
                     "retrieved": out["retrieved"], "selected_clauses": out["selected_clauses"]})
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "prompts.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")
    n = {s: sum(r["split"] == s for r in rows) for s in ("train", "eval")}
    llm = {s: sum(r["split"] == s and r["writer"] is not None for r in rows) for s in ("train", "eval")}
    print(f"{len(rows)} items: train {n['train']} ({llm['train']} go to the LLM), eval {n['eval']} ({llm['eval']})")


def load(name: str) -> list[dict]:
    p = OUT / name
    return [json.loads(l) for l in p.read_text("utf-8").splitlines() if l.strip()] if p.exists() else []


def cmd_sample(a) -> None:
    _cfg, ge = services()
    rows = [r for r in load("prompts.jsonl") if r["split"] == "train" and r["writer"]]
    settings = {"llm": {"enabled": True, "provider": "ollama", "model": a.teacher, "temperature": a.temperature,
                        "max_tokens": 800, "timeout": 300, "cache": False, "guard_numbers": True,
                        "num_ctx": 8192, "keep_alive": "60m", "think": "auto"}}
    writer = AnswerWriter(settings)
    if not writer.available:
        raise SystemExit(f"teacher not available: {writer.error}")
    done = {(s["qid"], s["k"]) for s in load("samples.jsonl")}
    jobs = [(r, k) for r in rows for k in range(a.k) if (r["qid"], k) not in done]
    print(f"{len(jobs)} teacher calls ({len(rows)} prompts x {a.k}) with {a.teacher}", flush=True)
    t0 = time.time()

    def one(job):
        r, k = job
        w = r["writer"]
        res = writer.write(w["question"], w["who"], w["facts"], [tuple(c) for c in w["clauses"]], w["kind"])
        text = res["text"]
        ok = bool(text) and score_answer(r["item"], {"answer": text, "retrieved": r["retrieved"],
                                                     "selected_clauses": r["selected_clauses"]}, ge.corpus)["correct"]
        return {"qid": r["qid"], "k": k, "text": text, "correct": ok, "reason": res["meta"].get("reason"),
                "seconds": res["meta"].get("seconds")}

    with (OUT / "samples.jsonl").open("a", encoding="utf-8") as f, ThreadPoolExecutor(a.workers) as ex:
        for i, s in enumerate(ex.map(one, jobs), 1):
            f.write(json.dumps(s, ensure_ascii=False) + "\n")
            f.flush()
            if i % 25 == 0 or i == len(jobs):
                print(f"{i}/{len(jobs)} {time.time() - t0:.0f}s", flush=True)


def prompt_of(w: dict) -> str:
    """Same text AnswerWriter.write sends (kept in sync with hrbot/llm_writer.py)."""
    from hrbot.llm_writer import TASK, ref
    ctx = "\n".join(f"[{ref(cid)}] {text}" for cid, text in w["clauses"]) or "(ไม่มี)"
    facts = "\n".join(w["facts"]) if w["facts"] else ("(ไม่มี)" if w["kind"] == "off_topic" else "(ไม่มี — ตอบจากระเบียบเท่านั้น)")
    return (f"คำถามของพนักงาน ({w['who']}): {w['question']}\n\n<ข้อมูลจากระบบHR>\n{facts}\n</ข้อมูลจากระบบHR>\n\n"
            f"<ระเบียบ>\n{ctx}\n</ระเบียบ>\n\n" + TASK.get(w["kind"], TASK["policy"]))


_ODD_CHAR = re.compile(r"[^฀-๿\x09\x0A\x20-\x7E•–—“”‘’…×]")   # Bengali look-alikes, stray accents ...
_ASKS_LEFT = re.compile(r"เหลือ|อีกกี่|อีกเท่า|คงเหลือ")


def _near_miss(a: str, b: str) -> bool:
    """One edit apart (a misspelt name such as สมศักธิ์ for สมศักดิ์)."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    s, l = sorted((a, b), key=len)
    return any(l[:i] + l[i + 1:] == s for i in range(len(l)))


def flaw(text: str, question: str, names: list[str]) -> str | None:
    """Why a judged-correct teacher answer is still a bad training target (GraphEval checks facts, not style)."""
    if _ODD_CHAR.search(text):
        return "odd character"
    if "ครับ" in text:
        return "male particle (the bot speaks with ค่ะ)"
    first = re.split(r"ค่ะ|นะคะ|\n", text, maxsplit=1)[0]
    if "เหลือ" in first and not _ASKS_LEFT.search(question):
        return "opens with a remaining balance that was not asked"
    for tok in re.findall(r"[฀-๿]+", text):
        for n in names:
            if len(n) >= 4 and _near_miss(tok[:len(n)], n) and not tok.startswith(n):
                return f"misspelt name {tok[:len(n)]} ({n})"
    return None


def cmd_export(_a) -> None:
    rows = {r["qid"]: r for r in load("prompts.jsonl")}
    emps = json.loads((ROOT / "data/company/employees.json").read_text("utf-8"))
    names = sorted({e[k] for e in emps for k in ("first_name", "last_name")}, key=len, reverse=True)
    best: dict[str, str] = {}
    flaws: dict[str, int] = {}
    for s in load("samples.jsonl"):
        if not s["correct"] or s["qid"] in best or s["qid"] not in rows:
            continue
        why = flaw(s["text"], rows[s["qid"]]["writer"]["question"], names)
        if why:
            kind = why.split(" (")[0] if not why.startswith("misspelt") else "misspelt name"
            flaws[kind] = flaws.get(kind, 0) + 1
            continue
        best[s["qid"]] = s["text"]
    print("rejected teacher samples:", flaws)
    out, src = [], {"teacher": 0, "rules": 0, "skipped": 0}
    for qid, r in rows.items():
        if r["split"] != "train" or not r["writer"]:
            continue
        text = best.get(qid)
        if text:
            src["teacher"] += 1
        elif r["rule_correct"]:
            text = r["rule_answer"]      # no teacher sample passed: the rule answer is correct, if stiff
            src["rules"] += 1
        else:
            src["skipped"] += 1
            continue
        out.append({"qid": qid, "messages": [{"role": "system", "content": SYSTEM},
                                             {"role": "user", "content": prompt_of(r["writer"])},
                                             {"role": "assistant", "content": text}]})
    (OUT / "train.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in out), "utf-8")
    (OUT / "eval_qids.json").write_text(json.dumps(sorted(q for q, r in rows.items() if r["split"] == "eval")), "utf-8")
    print(f"train.jsonl: {len(out)} examples {src}")


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("prompts")
    s = sub.add_parser("sample")
    s.add_argument("--teacher", default="scb10x/typhoon2.1-gemma3-12b")
    s.add_argument("--k", type=int, default=3)
    s.add_argument("--temperature", type=float, default=0.7)
    s.add_argument("--workers", type=int, default=4)
    sub.add_parser("export")
    a = ap.parse_args()
    {"prompts": cmd_prompts, "sample": cmd_sample, "export": cmd_export}[a.cmd](a)


if __name__ == "__main__":
    main()
