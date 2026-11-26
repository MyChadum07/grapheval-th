"""Unit + smoke tests.  Run:  python -m pytest -q"""
import json
import random
import re
from pathlib import Path

import pytest

from grapheval.annotate import (bootstrap_ci, cohen_kappa, export_sheet, gwet_ac1, kappa_from_sheet,
                                kappa_matches_testset, pabak, sheet_has_ratings, stratified_sample)
from grapheval.config import load_config
from grapheval.corpus import load_corpus, parse_document
from grapheval.evaluate import coverage, lexical_overlap, load_jsonl, score_answer
from grapheval.extract import extract_llm, extract_offline, find_polarity, find_quantities
from grapheval.generate import Generator, cloze, clause_slots, rephrase, select, yesno
from grapheval.kg import build_graph, graph_stats
from grapheval.llm import LLMClient, LLMUnavailable, MockLLM, parse_json, pmap
from grapheval.pdpa import scan_text
from grapheval.rag import RagChatbot
from grapheval.thai import compact, contains_fact, normalize

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def corpus():
    return load_corpus(ROOT / "data" / "raw_docs")


@pytest.fixture(scope="module")
def facts(corpus):
    return extract_offline(corpus)


# ---------------------------------------------------------------- text & parsing
def test_normalize_thai_digits_and_dash():
    assert normalize("อายุงาน ๑—๓ ปี") == "อายุงาน 1–3 ปี"
    assert compact("20,000 บาท") == "20000บาท"
    assert contains_fact("เบิกได้ 20000 บาทต่อปี", ["20,000 บาท"])


def test_contains_fact_matches_whole_numbers_only():
    assert contains_fact("ลาได้ปีละ 15 วันทำการ", ["15 วันทำการ"])
    assert not contains_fact("ลาได้ปีละ 15 วันทำการ", ["5 วันทำการ"])
    assert not contains_fact("หักร้อยละ 50 ของค่าจ้าง", ["ร้อยละ 5"])
    assert not contains_fact("ได้ 1.5 เท่า", ["5 เท่า"])
    assert contains_fact("ได้ 1.5 เท่าของอัตราค่าจ้าง", ["1.5 เท่า"])
    assert contains_fact("ทุนไม่เกิน 1,000,000 บาท", ["1000000 บาท"])
    assert contains_fact("(ข้อ 3.1) 15 วัน", ["15 วัน"])
    assert contains_fact("ระบบ HR Self-Service", ["ระบบ HR Self-Service"])


def test_parse_document_structure():
    doc = parse_document("# ระเบียบทดสอบ\n- รหัสเอกสาร: HR-XX-01\n- หมวด: การลา\n## 2. หัวข้อ\n2.1 ข้อความ\nต่อบรรทัด\n")
    assert doc.doc_id == "HR-XX-01" and doc.category == "leave"
    assert doc.sections[0].clauses[0].text == "ข้อความ ต่อบรรทัด"


def test_corpus_loaded(corpus):
    assert len(corpus.docs) >= 15
    assert {d.category for d in corpus.docs.values()} == {"leave", "welfare", "salary"}


# ---------------------------------------------------------------- extraction
def test_quantity_roles():
    q = find_quantities("พนักงานที่มีอายุงานตั้งแต่ 3 ปีแต่ไม่ถึง 5 ปี มีสิทธิ์ลาพักผ่อนประจำปีได้ปีละ 10 วันทำการ")
    assert [(x["surface"], x["role"]) for x in q] == [("3 ปี", "CONDITION"), ("5 ปี", "CONDITION"), ("10 วันทำการ", "VALUE")]
    assert q[-1]["period"] == "ต่อปี"
    d = find_quantities("พนักงานต้องยื่นคำขอล่วงหน้าอย่างน้อย 3 วันทำการ")
    assert d[0]["role"] == "DEADLINE"


