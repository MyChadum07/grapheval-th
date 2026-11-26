"""Build the self-contained HTML results report (outputs/report/index.html)."""
from __future__ import annotations

import base64
import json
from datetime import datetime
from pathlib import Path

from grapheval import __version__
from grapheval import ontology as O
from grapheval.audit import read_log
from grapheval.config import out_dir
from grapheval.evaluate import load_jsonl

QTYPE_TH = {
    "value": "จำนวน/วงเงิน", "deadline": "กำหนดเวลา", "condition": "เงื่อนไข", "period": "รอบระยะเวลา",
    "date": "วันที่/เดือน", "document": "เอกสารประกอบ", "authority": "ผู้อนุมัติ/หน่วยงาน", "channel": "ช่องทาง",
    "yesno": "มีสิทธิ์หรือไม่", "comparison": "เปรียบเทียบ", "bridge": "เชื่อมข้ามข้อ/เอกสาร",
    "aggregation": "รวบรวมรายการ", "procedure": "ขั้นตอนการใช้สิทธิ์",
}
SEMANTIC = {O.BENEFIT, O.CONCEPT, O.GROUP, O.DOCUMENT, O.AUTHORITY, O.CHANNEL, O.CONDITION}

# d3 (BSD) and the fonts (OFL) are inlined so the report works without internet; licences sit next to the files
ASSETS = Path(__file__).parent / "assets"
D3_FILE = "d3.v7.8.5.min.js"
FONTS = {"Bai Jamjuree": ("bai-jamjuree", (500, 600, 700), ("thai", "latin")),
         "IBM Plex Sans Thai": ("ibm-plex-sans-thai", (400, 500, 600), ("thai", "latin")),
         "IBM Plex Mono": ("ibm-plex-mono", (400, 500), ("latin",))}
UNICODE_RANGE = {"thai": "U+02D7,U+0303,U+0331,U+0E01-0E5B,U+200C-200D,U+25CC",
                 "latin": "U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,"
                          "U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD"}


def _font_faces() -> str:
    out = []
    for family, (slug, weights, subsets) in FONTS.items():
        for w in weights:
            for sub in subsets:
                b64 = base64.b64encode((ASSETS / "fonts" / f"{slug}-{sub}-{w}-normal.woff2").read_bytes()).decode()
                out.append(f"@font-face{{font-family:'{family}';font-style:normal;font-weight:{w};font-display:swap;"
                           f"src:url(data:font/woff2;base64,{b64}) format('woff2');unicode-range:{UNICODE_RANGE[sub]}}}")
    return "\n".join(out)


def _graph_payload(G, corpus, testset: list[dict]) -> dict:
    nodes, links, seen = [], {}, set()
    ent_clauses: dict[str, list[str]] = {}
    for n, d in G.nodes(data=True):
        if d["type"] in SEMANTIC:
            cl = sorted({u.split(":", 1)[1] for u, _ in G.in_edges(n) if u.startswith("CLAUSE:")})
            if not cl:
                continue
            ent_clauses[n] = cl
            cats = sorted({corpus.clauses[c].doc_id.split("-")[1] for c in cl})
            nodes.append({"id": n, "label": d["label"], "type": d["type"], "n": len(cl),
                          "docs": len({corpus.clauses[c].doc_id for c in cl}), "cats": cats})
            seen.add(n)
    for u, v, d in G.edges(data=True):
        if u in seen and v in seen and u != v and d["rel"] not in ("MENTIONS",):
            key = (u, v)
            links.setdefault(key, {"source": u, "target": v, "rels": set(), "n": 0})
            links[key]["rels"].add(d["rel"])
            links[key]["n"] += 1
    by_clause: dict[str, list[str]] = {}
    for q in testset:
        for c in q["evidence"]:
            by_clause.setdefault(c, []).append(q["qid"])
    ent_questions = {}
    for n, cl in ent_clauses.items():
        qs = []
        for c in cl:
            qs += by_clause.get(c, [])
        ent_questions[n] = sorted(set(qs))
    return {
        "nodes": nodes,
        "links": [{**l, "rels": sorted(l["rels"])} for l in links.values()],
        "ent_clauses": ent_clauses,
        "ent_questions": ent_questions,
    }


def build_report(cfg: dict, corpus, G, metrics: dict) -> Path:
    ts = load_jsonl(out_dir(cfg, "testset") / "synthetic_testset.jsonl")
    res = {r["qid"]: r for r in load_jsonl(out_dir(cfg, "eval") / "results_synthetic.jsonl")}
    manifest_p = out_dir(cfg, "testset") / "testset_manifest.json"
    manifest = json.loads(manifest_p.read_text("utf-8")) if manifest_p.exists() else {}
    rows = []
    for q in ts:
        r = res.get(q["qid"], {})
        rows.append({"qid": q["qid"], "q": q["question"], "a": q["answer"], "hop": q["hop"], "t": q["qtype"],
                     "cat": q["category"], "ev": q["evidence"], "tpl": q.get("template_question", ""),
                     "ok": r.get("correct"), "fs": r.get("fact_score"), "bot": r.get("answer", ""),
                     "ret": r.get("retrieved", []), "gen": q.get("generator", "template")})
    clauses = {c.id: {"t": c.text, "doc": c.doc_id, "sec": corpus.sections[c.section_id].title}
               for c in corpus.clauses.values()}
    docs = {d.doc_id: {"title": d.title, "cat": d.category} for d in corpus.docs.values()}
    data = {
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "version": __version__,
        "manifest": {k: manifest.get(k) for k in ("status", "generator", "seed", "sha256", "approvals")},
        "metrics": metrics,
        "rows": rows,
        "clauses": clauses,
        "docs": docs,
        "graph": _graph_payload(G, corpus, ts),
        "qtype_th": QTYPE_TH,
        "audit": read_log(cfg["paths"]["output_dir"])[-25:],
        "targets": {"coverage": 0.8, "kappa": 0.6, "reduction": 0.5},
    }
    html = (TEMPLATE.replace("__FONTS__", _font_faces()).replace("__D3__", (ASSETS / D3_FILE).read_text("utf-8"))
            .replace("__DATA__", json.dumps(data, ensure_ascii=False).replace("</", "<\\/")))
    p = out_dir(cfg, "report") / "index.html"
    p.write_text(html, "utf-8")
    return p


