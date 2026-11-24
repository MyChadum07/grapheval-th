"""สร้างข้อมูลจำลองของ "บริษัท ครัวตัวอย่าง จำกัด" (26 คน) -> data/company/{company,employees,leave_records}.json

ข้อมูลทั้งหมดเป็นของสมมติ ชื่อ-นามสกุลแต่งขึ้น ไม่ใช่บุคคลจริงหรือข้อมูลขององค์กรใด
สคริปต์นี้ deterministic (seed คงที่): รันซ้ำได้ผลเดิมทุกครั้ง
    python scripts/make_company_data.py
"""
from __future__ import annotations

import datetime as dt
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from hrbot.workcal import WorkCalendar  # noqa: E402

OUT = ROOT / "data" / "company"
TODAY = dt.date(2026, 11, 24)
YEAR = 2026
MON, TUE, WED, THU, FRI, SAT, SUN = range(7)

HOLIDAYS = [  # ตรงกับประกาศ HR-LV-02 (ปี 2569)
    ("2026-01-01", "วันขึ้นปีใหม่", "HR-LV-02#3.1"), ("2026-03-03", "วันมาฆบูชา", "HR-LV-02#3.2"),
    ("2026-04-06", "วันจักรี", "HR-LV-02#3.3"), ("2026-04-13", "วันสงกรานต์", "HR-LV-02#3.4"),
    ("2026-04-14", "วันสงกรานต์", "HR-LV-02#3.4"), ("2026-04-15", "วันสงกรานต์", "HR-LV-02#3.4"),
    ("2026-05-01", "วันแรงงานแห่งชาติ", "HR-LV-02#3.5"), ("2026-05-04", "วันฉัตรมงคล", "HR-LV-02#3.6"),
    ("2026-05-31", "วันวิสาขบูชา", "HR-LV-02#3.7"),
    ("2026-06-03", "วันเฉลิมพระชนมพรรษาสมเด็จพระนางเจ้าฯ พระบรมราชินี", "HR-LV-02#3.8"),
    ("2026-07-28", "วันเฉลิมพระชนมพรรษาพระบาทสมเด็จพระเจ้าอยู่หัว", "HR-LV-02#3.9"),
    ("2026-07-29", "วันอาสาฬหบูชา", "HR-LV-02#3.10"), ("2026-08-12", "วันแม่แห่งชาติ", "HR-LV-02#3.11"),
    ("2026-10-23", "วันปิยมหาราช", "HR-LV-02#3.12"), ("2026-12-05", "วันพ่อแห่งชาติ", "HR-LV-02#3.13"),
    ("2026-12-31", "วันสิ้นปี", "HR-LV-02#3.14"),
]

