"""hrbot — แชทบอท HR ของบริษัทจำลอง "บริษัท ครัวตัวอย่าง จำกัด" (ข้อมูลสมมติทั้งหมด)

ตอบเรื่องวันหยุด/วันลา/สวัสดิการรายบุคคลจากข้อมูลพนักงานจำลอง + ค้นระเบียบด้วย RAG (BM25)
และเปิด HTTP API ให้ GraphEval-TH ยิงชุดทดสอบเข้ามาประเมินได้   ·   รัน:  python -m hrbot
"""
from pathlib import Path

__version__ = "1.0.0"
ROOT = Path(__file__).resolve().parents[1]
COMPANY_DIR = ROOT / "data" / "company"
