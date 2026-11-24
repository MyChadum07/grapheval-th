"""Evaluation: coverage (RQ1), chatbot accuracy by hop level, retrieval recall, timing."""
from __future__ import annotations

import json
import random
import re
from collections import defaultdict
from pathlib import Path

from grapheval.thai import contains_fact, contains_fact_near, tokenize

NEG_RE = re.compile(r"ไม่มีสิทธิ์|ไม่ได้รับ|ไม่สามารถ|ไม่จ่าย|ไม่ถือเป็น|ไม่นับ|ไม่ถูกหัก|ไม่นำมารวม|ไม่ได้|ไม่ต้อง")

JUDGE_PROMPT = """ประเมินคำตอบของ HR chatbot เทียบกับคำตอบอ้างอิง
คำถาม: {question}
คำตอบอ้างอิง: {reference}
คำตอบของ chatbot: {answer}

เกณฑ์: correct = ตอบถูกครบทุกประเด็นสำคัญ, partial = ถูกบางส่วนหรือขาดบางประเด็น, incorrect = ผิดหรือไม่ตอบ
ตอบเป็น JSON เท่านั้น: {{"verdict": "correct|partial|incorrect", "reason": "..."}}"""


def load_jsonl(path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def write_jsonl(rows, path) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:  # LF on every OS -> same sha256 in the manifest
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def score_answer(item: dict, out: dict, corpus) -> dict:
    facts_ok = []
    for f in item["key_facts"]:
        if "near" in f:
            facts_ok.append(contains_fact_near(out["answer"], f["any"], f["near"], f.get("window", 32),
                                               f.get("dir", "after")))
        elif "none" in f:
            facts_ok.append(not contains_fact(out["answer"], f["none"]))
        elif "any" in f:
            facts_ok.append(contains_fact(out["answer"], f["any"]))
        elif "polarity" in f:
            if out.get("selected_clauses") and f.get("clause"):
                facts_ok.append(f["clause"] in out["selected_clauses"])
            else:
                head = out["answer"][:200]
                facts_ok.append(("neg" if NEG_RE.search(head) else "pos") == f["polarity"])
    ev_secs = set(item["sections"])
    got = set(out["retrieved"])
    sel = set(out.get("selected_clauses") or [])
    return {
        "fact_score": sum(facts_ok) / len(facts_ok) if facts_ok else 0.0,
        "correct": bool(facts_ok) and all(facts_ok),
        "facts_ok": facts_ok,
        "retrieval_recall": len(ev_secs & got) / len(ev_secs) if ev_secs else 0.0,
        "retrieval_all": ev_secs <= got,
        "clause_recall": (len(set(item["evidence"]) & sel) / len(item["evidence"])) if sel and item["evidence"] else None,
    }


def run_chatbot(items: list[dict], bot, corpus, judge=None, label: str = "") -> list[dict]:
    """Ask the chatbot every question (in parallel when it uses an LLM), score by key facts, optionally LLM-judge."""
    from grapheval.llm import pmap

    def ask(it):
        try:
            return bot.answer(it["question"], **(it.get("context") or {}))
        except Exception as e:
            return {"answer": "", "retrieved": [], "selected_clauses": [], "error": str(e)[:200]}

    bot_llm = getattr(bot, "llm", None)
    workers = bot_llm.concurrency if (bot_llm is not None and bot_llm.enabled) else getattr(bot, "concurrency", 1)
    outs = pmap(ask, items, workers, f"chatbot {label}".strip() if workers > 1 else "")
    results = []
    for it, out in zip(items, outs):
        sc = score_answer(it, out, corpus)
        row = {"qid": it["qid"], "hop": it["hop"], "qtype": it.get("qtype", ""), "category": it["category"],
               "question": it["question"], "reference": it["answer"], "answer": out["answer"],
               "retrieved": out["retrieved"], "selected_clauses": out.get("selected_clauses", []),
               "evidence": it["evidence"], "sections": it["sections"], **sc, "correct_keyfacts": sc["correct"]}
        for k in ("template", "context", "explain"):   # personal (persona) items
            if it.get(k):
                row[k] = it[k]
        if out.get("error"):
            row["chatbot_error"] = out["error"]
        results.append(row)
    if judge is not None and judge.enabled:
        def grade(row):
            try:
                return judge.complete_json(JUDGE_PROMPT.format(question=row["question"], reference=row["reference"],
                                                               answer=row["answer"]))
            except Exception as e:
                return {"_error": str(e)[:200]}

        verdicts = judge.map(grade, results, label=f"LLM judge {label}".strip())
        for row, v in zip(results, verdicts):
            if "_error" in v:
                row["judge_error"] = v["_error"]
                continue
            row["judge_verdict"], row["judge_reason"] = v.get("verdict", ""), v.get("reason", "")
            row["correct"] = row["judge_verdict"] == "correct"
    return results


def summarize(results: list[dict], by: str) -> dict:
    groups = defaultdict(list)
    for r in results:
        groups[r[by]].append(r)
    out = {}
    for k, rows in sorted(groups.items()):
        n = len(rows)
        cr = [r["clause_recall"] for r in rows if r.get("clause_recall") is not None]
        out[k] = {
            "n": n,
            "accuracy": round(sum(r["correct"] for r in rows) / n, 4),
            "fact_score": round(sum(r["fact_score"] for r in rows) / n, 4),
            "retrieval_all_hit": round(sum(r["retrieval_all"] for r in rows) / n, 4),
            "retrieval_recall": round(sum(r["retrieval_recall"] for r in rows) / n, 4),
            "clause_recall": round(sum(cr) / len(cr), 4) if cr else None,
        }
    return out


def overall(results: list[dict]) -> dict:
    return summarize([{**r, "_all": "all"} for r in results], "_all")["all"] if results else {}


# ------------------------------------------------------------------ coverage (RQ1)
def coverage(items: list[dict], universe_sections: list[str], universe_clauses: list[str]) -> dict:
    us, uc = set(universe_sections), set(universe_clauses)
    cs = set(s for it in items for s in it["sections"]) & us
    cc = set(c for it in items for c in it["evidence"]) & uc
    return {"n_questions": len(items), "sections_covered": len(cs), "sections_total": len(us),
            "section_coverage": round(len(cs) / len(us), 4) if us else 0.0,
            "clauses_covered": len(cc), "clauses_total": len(uc),
            "clause_coverage": round(len(cc) / len(uc), 4) if uc else 0.0,
            "uncovered_sections": sorted(us - cs)}


def coverage_curve(items: list[dict], universe_sections: list[str], universe_clauses: list[str],
                   sizes: list[int], draws: int, seed: int) -> list[dict]:
    rng = random.Random(seed)
    out = []
    for n in sizes:
        if n > len(items):
            continue
        vals_s, vals_c = [], []
        for _ in range(draws):
            sample = rng.sample(items, n)
            cv = coverage(sample, universe_sections, universe_clauses)
            vals_s.append(cv["section_coverage"])
            vals_c.append(cv["clause_coverage"])
        out.append({"n": n, "section_mean": round(sum(vals_s) / draws, 4), "section_min": min(vals_s),
                    "section_max": max(vals_s), "clause_mean": round(sum(vals_c) / draws, 4)})
    return out


def lexical_overlap(items: list[dict], corpus) -> dict:
    """Share of a question's content words that also occur in its evidence clauses (mean, by hop).
    Near 1 = the question copies the policy wording, which keyword retrieval finds easily; employees paraphrase."""
    groups = defaultdict(list)
    for it in items:
        qt = set(tokenize(it["question"]))
        if not qt:
            continue
        ev = {t for cid in it["evidence"] for t in tokenize(corpus.clauses[cid].text)}
        for k in (it["hop"], "all"):
            groups[k].append(len(qt & ev) / len(qt))
    return {k: {"n": len(v), "mean": round(sum(v) / len(v), 4)} for k, v in sorted(groups.items())}


def coverage_by_category(items: list[dict], corpus, universe_sections: list[str]) -> dict:
    out = {}
    for cat in ("leave", "welfare", "salary"):
        uni = [s for s in universe_sections if corpus.docs[s.split("#")[0]].category == cat]
        cs = set(s for it in items for s in it["sections"]) & set(uni)
        out[cat] = {"covered": len(cs), "total": len(uni), "coverage": round(len(cs) / len(uni), 4) if uni else 0}
    return out


def save_json(obj, path: Path) -> None:
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2), "utf-8")
