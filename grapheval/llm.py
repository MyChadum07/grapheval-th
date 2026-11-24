"""Minimal LLM client (stdlib only) with disk cache, call quota, per-stage switches and parallel calls.

Backends
  claude_code    : Claude Code CLI in headless mode (`claude -p`) - uses your Claude Code login
                   (Pro/Max/Team/Enterprise subscription or Console), no API key needed in this project
  anthropic      : Claude Messages API            env ANTHROPIC_API_KEY
  openai_compat  : any /v1/chat/completions API   env LLM_API_KEY (or OPENAI_API_KEY) + base_url
                   e.g. Typhoon (Thai LLM), vLLM, LM Studio
  ollama         : Ollama's own API (/api/chat) on this computer, no key; $OLLAMA_HOST or 127.0.0.1:11434.
                   Sends num_ctx / keep_alive, turns "thinking" off for models that think (think = "auto")
  offline        : no LLM; callers use rule/template fallbacks

Providers ([llm] provider = "...") are presets that fill backend / base_url / model / key variable:
  anthropic, openai, typhoon, gemini, ollama, claude_code, openai_compat
Keys are read from the environment or from a `.env` file at the project root (see grapheval/envfile.py).

Stages that may use the LLM (config [llm].stages):
  extract  - entity extraction for the Knowledge Graph
  rephrase - rewrite template questions into natural Thai
  answer   - the RAG chatbot generates answers (instead of extractive answers)
  judge    - LLM-as-judge for chatbot answers
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

DEFAULT_MODELS = {"anthropic": "claude-sonnet-5-5", "openai_compat": "", "claude_code": "sonnet", "ollama": ""}

# Provider presets — model names change over time: `python -m hrbot models` lists what your key can use.
PROVIDERS: dict[str, dict] = {
    "anthropic": {"label": "Claude API (Anthropic)", "backend": "anthropic", "model": "claude-haiku-5-5",
                  "api_key_env": "ANTHROPIC_API_KEY", "signup": "https://console.anthropic.com/settings/keys"},
    "openai": {"label": "OpenAI", "backend": "openai_compat", "base_url": "https://api.openai.com/v1",
               "model": "gpt-6-luna", "api_key_env": "OPENAI_API_KEY", "token_param": "max_completion_tokens",
               "send_temperature": False, "extra": {"reasoning_effort": "low"}, "min_tokens": 2048,
               "signup": "https://platform.openai.com/api-keys"},   # reasoning tokens count toward the limit
    "typhoon": {"label": "Typhoon (SCB 10X — โมเดลภาษาไทย)", "backend": "openai_compat",
                "base_url": "https://api.opentyphoon.ai/v1", "model": "typhoon-v2.5-30b-a3b-instruct",
                "api_key_env": "TYPHOON_API_KEY", "signup": "https://playground.opentyphoon.ai"},
    "gemini": {"label": "Google Gemini", "backend": "openai_compat",
               "base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "model": "gemini-3.8-flash",
               "api_key_env": "GEMINI_API_KEY", "extra": {"reasoning_effort": "low"}, "min_tokens": 2048,
               "signup": "https://aistudio.google.com/apikey"},
    "ollama": {"label": "Ollama (โมเดลบนเครื่องนี้ ใช้การ์ดจอ ไม่ต้องมี key)", "backend": "ollama",
               "base_url": "", "model": "", "api_key_env": "", "signup": "https://ollama.com/download"},
    "claude_code": {"label": "Claude Code (ใช้บัญชีที่ล็อกอินไว้ ไม่ต้องมี key)", "backend": "claude_code",
                    "model": "haiku", "api_key_env": ""},
    "openai_compat": {"label": "API อื่นที่เข้ากันได้กับ OpenAI (เช่น gateway ขององค์กร, vLLM)", "backend": "openai_compat",
                      "model": "", "api_key_env": "LLM_API_KEY"},
}


def resolve_llm_config(cfg_llm: dict) -> dict:
    """Fill backend/base_url/model/api_key_env from `provider` (explicit non-empty values win, except backend)."""
    prov = (cfg_llm.get("provider") or "").strip()
    if not prov:
        return dict(cfg_llm)
    if prov not in PROVIDERS:
        raise LLMUnavailable(f"ไม่รู้จัก provider '{prov}' (เลือกได้: {', '.join(PROVIDERS)})")
    p = PROVIDERS[prov]
    out = dict(cfg_llm)
    out["backend"] = p["backend"]
    for k in ("base_url", "model", "api_key_env"):
        if not out.get(k):
            out[k] = p.get(k, "")
    for k in ("token_param", "send_temperature", "min_tokens"):
        if k in p and k not in cfg_llm:
            out[k] = p[k]
    out["extra"] = {**p.get("extra", {}), **(cfg_llm.get("extra") or {})}
    return out


def api_key_for(backend: str, provider: str = "", api_key_env: str = "") -> str:
    """The key to send. A named variable is the only one used, so one provider's key never goes to another's URL;
    presets without a key (ollama, claude_code) send none; old configs without a provider keep the legacy fallbacks."""
    if api_key_env:
        return os.environ.get(api_key_env, "")
    if provider:
        return ""
    names = {"anthropic": ["ANTHROPIC_API_KEY"], "openai_compat": ["LLM_API_KEY", "OPENAI_API_KEY"]}.get(backend, [])
    return next((os.environ[n] for n in names if os.environ.get(n)), "")


# ---------------------------------------------------------------- Ollama (local models)
OLLAMA_DEFAULT = "http://127.0.0.1:11434"   # not "localhost": on Windows that may try IPv6 first and stall
_NON_CHAT = re.compile(r"embed|ocr|vision|translate|rerank", re.I)


def ollama_base(url: str = "") -> str:
    """Root URL of the Ollama server: config value, else $OLLAMA_HOST, else 127.0.0.1:11434 (an OpenAI-style /v1 is ok)."""
    u = (url or os.environ.get("OLLAMA_HOST") or OLLAMA_DEFAULT).strip().rstrip("/")
    if "://" not in u:
        u = "http://" + u
    u = re.sub(r"/v1$", "", u).replace("://0.0.0.0", "://127.0.0.1").replace("://localhost", "://127.0.0.1")
    if u.startswith("http://") and not re.search(r":\d+$", u.split("://", 1)[1].split("/", 1)[0]):
        u += ":11434"
    return u


def _local_open(req, timeout: float):
    """urlopen without proxies: traffic to this computer must not go through a corporate proxy."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout)