def test_polarity_skips_relative_clause():
    p = find_polarity("การทำงานล่วงเวลาที่ไม่ได้รับอนุมัติล่วงหน้าไม่มีสิทธิ์ได้รับค่าล่วงเวลา")
    assert p["marker"] == "ไม่มีสิทธิ์" and p["negative"]


def test_title_mentions_masked(facts):
    cf = next(f for f in facts if f.clause_id == "HR-PY-02#2.2")
    names = {m["canonical"] for m in cf.mentions}
    assert "ค่าเดินทาง" not in names  # only appears inside a cited regulation title


def test_kg_has_cross_document_links(corpus, facts):
    G = build_graph(corpus, facts)
    st = graph_stats(G)
    assert st["cross_document_references"] >= 10
    assert st["cross_document_entities"] >= 20


# ---------------------------------------------------------------- generation
def test_cloze_is_natural_thai(corpus, facts):
    cf = next(f for f in facts if f.clause_id == "HR-LV-02#2.2")
    s = next(s for s in clause_slots(cf, corpus) if s["kind"] == "value")
    assert cloze(cf, s, "x") == "พนักงานมีสิทธิ์ลาป่วยโดยได้รับค่าจ้างไม่เกินปีละกี่วันทำการ"


def test_yesno_flips_negation(facts):
    cf = next(f for f in facts if f.clause_id == "HR-LV-01#2.2")
    q, marker = yesno(cf, "x")
    assert q == "พนักงานทดลองงานมีสิทธิ์ลาพักผ่อนประจำปีหรือไม่" and marker == "ไม่มีสิทธิ์"


def test_all_candidates_answerable_and_multi_hop_span_two_clauses(corpus, facts):
    gen = Generator(corpus, facts, build_graph(corpus, facts))
    cands = gen.all_candidates()
    assert len(cands) > 300
    for c in cands:
        if c.hop == "multi":
            assert len(c.evidence) >= 2
        else:
            assert len(c.evidence) == 1
        assert c.evidence and all(e in corpus.clauses for e in c.evidence)


def test_selection_balanced_and_covering(corpus, facts):
    cfg = load_config(ROOT / "config.toml")
    gen = Generator(corpus, facts, build_graph(corpus, facts))
    sel = select(gen.all_candidates(), corpus, cfg, ["วัตถุประสงค์"])
    assert len(sel) == 300
    cats = [c.category for c in sel]
    assert max(cats.count(k) for k in set(cats)) - min(cats.count(k) for k in set(cats)) <= 20
    assert len({c.qid for c in sel}) == 300


# ---------------------------------------------------------------- chatbot & evaluation
def test_chatbot_retrieves_right_section(corpus):
    bot = RagChatbot(corpus)
    out = bot.answer("ลาป่วยตั้งแต่กี่วันต้องแนบใบรับรองแพทย์")
    assert "HR-LV-02#3" in out["retrieved"]


def test_score_answer_key_facts(corpus):
    item = {"key_facts": [{"any": ["30 วันทำการ"]}], "sections": ["HR-LV-02#2"], "evidence": ["HR-LV-02#2.2"]}
    out = {"answer": "ลาป่วยได้ไม่เกินปีละ 30 วันทำการ", "retrieved": ["HR-LV-02#2"], "selected_clauses": ["HR-LV-02#2.2"]}
    sc = score_answer(item, out, corpus)
    assert sc["correct"] and sc["retrieval_all"] and sc["clause_recall"] == 1.0


def test_manual_testset_is_grounded(corpus):
    rows = load_jsonl(ROOT / "data" / "manual_testset.jsonl")
    assert len(rows) == 60
    for r in rows:
        ev = " ".join(corpus.clauses[c].text for c in r["evidence"])
        for f in r["key_facts"]:
            if "any" in f:
                assert contains_fact(ev, f["any"]), (r["qid"], f)
            else:
                assert f["clause"] in r["evidence"]


def test_coverage():
    items = [{"sections": ["A#1"], "evidence": ["A#1.1"]}, {"sections": ["A#2"], "evidence": ["A#2.1"]}]
    cv = coverage(items, ["A#1", "A#2", "A#3", "A#4"], ["A#1.1", "A#2.1", "A#3.1", "A#4.1"])
    assert cv["section_coverage"] == 0.5 and cv["uncovered_sections"] == ["A#3", "A#4"]


