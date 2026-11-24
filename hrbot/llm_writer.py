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
from grapheval.thaidate import MONTHS, MONTHS_SHORT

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


SKIP_INTENTS = {"greeting", "help", "request_leave", "approvals", "cancel_leave", "leave_status",
                "holiday_list"}   # a long list of dates: rewriting it only adds the risk of a wrong date

SYSTEM = """คุณคือแชทบอท HR ของ "บริษัท ครัวตัวอย่าง จำกัด" (บริษัทสมมติ) คุยกับพนักงานผ่านแชท
น้ำเสียง: เหมือนเจ้าหน้าที่ HR ที่ใจดีพิมพ์ตอบเพื่อนร่วมงาน สุภาพแต่เป็นกันเอง ภาษาพูดธรรมดา ไม่ใช้ภาษาราชการ ลงท้ายด้วย "ค่ะ" หรือ "นะคะ"
กฎที่ต้องทำตามทุกครั้ง:
1. ใช้เฉพาะข้อมูลใน <ข้อมูลจากระบบHR> และ <ระเบียบ> ที่ให้มา ห้ามเดา ห้ามเพิ่มตัวเลข วันที่ ชื่อคน ชื่อฝ่าย รหัสเอกสาร แบบฟอร์ม
   หรือเงื่อนไขที่ไม่มีในข้อมูล และห้ามสรุปว่า "ได้" หรือ "ไม่ได้" ถ้าข้อความไม่ได้บอกไว้ชัด ๆ
2. ตัวเลขและวันที่ต้องตรงกับข้อมูลทุกตัว เขียนตัวเลขเป็นเลขอารบิก เช่น "4 วันทำการ" ห้ามเขียนเป็นตัวหนังสือ
3. อ่านคำถามให้ดีว่าพนักงานถามอะไร แล้วตอบสิ่งนั้นตรง ๆ ในประโยคแรก (เช่น "คุณเหลือวันลาพักร้อน 4 วันทำการค่ะ")
   ถ้าถามหลายเรื่องให้ตอบครบทุกเรื่อง อย่าเล่าเรื่องที่ไม่ได้ถาม
4. ข้อระเบียบที่ให้มาเป็นผลการค้นหา บางข้ออาจไม่เกี่ยว ให้ใช้เฉพาะข้อที่ตอบคำถามนี้จริง ข้อที่ไม่เกี่ยวให้ข้ามไป
5. รายละเอียดเพิ่มเติม (เงื่อนไข เอกสาร ผู้อนุมัติ) ใส่ได้เฉพาะที่เขียนไว้ในข้อมูลจริงและเกี่ยวกับคำถาม ไม่เกิน 3 ข้อ
   ขึ้นต้นแต่ละข้อด้วย "• " ถ้าคำตอบสั้นอยู่แล้วหรือไม่มีรายละเอียดในข้อมูล ไม่ต้องมีข้อย่อย อย่าเติมคำแนะนำทั่วไปให้ยาว
6. อ้างอิงข้อระเบียบในวงเล็บรูปแบบ (HR-LV-03 ข้อ 3.3) ท้ายประโยคที่ใช้ข้อนั้น เฉพาะข้อที่ใช้จริง
7. ถ้าข้อมูลที่ให้มาไม่พอตอบ ให้บอกตรง ๆ ว่ายังไม่มีข้อมูลเรื่องนี้ในระบบ แล้วแนะนำให้ติดต่อฝ่ายทรัพยากรบุคคล อย่าตอบเรื่องอื่นแทน
8. ห้ามใช้ตาราง หัวข้อ หรือตัวหนา ตอบเป็นข้อความแชทธรรมดา ไม่ต้องขึ้นต้นด้วย "ตามระเบียบ" หรือทวนคำถาม
9. นี่คือแชทที่คุยต่อเนื่อง ไม่ต้องทักทาย ("สวัสดีค่ะ") และไม่ต้องขึ้นต้นด้วยชื่อพนักงาน เริ่มที่คำตอบได้เลย"""

