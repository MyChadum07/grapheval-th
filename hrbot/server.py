"""HTTP server ของแชทบอท (stdlib) — หน้า UI + API

  GET  /                       หน้าแชท
  GET  /api/config             ข้อมูลบริษัท รายชื่อผู้ใช้สาธิต URL ของ GraphEval-TH
  GET  /api/me?emp_id=E09      การ์ดข้อมูลของฉัน (วันลาคงเหลือ วันหยุด ใบลา)
  GET  /api/team?emp_id=E13    ใบลาที่รออนุมัติ + การลาของทีม
  POST /api/chat               {question, emp_id, dry_run?} -> คำตอบ + แหล่งอ้างอิง + ปุ่ม
  POST /api/leave/confirm      {draft} -> ยื่นใบลา (สถานะรออนุมัติ)
  POST /api/leave/decide       {id, emp_id, decision: approve|reject, reason?}
  POST /api/leave/cancel       {id, emp_id}
  GET/POST /api/admin/bugs     เปิด/ปิดบั๊กจำลองสำหรับสาธิต {tenure, calendar}
  POST /api/admin/reset        ล้างใบลาที่ยื่นระหว่างสาธิต
"""
from __future__ import annotations

import datetime as dt
import json
import mimetypes
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from grapheval.thaidate import fmt, fmt_range
from hrbot import ROOT, __version__
from hrbot.bot import STATUS_TH, HRBot, Reply, th_type
from hrbot.llm_writer import AnswerWriter
from hrbot.settings import load_settings
from hrbot.rules import fmt_days

STATIC = Path(__file__).resolve().parent / "static"


