"""End-to-end pipeline: documents -> PDPA scan -> KG -> synthetic test set -> chatbot evaluation -> report."""
from __future__ import annotations

import csv
import json
import time
from pathlib import Path

from grapheval import __version__
from grapheval.annotate import export_sheet, stratified_sample
from grapheval.audit import file_sha256, log_event, read_log
from grapheval.config import out_dir
from grapheval.corpus import CATEGORY_TH, content_sections, load_corpus
from grapheval.evaluate import (coverage, coverage_by_category, coverage_curve, load_jsonl, overall, run_chatbot,
                                save_json, summarize, write_jsonl)
from grapheval.extract import extract_llm, extract_offline, load_facts, save_facts
from grapheval.generate import Generator, rephrase, select
from grapheval.kg import build_graph, export_graph, graph_stats
from grapheval.llm import LLMClient
from grapheval.pdpa import scan_corpus
from grapheval.rag import RagChatbot
from grapheval.thai import has_pythainlp


class Timer:
    def __init__(self):
        self.stages: dict[str, float] = {}

    def __call__(self, name):
        timer = self

        class _Ctx:
            def __enter__(self):
                self.t0 = time.perf_counter()
                print(f"▶ {name} ...", flush=True)

            def __exit__(self, *exc):
                timer.stages[name] = round(time.perf_counter() - self.t0, 3)
                print(f"  ✓ {name} ({timer.stages[name]:.2f}s)", flush=True)

        return _Ctx()


def _llm(cfg) -> LLMClient:
    return LLMClient(cfg["llm"], out_dir(cfg, "cache", "llm"))


def stage_scan(cfg, corpus) -> dict:
    rep = scan_corpus(corpus)
    save_json(rep, out_dir(cfg) / "pdpa_scan.json")
    blocked = [f for f in rep["findings"] if f["severity"] in cfg["pdpa"]["block_on"]]
    log_event(cfg["paths"]["output_dir"], "pdpa_scan", n_docs=rep["n_docs"], by_severity=rep["by_severity"],
              blocked=len(blocked))
    if blocked:
        raise SystemExit(f"PDPA: พบข้อมูลส่วนบุคคลระดับ {cfg['pdpa']['block_on']} {len(blocked)} จุด — "
                         f"ดู outputs/pdpa_scan.json แล้วลบ/ปกปิดก่อนรันใหม่")
    return rep


def stage_kg(cfg, corpus, llm):
    facts = extract_llm(corpus, llm) if llm.uses("extract") else extract_offline(corpus)
    kg_dir = out_dir(cfg, "kg")
    save_facts(facts, kg_dir / "clause_facts.jsonl")
    G = build_graph(corpus, facts)
    export_graph(G, kg_dir)
    stats = graph_stats(G)
    save_json(stats, kg_dir / "kg_stats.json")
    log_event(cfg["paths"]["output_dir"], "kg_built", extractor=llm.label_for("extract"),
              **{k: stats[k] for k in ("nodes", "edges")})
    return facts, G, stats


def stage_generate(cfg, corpus, facts, G, llm):
    gen = Generator(corpus, facts, G)
    cands = gen.all_candidates()
    excl = cfg["evaluation"]["coverage_exclude_headings"]
    selected = select(cands, corpus, cfg, excl)
    rephrase(selected, corpus, cfg, llm if llm.uses("rephrase") else None)
    ts_dir = out_dir(cfg, "testset")
    rows = [c.to_dict() for c in selected]
    write_jsonl(rows, ts_dir / "synthetic_testset.jsonl")
    write_jsonl([c.to_dict() for c in cands], ts_dir / "all_candidates.jsonl")
    _export_table(rows, ts_dir)
    manifest = {"version": __version__, "status": "draft", "n_questions": len(rows),
                "n_candidates": len(cands), "generator": llm.label_for("rephrase"), "seed": cfg["generation"]["seed"],
                "sha256": file_sha256(ts_dir / "synthetic_testset.jsonl"), "approvals": []}
    save_json(manifest, ts_dir / "testset_manifest.json")
    log_event(cfg["paths"]["output_dir"], "testset_generated", n=len(rows), candidates=len(cands),
              generator=llm.label_for("rephrase"), sha256=manifest["sha256"], status="draft")
    return selected, cands


