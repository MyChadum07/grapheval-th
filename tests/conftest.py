import socket

import pytest

from grapheval import envfile

KEYS = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "TYPHOON_API_KEY", "GEMINI_API_KEY", "LLM_API_KEY")


@pytest.fixture(autouse=True)
def no_real_llm(monkeypatch):
    """Every test: no real keys (environment or .env) and no real Ollama, even when one runs on this computer."""
    for k in KEYS:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(envfile, "candidates", lambda: [])
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    monkeypatch.setenv("OLLAMA_HOST", f"127.0.0.1:{port}")