COMPANY = {
    "company": {
        "name": "บริษัท ครัวตัวอย่าง จำกัด", "name_en": "Kruatuayang Co., Ltd. (fictional)",
        "business": "ครัวกลางผลิตอาหารพร้อมทานและเบเกอรี่ ส่งร้านกาแฟและร้านค้าปลีก",
        "note": "องค์กรสมมติสำหรับโครงงาน GraphEval-TH — ข้อมูลทุกอย่างแต่งขึ้น ไม่ใช่ข้อมูลจริงขององค์กรใด",
        "employees": 26,
    },
    "today": TODAY.isoformat(),
    "leave_year": YEAR,
    "departments": {
        "MGT": {"name": "ฝ่ายบริหาร", "manager_id": "E01"},
        "HR": {"name": "ฝ่ายทรัพยากรบุคคลและธุรการ", "manager_id": "E02"},
        "ACC": {"name": "ฝ่ายบัญชีและการเงิน", "manager_id": "E05"},
        "SALES": {"name": "ฝ่ายขายและการตลาด", "manager_id": "E08"},
        "PROD": {"name": "ฝ่ายผลิต (ครัวกลาง)", "manager_id": "E12"},
        "WH": {"name": "ฝ่ายคลังสินค้าและขนส่ง", "manager_id": "E12"},
    },
    "schedules": {
        "OFFICE": {"name": "พนักงานสำนักงาน", "hours": "จันทร์–ศุกร์ 08.30–17.30 น.", "clause": "HR-LV-01#2.1",
                   "weekly_off_clause": "HR-LV-01#3.1"},
        "SIX_DAY": {"name": "พนักงานครัวกลางกะกลางวัน", "hours": "จันทร์–เสาร์ 07.00–16.00 น.",
                    "clause": "HR-LV-01#2.2", "weekly_off_clause": "HR-LV-01#3.2"},
        "SHIFT": {"name": "พนักงานที่ทำงานเป็นกะ", "hours": "สัปดาห์ละ 6 วัน กะเช้า 06.00–15.00 น. / กะบ่าย 13.00–22.00 น.",
                  "clause": "HR-LV-01#2.3", "weekly_off_clause": "HR-LV-01#3.3"},
    },
    "holidays": [{"date": a, "name": b, "clause": c} for a, b, c in HOLIDAYS],
    "hr_settings": {   # ค่าตั้งของระบบ HR (ตรงกับระเบียบ ณ ปี 2569)
        "probation_days": 119,
        "annual_tiers": [
            {"min_years": 0, "max_years": 3, "days": 6, "clause": "HR-LV-03#3.2"},
            {"min_years": 3, "max_years": 5, "days": 8, "clause": "HR-LV-03#3.3"},
            {"min_years": 5, "max_years": 10, "days": 10, "clause": "HR-LV-03#3.4"},
            {"min_years": 10, "max_years": None, "days": 12, "clause": "HR-LV-03#3.5"},
        ],
        "annual_first_year_per_month": 0.5, "annual_nonpermanent_days": 6,
        "carry_max": 5, "carry_expiry": "03-31",
        "sick_paid_days": 30, "business_days": 3, "birthday_days": 1,
        "maternity_days": 120, "maternity_paid_days": 60, "childcare_days": 15,
        "spouse_days": 15, "spouse_window_days": 90,
        "religious_days": 15, "religious_min_years": 1, "marriage_days": 3, "funeral_days": 3,
        "notice_workdays": {"annual": 3, "business": 1}, "religious_notice_days": 30,
        "approval_threshold_days": 3,
        "peak": {"from": "12-15", "to": "12-31", "max_days": 2, "departments": ["PROD", "WH"], "levels": ["staff"]},
        "opd_limit": 5000, "dental_limit": 1500, "glasses_limit": 1500,
        "pvd_employer": [{"max_years": 3, "rate": 3}, {"max_years": 5, "rate": 4}, {"max_years": None, "rate": 5}],
        "attendance_bonus": 500, "late_limit": 2,
    },
}

