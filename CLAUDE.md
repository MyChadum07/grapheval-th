# GraphEval-TH

Final project for the course "AI and Its Application": generate synthetic Thai test sets from a Knowledge Graph
built over HR policy documents, then use them to evaluate a RAG HR chatbot.
Proposal objectives: (1) section coverage ≥ 80% vs a hand-written set, (2) expert agreement Cohen's κ ≥ 0.6,
(3) cut test-set creation time by ≥ 50%.

## Talking to the user
- Reply in Thai. Code, identifiers and code comments stay in English.
- The user is a student who also works on HR chatbots. Explain results in plain Thai, with numbers from `outputs/`.

## Current status and next steps (handoff, 2026-11-25)
Start here. Work top to bottom, tick items (`- [x] … (date)`) in this file as they finish, and record the user's
answers to the decisions below. **[ผู้ใช้]** = needs a person, never simulate it. **[ถามก่อน]** = ask the user first.

**Done so far**
- Main experiment (`config.toml`, `data/raw_docs`, `outputs/`): 15 fictional policies, 300-question set (offline,
  seed 42, testset sha256 `68a970bf…`). Objective 1 met (coverage 98.6% vs 55.6%). Objective 3 met only on assumed
  timings. Expert sheet (60 rows) generated but **not rated**; manifest status `draft`; no κ yet.
- Demo company (`config.company.toml`, `data/company`, `outputs/company/`): hrbot (rules + RAG), two UI modes, live
  GraphEval verdicts, 329 persona questions, simulated bugs. Results table in README.
- LLM answer mode: API keys in `.env` or a local Ollama (auto), UI toggle, number guard, `python -m hrbot setup`.
- 64 tests pass. Real Ollama tried 2026-11-25 (reports/local_llm.md); no real API key yet. Tests use fake servers.
- `reports/project_status.xlsx` is a 2026-10-28 snapshot (before the chatbot work). This list is the current one.

**Ask the user first** (one question round; write the answers here)
1. Deadline and presentation date, talk length, and whether both slides and a written report are required.
2. Main result for the report. Default: the main experiment (it matches the proposal); the demo company is an
   extension (second corpus + live bot + persona questions + bug detection + LLM comparison).
3. Freeze the main test set as it is (offline), or first try LLM rephrasing with the local model (T6).

**Answers (2026-11-25)**
1. Slides only, no written report (T15 becomes speaker notes / backing material for the deck). Deadline, date and
   talk length not given yet: ask again before T16.
2. Main result = the main experiment; the demo company is the extension.
3. Try LLM rephrasing with the local model first (T6), then pick the set and freeze it.
Approved: T1 local commits (no push), T3 model download.
2026-11-26: drop every step that waits for people to review (old T8 sending, T9 κ, T10 real timings). Objective 2
is not measured in this project (say so; never fill in κ); objective 3 stays an estimate on assumed timings.

**A. Housekeeping**
- [x] T1 (2026-11-25: 4 local commits, not pushed) [ถามก่อน] `git status`, then commit the work in logical commits. Never commit `.env`, `hrbot.toml.bak`,
  `data/company/runtime/`, `outputs/cache/`, `.claude/settings.local.json` (all in `.gitignore`). Push only if asked.
- [x] T2 (2026-11-25: 61 pass, sha256 unchanged) `python -m pytest -q` (61 pass) and `python -m grapheval run`; the manifest sha256 must still be `68a970bf…`.