TEMPLATE = r"""<title>GraphEval-TH Results</title>
<meta name="claude:viewport-fit-sides" content="cover">
<style>__FONTS__</style>
<style>
/* Layout: evaluation notebook — verdict strip first, then one section per research question, evidence browsers last */
:root {
  --paper: #f5f6f9; --panel: #ffffff; --ink: #121830; --ink-2: #474e6b; --ink-3: #757b94; --rule: #dadeea;
  --accent: #2c53d4; --accent-soft: #e5ebfd; --syn: #2a78d6; --base: #8d92a4; --multi: #eb6834;
  --good: #16803a; --good-soft: #e3f4e8; --warn: #a86a08; --warn-soft: #fbf0d9; --bad: #c03636; --bad-soft: #fbe5e5;
  --node-benefit: #2a78d6; --node-group: #1baf7a; --node-doc: #eda100; --node-auth: #e87ba4; --node-other: #6250d6;
  --f-display: "Bai Jamjuree", "IBM Plex Sans Thai", "Leelawadee UI", Tahoma, sans-serif;
  --f-body: "IBM Plex Sans Thai", "Leelawadee UI", "Noto Sans Thai", Tahoma, sans-serif;
  --f-mono: "IBM Plex Mono", ui-monospace, "SFMono-Regular", Menlo, monospace;
}
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) {
  --paper: #0e1324; --panel: #151b31; --ink: #e8ebf5; --ink-2: #b3b9cf; --ink-3: #848aa3; --rule: #283049;
  --accent: #7f9bff; --accent-soft: #1c2650; --syn: #3987e5; --base: #8a8fa0; --multi: #d95926;
  --good: #4cc46a; --good-soft: #15301f; --warn: #e3a83c; --warn-soft: #33270f; --bad: #ef6b6b; --bad-soft: #3a1a1d;
  --node-benefit: #3987e5; --node-group: #199e70; --node-doc: #c98500; --node-auth: #d55181; --node-other: #9085e9;
  color-scheme: dark; } }
:root[data-theme="dark"] {
  --paper: #0e1324; --panel: #151b31; --ink: #e8ebf5; --ink-2: #b3b9cf; --ink-3: #848aa3; --rule: #283049;
  --accent: #7f9bff; --accent-soft: #1c2650; --syn: #3987e5; --base: #8a8fa0; --multi: #d95926;
  --good: #4cc46a; --good-soft: #15301f; --warn: #e3a83c; --warn-soft: #33270f; --bad: #ef6b6b; --bad-soft: #3a1a1d;
  --node-benefit: #3987e5; --node-group: #199e70; --node-doc: #c98500; --node-auth: #d55181; --node-other: #9085e9;
  color-scheme: dark; }
* { box-sizing: border-box; }
body { background: var(--paper); color: var(--ink); font-family: var(--f-body); font-size: 15px; line-height: 1.65; }
.wrap { max-width: 1120px; margin: 0 auto; padding-left: max(16px, env(safe-area-inset-left, 0px));
  padding-right: max(16px, env(safe-area-inset-right, 0px)); padding-block: 28px 64px; display: grid; gap: 44px; }
h1, h2, h3 { font-family: var(--f-display); text-wrap: balance; margin: 0; line-height: 1.25; }
h1 { font-size: clamp(30px, 5vw, 44px); font-weight: 700; letter-spacing: -0.01em; }
h2 { font-size: 24px; font-weight: 600; }
h3 { font-size: 16px; font-weight: 600; }
p { margin: 0; max-width: 68ch; }
.eyebrow { font-family: var(--f-mono); font-size: 12px; letter-spacing: 0.08em; text-transform: uppercase; color: var(--accent); }
.muted { color: var(--ink-3); } .small { font-size: 13px; }
.mono, .num { font-family: var(--f-mono); font-variant-numeric: tabular-nums; }
section { display: grid; gap: 16px; min-width: 0; }
.sec-head { display: grid; gap: 6px; border-top: 2px solid var(--ink); padding-top: 14px; }
header.top { display: grid; gap: 14px; }
.meta { display: flex; flex-wrap: wrap; gap: 8px 18px; font-size: 13px; color: var(--ink-2); }
.meta b { color: var(--ink); font-weight: 500; }
nav.toc { display: flex; flex-wrap: wrap; gap: 6px; }
nav.toc a { font-size: 13px; color: var(--ink-2); text-decoration: none; border: 1px solid var(--rule); padding: 3px 10px; border-radius: 999px; background: var(--panel); }
nav.toc a:hover, nav.toc a:focus-visible { color: var(--accent); border-color: var(--accent); outline: none; }
.chip { display: inline-flex; align-items: center; gap: 6px; font-size: 12.5px; font-weight: 500; padding: 2px 10px; border-radius: 999px; white-space: nowrap; }
.chip.good { background: var(--good-soft); color: var(--good); } .chip.bad { background: var(--bad-soft); color: var(--bad); }
.chip.warn { background: var(--warn-soft); color: var(--warn); } .chip.info { background: var(--accent-soft); color: var(--accent); }
.verdicts { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); border: 1px solid var(--rule); background: var(--panel); border-radius: 10px; }
.verdict { padding: 18px 20px; display: grid; gap: 8px; align-content: start; min-width: 0; }
.verdict + .verdict { border-left: 1px solid var(--rule); }
.verdict .big { font-family: var(--f-display); font-size: 38px; font-weight: 700; line-height: 1.05; font-variant-numeric: tabular-nums; }
.verdict .tgt { font-size: 13px; color: var(--ink-2); }
.verdict .row { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
@media (max-width: 760px) { .verdicts { grid-template-columns: 1fr; } .verdict + .verdict { border-left: 0; border-top: 1px solid var(--rule); } }
.two { display: grid; grid-template-columns: minmax(0, 1.5fr) minmax(0, 1fr); gap: 24px; align-items: start; }
@media (max-width: 860px) { .two { grid-template-columns: 1fr; } }
.figure { background: var(--panel); border: 1px solid var(--rule); border-radius: 10px; padding: 14px 16px; display: grid; gap: 10px; min-width: 0; position: relative; }
.legend { display: flex; flex-wrap: wrap; gap: 6px 16px; font-size: 13px; color: var(--ink-2); }
.legend i { display: inline-block; width: 14px; height: 3px; border-radius: 2px; vertical-align: middle; margin-right: 6px; }
.legend i.sq { width: 10px; height: 10px; border-radius: 2px; }
svg text { fill: var(--ink-2); font-family: var(--f-body); font-size: 12px; }
svg .axis line, svg .grid line { stroke: var(--rule); }
.tip { position: absolute; pointer-events: none; background: var(--ink); color: var(--paper); font-size: 12.5px; line-height: 1.5; padding: 8px 10px; border-radius: 6px; max-width: 260px; z-index: 5; }
table { border-collapse: collapse; width: 100%; font-size: 14px; }
th, td { text-align: left; padding: 7px 10px; border-bottom: 1px solid var(--rule); vertical-align: top; }
th { font-weight: 500; color: var(--ink-3); font-size: 12.5px; }
td.num, th.num { text-align: right; }
.scroll { overflow-x: auto; }
.facts { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 0; border-top: 1px solid var(--rule); }
.fact { padding: 10px 0; border-bottom: 1px solid var(--rule); display: grid; gap: 2px; }
.fact .v { font-family: var(--f-display); font-size: 22px; font-weight: 600; font-variant-numeric: tabular-nums; }
.fact .k { font-size: 12.5px; color: var(--ink-3); }
.note { border-left: 3px solid var(--accent); background: var(--accent-soft); padding: 10px 14px; border-radius: 0 8px 8px 0; font-size: 14px; color: var(--ink); max-width: 80ch; }
.kg { display: grid; grid-template-columns: minmax(0, 1fr) 340px; gap: 0; border: 1px solid var(--rule); border-radius: 10px; background: var(--panel); overflow: hidden; }
.kg-canvas { position: relative; height: 560px; min-width: 0; border-right: 1px solid var(--rule); }
.kg-canvas svg { width: 100%; height: 100%; display: block; cursor: grab; touch-action: none; }
.kg-side { padding: 14px 16px; display: grid; gap: 10px; align-content: start; max-height: 560px; overflow-y: auto; min-width: 0; }
@media (max-width: 860px) { .kg { grid-template-columns: 1fr; } .kg-canvas { height: 420px; border-right: 0; border-bottom: 1px solid var(--rule); } .kg-side { max-height: none; } }
.kg-tools { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
input[type=search], select { font: inherit; font-size: 14px; color: var(--ink); background: var(--panel); border: 1px solid var(--rule); border-radius: 6px; padding: 6px 10px; min-width: 0; }
input[type=search]:focus-visible, select:focus-visible, button:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
button { font: inherit; font-size: 13.5px; cursor: pointer; border-radius: 6px; border: 1px solid var(--rule); background: var(--panel); color: var(--ink); padding: 5px 12px; }
button:hover { border-color: var(--accent); color: var(--accent); }
button[aria-pressed="true"] { background: var(--accent-soft); border-color: var(--accent); color: var(--accent); }
.clause { font-size: 13.5px; border-bottom: 1px dashed var(--rule); padding: 6px 0; }
.clause .ref { font-family: var(--f-mono); font-size: 11.5px; color: var(--ink-3); display: block; }
.qlist { display: grid; gap: 0; border-top: 1px solid var(--rule); }
.q { display: grid; grid-template-columns: 74px minmax(0, 1fr) auto; gap: 4px 14px; padding: 12px 0; border-bottom: 1px solid var(--rule); align-items: start; }
.q .id { font-family: var(--f-mono); font-size: 12px; color: var(--ink-3); padding-top: 3px; }
.q .body { display: grid; gap: 4px; min-width: 0; }
.q .qt { font-weight: 500; }
.q .tags { display: flex; gap: 6px; flex-wrap: wrap; font-size: 12px; color: var(--ink-3); }
.q details { font-size: 13.5px; color: var(--ink-2); }
.q details summary { cursor: pointer; color: var(--accent); font-size: 13px; width: fit-content; }
.q details > div { display: grid; gap: 6px; padding-top: 6px; }
.q details b { color: var(--ink); font-weight: 500; }
@media (max-width: 560px) { .q { grid-template-columns: 1fr; } .q .id { padding-top: 0; } }
.filters { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.filters input[type=search] { flex: 1 1 220px; }
.log { font-family: var(--f-mono); font-size: 12px; color: var(--ink-2); display: grid; gap: 2px; max-height: 260px; overflow: auto; border: 1px solid var(--rule); border-radius: 8px; padding: 10px 12px; background: var(--panel); }
.log div { white-space: nowrap; }
footer { font-size: 12.5px; color: var(--ink-3); border-top: 1px solid var(--rule); padding-top: 14px; }
@media (prefers-reduced-motion: reduce) { * { animation: none !important; transition: none !important; } }
</style>

<div class="wrap">
  <header class="top">
    <div class="eyebrow">AI and Its Application · ผลการทดลองโครงงาน</div>
    <h1>GraphEval-TH</h1>
    <p>ชุดทดสอบสังเคราะห์จาก Knowledge Graph สำหรับประเมิน RAG Chatbot ภาษาไทยในงาน HR — ผลจากการรันล่าสุดบนคลังเอกสารนโยบาย HR จำลอง</p>
    <div class="meta" id="meta"></div>
    <nav class="toc" aria-label="สารบัญ">
      <a href="#verdict">ผลตามวัตถุประสงค์</a><a href="#coverage">RQ1 ความครอบคลุม</a><a href="#chatbot">จุดอ่อน chatbot</a>
      <a href="#kg">Knowledge Graph</a><a href="#testset">ชุดทดสอบ</a><a href="#responsible">Responsible AI</a><a href="#method">วิธีวัดและข้อจำกัด</a>
    </nav>
  </header>

  <section id="verdict">
    <div class="sec-head"><div class="eyebrow">ตัวชี้วัด</div><h2>ผลเทียบเป้าหมายในข้อเสนอโครงงาน</h2></div>
    <div class="verdicts" id="verdicts"></div>
    <div class="facts" id="facts"></div>
  </section>

  <section id="coverage">
    <div class="sec-head"><div class="eyebrow">RQ1 · วัตถุประสงค์ 1</div><h2>ชุดสังเคราะห์ครอบคลุมเนื้อหาได้มากกว่าชุดที่เขียนเองหรือไม่</h2>
      <p class="muted">ความครอบคลุม = สัดส่วนหัวข้อ (section) ในเอกสารนโยบายที่มีคำถามอย่างน้อย 1 ข้อใช้เป็นหลักฐาน ไม่นับหัวข้อ “วัตถุประสงค์”</p></div>
    <div class="two">
      <div class="figure">
        <h3>ความครอบคลุมเมื่อเพิ่มจำนวนคำถาม</h3>
        <div class="legend"><span><i style="background:var(--syn)"></i>สุ่มจากชุดสังเคราะห์ (GraphEval-TH)</span><span><i class="sq" style="background:var(--syn);transform:rotate(45deg) scale(.85)"></i>ระบบเลือกเองเท่าจำนวนชุดเขียนเอง</span><span><i style="background:var(--base)"></i>ชุดที่เขียนเอง (baseline)</span><span><i style="background:var(--ink-3);height:0;border-top:2px dashed var(--ink-3)"></i>เป้าหมาย 80%</span></div>
        <div id="covchart"></div>
        <p class="small muted">เส้นแต่ละจุดคือค่าเฉลี่ยจากการสุ่มคำถาม N ข้อซ้ำ <span id="draws"></span> รอบ จึงเทียบสองชุดที่ขนาดเท่ากันได้ ส่วนจุดสี่เหลี่ยมข้าวหลามตัดคือชุดที่ระบบเลือกเองด้วยวิธีเน้นหัวข้อที่ยังไม่ถูกถาม</p>
      </div>
      <div class="figure">
        <h3>แยกตามหมวดเอกสาร</h3>
        <div class="scroll"><table id="covcat"></table></div>
        <div id="covnote" class="small muted"></div>
      </div>
    </div>
  </section>

  <section id="chatbot">
    <div class="sec-head"><div class="eyebrow">ผลทดสอบ RAG chatbot ต้นแบบ</div><h2>คำถาม multi-hop คือจุดที่ chatbot ตอบผิดมากที่สุด</h2>
      <p class="muted" id="botmode"></p></div>
    <div class="two">
      <div class="figure">
        <h3>ตอบถูกครบทุกประเด็น แยกตามประเภทคำถาม</h3>
        <div class="legend"><span><i class="sq" style="background:var(--syn)"></i>single-hop</span><span><i class="sq" style="background:var(--multi)"></i>multi-hop</span></div>
        <div id="accchart"></div>
      </div>
      <div class="figure">
        <h3>สรุปตามระดับคำถาม</h3>
        <div class="scroll"><table id="hoptable"></table></div>
        <div class="note" id="hopnote"></div>
      </div>
    </div>
  </section>

  <section id="kg">
    <div class="sec-head"><div class="eyebrow">กลไกของระบบ</div><h2>Knowledge Graph ที่ใช้เดินหาคำถาม</h2>
      <p class="muted">แสดงเฉพาะ entity (สิทธิ์ กลุ่มพนักงาน เอกสาร ผู้อนุมัติ เงื่อนไข) — คลิกโหนดเพื่อดูข้อความต้นฉบับและคำถามที่สร้างจากโหนดนั้น ลากเพื่อจัดตำแหน่ง</p></div>
    <div class="kg-tools">
      <input type="search" id="kgsearch" placeholder="ค้นหา entity เช่น ลาป่วย, ใบรับรองแพทย์" aria-label="ค้นหา entity">
      <button type="button" data-kgcat="all" aria-pressed="true">ทุกหมวด</button>
      <button type="button" data-kgcat="LV" aria-pressed="false">การลา</button>
      <button type="button" data-kgcat="WF" aria-pressed="false">สวัสดิการ</button>
      <button type="button" data-kgcat="PY" aria-pressed="false">เงินเดือน</button>
    </div>
    <div class="legend" id="kglegend"></div>
    <div class="kg">
      <div class="kg-canvas" id="kgcanvas"></div>
      <div class="kg-side" id="kgside"></div>
    </div>
  </section>

  <section id="testset">
    <div class="sec-head"><div class="eyebrow">ผลผลิต</div><h2>ชุดทดสอบสังเคราะห์</h2>
      <p class="muted">คำถามทุกข้อผูกกับข้อความต้นฉบับ (หลักฐาน) และผลที่ chatbot ต้นแบบตอบได้</p></div>
    <div class="filters">
      <input type="search" id="qsearch" placeholder="ค้นหาคำถามหรือคำตอบ" aria-label="ค้นหาคำถาม">
      <select id="fcat" aria-label="หมวด"><option value="">ทุกหมวด</option><option value="leave">การลา</option><option value="welfare">สวัสดิการ</option><option value="salary">เงินเดือนและค่าตอบแทน</option></select>
      <select id="fhop" aria-label="ระดับ"><option value="">ทุกระดับ</option><option value="single">single-hop</option><option value="multi">multi-hop</option></select>
      <select id="ftype" aria-label="ประเภท"><option value="">ทุกประเภท</option></select>
      <select id="fok" aria-label="ผล chatbot"><option value="">ผล chatbot ทั้งหมด</option><option value="1">chatbot ตอบถูก</option><option value="0">chatbot ตอบผิด/ไม่ครบ</option></select>
    </div>
    <div class="small muted" id="qcount"></div>
    <div class="qlist" id="qlist"></div>
    <div><button type="button" id="qmore">แสดงเพิ่ม</button></div>
  </section>

  <section id="responsible">
    <div class="sec-head"><div class="eyebrow">วัตถุประสงค์ 2 · จริยธรรม</div><h2>การตรวจโดยผู้เชี่ยวชาญ ความเป็นส่วนตัว และบันทึกการอนุมัติ</h2></div>
    <div class="two">
      <div class="figure" id="kappabox"></div>
      <div class="figure" id="pdpabox"></div>
    </div>
    <h3>บันทึกการสร้างและอนุมัติ (audit log)</h3>
    <div class="log" id="auditlog"></div>
  </section>

  <section id="method">
    <div class="sec-head"><div class="eyebrow">อ่านผลอย่างระมัดระวัง</div><h2>วิธีวัดและข้อจำกัด</h2></div>
    <div id="methodtext" style="display:grid;gap:10px"></div>
  </section>

  <footer id="foot"></footer>
</div>

<script>__D3__</script>
<script>
const D = __DATA__;
const M = D.metrics, $ = s => document.querySelector(s);
const pct = (x, d = 1) => x == null ? "–" : (x * 100).toFixed(d) + "%";
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const CAT = {leave: "การลา", welfare: "สวัสดิการ", salary: "เงินเดือนและค่าตอบแทน"};
const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();

// ---------- header
(function () {
  const m = D.manifest || {}, k = M.kg || {}, c = M.corpus || {};
  const st = m.status === "approved" ? '<span class="chip good">อนุมัติแล้ว</span>' : m.status === "rejected" ? '<span class="chip bad">ไม่อนุมัติ</span>' : '<span class="chip warn">ฉบับร่าง (ยังไม่มีผู้เชี่ยวชาญอนุมัติ)</span>';
  $("#meta").innerHTML = `<span>สร้างเมื่อ <b>${esc(D.generated)}</b></span><span>ตัวสร้างคำถาม <b>${esc(m.generator || "")}</b></span>
    <span>เอกสาร <b>${c.documents}</b> ไฟล์ · <b>${c.sections}</b> หัวข้อ · <b>${c.clauses}</b> ข้อ</span><span>seed <b class="mono">${m.seed}</b></span>${st}`;
})();

// ---------- verdicts
(function () {
  const cov = M.coverage, t = M.time, kp = M.kappa, T = D.targets;
  const covOk = cov.synthetic.section_coverage >= T.coverage;
  const redOk = t.reduction >= T.reduction;
  const ku = kp && kp.criteria && kp.criteria["ใช้งานได้"] ? kp.criteria["ใช้งานได้"] : null, kv = ku ? ku.kappa : null;
  const stale = !!(kp && kp.stale);
  const chip = (ok, pend) => pend ? '<span class="chip warn">ไม่ได้วัดในรอบนี้</span>' : ok ? '<span class="chip good">✓ ผ่านเป้า</span>' : '<span class="chip bad">✗ ไม่ผ่านเป้า</span>';
  const man = cov.manual, sel = cov.synthetic_selected_at_manual_size;
  const measured = t.assumptions && t.assumptions.review_minutes_source === "measured";
  $("#verdicts").innerHTML = `
    <div class="verdict"><div class="row"><h3>1 · ความครอบคลุมเนื้อหา</h3>${chip(covOk)}</div>
      <div class="big">${pct(cov.synthetic.section_coverage)}</div>
      <div class="tgt">เป้า ≥ 80% · ชุดเขียนเอง ${man ? pct(man.section_coverage) : "–"} (${man ? man.n_questions : 0} ข้อ)${sel && man ? ` · ที่ ${man.n_questions} ข้อเท่ากัน ระบบเลือกเองได้ ${pct(sel.section_coverage)}` : ""}</div></div>
    <div class="verdict"><div class="row"><h3>2 · ความเห็นตรงกันของผู้เชี่ยวชาญ</h3>${stale ? '<span class="chip warn">ผลของชุดทดสอบรุ่นก่อน</span>' : chip(kv != null && kv >= T.kappa, kv == null)}</div>
      <div class="big">${kv == null ? "κ = ?" : "κ = " + kv.toFixed(2)}</div>
      <div class="tgt">เป้า Cohen's κ ≥ 0.6 · ${kv == null ? "ยังไม่มีผู้เชี่ยวชาญให้คะแนน (ชีต " + (t.review_sample_size) + " ข้อพร้อมใช้)" : "AC1 " + (ku.gwet_ac1 ?? "–") + " · อนุมัติโดยทั้งคู่ " + pct(kp.approval_rate_both)}</div></div>
    <div class="verdict"><div class="row"><h3>3 · ลดเวลาสร้างชุดทดสอบ</h3>${chip(redOk)}</div>
      <div class="big">−${pct(t.reduction, 0)}</div>
      <div class="tgt">เป้า ≥ 50% · ${t.total_hours} ชม. เทียบ ${t.manual_baseline_hours} ชม. (เขียนเอง) · เวลาตรวจ${measured ? "วัดจริง" : "ตามสมมติฐาน"}</div></div>`;
  const s = M.synthetic.composition.by_hop;
  const facts = [
    [cov.synthetic.n_questions, "คำถามสังเคราะห์"], [`${s.single || 0} / ${s.multi || 0}`, "single / multi-hop"],
    [M.kg.entities, "entity ใน KG"], [M.kg.semantic_triples, "ความสัมพันธ์ (triples)"],
    [M.kg.cross_document_references, "การอ้างอิงข้ามเอกสาร"], [t.generation_seconds + " วิ", "เวลาประมวลผล"]];
  $("#facts").innerHTML = facts.map(([v, k]) => `<div class="fact"><span class="v">${v}</span><span class="k">${k}</span></div>`).join("");
})();

// ---------- tooltip helper
function tipper(host) {
  const el = document.createElement("div"); el.className = "tip"; el.hidden = true; host.style.position = "relative"; host.appendChild(el);
  return { show(html, x, y) { el.innerHTML = html; el.hidden = false; const w = host.clientWidth; el.style.left = Math.min(x + 12, w - el.offsetWidth - 4) + "px"; el.style.top = (y + 12) + "px"; }, hide() { el.hidden = true; } };
}

// ---------- coverage curve
function drawCoverage() {
  const host = $("#covchart"); host.innerHTML = "";
  const syn = M.coverage.curve_synthetic, man = M.coverage.curve_manual || [];
  $("#draws").textContent = M.coverage.draws || "";
  const W = Math.max(300, host.clientWidth), H = 280, m = {l: 44, r: 16, t: 12, b: 36};
  const xmax = Math.max(...syn.map(d => d.n), ...man.map(d => d.n));
  const x = d3.scaleLinear([0, xmax], [m.l, W - m.r]), y = d3.scaleLinear([0, 1], [H - m.b, m.t]);
  const svg = d3.select(host).append("svg").attr("viewBox", `0 0 ${W} ${H}`).attr("width", "100%").attr("role", "img")
    .attr("aria-label", "กราฟความครอบคลุมตามจำนวนคำถาม");
  svg.append("g").attr("class", "grid").selectAll("line").data([0.2, 0.4, 0.6, 0.8, 1]).join("line")
    .attr("x1", m.l).attr("x2", W - m.r).attr("y1", d => y(d)).attr("y2", d => y(d));
  svg.append("g").selectAll("text").data([0, 0.2, 0.4, 0.6, 0.8, 1]).join("text").attr("x", m.l - 8).attr("y", d => y(d) + 4)
    .attr("text-anchor", "end").text(d => (d * 100) + "%");
  const xt = x.ticks(6);
  svg.append("g").selectAll("text").data(xt).join("text").attr("x", d => x(d)).attr("y", H - m.b + 18).attr("text-anchor", "middle").text(d => d);
  svg.append("text").attr("x", (m.l + W - m.r) / 2).attr("y", H - 4).attr("text-anchor", "middle").text("จำนวนคำถามในชุด (N)");
  svg.append("line").attr("x1", m.l).attr("x2", W - m.r).attr("y1", y(0.8)).attr("y2", y(0.8)).attr("stroke", css("--ink-3")).attr("stroke-dasharray", "5 4").attr("stroke-width", 1.5);
  const line = d3.line().x(d => x(d.n)).y(d => y(d.section_mean));
  const band = d3.area().x(d => x(d.n)).y0(d => y(d.section_min)).y1(d => y(d.section_max));
  [[syn, "--syn"], [man, "--base"]].forEach(([data, col]) => {
    if (!data.length) return;
    svg.append("path").datum(data).attr("d", band).attr("fill", css(col)).attr("opacity", 0.14);
    svg.append("path").datum(data).attr("d", line).attr("fill", "none").attr("stroke", css(col)).attr("stroke-width", 2);
    svg.append("g").selectAll("circle").data(data).join("circle").attr("cx", d => x(d.n)).attr("cy", d => y(d.section_mean)).attr("r", 4)
      .attr("fill", css(col)).attr("stroke", css("--panel")).attr("stroke-width", 2);
  });
  const sel = M.coverage.synthetic_selected_at_manual_size;
  if (sel) {  // the system choosing as many questions as the manual set has
    svg.append("path").attr("d", d3.symbol(d3.symbolDiamond, 110)()).attr("transform", `translate(${x(sel.n_questions)},${y(sel.section_coverage)})`)
      .attr("fill", css("--syn")).attr("stroke", css("--panel")).attr("stroke-width", 1.5);
    svg.append("text").attr("x", x(sel.n_questions) + 10).attr("y", y(sel.section_coverage) + 4).style("fill", css("--ink")).style("font-weight", 600)
      .text(`เลือกเอง ${sel.n_questions} ข้อ: ${pct(sel.section_coverage)}`);
  }
  const ls = syn[syn.length - 1], lm = man[man.length - 1];
  if (ls) svg.append("text").attr("x", x(ls.n) - 4).attr("y", y(ls.section_mean) + 18).attr("text-anchor", "end").style("fill", css("--ink")).style("font-weight", 600).text(pct(ls.section_mean));
  if (lm) svg.append("text").attr("x", x(lm.n) + 8).attr("y", y(lm.section_mean) + 4).style("fill", css("--ink")).style("font-weight", 600).text(pct(lm.section_mean));
  const tip = tipper(host.parentElement);
  const cross = svg.append("line").attr("y1", m.t).attr("y2", H - m.b).attr("stroke", css("--ink-3")).attr("opacity", 0);
  svg.append("rect").attr("x", m.l).attr("y", m.t).attr("width", W - m.l - m.r).attr("height", H - m.t - m.b).attr("fill", "transparent")
    .on("mousemove", ev => {
      const [px] = d3.pointer(ev); const n = x.invert(px);
      const near = arr => arr.reduce((a, b) => Math.abs(b.n - n) < Math.abs(a.n - n) ? b : a, arr[0]);
      const s = near(syn), mm = man.length ? near(man) : null;
      cross.attr("x1", x(s.n)).attr("x2", x(s.n)).attr("opacity", 0.6);
      const r = host.parentElement.getBoundingClientRect(), r2 = host.getBoundingClientRect();
      tip.show(`<b>N = ${s.n}</b><br>สังเคราะห์: ${pct(s.section_mean)} (ช่วง ${pct(s.section_min, 0)}–${pct(s.section_max, 0)})` +
        (mm && mm.n === s.n ? `<br>เขียนเอง: ${pct(mm.section_mean)}` : ""), ev.clientX - r.left, ev.clientY - r.top);
    }).on("mouseleave", () => { tip.hide(); cross.attr("opacity", 0); });
}

(function () {
  const bs = M.coverage.by_category_synthetic, bm = M.coverage.by_category_manual || {};
  let h = `<tr><th>หมวด</th><th class="num">หัวข้อ</th><th class="num">สังเคราะห์</th><th class="num">เขียนเอง</th></tr>`;
  for (const k of ["leave", "welfare", "salary"]) h += `<tr><td>${CAT[k]}</td><td class="num">${bs[k].total}</td><td class="num">${pct(bs[k].coverage)}</td><td class="num">${bm[k] ? pct(bm[k].coverage) : "–"}</td></tr>`;
  const c = M.coverage;
  h += `<tr><td><b>ระดับข้อย่อย (clause)</b></td><td class="num">${c.synthetic.clauses_total}</td><td class="num">${pct(c.synthetic.clause_coverage)}</td><td class="num">${c.manual ? pct(c.manual.clause_coverage) : "–"}</td></tr>`;
  $("#covcat").innerHTML = h;
  const eq = c.synthetic_at_manual_size, sel = c.synthetic_selected_at_manual_size;
  $("#covnote").innerHTML = eq && c.manual ? `ที่ขนาดเท่ากัน (${c.manual.n_questions} ข้อ): ` +
    (sel ? `ถ้าให้ GraphEval-TH เลือก ${c.manual.n_questions} ข้อเอง ครอบคลุม <b>${pct(sel.section_coverage)}</b> · ` : "") +
    `ถ้าสุ่ม ${c.manual.n_questions} ข้อจากชุด ${c.synthetic.n_questions} ข้อ เฉลี่ย ${pct(eq.section_mean)} · ชุดเขียนเอง ${pct(c.manual.section_coverage)} — ความได้เปรียบหลักจึงมาจากการเลือกคำถามที่เน้นหัวข้อที่ยังไม่ถูกถาม ไม่ใช่แค่จำนวนข้อที่มากกว่า` +
    (c.synthetic.uncovered_sections.length ? `<br>หัวข้อที่ยังไม่มีคำถาม: <span class="mono">${c.synthetic.uncovered_sections.join(", ")}</span>` : "") : "";
})();

// ---------- accuracy by type
function drawAccuracy() {
  const host = $("#accchart"); host.innerHTML = "";
  const bt = M.synthetic.by_qtype, rows = D.rows;
  const hopOf = {}; rows.forEach(r => hopOf[r.t] = r.hop);
  const data = Object.entries(bt).map(([k, v]) => ({k, label: D.qtype_th[k] || k, hop: hopOf[k], ...v})).sort((a, b) => a.accuracy - b.accuracy);
  const W = Math.max(300, host.clientWidth), bh = 22, gap = 8, m = {l: 150, r: 96, t: 6, b: 24};
  const H = m.t + m.b + data.length * (bh + gap);
  const x = d3.scaleLinear([0, 1], [m.l, W - m.r]);
  const svg = d3.select(host).append("svg").attr("viewBox", `0 0 ${W} ${H}`).attr("width", "100%").attr("role", "img").attr("aria-label", "อัตราตอบถูกตามประเภทคำถาม");
  svg.append("g").attr("class", "grid").selectAll("line").data([0.25, 0.5, 0.75, 1]).join("line").attr("x1", d => x(d)).attr("x2", d => x(d)).attr("y1", m.t).attr("y2", H - m.b);
  svg.append("g").selectAll("text").data([0, 0.5, 1]).join("text").attr("x", d => x(d)).attr("y", H - 6).attr("text-anchor", "middle").text(d => d * 100 + "%");
  const tip = tipper(host.parentElement);
  const g = svg.append("g").selectAll("g").data(data).join("g").attr("transform", (d, i) => `translate(0,${m.t + i * (bh + gap)})`);
  g.append("text").attr("x", m.l - 10).attr("y", bh / 2 + 4).attr("text-anchor", "end").text(d => d.label);
  g.append("rect").attr("x", m.l).attr("y", 0).attr("height", bh).attr("rx", 3).attr("width", d => Math.max(2, x(d.accuracy) - m.l))
    .attr("fill", d => css(d.hop === "multi" ? "--multi" : "--syn"));
  g.append("text").attr("x", d => x(d.accuracy) + 6).attr("y", bh / 2 + 4).style("fill", css("--ink")).text(d => `${pct(d.accuracy, 0)}  (n=${d.n})`);
  g.append("rect").attr("x", 0).attr("y", -gap / 2).attr("width", W).attr("height", bh + gap).attr("fill", "transparent")
    .on("mousemove", (ev, d) => { const r = host.parentElement.getBoundingClientRect();
      tip.show(`<b>${esc(d.label)}</b> · ${d.hop}-hop<br>ตอบถูกครบ ${pct(d.accuracy)} จาก ${d.n} ข้อ<br>คะแนนข้อเท็จจริงเฉลี่ย ${pct(d.fact_score)}<br>ดึงหลักฐานครบ ${pct(d.retrieval_all_hit)}`, ev.clientX - r.left, ev.clientY - r.top); })
    .on("mouseleave", () => tip.hide());
}

(function () {
  const bh = M.synthetic.by_hop, man = M.manual;
  $("#botmode").textContent = `${String(M.chatbot_mode).startsWith("http:") ? "แชทบอทภายนอกที่ทดสอบผ่าน HTTP: " + M.chatbot_mode : "chatbot ต้นแบบ: BM25 retriever + ตัวตอบแบบ " + (M.chatbot_mode === "extractive" ? "extractive (เลือกข้อความจากเอกสาร)" : M.chatbot_mode)} · ${M.judge && M.judge !== "key facts" ? "ตัดสินถูก/ผิดด้วย LLM-as-judge (" + M.judge + ")" : "ตัดสินถูก/ผิดจากข้อเท็จจริงสำคัญ (key facts) ที่ต้องปรากฏในคำตอบ"}`;
  const lo = (set, k) => set && set.lexical_overlap && set.lexical_overlap[k] ? pct(set.lexical_overlap[k].mean, 0) : "–";
  let h = `<tr><th>ชุด / ระดับ</th><th class="num">n</th><th class="num">ตอบถูก</th><th class="num">ดึงหลักฐานครบ</th><th class="num" title="สัดส่วนคำในคำถามที่พบในข้อความหลักฐาน">คำซ้ำกับเอกสาร</th></tr>`;
  for (const k of ["single", "multi"]) if (bh[k]) h += `<tr><td>สังเคราะห์ · ${k}-hop</td><td class="num">${bh[k].n}</td><td class="num">${pct(bh[k].accuracy)}</td><td class="num">${pct(bh[k].retrieval_all_hit)}</td><td class="num">${lo(M.synthetic, k)}</td></tr>`;
  if (man) for (const k of ["single", "multi"]) if (man.by_hop[k]) h += `<tr><td>เขียนเอง · ${k}-hop</td><td class="num">${man.by_hop[k].n}</td><td class="num">${pct(man.by_hop[k].accuracy)}</td><td class="num">${pct(man.by_hop[k].retrieval_all_hit)}</td><td class="num">${lo(man, k)}</td></tr>`;
  const P = M.persona;
  if (P) {
    h += `<tr><td>รายบุคคล (persona)</td><td class="num">${P.overall.n}</td><td class="num">${pct(P.overall.accuracy)}</td><td class="num">–</td><td class="num">–</td></tr>`;
    const weak = Object.entries(P.by_template).filter(([, v]) => v.accuracy < 1).sort((a, b) => a[1].accuracy - b[1].accuracy);
    h += `<tr><td colspan="5" class="small muted">คำถามรายบุคคลสร้างจาก KG + ข้อมูลพนักงานจำลอง (ground truth คำนวณเองโดยไม่พึ่งแชทบอท)` +
      (weak.length ? ` · ตอบผิดมากสุด: ${weak.slice(0, 6).map(([k, v]) => `${esc(k)} ${pct(v.accuracy)} (n=${v.n})`).join(", ")}` : " · ตอบถูกทุกเทมเพลต") + `</td></tr>`;
  }
  $("#hoptable").innerHTML = h;
  const s = bh.single, mu = bh.multi;
  $("#hopnote").innerHTML = s && mu ? `chatbot ตอบคำถาม multi-hop ถูกเพียง <b>${pct(mu.accuracy)}</b> เทียบกับ <b>${pct(s.accuracy)}</b> ใน single-hop สอดคล้องกับข้อมูล Thumb-Down ที่ว่า multi-hop ได้คะแนนแย่สุด ชุดเขียนเองมี multi-hop เพียง ${man && man.composition.by_hop.multi || 0} ข้อ จึงมองไม่เห็นจุดอ่อนนี้` +
    (man && man.overall.accuracy < s.accuracy - 0.15 ? `<br><br>ชุดเขียนเองใช้ภาษาพูด (เช่น “ลาพักร้อน”, “โอที”) chatbot จึงตอบถูก ${pct(man.overall.accuracy)} — คำในคำถาม single-hop สังเคราะห์พบในข้อความต้นฉบับ ${lo(M.synthetic, "single")} เทียบกับ ${lo(man, "single")} ของชุดเขียนเอง ชี้ว่าคำถามแบบเทมเพลตยังใกล้ถ้อยคำในเอกสารเกินไป ควรใช้โหมด LLM rephrase เพื่อทดสอบเรื่องคำพ้องความหมาย` : "") : "";
})();

// ---------- KG explorer
const TYPE = {BENEFIT: ["สิทธิ/สวัสดิการ", "--node-benefit"], GROUP: ["กลุ่มพนักงาน", "--node-group"], DOCUMENT: ["เอกสารประกอบ", "--node-doc"],
  AUTHORITY: ["ผู้อนุมัติ/หน่วยงาน", "--node-auth"], CONCEPT: ["อื่น ๆ (ฐานคำนวณ, เงื่อนไข, ช่องทาง)", "--node-other"]};
const tkey = t => TYPE[t] ? t : "CONCEPT";
$("#kglegend").innerHTML = Object.values(TYPE).map(([l, c]) => `<span><i class="sq" style="background:var(${c});border-radius:50%"></i>${l}</span>`).join("") + `<span class="muted">ขนาดโหนด = จำนวนข้อที่กล่าวถึง</span>`;
let kgSel = null, kgCat = "all", kgSim = null;
function kgSide(n) {
  const side = $("#kgside");
  if (!n) { side.innerHTML = `<h3>เลือกโหนดในกราฟ</h3><p class="small muted">โหนดที่เชื่อมหลายเอกสาร (เช่น ใบรับรองแพทย์ ผู้จัดการฝ่าย อัตราค่าจ้างรายชั่วโมง) คือจุดที่ระบบใช้สร้างคำถาม multi-hop</p>`; return; }
  const cl = D.graph.ent_clauses[n.id] || [], qs = D.graph.ent_questions[n.id] || [];
  const byId = Object.fromEntries(D.rows.map(r => [r.qid, r]));
  side.innerHTML = `<div class="eyebrow">${esc(TYPE[tkey(n.type)][0])}</div><h3>${esc(n.label)}</h3>
    <div class="small muted">ถูกกล่าวถึงใน ${cl.length} ข้อ จาก ${n.docs} เอกสาร · ใช้ในคำถาม ${qs.length} ข้อ</div>
    <div>${cl.slice(0, 12).map(c => `<div class="clause"><span class="ref">${esc(c)} · ${esc(D.docs[D.clauses[c].doc].title)}</span>${esc(D.clauses[c].t)}</div>`).join("")}</div>
    ${qs.length ? `<h3>คำถามที่ใช้ข้อความเหล่านี้</h3><div>${qs.slice(0, 8).map(q => `<div class="clause"><span class="ref">${q} · ${byId[q].hop}-hop</span>${esc(byId[q].q)}</div>`).join("")}</div>` : ""}`;
}
function drawKG() {
  const host = $("#kgcanvas"); host.innerHTML = ""; if (kgSim) kgSim.stop();
  const W = host.clientWidth || 700, H = host.clientHeight || 560;
  let nodes = D.graph.nodes.filter(n => kgCat === "all" || n.cats.includes(kgCat)).map(n => ({...n}));
  const ids = new Set(nodes.map(n => n.id));
  const links = D.graph.links.filter(l => ids.has(l.source) && ids.has(l.target)).map(l => ({...l}));
  const svg = d3.select(host).append("svg").attr("viewBox", `0 0 ${W} ${H}`).attr("role", "img").attr("aria-label", "Knowledge Graph");
  const root = svg.append("g");
  svg.call(d3.zoom().scaleExtent([0.4, 4]).on("zoom", ev => root.attr("transform", ev.transform)));
  const r = n => 4 + Math.sqrt(n.n) * 2.2;
  const link = root.append("g").attr("stroke", css("--rule")).selectAll("line").data(links).join("line").attr("stroke-width", l => Math.min(3, 0.8 + l.n * 0.3));
  const node = root.append("g").selectAll("g").data(nodes).join("g").style("cursor", "pointer");
  node.append("circle").attr("r", r).attr("fill", n => css(TYPE[tkey(n.type)][1])).attr("stroke", css("--panel")).attr("stroke-width", 1.5);
  const top = new Set(nodes.slice().sort((a, b) => b.n - a.n).slice(0, kgCat === "all" ? 12 : 10).map(n => n.id));
  const showLab = n => top.has(n.id);
  const label = node.append("text").text(n => n.label).attr("x", n => r(n) + 3).attr("y", 4).style("font-size", "11px")
    .style("fill", css("--ink")).style("paint-order", "stroke").style("stroke", css("--panel")).style("stroke-width", "3px")
    .attr("display", n => showLab(n) ? null : "none");
  node.append("title").text(n => `${n.label} (${n.n} ข้อ, ${n.docs} เอกสาร)`);
  function highlight(sel) {
    const nb = new Set(); if (sel) { nb.add(sel.id); links.forEach(l => { if (l.source.id === sel.id) nb.add(l.target.id); if (l.target.id === sel.id) nb.add(l.source.id); }); }
    node.attr("opacity", n => !sel || nb.has(n.id) ? 1 : 0.18);
    label.attr("display", n => (sel ? nb.has(n.id) : showLab(n)) ? null : "none");
    link.attr("stroke", l => sel && (l.source.id === sel.id || l.target.id === sel.id) ? css("--accent") : css("--rule"))
        .attr("opacity", l => !sel || l.source.id === sel.id || l.target.id === sel.id ? 1 : 0.15);
  }
  node.on("click", (ev, n) => { kgSel = n; highlight(n); kgSide(n); ev.stopPropagation(); });
  svg.on("click", () => { kgSel = null; highlight(null); kgSide(null); });
  node.call(d3.drag().on("start", (ev, d) => { if (!ev.active) kgSim.alphaTarget(0.2).restart(); d.fx = d.x; d.fy = d.y; })
    .on("drag", (ev, d) => { d.fx = ev.x; d.fy = ev.y; }).on("end", (ev, d) => { if (!ev.active) kgSim.alphaTarget(0); d.fx = null; d.fy = null; }));
  kgSim = d3.forceSimulation(nodes).force("link", d3.forceLink(links).id(d => d.id).distance(46).strength(0.35))
    .force("charge", d3.forceManyBody().strength(-120)).force("center", d3.forceCenter(W / 2, H / 2))
    .force("collide", d3.forceCollide().radius(n => r(n) + 5)).force("x", d3.forceX(W / 2).strength(0.06)).force("y", d3.forceY(H / 2).strength(0.09))
    .on("tick", () => { nodes.forEach(n => { n.x = Math.max(14, Math.min(W - 14, n.x)); n.y = Math.max(14, Math.min(H - 14, n.y)); });
      link.attr("x1", l => l.source.x).attr("y1", l => l.source.y).attr("x2", l => l.target.x).attr("y2", l => l.target.y);
      node.attr("transform", n => `translate(${n.x},${n.y})`); });
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (reduce) { kgSim.stop(); for (let i = 0; i < 300; i++) kgSim.tick(); kgSim.on("tick")(); }
  drawKG.select = q => { const n = nodes.find(n => n.label.includes(q)); if (n) { kgSel = n; highlight(n); kgSide(n); } };
  kgSide(null);
}
document.querySelectorAll("[data-kgcat]").forEach(b => b.addEventListener("click", () => {
  kgCat = b.dataset.kgcat; document.querySelectorAll("[data-kgcat]").forEach(x => x.setAttribute("aria-pressed", x === b ? "true" : "false")); drawKG();
}));
$("#kgsearch").addEventListener("input", e => { const q = e.target.value.trim(); if (q && drawKG.select) drawKG.select(q); });

// ---------- test set browser
const types = [...new Set(D.rows.map(r => r.t))];
$("#ftype").innerHTML += types.map(t => `<option value="${t}">${esc(D.qtype_th[t] || t)}</option>`).join("");
let shown = 25;
function renderQ() {
  const s = $("#qsearch").value.trim(), c = $("#fcat").value, h = $("#fhop").value, t = $("#ftype").value, o = $("#fok").value;
  const rows = D.rows.filter(r => (!c || r.cat === c) && (!h || r.hop === h) && (!t || r.t === t) && (!o || String(+!!r.ok) === o) && (!s || (r.q + r.a).includes(s)));
  $("#qcount").textContent = `แสดง ${Math.min(shown, rows.length)} จาก ${rows.length} ข้อ`;
  $("#qlist").innerHTML = rows.slice(0, shown).map(r => `<div class="q"><div class="id">${r.qid}</div><div class="body">
      <div class="qt">${esc(r.q)}</div>
      <div class="tags"><span>${CAT[r.cat]}</span>·<span>${r.hop}-hop</span>·<span>${esc(D.qtype_th[r.t] || r.t)}</span>·<span>หลักฐาน ${r.ev.length} ข้อ</span></div>
      <details><summary>คำตอบอ้างอิง หลักฐาน และคำตอบ chatbot</summary><div>
        <div><b>คำตอบอ้างอิง:</b> ${esc(r.a)}</div>
        ${r.ev.map(c => `<div class="clause"><span class="ref">${esc(c)} · ${esc(D.docs[D.clauses[c].doc].title)}</span>${esc(D.clauses[c].t)}</div>`).join("")}
        ${r.tpl && r.tpl !== r.q ? `<div><b>คำถามต้นแบบจากการเดินกราฟ:</b> ${esc(r.tpl)}</div>` : ""}
        <div><b>chatbot ตอบ:</b> ${esc(r.bot)}</div></div></details></div>
      <div>${r.ok == null ? "" : r.ok ? '<span class="chip good">ตอบถูก</span>' : '<span class="chip bad">ตอบผิด/ไม่ครบ</span>'}</div></div>`).join("");
  $("#qmore").hidden = rows.length <= shown;
}
["#qsearch", "#fcat", "#fhop", "#ftype", "#fok"].forEach(s => $(s).addEventListener("input", () => { shown = 25; renderQ(); }));
$("#qmore").addEventListener("click", () => { shown += 50; renderQ(); });

// ---------- responsible AI
(function () {
  const kp = M.kappa;
  let h = `<h3>Cohen's kappa ระหว่างผู้เชี่ยวชาญ 2 คน</h3>`;
  if (!kp) h += `<p class="small">ระบบสุ่มคำถาม ${M.time.review_sample_size} ข้อ (แบบแบ่งชั้นตามหมวดและระดับ) ไว้ในไฟล์ <span class="mono">outputs/annotation/expert_review_sheet.xlsx</span> ให้ทีม HR/QA 2 คนให้คะแนนแยกกัน 4 เกณฑ์ แล้วรัน <span class="mono">python -m grapheval kappa --file …</span> ผลจะขึ้นที่นี่</p><p class="small muted">โครงงานรอบนี้ไม่ได้จัดรอบให้ผู้เชี่ยวชาญให้คะแนน ค่า κ จึงว่าง ระบบไม่สร้างคะแนนผู้เชี่ยวชาญขึ้นเอง</p>`;
  else {
    const ci = e => e.kappa_ci95 ? ` <span class="muted small">(${e.kappa_ci95[0].toFixed(2)}–${e.kappa_ci95[1].toFixed(2)})</span>` : "";
    h += (kp.stale ? `<p class="note">ผลนี้มาจากชีตของชุดทดสอบรุ่นก่อน คำถามที่ผู้เชี่ยวชาญตรวจเปลี่ยนไปแล้ว ให้ส่งชีตใหม่ให้ตรวจก่อนสรุปผล</p>` : "") +
      `<div class="scroll"><table><tr><th>เกณฑ์</th><th class="num">n</th><th class="num">κ (95% CI)</th><th class="num">PABAK</th><th class="num">AC1</th><th class="num">เห็นตรงกัน</th><th>ระดับ (κ)</th></tr>` +
      Object.entries(kp.criteria).map(([c, e]) => `<tr><td>${c}</td><td class="num">${e.n_rated}</td><td class="num">${e.kappa ?? "–"}${ci(e)}</td><td class="num">${e.pabak ?? "–"}</td><td class="num">${e.gwet_ac1 ?? "–"}</td><td class="num">${pct(e.percent_agreement, 0)}</td><td>${e.interpretation}</td></tr>`).join("") +
      `</table></div><p class="small">อนุมัติโดยทั้งสองคน ${pct(kp.approval_rate_both)}` +
      (kp.review_time ? ` · เวลาตรวจจริงเฉลี่ย ${kp.review_time.minutes_per_question} นาที/ข้อ` : "") + `</p>` +
      `<p class="small muted">ถ้าคำถามเกือบทุกข้อผ่าน κ อาจต่ำทั้งที่ผู้ประเมินเห็นตรงกันเกือบหมด (kappa paradox) จึงแสดง PABAK และ Gwet's AC1 ประกอบ</p>`;
    const lr = kp.llm_review;
    if (lr) h += `<h3>LLM ตรวจเบื้องต้น เทียบกับผู้เชี่ยวชาญ</h3><div class="scroll"><table><tr><th>เกณฑ์</th><th class="num">n</th><th class="num">κ เทียบข้อที่ A และ B เห็นตรงกัน</th><th class="num">เห็นตรงกัน</th></tr>` +
      Object.entries(lr.criteria).map(([c, e]) => `<tr><td>${c}</td><td class="num">${e.n}</td><td class="num">${e.kappa_vs_consensus ?? "–"}</td><td class="num">${pct(e.agreement_vs_consensus, 0)}</td></tr>`).join("") + `</table></div>`;
  }
  $("#kappabox").innerHTML = h;
  const p = M.pdpa || {};
  $("#pdpabox").innerHTML = `<h3>ตรวจข้อมูลส่วนบุคคล (PDPA) ก่อนนำเข้า</h3>
    <div class="scroll"><table><tr><th>ระดับ</th><th class="num">พบ</th><th>การจัดการ</th></tr>
    <tr><td>สูง (เลขบัตรประชาชน ชื่อบุคคล เลขบัญชี)</td><td class="num">${p.high ?? 0}</td><td>${p.high ? '<span class="chip bad">หยุดระบบ</span>' : '<span class="chip good">ไม่พบ</span>'}</td></tr>
    <tr><td>กลาง (เบอร์มือถือ อีเมลส่วนตัว)</td><td class="num">${p.medium ?? 0}</td><td>แจ้งเตือน</td></tr>
    <tr><td>ต่ำ (เบอร์/อีเมลหน่วยงาน)</td><td class="num">${p.low ?? 0}</td><td>บันทึกไว้</td></tr></table></div>
    <p class="small muted">ใช้เอกสารจำลองเท่านั้น ไม่มีข้อมูลพนักงานจริง · โควตาคำถามต่อหมวดเท่ากันเพื่อลดอคติ</p>`;
  $("#auditlog").innerHTML = (D.audit || []).slice().reverse().map(e => `<div>${esc(e.ts)}  ${esc(e.event).padEnd(26, " ")}  ${esc(e.actor)}  ${esc(Object.entries(e).filter(([k]) => !["ts", "event", "actor"].includes(k)).map(([k, v]) => k + "=" + (typeof v === "object" ? JSON.stringify(v) : v)).join("  "))}</div>`).join("");
})();

// ---------- method & limitations
(function () {
  const t = M.time, c = M.coverage;
  const measured = t.assumptions.review_minutes_source === "measured";
  const items = [
    ["เวลา (วัตถุประสงค์ 3)", `เวลารวม = เวลาประมวลผล ${t.generation_seconds} วินาที + เวลาผู้เชี่ยวชาญตรวจ ${t.review_sample_size} ข้อ × ${t.assumptions.review_minutes_per_question} นาที = ${t.total_hours} ชม. เทียบกับการเขียนเอง ${t.manual_baseline_hours} ชม. (~4 วันทำงาน ตามข้อเสนอ) ` +
      (measured ? `เวลาตรวจต่อข้อวัดจริงจากที่ผู้เชี่ยวชาญกรอกในชีต ส่วนเวลาเขียนเองยังเป็นค่าจากข้อเสนอที่ปรับได้ใน config.toml`
                : `ทั้งสองค่าเป็นสมมติฐานที่ปรับได้ใน config.toml เมื่อผู้เชี่ยวชาญกรอกเวลาที่ใช้ในชีต “ผู้ประเมิน” ระบบจะใช้เวลาตรวจจริงแทน`)],
    ["เทียบที่ขนาดเท่ากัน", `รายงาน 2 แบบ: ให้ระบบเลือก ${c.manual ? c.manual.n_questions : "N"} ข้อเองด้วยวิธีเดียวกับชุดหลัก (วัดความสามารถของการเลือกคำถาม) และสุ่ม ${c.manual ? c.manual.n_questions : "N"} ข้อจากชุดหลักซ้ำ ${c.draws} รอบ (วัดว่าคำถามแต่ละข้อครอบคลุมเฉลี่ยเท่าไร)`],
    ["ความใกล้ถ้อยคำเอกสาร", `สัดส่วนคำในคำถาม (หลังตัดคำและตัดคำทั่วไป) ที่พบในข้อความหลักฐาน ยิ่งสูง chatbot ที่ค้นด้วยคำยิ่งตอบง่าย ใช้ดูว่าคำถามสังเคราะห์ใกล้คำถามจริงแค่ไหนเมื่อเทียบกับชุดเขียนเอง`],
    ["การตีความ kappa", `ใช้ Cohen's κ ของเกณฑ์ “ใช้งานได้” เป็นเกณฑ์ผ่านตามข้อเสนอ และแสดงช่วงความเชื่อมั่น 95% (bootstrap), PABAK และ Gwet's AC1 ประกอบ เพราะเมื่อคำถามเกือบทุกข้อผ่าน κ อาจต่ำแม้ผู้ประเมินเห็นตรงกันเกือบทุกข้อ`],
    ["ชุดเขียนเอง (baseline)", `ชุด ${M.coverage.manual ? M.coverage.manual.n_questions : 0} ข้อใน data/manual_testset.jsonl เขียนจำลองแบบที่ทีม HR มักเขียนจาก FAQ เพื่อให้รันเปรียบเทียบได้ ควรแทนด้วยชุดจริงของทีมก่อนสรุปผล`],
    ["การตัดสินคำตอบ", `โหมด offline ตัดสินจาก key facts (ตัวเลข/เอกสาร/ผู้อนุมัติ) ที่ต้องปรากฏในคำตอบ และสำหรับคำถามมีสิทธิ์หรือไม่ ดูว่า chatbot เลือกข้อความต้นฉบับถูกข้อหรือไม่ เมื่อใช้ LLM จะใช้ LLM-as-judge เพิ่ม`],
    ["ความเป็นธรรมชาติของภาษา", `โหมด offline สร้างคำถามด้วยเทมเพลตภาษาไทย (แทนคำตอบด้วยคำแสดงคำถาม เช่น “กี่วัน” “ใคร”) และสุ่มคำพ้องแบบภาษาพูด เมื่อใช้ LLM ระบบจะเกลาถ้อยคำโดยยังผูกกับข้อเท็จจริงเดิม`],
    ["ขนาดคลังเอกสาร", `คลังจำลองมี ${M.corpus.documents} เอกสาร ${M.corpus.sections} หัวข้อ เล็กกว่าเอกสารจริง (~200 หน้า) ความครอบคลุมของชุดเขียนเองในคลังจริงอาจต่ำกว่านี้`]];
  $("#methodtext").innerHTML = items.map(([k, v]) => `<p><b>${k}.</b> ${v}</p>`).join("");
  $("#foot").innerHTML = `GraphEval-TH v${esc(D.version)} · รายงานสร้างอัตโนมัติจาก <span class="mono">python -m grapheval run</span> · sha256 ชุดทดสอบ <span class="mono">${esc((D.manifest.sha256 || "").slice(0, 16))}…</span>`;
})();

function drawAll() { drawCoverage(); drawAccuracy(); }
if (window.d3) { drawAll(); drawKG(); } else { $("#covchart").textContent = "โหลดไลบรารีกราฟไม่ได้ (ต้องต่ออินเทอร์เน็ต)"; }
renderQ();
let rt; window.addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(() => window.d3 && drawAll(), 150); });
window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { if (window.d3) { drawAll(); drawKG(); } });
new MutationObserver(() => { if (window.d3) { drawAll(); drawKG(); } }).observe(document.documentElement, {attributes: true, attributeFilter: ["data-theme"]});
</script>
"""