def test_lexical_overlap(corpus):
    text = corpus.clauses["HR-LV-02#2.2"].text
    lo = lexical_overlap([{"question": text, "evidence": ["HR-LV-02#2.2"], "hop": "single"},
                          {"question": "ป่วยหยุดงานได้กี่วัน", "evidence": ["HR-LV-02#2.2"], "hop": "single"}], corpus)
    assert lo["single"]["n"] == 2 and 0 < lo["single"]["mean"] < 1


def test_pipeline_end_to_end_is_deterministic(tmp_path):
    from grapheval.pipeline import run_all

    hashes = []
    for run in ("a", "b"):
        cfg = load_config(ROOT / "config.toml")
        cfg["paths"]["output_dir"] = str(tmp_path / run)
        cfg["generation"]["target_total"] = 60
        m = run_all(cfg)
        ts = tmp_path / run / "testset" / "synthetic_testset.jsonl"
        assert b"\r\n" not in ts.read_bytes()  # LF everywhere -> the manifest hash does not depend on the OS
        hashes.append(json.loads((tmp_path / run / "testset" / "testset_manifest.json").read_text("utf-8"))["sha256"])
    assert hashes[0] == hashes[1]
    assert m["coverage"]["synthetic"]["n_questions"] == 60
    assert m["coverage"]["synthetic_selected_at_manual_size"]["section_coverage"] >= 0.8
    assert m["synthetic"]["lexical_overlap"]["all"]["n"] == 60
    html = (tmp_path / "b" / "report" / "index.html").read_text("utf-8")
    assert "__DATA__" not in html and "GE-0001" in html
    # self-contained: d3 and the fonts are inlined, nothing is loaded from the internet
    assert "__D3__" not in html and "__FONTS__" not in html and "@font-face" in html
    assert not re.search(r'(src|href)="https?://', html)


# ---------------------------------------------------------------- kappa
def test_cohen_kappa_matches_sklearn():
    sk = pytest.importorskip("sklearn.metrics")
    rng = random.Random(0)
    a = [rng.randint(0, 1) for _ in range(60)]
    b = [x if rng.random() < 0.8 else 1 - x for x in a]
    assert abs(cohen_kappa(a, b) - sk.cohen_kappa_score(a, b)) < 1e-9


def test_kappa_paradox_statistics():
    # experts agree on 58 of 60 questions and almost all pass: kappa collapses, PABAK / AC1 do not
    a = [1] * 59 + [0]
    b = [1] * 58 + [0, 1]
    assert cohen_kappa(a, b) < 0.1
    assert abs(pabak(a, b) - (2 * 58 / 60 - 1)) < 1e-9
    assert gwet_ac1(a, b) > 0.9
    lo, hi = bootstrap_ci(a, b)
    assert lo <= cohen_kappa(a, b) <= hi
    assert gwet_ac1([1, 0, 1, 0], [1, 0, 1, 0]) == 1.0


def _items(n=10):
    return [{"qid": f"GE-{i:04d}", "category": "leave", "hop": "single", "qtype": "value", "question": f"q{i}",
             "answer": f"a{i}", "evidence": ["HR-LV-01#2.1"]} for i in range(n)]


