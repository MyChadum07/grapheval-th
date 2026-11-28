"""LoRA fine-tune of the hrbot answer writer on outputs/company/sft/train.jsonl, then merge into a full model.

Run with the training venv (CUDA torch + transformers + peft), not the project's Python:
  .venv/Scripts/python scripts/finetune/train_lora.py --base scb10x/typhoon2.5-qwen3-4b --out outputs/company/sft/typhoon4b-hr

Writes <out>/adapter (LoRA weights) and <out>/merged (bf16 safetensors for GGUF conversion).
Only the assistant turn is trained (prompt tokens are masked). Seeded for repeatability.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import time
from pathlib import Path

import torch
from peft import LoraConfig, get_peft_model
from transformers import AutoModelForCausalLM, AutoTokenizer, get_cosine_schedule_with_warmup

ROOT = Path(__file__).resolve().parents[2]


def chatml(msgs: list[dict]) -> str:
    """Plain ChatML, exactly what TEMPLATE in the Ollama Modelfile (make_ollama_model.py) renders."""
    return "".join(f"<|im_start|>{m['role']}\n{m['content']}<|im_end|>\n" for m in msgs) + "<|im_start|>assistant\n"


def encode(tok, msgs: list[dict], max_len: int) -> dict | None:
    prompt = chatml(msgs[:-1])
    full = prompt + msgs[-1]["content"] + "<|im_end|>"
    p_ids = tok(prompt, add_special_tokens=False)["input_ids"]
    ids = tok(full, add_special_tokens=False)["input_ids"]
    if len(ids) > max_len:
        return None
    labels = [-100] * len(p_ids) + ids[len(p_ids):]
    return {"input_ids": ids, "labels": labels}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="scb10x/typhoon2.5-qwen3-4b")
    ap.add_argument("--data", default=str(ROOT / "outputs/company/sft/train.jsonl"))
    ap.add_argument("--out", default=str(ROOT / "outputs/company/sft/typhoon4b-hr"))
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--rank", type=int, default=16)
    ap.add_argument("--batch", type=int, default=8, help="examples per optimizer step (gradient accumulation)")
    ap.add_argument("--max-len", type=int, default=2048)
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()

    free, total = torch.cuda.mem_get_info()
    if free < total - 3 * 2**30:   # Windows spills into shared memory instead of failing: ~8x slower steps
        print(f"WARNING: only {free / 2**30:.1f} of {total / 2**30:.1f} GB VRAM free; unload Ollama models first "
              "(ollama ps / ollama stop <model>)", flush=True)
    random.seed(a.seed)
    torch.manual_seed(a.seed)
    out = Path(a.out)
    tok = AutoTokenizer.from_pretrained(a.base)
    rows = [json.loads(l) for l in Path(a.data).read_text("utf-8").splitlines() if l.strip()]
    data = [e for e in (encode(tok, r["messages"], a.max_len) for r in rows) if e]
    print(f"{len(data)}/{len(rows)} examples, max {max(len(d['input_ids']) for d in data)} tokens", flush=True)

    model = AutoModelForCausalLM.from_pretrained(a.base, dtype=torch.bfloat16, device_map={"": 0},
                                                 attn_implementation="sdpa")
    model.gradient_checkpointing_enable()
    model.enable_input_require_grads()
    model = get_peft_model(model, LoraConfig(
        r=a.rank, lora_alpha=2 * a.rank, lora_dropout=0.05, task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]))
    model.print_trainable_parameters()

    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=a.lr, weight_decay=0.0)
    steps = math.ceil(len(data) / a.batch) * a.epochs
    sched = get_cosine_schedule_with_warmup(opt, max(1, steps // 20), steps)
    model.train()
    t0, step = time.time(), 0
    for ep in range(a.epochs):
        random.shuffle(data)
        for i in range(0, len(data), a.batch):
            chunk = data[i:i + a.batch]
            n_tok = sum(sum(l != -100 for l in d["labels"]) for d in chunk)
            loss_sum = 0.0
            for d in chunk:   # one sequence at a time: no padding, low VRAM
                ids = torch.tensor([d["input_ids"]], device=0)
                start = next(i for i, l in enumerate(d["labels"]) if l != -100) - 1
                hidden = model.base_model.model.model(input_ids=ids).last_hidden_state[:, start:-1]
                logits = model.base_model.model.lm_head(hidden).float()   # vocab logits for the answer only
                target = torch.tensor(d["input_ids"][start + 1:], device=0)
                loss = torch.nn.functional.cross_entropy(logits[0], target, reduction="sum") / n_tok
                loss.backward()
                loss_sum += loss.item()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            sched.step()
            opt.zero_grad(set_to_none=True)
            step += 1
            if step % 5 == 0 or step == steps:
                print(f"epoch {ep + 1} step {step}/{steps} loss {loss_sum:.4f} {time.time() - t0:.0f}s", flush=True)

    model.save_pretrained(out / "adapter")
    merged = model.merge_and_unload()
    merged.save_pretrained(out / "merged", safe_serialization=True)
    tok.save_pretrained(out / "merged")
    (out / "train_info.json").write_text(json.dumps({**vars(a), "examples": len(data), "steps": steps,
                                                      "seconds": round(time.time() - t0)}, indent=1), "utf-8")
    print(f"saved {out} in {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
