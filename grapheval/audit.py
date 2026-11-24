"""Responsible-AI audit trail: who/what created or approved each test-set version (append-only JSONL)."""
from __future__ import annotations

import getpass
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


def file_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def log_event(out_dir: str | Path, event: str, actor: str | None = None, **details) -> dict:
    rec = {"ts": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"), "event": event,
           "actor": actor or _whoami(), **details}
    p = Path(out_dir) / "audit_log.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def read_log(out_dir: str | Path) -> list[dict]:
    p = Path(out_dir) / "audit_log.jsonl"
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text("utf-8").splitlines() if x.strip()]


def _whoami() -> str:
    try:
        return f"system:{getpass.getuser()}"
    except Exception:  # pragma: no cover
        return "system"