def ollama_tags(base_url: str = "", timeout: float = 5) -> list[dict]:
    """Installed models [{"name", "size_gb", "params", "quant"}]; RuntimeError when Ollama is not running."""
    base = ollama_base(base_url)
    try:
        with _local_open(urllib.request.Request(base + "/api/tags"), timeout) as r:
            data = json.loads(r.read().decode())
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise RuntimeError(f"เชื่อมต่อ Ollama ที่ {base} ไม่ได้ — ติดตั้งจาก https://ollama.com/download "
                           f"แล้วเปิดโปรแกรม Ollama ไว้ ({e})") from e
    out = []
    for m in data.get("models", []):
        d = m.get("details") or {}
        out.append({"name": m.get("name") or m.get("model") or "", "size_gb": round((m.get("size") or 0) / 1e9, 1),
                    "params": d.get("parameter_size", ""), "quant": d.get("quantization_level", "")})
    return [m for m in out if m["name"]]


def is_chat_model(name: str) -> bool:
    return not _NON_CHAT.search(name)


def pick_local_model(names: list[str]) -> str:
    """A Thai Typhoon chat model if one is installed, else the first chat model (Ollama lists newest first)."""
    chat = [n for n in names if is_chat_model(n)]
    return next((n for n in chat if "typhoon" in n.lower()), chat[0] if chat else "")


def same_model(a: str, b: str) -> bool:
    return a.removesuffix(":latest") == b.removesuffix(":latest")


_THINK = re.compile(r"<think>.*?</think>\s*", re.S)


def strip_think(text: str) -> str:
    """Drop a reasoning model's <think>…</think> block (some local models put it inside the answer)."""
    t = _THINK.sub("", text or "")
    if "</think>" in t:          # the opening tag was part of the prompt template
        t = t.split("</think>", 1)[1]
    if "<think>" in t:           # cut off while still thinking
        t = t.split("<think>", 1)[0]
    return t.strip()


ALL_STAGES = ("extract", "rephrase", "answer", "judge")
BACKENDS = ("offline", "claude_code", "anthropic", "openai_compat", "ollama")

# Replaces Claude Code's default (coding-agent) system prompt so each call is a plain completion.
CLAUDE_CODE_SYSTEM = ("You are a careful assistant for a Thai HR evaluation pipeline. "
                      "Follow the user's instructions exactly, use only the information given, "
                      "and when asked for JSON reply with JSON only.")