def test_kappa_sheet_roundtrip(tmp_path, corpus):
    from openpyxl import load_workbook

    items = _items()
    p = export_sheet(stratified_sample(items, 1.0, 1), corpus, tmp_path / "s.xlsx")
    assert not sheet_has_ratings(p)
    wb = load_workbook(p)
    ws = wb["ให้คะแนน"]
    head = [c.value for c in ws[1]]
    for r in range(2, 12):
        for crit in ("ถูกต้อง", "ตอบได้จากเอกสาร", "เป็นธรรมชาติ", "ใช้งานได้"):
            ws.cell(row=r, column=head.index(f"A_{crit}") + 1, value=1)
            ws.cell(row=r, column=head.index(f"B_{crit}") + 1, value=1 if r != 2 else 0)
    wr = wb["ผู้ประเมิน"]
    wr.cell(row=2, column=4, value=20)   # rater A: 20 minutes for 10 questions
    wr.cell(row=3, column=4, value=30)   # rater B: 30 minutes
    wb.save(p)
    assert sheet_has_ratings(p)
    rep = kappa_from_sheet(p)
    use = rep["criteria"]["ใช้งานได้"]
    assert use["n_rated"] == 10 and rep["approval_rate_both"] == 0.9
    assert use["pabak"] == 0.8 and use["gwet_ac1"] is not None and use["kappa_ci95"]
    assert rep["review_time"]["minutes_per_question"] == 2.5
    assert kappa_matches_testset(rep, items) is True
    changed = [dict(it, question="ถามใหม่") if it["qid"] == "GE-0003" else it for it in items]
    assert kappa_matches_testset(rep, changed) is False


def test_llm_review_compared_outside_rater_columns(tmp_path, corpus):
    from openpyxl import load_workbook

    p = export_sheet(_items(4), corpus, tmp_path / "s.xlsx")
    wb = load_workbook(p)
    ws = wb["ให้คะแนน"]
    head = [c.value for c in ws[1]]
    assert not any(str(h).startswith("LLM_") for h in head)  # experts never see the LLM verdicts
    for r in range(2, 6):
        ws.cell(row=r, column=head.index("A_ใช้งานได้") + 1, value=r % 2)
        ws.cell(row=r, column=head.index("B_ใช้งานได้") + 1, value=r % 2)
    wb.save(p)
    llm = tmp_path / "llm_review.jsonl"
    llm.write_text("".join(json.dumps({"qid": f"GE-{i:04d}", "ใช้งานได้": (i + 2) % 2}) + "\n" for i in range(4)),
                   encoding="utf-8")
    rep = kappa_from_sheet(p, llm)
    e = rep["llm_review"]["criteria"]["ใช้งานได้"]
    assert e["n"] == 4 and e["kappa_vs_consensus"] == 1.0


def test_rated_sheet_is_not_overwritten(tmp_path, corpus):
    from openpyxl import load_workbook

    from grapheval.pipeline import stage_annotation

    cfg = load_config(ROOT / "config.toml")
    cfg["paths"]["output_dir"] = str(tmp_path)
    first = stage_annotation(cfg, corpus, _items())
    wb = load_workbook(first)
    ws = wb["ให้คะแนน"]
    ws.cell(row=2, column=[c.value for c in ws[1]].index("A_ถูกต้อง") + 1, value=1)
    wb.save(first)
    second = stage_annotation(cfg, corpus, _items())
    assert second.name == "expert_review_sheet.new.xlsx" and sheet_has_ratings(first)


def test_time_uses_measured_review_minutes():
    from grapheval.pipeline import time_metrics

    cfg = load_config(ROOT / "config.toml")
    t = time_metrics(cfg, 3.6, 60, {}, {"review_time": {"minutes_per_question": 1.5}, "stale": False})
    assert t["assumptions"]["review_minutes_source"] == "measured" and t["expert_review_hours"] == 1.5
    t = time_metrics(cfg, 3.6, 60, {}, {"review_time": {"minutes_per_question": 1.5}, "stale": True})
    assert t["assumptions"]["review_minutes_source"] == "assumed" and t["expert_review_hours"] == 2.0


# ---------------------------------------------------------------- PDPA
def test_pdpa_scanner():
    hits = scan_text("ติดต่อ นายสมชาย ใจดี เลขบัตร 1-1017-00203-45-1 อีเมล hr@example.co.th")
    kinds = {(h.kind, h.severity) for h in hits}
    assert ("person_name", "high") in kinds and ("email", "low") in kinds
    assert not scan_text("นายจ้างต้องจ่ายค่าจ้าง")


