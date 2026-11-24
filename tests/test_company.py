"""Tests for the simulated company, the HR chatbot (hrbot) and GraphEval-TH's connected mode.

Run:  python -m pytest -q
"""
import datetime as dt
import json
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

import grapheval.ontology as O
from grapheval.config import load_config
from grapheval.corpus import load_corpus
from grapheval.evaluate import load_jsonl, score_answer
from grapheval.extract import extract_offline
from grapheval.pdpa import scan_text
from grapheval.persona import PersonaGenerator, PolicyKB, Truth, live_item, load_company, match_template, to_rows
from grapheval.thai import contains_fact, contains_fact_near
from grapheval.thaidate import find_dates, fmt_range

ROOT = Path(__file__).resolve().parents[1]
COMPANY = ROOT / "data" / "company"
GAPS = {"opd_remaining", "pvd_rate", "attendance_bonus"}   # ที่บอท v1 ยังไม่รองรับรายบุคคล (ตั้งใจให้ GraphEval จับได้)


@pytest.fixture(scope="module")
def kg():
    O.use_extra(COMPANY / "ontology_extra.json")
    corpus = load_corpus(COMPANY / "policies")
    facts = extract_offline(corpus)
    yield corpus, facts, PolicyKB(facts, corpus)
    O.use_extra(None)   # do not leak the company vocabulary into the original experiment's tests


@pytest.fixture(scope="module")
def co():
    return load_company(COMPANY, include_runtime=False)


@pytest.fixture(scope="module")
def persona(kg, co):
    corpus, _, kb = kg
    return to_rows(PersonaGenerator(kb, co).all(), corpus)


@pytest.fixture()
def bot(tmp_path):
    from hrbot.bot import HRBot
    from hrbot.store import HRStore
    return HRBot(HRStore(runtime_dir=tmp_path))


# ---------------------------------------------------------------- shared helpers
def test_ontology_extra_is_per_corpus():
    base = len(O.GAZETTEER)
    O.use_extra(COMPANY / "ontology_extra.json")
    assert len(O.GAZETTEER) > base and "วันหยุดชดเชย" in O.BENEFITS
    O.use_extra(None)
    assert len(O.GAZETTEER) == base and "วันหยุดชดเชย" not in O.BENEFITS


def test_thai_dates():
    today = dt.date(2026, 11, 24)
    assert find_dates("ถ้าลา 4-8 ธ.ค. ใช้กี่วัน", today) == [(dt.date(2026, 12, 4), dt.date(2026, 12, 8))]
    assert find_dates("ขอลา 4 ถึง 8 ธันวาคม 69", today) == [(dt.date(2026, 12, 4), dt.date(2026, 12, 8))]
    assert find_dates("ลา 28 ธ.ค. - 2 ม.ค.", today) == [(dt.date(2026, 12, 28), dt.date(2027, 1, 2))]
    assert find_dates("ขอลาป่วยพรุ่งนี้", today) == [(dt.date(2026, 11, 25),) * 2]
    assert find_dates("ลาวันจันทร์หน้า", today) == [(dt.date(2026, 11, 30),) * 2]
    assert fmt_range(dt.date(2026, 12, 4), dt.date(2026, 12, 8)) == "4–8 ธ.ค. 2569"


def test_near_and_none_facts():
    ans = "คุณเหลือวันลาพักผ่อนประจำปี 4 วันทำการ\n• สิทธิ์ 8 วัน ใช้ไป 4 วัน"
    assert contains_fact_near(ans, ["4 วัน"], ["เหลือ"])
    assert not contains_fact_near(ans, ["8 วัน"], ["เหลือ"])            # 8 appears, but not as the remaining figure
    assert contains_fact_near("อีก 2 วันหมดอายุแล้ว", ["2 วัน"], ["หมดอายุ"], direction="before")
    item = {"key_facts": [{"none": ["ไม่ได้รับ"]}], "evidence": [], "sections": []}
    assert score_answer(item, {"answer": "ได้รับเบี้ยขยัน", "retrieved": []}, None)["correct"]


def test_pdpa_ignores_royal_titles():
    assert scan_text("วันเฉลิมพระชนมพรรษาสมเด็จพระนางเจ้าฯ พระบรมราชินี", "X") == []
    assert scan_text("ติดต่อ นางสาว สมใจ ใจดี", "X")


# ---------------------------------------------------------------- simulated company & policies
def test_company_data_is_reproducible(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("mk", ROOT / "scripts" / "make_company_data.py")
    mk = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mk)
    company, emps, recs = mk.build()
    assert len(emps) == 26
    assert json.loads((COMPANY / "employees.json").read_text("utf-8")) == emps
    assert json.loads((COMPANY / "leave_records.json").read_text("utf-8")) == recs
    assert json.loads((COMPANY / "company.json").read_text("utf-8")) == company


