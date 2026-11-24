"""โหมด LLM ของแชทบอท: ระบบกฎคำนวณตัวเลข/ค้นข้อระเบียบเหมือนเดิม แล้วให้ LLM เรียบเรียงเป็นคำตอบภาษาคน

  * คำถามรายบุคคล — ส่ง "ข้อมูลจากระบบ HR" (ผลคำนวณของระบบกฎ) + ข้อระเบียบที่อ้าง ให้ LLM เขียนคำตอบ
  * คำถามระเบียบ  — ส่งข้อระเบียบที่ค้นได้ (RAG) ให้ LLM สรุปคำตอบ
  * คำสั่งงาน (ยื่น/ยกเลิก/อนุมัติใบลา) และการปฏิเสธข้อมูลส่วนบุคคล ไม่ผ่าน LLM
  * guard_numbers: ถ้าคำตอบของ LLM มีตัวเลขที่ไม่อยู่ในข้อมูลที่ให้ไป -> ใช้คำตอบจากระบบกฎแทน
  * provider = "auto": ใช้ key ตัวแรกที่พบ ถ้าไม่มี key แต่เปิด Ollama ไว้บนเครื่อง จะใช้โมเดลบนเครื่องแทน
"""
from __future__ import annotations

import re
import threading
import time
from pathlib import Path

from grapheval.envfile import has, load_env
from grapheval.llm import PROVIDERS, LLMClient, LLMUnavailable, ollama_tags, pick_local_model

AUTO_ORDER = ("anthropic", "openai", "typhoon", "gemini")   # provider = "auto": ใช้ตัวแรกที่พบ key


def resolve_settings(cfg: dict) -> tuple[dict | None, str | None]:
    """hrbot.toml [llm] -> (ค่าที่ใช้ได้, None) หรือ (None, เหตุผลที่ยังใช้ไม่ได้). รองรับ enabled/provider = "auto"."""
    load_env()
    enabled = cfg.get("enabled", "auto")
    if enabled is False or str(enabled).lower() == "false":
        return None, "ปิดใช้ LLM ไว้ใน hrbot.toml ([llm] enabled = false)"
    prov = (cfg.get("provider") or "auto").strip()
    if prov == "auto":
        prov = next((k for k in AUTO_ORDER if has(cfg.get("api_key_env") or PROVIDERS[k]["api_key_env"])), "")
        if not prov and local_ollama(cfg):
            prov = "ollama"
        if not prov:
            return None, ("ยังไม่พบ API key หรือ Ollama — ใส่ key ในไฟล์ .env, เปิด Ollama ที่มีโมเดลไว้บนเครื่องนี้ "
                          "หรือรัน python -m hrbot setup")
    if prov not in PROVIDERS:
        return None, f"ไม่รู้จัก provider '{prov}' ใน hrbot.toml"
    key_env = cfg.get("api_key_env") or PROVIDERS[prov].get("api_key_env", "")
    if str(enabled).lower() == "auto" and key_env and not has(key_env):
        return None, f"ยังไม่พบ {key_env} ในไฟล์ .env (หรือรัน python -m hrbot setup)"
    return {**cfg, "provider": prov}, None


def local_ollama(cfg: dict) -> str:
    """The chat model Ollama would use on this computer, or "" when Ollama is not running / has no models."""
    try:
        return pick_local_model([m["name"] for m in ollama_tags(cfg.get("base_url") or "", timeout=1.5)])
    except RuntimeError:
        return ""


SKIP_INTENTS = {"greeting", "help", "request_leave", "approvals", "cancel_leave", "leave_status"}

SYSTEM = """คุณคือผู้ช่วย HR ของ "บริษัท ครัวตัวอย่าง จำกัด" (บริษัทสมมติ) ตอบพนักงานเป็นภาษาไทยที่สุภาพ กระชับ ลงท้ายด้วย "ค่ะ"
กฎที่ต้องทำตามทุกครั้ง:
1. ใช้เฉพาะข้อมูลใน <ข้อมูลจากระบบHR> และ <ระเบียบ> ที่ให้มา ห้ามเดา ห้ามเพิ่มตัวเลข วันที่ หรือชื่อคนที่ไม่มีในข้อมูล
2. ตัวเลขและวันที่ต้องตรงกับข้อมูลทุกตัว เขียนตัวเลขเป็นเลขอารบิก เช่น "4 วันทำการ" ห้ามเขียนเป็นตัวหนังสือ
3. ประโยคแรกตอบคำถามตรง ๆ (เช่น "คุณเหลือวันลาพักผ่อนประจำปี 4 วันทำการค่ะ") แล้วตามด้วยรายละเอียดสั้น ๆ ไม่เกิน 4 ข้อ แต่ละข้อขึ้นต้นด้วย "• "
4. อ้างอิงข้อระเบียบในวงเล็บรูปแบบ (HR-LV-03 ข้อ 3.3) เฉพาะข้อที่ใช้จริง
5. ถ้าข้อมูลไม่พอตอบคำถาม ให้บอกตรง ๆ ว่ายังไม่มีข้อมูลนี้ และแนะนำให้ติดต่อฝ่ายทรัพยากรบุคคล
6. ห้ามใช้ตาราง หัวข้อ หรือตัวหนา ตอบเป็นข้อความธรรมดา"""

_NUM = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")


def numbers(text: str) -> set[float]:
    text = re.sub(r"(?m)^\s*\d+[.)]\s", "", text)             # list numbering "1) " / "1. "
    text = re.sub(r"HR-[A-Z]{2}-\d{2}", "", text)              # document codes are not facts
    out = set()
    for m in _NUM.findall(text):
        try:
            out.add(float(m.replace(",", "")))
        except ValueError:
            pass
    return out