class LLMUnavailable(RuntimeError):
    pass


def pmap(fn, items: list, workers: int = 1, label: str = "") -> list:
    """Ordered parallel map with a simple progress line (threads; LLM calls are I/O bound)."""
    items = list(items)
    n = len(items)
    if n == 0:
        return []
    done = [0]
    lock = threading.Lock()
    step = max(1, n // 10)

    def run(x):
        r = fn(x)
        if label:
            with lock:
                done[0] += 1
                if done[0] % step == 0 or done[0] == n:
                    print(f"    {label}: {done[0]}/{n}", flush=True)
        return r

    if workers <= 1 or n == 1:
        return [run(x) for x in items]
    with ThreadPoolExecutor(max_workers=workers) as ex:
        return list(ex.map(run, items))


class LLMClient:
    def __init__(self, cfg_llm: dict, cache_dir: str | Path | None = None):
        from grapheval.envfile import load_env

        load_env()   # keys from .env (never overrides variables already set)
        cfg_llm = resolve_llm_config(cfg_llm)
        self.provider = cfg_llm.get("provider") or ""
        self.api_key_env = cfg_llm.get("api_key_env") or ""
        self.token_param = cfg_llm.get("token_param", "max_tokens")
        self.send_temperature = cfg_llm.get("send_temperature", True)
        self.extra = dict(cfg_llm.get("extra") or {})
        self.backend = cfg_llm.get("backend", "offline")
        if self.backend not in BACKENDS:
            raise LLMUnavailable(f"ไม่รู้จัก backend '{self.backend}' (เลือกได้: {', '.join(BACKENDS)})")
        self.model = cfg_llm.get("model") or DEFAULT_MODELS.get(self.backend, "")
        self.base_url = (cfg_llm.get("base_url") or "").rstrip("/")
        self.temperature = float(cfg_llm.get("temperature", 0.3))
        self.max_tokens = max(int(cfg_llm.get("max_tokens", 1200)), int(cfg_llm.get("min_tokens", 0)))
        self.max_calls = int(cfg_llm.get("max_calls", 3000))
        self.concurrency = max(1, int(cfg_llm.get("concurrency", 4)))
        self.timeout = int(cfg_llm.get("timeout", 300))
        stages = cfg_llm.get("stages", list(ALL_STAGES))
        if isinstance(stages, str):
            stages = [s.strip() for s in stages.split(",") if s.strip()]
        bad = set(stages) - set(ALL_STAGES)
        if bad:
            raise LLMUnavailable(f"ไม่รู้จัก stage {sorted(bad)} (เลือกได้: {', '.join(ALL_STAGES)})")
        self.stages = tuple(stages)
        self.cache_dir = Path(cache_dir) if (cache_dir and cfg_llm.get("cache", True)) else None
        if self.cache_dir:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.calls = 0
        self.cache_hits = 0
        self.seconds = 0.0
        self.cost_usd = 0.0
        self._lock = threading.Lock()
        self.num_ctx = int(cfg_llm.get("num_ctx", 8192))          # ollama: context window (default server: 4k)
        self.keep_alive = cfg_llm.get("keep_alive", "30m")         # ollama: keep the model in VRAM between calls
        self.think = cfg_llm.get("think", "auto")                  # ollama: "auto" = no thinking for models that think
        self._caps: list | None = None
        self.last_info: dict = {}
        if self.backend == "ollama":
            self._init_ollama()
        if self.backend == "anthropic" and not self._key():
            raise LLMUnavailable(f"ยังไม่มี API key: ใส่ {self.api_key_env or 'ANTHROPIC_API_KEY'}=... ในไฟล์ .env "
                                 "(หรือรัน python -m hrbot setup)")
        if self.backend == "openai_compat" and (not self.base_url or not self.model):
            raise LLMUnavailable("ต้องกำหนด base_url และ model (ใน config หรือ hrbot.toml) "
                                 + ("— ดูชื่อรุ่นที่ใช้ได้ด้วย python -m hrbot models" if self.base_url else ""))
        if self.backend == "openai_compat" and self.api_key_env and not self._key() \
                and self.provider not in ("ollama",):
            raise LLMUnavailable(f"ยังไม่มี API key: ใส่ {self.api_key_env}=... ในไฟล์ .env (หรือรัน python -m hrbot setup)")
        if self.backend == "claude_code" and not self._claude_base_cmd():
            raise LLMUnavailable("ไม่พบคำสั่ง `claude` — ติดตั้ง Claude Code แล้วล็อกอินด้วย `claude` ก่อน "
                                 "(หรือกำหนด path ผ่าน env GRAPHEVAL_CLAUDE_BIN)")

    def _key(self) -> str:
        return api_key_for(self.backend, self.provider, self.api_key_env)

    def _init_ollama(self) -> None:
        """Check that Ollama runs and the model is pulled; pick an installed model when none is configured."""
        self.base_url = ollama_base(self.base_url)
        try:
            names = [m["name"] for m in ollama_tags(self.base_url)]
        except RuntimeError as e:
            raise LLMUnavailable(str(e)) from e
        if not self.model:
            self.model = pick_local_model(names)
            if not self.model:
                raise LLMUnavailable("Ollama ยังไม่มีโมเดล — รันเช่น  ollama pull scb10x/typhoon2.1-gemma3-12b")
        elif not any(same_model(self.model, n) for n in names):
            raise LLMUnavailable(f"ยังไม่มีโมเดล {self.model} ใน Ollama — รัน  ollama pull {self.model}"
                                 + (f"  (ที่มีอยู่: {', '.join(names[:6])})" if names else ""))

    def _ollama_think(self):
        """think = "auto": send false only to models that can think (a plain model may reject the field)."""
        t = self.think
        if isinstance(t, str) and t.lower() in ("true", "false"):
            t = t.lower() == "true"
        if t != "auto":
            return t
        if self._caps is None:
            try:
                info = self._post(self.base_url + "/api/show", {"model": self.model},
                                  {"content-type": "application/json"}, retries=1, timeout=15, local=True)
                self._caps = list(info.get("capabilities") or [])
            except Exception:
                self._caps = []
        return False if "thinking" in self._caps else None

    def warm_up(self) -> None:
        """Ollama: load the model into VRAM now (an empty prompt only loads it), so the first answer is quick."""
        if self.backend == "ollama":
            self._post(self.base_url + "/api/generate", {"model": self.model, "keep_alive": self.keep_alive},
                       {"content-type": "application/json"}, retries=1, timeout=max(self.timeout, 300), local=True)

    @property
    def enabled(self) -> bool:
        return self.backend != "offline"

    def uses(self, stage: str) -> bool:
        return self.enabled and stage in self.stages

    @property
    def label(self) -> str:
        return "offline (rule + template)" if not self.enabled else f"{self.backend}:{self.model}"

    def label_for(self, stage: str) -> str:
        return self.label if self.uses(stage) else "offline (rule + template)"

    # ------------------------------------------------------------------ public
    def complete(self, prompt: str, system: str | None = None, fmt: str | None = None) -> str:
        if not self.enabled:
            raise LLMUnavailable("LLM backend is offline")
        key = hashlib.sha256(json.dumps([self.backend, self.model, system, prompt, self.temperature] + ([fmt] if fmt else []),
                                        ensure_ascii=False).encode()).hexdigest()
        if self.cache_dir and (self.cache_dir / f"{key}.json").exists():
            with self._lock:
                self.cache_hits += 1
            return json.loads((self.cache_dir / f"{key}.json").read_text("utf-8"))["text"]
        with self._lock:
            if self.calls >= self.max_calls and self.backend != "ollama":   # the cap guards paid quota only
                raise LLMUnavailable(f"ถึงเพดาน max_calls={self.max_calls} แล้ว (กันโควตาหมด)")
            self.calls += 1
        t0 = time.time()
        text = strip_think(self._call(prompt, system, **({"fmt": fmt} if fmt else {})))
        with self._lock:
            self.seconds += time.time() - t0
        if self.cache_dir:
            (self.cache_dir / f"{key}.json").write_text(json.dumps({"text": text}, ensure_ascii=False), "utf-8")
        return text

    def complete_json(self, prompt: str, system: str | None = None) -> dict:
        return parse_json(self.complete(prompt, system, fmt="json" if self.backend == "ollama" else None))

    def map(self, fn, items: list, label: str = "") -> list:
        return pmap(fn, items, self.concurrency, label)

    def stats(self) -> dict:
        out = {"backend": self.backend, "model": self.model, "stages": list(self.stages) if self.enabled else [],
               "api_calls": self.calls, "cache_hits": self.cache_hits, "api_seconds": round(self.seconds, 1)}
        if self.backend == "claude_code":
            out["estimated_cost_usd"] = round(self.cost_usd, 4)
        return out

    # ------------------------------------------------------------------ backends
    def _call(self, prompt: str, system: str | None, fmt: str | None = None) -> str:
        if self.backend == "ollama":
            return self._call_ollama(prompt, system, fmt)
        if self.backend == "claude_code":
            return self._call_claude_code(prompt, system)
        if self.backend == "anthropic":
            url = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/") + "/v1/messages"
            body = {"model": self.model, "max_tokens": self.max_tokens, "temperature": self.temperature,
                    "messages": [{"role": "user", "content": prompt}]}
            if system:
                body["system"] = system
            headers = {"x-api-key": self._key(), "anthropic-version": "2023-06-01",
                       "content-type": "application/json"}
            data = self._post(url, body, headers, timeout=self.timeout)
            return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        if self.backend == "openai_compat":
            url = self.base_url + "/chat/completions"
            msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
            body = {"model": self.model, "messages": msgs, self.token_param: self.max_tokens, **self.extra}
            if self.send_temperature:
                body["temperature"] = self.temperature
            headers = {"Authorization": f"Bearer {self._key() or 'not-needed'}", "content-type": "application/json"}
            data = self._post(url, body, headers, timeout=self.timeout)
            return data["choices"][0]["message"]["content"] or ""
        raise LLMUnavailable(f"unknown backend {self.backend}")

    def _call_ollama(self, prompt: str, system: str | None, fmt: str | None) -> str:
        msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        body = {"model": self.model, "messages": msgs, "stream": False, "keep_alive": self.keep_alive,
                "options": {"temperature": self.temperature, "num_predict": self.max_tokens, "num_ctx": self.num_ctx,
                            **(self.extra.get("options") or {})}}
        if fmt and not getattr(self, "_no_format", False):
            body["format"] = fmt
        think = self._ollama_think()
        if think is not None:
            body["think"] = think
        headers = {"content-type": "application/json"}
        timeout = max(self.timeout, 180)          # the first call also loads the model from disk
        try:
            data = self._post(self.base_url + "/api/chat", body, headers, retries=2, timeout=timeout, local=True)
        except RuntimeError as e:
            if "HTTP 400" not in str(e):
                raise
            if "format" in body and "sampler" in str(e):
                body.pop("format")                # JSON grammar fails on some models (gemma3, Ollama 0.40): the prompt asks for JSON anyway
                self._no_format = True
            elif "think" in body:
                body.pop("think")                 # this model does not accept the field: ask once more without it
                self._caps, self.think = [], None
            else:
                raise
            data =self._post(self.base_url + "/api/chat", body, headers, retries=2, timeout=timeout, local=True)
        ev, dur = data.get("eval_count") or 0, (data.get("eval_duration") or 0) / 1e9
        self.last_info = {"tokens_per_s": round(ev / dur, 1) if dur else None,
                          "load_s": round((data.get("load_duration") or 0) / 1e9, 1),
                          "done_reason": data.get("done_reason", "")}
        text = (data.get("message") or {}).get("content") or ""
        if not strip_think(text) and data.get("done_reason") == "length":
            raise RuntimeError("โมเดลใช้ token หมดก่อนได้คำตอบ (มักเป็นช่วงคิด) — ตั้ง think = false หรือเพิ่ม max_tokens ใน hrbot.toml")
        return text

    @staticmethod
    def _claude_base_cmd() -> list[str] | None:
        override = os.environ.get("GRAPHEVAL_CLAUDE_BIN")
        if override:
            return [override]
        exe = shutil.which("claude")
        return [exe] if exe else None

    def _call_claude_code(self, prompt: str, system: str | None, retries: int = 3) -> str:
        """One headless Claude Code call: no tools, no MCP, no saved session, prompt via stdin."""
        cmd = self._claude_base_cmd() + [
            "-p", "--output-format", "json", "--no-session-persistence",
            "--tools", "", "--strict-mcp-config",
            "--system-prompt", system or CLAUDE_CODE_SYSTEM,
        ]
        if self.model:
            cmd += ["--model", self.model]
        # run outside the project so this repo's CLAUDE.md / skills are not loaded into the prompt
        workdir = tempfile.gettempdir()
        last = ""
        for attempt in range(retries):
            try:
                p = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8",
                                   errors="replace", cwd=workdir, timeout=self.timeout)
            except subprocess.TimeoutExpired:
                last = f"timeout after {self.timeout}s"
                continue
            try:
                data = json.loads(p.stdout.strip().splitlines()[-1]) if p.stdout.strip() else {}
            except json.JSONDecodeError:
                data = {}
            if p.returncode == 0 and data and not data.get("is_error"):
                with self._lock:
                    self.cost_usd += float(data.get("total_cost_usd") or 0)
                return str(data.get("result", ""))
            last = (data.get("result") if data else "") or p.stderr.strip() or p.stdout.strip()
            low = last.lower()
            if any(s in low for s in ("not logged in", "login", "authentication", "invalid api key")):
                raise LLMUnavailable(f"Claude Code ยังไม่ได้ล็อกอิน: รัน `claude` แล้วล็อกอินก่อน ({last[:200]})")
            if any(s in low for s in ("usage limit", "rate limit", "overloaded", "529", "429")):
                time.sleep(10 * (attempt + 1))
            else:
                time.sleep(2 * (attempt + 1))
        raise RuntimeError(f"claude -p failed: {last[:300]}")

    @staticmethod
    def _post(url: str, body: dict, headers: dict, retries: int = 4, timeout: float = 120, local: bool = False) -> dict:
        payload = json.dumps(body).encode()
        for attempt in range(retries):
            req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
            try:
                with (_local_open(req, timeout) if local else urllib.request.urlopen(req, timeout=timeout)) as r:
                    return json.loads(r.read().decode())
            except urllib.error.HTTPError as e:
                if e.code in (429, 500, 502, 503, 529) and attempt < retries - 1:
                    time.sleep(2 ** attempt * 2)
                    continue
                hint = {401: "API key ไม่ถูกต้องหรือหมดอายุ", 403: "key นี้ไม่มีสิทธิ์ใช้รุ่นหรือบริการนี้",
                        404: "ไม่พบรุ่นหรือ URL นี้ (ดูชื่อรุ่นด้วย python -m hrbot models)",
                        429: "เกินโควตา/อัตราการเรียก", 400: "รูปแบบคำขอไม่ถูกต้อง (อาจเป็นชื่อรุ่นหรือพารามิเตอร์)"}.get(e.code, "")
                raise RuntimeError(f"LLM HTTP {e.code}{' — ' + hint if hint else ''}: {e.read().decode()[:300]}") from e
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                if attempt < retries - 1:
                    time.sleep(0.5 if local else 2 ** attempt)
                    continue
                where = " (Ollama ยังเปิดอยู่ไหม?)" if local else ""
                raise RuntimeError(f"LLM connection error{where}: {e}") from e
        raise RuntimeError("LLM request failed")