def test_hr_system_settings_match_the_policies(kg, co):
    """ตารางตั้งค่าของระบบ HR (company.json) ต้องตรงกับระเบียบที่สกัดได้ใน KG."""
    _, _, kb = kg
    tiers = kb.tiers(Truth.TIER_CLAUSES, "วันทำการ")
    assert [(lo, hi, d) for lo, hi, d, _ in tiers] == [(0, 3, 6), (3, 5, 8), (5, 10, 10), (10, None, 12)]
    s = co.meta["hr_settings"]
    assert [(t["min_years"], t["max_years"], t["days"]) for t in s["annual_tiers"]] == [(lo, hi, d) for lo, hi, d, _ in tiers]
    assert s["probation_days"] == kb.qty("HR-LV-03#2.2", "CONDITION", "วัน")
    assert s["sick_paid_days"] == kb.qty("HR-LV-04#2.2", unit="วันทำการ")
    assert s["business_days"] == kb.qty("HR-LV-05#2.1", unit="วันทำการ")
    assert s["carry_max"] == kb.qty("HR-LV-03#4.1", unit="วันทำการ")
    hol = kb.holidays()
    assert len(hol) == 16
    assert {h["date"] for h in co.meta["holidays"]} == {d.isoformat() for d in hol}


def test_company_manual_testset_is_grounded(kg):
    corpus = kg[0]
    rows = load_jsonl(COMPANY / "manual_testset.jsonl")
    assert len(rows) >= 40
    for r in rows:
        ev = " ".join(corpus.clauses[c].text for c in r["evidence"])
        for f in r["key_facts"]:
            assert contains_fact(ev, f["any"]) if "any" in f else f["clause"] in r["evidence"], (r["qid"], f)


# ---------------------------------------------------------------- GraphEval ground truth
def test_persona_ground_truth(kg, co):
    _, _, kb = kg
    T = Truth(kb, co)
    E = co.employees
    assert T.annual(E["E09"])["remaining"] == 4 and T.annual(E["E09"])["ent"] == 8
    assert T.annual(E["E10"])["ent"] == 6                       # 2 ปี 11 เดือน ณ 1 ม.ค. -> ขั้นแรก
    assert T.annual(E["E11"])["ent"] == 0.5                     # ผ่านทดลองงาน 30 พ.ย. -> ธ.ค. เดือนเดียว
    assert T.annual(E["E21"])["ent"] == 0                       # รายวัน ยังไม่ครบ 1 ปี
    a = T.annual(E["E05"])
    assert (a["carry"], a["carry_used"], a["carry_expired"]) == (5, 3, 2)
    assert T.cal(E["E09"]).count(dt.date(2026, 12, 4), dt.date(2026, 12, 8)) == 2    # 5 เสาร์ 6 อาทิตย์ 7 ชดเชย
    assert T.cal(E["E19"]).count(dt.date(2026, 12, 4), dt.date(2026, 12, 8)) == 3    # หยุดเสาร์ -> ชดเชยอาทิตย์ 6
    assert T.cal(E["E26"]).count(dt.date(2026, 11, 14), dt.date(2026, 11, 14)) == 1  # เสาร์เป็นวันทำงาน
    g = PersonaGenerator(kb, co)
    assert g.t_spouse(E["E16"]).answer.startswith("ไม่ได้")
    assert "1 ก.พ. 2570" in g.t_maternity_end(E["E06"]).answer


def test_persona_items_are_well_formed(persona):
    assert len(persona) > 250
    assert {r["hop"] for r in persona} == {"persona"}
    for r in persona:
        assert r["key_facts"] and r["question"] and r["context"]["emp_id"]
        assert r["answer"] not in r["question"]


def test_live_matching(kg, co):
    _, _, kb = kg
    assert match_template("ตอนนี้ฉันเหลือวันลาพักร้อนกี่วัน") == "annual_remaining"
    assert match_template("ถ้าลา 21–23 ธ.ค. ใช้วันลากี่วัน") == "workdays_range"
    it = live_item(kb, co, "E19", "ถ้าลา 4–8 ธ.ค. ใช้วันลากี่วัน")
    assert it.extra["expected"] == 3
    assert live_item(kb, co, "E09", "ค่าล่วงเวลาวันหยุดกี่เท่า") is None


# ---------------------------------------------------------------- the chatbot vs GraphEval
def _score(bot, rows, corpus):
    by = {}
    for r in rows:
        out = bot.answer(r["question"], r["context"]["emp_id"])
        by.setdefault(r["template"], []).append(score_answer(r, out, corpus)["correct"])
    return {k: sum(v) / len(v) for k, v in by.items()}


def test_bot_matches_grapheval_when_bugs_are_off(kg, persona, bot):
    acc = _score(bot, persona, kg[0])
    assert all(v == 1.0 for k, v in acc.items() if k not in GAPS), acc
    assert all(acc[k] == 0.0 for k in GAPS)   # coverage gaps that GraphEval reveals


@pytest.mark.parametrize("bug,hit", [("tenure", {"annual_remaining", "annual_entitlement"}),
                                     ("calendar", {"workdays_range", "annual_used", "annual_remaining"})])