_THAI_DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")


def tidy(text: str) -> str:
    """Normalise common LLM formatting so the chat UI shows it like a rule answer (bullets "• ", refs as chips)."""
    t = text.strip().translate(_THAI_DIGITS)
    t = re.sub(r"^```\w*\n?|\n?```$", "", t).strip()                         # code fences
    t = t.replace("**", "").replace("__", "")                                  # bold
    t = re.sub(r"\[(?:ระเบียบ\s*)?(HR-[A-Z]{2}-\d{2} ข้อ [\d.]+(?:,\s*[\d.]+)*)\]", r"(\1)", t)   # [HR-.. ข้อ ..]
    t = re.sub(r"\((?:ระเบียบ|อ้างอิง:?)\s*(HR-[A-Z]{2}-\d{2} ข้อ)", r"(\1", t)                 # (ระเบียบ HR-..)
    lines = []
    for ln in t.splitlines():
        s = re.sub(r"^#{1,6}\s*", "", ln.strip())                              # headings
        s = re.sub(r"^(?:[-*•●▪◦]|\d+[.)])\s+", "• ", s)                       # bullets / numbered lists
        if s:
            lines.append(s)
    return "\n".join(lines)


def ref(cid: str) -> str:
    doc, n = cid.split("#")
    return f"{doc} ข้อ {n}"


class AnswerWriter:
    def __init__(self, settings: dict, cache_dir: Path | str | None = None):
        self.client: LLMClient | None = None
        self.error: str | None = None
        cfg, why = resolve_settings(dict(settings.get("llm", {})))
        self.cfg = cfg or dict(settings.get("llm", {}))
        if cfg is None:
            self.error = why
            return
        try:
            self.client = LLMClient({**self.cfg, "stages": ["answer"], "concurrency": 4},
                                    cache_dir if self.cfg.get("cache", True) else None)
        except LLMUnavailable as e:
            self.error = str(e)

    @property
    def available(self) -> bool:
        return self.client is not None

    def describe(self) -> dict:
        prov = self.cfg.get("provider") or (self.client.backend if self.client else "")
        d = {"available": self.available, "provider": prov,
             "provider_label": PROVIDERS.get(prov, {}).get("label", prov), "error": self.error,
             "default_mode": self.cfg.get("default_mode", "rules"), "local": prov == "ollama"}
        if self.client:
            c = self.client
            d.update(model=c.model, calls=c.calls, cache_hits=c.cache_hits, max_calls=c.max_calls,
                     avg_seconds=round(c.seconds / c.calls, 1) if c.calls else None,
                     tokens_per_s=c.last_info.get("tokens_per_s"))
        return d

    def warm_up(self, on_done=None) -> None:
        """Local model: load it into VRAM in the background so the first chat answer does not wait for it."""
        if not (self.client and self.client.backend == "ollama"):
            return

        def run():
            t0, err = time.time(), None
            try:
                self.client.warm_up()
            except Exception as e:   # the first real question will report the problem
                err = str(e)
            if on_done:
                on_done(time.time() - t0, err)

        threading.Thread(target=run, daemon=True).start()

    def write(self, question: str, who: str, facts: list[str], clauses: list[tuple[str, str]], kind: str) -> dict:
        """-> {"text": str | None, "meta": {...}}  (text None = ใช้คำตอบจากระบบกฎ)"""
        meta = {"used": False, "provider": self.cfg.get("provider", ""), "model": self.client.model if self.client else ""}
        if not self.client:
            meta["reason"] = self.error
            return {"text": None, "meta": meta}
        ctx = "\n".join(f"[{ref(cid)}] {text}" for cid, text in clauses) or "(ไม่มี)"
        sys_facts = "\n".join(facts) if facts else "(ไม่มี — ตอบจากระเบียบเท่านั้น)"
        prompt = (f"คำถามของพนักงาน ({who}): {question}\n\n<ข้อมูลจากระบบHR>\n{sys_facts}\n</ข้อมูลจากระบบHR>\n\n"
                  f"<ระเบียบ>\n{ctx}\n</ระเบียบ>\n\n"
                  + ("ข้อมูลจากระบบ HR คำนวณไว้ถูกต้องแล้ว ให้เรียบเรียงใหม่ให้เป็นคำตอบที่อ่านง่าย โดยคงตัวเลขเดิมทุกตัว"
                     if kind == "personal" else "ตอบคำถามจากข้อระเบียบข้างต้น"))
        t0 = time.time()
        try:
            text = (self.client.complete(prompt, SYSTEM) or "").strip()
        except Exception as e:   # network, quota, bad key ... -> keep the rule-based answer
            meta["reason"] = f"เรียก LLM ไม่สำเร็จ: {str(e)[:160]}"
            return {"text": None, "meta": meta}
        meta["seconds"] = round(time.time() - t0, 2)
        text = tidy(text)
        if not text:
            meta["reason"] = "LLM ตอบว่างเปล่า"
            return {"text": None, "meta": meta}
        if self.cfg.get("guard_numbers", True):
            allowed = numbers(question + "\n" + sys_facts + "\n" + ctx)
            bad = sorted(n for n in numbers(text) if n not in allowed)
            if bad:
                meta["reason"] = "ตัวเลขในคำตอบของ LLM ไม่ตรงกับข้อมูล (" + ", ".join(f"{b:g}" for b in bad[:5]) + ")"
                meta["guard"] = True
                return {"text": None, "meta": meta}
        meta["used"] = True
        return {"text": text, "meta": meta}