class App:
    def __init__(self, bot: HRBot | None = None, grapheval_url: str = "http://127.0.0.1:8100",
                 settings: dict | None = None):
        self.bot = bot or HRBot()
        self.store = self.bot.store
        self.grapheval_url = grapheval_url
        self.lock = threading.Lock()
        self.settings = settings if settings is not None else load_settings()
        if self.bot.writer is None:
            self.bot.writer = AnswerWriter(self.settings, ROOT / "outputs" / "cache" / "llm_hrbot")
        want = self.settings["llm"].get("default_mode", "rules")
        self.bot.answer_mode = "llm" if (want == "llm" and self.bot.writer.available) else "rules"

    # ------------------------------------------------------------------ read APIs
    def config(self) -> dict:
        c = self.store.company
        emps = []
        for e in self.store.employees.values():
            emps.append({"emp_id": e["emp_id"], "name": f"{e['first_name']} {e['last_name']}", "nickname": e["nickname"],
                         "position": e["position"], "department": e["department"],
                         "department_name": c["departments"][e["department"]]["name"], "roles": e["roles"],
                         "schedule": c["schedules"][e["schedule"]]["name"]})
        return {"company": c["company"], "today": c["today"], "today_th": fmt(self.store.today, weekday=True),
                "employees": emps, "grapheval_url": self.grapheval_url, "version": __version__,
                "bugs": self.bot.bugs, "default_emp": "E09", "llm": self.bot.writer.describe(),
                "answer_mode": self.bot.answer_mode}

    def me(self, emp_id: str) -> dict:
        b, emp = self.bot, self.store.employees[emp_id]
        ru, recs, today = b.rules, b.recs(), self.store.today
        a, s, bz = ru.annual_balance(emp, recs, today), ru.sick(emp, recs), ru.business(emp, recs)
        bd = ru.birthday(emp, recs, today)
        cal = ru.cal(emp)
        hol = []
        for h in self.store.company["holidays"]:
            d = dt.date.fromisoformat(h["date"])
            if d >= today and len(hol) < 4:
                sub = next((x for x, hh in cal.substitutes.items() if hh == d), None)
                hol.append({"date": h["date"], "date_th": fmt(d, weekday=True), "name": h["name"],
                            "substitute_th": fmt(sub, weekday=True) if sub else None})
        mine = sorted((x for x in recs if x.emp_id == emp_id), key=lambda x: x.start, reverse=True)
        reqs = [{"id": x.id, "type": th_type(x.type), "range": fmt_range(x.start, x.end), "status": x.status,
                 "status_th": STATUS_TH[x.status], "days": fmt_days(ru.days_of(emp, x)),
                 "cancellable": x.status in ("approved", "pending") and x.start > today} for x in mine[:12]]
        sup = self.store.employees.get(emp.get("supervisor_id") or "")
        return {
            "emp_id": emp_id, "name": f"{emp['first_name']} {emp['last_name']}", "nickname": emp["nickname"],
            "position": emp["position"], "department": self.store.company["departments"][emp["department"]]["name"],
            "schedule": self.store.company["schedules"][emp["schedule"]], "weekly_off": emp["weekly_off"],
            "shift_now": cal.shift_of(today), "supervisor": f"คุณ{sup['first_name']}" if sup else None,
            "annual": {"entitlement": a["entitlement"]["days"], "used": a["used_total"], "remaining": a["remaining"],
                       "pending": sum(x["days"] for x in a["pending"]), "basis": a["entitlement"]["basis"],
                       "carry_in": a["carry_in"], "carry_used": a["carry_used"], "carry_expired": a["carry_expired"]},
            "sick": {"used": s["used"], "quota": s["quota"]}, "business": {"used": bz["used"], "quota": bz["quota"]},
            "birthday": bd, "holidays": hol, "requests": reqs, "is_manager": "manager" in emp["roles"],
        }

    def team(self, emp_id: str) -> dict:
        b, emp = self.bot, self.store.employees[emp_id]
        recs, today = b.recs(), self.store.today
        todo = []
        for x in sorted((x for x in recs if x.status == "pending" and x.approver_id == emp_id), key=lambda x: x.start):
            e = self.store.employees[x.emp_id]
            n = b.rules.days_of(e, x)
            block, warn = b._checks(e, x.type, x.start, x.end, n, Reply("tmp"), exclude_id=x.id)
            todo.append({"id": x.id, "emp": f"คุณ{e['first_name']} {e['last_name']}", "position": e["position"],
                         "type": th_type(x.type), "range": fmt_range(x.start, x.end), "days": fmt_days(n),
                         "issues": block, "warnings": warn})
        team = b._team(emp)
        ids = {e["emp_id"] for e in team}
        week_end = today + dt.timedelta(days=14)
        upcoming = [{"emp": f"คุณ{self.store.employees[x.emp_id]['first_name']}", "type": th_type(x.type),
                     "range": fmt_range(x.start, x.end), "status_th": STATUS_TH[x.status]}
                    for x in sorted(recs, key=lambda x: x.start)
                    if x.emp_id in ids and x.status in ("approved", "pending") and x.start <= week_end and x.end >= today]
        return {"approvals": todo, "team_size": len(team), "upcoming": upcoming}

    # ------------------------------------------------------------------ write APIs
    def confirm(self, draft: dict) -> dict:
        emp = self.store.employees[draft["emp_id"]]
        a, b_ = dt.date.fromisoformat(draft["start"]), dt.date.fromisoformat(draft["end"])
        n = self.bot.rules.days_for(emp, draft["type"], a, b_, draft.get("half"))
        block, _ = self.bot._checks(emp, draft["type"], a, b_, n, Reply("tmp"))
        if block:
            return {"ok": False, "error": block[0]}
        approver, _ = self.bot.rules.approver(emp, draft["type"], n)
        r = self.store.create_request(emp["emp_id"], draft["type"], a, b_, draft.get("half"),
                                      approver["emp_id"] if approver else None)
        return {"ok": True, "id": r.id, "message": f"ส่งใบ{th_type(r.type)} {fmt_range(a, b_)} แล้ว รอ"
                                                     f"{('คุณ' + approver['first_name']) if approver else 'ฝ่าย HR'}อนุมัติ"}

    def decide(self, rid: str, emp_id: str, decision: str, reason: str = "") -> dict:
        r = self.store.record(rid)
        if not r or r.status != "pending":
            return {"ok": False, "error": "ไม่พบใบลาที่รออนุมัติ"}
        if r.approver_id != emp_id:
            return {"ok": False, "error": "คุณไม่ใช่ผู้อนุมัติของใบลานี้"}
        r = self.store.decide(rid, "approved" if decision == "approve" else "rejected", reason)
        return {"ok": True, "status": r.status, "message": f"{STATUS_TH[r.status]}: {th_type(r.type)} {fmt_range(r.start, r.end)}"}

    def cancel(self, rid: str, emp_id: str) -> dict:
        r = self.store.record(rid)
        if not r or r.emp_id != emp_id or r.status not in ("approved", "pending"):
            return {"ok": False, "error": "ยกเลิกใบลานี้ไม่ได้"}
        if r.start <= self.store.today:
            return {"ok": False, "error": "ยกเลิกได้เฉพาะใบลาที่ยังไม่ถึงวันลา"}
        self.store.decide(rid, "cancelled", "ผู้ลายกเลิกเอง")
        return {"ok": True, "message": f"ยกเลิก{th_type(r.type)} {fmt_range(r.start, r.end)} แล้ว วันลาคืนเข้าสิทธิ์"}


