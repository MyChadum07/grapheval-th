"""python -m hrbot setup      — เลือก provider, วาง API key (ไม่แสดงบนจอ) หรือเลือกโมเดลใน Ollama, เลือกรุ่น, ทดสอบ 1 ครั้ง
python -m hrbot check-llm  — ทดสอบเรียก LLM ตามค่าใน hrbot.toml (1 ครั้ง)
python -m hrbot models     — ดูรายชื่อรุ่นที่ key นี้ใช้ได้ / โมเดลที่ติดตั้งใน Ollama
"""
from __future__ import annotations

import getpass
import sys
import time

from grapheval.envfile import ROOT, has, load_env, set_var
from grapheval.llm import (PROVIDERS, LLMClient, LLMUnavailable, is_chat_model, list_models, ollama_base, ollama_tags,
                           pick_local_model, resolve_llm_config, same_model)
from hrbot.settings import load_settings, write_settings

ORDER = ["anthropic", "openai", "typhoon", "gemini", "ollama", "claude_code", "openai_compat"]
SUGGEST_LOCAL = ("ollama pull scb10x/typhoon2.1-gemma3-12b   # 7.8 GB ภาษาไทยดี ลงการ์ดจอ 16 GB ได้ทั้งตัว\n"
                 "    ollama pull scb10x/typhoon2.5-qwen3-4b     # 2.5 GB เร็วที่สุด")


def _ask(prompt: str, default: str = "") -> str:
    try:
        v = input(f"{prompt}{f' [{default}]' if default else ''}: ").strip()
    except EOFError:
        v = ""
    return v or default


def _yes(prompt: str, default: bool = True) -> bool:
    v = _ask(prompt + (" (Y/n)" if default else " (y/N)")).lower()
    return default if not v else v.startswith("y")


def test_call(llm_cfg: dict) -> bool:
    try:
        client = LLMClient({**llm_cfg, "cache": False, "max_calls": 2})
        t0 = time.time()
        out = client.complete("ตอบสั้น ๆ ภาษาไทยหนึ่งบรรทัด: 2 + 3 เท่ากับเท่าไร และพิมพ์คำว่า พร้อมใช้งาน",
                              "You are a test endpoint. Reply in one short Thai line.")
    except LLMUnavailable as e:
        print(f"  ✗ ใช้ไม่ได้: {e}")
        return False
    except Exception as e:
        print(f"  ✗ เรียกไม่สำเร็จ: {e}")
        return False
    ok = "5" in out
    print(f"  {'✓' if ok else '?'} {client.label} ตอบใน {time.time() - t0:.1f} วินาที: {out.strip()[:120]}")
    info = client.last_info
    if info.get("tokens_per_s"):
        print(f"    ความเร็ว ~{info['tokens_per_s']:g} token/วินาที · โหลดโมเดล {info.get('load_s', 0):g} วินาที "
              "(ดูว่าใช้การ์ดจอเต็มที่ไหม: ollama ps → PROCESSOR ควรเป็น 100% GPU)")
    return True


def _resolved() -> dict | None:
    from hrbot.llm_writer import resolve_settings

    cfg, why = resolve_settings(load_settings()["llm"])
    if cfg is None:
        print(f"ยังใช้ LLM ไม่ได้: {why}")
    return cfg


def check_llm() -> int:
    cfg = _resolved()
    return 0 if cfg and test_call(cfg) else 1


def models() -> int:
    cfg = _resolved()
    if not cfg:
        return 1
    if cfg["provider"] == "ollama":
        return _local_models(cfg)
    try:
        names = list_models(cfg)
    except Exception as e:
        print(f"ดึงรายชื่อรุ่นไม่ได้: {e}")
        return 1
    current = resolve_llm_config(cfg).get("model")
    print(f"รุ่นที่ใช้ได้ ({cfg['provider']}) — ตอนนี้ตั้งไว้: {current}")
    for n in names:
        print(("  * " if n == current else "    ") + n)
    return 0


def _local_models(cfg: dict) -> int:
    try:
        tags = ollama_tags(cfg.get("base_url") or "")
    except RuntimeError as e:
        print(e)
        return 1
    current = cfg.get("model") or pick_local_model([m["name"] for m in tags])
    print(f"โมเดลใน Ollama ({ollama_base(cfg.get('base_url') or '')}) — ตอนนี้ใช้: {current or '(ยังไม่มี)'}")
    for m in tags:
        mark = "  * " if same_model(m["name"], current) else "    "
        print(f"{mark}{m['name']:<44} {m['size_gb']:>5g} GB  {m['params']} {m['quant']}")
    if not tags:
        print("  ยังไม่มีโมเดล ลองติดตั้ง:\n    " + SUGGEST_LOCAL)
    return 0


def _setup_ollama(llm: dict) -> str | None:
    """Ollama: no key — check the server, list installed models with their size, return the chosen model."""
    while True:
        try:
            tags = ollama_tags(llm["base_url"])
            break
        except RuntimeError as e:
            print(f"  {e}")
            other = _ask("  ถ้า Ollama อยู่ที่อื่น พิมพ์ที่อยู่ (เช่น 127.0.0.1:11434) หรือกด Enter เพื่อยกเลิก", "")
            if not other:
                return None
            llm["base_url"] = other
    tags = [m for m in tags if is_chat_model(m["name"])]      # embedding / OCR models cannot answer questions
    if not tags:
        print("  Ollama ยังไม่มีโมเดลสำหรับแชท ติดตั้งก่อน แล้วรัน python -m hrbot setup อีกครั้ง:\n    " + SUGGEST_LOCAL)
        return None
    names = [m["name"] for m in tags]
    rec = pick_local_model(names)
    print(f"\nโมเดลใน Ollama ({ollama_base(llm['base_url'])}):")
    for i, m in enumerate(tags, start=1):
        print(f"  {i:>2}) {m['name']:<44} {m['size_gb']:>5g} GB  {m['params']}{'   ← แนะนำ' if m['name'] == rec else ''}")
    print("  (การ์ดจอ 16 GB: เลือกโมเดลที่ไฟล์เล็กกว่า ~14 GB จะรันบนการ์ดจอได้ทั้งตัว เร็วกว่ามาก)")
    pick = _ask("โมเดลที่จะใช้ (พิมพ์เลขลำดับหรือชื่อ)", rec)
    if pick.isdigit() and 1 <= int(pick) <= len(names):
        pick = names[int(pick) - 1]
    return pick or None


def run() -> int:
    load_env()
    print("ตั้งค่า LLM ให้แชทบอท HR  (กด Enter = ใช้ค่าในวงเล็บ, Ctrl+C = ยกเลิก)\n")
    for i, k in enumerate(ORDER, start=1):
        p = PROVIDERS[k]
        need = f"ต้องมี {p['api_key_env']}" if p.get("api_key_env") else "ไม่ต้องมี key"
        print(f"  {i}) {p['label']:<52} {need}")
    try:
        idx = int(_ask("\nเลือก provider", "3")) - 1
        prov = ORDER[idx]
    except (ValueError, IndexError):
        print("เลือกไม่ถูกต้อง")
        return 1
    p = PROVIDERS[prov]
    llm = {"enabled": True, "provider": prov, "model": "", "base_url": "", "api_key_env": "", "default_mode": "llm"}

    if prov == "openai_compat":
        llm["base_url"] = _ask("base URL ของ API (ลงท้าย /v1)", "")
        if not llm["base_url"]:
            print("ต้องระบุ base URL")
            return 1
        llm["api_key_env"] = _ask("ชื่อตัวแปรเก็บ key ใน .env", "LLM_API_KEY")
    if prov == "ollama":
        pick = _setup_ollama(llm)
        if not pick:
            return 1
        llm["model"] = pick
        return _finish(llm, pick)

    key_env = llm["api_key_env"] or p.get("api_key_env", "")
    if key_env:
        if has(key_env) and _yes(f"พบ {key_env} อยู่แล้ว (ใน .env หรือ environment) ใช้ค่าเดิม?"):
            pass
        else:
            if p.get("signup"):
                print(f"  สร้าง key ได้ที่ {p['signup']}")
            key = getpass.getpass(f"วาง {key_env} (ตัวอักษรจะไม่แสดงบนจอ): ").strip()
            if not key:
                print("ไม่ได้ใส่ key — ยกเลิก")
                return 1
            path = set_var(key_env, key)
            print(f"  บันทึก {key_env} ลง {path.name} แล้ว (ไฟล์นี้อยู่ใน .gitignore ห้ามส่งให้ใคร)")
    elif prov == "claude_code":
        print("  ใช้บัญชีที่ล็อกอิน Claude Code ไว้ (ถ้ายังไม่ล็อกอิน ให้รัน `claude` ก่อน)")

    default_model = resolve_llm_config({"provider": prov, "base_url": llm["base_url"]}).get("model", "")
    names = []
    if _yes("ดึงรายชื่อรุ่นที่ key นี้ใช้ได้?", True):
        try:
            names = list_models({"provider": prov, "base_url": llm["base_url"], "api_key_env": llm["api_key_env"]})
        except Exception as e:
            print(f"  ดึงรายชื่อไม่ได้ ({str(e)[:120]}) — ใช้ชื่อรุ่นที่พิมพ์เองได้")
        for i, n in enumerate(names[:40], start=1):
            print(f"  {i:>2}) {n}{'   ← แนะนำ' if n == default_model else ''}")
        if len(names) > 40:
            print(f"  ... และอีก {len(names) - 40} รุ่น (ดูทั้งหมดด้วย python -m hrbot models)")
    pick = _ask("รุ่นที่จะใช้ (พิมพ์เลขลำดับหรือชื่อรุ่น)", default_model)
    if pick.isdigit() and names and 1 <= int(pick) <= len(names):
        pick = names[int(pick) - 1]
    if not pick:
        print("ต้องระบุรุ่น (เช่นชื่อโมเดลใน Ollama)")
        return 1
    llm["model"] = pick if pick != default_model else ""
    return _finish(llm, pick)


def _finish(llm: dict, pick: str) -> int:
    llm["default_mode"] = "llm" if _yes("ให้หน้าเว็บเริ่มที่โหมด LLM เลย?", True) else "rules"

    print("\nทดสอบเรียก 1 ครั้ง" + (" (ครั้งแรกต้องโหลดโมเดลเข้าการ์ดจอ อาจใช้เวลาสักครู่)" if llm["provider"] == "ollama" else "") + "...")
    ok = test_call({**llm, "model": pick})
    path = write_settings(llm)
    print(f"\nบันทึกค่าลง {path.name} แล้ว" + (" (ไฟล์เดิมสำรองไว้ที่ hrbot.toml.bak)" if path.with_suffix(".toml.bak").exists() else ""))
    if ok:
        print("เปิดใช้:  python -m hrbot   แล้วเลือก \"ตอบด้วย: LLM\" เหนือช่องพิมพ์")
    else:
        print("ยังเรียกไม่สำเร็จ — ตรวจ key/รุ่นแล้วรัน  python -m hrbot check-llm  อีกครั้ง (แชทบอทยังใช้โหมดระบบกฎได้ตามปกติ)")
    return 0 if ok else 1


def main(cmd: str) -> int:
    try:
        return {"setup": run, "check-llm": check_llm, "models": models}[cmd]()
    except KeyboardInterrupt:
        print("\nยกเลิก")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "setup"))
