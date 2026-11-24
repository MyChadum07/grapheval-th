"""Load config.toml into a plain nested dict with sane defaults."""
from __future__ import annotations

import copy
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10: same API from the `tomli` package
    import tomli as tomllib

DEFAULTS: dict = {
    "paths": {
        "docs_dir": "data/raw_docs",
        "manual_testset": "data/manual_testset.jsonl",
        "output_dir": "outputs",
        "ontology_extra": "",   # optional JSON of extra HR entities for this corpus (see data/company/ontology_extra.json)
        "company_dir": "",      # optional simulated company data (employees, leave records) -> personal test questions
    },
    "target": {"url": "", "default_emp": "", "timeout": 30},   # evaluate an external chatbot over HTTP (see hrbot)
    "persona": {"enabled": True, "max_per_template": 0, "today": ""},
    "llm": {
        "provider": "",          # preset: anthropic / openai / typhoon / gemini / ollama / claude_code / openai_compat
        "backend": "offline",
        "model": "",
        "base_url": "",
        "temperature": 0.3,
        "max_tokens": 1200,
        "cache": True,
        "max_calls": 3000,
        "stages": ["extract", "rephrase", "answer", "judge"],
        "concurrency": 4,
        "timeout": 300,
    },
    "generation": {
        "target_total": 300,
        "multi_hop_ratio": 0.5,
        "category_share": {"leave": 1.0, "welfare": 1.0, "salary": 1.0},
        "dedupe_threshold": 0.90,
        "paraphrase": True,
        "seed": 42,
    },
    "rag": {"top_k": 3, "answer_clauses": 2},
    "evaluation": {
        "coverage_exclude_headings": ["วัตถุประสงค์"],
        "annotation_sample_ratio": 0.2,
        "manual_effort_hours": 32.0,
        "review_minutes_per_question": 2.0,
        "coverage_curve_draws": 30,
    },
    "pdpa": {"block_on": ["high"]},
}


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(path: str | Path | None = None, root: Path | None = None) -> dict:
    """Read config.toml (if present) and resolve paths relative to the project root."""
    root = Path(root) if root else Path.cwd()
    cfg = copy.deepcopy(DEFAULTS)
    p = Path(path) if path else root / "config.toml"
    if p.exists():
        with open(p, "rb") as f:
            cfg = _merge(cfg, tomllib.load(f))
        root = p.resolve().parent
    cfg["_root"] = str(root)
    for key in ("docs_dir", "manual_testset", "output_dir", "ontology_extra", "company_dir"):
        if not cfg["paths"].get(key):
            continue
        val = Path(cfg["paths"][key])
        cfg["paths"][key] = str(val if val.is_absolute() else root / val)
    return cfg


def out_dir(cfg: dict, *parts: str) -> Path:
    d = Path(cfg["paths"]["output_dir"]).joinpath(*parts)
    d.mkdir(parents=True, exist_ok=True)
    return d