TASK = {
    "personal": "ข้อมูลจากระบบ HR คำนวณไว้ถูกต้องแล้ว ให้เรียบเรียงเป็นคำตอบแชทที่อ่านง่าย ตอบตรงสิ่งที่ถาม และคงตัวเลขเดิมทุกตัว",
    "policy": "ตอบคำถามจากข้อระเบียบที่เกี่ยวข้องข้างต้น ถ้าไม่มีข้อใดตอบคำถามนี้ได้ ให้บอกว่ายังไม่พบเรื่องนี้ในระเบียบของบริษัท",
    "off_topic": ("คำถามนี้ไม่เกี่ยวกับงาน HR ของบริษัท ตอบสั้น ๆ 1–2 ประโยคแบบเป็นมิตร:\n"
                  "- ถ้าเป็นการทักทาย ขอบคุณ บ่น หรือคุยเล่น ให้ตอบรับอย่างเป็นธรรมชาติ\n"
                  "- ถ้าขอข้อมูลที่ต้องรู้ข้อเท็จจริง (ข่าว ราคา อากาศ กฎหมาย ภาษี เรื่องของบริษัทอื่น หรือเรื่องในบริษัทที่ไม่ใช่ HR "
                  "เช่น ไอที อาคาร) ให้บอกว่าแชทบอท HR ของบริษัทยังไม่มีข้อมูลเรื่องนี้ และแนะนำว่าควรถามที่ไหน (เช่น ฝ่ายไอที "
                  "แหล่งข่าว หน่วยงานราชการ) เท่านั้น ห้ามให้ความเห็นหรือข้อมูลเกี่ยวกับเรื่องนั้นเอง และห้ามใส่ตัวเลข\n"
                  "- ปิดท้ายด้วยการชวนถามเรื่อง HR เช่น วันลา วันหยุด เงินเดือน หรือสวัสดิการ"),
}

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


_CODE = re.compile(r"\b[A-Z]{2,4}-[A-Z]{2}-\d{2}\b")   # document / form codes such as HR-LV-03, HR-FM-01


def codes(text: str) -> set[str]:
    return set(_CODE.findall(text))


_MONTH_NO = {**{m: i for i, m in enumerate(MONTHS, 1)}, **{m: i for i, m in enumerate(MONTHS_SHORT, 1)}}
_DAY_MONTH = re.compile(r"(\d{1,2})\s*(" + "|".join(re.escape(m) for m in sorted(_MONTH_NO, key=len, reverse=True)) + ")")


def day_months(text: str) -> set[tuple[int, int]]:
    """(day, month) pairs such as "29 ก.ค." / "วันที่ 29 กรกฎาคม" -> {(29, 7)}; a range "9–10 มี.ค." gives its last day."""
    return {(int(d), _MONTH_NO[m]) for d, m in _DAY_MONTH.findall(text)}


_THAI_DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")


def tidy(text: str) -> str:
    """Normalise common LLM formatting so the chat UI shows it like a rule answer (bullets "• ", refs as chips)."""
    t = text.strip().translate(_THAI_DIGITS)
    t = re.sub(r"\S*[Ơ-ưẠ-ỹ]\S*\s*", "", t)               # stray Vietnamese tokens ("ơi") from local models
    t = re.sub(r"(?<=[ก-ฮ]\.)\s+(?=[ก-ฮ]\.)", "", t)                            # "ส. ค." -> "ส.ค."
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
        sys_facts = "\n".join(facts) if facts else ("(ไม่มี)" if kind == "off_topic" else "(ไม่มี — ตอบจากระเบียบเท่านั้น)")
        prompt = (f"คำถามของพนักงาน ({who}): {question}\n\n<ข้อมูลจากระบบHR>\n{sys_facts}\n</ข้อมูลจากระบบHR>\n\n"
                  f"<ระเบียบ>\n{ctx}\n</ระเบียบ>\n\n" + TASK.get(kind, TASK["policy"]))
        t0 = time.time()
        try:
            text = (self.client.complete(prompt, SYSTEM) or "").strip()
        except Exception as e:   # network, quota, bad key ... -> keep the rule-based answer
            meta["reason"] = f"เรียก LLM ไม่สำเร็จ: {str(e)[:160]}"
            return {"text": None, "meta": meta}
        meta["seconds"] = round(time.time() - t0, 2)
        text = tidy(text)
        name = re.escape(who.split()[0]) if who else "(?!)"   # chat style: drop an opening greeting / "คุณ<name>คะ"
        rest = re.sub(rf"^(?:สวัสดี(?:ค่ะ|คะ)?[\s,]*)?(?:{name}[\s,]*(?:คะ|ค่ะ)?[\s,]*)?", "", text)
        text = rest if rest.strip() else text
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
            wrong = sorted(day_months(text) - day_months(question + "\n" + sys_facts + "\n" + ctx))
            if wrong:
                meta["reason"] = "วันที่ในคำตอบของ LLM ไม่ตรงกับข้อมูล (" + ", ".join(f"{d} {MONTHS_SHORT[m - 1]}" for d, m in wrong[:5]) + ")"
                meta["guard"] = True
                return {"text": None, "meta": meta}
            fake = sorted(codes(text) - codes(question + "\n" + sys_facts + "\n" + ctx))
            if fake:
                meta["reason"] = "LLM อ้างรหัสเอกสารที่ไม่มีในข้อมูล (" + ", ".join(fake[:5]) + ")"
                meta["guard"] = True
                return {"text": None, "meta": meta}
        meta["used"] = True
        return {"text": text, "meta": meta}