# emp_id, ชื่อ, นามสกุล, ชื่อเล่น, เพศ, ฝ่าย, ตำแหน่ง, ระดับ, ประเภทการจ้าง, วันเริ่มงาน, ค่าจ้าง, ตารางงาน, วันหยุด, หัวหน้า, วันเกิด
EMPLOYEES = [
    ("E01", "วิชัย", "ศรีวัฒนกุล", "ชัย", "M", "MGT", "กรรมการผู้จัดการ", "executive", "permanent", "2012-03-01", 160000, "OFFICE", None, None, "1970-02-14"),
    ("E02", "ปวีณา", "รัตนพันธ์", "วีณา", "F", "HR", "ผู้จัดการฝ่ายทรัพยากรบุคคลและธุรการ", "manager", "permanent", "2016-08-15", 65000, "OFFICE", None, "E01", "1982-06-09"),
    ("E03", "กมลชนก", "มีสุข", "แพรว", "F", "HR", "เจ้าหน้าที่ทรัพยากรบุคคล", "staff", "permanent", "2021-02-01", 26000, "OFFICE", None, "E02", "1995-11-03"),
    ("E04", "สุนิสา", "ทองดี", "นิสา", "F", "HR", "เจ้าหน้าที่ธุรการ", "staff", "permanent", "2023-06-05", 18500, "OFFICE", None, "E02", "1998-04-22"),
    ("E05", "ธนพล", "วงศ์ไพบูลย์", "พล", "M", "ACC", "ผู้จัดการฝ่ายบัญชีและการเงิน", "manager", "permanent", "2014-01-06", 70000, "OFFICE", None, "E01", "1978-09-30"),
    ("E06", "พิมพ์ชนก", "แสงทอง", "พิมพ์", "F", "ACC", "นักบัญชี", "staff", "permanent", "2019-04-01", 32000, "OFFICE", None, "E05", "1991-01-17"),
    ("E07", "อนุชา", "บุญมา", "นุ", "M", "ACC", "เจ้าหน้าที่การเงิน", "staff", "permanent", "2025-07-01", 22000, "OFFICE", None, "E05", "2000-08-08"),
    ("E08", "ศิริพร", "จันทร์เพ็ญ", "พร", "F", "SALES", "ผู้จัดการฝ่ายขายและการตลาด", "manager", "permanent", "2017-10-02", 68000, "OFFICE", None, "E01", "1984-03-12"),
    ("E09", "ณัฐวุฒิ", "ใจดี", "ณัฐ", "M", "SALES", "พนักงานขาย", "staff", "permanent", "2022-11-14", 24000, "OFFICE", None, "E08", "1994-07-25"),
    ("E10", "จิราพร", "สายทอง", "จิ๊บ", "F", "SALES", "พนักงานขาย", "staff", "permanent", "2023-01-09", 21000, "OFFICE", None, "E08", "1997-12-02"),
    ("E11", "ภูริ", "เกียรติสกุล", "ภู", "M", "SALES", "เจ้าหน้าที่การตลาดออนไลน์", "staff", "permanent", "2026-08-03", 23000, "OFFICE", None, "E08", "2002-05-19"),
    ("E12", "สมศักดิ์", "พลอยงาม", "ศักดิ์", "M", "PROD", "ผู้จัดการฝ่ายผลิตและคลังสินค้า", "manager", "permanent", "2013-05-20", 72000, "SIX_DAY", None, "E01", "1975-10-10"),
    ("E13", "วรรณา", "ศรีสุข", "วรรณ", "F", "PROD", "หัวหน้ากะ A", "supervisor", "permanent", "2015-09-01", 28000, "SHIFT", MON, "E12", "1983-02-28"),
    ("E14", "บุญมี", "แก้วกล้า", "มี", "M", "PROD", "หัวหน้ากะ B", "supervisor", "permanent", "2018-02-12", 27000, "SHIFT", TUE, "E12", "1986-07-07"),
    ("E15", "สายสุนีย์", "คำดี", "สาย", "F", "PROD", "พนักงานผลิต", "staff", "permanent", "2020-06-01", 16500, "SHIFT", WED, "E13", "1990-09-15"),
    ("E16", "เอกชัย", "ประเสริฐ", "เอก", "M", "PROD", "พนักงานผลิต", "staff", "permanent", "2021-09-13", 15800, "SHIFT", THU, "E13", "1992-12-20"),
    ("E17", "มาลี", "ดวงดี", "ลี", "F", "PROD", "พนักงานผลิต", "staff", "permanent", "2024-03-04", 14500, "SHIFT", SUN, "E13", "1999-01-30"),
    ("E18", "ธีรวัฒน์", "ชัยมงคล", "ธีร์", "M", "PROD", "พนักงานผลิต", "staff", "permanent", "2019-01-07", 17000, "SHIFT", FRI, "E14", "1996-06-01"),
    ("E19", "นงลักษณ์", "พรหมมา", "นง", "F", "PROD", "พนักงานผลิต", "staff", "permanent", "2022-04-18", 15200, "SHIFT", SAT, "E14", "1993-03-08"),
    ("E20", "สมหมาย", "ทองคำ", "หมาย", "M", "PROD", "พนักงานผลิต (รายวัน)", "staff", "daily", "2025-10-06", 430, "SHIFT", SUN, "E13", "1988-11-11"),
    ("E21", "บุญเรือน", "สีดา", "เรือน", "F", "PROD", "พนักงานผลิต (รายวัน)", "staff", "daily", "2026-01-12", 430, "SHIFT", TUE, "E14", "1985-04-04"),
    ("E22", "ศุภชัย", "วิริยะ", "ศุภ", "M", "PROD", "เจ้าหน้าที่ควบคุมคุณภาพ (สัญญาจ้าง)", "staff", "contract", "2025-06-02", 25000, "SIX_DAY", None, "E12", "1997-10-21"),
    ("E23", "อำนาจ", "ศักดิ์ดี", "นาจ", "M", "WH", "หัวหน้างานคลังสินค้า", "supervisor", "permanent", "2016-03-14", 30000, "SIX_DAY", None, "E12", "1980-05-05"),
    ("E24", "ชาตรี", "มั่นคง", "ตรี", "M", "WH", "พนักงานขับรถส่งสินค้า", "staff", "permanent", "2020-11-02", 17500, "SIX_DAY", None, "E23", "1987-08-18"),
    ("E25", "วีระ", "กล้าหาญ", "วี", "M", "WH", "พนักงานขับรถส่งสินค้า", "staff", "permanent", "2023-07-17", 16000, "SIX_DAY", None, "E23", "1995-02-02"),
    ("E26", "รัตนา", "ใจงาม", "นา", "F", "WH", "พนักงานคลังสินค้า", "staff", "permanent", "2024-09-02", 14800, "SIX_DAY", None, "E23", "2001-09-09"),
]
EMAIL = {"E01": "wichai", "E02": "paweena", "E03": "kamonchanok", "E04": "sunisa", "E05": "thanapon", "E06": "pimchanok",
         "E07": "anucha", "E08": "siriporn", "E09": "nattawut", "E10": "jiraporn", "E11": "phuri", "E12": "somsak",
         "E13": "wanna", "E14": "boonmee", "E15": "saisunee", "E16": "ekkachai", "E17": "malee", "E18": "teerawat",
         "E19": "nongluck", "E20": "sommai", "E21": "boonruean", "E22": "supachai", "E23": "amnat", "E24": "chatree",
         "E25": "weera", "E26": "rattana"}
