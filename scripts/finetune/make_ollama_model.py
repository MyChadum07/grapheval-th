"""Import a merged fine-tuned model (safetensors) into Ollama.

  python scripts/finetune/make_ollama_model.py outputs/company/sft/typhoon4b-hr.gguf typhoon4b-hr [q4_K_M]
  python scripts/finetune/make_ollama_model.py outputs/company/sft/typhoon4b-base.gguf typhoon4b-base [q4_K_M]

Writes Modelfile.<name> next to the input and runs `ollama create <name> [-q <quant>]`. On Windows, Ollama 0.40
imports safetensors only through MLX (not available), so convert with to_gguf.py first. The TEMPLATE is the plain ChatML that train_lora.py trained on;
import the base model the same way so a comparison differs only by the fine-tune.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

TEMPLATE = ('{{ if .System }}<|im_start|>system\n{{ .System }}<|im_end|>\n{{ end }}'
            '{{ range .Messages }}<|im_start|>{{ .Role }}\n{{ .Content }}<|im_end|>\n{{ end }}'
            '<|im_start|>assistant\n')


def ollama_exe() -> str:
    exe = shutil.which("ollama")
    if exe:
        return exe
    p = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
    return str(p)


def main(merged: str, name: str, quant: str = "") -> int:
    d = Path(merged).resolve()   # a .gguf file (from to_gguf.py) or a safetensors folder
    mf = (d.parent if d.is_file() else d) / f"Modelfile.{name}"
    mf.write_text(f'FROM {d}\nTEMPLATE """{TEMPLATE}"""\n'
                  "PARAMETER stop <|im_start|>\nPARAMETER stop <|im_end|>\n"
                  "PARAMETER temperature 0.2\nPARAMETER top_p 0.8\nPARAMETER repeat_penalty 1.05\n", "utf-8")
    return subprocess.call([ollama_exe(), "create", name, *(["-q", quant] if quant else []), "-f", str(mf)])


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:]))