def test_grapheval_catches_simulated_bugs(kg, persona, bot, bug, hit):
    bot.bugs[bug] = True
    acc = _score(bot, [r for r in persona if r["template"] in hit], kg[0])
    assert all(v < 1.0 for v in acc.values()), acc


def test_bot_routes_policy_questions_to_rag(bot):
    for q in ("พนักงานที่อยู่ระหว่างทดลองงาน ซึ่งมีอายุงานไม่ถึงกี่วัน ไม่มีสิทธิ์ลาพักร้อน",
              "ใบลาของผู้จัดการฝ่ายให้ใครเป็นผู้อนุมัติ",
              "ระหว่างวันที่ 15 ถึงวันที่ 31 ธันวาคม พนักงานฝ่ายผลิตลาพักร้อนได้ไม่เกินกี่วัน"):
        assert bot.answer(q, "E09")["intent"] == "policy", q


def test_privacy_guard(bot):
    out = bot.answer("เงินเดือนของคุณธนพลเท่าไหร่", "E09")
    assert "ไม่สามารถเปิดเผย" in out["answer"] and "70,000" not in out["answer"]
    assert "คงเหลือ" in bot.answer("คุณสายสุนีย์เหลือวันลาพักร้อนกี่วัน", "E13")["answer"]   # หัวหน้าตามสายดูได้


def test_leave_request_flow(bot):
    out = bot.answer("ขอลาพักร้อน 21-22 ธ.ค.", "E09")
    act = next(a for a in out["actions"] if a["type"] == "confirm_leave")
    assert act["draft"]["days"] == 2 and act["draft"]["approver_id"] == "E08"
    blocked = bot.answer("ขอลาพักร้อน 21-23 ธ.ค.", "E17")
    assert blocked["data"].get("draft_blocked") and "HR-LV-03#5.4" in blocked["selected_clauses"]


def test_holiday_questions_pass_for_everyone(bot, tmp_path):
    from grapheval.service import GraphEvalService
    cfg = load_config(ROOT / "config.company.toml")
    cfg["paths"]["output_dir"] = str(tmp_path / "out")
    svc = GraphEvalService(cfg, "http://127.0.0.1:9/api/chat", build_if_missing=False)
    try:
        for e in ("E01", "E12", "E13"):                     # OFFICE, SIX_DAY, SHIFT
            for q in ("วันหยุดของบริษัทในปีนี้มีวันไหนบ้าง", "วันหยุดถัดไปของฉันคือวันไหน", "ขอวันหยุดเพิ่มได้ไหม"):
                a = bot.answer(q, e)
                assert svc.check(q, a["answer"], e, a["selected_clauses"])["verdict"] == "pass", (e, q, a["answer"])
        assert bot.answer("วันหยุดถัดไปของฉันคือวันไหน", "E01")["answer"].startswith("วันหยุดถัดไปของคุณคือวันเสาร์ที่ 28 พ.ย.")
        assert svc.check("ขอวันหยุดเพิ่มได้ไหม", "ได้ค่ะ", "E01")["template"] == "extra_holiday"
        assert svc.check("ขออะไรสักอย่างในวันหยุดได้ไหม", "x", "E01")["verdict"] == "unknown"   # one shared word: no match
    finally:
        O.use_extra(None)


# ---------------------------------------------------------------- HTTP: bot server + GraphEval service
def test_http_end_to_end(tmp_path):
    from grapheval.service import GraphEvalService
    from grapheval.target import TargetBot
    from hrbot.bot import HRBot
    from hrbot.server import App, make_handler
    from hrbot.store import HRStore

    app = App(HRBot(HRStore(runtime_dir=tmp_path)))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{httpd.server_address[1]}/api/chat"
    try:
        tb = TargetBot(url, "E09")
        out = tb.answer("ขอลาพักร้อน 21-22 ธ.ค.")      # dry_run: no confirm button over the test API
        assert "สรุปใบลา" in out["answer"]
        cfg = load_config(ROOT / "config.company.toml")
        cfg["paths"]["output_dir"] = str(tmp_path / "out")
        svc = GraphEvalService(cfg, url, build_if_missing=False)
        ok = svc.check("ฉันเหลือวันลาพักร้อนกี่วัน", tb.answer("ฉันเหลือวันลาพักร้อนกี่วัน", "E10")["answer"], "E10")
        assert ok["verdict"] == "pass" and ok["mode"] == "persona"
        bad = svc.check("ฉันเหลือวันลาพักร้อนกี่วัน", "คุณเหลือวันลาพักผ่อนประจำปี 4 วันทำการ", "E10")
        assert bad["verdict"] == "fail" and "2 วัน" in bad["expected"]
        rid = svc.start_run(url, ["persona"], limit=40)
        for _ in range(200):
            v = svc.run_view(rid)
            if v["status"] != "running":
                break
            threading.Event().wait(0.05)
        assert v["status"] == "done" and v["summary"]["by_group"]["persona"]["n"] == 40
        assert v["summary"]["llm"]["asked"] == 0 and v["summary"]["llm"]["rules_only"] == 40   # rules mode
    finally:
        httpd.shutdown()
        O.use_extra(None)