ROLE = {"E01": ["employee", "manager", "executive"], "E02": ["employee", "manager", "hr"], "E03": ["employee", "hr"]}
CARRY = {"E02": 4, "E05": 5, "E08": 2, "E13": 1, "E14": 3, "E24": 2, "E06": 3}
PVD = {  # emp: (อัตราเงินสะสม %, วันที่เป็นสมาชิก)
    "E01": (10, "2012-07-01"), "E02": (8, "2017-01-01"), "E03": (5, "2021-07-01"), "E05": (10, "2014-07-01"),
    "E06": (5, "2019-07-01"), "E08": (7, "2018-01-01"), "E09": (3, "2023-07-01"), "E12": (10, "2013-10-01"),
    "E13": (5, "2016-01-01"), "E14": (3, "2018-07-01"), "E15": (2, "2021-01-01"), "E23": (5, "2016-07-01"),
    "E24": (3, "2021-07-01"), "E18": (2, "2024-01-01"),
}
GRADE_2568 = {"E01": None, "E02": "A", "E03": "B", "E04": "B", "E05": "A", "E06": "A", "E07": "C", "E08": "B",
              "E09": "B", "E10": "C", "E11": None, "E12": "B", "E13": "A", "E14": "B", "E15": "B", "E16": "C",
              "E17": "B", "E18": "B", "E19": "C", "E20": None, "E21": None, "E22": "B", "E23": "B", "E24": "B",
              "E25": "C", "E26": "B"}
EXTRA = {
    "E06": {"pregnancy_due": "2026-10-10"},
    "E16": {"child_birth_date": "2026-05-20"},
    "E22": {"contract_end": "2026-12-31"},
}