def make_handler(app: App):
    class H(BaseHTTPRequestHandler):
        server_version = f"hrbot/{__version__}"

        def log_message(self, fmt_, *args):
            pass

        def _send(self, code, obj=None, body: bytes | None = None, ctype="application/json; charset=utf-8"):
            data = body if body is not None else json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _json(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n).decode("utf-8") or "{}") if n else {}

        def _emp(self, q) -> str:
            e = q.get("emp_id", "E09")
            return e if e in app.store.employees else "E09"

        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if u.path in ("/", "/index.html"):
                return self._send(200, body=(STATIC / "index.html").read_bytes(), ctype="text/html; charset=utf-8")
            if u.path.startswith("/static/"):
                p = (STATIC / u.path[len("/static/"):]).resolve()
                if STATIC in p.parents and p.is_file():
                    ctype = (mimetypes.guess_type(p.name)[0] or "application/octet-stream") + "; charset=utf-8"
                    return self._send(200, body=p.read_bytes(), ctype=ctype)
                return self._send(404, {"error": "not found"})
            if u.path == "/api/health":
                return self._send(200, {"ok": True, "service": "hrbot", "version": __version__})
            if u.path == "/api/config":
                return self._send(200, app.config())
            if u.path == "/api/me":
                return self._send(200, app.me(self._emp(q)))
            if u.path == "/api/team":
                return self._send(200, app.team(self._emp(q)))
            if u.path == "/api/admin/bugs":
                return self._send(200, app.bot.bugs)
            if u.path == "/api/admin/answer_mode":
                return self._send(200, {"mode": app.bot.answer_mode, "llm": app.bot.writer.describe()})
            return self._send(404, {"error": "not found"})

        def do_POST(self):
            u = urlparse(self.path)
            try:
                b = self._json()
            except json.JSONDecodeError:
                return self._send(400, {"error": "invalid JSON"})
            if u.path == "/api/chat":
                qn = (b.get("question") or "").strip()
                if not qn:
                    return self._send(400, {"error": "question required"})
                mode = b.get("mode") if b.get("mode") in ("rules", "llm") else None
                out = app.bot.answer(qn[:1000], self._emp(b), mode=mode)
                if b.get("dry_run"):
                    out["actions"] = [a for a in out["actions"] if a["type"] == "suggest"]
                return self._send(200, out)
            if u.path == "/api/leave/confirm":
                return self._send(200, app.confirm(b["draft"]))
            if u.path == "/api/leave/decide":
                return self._send(200, app.decide(b["id"], b.get("emp_id", ""), b.get("decision", "approve"),
                                                  b.get("reason", "")))
            if u.path == "/api/leave/cancel":
                return self._send(200, app.cancel(b["id"], b.get("emp_id", "")))
            if u.path == "/api/admin/bugs":
                for k in ("tenure", "calendar"):
                    if k in b:
                        app.bot.bugs[k] = bool(b[k])
                return self._send(200, app.bot.bugs)
            if u.path == "/api/admin/answer_mode":
                m = b.get("mode")
                if m == "llm" and not app.bot.writer.available:
                    return self._send(400, {"error": app.bot.writer.error or "LLM ยังไม่พร้อม", "mode": app.bot.answer_mode})
                if m in ("rules", "llm"):
                    app.bot.answer_mode = m
                return self._send(200, {"mode": app.bot.answer_mode, "llm": app.bot.writer.describe()})
            if u.path == "/api/admin/reset":
                app.store.reset()
                for k in app.bot.bugs:
                    app.bot.bugs[k] = False
                return self._send(200, {"ok": True})
            return self._send(404, {"error": "not found"})

    return H


def serve(host: str = "127.0.0.1", port: int = 8000, grapheval_url: str = "http://127.0.0.1:8100", block: bool = True):
    app = App(grapheval_url=grapheval_url)
    httpd = ThreadingHTTPServer((host, port), make_handler(app))
    httpd.app = app
    print(f"HR chatbot: http://{host}:{port}", flush=True)
    if block:
        httpd.serve_forever()
        return None
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd
