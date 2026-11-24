"""ค่าตั้งของแชทบอท (hrbot.toml ที่รากโปรเจกต์) — key ของ API ไม่อยู่ที่นี่ แต่อยู่ใน .env"""
from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

from hrbot import ROOT

SETTINGS_PATH = ROOT / "hrbot.toml"
DEFAULTS = {
    "llm": {
        "enabled": "auto", "provider": "auto", "model": "", "base_url": "", "api_key_env": "",
        "default_mode": "llm", "temperature": 0.2, "max_tokens": 800, "timeout": 60,
        "max_calls": 1500, "cache": True, "guard_numbers": True,
        "num_ctx": 8192, "keep_alive": "30m", "think": "auto",
    }
}

TEMPLATE = """# hrbot.toml — ตั้งค่าแชทบอท HR
# แก้ไฟล์นี้เอง หรือรัน   python -m hrbot setup   ให้ช่วยเลือก provider ใส่ key และทดสอบให้
# ไม่ต้องใส่ API key ในไฟล์นี้ — key อยู่ในไฟล์ .env (ดูตัวอย่าง .env.example) ซึ่งไม่ถูก commit

[llm]
enabled = {enabled}        # "auto" = เปิดเองเมื่อพบ key ใน .env หรือ Ollama บนเครื่อง · true = เปิด · false = ปิด
provider = {provider}      # "auto" (key ที่พบก่อน ถ้าไม่มีใช้ Ollama) | anthropic | openai | typhoon | gemini | ollama | claude_code | openai_compat
model = {model}            # เว้นว่าง = รุ่นแนะนำ (Ollama: โมเดล Typhoon ที่ติดตั้งไว้)  ดูรุ่นที่ใช้ได้: python -m hrbot models
base_url = {base_url}      # ใช้กับ openai_compat / ollama / gateway ขององค์กร (เว้นว่าง = ค่าของ provider)
api_key_env = {api_key_env}  # ชื่อตัวแปรใน .env ที่เก็บ key (เว้นว่าง = ค่ามาตรฐานของ provider)
default_mode = {default_mode}  # หน้าเว็บเริ่มที่ "llm" หรือ "rules" (ระบบกฎ)
temperature = {temperature}
max_tokens = {max_tokens}
timeout = {timeout}              # วินาทีต่อคำถาม
max_calls = {max_calls}          # เพดานจำนวนครั้งที่เรียก API ต่อการเปิดโปรแกรม 1 ครั้ง (กันค่าใช้จ่ายบานปลาย)
cache = {cache}                  # คำถาม + ข้อมูลเดิม -> ใช้คำตอบเดิม ไม่เรียก API ซ้ำ
guard_numbers = {guard_numbers}  # ถ้า LLM เขียนตัวเลขที่ไม่มีในข้อมูล -> แสดงคำตอบจากระบบกฎแทน

# ใช้เฉพาะ provider = "ollama" (โมเดลบนเครื่องนี้)
num_ctx = {num_ctx}              # ความยาว context ที่ขอ (ค่าเริ่มของ Ollama บนการ์ดจอต่ำกว่า 24 GB คือ 4096)
keep_alive = {keep_alive}        # ให้โมเดลค้างในการ์ดจอหลังตอบนานเท่าไร เช่น "30m", "2h"
think = {think}                  # "auto" = ปิดโหมดคิดก่อนตอบของโมเดลที่คิดได้ (ตอบเร็วขึ้น) · true · false
"""


def _merge(a: dict, b: dict) -> dict:
    out = copy.deepcopy(a)
    for k, v in b.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_settings(path: Path | str | None = None) -> dict:
    p = Path(path) if path else SETTINGS_PATH
    if not p.exists():
        return copy.deepcopy(DEFAULTS)
    with open(p, "rb") as f:
        return _merge(DEFAULTS, tomllib.load(f))


def write_settings(llm: dict, path: Path | str | None = None) -> Path:
    p = Path(path) if path else SETTINGS_PATH
    v = {**load_settings(p)["llm"], **llm}          # keep the user's other values (temperature, max_calls ...)
    if p.exists():
        shutil.copyfile(p, p.with_suffix(".toml.bak"))

    def tv(x):
        if isinstance(x, bool):
            return str(x).lower()
        if isinstance(x, (int, float)):
            return str(x)
        return json.dumps(str(x), ensure_ascii=False)

    p.write_text(TEMPLATE.format(**{k: tv(x) for k, x in v.items()}), encoding="utf-8", newline="\n")
    return p