# ใบลา: (emp, ประเภท, วันเริ่ม, จำนวนวันทำงาน | "120c"=นับวันปฏิทิน, สถานะ, ข้อมูลเพิ่ม)
LEAVES = [
    ("E01", "annual", "2026-04-16", 2, "approved", {}), ("E01", "annual", "2026-10-26", 3, "approved", {}),
    ("E02", "annual", "2026-01-19", 2, "approved", {}), ("E02", "annual", "2026-06-22", 3, "approved", {}),
    ("E02", "annual", "2026-12-21", 1, "pending", {}),
    ("E03", "annual", "2026-05-25", 2, "approved", {}), ("E03", "sick", "2026-02-02", 1, "approved", {}),
    ("E04", "annual", "2026-07-13", 2, "approved", {}), ("E04", "sick", "2026-09-21", 0.5, "approved", {"half": "AM"}),
    ("E04", "annual", "2026-10-12", 1, "cancelled", {"reason": "ยกเลิกเพราะมีงานด่วน"}),
    ("E05", "annual", "2026-02-16", 3, "approved", {}), ("E05", "annual", "2026-11-02", 2, "approved", {}),
    ("E06", "annual", "2026-02-23", 2, "approved", {}), ("E06", "annual", "2026-07-06", 3, "approved", {}),
    ("E06", "sick", "2026-08-20", 2, "approved", {}),
    ("E06", "maternity", "2026-10-05", "120c", "approved", {"certificate": True}),
    ("E07", "annual", "2026-06-08", 2, "approved", {}), ("E07", "business", "2026-11-20", 1, "approved", {}),
    ("E08", "annual", "2026-03-23", 4, "approved", {}), ("E08", "sick", "2026-09-28", 1, "approved", {}),
    ("E09", "annual", "2026-03-09", 2, "approved", {}), ("E09", "annual", "2026-08-13", 2, "approved", {}),
    ("E09", "sick", "2026-05-18", 1, "approved", {}), ("E09", "business", "2026-10-02", 1, "approved", {}),
    ("E09", "annual", "2026-12-28", 2, "pending", {}),
    ("E10", "annual", "2026-04-20", 3, "approved", {}), ("E10", "annual", "2026-09-14", 1, "approved", {}),
    ("E10", "sick", "2026-06-29", 2, "approved", {}),
    ("E11", "business", "2026-10-16", 1, "approved", {}), ("E11", "sick", "2026-09-07", 1, "approved", {}),
    ("E12", "annual", "2026-09-07", 6, "approved", {}),
    ("E13", "annual", "2026-03-17", 3, "approved", {}), ("E13", "sick", "2026-08-25", 1, "approved", {}),
    ("E14", "annual", "2026-10-29", 3, "approved", {}),
    ("E15", "annual", "2026-04-27", 4, "approved", {}), ("E15", "sick", "2026-10-06", 2, "approved", {}),
    ("E16", "annual", "2026-02-09", 2, "approved", {}),
    ("E16", "spouse", "2026-05-20", 10, "approved", {"certificate": True}),
    ("E17", "sick", "2026-08-03", 3, "approved", {"certificate": True}), ("E17", "annual", "2026-10-19", 2, "approved", {}),
    ("E17", "annual", "2026-12-16", 3, "pending", {}),
    ("E18", "religious", "2026-07-06", 15, "approved", {"certificate": True, "submitted": "2026-05-25"}),
    ("E18", "annual", "2026-03-02", 2, "approved", {}),
    ("E19", "annual", "2026-06-01", 2, "approved", {}),
    ("E19", "annual", "2026-12-24", 2, "rejected", {"reason": "ช่วงผลิตสินค้าปีใหม่ ลาได้ไม่เกิน 2 วัน และมีคนในกะลาแล้ว"}),
    ("E20", "business", "2026-03-16", 1, "approved", {}), ("E20", "sick", "2026-07-13", 1, "approved", {}),
    ("E21", "sick", "2026-11-18", 2, "approved", {"certificate": True}),
    ("E22", "annual", "2026-08-24", 2, "approved", {}),
    ("E23", "annual", "2026-05-11", 3, "approved", {}), ("E23", "sick", "2026-11-23", 1, "approved", {}),
    ("E24", "annual", "2026-01-26", 2, "approved", {}), ("E24", "annual", "2026-08-10", 3, "approved", {}),
    ("E25", "annual", "2026-06-15", 2, "approved", {}),
    ("E26", "annual", "2026-11-14", 1, "approved", {}), ("E26", "business", "2026-07-20", 1, "approved", {}),
]
ABSENT = {"E25": ["2026-11-09"]}
LATE_NOV = {"E19": 3, "E15": 1, "E24": 2, "E17": 0, "E25": 1}