class MockLLM(LLMClient):
    """Deterministic stand-in for tests: `responder(prompt) -> str`."""

    def __init__(self, responder, stages=ALL_STAGES, concurrency: int = 1):
        self.backend, self.model, self.responder = "mock", "mock", responder
        self.cache_dir, self.calls, self.cache_hits, self.seconds, self.max_calls = None, 0, 0, 0.0, 10**9
        self.temperature, self.max_tokens, self.base_url, self.cost_usd = 0.0, 0, "", 0.0
        self.stages, self.concurrency, self._lock, self.timeout = tuple(stages), concurrency, threading.Lock(), 60

    def _call(self, prompt, system):
        return self.responder(prompt)


def parse_json(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise
        return json.loads(m.group(0))


def list_models(cfg_llm: dict) -> list[str]:
    """Model ids the configured key can use (GET /v1/models)."""
    from grapheval.envfile import load_env

    load_env()
    c = resolve_llm_config(cfg_llm)
    backend = c.get("backend", "offline")
    if backend == "claude_code":
        return ["haiku", "sonnet", "opus"]
    if backend == "ollama":
        return [m["name"] for m in ollama_tags(c.get("base_url") or "")]
    key = api_key_for(backend, c.get("provider") or "", c.get("api_key_env") or "")
    if backend == "anthropic":
        url = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/") + "/v1/models?limit=100"
        headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
    elif backend == "openai_compat":
        url = (c.get("base_url") or "").rstrip("/") + "/models"
        headers = {"Authorization": f"Bearer {key or 'not-needed'}"}
    else:
        return []
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code}: {e.read().decode()[:200]}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"เชื่อมต่อ {url} ไม่ได้: {e}") from e
    items = data.get("data", data.get("models", []))
    return sorted({(m.get("id") or m.get("name") or "").removeprefix("models/") for m in items if isinstance(m, dict)} - {""})


def make_client(cfg: dict, cache_dir: str | Path | None = None) -> LLMClient:
    return LLMClient(cfg["llm"], cache_dir)
