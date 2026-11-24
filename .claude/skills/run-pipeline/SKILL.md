---
name: run-pipeline
description: Run the GraphEval-TH pipeline and report the results against the three proposal targets (coverage, kappa, time) plus chatbot accuracy by hop. Use when the user asks to run, rerun, or check the results of the project.
argument-hint: "[--backend claude_code --model haiku --stages rephrase --n 100 ...]"
---

Run the GraphEval-TH pipeline and explain the results in Thai.

Arguments passed by the user: $ARGUMENTS

1. If `outputs/eval/metrics.json` exists, read it first and keep these numbers as the "before" values:
   synthetic section coverage, manual section coverage, single-hop and multi-hop accuracy, time reduction.
2. If the arguments contain `--backend` with anything other than `offline`, this run calls an LLM.
   Before running, tell the user roughly how many calls it makes (extract ≈ 87, rephrase ≈ the `--n` value or 300,
   answer and judge ≈ number of synthetic questions + 60 manual questions each, only for the listed `--stages`)
   and wait for a yes. For a first try suggest `python -m grapheval check-llm --backend claude_code --model haiku`.
3. Run `python -m grapheval run $ARGUMENTS` (use `python3` or `py` if `python` is not found).
   If it fails, read the error, fix the cause if it is in this repo, and rerun once.
4. Read `outputs/eval/metrics.json` and answer with:
   - a short table: objective, result, target, pass/fail
     - Obj.1 `coverage.synthetic.section_coverage` (target ≥ 0.80), with the manual set's value and, at the same size,
       `coverage.synthetic_selected_at_manual_size.section_coverage` (the system picks N itself) and
       `coverage.synthetic_at_manual_size.section_mean` (random N from the full set)
     - Obj.2 κ from `kappa.criteria["ใช้งานได้"].kappa` with `kappa_ci95`, `pabak`, `gwet_ac1` if present, otherwise
       "รอผู้เชี่ยวชาญให้คะแนน"; if `kappa.stale` is true, say the ratings belong to an older test set
     - Obj.3 `time.reduction` (target ≥ 0.50), stating whether `time.assumptions.review_minutes_source` is
       `measured` or `assumed`
   - chatbot accuracy single-hop vs multi-hop (`synthetic.by_hop`), and the weakest 3 question types (`synthetic.by_qtype`)
   - what changed compared with the "before" values, if any
   - LLM usage (`time.llm`) when a backend was used
5. End with the path `outputs/report/index.html` and one concrete next step.

Never write κ or expert numbers that are not in the files.