# ---------------------------------------------------------------- LLM path (mocked, no network)
def test_llm_path_with_mock(corpus):
    def responder(prompt: str) -> str:
        if "สกัด Knowledge Graph" in prompt:
            return json.dumps({"clauses": [{"num": "2.2", "entities": [{"text": "ลาป่วย", "type": "BENEFIT"}]}]})
        if "จงเขียนคำถามใหม่" in prompt:
            return '```json\n{"question": "อยากรู้ว่าเรื่องนี้ทำยังไงครับ", "answer": "ดูตามระเบียบ"}\n```'
        if "ประเมินคำตอบ" in prompt:
            return '{"verdict": "correct", "reason": "ok"}'
        return "ไม่พบข้อมูลในระเบียบ"

    llm = MockLLM(responder)
    facts = extract_llm(corpus, llm)
    assert any(f.extractor == "llm" for f in facts)
    cfg = load_config(ROOT / "config.toml")
    cfg["generation"]["target_total"] = 30
    gen = Generator(corpus, facts, build_graph(corpus, facts))
    sel = select(gen.all_candidates(), corpus, cfg, ["วัตถุประสงค์"])
    rephrase(sel, corpus, cfg, llm)
    assert all(c.generator == "llm" for c in sel)
    assert all(c.template_question for c in sel)
    bot = RagChatbot(corpus, llm=llm)
    assert bot.answer("ลาป่วยได้กี่วัน")["mode"] == "llm:mock"


def test_parse_json_tolerates_fences():
    assert parse_json('ข้อความ {"a": 1} ท้าย') == {"a": 1}


# ---------------------------------------------------------------- Claude Code backend (fake `claude` binary)
FAKE_CLAUDE = r"""
import json, sys
args = sys.argv[1:]
prompt = sys.stdin.buffer.read().decode("utf-8")  # the real CLI reads UTF-8 whatever the console code page
assert "-p" in args and "--output-format" in args and "--tools" in args, args
if "LOGGED_OUT" in prompt:
    print(json.dumps({"type": "result", "is_error": True, "result": "Not logged in · Please run /login"}))
    sys.exit(1)
model = args[args.index("--model") + 1] if "--model" in args else ""
print(json.dumps({"type": "result", "is_error": False, "total_cost_usd": 0.001,
                  "result": json.dumps({"echo_len": len(prompt), "model": model}, ensure_ascii=False)}))
"""


@pytest.fixture
def fake_claude(tmp_path, monkeypatch):
    import sys as _sys

    f = tmp_path / "fake_claude.py"
    f.write_text(FAKE_CLAUDE, encoding="utf-8")
    monkeypatch.setattr(LLMClient, "_claude_base_cmd", staticmethod(lambda: [_sys.executable, str(f)]))
    return f


def test_claude_code_backend(fake_claude, tmp_path):
    llm = LLMClient({"backend": "claude_code", "model": "haiku", "stages": "rephrase,judge"}, tmp_path / "cache")
    out = llm.complete_json("สวัสดี ลาป่วย")
    assert out["model"] == "haiku" and out["echo_len"] == len("สวัสดี ลาป่วย")
    assert llm.uses("rephrase") and not llm.uses("extract")
    assert llm.label_for("extract").startswith("offline")
    llm.complete_json("สวัสดี ลาป่วย")  # second call comes from the disk cache
    st = llm.stats()
    assert st["api_calls"] == 1 and st["cache_hits"] == 1 and st["estimated_cost_usd"] > 0


def test_claude_code_not_logged_in(fake_claude):
    llm = LLMClient({"backend": "claude_code", "cache": False})
    with pytest.raises(LLMUnavailable):
        llm.complete("LOGGED_OUT")


def test_unknown_stage_rejected():
    with pytest.raises(LLMUnavailable):
        LLMClient({"backend": "offline", "stages": ["extract", "typo"]})


def test_pmap_keeps_order():
    assert pmap(lambda x: x * x, list(range(20)), workers=4) == [x * x for x in range(20)]
