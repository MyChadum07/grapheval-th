"""API/LLM configuration: .env keys, provider presets, hrbot LLM mode (no real API calls — a local fake server)."""
import json
import os
import socket
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from grapheval import envfile
from grapheval.llm import PROVIDERS, LLMClient, LLMUnavailable, list_models, resolve_llm_config

KEYS = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "TYPHOON_API_KEY", "GEMINI_API_KEY", "LLM_API_KEY")


def _closed_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture()
def clean_env(monkeypatch):
    """No real keys (environment or .env) and no real Ollama on this computer leak into these tests."""
    for k in KEYS:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(envfile, "candidates", lambda: [])
    monkeypatch.setenv("OLLAMA_HOST", f"127.0.0.1:{_closed_port()}")
    return monkeypatch


class FakeLLM(BaseHTTPRequestHandler):
    """OpenAI-compatible stub: echoes the first line of the HR facts, or invents a number when told to."""
    bad = False
    seen: list = []
    reply = None          # fixed answer for a test, instead of the echoed facts

    def log_message(self, *a):
        pass

    def _send(self, obj):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        self._send({"data": [{"id": "fake-b"}, {"id": "fake-a"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeLLM.seen.append({"body": body, "auth": self.headers.get("Authorization")})
        prompt = body["messages"][-1]["content"]
        first = prompt.split("<ข้อมูลจากระบบHR>\n", 1)[1].split("\n", 1)[0]
        text = "คุณเหลือวันลาพักผ่อนประจำปี 99 วันค่ะ" if FakeLLM.bad else first + " ค่ะ\n• เรียบเรียงโดยโมเดลทดสอบ"
        self._send({"choices": [{"message": {"content": FakeLLM.reply or text}}]})


@pytest.fixture()
def fake_server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeLLM)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    FakeLLM.bad, FakeLLM.seen, FakeLLM.reply = False, [], None
    yield f"http://127.0.0.1:{srv.server_address[1]}/v1"
    srv.shutdown()


def test_env_file(tmp_path, clean_env):
    p = tmp_path / ".env"
    p.write_text('# comment\nTYPHOON_API_KEY="abc 123"\nOPENAI_API_KEY=   # empty\nexport LLM_API_KEY=xyz  # note\n', "utf-8")
    assert envfile.parse(p.read_text("utf-8")) == {"TYPHOON_API_KEY": "abc 123", "OPENAI_API_KEY": "", "LLM_API_KEY": "xyz"}
    clean_env.setenv("LLM_API_KEY", "already-set")
    names = envfile.load_env([p])
    assert names == ["TYPHOON_API_KEY"] and os.environ["LLM_API_KEY"] == "already-set"   # never overrides
    envfile.set_var("GEMINI_API_KEY", "g1", p)
    envfile.set_var("GEMINI_API_KEY", "g2", p)
    assert p.read_text("utf-8").count("GEMINI_API_KEY=") == 1 and "g2" in p.read_text("utf-8")


def test_provider_presets(clean_env):
    o = resolve_llm_config({"provider": "openai", "model": ""})
    assert o["backend"] == "openai_compat" and o["base_url"].startswith("https://api.openai.com")
    assert o["token_param"] == "max_completion_tokens" and o["send_temperature"] is False
    assert resolve_llm_config({"provider": "typhoon"})["base_url"] == "https://api.opentyphoon.ai/v1"
    assert resolve_llm_config({"provider": "typhoon", "model": "my-model"})["model"] == "my-model"
    assert resolve_llm_config({"backend": "offline"}) == {"backend": "offline"}   # no provider: unchanged
    with pytest.raises(LLMUnavailable):
        resolve_llm_config({"provider": "nope"})
    with pytest.raises(LLMUnavailable, match="TYPHOON_API_KEY"):
        LLMClient({"provider": "typhoon"})
    assert set(PROVIDERS) >= {"anthropic", "openai", "typhoon", "gemini", "ollama", "claude_code", "openai_compat"}


def test_keys_never_cross_providers(clean_env):
    from grapheval.llm import api_key_for
    clean_env.setenv("OPENAI_API_KEY", "sk-openai")
    with pytest.raises(LLMUnavailable, match="TYPHOON_API_KEY"):          # not silently sent to Typhoon
        LLMClient({"provider": "typhoon"})
    assert api_key_for("openai_compat", "ollama", "") == ""              # local model: no key at all
    assert api_key_for("openai_compat", "", "") == "sk-openai"           # old configs without a provider still work
    assert api_key_for("ollama", "ollama", "") == ""                     # Ollama is never sent a key


def test_openai_request_shape(clean_env, monkeypatch):
    clean_env.setenv("OPENAI_API_KEY", "sk-test")
    seen = {}

    def fake_post(url, body, headers, retries=4, **kw):
        seen.update(url=url, body=body, headers=headers)
        return {"choices": [{"message": {"content": "ok"}}]}

    c = LLMClient({"provider": "openai", "temperature": 0.3, "max_tokens": 500})
    monkeypatch.setattr(LLMClient, "_post", staticmethod(fake_post))
    assert c.complete("hi") == "ok"
    b = seen["body"]
    assert seen["url"].endswith("/chat/completions") and seen["headers"]["Authorization"] == "Bearer sk-test"
    assert b["max_completion_tokens"] == 2048 and "max_tokens" not in b and "temperature" not in b   # min for reasoning
    assert b["reasoning_effort"] == "low"


def test_auto_settings(clean_env):
    from hrbot.llm_writer import resolve_settings
    cfg, why = resolve_settings({"enabled": "auto", "provider": "auto"})
    assert cfg is None and "API key" in why
    clean_env.setenv("TYPHOON_API_KEY", "t")
    cfg, _ = resolve_settings({"enabled": "auto", "provider": "auto"})
    assert cfg["provider"] == "typhoon"
    assert resolve_settings({"enabled": False, "provider": "typhoon"})[0] is None


def test_tidy_llm_formatting():
    from hrbot.llm_writer import numbers, tidy
    raw = "```\n## คำตอบ\n**คุณเหลือ ๔ วันทำการค่ะ** [HR-LV-03 ข้อ 3.3]\n- ใช้ไป 4 วัน\n2. รออนุมัติ 2 วัน (ระเบียบ HR-LV-08 ข้อ 2.4)\n```"
    assert tidy(raw) == ("คำตอบ\nคุณเหลือ 4 วันทำการค่ะ (HR-LV-03 ข้อ 3.3)\n• ใช้ไป 4 วัน\n"
                         "• รออนุมัติ 2 วัน (HR-LV-08 ข้อ 2.4)")
    assert numbers("สิทธิ์ 8 วัน (HR-LV-03 ข้อ 3.3)") == {8.0, 3.3}
    assert tidy("ơi แชทบอทยังไม่มีข้อมูลค่ะ") == "แชทบอทยังไม่มีข้อมูลค่ะ"


def test_settings_roundtrip(tmp_path):
    from hrbot.settings import DEFAULTS, load_settings, write_settings
    f = tmp_path / "hrbot.toml"
    write_settings({**DEFAULTS["llm"], "provider": "gemini", "enabled": True, "max_calls": 10}, f)
    s = load_settings(f)["llm"]
    assert s["provider"] == "gemini" and s["enabled"] is True and s["max_calls"] == 10


def _app(base_url, **extra):
    from hrbot.bot import HRBot
    from hrbot.server import App
    from hrbot.store import HRStore
    llm = {"enabled": True, "provider": "openai_compat", "base_url": base_url, "model": "fake-a", "api_key_env": "LLM_API_KEY",
           "default_mode": "llm", "cache": False, "guard_numbers": True, "temperature": 0.2, "max_tokens": 300,
           "timeout": 20, "max_calls": 50, **extra}
    return App(HRBot(HRStore(runtime_dir=tempfile.mkdtemp())), settings={"llm": llm})


def test_llm_mode_end_to_end(clean_env, fake_server):
    clean_env.setenv("LLM_API_KEY", "dummy")
    app = _app(fake_server)
    assert app.config()["llm"]["available"] and app.bot.answer_mode == "llm"
    out = app.bot.answer("ฉันเหลือวันลาพักร้อนกี่วัน", "E09")
    assert out["llm"]["used"] and "4 วันทำการ" in out["answer"] and "โมเดลทดสอบ" in out["answer"]
    assert FakeLLM.seen[-1]["auth"] == "Bearer dummy"
    assert out["selected_clauses"]                                  # evidence kept for GraphEval
    assert not app.bot.answer("ขอลาพักร้อน 21-22 ธ.ค.", "E09")["llm"]["used"]   # transactions stay rule-based
    assert not app.bot.answer("เงินเดือนของคุณธนพลเท่าไหร่", "E09")["llm"]["used"]   # privacy refusals too
    FakeLLM.bad = True
    out = app.bot.answer("ฉันเหลือวันลาพักร้อนกี่วัน", "E10")
    assert out["llm"].get("guard") and "99" not in out["answer"] and "2 วันทำการ" in out["answer"]
    rules = app.bot.answer("ฉันเหลือวันลาพักร้อนกี่วัน", "E09", mode="rules")
    assert "llm" not in rules
    assert list_models({"provider": "openai_compat", "base_url": fake_server, "api_key_env": "LLM_API_KEY"}) == ["fake-a", "fake-b"]


def test_paid_backend_keeps_max_calls(clean_env, fake_server):
    clean_env.setenv("LLM_API_KEY", "dummy")
    c = LLMClient({"provider": "openai_compat", "base_url": fake_server, "model": "fake-a",
                   "api_key_env": "LLM_API_KEY", "max_calls": 1, "cache": False})
    c.complete("<ข้อมูลจากระบบHR>\nก")
    with pytest.raises(LLMUnavailable, match="max_calls"):
        c.complete("<ข้อมูลจากระบบHR>\nข")


def test_live_run_records_llm_use(clean_env, fake_server):
    from grapheval.service import GraphEvalService
    from grapheval.target import TargetBot
    from hrbot.server import make_handler
    clean_env.setenv("LLM_API_KEY", "dummy")
    app = _app(fake_server)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        out = TargetBot(f"http://127.0.0.1:{httpd.server_address[1]}/api/chat", "E09").answer("ฉันเหลือวันลาพักร้อนกี่วัน")
        assert out["llm"]["used"] and "LLM:openai_compat/fake-a" in out["mode"]
    finally:
        httpd.shutdown()
    rows = [{"group": "persona", "template": "t", "correct": True, "llm_used": True, "llm_skipped": False,
             "llm_guard": False, "llm_seconds": 1.0, "llm_model": "fake-a", "bot_mode": "llm"},
            {"group": "persona", "template": "t", "correct": True, "llm_used": False, "llm_skipped": False,
             "llm_guard": True, "llm_seconds": 3.0, "llm_model": "fake-a", "bot_mode": "rules"},
            {"group": "persona", "template": "t", "correct": True, "llm_used": False, "llm_skipped": True,
             "llm_guard": False, "llm_seconds": None, "llm_model": None, "bot_mode": "rules"},
            {"group": "single", "template": None, "correct": False, "llm_used": None, "llm_skipped": False,
             "llm_guard": False, "llm_seconds": None, "llm_model": None, "bot_mode": "rules"}]
    s = GraphEvalService.summarize(rows)["llm"]
    assert (s["asked"], s["used"], s["fallback"], s["guard"], s["skipped"], s["rules_only"]) == (2, 1, 1, 1, 1, 1)
    assert s["avg_llm_seconds"] == 2.0 and s["models"] == {"fake-a": 2}


def test_off_topic_and_chat_style(clean_env, fake_server):
    clean_env.setenv("LLM_API_KEY", "dummy")
    app = _app(fake_server)
    rules = app.bot.answer("วันนี้กินอะไรดี", "E09", mode="rules")
    assert rules["intent"] == "off_topic" and "นอกขอบเขต" in rules["answer"] and not rules["selected_clauses"]
    assert "ยินดีค่ะ" in app.bot.answer("ขอบคุณมากครับ", "E09", mode="rules")["answer"]
    assert app.bot.answer("ลาป่วยกี่วันต้องมีใบรับรองแพทย์", "E09", mode="rules")["intent"] == "policy"
    out = app.bot.answer("ราคาทองวันนี้เท่าไหร่", "E09")              # LLM mode: friendly reply, no facts given
    assert out["intent"] == "off_topic" and out["llm"]["used"]
    assert "ไม่เกี่ยวกับงาน HR" in FakeLLM.seen[-1]["body"]["messages"][-1]["content"]
    FakeLLM.reply = "สวัสดีค่ะ คุณณัฐวุฒิคะ วันลาพักร้อนเหลือ 4 วันทำการค่ะ"
    out = app.bot.answer("ฉันเหลือวันลาพักร้อนกี่วัน", "E09")
    assert out["llm"]["used"] and out["answer"].startswith("วันลาพักร้อนเหลือ 4")   # no greeting / name opener
    FakeLLM.reply = "วันหยุดตามประเพณีถัดไปคือวันพ่อแห่งชาติ 5 ก.ย. 2569 ค่ะ"     # right day, wrong month
    out = app.bot.answer("วันหยุดถัดไปของฉันคือวันไหน", "E09")
    assert out["llm"].get("guard") and "ก.ย." not in out["answer"] and "5 ธ.ค." in out["answer"]
    assert app.bot.answer("วันหยุดของบริษัทในปีนี้มีวันไหนบ้าง", "E09")["llm"].get("skipped")   # date list stays exact
    FakeLLM.reply = "ลาเพื่อสมรสต้องกรอกแบบฟอร์ม HR-FM-01 ค่ะ"                   # a form code that does not exist
    out = app.bot.answer("แต่งงานลาได้กี่วัน", "E09")
    assert out["llm"].get("guard") and "HR-FM-01" not in out["answer"]


def test_llm_unavailable_falls_back(clean_env):
    app = _app("http://127.0.0.1:9/v1")          # no key in env -> writer unavailable
    assert not app.config()["llm"]["available"] and app.bot.answer_mode == "rules"
    out = app.bot.answer("ฉันเหลือวันลาพักร้อนกี่วัน", "E09", mode="llm")
    assert not out["llm"]["used"] and "4 วันทำการ" in out["answer"]



# ---------------------------------------------------------------- Ollama (local model on this computer)
class FakeOllama(BaseHTTPRequestHandler):
    """Ollama's own API: /api/tags, /api/show, /api/chat, /api/generate."""
    seen: list = []
    TAGS = [{"name": "nomic-embed-text:latest", "size": 274_000_000, "details": {"parameter_size": "137M"}},
            {"name": "qwen3.5:9b", "size": 6_600_000_000, "details": {"parameter_size": "9B", "quantization_level": "Q4_K_M"}},
            {"name": "scb10x/typhoon2.1-gemma3-12b:latest", "size": 7_800_000_000,
             "details": {"parameter_size": "12.2B", "quantization_level": "Q4_K_M"}},
            {"name": "strict:latest", "size": 1_000_000_000, "details": {}},
            {"name": "nogrammar:latest", "size": 1_000_000_000, "details": {}}]

    def log_message(self, *a):
        pass

    def _send(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        self._send({"models": FakeOllama.TAGS} if self.path == "/api/tags" else {"error": "not found"},
                   200 if self.path == "/api/tags" else 404)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeOllama.seen.append({"path": self.path, "body": body, "auth": self.headers.get("Authorization")})
        m = body.get("model", "")
        if self.path == "/api/show":
            return self._send({"capabilities": ["completion", "thinking"] if m.startswith("qwen3.5") else ["completion"]})
        if self.path == "/api/generate":
            return self._send({"model": m, "response": "", "done": True, "done_reason": "load"})
        if m.startswith("strict") and "think" in body:
            return self._send({"error": "think value \"false\" is not supported for this model"}, 400)
        if m.startswith("nogrammar") and "format" in body:      # gemma3 on Ollama 0.40
            return self._send({"error": "Failed to initialize samplers: std::exception"}, 400)
        prompt = body["messages"][-1]["content"]
        if m.startswith("nogrammar") and "JSON" in prompt:
            text = '```json\n{"ok": true, "sum": 5}\n```\nI have checked the sum.'
        elif body.get("format") == "json":
            text = '{"ok": true, "sum": 5, "word": "ลาป่วย"}'
        elif "<ข้อมูลจากระบบHR>" in prompt:
            text = prompt.split("<ข้อมูลจากระบบHR>\n", 1)[1].split("\n", 1)[0] + " ค่ะ"
        else:
            text = "5 พร้อมใช้งาน"
        if m.startswith("qwen3.5") and body.get("think") is not False:
            text = "<think>ลองคิดดู 99 วัน</think>\n" + text
        self._send({"model": m, "message": {"role": "assistant", "content": text}, "done": True, "done_reason": "stop",
                    "eval_count": 120, "eval_duration": 2_000_000_000, "load_duration": 1_500_000_000})


@pytest.fixture()
def fake_ollama(clean_env):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    FakeOllama.seen = []
    url = f"127.0.0.1:{srv.server_address[1]}"
    clean_env.setenv("OLLAMA_HOST", url)
    yield f"http://{url}"
    srv.shutdown()


def test_local_helpers(clean_env):
    from grapheval.llm import ollama_base, pick_local_model, strip_think
    clean_env.delenv("OLLAMA_HOST")
    assert ollama_base("") == "http://127.0.0.1:11434"
    assert ollama_base("http://localhost:11434/v1") == "http://127.0.0.1:11434"
    clean_env.setenv("OLLAMA_HOST", "0.0.0.0")                       # bind-all setting -> connect to this computer
    assert ollama_base("") == "http://127.0.0.1:11434"
    assert ollama_base("192.168.1.5:11500") == "http://192.168.1.5:11500"
    assert pick_local_model(["nomic-embed-text:latest", "llama3.2:latest", "scb10x/typhoon-ocr-7b",
                             "scb10x/typhoon2.1-gemma3-12b:latest"]) == "scb10x/typhoon2.1-gemma3-12b:latest"
    assert pick_local_model(["llama3.2:latest", "qwen3.5:9b"]) == "llama3.2:latest"
    assert pick_local_model(["scb10x/typhoon-ocr-3b"]) == ""
    assert strip_think("<think>คิด 99</think>\nเหลือ 4 วัน") == "เหลือ 4 วัน"
    assert strip_think("คิดอยู่</think>เหลือ 4 วัน") == "เหลือ 4 วัน"
    assert strip_think("เหลือ 4 วัน<think>ยังคิดไม่จบ") == "เหลือ 4 วัน"


def test_ollama_backend(fake_ollama):
    c = LLMClient({"provider": "ollama", "max_tokens": 500})
    assert c.backend == "ollama" and c.model == "scb10x/typhoon2.1-gemma3-12b:latest"   # Typhoon picked automatically
    assert c.complete("สวัสดี", "ระบบ") == "5 พร้อมใช้งาน"
    chat = [x for x in FakeOllama.seen if x["path"] == "/api/chat"][-1]
    b = chat["body"]
    assert b["stream"] is False and b["keep_alive"] == "30m" and "think" not in b and chat["auth"] is None
    assert b["options"] == {"temperature": 0.3, "num_predict": 500, "num_ctx": 8192}
    assert b["messages"][0] == {"role": "system", "content": "ระบบ"}
    assert c.last_info["tokens_per_s"] == 60.0 and c.last_info["load_s"] == 1.5
    assert c.complete_json("ตอบเป็น JSON")["sum"] == 5 and FakeOllama.seen[-1]["body"]["format"] == "json"

    q = LLMClient({"provider": "ollama", "model": "qwen3.5:9b"})              # a model that thinks
    assert q.complete("x") == "5 พร้อมใช้งาน" and FakeOllama.seen[-1]["body"]["think"] is False
    q2 = LLMClient({"provider": "ollama", "model": "qwen3.5:9b", "think": True, "cache": False})
    assert q2.complete("x") == "5 พร้อมใช้งาน"                                 # <think> block removed
    st = LLMClient({"provider": "ollama", "model": "strict", "think": False})  # rejects the field -> asked again
    assert st.complete("x") == "5 พร้อมใช้งาน" and "think" not in FakeOllama.seen[-1]["body"]
    ng = LLMClient({"provider": "ollama", "model": "nogrammar", "cache": False})   # JSON grammar fails -> prompt-only JSON
    assert ng.complete_json("ตอบเป็น JSON")["sum"] == 5 and "format" not in FakeOllama.seen[-1]["body"]
    assert ng.complete_json("ตอบเป็น JSON อีกครั้ง")["ok"] and "format" not in FakeOllama.seen[-1]["body"]

    free = LLMClient({"provider": "ollama", "max_calls": 1, "cache": False})   # no quota cap on a local model
    assert free.complete("ก") and free.complete("ข") and free.calls == 2

    with pytest.raises(LLMUnavailable, match="ollama pull llama9"):
        LLMClient({"provider": "ollama", "model": "llama9"})
    assert list_models({"provider": "ollama"})[2] == "scb10x/typhoon2.1-gemma3-12b:latest"


def test_ollama_not_running(clean_env):
    from hrbot.llm_writer import resolve_settings
    with pytest.raises(LLMUnavailable, match="ollama.com/download"):
        LLMClient({"provider": "ollama"})
    assert resolve_settings({"enabled": "auto", "provider": "auto"})[0] is None


def test_hrbot_with_local_model(fake_ollama):
    from hrbot.llm_writer import resolve_settings
    cfg, _ = resolve_settings({"enabled": "auto", "provider": "auto"})          # no key, Ollama running
    assert cfg["provider"] == "ollama"
    from hrbot.bot import HRBot
    from hrbot.server import App
    from hrbot.settings import DEFAULTS
    from hrbot.store import HRStore
    app = App(HRBot(HRStore(runtime_dir=tempfile.mkdtemp())), settings={"llm": {**DEFAULTS["llm"], "cache": False}})
    d = app.config()["llm"]
    assert d["available"] and d["local"] and d["provider"] == "ollama" and app.bot.answer_mode == "llm"
    out = app.bot.answer("ฉันเหลือวันลาพักร้อนกี่วัน", "E09")
    assert out["llm"]["used"] and "4 วันทำการ" in out["answer"] and "ollama/scb10x" in out["mode"]
    done = []
    app.bot.writer.warm_up(lambda sec, err: done.append(err))
    for _ in range(50):
        if done:
            break
        time.sleep(0.05)
    assert done == [None] and FakeOllama.seen[-1]["path"] == "/api/generate"
    assert FakeOllama.seen[-1]["body"] == {"model": "scb10x/typhoon2.1-gemma3-12b:latest", "keep_alive": "30m"}
