"""ปฏิทินทำงานของพนักงานแต่ละคน: วันหยุดประจำสัปดาห์ วันหยุดตามประเพณี และวันหยุดชดเชย (ระเบียบ HR-LV-01/02)."""
from __future__ import annotations

import datetime as dt
from functools import cached_property

ONE = dt.timedelta(days=1)


class WorkCalendar:
    """bug_calendar=True จำลองบั๊ก: นับเฉพาะจันทร์–ศุกร์ ไม่สนวันหยุดบริษัทและตารางกะ."""

    def __init__(self, company: dict, emp: dict, bug_calendar: bool = False):
        self.emp, self.bug = emp, bug_calendar
        self.holidays = {dt.date.fromisoformat(h["date"]): h for h in company["holidays"]}
        self.holiday_years = {d.year for d in self.holidays}
        self.off = set(emp["weekly_off"])

    @cached_property
    def substitutes(self) -> dict[dt.date, dt.date]:
        """วันหยุดชดเชย -> วันหยุดตามประเพณีที่ตรงกับวันหยุดประจำสัปดาห์ (ข้อ HR-LV-01#4.3: วันทำงานถัดไปของพนักงาน)."""
        subs: dict[dt.date, dt.date] = {}
        for h in sorted(self.holidays):
            if h.weekday() in self.off:
                d = h + ONE
                while d.weekday() in self.off or d in self.holidays or d in subs:
                    d += ONE
                subs[d] = h
        return subs

    def off_reason(self, d: dt.date) -> str | None:
        if self.bug:
            return "วันเสาร์-อาทิตย์" if d.weekday() >= 5 else None
        if d.weekday() in self.off:
            return "วันหยุดประจำสัปดาห์"
        if d in self.holidays:
            return self.holidays[d]["name"]
        if d in self.substitutes:
            return f"วันหยุดชดเชย{self.holidays[self.substitutes[d]]['name']}"
        return None

    def is_workday(self, d: dt.date) -> bool:
        return self.off_reason(d) is None

    def days(self, a: dt.date, b: dt.date):
        d = a
        while d <= b:
            yield d
            d += ONE

    def workdays(self, a: dt.date, b: dt.date) -> list[dt.date]:
        return [d for d in self.days(a, b) if self.is_workday(d)]

    def count(self, a: dt.date, b: dt.date, half: str | None = None) -> float:
        n = len(self.workdays(a, b))
        return 0.5 if (half and a == b and n == 1) else float(n)

    def add_workdays(self, start: dt.date, n: int) -> dt.date:
        """วันสุดท้ายเมื่อนับวันทำงาน n วันตั้งแต่ start (start ต้องเป็นวันทำงาน)."""
        d, left = start, n
        while True:
            if self.is_workday(d):
                left -= 1
                if left == 0:
                    return d
            d += ONE

    def next_workday(self, d: dt.date) -> dt.date:
        while not self.is_workday(d):
            d += ONE
        return d

    def shift_of(self, d: dt.date) -> str | None:
        """กะเช้า/กะบ่าย สลับทุกสัปดาห์ (ISO week) สำหรับพนักงานที่ทำงานเป็นกะ."""
        if self.emp["schedule"] != "SHIFT":
            return None
        return "กะเช้า" if (d.isocalendar()[1] + self.emp.get("shift_parity", 0)) % 2 == 0 else "กะบ่าย"

    def has_holiday_data(self, d: dt.date) -> bool:
        return d.year in self.holiday_years
