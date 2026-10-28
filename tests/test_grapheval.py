"""Unit + smoke tests.  Run:  python -m pytest -q"""
import json
import random
from pathlib import Path

import pytest

from grapheval.annotate import cohen_kappa, kappa_from_sheet, export_sheet, stratified_sample
from grapheval.config import load_config
from grapheval.corpus import load_corpus, parse_document
from grapheval.evaluate import coverage, load_jsonl, score_answer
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


# ---------------------------------------------------------------- kappa
def test_cohen_kappa_matches_sklearn():
    sk = pytest.importorskip("sklearn.metrics")
    rng = random.Random(0)
    a = [rng.randint(0, 1) for _ in range(60)]
    b = [x if rng.random() < 0.8 else 1 - x for x in a]
    assert abs(cohen_kappa(a, b) - sk.cohen_kappa_score(a, b)) < 1e-9


def test_kappa_sheet_roundtrip(tmp_path, corpus):
    from openpyxl import load_workbook

    items = [{"qid": f"GE-{i:04d}", "category": "leave", "hop": "single", "qtype": "value", "question": "q",
              "answer": "a", "evidence": ["HR-LV-01#2.1"]} for i in range(10)]
    p = export_sheet(stratified_sample(items, 1.0, 1), corpus, tmp_path / "s.xlsx")
    wb = load_workbook(p)
    ws = wb["ให้คะแนน"]
    head = [c.value for c in ws[1]]
    for r in range(2, 12):
        for crit in ("ถูกต้อง", "ตอบได้จากเอกสาร", "เป็นธรรมชาติ", "ใช้งานได้"):
            ws.cell(row=r, column=head.index(f"A_{crit}") + 1, value=1)
            ws.cell(row=r, column=head.index(f"B_{crit}") + 1, value=1 if r != 2 else 0)
    wb.save(p)
    rep = kappa_from_sheet(p)
    assert rep["criteria"]["ใช้งานได้"]["n_rated"] == 10
    assert rep["approval_rate_both"] == 0.9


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
prompt = sys.stdin.read()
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
