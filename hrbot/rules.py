"""กฎ HR ที่บอทใช้คำนวณสิทธิ์รายบุคคล (อ่านค่าตั้งจาก hr_settings ใน company.json = "ตารางตั้งค่าของระบบ HR").

ฟังก์ชันทั้งหมดรับ bugs={"tenure":bool,"calendar":bool} เพื่อจำลองบั๊กสำหรับสาธิต:
  * tenure   — คิดอายุงานจาก "ผลต่างของปี ค.ศ." แทนอายุงานจริง ณ 1 ม.ค. (ขั้นสิทธิ์ลาพักร้อนเพี้ยน)
  * calendar — นับวันลาแบบจันทร์–ศุกร์ ไม่สนวันหยุดบริษัท/ตารางกะ
ค่าเริ่มต้นปิดทั้งคู่ (บอททำงานถูกตามระเบียบ ยกเว้นเรื่องที่ยังไม่รองรับรายบุคคล)
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from hrbot.workcal import WorkCalendar

LEAVE_TYPES = {
    "annual": ("ลาพักผ่อนประจำปี", "HR-LV-03"),
    "sick": ("ลาป่วย", "HR-LV-04"),
    "business": ("ลากิจธุระ", "HR-LV-05"),
    "birthday": ("ลาวันเกิด", "HR-LV-05"),
    "marriage": ("ลาเพื่อสมรส", "HR-LV-05"),
    "funeral": ("ลาเพื่อจัดการงานศพ", "HR-LV-05"),
    "religious": ("ลาเพื่อประกอบพิธีทางศาสนา", "HR-LV-05"),
    "maternity": ("ลาคลอดบุตร", "HR-LV-06"),
    "childcare": ("ลาเพื่อดูแลบุตร", "HR-LV-06"),
    "spouse": ("ลาเพื่อช่วยเหลือคู่สมรสที่คลอดบุตร", "HR-LV-06"),
    "sterilization": ("ลาเพื่อทำหมัน", "HR-LV-04"),
    "training": ("ลาเพื่อฝึกอบรม", "HR-LV-07"),
    "military": ("ลาเพื่อรับราชการทหาร", "HR-LV-07"),
    "unpaid": ("ลาโดยไม่รับค่าจ้าง", "HR-LV-07"),
}
CALENDAR_DAY_TYPES = {"maternity", "childcare"}   # นับรวมวันหยุด (HR-LV-06#2.1, HR-LV-08#3.1)


def d(s: str | None) -> dt.date | None:
    return dt.date.fromisoformat(s) if s else None


def tenure(hire: dt.date, on: dt.date) -> tuple[int, int, int]:
    """อายุงาน (ปี, เดือน, วัน) ณ วันที่ on."""
    y, m, dd = on.year - hire.year, on.month - hire.month, on.day - hire.day
    if dd < 0:
        m -= 1
        prev_month_end = on.replace(day=1) - dt.timedelta(days=1)
        dd += prev_month_end.day
    if m < 0:
        y -= 1
        m += 12
    return y, m, dd


def fmt_tenure(t: tuple[int, int, int]) -> str:
    y, m, _ = t
    parts = ([f"{y} ปี"] if y else []) + ([f"{m} เดือน"] if m else [])
    return " ".join(parts) or "ไม่ถึง 1 เดือน"


def fmt_days(x: float) -> str:
    return f"{x:g}"


@dataclass
class Record:
    id: str
    emp_id: str
    type: str
    start: dt.date
    end: dt.date
    status: str
    half: str | None = None
    approver_id: str | None = None
    submitted: dt.date | None = None
    decided: dt.date | None = None
    reason: str = ""
    certificate: bool = False
    extra: dict = field(default_factory=dict)

    @classmethod
    def from_json(cls, r: dict) -> "Record":
        return cls(id=r["id"], emp_id=r["emp_id"], type=r["type"], start=d(r["start"]), end=d(r["end"]),
                   status=r["status"], half=r.get("half"), approver_id=r.get("approver_id"),
                   submitted=d(r.get("submitted")), decided=d(r.get("decided")), reason=r.get("reason", ""),
                   certificate=bool(r.get("certificate")), extra=r.get("extra", {}))

    def to_json(self) -> dict:
        out = {"id": self.id, "emp_id": self.emp_id, "type": self.type, "start": self.start.isoformat(),
               "end": self.end.isoformat(), "status": self.status}
        for k in ("half", "approver_id", "reason"):
            if getattr(self, k):
                out[k] = getattr(self, k)
        for k in ("submitted", "decided"):
            if getattr(self, k):
                out[k] = getattr(self, k).isoformat()
        if self.certificate:
            out["certificate"] = True
        if self.extra:
            out["extra"] = self.extra
        return out


class Rules:
    def __init__(self, company: dict, employees: dict[str, dict], bugs: dict | None = None):
        self.company, self.emps = company, employees
        self.s = company["hr_settings"]
        self.bugs = bugs if bugs is not None else {"tenure": False, "calendar": False}
        self.year = company["leave_year"]

    # ---------------------------------------------------------------- basics
    def cal(self, emp: dict) -> WorkCalendar:
        return WorkCalendar(self.company, emp, bug_calendar=self.bugs.get("calendar", False))

    def days_of(self, emp: dict, r: Record, cal: WorkCalendar | None = None) -> float:
        if r.type in CALENDAR_DAY_TYPES:
            return float((r.end - r.start).days + 1)
        return (cal or self.cal(emp)).count(r.start, r.end, r.half)

    def days_for(self, emp: dict, typ: str, a: dt.date, b: dt.date, half: str | None = None) -> float:
        if typ in CALENDAR_DAY_TYPES:
            return float((b - a).days + 1)
        return self.cal(emp).count(a, b, half)

    def probation_pass(self, emp: dict) -> dt.date:
        return d(emp["hire_date"]) + dt.timedelta(days=self.s["probation_days"])

    def passed_probation(self, emp: dict, on: dt.date) -> bool:
        return emp["employment_type"] == "permanent" and on >= self.probation_pass(emp)

    def tier(self, years: int) -> dict:
        for t in self.s["annual_tiers"]:
            if years >= t["min_years"] and (t["max_years"] is None or years < t["max_years"]):
                return t
        raise ValueError(years)

    def supervisor(self, emp: dict) -> dict | None:
        return self.emps.get(emp.get("supervisor_id") or "")

    def dept_manager(self, emp: dict) -> dict | None:
        mid = self.company["departments"][emp["department"]]["manager_id"]
        if mid == emp["emp_id"]:   # ผู้จัดการฝ่าย -> กรรมการผู้จัดการ (HR-LV-08#2.6)
            mid = self.company["departments"]["MGT"]["manager_id"]
            if mid == emp["emp_id"]:
                return None
        return self.emps.get(mid)

    def approver(self, emp: dict, leave_type: str, days: float) -> tuple[dict | None, str]:
        """(ผู้อนุมัติ, ข้ออ้างอิง)"""
        th = self.s["approval_threshold_days"]
        if leave_type in ("religious", "unpaid", "training"):
            ref = {"religious": "HR-LV-05#6.4", "unpaid": "HR-LV-07#4.2", "training": "HR-LV-07#2.3"}[leave_type]
            mgr = self.dept_manager(emp) if leave_type != "unpaid" else self.emps.get(
                self.company["departments"]["MGT"]["manager_id"])
            return mgr, ref
        if leave_type == "annual" and days > th:
            return self.dept_manager(emp), "HR-LV-03#5.3"
        sup = self.supervisor(emp)
        if sup is None:
            return None, "HR-LV-08#2.6"
        ref = {"annual": "HR-LV-03#5.2", "business": "HR-LV-05#2.3", "birthday": "HR-LV-05#3.3"}.get(leave_type, "HR-LV-08#2.5")
        return sup, ref

    # ---------------------------------------------------------------- annual leave
    def annual_entitlement(self, emp: dict, year: int | None = None) -> dict:
        year = year or self.year
        jan1 = dt.date(year, 1, 1)
        hire = d(emp["hire_date"])
        if emp["employment_type"] != "permanent":
            one_year = dt.date(hire.year + 1, hire.month, min(hire.day, 28 if hire.month == 2 else hire.day))
            if one_year <= dt.date(year, 12, 31):
                return {"days": float(self.s["annual_nonpermanent_days"]), "clause": "HR-LV-03#2.3",
                        "basis": f"{'พนักงานรายวัน' if emp['employment_type'] == 'daily' else 'พนักงานสัญญาจ้าง'}"
                                 f" ทำงานครบ 1 ปีเมื่อ {one_year.isoformat()}", "eligible_from": one_year.isoformat()}
            return {"days": 0.0, "clause": "HR-LV-03#2.3", "eligible_from": one_year.isoformat(),
                    "basis": f"ยังทำงานไม่ครบ 1 ปี (ครบ 1 ปีวันที่ {one_year.isoformat()})"}
        passed = self.probation_pass(emp)
        if passed.year == year:   # ปีที่ผ่านทดลองงาน: เดือนละ 0.5 วัน นับจากเดือนถัดไป (HR-LV-03#3.6)
            months = 12 - passed.month
            return {"days": months * self.s["annual_first_year_per_month"], "clause": "HR-LV-03#3.6",
                    "basis": f"ผ่านทดลองงานวันที่ {passed.isoformat()} ได้สิทธิ์เดือนละ "
                             f"{fmt_days(self.s['annual_first_year_per_month'])} วัน x {months} เดือน",
                    "eligible_from": passed.isoformat()}
        if passed.year > year:
            return {"days": 0.0, "clause": "HR-LV-03#2.2", "basis": "ยังอยู่ระหว่างทดลองงาน",
                    "eligible_from": passed.isoformat()}
        if self.bugs.get("tenure"):
            years = year - hire.year                                      # BUG: ผลต่างของปี
            ten = (years, 0, 0)
        else:
            ten = tenure(hire, jan1)
            years = ten[0]
        t = self.tier(years)
        return {"days": float(t["days"]), "clause": t["clause"], "tenure": ten,
                "basis": f"อายุงาน ณ 1 ม.ค. {year + 543} = {fmt_tenure(ten)}"}

    def records(self, recs: list[Record], emp_id: str, types: tuple[str, ...], statuses=("approved",),
                year: int | None = None) -> list[Record]:
        year = year or self.year
        return sorted((r for r in recs if r.emp_id == emp_id and r.type in types and r.status in statuses
                       and r.start.year == year), key=lambda r: r.start)

    def annual_balance(self, emp: dict, recs: list[Record], today: dt.date) -> dict:
        ent = self.annual_entitlement(emp)
        cal = self.cal(emp)
        expiry = dt.date(self.year, *map(int, self.s["carry_expiry"].split("-")))
        carry_in = float(emp.get("carry_over_days", 0))
        carry_left, carry_used, from_ent, used_total = carry_in, 0.0, 0.0, 0.0
        rows = []
        for r in self.records(recs, emp["emp_id"], ("annual",)):
            n = self.days_of(emp, r, cal)
            used_total += n
            w = 0.5 if r.half else 1.0
            c_this = 0.0
            for day in cal.workdays(r.start, r.end):
                if day <= expiry and carry_left > 0:   # ใช้วันลาสะสมก่อน (HR-LV-03#4.3)
                    use = min(carry_left, w)
                    carry_left -= use
                    c_this += use
            carry_used += c_this
            from_ent += n - c_this
            rows.append({"id": r.id, "start": r.start.isoformat(), "end": r.end.isoformat(), "days": n,
                         "from_carry": c_this, "taken": r.end < today})
        pending = [{"id": r.id, "start": r.start.isoformat(), "end": r.end.isoformat(), "days": self.days_of(emp, r, cal)}
                   for r in self.records(recs, emp["emp_id"], ("annual",), statuses=("pending",))]
        expired = carry_left if today > expiry else 0.0
        return {"entitlement": ent, "carry_in": carry_in, "carry_used": carry_used, "carry_expired": expired,
                "carry_left": 0.0 if today > expiry else carry_left, "carry_expiry": expiry.isoformat(),
                "used_total": used_total, "used_from_entitlement": from_ent,
                "remaining": ent["days"] - from_ent, "approved": rows, "pending": pending}

    # ---------------------------------------------------------------- other leave types
    def simple_balance(self, emp: dict, recs: list[Record], typ: str, quota: float | None) -> dict:
        cal = self.cal(emp)
        rows = [{"id": r.id, "start": r.start.isoformat(), "end": r.end.isoformat(), "days": self.days_of(emp, r, cal),
                 "certificate": r.certificate} for r in self.records(recs, emp["emp_id"], (typ,))]
        used = sum(x["days"] for x in rows)
        pending = [{"id": r.id, "start": r.start.isoformat(), "end": r.end.isoformat(), "days": self.days_of(emp, r, cal)}
                   for r in self.records(recs, emp["emp_id"], (typ,), statuses=("pending",))]
        return {"used": used, "quota": quota, "remaining": None if quota is None else max(quota - used, 0.0),
                "approved": rows, "pending": pending}

    def sick(self, emp, recs):
        return self.simple_balance(emp, recs, "sick", float(self.s["sick_paid_days"]))

    def business(self, emp, recs):
        return self.simple_balance(emp, recs, "business", float(self.s["business_days"]))

    def birthday(self, emp: dict, recs: list[Record], today: dt.date) -> dict:
        month = int(emp["birth_date"][5:7])
        used = self.records(recs, emp["emp_id"], ("birthday",))
        eligible = self.passed_probation(emp, dt.date(self.year, month, 1)) or (
            self.passed_probation(emp, today) and today.month == month)
        if emp["employment_type"] != "permanent":
            status = "not_eligible"
        elif used:
            status = "used"
        elif not eligible:
            status = "probation"
        elif month < today.month:
            status = "forfeited"
        elif month == today.month:
            status = "available_now"
        else:
            status = "upcoming"
        return {"month": month, "status": status, "used": [r.start.isoformat() for r in used]}

    def religious(self, emp: dict, recs: list[Record]) -> dict:
        used = [r for r in recs if r.emp_id == emp["emp_id"] and r.type == "religious" and r.status == "approved"]
        ten = tenure(d(emp["hire_date"]), dt.date.fromisoformat(self.company["today"]))
        return {"used": [{"start": r.start.isoformat(), "end": r.end.isoformat(),
                          "days": self.days_of(emp, r)} for r in used],
                "eligible": emp["employment_type"] == "permanent" and ten[0] >= self.s["religious_min_years"] and not used,
                "tenure": ten}

    def maternity(self, emp: dict, recs: list[Record]) -> dict | None:
        rs = [r for r in recs if r.emp_id == emp["emp_id"] and r.type == "maternity" and r.status == "approved"]
        if not rs:
            return None
        r = rs[-1]
        paid_until = r.start + dt.timedelta(days=self.s["maternity_paid_days"] - 1)
        return {"start": r.start.isoformat(), "end": r.end.isoformat(), "days": (r.end - r.start).days + 1,
                "company_paid_until": paid_until.isoformat(), "return_date": (r.end + dt.timedelta(days=1)).isoformat()}

    def spouse(self, emp: dict, recs: list[Record]) -> dict | None:
        rs = [r for r in recs if r.emp_id == emp["emp_id"] and r.type == "spouse" and r.status == "approved"]
        birth = emp.get("child_birth_date")
        if not birth:
            return None
        window_end = d(birth) + dt.timedelta(days=self.s["spouse_window_days"])
        used = sum(self.days_of(emp, r) for r in rs)
        return {"birth": birth, "window_end": window_end.isoformat(), "used": used,
                "quota": float(self.s["spouse_days"]), "records": [r.id for r in rs]}
