"""Evaluate an external chatbot over HTTP (e.g. hrbot at http://127.0.0.1:8000/api/chat).

Contract: POST {"question", "emp_id", "dry_run": true} -> {"answer", "retrieved"?, "selected_clauses"?, ...}
`dry_run` tells the bot it is being tested: it must not file leave requests or change data.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request


class TargetUnavailable(RuntimeError):
    pass


class TargetBot:
    def __init__(self, url: str, default_emp: str = "", timeout: float = 30, concurrency: int = 8):
        self.url, self.default_emp, self.timeout = url, default_emp, timeout
        self.concurrency = concurrency
        self.llm = None
        self._remote_mode = ""

    @property
    def mode(self) -> str:
        return f"http:{self.url}" + (f" ({self._remote_mode})" if self._remote_mode else "")

    def ping(self) -> bool:
        try:
            self.answer("สวัสดี")
            return True
        except TargetUnavailable:
            return False

    def answer(self, question: str, emp_id: str | None = None, **_ctx) -> dict:
        body = json.dumps({"question": question, "emp_id": emp_id or self.default_emp, "dry_run": True},
                          ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.url, data=body, headers={"Content-Type": "application/json; charset=utf-8"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                out = json.loads(r.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            raise TargetUnavailable(f"เรียกแชทบอทที่ {self.url} ไม่ได้: {e}") from e
        self._remote_mode = out.get("mode", self._remote_mode)
        return {"answer": out.get("answer", ""), "retrieved": out.get("retrieved", []),
                "selected_clauses": out.get("selected_clauses", []), "intent": out.get("intent", ""),
                "mode": out.get("mode", ""), "llm": out.get("llm")}