def _export_table(rows: list[dict], ts_dir: Path) -> None:
    cols = ["qid", "category", "hop", "qtype", "question", "answer", "evidence", "generator", "status"]
    with open(ts_dir / "synthetic_testset.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in rows:
            w.writerow([("; ".join(r[c]) if isinstance(r[c], list) else r[c]) for c in cols])
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font

        wb = Workbook()
        ws = wb.active
        ws.title = "synthetic_testset"
        ws.append(cols)
        for c in ws[1]:
            c.font = Font(bold=True)
        for r in rows:
            ws.append([("; ".join(r[c]) if isinstance(r[c], list) else r[c]) for c in cols])
        for col, w in zip("ABCDEFGHI", (9, 9, 7, 12, 70, 70, 28, 10, 8)):
            ws.column_dimensions[col].width = w
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.alignment = Alignment(wrap_text=True, vertical="top")
        ws.freeze_panes = "A2"
        wb.save(ts_dir / "synthetic_testset.xlsx")
    except ImportError:  # pragma: no cover
        pass


def stage_evaluate(cfg, corpus, synthetic: list[dict], llm, timer: Timer) -> dict:
    ev_dir = out_dir(cfg, "eval")
    bot = RagChatbot(corpus, cfg["rag"]["top_k"], cfg["rag"]["answer_clauses"], llm if llm.uses("answer") else None)
    judge = llm if llm.uses("judge") else None
    manual = load_jsonl(cfg["paths"]["manual_testset"]) if Path(cfg["paths"]["manual_testset"]).exists() else []
    with timer("chatbot_eval"):
        res_syn = run_chatbot(synthetic, bot, corpus, judge, "synthetic")
        res_man = run_chatbot(manual, bot, corpus, judge, "manual") if manual else []
    write_jsonl(res_syn, ev_dir / "results_synthetic.jsonl")
    write_jsonl(res_man, ev_dir / "results_manual.jsonl")

    excl = cfg["evaluation"]["coverage_exclude_headings"]
    uni_s = content_sections(corpus, excl)
    uni_c = [c for s in uni_s for c in (x.id for x in corpus.sections[s].clauses)]
    e = cfg["evaluation"]
    sizes = [10, 20, 30, 40, 50, 60, 80, 100, 150, 200, 250, 300]
    cov = {
        "universe": {"sections": len(uni_s), "clauses": len(uni_c)},
        "draws": e["coverage_curve_draws"],
        "synthetic": coverage(synthetic, uni_s, uni_c),
        "manual": coverage(manual, uni_s, uni_c) if manual else None,
        "synthetic_at_manual_size": None,
        "curve_synthetic": coverage_curve(synthetic, uni_s, uni_c, sizes, e["coverage_curve_draws"], 7),
        "curve_manual": coverage_curve(manual, uni_s, uni_c, sizes, e["coverage_curve_draws"], 7) if manual else [],
        "by_category_synthetic": coverage_by_category(synthetic, corpus, uni_s),
        "by_category_manual": coverage_by_category(manual, corpus, uni_s) if manual else None,
    }
    if manual:
        same = [p for p in cov["curve_synthetic"] if p["n"] == len(manual)]
        if not same:
            same = coverage_curve(synthetic, uni_s, uni_c, [len(manual)], e["coverage_curve_draws"], 7)
        cov["synthetic_at_manual_size"] = same[0] if same else None

    def mix(items):
        from collections import Counter
        return {"by_hop": dict(Counter(i["hop"] for i in items)), "by_qtype": dict(Counter(i.get("qtype", "") for i in items)),
                "by_category": dict(Counter(i["category"] for i in items))}

    metrics = {
        "chatbot_mode": bot.mode,
        "judge": llm.label_for("judge") if judge else "key facts",
        "synthetic": {"overall": overall(res_syn), "by_hop": summarize(res_syn, "hop"),
                      "by_qtype": summarize(res_syn, "qtype"), "by_category": summarize(res_syn, "category"),
                      "composition": mix(synthetic)},
        "manual": {"overall": overall(res_man), "by_hop": summarize(res_man, "hop"),
                   "by_category": summarize(res_man, "category"), "composition": mix(manual)} if manual else None,
        "coverage": cov,
    }
    save_json(metrics, ev_dir / "metrics.json")
    log_event(cfg["paths"]["output_dir"], "chatbot_evaluated", chatbot=bot.mode, n_synthetic=len(res_syn),
              n_manual=len(res_man), accuracy_synthetic=metrics["synthetic"]["overall"].get("accuracy"))
    return metrics


def stage_annotation(cfg, corpus, synthetic) -> Path:
    sample = stratified_sample(synthetic, cfg["evaluation"]["annotation_sample_ratio"], cfg["generation"]["seed"])
    p = export_sheet(sample, corpus, out_dir(cfg, "annotation") / "expert_review_sheet.xlsx")
    log_event(cfg["paths"]["output_dir"], "annotation_sheet_exported", n=len(sample), file=str(p.name))
    return p


def time_metrics(cfg, timer: Timer, n_sample: int, llm) -> dict:
    e = cfg["evaluation"]
    gen_s = sum(timer.stages.get(k, 0) for k in ("load_corpus", "pdpa_scan", "build_kg", "generate_testset"))
    review_h = n_sample * e["review_minutes_per_question"] / 60
    total_h = gen_s / 3600 + review_h
    manual_h = e["manual_effort_hours"]
    return {"generation_seconds": round(gen_s, 2), "llm": llm.stats(), "expert_review_hours": round(review_h, 2),
            "review_sample_size": n_sample, "total_hours": round(total_h, 2), "manual_baseline_hours": manual_h,
            "reduction": round(1 - total_h / manual_h, 4) if manual_h else None,
            "assumptions": {"review_minutes_per_question": e["review_minutes_per_question"],
                            "manual_effort_hours": manual_h}}


def run_all(cfg) -> dict:
    timer = Timer()
    root = Path(cfg["paths"]["output_dir"])
    root.mkdir(parents=True, exist_ok=True)
    llm = _llm(cfg)
    log_event(root, "run_started", backend=llm.label, stages=list(llm.stages) if llm.enabled else [],
              version=__version__, tokenizer="pythainlp-newmm" if has_pythainlp() else "char-trigram")
    if llm.enabled:
        print(f"LLM: {llm.label} · stages: {', '.join(llm.stages)} · concurrency {llm.concurrency}", flush=True)
    with timer("load_corpus"):
        corpus = load_corpus(cfg["paths"]["docs_dir"])
    with timer("pdpa_scan"):
        pdpa = stage_scan(cfg, corpus)
    with timer("build_kg"):
        facts, G, kg_stats = stage_kg(cfg, corpus, llm)
    with timer("generate_testset"):
        selected, cands = stage_generate(cfg, corpus, facts, G, llm)
    synthetic = load_jsonl(out_dir(cfg, "testset") / "synthetic_testset.jsonl")
    metrics = stage_evaluate(cfg, corpus, synthetic, llm, timer)
    with timer("annotation_sheet"):
        sheet = stage_annotation(cfg, corpus, synthetic)
    n_sample = round(len(synthetic) * cfg["evaluation"]["annotation_sample_ratio"])
    metrics["time"] = time_metrics(cfg, timer, n_sample, llm)
    metrics["kg"] = kg_stats
    metrics["pdpa"] = pdpa["by_severity"]
    metrics["stages_seconds"] = timer.stages
    metrics["corpus"] = {"documents": len(corpus.docs), "sections": len(corpus.sections), "clauses": len(corpus.clauses),
                         "by_category": {CATEGORY_TH[c]: sum(1 for d in corpus.docs.values() if d.category == c)
                                         for c in CATEGORY_TH}}
    metrics["candidates"] = {"total": len(cands), "single": sum(c.hop == "single" for c in cands),
                             "multi": sum(c.hop == "multi" for c in cands)}
    metrics["kappa"] = None
    kp = out_dir(cfg, "annotation") / "kappa_result.json"
    if kp.exists():
        metrics["kappa"] = json.loads(kp.read_text("utf-8"))
    save_json(metrics, out_dir(cfg, "eval") / "metrics.json")
    from grapheval.report import build_report

    with timer("report"):
        rp = build_report(cfg, corpus, G, metrics)
    log_event(root, "run_finished", seconds=round(sum(timer.stages.values()), 2), report=str(rp.name))
    print_summary(metrics, sheet, rp)
    return metrics


def print_summary(m: dict, sheet: Path, report: Path) -> None:
    cov = m["coverage"]
    print("\n================ GraphEval-TH summary ================")
    print(f"KG: {m['kg']['nodes']} nodes / {m['kg']['edges']} edges / {m['kg']['semantic_triples']} semantic triples")
    print(f"Synthetic test set: {cov['synthetic']['n_questions']} questions "
          f"(single {m['synthetic']['composition']['by_hop'].get('single', 0)} / multi {m['synthetic']['composition']['by_hop'].get('multi', 0)})")
    print(f"[Obj.1] Section coverage  synthetic {cov['synthetic']['section_coverage']:.1%}"
          + (f" | manual {cov['manual']['section_coverage']:.1%}" if cov.get("manual") else "")
          + (f" | synthetic@{cov['manual']['n_questions']} {cov['synthetic_at_manual_size']['section_mean']:.1%}"
             if cov.get("synthetic_at_manual_size") else ""))
    print(f"[Obj.2] Expert sheet: {sheet}  (kappa: python -m grapheval kappa --file ...)")
    t = m["time"]
    print(f"[Obj.3] Time: {t['total_hours']} h (gen {t['generation_seconds']} s + review {t['expert_review_hours']} h) "
          f"vs manual {t['manual_baseline_hours']} h -> reduction {t['reduction']:.1%}")
    print(f"Chatbot ({m['chatbot_mode']}) accuracy by hop: "
          + ", ".join(f"{k} {v['accuracy']:.1%}" for k, v in m["synthetic"]["by_hop"].items()))
    if m["time"]["llm"]["backend"] != "offline":
        print(f"LLM usage: {m['time']['llm']}")
    print(f"Report: {report}")
