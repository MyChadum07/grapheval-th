"""GraphEval-TH live service (default http://127.0.0.1:8100) — the "connected" mode of the HR chatbot demo.

  GET  /api/health                 สถานะ + ขนาดชุดทดสอบ
  GET  /api/summary                สรุปชุดทดสอบ + ผลการยิงทดสอบครั้งล่าสุด
  POST /api/check                  ตรวจคำตอบเดียว {question, answer, emp_id, selected_clauses}
  POST /api/run                    ยิงชุดทดสอบใส่บอท {target?, groups?, limit?} -> {run_id}
  GET  /api/run/<id>               ความคืบหน้า/ผลของการยิงทดสอบ
  GET  /api/testset?group=&emp=    รายการคำถามในชุดทดสอบ
  GET  /report/                    รายงาน HTML ของ outputs/company

The service never imports the chatbot: it talks to it over HTTP (grapheval.target) and computes
personal ground truth from the KG + HR data (grapheval.persona).
"""
from __future__ import annotations

import datetime as dt
import json
import re
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from grapheval import ontology
from grapheval.config import out_dir
from grapheval.corpus import load_corpus
from grapheval.evaluate import load_jsonl, score_answer
from grapheval.extract import extract_offline, find_quantities, load_facts
from grapheval.persona import PersonaGenerator, PolicyKB, live_item, load_company, to_rows
from grapheval.target import TargetBot, TargetUnavailable
from grapheval.thai import contains_fact, normalize, tokenize

GROUP_TH = {"single": "single-hop", "multi": "multi-hop", "persona": "รายบุคคล"}


def _digits(s: str) -> set[str]:
    return set(re.findall(r"\d+", normalize(s).replace(",", "")))