def build():
    rng = random.Random(42)
    company = COMPANY
    emps = []
    for (eid, first, last, nick, sex, dept, pos, level, etype, hire, pay, sched, off, sup, birth) in EMPLOYEES:
        weekly_off = {"OFFICE": [SAT, SUN], "SIX_DAY": [SUN], "SHIFT": [off]}[sched]
        e = {
            "emp_id": eid, "first_name": first, "last_name": last, "nickname": nick, "gender": sex,
            "department": dept, "position": pos, "level": level, "employment_type": etype,
            "pay_type": "daily" if etype == "daily" else "monthly",
            "hire_date": hire, "schedule": sched, "weekly_off": weekly_off, "supervisor_id": sup,
            "birth_date": birth, "email": f"{EMAIL[eid]}@kruatuayang.example",
            "roles": ROLE.get(eid, ["employee"] + (["manager"] if level in ("manager", "supervisor") else [])),
            "carry_over_days": CARRY.get(eid, 0),
        }
        if etype == "daily":
            e["daily_wage"] = pay
        else:
            e["salary"] = pay
        if sched == "SHIFT":
            e["shift_parity"] = 0 if sup == "E13" or eid == "E13" else 1
        if eid in PVD:
            e["pvd"] = {"member": True, "rate": PVD[eid][0], "joined": PVD[eid][1]}
        else:
            e["pvd"] = {"member": False}
        eligible_opd = etype == "permanent" and dt.date.fromisoformat(hire) + dt.timedelta(days=119) <= TODAY
        e["medical"] = {"opd_used": rng.choice([0, 600, 850, 1200, 1500, 2300, 3100, 4200]) if eligible_opd else 0,
                        "dental_used": rng.choice([0, 0, 700, 1500]) if eligible_opd else 0}
        e["performance_2568"] = GRADE_2568[eid]
        e["attendance"] = {"absent": ABSENT.get(eid, []), "late_count": {"2026-11": LATE_NOV.get(eid, 0)}}
        if level in ("staff", "supervisor"):
            e["ot_hours"] = {"2026-10": rng.choice([0, 4, 6, 8, 12]), "2026-11": rng.choice([0, 2, 4, 6])}
        e.update(EXTRA.get(eid, {}))
        emps.append(e)
    by_id = {e["emp_id"]: e for e in emps}
    recs = []
    for i, (eid, typ, start, n, status, ex) in enumerate(LEAVES, start=1):
        emp = by_id[eid]
        cal = WorkCalendar(company, emp)
        s = dt.date.fromisoformat(start)
        if n == "120c":
            end = s + dt.timedelta(days=119)
        else:
            assert cal.is_workday(s), (eid, start, cal.off_reason(s))
            end = s if n == 0.5 else cal.add_workdays(s, int(n))
        sup = emp["supervisor_id"]
        approver = sup
        if typ == "annual" and n != "120c" and float(n) > 3 or typ == "religious":
            mgr = company["departments"][emp["department"]]["manager_id"]
            approver = "E01" if mgr == eid else mgr
        r = {"id": f"LV69-{i:04d}", "emp_id": eid, "type": typ, "start": s.isoformat(), "end": end.isoformat(),
             "status": status, "approver_id": approver,
             "submitted": ex.get("submitted", (s - dt.timedelta(days=7 if s > TODAY else 5)).isoformat())}
        if status in ("approved", "rejected", "cancelled"):
            r["decided"] = min(dt.date.fromisoformat(r["submitted"]) + dt.timedelta(days=1), TODAY).isoformat()
        for k in ("half", "reason", "certificate"):
            if k in ex:
                r[k] = ex[k]
        if typ == "sick" and r["submitted"] > r["start"]:
            pass
        if typ == "sick":
            r["submitted"] = (end + dt.timedelta(days=1)).isoformat()
            r["decided"] = min(end + dt.timedelta(days=2), TODAY).isoformat()
        recs.append(r)
    return company, emps, recs


def main():
    company, emps, recs = build()
    OUT.mkdir(parents=True, exist_ok=True)
    for name, obj in (("company.json", company), ("employees.json", emps), ("leave_records.json", recs)):
        (OUT / name).write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {len(emps)} employees, {len(recs)} leave records -> {OUT}")


if __name__ == "__main__":
    main()
