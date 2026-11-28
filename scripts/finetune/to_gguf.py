"""Convert a Qwen3 (dense) Hugging Face checkpoint to a bf16 GGUF file for Ollama, using the `gguf` package.

  .venv/Scripts/python scripts/finetune/to_gguf.py <hf model dir> <out.gguf>

Small, self-contained subset of llama.cpp's convert_hf_to_gguf.py for the one architecture used here
(Typhoon 2.5 = Qwen3ForCausalLM, tied embeddings). Tensor names come from gguf.TensorNameMap.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import gguf
import torch
from safetensors import safe_open


def vocab(d: Path, n_vocab: int):
    tj = json.loads((d / "tokenizer.json").read_text("utf-8"))
    rev = {i: t for t, i in tj["model"]["vocab"].items()}
    added = {a["id"]: a for a in tj.get("added_tokens", [])}
    tokens, types = [], []
    for i in range(n_vocab):
        if i in added:
            tokens.append(added[i]["content"])
            types.append(gguf.TokenType.CONTROL if added[i]["special"] else gguf.TokenType.USER_DEFINED)
        elif i in rev:
            tokens.append(rev[i])
            types.append(gguf.TokenType.NORMAL)
        else:
            tokens.append(f"[PAD{i}]")
            types.append(gguf.TokenType.UNUSED)
    merges = [m if isinstance(m, str) else " ".join(m) for m in tj["model"]["merges"]]
    return tokens, types, merges


def main(src: str, out: str) -> int:
    d = Path(src)
    cfg = json.loads((d / "config.json").read_text("utf-8"))
    assert cfg["model_type"] == "qwen3", cfg["model_type"]
    n = cfg["num_hidden_layers"]
    w = gguf.GGUFWriter(out, "qwen3")
    w.add_name(d.name)
    w.add_context_length(min(cfg["max_position_embeddings"], 32768))
    w.add_embedding_length(cfg["hidden_size"])
    w.add_block_count(n)
    w.add_feed_forward_length(cfg["intermediate_size"])
    w.add_head_count(cfg["num_attention_heads"])
    w.add_head_count_kv(cfg["num_key_value_heads"])
    w.add_key_length(cfg["head_dim"])
    w.add_value_length(cfg["head_dim"])
    rope = cfg.get("rope_theta") or (cfg.get("rope_parameters") or {}).get("rope_theta")   # transformers 5 moved it
    w.add_rope_freq_base(float(rope))
    w.add_layer_norm_rms_eps(cfg["rms_norm_eps"])
    w.add_file_type(gguf.LlamaFileType.MOSTLY_BF16)

    tokens, types, merges = vocab(d, cfg["vocab_size"])
    w.add_tokenizer_model("gpt2")
    w.add_tokenizer_pre("qwen2")
    w.add_token_list(tokens)
    w.add_token_types(types)
    w.add_token_merges(merges)
    tc = json.loads((d / "tokenizer_config.json").read_text("utf-8"))
    ids = {t: i for i, t in enumerate(tokens)}
    w.add_eos_token_id(ids.get(tc.get("eos_token") or "<|im_end|>", cfg["eos_token_id"]))
    w.add_pad_token_id(cfg.get("pad_token_id", ids["<|endoftext|>"]))
    w.add_bos_token_id(cfg["bos_token_id"])
    w.add_add_bos_token(False)

    names = gguf.TensorNameMap(gguf.MODEL_ARCH.QWEN3, n)
    files = sorted(d.glob("*.safetensors"))
    count = 0
    for f in files:
        with safe_open(str(f), "pt") as st:
            for k in st.keys():
                if k == "lm_head.weight" and cfg.get("tie_word_embeddings"):
                    continue
                g = names.get_name(k, try_suffixes=(".weight", ".bias"))
                if g is None:
                    raise SystemExit(f"no GGUF name for {k}")
                t = st.get_tensor(k)
                if t.ndim == 1:   # norms stay f32, as llama.cpp writes them
                    w.add_tensor(g, t.to(torch.float32).numpy())
                else:
                    w.add_tensor(g, t.to(torch.bfloat16).view(torch.int16).numpy(), raw_dtype=gguf.GGMLQuantizationType.BF16)
                count += 1
    w.write_header_to_file()
    w.write_kv_data_to_file()
    w.write_tensors_to_file(progress=False)
    w.close()
    print(f"{out}: {count} tensors")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:]))