class GraphEvalService:
    def __init__(self, cfg: dict, target_url: str = "http://127.0.0.1:8000/api/chat", build_if_missing: bool = True):
        self.cfg = cfg
        self.target_url = target_url
        ontology.configure(cfg)
        ts = out_dir(cfg, "testset") / "synthetic_testset.jsonl"
        if not ts.exists() and build_if_missing:
            print("GraphEval-TH: ยังไม่มีชุดทดสอบของบริษัทนี้ กำลังสร้าง (offline ไม่ใช้ LLM)...", flush=True)
            from grapheval.pipeline import run_all
            c2 = json.loads(json.dumps(cfg))
            c2["llm"]["backend"], c2["llm"]["provider"] = "offline", ""
            c2["target"]["url"] = target_url if TargetBot(target_url, timeout=5).ping() else ""
            run_all(c2)
        self.corpus = load_corpus(cfg["paths"]["docs_dir"])
        fp = out_dir(cfg, "kg") / "clause_facts.jsonl"
        self.facts = load_facts(fp) if fp.exists() else extract_offline(self.corpus)
        self.kb = PolicyKB(self.facts, self.corpus)
        self.policy = [dict(it, _src="synthetic") for it in load_jsonl(ts)] if ts.exists() else []
        mp = Path(cfg["paths"]["manual_testset"])
        self.manual = [dict(it, _src="manual") for it in load_jsonl(mp)] if mp.exists() else []
        self._tok = [set(tokenize(it["question"])) for it in self.policy + self.manual]
        self.runs: dict[str, dict] = {}
        self.last_run: str | None = None
        self.lock = threading.Lock()

    # ------------------------------------------------------------------ data
    def company(self):
        co = load_company(self.cfg["paths"]["company_dir"], include_runtime=True)
        if self.cfg.get("persona", {}).get("today"):
            co.today = dt.date.fromisoformat(self.cfg["persona"]["today"])
        return co

    def persona_items(self) -> list[dict]:
        """Fresh personal questions from the current HR data (includes leave filed during the demo)."""
        gen = PersonaGenerator(self.kb, self.company(), seed=self.cfg["generation"]["seed"])
        return to_rows(gen.all(self.cfg.get("persona", {}).get("max_per_template", 0)), self.corpus)

    def clause(self, cid: str) -> dict:
        c = self.corpus.clauses.get(cid)
        if not c:
            return {"id": cid, "text": ""}
        return {"id": cid, "doc_title": self.corpus.docs[c.doc_id].title, "text": c.text}

    def _mentioned(self, co, question: str, me: str) -> list[str]:
        t = normalize(question)
        out = []
        for e in co.employees.values():
            if e["emp_id"] == me:
                continue
            if re.search(rf"(?:คุณ|พี่|น้อง|หัวหน้า)\s*(?:{re.escape(e['first_name'])}|{re.escape(e['nickname'])})", t) \
                    or (len(e["first_name"]) >= 5 and e["first_name"] in t and e["first_name"] not in ("อำนาจ", "บุญมี")):
                out.append(e["emp_id"])
        return out

    # ------------------------------------------------------------------ live check
    def check(self, question: str, answer: str, emp_id: str, selected_clauses: list[str] | None = None) -> dict:
        out = {"answer": answer, "retrieved": [], "selected_clauses": selected_clauses or []}
        co = self.company()
        others = self._mentioned(co, question, emp_id)
        it = live_item(self.kb, co, emp_id, question, others)
        if it is not None:
            row = to_rows([it], self.corpus)[0]
            sc = score_answer(row, out, self.corpus)
            return {"verdict": "pass" if sc["correct"] else "fail", "mode": "persona", "template": it.template,
                    "expected": it.answer, "explain": it.explain, "path": it.path,
                    "evidence": [self.clause(c) for c in row["evidence"]],
                    "facts": [{"fact": f, "ok": ok} for f, ok in zip(row["key_facts"], sc["facts_ok"])]}
        q = set(tokenize(question))
        best, bi = 0.0, -1
        dq = _digits(question)
        quant_q = re.search(r"กี่|เท่าไห?ร่|เท่าไร", question)
        yn_q = re.search(r"ไหม|มั้ย|หรือไม่|หรือเปล่า|ได้หรือ", question)
        items = self.policy + self.manual
        for i, toks in enumerate(self._tok):
            if not q or not toks:
                continue
            inter = len(q & toks)
            if inter < 2:
                continue   # one shared word ("วันหยุด") is not the same question
            sim =0.5 * inter / len(q | toks) + 0.5 * inter / len(q)
            if dq != _digits(items[i]["question"]):
                sim *= 0.6   # "อายุงาน 3 ปี" กับ "อายุงาน 5 ปี" คนละคำถาม
            qt = items[i].get("qtype")
            if quant_q and qt == "yesno":
                sim *= 0.6   # ถาม "เท่าไร" แต่ข้อสอบเป็นแบบ "ได้ไหม"
            elif yn_q and not quant_q and qt not in ("yesno", "bridge", "comparison", "aggregation"):
                sim *= 0.85
            if sim > best:
                best, bi = sim, i
        if bi >= 0 and best >= 0.55:
            item = (self.policy + self.manual)[bi]
            sc = score_answer(item, out, self.corpus)
            return {"verdict": "pass" if sc["correct"] else "fail", "mode": "policy", "qid": item["qid"],
                    "source": item["_src"], "hop": item["hop"], "similarity": round(best, 2),
                    "matched_question": item["question"], "expected": item["answer"],
                    "explain": f"เทียบกับคำถามในชุดทดสอบ {item['qid']} ({GROUP_TH.get(item['hop'], item['hop'])})",
                    "path": item.get("path", []), "evidence": [self.clause(c) for c in item["evidence"]],
                    "facts": [{"fact": f, "ok": ok} for f, ok in zip(item["key_facts"], sc["facts_ok"])]}
        # no matching test item: are the numbers in the answer backed by the clauses it cites?
        cited = [self.corpus.clauses[c].text for c in (selected_clauses or []) if c in self.corpus.clauses]
        qs = [x for x in find_quantities(answer) if not re.match(r"^\d{4}$", x["surface"].strip())]
        if not cited or not qs:
            return {"verdict": "unknown", "mode": "none",
                    "explain": "ไม่มีคำถามในชุดทดสอบที่ตรงกับคำถามนี้ และคำตอบไม่มีตัวเลขให้ตรวจกับระเบียบ"}
        missing = [x["surface"] for x in qs if not contains_fact(" ".join(cited), [x["surface"]])]
        return {"verdict": "grounded" if not missing else "ungrounded", "mode": "grounding",
                "explain": ("ตัวเลขในคำตอบตรงกับข้อระเบียบที่อ้างอิง" if not missing else
                            f"ตัวเลขที่ไม่พบในข้อระเบียบที่อ้างอิง: {', '.join(missing[:5])}"),
                "evidence": [self.clause(c) for c in (selected_clauses or [])][:4]}

    # ------------------------------------------------------------------ batch run against the bot
    def start_run(self, target: str | None = None, groups: list[str] | None = None, limit: int = 0,
                  sample: int = 0) -> str:
        groups = groups or ["single", "multi", "persona"]
        items = [it for it in self.policy if it["hop"] in groups]
        if "persona" in groups:
            items += self.persona_items()
        if sample and sample < len(items):   # สุ่มแบบคงสัดส่วนแต่ละกลุ่ม (ใช้ตอนบอทเรียก LLM ซึ่งมีค่าใช้จ่าย)
            import random

            rng = random.Random(self.cfg["generation"]["seed"])
            by: dict[str, list] = {}
            for it in items:
                by.setdefault(it["hop"], []).append(it)
            picked = []
            for g, lst in by.items():
                picked += rng.sample(lst, min(len(lst), max(1, round(sample * len(lst) / len(items)))))
            items = picked
        if limit:
            items = items[:limit]
        rid = uuid.uuid4().hex[:8]
        run = {"id": rid, "target": target or self.target_url, "groups": groups, "n": len(items), "done": 0,
               "status": "running", "started": time.time(), "results": [], "error": None}
        with self.lock:
            self.runs[rid] = run
            self.last_run = rid
        threading.Thread(target=self._run, args=(run, items), daemon=True).start()
        return rid

    def _run(self, run: dict, items: list[dict]) -> None:
        bot = TargetBot(run["target"], self.cfg.get("target", {}).get("default_emp", "E09"), 120)
        if not bot.ping():
            run.update(status="error", error=f"แชทบอทที่ {run['target']} ไม่ตอบ")
            return

        def one(it):
            try:
                o = bot.answer(it["question"], **(it.get("context") or {}))
            except TargetUnavailable as e:
                o = {"answer": "", "retrieved": [], "selected_clauses": [], "error": str(e)}
            sc = score_answer(it, o, self.corpus)
            with self.lock:
                run["done"] += 1
            return it, o, sc

        with ThreadPoolExecutor(max_workers=8) as ex:
            for it, o, sc in ex.map(one, items):
                llm = o.get("llm") or {}
                run["results"].append({
                    "qid": it["qid"], "group": it["hop"], "template": it.get("template"), "qtype": it.get("qtype"),
                    "category": it["category"], "question": it["question"], "emp_id": (it.get("context") or {}).get("emp_id"),
                    "expected": it["answer"], "answer": o.get("answer", ""), "correct": sc["correct"],
                    "fact_score": sc["fact_score"], "explain": it.get("explain", ""), "path": it.get("path", []),
                    "evidence": it["evidence"], "error": o.get("error"),
                    # which writer answered: no "llm" field = rules mode; skipped = transactional/privacy by design
                    "bot_mode": o.get("mode", ""), "llm_used": bool(llm.get("used")) if o.get("llm") else None,
                    "llm_skipped": bool(llm.get("skipped")), "llm_guard": bool(llm.get("guard")),
                    "llm_seconds": llm.get("seconds"), "llm_model": llm.get("model")})
        run["status"] = "done"
        run["finished"] = time.time()
        run["summary"] = self.summarize(run["results"])
        p = out_dir(self.cfg, "eval") / "live_runs"
        p.mkdir(parents=True, exist_ok=True)
        (p / f"{run['id']}.json").write_text(json.dumps({k: v for k, v in run.items()}, ensure_ascii=False, indent=1),
                                            encoding="utf-8")

    @staticmethod
    def summarize(results: list[dict]) -> dict:
        def agg(rows):
            n = len(rows)
            return {"n": n, "correct": sum(r["correct"] for r in rows),
                    "accuracy": round(sum(r["correct"] for r in rows) / n, 4) if n else None}
        by_group = {g: agg([r for r in results if r["group"] == g]) for g in ("single", "multi", "persona")
                    if any(r["group"] == g for r in results)}
        tpl = {}
        for r in results:
            if r["group"] == "persona":
                tpl.setdefault(r["template"], []).append(r)
        asked = [r for r in results if r.get("llm_used") is not None and not r.get("llm_skipped")]
        secs = [r["llm_seconds"] for r in asked if r.get("llm_seconds") is not None]
        llm = {"asked": len(asked), "used": sum(r["llm_used"] for r in asked),
               "fallback": sum(not r["llm_used"] for r in asked), "guard": sum(r["llm_guard"] for r in asked),
               "skipped": sum(bool(r.get("llm_skipped")) for r in results),
               "rules_only": sum(r.get("llm_used") is None for r in results),
               "avg_llm_seconds": round(sum(secs) / len(secs), 2) if secs else None,
               "models": dict(Counter(r["llm_model"] for r in asked if r.get("llm_model"))),
               "bot_modes": dict(Counter(r.get("bot_mode", "") for r in results))}
        return {"overall": agg(results), "by_group": by_group, "by_template": {k: agg(v) for k, v in tpl.items()},
                "llm": llm}

    def run_view(self, rid: str, full: bool = True) -> dict | None:
        run = self.runs.get(rid)
        if not run:
            return None
        v = {k: run[k] for k in ("id", "target", "groups", "n", "done", "status", "error", "started")}
        if run["status"] == "done":
            v["summary"] = run["summary"]
            v["seconds"] = round(run["finished"] - run["started"], 1)
            if full:
                v["failures"] = [r for r in run["results"] if not r["correct"]]
        return v

    def summary(self) -> dict:
        from collections import Counter
        mpath = out_dir(self.cfg, "eval") / "metrics.json"
        persona = self.persona_items()
        return {"testset": {"single": sum(i["hop"] == "single" for i in self.policy),
                            "multi": sum(i["hop"] == "multi" for i in self.policy), "persona": len(persona),
                            "manual": len(self.manual),
                            "persona_templates": dict(Counter(i["template"] for i in persona))},
                "docs": len(self.corpus.docs), "clauses": len(self.corpus.clauses),
                "report": "/report/" if (out_dir(self.cfg, "report") / "index.html").exists() else None,
                "has_metrics": mpath.exists(),
                "last_run": self.run_view(self.last_run, full=False) if self.last_run else None}


