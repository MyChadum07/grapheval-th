"""ที่เก็บข้อมูลของบอท: ข้อมูลจำลองใน data/company + ใบลาที่ยื่นระหว่างสาธิต (data/company/runtime/state.json)."""
from __future__ import annotations

import datetime as dt
import json
import re
import threading
from pathlib import Path

from grapheval.thai import normalize
from hrbot import COMPANY_DIR
from hrbot.rules import Record

AMBIGUOUS_NICKS = {"สาย", "ชัย", "เอก", "ตรี", "นาจ", "ศุภ"}  # ชื่อเล่นที่ขึ้นต้นคำอื่นได้ (สายไหม, ชัยชนะ)


def _distinct_nick(n: str) -> bool:
    return len(n) >= 3 and n not in AMBIGUOUS_NICKS


COMMON_WORD_NAMES = {"อำนาจ", "บุญมี", "มาลี", "ชาตรี", "วีระ", "สมหมาย"}  # ชื่อที่เป็นคำทั่วไปด้วย ต้องมีคำนำหน้า


class HRStore:
    def __init__(self, company_dir: Path | str = COMPANY_DIR, runtime_dir: Path | str | None = None):
        self.dir = Path(company_dir)
        self.company = json.loads((self.dir / "company.json").read_text(encoding="utf-8"))
        emps = json.loads((self.dir / "employees.json").read_text(encoding="utf-8"))
        self.employees = {e["emp_id"]: e for e in emps}
        self.base = [Record.from_json(r) for r in json.loads((self.dir / "leave_records.json").read_text(encoding="utf-8"))]
        self.runtime = Path(runtime_dir) if runtime_dir else self.dir / "runtime"
        self.lock = threading.RLock()
        self.state = self._load_state()

    # ---------------------------------------------------------------- state
    @property
    def state_path(self) -> Path:
        return self.runtime / "state.json"

    def _load_state(self) -> dict:
        try:
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return {"requests": [], "decisions": {}}

    def _save(self) -> None:
        self.runtime.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.state_path)

    def reset(self) -> None:
        with self.lock:
            self.state = {"requests": [], "decisions": {}}
            if self.state_path.exists():
                self.state_path.unlink()

    @property
    def today(self) -> dt.date:
        return dt.date.fromisoformat(self.company["today"])

    def records(self) -> list[Record]:
        with self.lock:
            out = []
            for r in [*self.base, *(Record.from_json(x) for x in self.state["requests"])]:
                dec = self.state["decisions"].get(r.id)
                if dec:
                    r.status, r.decided = dec["status"], dt.date.fromisoformat(dec["decided"])
                    r.reason = dec.get("reason", r.reason)
                out.append(r)
            return out

    def record(self, rid: str) -> Record | None:
        return next((r for r in self.records() if r.id == rid), None)

    # ---------------------------------------------------------------- changes
    def create_request(self, emp_id: str, typ: str, start: dt.date, end: dt.date, half: str | None,
                       approver_id: str | None, reason: str = "") -> Record:
        with self.lock:
            n = len(self.state["requests"]) + 1
            r = Record(id=f"REQ-{n:03d}", emp_id=emp_id, type=typ, start=start, end=end, status="pending", half=half,
                       approver_id=approver_id, submitted=self.today, reason=reason)
            self.state["requests"].append(r.to_json())
            self._save()
            return r

    def decide(self, rid: str, status: str, reason: str = "") -> Record:
        with self.lock:
            self.state["decisions"][rid] = {"status": status, "decided": self.today.isoformat(), "reason": reason}
            self._save()
            return self.record(rid)

    def company_holiday_name(self, d: dt.date) -> str:
        return next((h["name"] for h in self.company["holidays"] if h["date"] == d.isoformat()), "วันหยุด")

    # ---------------------------------------------------------------- people
    def display(self, emp: dict, full: bool = False) -> str:
        name = f"คุณ{emp['first_name']}" + (f" {emp['last_name']}" if full else "")
        return name

    def mentioned(self, text: str, exclude: str | None = None) -> list[dict]:
        """พนักงานคนอื่นที่ถูกเอ่ยถึงในคำถาม (ชื่อจริง, ชื่อเล่นที่มีคำนำหน้า, หรือรหัส E01)."""
        t = normalize(text)
        found = []
        for e in self.employees.values():
            if e["emp_id"] == exclude:
                continue
            pre = r"(?:คุณ|พี่|น้อง|หัวหน้า|นาย|นาง|น\.ส\.)\s*"
            first = re.escape(e["first_name"])
            pats = [rf"\b{e['emp_id']}\b", rf"{pre}{re.escape(e['nickname'])}" + ("" if _distinct_nick(e["nickname"]) else r"(?![ก-๙])"),
                    rf"{pre}{first}" if e["first_name"] in COMMON_WORD_NAMES else first]
            if any(re.search(p, t) for p in pats):
                found.append(e)
        return found
