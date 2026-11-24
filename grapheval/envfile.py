"""Minimal .env support (stdlib only) for API keys.

Put keys in a `.env` file at the project root (it is gitignored):

    ANTHROPIC_API_KEY=sk-ant-...
    TYPHOON_API_KEY=...

`load_env()` copies them into os.environ without overriding variables that are already set.
Values are never printed or logged.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$")
_loaded: set[str] = set()


def candidates() -> list[Path]:
    out = []
    for p in (ROOT / ".env", Path.cwd() / ".env"):
        if p.resolve() not in [q.resolve() for q in out]:
            out.append(p)
    return out


def parse(text: str) -> dict[str, str]:
    env = {}
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = _LINE.match(line)
        if not m:
            continue
        key, val = m.group(1), m.group(2)
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        else:
            val = re.split(r"(?:^|\s+)#", val, maxsplit=1)[0].strip()   # KEY=value  # comment
        env[key] = val
    return env


def load_env(paths: list[Path] | None = None, override: bool = False) -> list[str]:
    """Load KEY=VALUE pairs into os.environ. Returns the variable names that were set (never the values)."""
    names = []
    for p in paths or candidates():
        p = Path(p)
        if not p.is_file():
            continue
        for k, v in parse(p.read_text(encoding="utf-8-sig")).items():
            if v and (override or not os.environ.get(k)):
                os.environ[k] = v
                names.append(k)
        _loaded.add(str(p.resolve()))
    return names


def set_var(name: str, value: str, path: Path | None = None) -> Path:
    """Create or update one KEY=VALUE line in .env (other lines and comments are kept)."""
    p = Path(path) if path else ROOT / ".env"
    lines = p.read_text(encoding="utf-8-sig").splitlines() if p.exists() else [
        "# API keys for GraphEval-TH / hrbot — this file is gitignored, never commit or share it"]
    out, done = [], False
    for line in lines:
        m = _LINE.match(line)
        if m and m.group(1) == name:
            if not done:
                out.append(f"{name}={value}")
                done = True
            continue
        out.append(line)
    if not done:
        out.append(f"{name}={value}")
    p.write_text("\n".join(out) + "\n", encoding="utf-8")
    os.environ[name] = value
    return p


def has(name: str) -> bool:
    return bool(name and os.environ.get(name))