# ---------------------------------------------------------------------------- HTTP
def make_handler(svc: GraphEvalService):
    class H(BaseHTTPRequestHandler):
        server_version = "GraphEvalTH/1"

        def log_message(self, fmt, *args):   # quiet
            pass

        def _send(self, code: int, obj=None, body: bytes | None = None, ctype="application/json; charset=utf-8"):
            data = body if body is not None else json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_OPTIONS(self):
            self._send(204, body=b"")

        def _json(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n).decode("utf-8") or "{}") if n else {}

        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if u.path == "/api/health":
                return self._send(200, {"ok": True, "service": "GraphEval-TH", "policy_items": len(svc.policy),
                                        "target": svc.target_url})
            if u.path == "/api/summary":
                return self._send(200, svc.summary())
            if u.path.startswith("/api/run/"):
                v = svc.run_view(u.path.rsplit("/", 1)[1], full=q.get("full", "1") == "1")
                return self._send(200 if v else 404, v or {"error": "not found"})
            if u.path == "/api/testset":
                g = q.get("group", "")
                items = svc.persona_items() if g == "persona" else [i for i in svc.policy if not g or i["hop"] == g]
                if q.get("emp"):
                    items = [i for i in items if (i.get("context") or {}).get("emp_id") == q["emp"]]
                return self._send(200, {"items": items[: int(q.get("limit", 500))]})
            if u.path in ("/report", "/report/", "/report/index.html"):
                p = out_dir(svc.cfg, "report") / "index.html"
                if p.exists():
                    return self._send(200, body=p.read_bytes(), ctype="text/html; charset=utf-8")
            return self._send(404, {"error": "not found"})

        def do_POST(self):
            u = urlparse(self.path)
            try:
                body = self._json()
            except json.JSONDecodeError:
                return self._send(400, {"error": "invalid JSON"})
            if u.path == "/api/check":
                if not body.get("question"):
                    return self._send(400, {"error": "question required"})
                return self._send(200, svc.check(body["question"], body.get("answer", ""), body.get("emp_id", ""),
                                                 body.get("selected_clauses")))
            if u.path == "/api/run":
                rid = svc.start_run(body.get("target"), body.get("groups"), int(body.get("limit") or 0),
                                    int(body.get("sample") or 0))
                return self._send(200, {"run_id": rid})
            return self._send(404, {"error": "not found"})

    return H


def serve(cfg: dict, host: str = "127.0.0.1", port: int = 8100, target_url: str = "http://127.0.0.1:8000/api/chat",
          block: bool = True):
    svc = GraphEvalService(cfg, target_url)
    httpd = ThreadingHTTPServer((host, port), make_handler(svc))
    print(f"GraphEval-TH service: http://{host}:{port}  (target {target_url})", flush=True)
    if block:
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
        return None
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd
