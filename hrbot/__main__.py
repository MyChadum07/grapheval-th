"""python -m hrbot  — เปิดแชทบอท HR (http://127.0.0.1:8000) + บริการ GraphEval-TH (http://127.0.0.1:8100) แล้วเปิดเบราว์เซอร์

ตัวเลือก:  --port 8000  --grapheval-port 8100  --no-grapheval  --no-browser  --config config.company.toml
คำสั่งย่อย: python -m hrbot setup      ตั้งค่า LLM (เลือก provider + วาง API key + ทดสอบ)
           python -m hrbot check-llm  ทดสอบ LLM ตาม hrbot.toml 1 ครั้ง
           python -m hrbot models     ดูรายชื่อรุ่นที่ key ใช้ได้
"""
from __future__ import annotations

import argparse
import threading
import time
import webbrowser

from hrbot import ROOT


def main(argv=None) -> int:
    import sys

    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ("setup", "check-llm", "models"):
        from hrbot.setup_wizard import main as wizard

        return wizard(argv[0])
    ap = argparse.ArgumentParser(prog="hrbot", description="แชทบอท HR ของบริษัทจำลอง + โหมดเชื่อม GraphEval-TH")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--grapheval-port", type=int, default=8100)
    ap.add_argument("--no-grapheval", action="store_true", help="เปิดเฉพาะแชทบอท (ไม่มีโหมดเชื่อมต่อ)")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--config", default=str(ROOT / "config.company.toml"), help="config ของ GraphEval-TH สำหรับบริษัทนี้")
    a = ap.parse_args(argv)

    from hrbot.server import serve as serve_bot

    ge_url = f"http://{a.host}:{a.grapheval_port}"
    bot_url = f"http://{a.host}:{a.port}"
    bot_httpd = serve_bot(a.host, a.port, ge_url, block=False)
    writer = bot_httpd.app.bot.writer
    info = writer.describe()
    if info["available"]:
        print(f"โหมด LLM พร้อม: {info['provider_label']} · รุ่น {info['model']} "
              f"— สลับ ระบบกฎ/LLM ได้เหนือช่องพิมพ์ (ทดสอบด้วย python -m hrbot check-llm)", flush=True)
        if info["local"]:
            print("  กำลังโหลดโมเดลเข้าการ์ดจอ (ครั้งแรกอาจใช้เวลาสักครู่)...", flush=True)
            writer.warm_up(lambda sec, err: print(
                f"  โหลดโมเดลไม่สำเร็จ: {err}" if err else f"  โหลดโมเดลเสร็จใน {sec:.0f} วินาที พร้อมตอบ", flush=True))
    else:
        print(f"โหมด LLM ยังไม่เปิด: {writer.error}", flush=True)
    if not a.no_grapheval:
        from grapheval import ontology
        from grapheval.config import load_config
        from grapheval.service import serve as serve_ge

        cfg = load_config(a.config)
        ontology.configure(cfg)
        serve_ge(cfg, a.host, a.grapheval_port, f"{bot_url}/api/chat", block=False)
    print(f"\nเปิดหน้าแชทบอท: {bot_url}   (กด Ctrl+C เพื่อหยุด)", flush=True)
    if not a.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(bot_url)).start()
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        print("\nหยุดแล้ว")
        bot_httpd.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
