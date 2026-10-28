"""Minimal LLM client (stdlib only) with disk cache, call quota, per-stage switches and parallel calls.

Backends
  claude_code    : Claude Code CLI in headless mode (`claude -p`) - uses your Claude Code login
                   (Pro/Max/Team/Enterprise subscription or Console), no API key needed in this project
  anthropic      : Claude Messages API            env ANTHROPIC_API_KEY
  openai_compat  : any /v1/chat/completions API   env LLM_API_KEY (or OPENAI_API_KEY) + base_url
                   e.g. Typhoon (Thai LLM), Ollama, vLLM, LM Studio
  offline        : no LLM; callers use rule/template fallbacks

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

DEFAULT_MODELS = {"anthropic": "claude-sonnet-5-5", "openai_compat": "", "claude_code": "sonnet"}
ALL_STAGES = ("extract", "rephrase", "answer", "judge")
BACKENDS = ("offline", "claude_code", "anthropic", "openai_compat")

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
        self.backend = cfg_llm.get("backend", "offline")
        if self.backend not in BACKENDS:
            raise LLMUnavailable(f"ไม่รู้จัก backend '{self.backend}' (เลือกได้: {', '.join(BACKENDS)})")
        self.model = cfg_llm.get("model") or DEFAULT_MODELS.get(self.backend, "")
        self.base_url = (cfg_llm.get("base_url") or "").rstrip("/")
        self.temperature = float(cfg_llm.get("temperature", 0.3))
        self.max_tokens = int(cfg_llm.get("max_tokens", 1200))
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
        if self.backend == "anthropic" and not os.environ.get("ANTHROPIC_API_KEY"):
            raise LLMUnavailable("ตั้งค่า ANTHROPIC_API_KEY ก่อนใช้ backend=anthropic "
                                 "(หรือใช้ --backend claude_code ถ้าล็อกอิน Claude Code ไว้แล้ว)")
        if self.backend == "openai_compat" and (not self.base_url or not self.model):
            raise LLMUnavailable("backend=openai_compat ต้องกำหนด base_url และ model ใน config.toml")
        if self.backend == "claude_code" and not self._claude_base_cmd():
            raise LLMUnavailable("ไม่พบคำสั่ง `claude` — ติดตั้ง Claude Code แล้วล็อกอินด้วย `claude` ก่อน "
                                 "(หรือกำหนด path ผ่าน env GRAPHEVAL_CLAUDE_BIN)")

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
    def complete(self, prompt: str, system: str | None = None) -> str:
        if not self.enabled:
            raise LLMUnavailable("LLM backend is offline")
        key = hashlib.sha256(json.dumps([self.backend, self.model, system, prompt, self.temperature],
                                        ensure_ascii=False).encode()).hexdigest()
        if self.cache_dir and (self.cache_dir / f"{key}.json").exists():
            with self._lock:
                self.cache_hits += 1
            return json.loads((self.cache_dir / f"{key}.json").read_text("utf-8"))["text"]
        with self._lock:
            if self.calls >= self.max_calls:
                raise LLMUnavailable(f"ถึงเพดาน max_calls={self.max_calls} แล้ว (กันโควตาหมด)")
            self.calls += 1
        t0 = time.time()
        text = self._call(prompt, system)
        with self._lock:
            self.seconds += time.time() - t0
        if self.cache_dir:
            (self.cache_dir / f"{key}.json").write_text(json.dumps({"text": text}, ensure_ascii=False), "utf-8")
        return text

    def complete_json(self, prompt: str, system: str | None = None) -> dict:
        return parse_json(self.complete(prompt, system))

    def map(self, fn, items: list, label: str = "") -> list:
        return pmap(fn, items, self.concurrency, label)

    def stats(self) -> dict:
        out = {"backend": self.backend, "model": self.model, "stages": list(self.stages) if self.enabled else [],
               "api_calls": self.calls, "cache_hits": self.cache_hits, "api_seconds": round(self.seconds, 1)}
        if self.backend == "claude_code":
            out["estimated_cost_usd"] = round(self.cost_usd, 4)
        return out

    # ------------------------------------------------------------------ backends
    def _call(self, prompt: str, system: str | None) -> str:
        if self.backend == "claude_code":
            return self._call_claude_code(prompt, system)
        if self.backend == "anthropic":
            url = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/") + "/v1/messages"
            body = {"model": self.model, "max_tokens": self.max_tokens, "temperature": self.temperature,
                    "messages": [{"role": "user", "content": prompt}]}
            if system:
                body["system"] = system
            headers = {"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01",
                       "content-type": "application/json"}
            data = self._post(url, body, headers)
            return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        if self.backend == "openai_compat":
            url = self.base_url + "/chat/completions"
            msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
            body = {"model": self.model, "messages": msgs, "temperature": self.temperature, "max_tokens": self.max_tokens}
            key = os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY") or "not-needed"
            headers = {"Authorization": f"Bearer {key}", "content-type": "application/json"}
            data = self._post(url, body, headers)
            return data["choices"][0]["message"]["content"]
        raise LLMUnavailable(f"unknown backend {self.backend}")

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
    def _post(url: str, body: dict, headers: dict, retries: int = 4) -> dict:
        payload = json.dumps(body).encode()
        for attempt in range(retries):
            req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    return json.loads(r.read().decode())
            except urllib.error.HTTPError as e:
                if e.code in (429, 500, 502, 503, 529) and attempt < retries - 1:
                    time.sleep(2 ** attempt * 2)
                    continue
                raise RuntimeError(f"LLM HTTP {e.code}: {e.read().decode()[:300]}") from e
            except urllib.error.URLError as e:
                if attempt < retries - 1:
                    time.sleep(2 ** attempt)
                    continue
                raise RuntimeError(f"LLM connection error: {e}") from e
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


def make_client(cfg: dict, cache_dir: str | Path | None = None) -> LLMClient:
    return LLMClient(cfg["llm"], cache_dir)