**B. Local model on the RTX 5070 Ti (16 GB VRAM)**
- [x] T3 (2026-11-25: both pulled; Ollama 0.40.18 at %LOCALAPPDATA%\Programs\Ollama, not on the bash PATH) [ถามก่อน: ~10 GB download] `ollama --version` (if missing, the user installs https://ollama.com/download),
  then `ollama pull scb10x/typhoon2.1-gemma3-12b` (7.8 GB) and `ollama pull scb10x/typhoon2.5-qwen3-4b` (2.5 GB).
- [x] T4 (2026-11-25: reports/local_llm.md; 12B needed a format-json fix) `python -m hrbot check-llm` (prints token/s and load time) and `ollama ps` (PROCESSOR must be `100% GPU`).
  Write what you measured to `reports/local_llm.md` (date, model, token/s, load s). Only numbers you saw.
- [x] T5 (2026-11-25: 63 tests; also tests/conftest.py blocks real keys/Ollama in every test) Two small fixes before the experiments in D, each with a test:
  - `grapheval/target.py` `TargetBot.answer` drops the bot's `mode` and `llm` fields. Return them, store them per
    result in `grapheval/service.py` `_run` (`bot_mode`, `llm_used`, `llm_guard`), and count them in `summarize()`,
    so every `outputs/company/eval/live_runs/<id>.json` shows which model answered and how often it fell back.
  - `max_calls` (hrbot.toml, 1500 per process) also caps a free local model, so a long comparison would silently
    fall back to rules. Do not apply the cap to the `ollama` backend.

**C. Freeze the test set**
- [x] T6 (2026-11-26: tried with Typhoon 12B in `outputs_ollama/`; chosen set = the offline template set in
  `outputs/` (sha256 `68a970bf…`), because some LLM rewrites changed the meaning (GE-0028, GE-0017) and nobody will
  review them; the LLM set stays a side experiment) Only if decision 3 = try LLM: copy `config.toml` to `config.ollama.toml` with `[paths] output_dir =
  "outputs_ollama"`, run `python -m grapheval run --config config.ollama.toml --provider ollama --stages rephrase`
  (~300 local calls, free; give the expected time from T4). Compare `lexical_overlap` and single/multi accuracy with
  `outputs/eval/metrics.json`. If the user picks the LLM set: copy `outputs_ollama/cache/llm/*` into
  `outputs/cache/llm/`, then run the same command on `config.toml`; every call is a cache hit, so `outputs/` gets
  exactly the set that was compared. Local models are not deterministic: never regenerate it without that cache.
- [x] T7 (2026-11-26: LLM pre-check of 20 questions, `outputs/review/llm_review.jsonl`: 17/20 correct, 15/20 natural.
  Real bug: `Generator.comparison` used HR-LV-01#4.1 (5-day carry-over cap) as the annual leave entitlement ->
  GE-0073/0074/0075 have wrong answers (3/300). Fix tried (skip an unqualified value when its subject has several
  values in that unit) but it reshuffles 147/300 questions and every slide number, so it was reverted to keep the
  frozen set; apply it after the presentation, then rerun both configs and redo T6/T11 comparisons) `/review-questions 20` on the chosen set; fix real problems in code or data and rerun (never edit outputs).
- T8–T10 dropped (2026-11-26, user): no expert rating round, no κ, no real timings. `docs/rater_guide.md` and the
  60-row sheet stay as ready-made tools for later; the manifest stays `draft`.

**D. Chatbot experiments for the demo (local model, no cost)**
- [x] T11 (2026-11-26: all 530, runs da54e301 rules 86.0% in 1.1 s, 93181200 4B 75.8% in 332 s, d2242c2e 12B 80.9%
  in 647 s; `python scripts/compare_live_runs.py` -> `reports/chatbot_llm_comparison.md`; hrbot.toml now provider
  ollama, model 12B, default_mode rules for the demo) With `python -m hrbot` running, run the GraphEval batch (UI button, or `POST http://127.0.0.1:8100/api/run`
  with `{"sample": 0}` = all 530; a fixed `sample` gives the same seeded items every time) for: rules mode, LLM with
  Typhoon 4B, LLM with Typhoon 12B (switch via `python -m hrbot setup` or `model =` in `hrbot.toml`, then restart).
  Runs are saved in `outputs/company/eval/live_runs/`. Summarize them in `reports/chatbot_llm_comparison.md`:
  accuracy per group and template, share of answers written by the LLM vs fallbacks, seconds per answer.
- [ ] T12 (2026-11-25, user request: new SYSTEM/TASK prompts, `off_topic` intent (BM25 < 3, or < 5 and no HR word), document-code guard, chat-style opener strip; all 572 rule answers unchanged; LLM runs of T11 not yet compared) (optional) `/analyze-failures` on the LLM runs. Change the prompt (`SYSTEM` in `hrbot/llm_writer.py`) only
  if rules-mode results stay the same and the tests pass.
- [x] T20 (2026-11-28, user request: make the model smarter / try a bigger one) Typhoon 2.5 30B-A3B runs (26% CPU
  offload, 76 tok/s) but scores 77.5% < 12B 80.9% on all 530, so hrbot.toml stays 12B. LoRA fine-tune of the 4B on 260
  examples (12B answers accepted by GraphEval; held-out = even-numbered employees + half the policy questions).
  Round 2 (2026-11-28, user allowed llama.cpp): `flaw()` filter on teacher answers, Q4_K_M via llama-quantize b12818
  -> `typhoon4b-hr2-q4` held-out 86.0% (rules 86.3%, 12B 79.7%, untrained 4B Q4 76.8%, McNemar p = 1e-5) at 5.4 s per
  answer; now `model` in hrbot.toml (default_mode still rules). Code `scripts/finetune/`, results
  `reports/finetune.md`; weights in `outputs/company/sft/` (gitignored); training venv `.venv` (CUDA torch); unload
  Ollama models before training (VRAM spill = ~8x slower). The model exists only in this machine's Ollama.

**E. Report and presentation**
- [x] T13 (2026-11-26: d3 + fonts in `grapheval/assets/` with licences, inlined by `report.py`; checked with every
  non-local request blocked: file://, :8100/report/ and :8000 load with no request out; test added) Make the HTML reports work without internet (hrbot and Ollama already do). `grapheval/report.py` loads d3
  7.8.5 from cdnjs and three Google Fonts (Bai Jamjuree, IBM Plex Sans Thai, IBM Plex Mono): bundle them (d3 is BSD,
  the fonts OFL, keep the licence files) and reference the local copies. Check `outputs/report/index.html` and
  `http://127.0.0.1:8100/report/` with the network off.
- [x] T14 (2026-11-26: `python scripts/export_figures.py [--config config.company.toml]` -> `reports/figures/`
  and `reports/figures/company/`, Playwright screenshots of the report) Export the report charts as PNG into `reports/figures/` (a `python -m grapheval figures` command with
  matplotlib, or Playwright screenshots of the HTML report).
- [x] T15 (2026-11-26: `reports/final_report_draft.md`, backing material for the slides, T11 section filled) `/final-report` → `reports/final_report_draft.md`. Say plainly that objective 2 (κ) was not measured
  (no expert round) and objective 3 uses assumed timings. Put the demo company and T11 results in their own section.
- [x] T16 (2026-11-26: made in Claude chat instead, as a claude.ai Slides deck of 22 slides in the proposal's order
  with Thai speaker notes; no `docs/slides_outline.md`. Local copy, preview and notes in `presentation/`; check = T19)
  If slides are required: a Thai outline in `docs/slides_outline.md` in the proposal's order (problem →
  objectives → method → results vs targets → live demo → Responsible AI → limitations → next step with the EZ
  chatbot), then the deck in the format the user wants.
- [ ] T17 (2026-11-26 partly: every demo question checked over the API in rules mode, both bugs included; E19 does
  not show the calendar bug, script now uses E26; `presentation/presenter_script.xlsx` = talk script, demo steps,
  Q&A. 2026-11-28: deck Version 13 published from Claude Code (23 slides, new `finetune` slide 19), presenter sheet,
  demo script and explainer updated for the fine-tuned model. Left for the user: rehearse on the presentation laptop/projector) Rehearse `docs/demo_script.md` on the presentation laptop: model warm (`ollama ps`), simulated bugs OFF,
  rules mode as the fallback if the GPU or LLM fails, browser zoom for the projector.
- [x] T18 (2026-11-26: status/notes cells and README: tests 65, offline report, κ not measured, T11 file) Update `reports/project_status.xlsx` (yellow status cells only) and any README numbers that changed.
- [x] T19 (2026-11-26: presentation/REVIEW.md; all numbers match except an unsourced "1.1 s" on botrun; check 0 issues;
  to fix: Yu et al. (2022) not found -> Kumar et al. (2019, ISWC), 12 vs 8 weeks on scope/plan; deck files not edited;
  after dropping T8–T10, slides that say "รอผล" for κ must say "not measured" instead, see REVIEW.md section 5)
  Check the slide deck copy in `presentation/` (steps and a number-to-file table in `presentation/README.md`):
  every number on the slides and in the speaker notes against `outputs*/` and `reports/local_llm.md`;
  `python presentation/preview.py --check` (needs internet for the fonts and Playwright), then look at every PNG in
  `presentation/_check/`; the Yu et al. (2022) reference. Write findings to `presentation/REVIEW.md`.
  Editing `presentation/deck/` does not change the deck on claude.ai: the user asks Claude chat to upload changed
  files. Never invent numbers, κ or ratings for the slides.

Low priority, only with spare time (from the 2026-10-28 review): bridge questions inside one document (14 of 58),
multi-hop share 43% vs the 50% setting, uncovered section HR-WF-02#2, a hand-written set by people who have not
seen the system.

## Commands
```bash
pip install -r requirements.txt            # Python 3.10+ (3.10 reads config.toml via tomli)
python -m pytest -q                        # must pass after every code change (64 tests, ~15 s; no real API or Ollama calls)
python -m grapheval run                    # full pipeline, offline mode, ~2 s, deterministic (seed 42)
python -m grapheval run --n 100 --seed 7   # other size / seed
python -m grapheval check-llm --backend claude_code --model haiku   # 1 call: is the LLM backend usable?
python -m grapheval run --backend claude_code --model haiku --stages rephrase   # LLM rewrites questions
python -m grapheval ask "ลาป่วยกี่วันต้องมีใบรับรองแพทย์"     # try the chatbot
python -m grapheval scan                   # PDPA scan of data/raw_docs
python -m grapheval kappa --file outputs/annotation/expert_review_sheet.xlsx   # + --llm-review outputs/review/llm_review.jsonl
python -m grapheval approve --reviewer "<name>" --decision approved
python -m grapheval report                 # rebuild outputs/report/index.html from the last results
python -m hrbot                            # HR chatbot demo :8000 + GraphEval-TH service :8100 (opens the browser)
python -m grapheval run --config config.company.toml --target http://127.0.0.1:8000/api/chat   # evaluate hrbot over HTTP
python -m grapheval serve --config config.company.toml   # GraphEval-TH service only
python scripts/make_company_data.py        # regenerate data/company/*.json (deterministic)
python -m hrbot setup                      # interactive: provider -> key into .env (getpass) -> model -> 1 test call
python -m hrbot check-llm                  # 1 call with the hrbot.toml settings
python -m hrbot models                     # model ids the key can use, or the models installed in Ollama
python -m grapheval check-llm --provider typhoon   # pipeline backends read the same .env
python -m grapheval check-llm --provider ollama    # local model on this computer (free; prints token/s)
ollama ps                                  # loaded models; PROCESSOR should read 100% GPU
```
`--config` may go before or after the subcommand.
On Windows use `py` or `python`; if Thai output crashes the console, `set PYTHONUTF8=1`.

## Pipeline and where the code is
`data/raw_docs/*.md` → `corpus.py` (Document/Section/Clause) → `pdpa.py` (blocks on high-severity PII)
→ `extract.py` (entities, quantities with roles VALUE/DEADLINE/CONDITION/PERIOD, dates, conditions, negation, cross-refs)
→ `kg.py` (networkx MultiDiGraph) → `generate.py` (13 question types, coverage-aware selection, phrasing)
→ `rag.py` (BM25 + extractive or LLM answers) → `evaluate.py` / `annotate.py` → `report.py`.
`pipeline.py` wires the stages and timing; `cli.py` is the entry point; `ontology.py` is the HR entity gazetteer.

Key identifiers: clause `HR-LV-01#3.2`, section `HR-LV-01#3`, categories `leave` / `welfare` / `salary`.
A question (`outputs/testset/synthetic_testset.jsonl`) carries `evidence` (clause ids), `sections`, `path`
(graph walk), `key_facts` (what a correct answer must contain), `hop`, `qtype`, `template_question`, `generator`.

## HR chatbot demo (simulated company "บริษัท ครัวตัวอย่าง จำกัด")
- `data/company/`: 17 policies (`policies/`), `company.json` (departments, schedules OFFICE / SIX_DAY / SHIFT, 2569 holidays,
  `hr_settings` = the HR system's config), `employees.json` (26 people), `leave_records.json` (date ranges; days are always
  computed from the person's calendar), `manual_testset.jsonl` (42 colloquial questions), `ontology_extra.json`.
  "Today" is 2026-11-24. `runtime/` holds leave filed during a demo (gitignored; reset from the UI).
- `config.company.toml` points the pipeline at that corpus and writes to `outputs/company/`. `paths.ontology_extra` adds
  company vocabulary per run (`ontology.configure(cfg)`); with the default config the original experiment is byte-identical
  (testset sha256 `68a970bf…`).
- `hrbot/`: rule + data answers for personal intents, RAG (grapheval BM25 + synonym expansion + answer-type reranking) for
  policy questions. Two simulated bugs for the demo, OFF by default: `tenure` (tier from year difference) and `calendar`
  (Mon–Fri only). `POST /api/chat` with `dry_run` never files leave.
- `grapheval/persona.py`: personal questions + ground truth computed from KG facts and `data/company`; `service.py` serves
  `/api/check` (live verdict for one answer) and `/api/run` (whole test set over HTTP via `target.py`).

## LLM backends (`grapheval/llm.py`, `[llm]` in `config.toml`)
- `offline` (default): no LLM, rule + template. Everything works without any key.
- `claude_code`: shells out to `claude -p --output-format json --tools "" --strict-mcp-config` from a temp dir,
  using the user's Claude Code login. ~5–10 s per call; `concurrency` runs calls in parallel.
- `anthropic` (ANTHROPIC_API_KEY) and `openai_compat` (Typhoon / Ollama / vLLM via `base_url`).
- `stages` picks which steps use the LLM: `extract`, `rephrase`, `answer`, `judge`. A full LLM run is
  ~1,100 calls; `--stages rephrase` is ~300. Responses are cached in `outputs/cache/llm/`.
- `provider` (`--provider`) fills backend / base_url / model / key variable from `PROVIDERS` in `llm.py`: `anthropic`,
  `openai`, `typhoon`, `gemini`, `ollama`, `claude_code`, `openai_compat`. Explicit values win. Model ids change often:
  check with `python -m hrbot models` before editing a preset.
- `ollama` uses Ollama's own API (`/api/chat`, not `/v1`) on `$OLLAMA_HOST` or `127.0.0.1:11434`: sends `num_ctx`
  (default 8192; the server default on < 24 GB VRAM is 4096), `keep_alive`, `format: json` for JSON calls, and
  `think: false` only to models whose `/api/show` capabilities include `thinking` (`think = "auto"`). An empty model
  picks an installed Typhoon chat model. `<think>` blocks are stripped from every backend's output.
- Keys come from the environment or `.env` at the repo root (`grapheval/envfile.py`; never overrides a set variable).
  `.env.example` lists the variable names.

## hrbot LLM answer mode (`hrbot.toml`, `hrbot/llm_writer.py`)
- `enabled` / `provider` default to `"auto"`: LLM mode turns on when a key is found (order anthropic, openai, typhoon,
  gemini), else when a local Ollama with a chat model answers. Neither -> rule answers, and the UI disables the LLM
  button. `python -m hrbot` warms a local model up (loads it into VRAM) in the background at start.
- The rule engine still computes every number and retrieves clauses; the LLM only rewrites them (`kind` personal/policy).
  `guard_numbers` falls back to the rule answer when the LLM writes a number that is not in the given data.
  Greeting/help, filing/cancelling/approving leave, leave status and privacy refusals never go through the LLM.
- `POST /api/chat` accepts `mode` (`rules`/`llm`); `GET/POST /api/admin/answer_mode` switches the default.
  A GraphEval run against the bot in LLM mode costs one call per question; the UI defaults to a stratified sample of 100.

## Rules
- Never invent expert ratings, κ values, or timings. κ comes only from `python -m grapheval kappa` on a sheet
  that real people filled in. LLM review results are not expert ratings and never go in the `A_*`/`B_*` columns
  (compare them afterwards with `kappa --llm-review`). Report κ together with its CI, PABAK and AC1: when almost every
  question passes, κ can be near 0 although the raters agree on nearly every row.
- A rerun never overwrites a rated `expert_review_sheet.xlsx` (it writes `expert_review_sheet.new.xlsx`); κ from an
  older test set is marked `stale` in `metrics.json` and must not be reported as the current result.
- Do not hand-edit generated results (`outputs/testset`, `outputs/eval`, `outputs/kg`, `outputs/report`); change code or data and rerun. `outputs/review/` is scratch space for `/review-questions`.
- Ask the user before any run that calls a paid or quota-limited LLM (any backend other than `offline` and `ollama`),
  and say roughly how many calls it will make. Prefer `--model haiku` and `--n` small for trials.
- Numbers, dates, conditions and negation are extracted with regex in `extract.py`, never by the LLM.
- Every generated question must stay answerable from its evidence (`Generator.answerable`), and the question
  text must not contain its own answer.
- Keep runs deterministic: randomness goes through the configured seed.
- `data/raw_docs` is a fictional company ("บริษัท ตัวอย่างอาหาร จำกัด"). Never add real employee data or real
  internal policies; run `python -m grapheval scan` after adding documents.
- Never read or print `.env` files or API keys. Print variable names only; tests use a local fake server, never a real key.
- `python -m hrbot check-llm`, `setup`, and a GraphEval run against hrbot in LLM mode also call the paid API: ask first.
  A local Ollama model costs nothing but a full run can take many minutes: say how long before starting one.
- Tests point `OLLAMA_HOST` at a closed port (or a fake server) so a real Ollama on the machine is never used.
- Keep `guard_numbers = true` and the skip list for transactional intents; the LLM must never decide leave balances.
- After changing `generate.py`, `extract.py`, or `ontology.py`: run the tests, rerun the pipeline, and report how
  coverage and single/multi-hop accuracy changed compared with the previous `outputs/eval/metrics.json`.
- `grapheval/` must never import `hrbot`: GraphEval's personal ground truth has to stay independent of the bot.
  `tests/test_company.py` checks that, with the bugs off, the bot and GraphEval agree on every template the bot supports;
  the three known gaps (`opd_remaining`, `pvd_rate`, `attendance_bonus`) are intentional findings, not test failures.
- `data/company` is fictional and must stay so: invented names, no real employee data, and policies written from general Thai
  labour-law practice, not copied from any real organization. Keep `company.json` holidays / `hr_settings` consistent with
  the policies (a test compares them with the KG).
- Leave the simulated bugs OFF in committed code and never commit `data/company/runtime/`.

## Document format (for new files in data/raw_docs/<leave|welfare|salary>/)
```
# <ชื่อระเบียบ>
- รหัสเอกสาร: HR-LV-06
- หมวด: การลา            (การลา | สวัสดิการ | เงินเดือนและค่าตอบแทน)
## 2. <หัวข้อ>
2.1 <one fact per clause; cite other policies as (HR-WF-03)>
```
New benefit / document / approver names must also be added to `grapheval/ontology.py` in offline mode.

## Project skills
`/run-pipeline`, `/add-hr-doc`, `/review-questions`, `/analyze-failures`, `/final-report`
(in `.claude/skills/`), and the `question-reviewer` subagent (in `.claude/agents/`).
