"""Command line interface:  python -m grapheval <command> [options]"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from grapheval.config import load_config, out_dir


def _cfg(args) -> dict:
    cfg = load_config(args.config)
    if getattr(args, "backend", None):
        cfg["llm"]["backend"] = args.backend
    if getattr(args, "model", None):
        cfg["llm"]["model"] = args.model
    if getattr(args, "base_url", None):
        cfg["llm"]["base_url"] = args.base_url
    if getattr(args, "stages", None):
        cfg["llm"]["stages"] = [s.strip() for s in args.stages.split(",") if s.strip()]
    if getattr(args, "concurrency", None):
        cfg["llm"]["concurrency"] = args.concurrency
    if getattr(args, "n", None):
        cfg["generation"]["target_total"] = args.n
    if getattr(args, "seed", None) is not None:
        cfg["generation"]["seed"] = args.seed
    return cfg


def cmd_run(args):
    from grapheval.llm import LLMUnavailable
    from grapheval.pipeline import run_all

    try:
        run_all(_cfg(args))
    except LLMUnavailable as e:
        sys.exit(f"LLM: {e}")


def cmd_check_llm(args):
    """One tiny call to confirm the chosen backend works before a long run."""
    import time

    from grapheval.llm import LLMClient, LLMUnavailable

    cfg = _cfg(args)
    try:
        llm = LLMClient({**cfg["llm"], "cache": False})
        if not llm.enabled:
            print("backend = offline (ไม่ใช้ LLM) — ระบุ --backend claude_code / anthropic / openai_compat เพื่อทดสอบ")
            return
        t0 = time.time()
        out = llm.complete_json('ตอบเป็น JSON เท่านั้น: {"ok": true, "sum": <ผลบวก 2+3>, "word": "<คำว่า ลาป่วย>"}')
    except LLMUnavailable as e:
        sys.exit(f"ใช้ไม่ได้: {e}")
    except Exception as e:
        sys.exit(f"เรียก LLM ไม่สำเร็จ: {e}")
    ok = out.get("sum") == 5 and "ลาป่วย" in str(out.get("word", ""))
    print(f"{'✓' if ok else '?'} {llm.label} ตอบกลับใน {time.time() - t0:.1f} วินาที: {out}")
    print(f"stages ที่จะใช้ LLM: {', '.join(llm.stages)} · concurrency {llm.concurrency}")


def cmd_scan(args):
    from grapheval.corpus import load_corpus
    from grapheval.pdpa import scan_corpus

    cfg = _cfg(args)
    rep = scan_corpus(load_corpus(cfg["paths"]["docs_dir"]))
    print(json.dumps(rep, ensure_ascii=False, indent=2))


def cmd_ask(args):
    from grapheval.corpus import load_corpus
    from grapheval.llm import LLMClient
    from grapheval.rag import RagChatbot

    cfg = _cfg(args)
    llm = LLMClient(cfg["llm"], out_dir(cfg, "cache", "llm"))
    bot = RagChatbot(load_corpus(cfg["paths"]["docs_dir"]), cfg["rag"]["top_k"], cfg["rag"]["answer_clauses"],
                     llm if llm.enabled else None)
    out = bot.answer(args.question)
    print(f"\nคำตอบ ({out['mode']}):\n{out['answer']}\n\nsection ที่ดึงมา: {', '.join(out['retrieved'])}")


def cmd_kappa(args):
    from grapheval.annotate import kappa_from_sheet
    from grapheval.audit import log_event

    cfg = _cfg(args)
    rep = kappa_from_sheet(Path(args.file))
    p = out_dir(cfg, "annotation") / "kappa_result.json"
    p.write_text(json.dumps(rep, ensure_ascii=False, indent=2), "utf-8")
    log_event(cfg["paths"]["output_dir"], "expert_review_scored", file=Path(args.file).name,
              kappa_usable=rep["criteria"]["ใช้งานได้"]["kappa"], approval_rate=rep["approval_rate_both"])
    print(f"{'เกณฑ์':<18}{'n':>4}{'kappa':>8}{'agree':>8}  ระดับ")
    for c, e in rep["criteria"].items():
        k = "-" if e["kappa"] is None else f"{e['kappa']:.3f}"
        a = "-" if e["percent_agreement"] is None else f"{e['percent_agreement']:.0%}"
        print(f"{c:<18}{e['n_rated']:>4}{k:>8}{a:>8}  {e['interpretation']}")
    print(f"\nอนุมัติโดยผู้เชี่ยวชาญทั้ง 2 คน: {rep['approval_rate_both']}  | ผ่านเป้า kappa >= 0.6: {rep['target_met']}")
    print(f"บันทึกผล: {p}  (รัน `python -m grapheval report` เพื่ออัปเดตรายงาน)")


def cmd_approve(args):
    from grapheval.audit import file_sha256, log_event

    cfg = _cfg(args)
    ts = out_dir(cfg, "testset")
    mp = ts / "testset_manifest.json"
    if not mp.exists():
        sys.exit("ยังไม่มีชุดทดสอบ — รัน `python -m grapheval run` ก่อน")
    m = json.loads(mp.read_text("utf-8"))
    sha = file_sha256(ts / "synthetic_testset.jsonl")
    if sha != m["sha256"]:
        print("คำเตือน: ไฟล์ชุดทดสอบถูกแก้ไขหลังสร้าง — บันทึก hash ใหม่")
    m["approvals"].append({"reviewer": args.reviewer, "decision": args.decision, "note": args.note or "", "sha256": sha})
    m["status"] = args.decision
    m["sha256"] = sha
    mp.write_text(json.dumps(m, ensure_ascii=False, indent=2), "utf-8")
    log_event(cfg["paths"]["output_dir"], f"testset_{args.decision}", actor=args.reviewer, note=args.note or "", sha256=sha)
    print(f"บันทึกแล้ว: {args.decision} โดย {args.reviewer}")


def cmd_report(args):
    from grapheval.corpus import load_corpus
    from grapheval.extract import load_facts
    from grapheval.kg import build_graph
    from grapheval.report import build_report

    cfg = _cfg(args)
    mpath = out_dir(cfg, "eval") / "metrics.json"
    if not mpath.exists():
        sys.exit("ยังไม่มีผลประเมิน — รัน `python -m grapheval run` ก่อน")
    metrics = json.loads(mpath.read_text("utf-8"))
    kp = out_dir(cfg, "annotation") / "kappa_result.json"
    if kp.exists():
        metrics["kappa"] = json.loads(kp.read_text("utf-8"))
        mpath.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), "utf-8")
    corpus = load_corpus(cfg["paths"]["docs_dir"])
    G = build_graph(corpus, load_facts(out_dir(cfg, "kg") / "clause_facts.jsonl"))
    print(f"รายงาน: {build_report(cfg, corpus, G, metrics)}")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="grapheval", description="GraphEval-TH: KG-based synthetic test sets for Thai HR RAG chatbots")
    p.add_argument("--config", default=None, help="path to config.toml")
    sub = p.add_subparsers(dest="cmd", required=True)

    def llm_opts(sp):
        sp.add_argument("--backend", choices=["offline", "claude_code", "anthropic", "openai_compat"])
        sp.add_argument("--model", help="เช่น sonnet / haiku / opus (claude_code) หรือชื่อโมเดลเต็ม")
        sp.add_argument("--base-url", dest="base_url")
        sp.add_argument("--stages", help="ขั้นที่ใช้ LLM คั่นด้วย , : extract,rephrase,answer,judge")
        sp.add_argument("--concurrency", type=int, help="จำนวนคำขอ LLM พร้อมกัน")

    sp = sub.add_parser("run", help="รันทั้ง pipeline: scan -> KG -> สร้างคำถาม -> ประเมิน -> รายงาน")
    llm_opts(sp)
    sp.add_argument("--n", type=int, help="จำนวนคำถามเป้าหมาย (ค่าเริ่มต้น 300)")
    sp.add_argument("--seed", type=int)
    sp.set_defaults(func=cmd_run)

    sp = sub.add_parser("check-llm", help="ทดสอบว่า LLM backend ที่เลือกใช้งานได้ (เรียก 1 ครั้ง)")
    llm_opts(sp)
    sp.set_defaults(func=cmd_check_llm)

    sp = sub.add_parser("scan", help="ตรวจข้อมูลส่วนบุคคล (PDPA) ในเอกสาร")
    sp.set_defaults(func=cmd_scan)

    sp = sub.add_parser("ask", help="ถาม RAG chatbot ต้นแบบ")
    sp.add_argument("question")
    llm_opts(sp)
    sp.set_defaults(func=cmd_ask)

    sp = sub.add_parser("kappa", help="คำนวณ Cohen's kappa จากชีตที่ผู้เชี่ยวชาญให้คะแนนแล้ว")
    sp.add_argument("--file", required=True)
    sp.set_defaults(func=cmd_kappa)

    sp = sub.add_parser("approve", help="บันทึกการอนุมัติ/ปฏิเสธชุดทดสอบ (audit log)")
    sp.add_argument("--reviewer", required=True)
    sp.add_argument("--decision", choices=["approved", "rejected"], required=True)
    sp.add_argument("--note")
    sp.set_defaults(func=cmd_approve)

    sp = sub.add_parser("report", help="สร้างรายงาน HTML ใหม่จากผลล่าสุด")
    sp.set_defaults(func=cmd_report)

    args = p.parse_args(argv)
    args.func(args)
    return 0
