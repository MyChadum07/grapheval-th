# GraphEval-TH

Final project for the course "AI and Its Application": generate synthetic Thai test sets from a Knowledge Graph
built over HR policy documents, then use them to evaluate a RAG HR chatbot.
Proposal objectives: (1) section coverage ≥ 80% vs a hand-written set, (2) expert agreement Cohen's κ ≥ 0.6,
(3) cut test-set creation time by ≥ 50%.

## Talking to the user
- Reply in Thai. Code, identifiers and code comments stay in English.
- The user is a student who also works on HR chatbots. Explain results in plain Thai, with numbers from `outputs/`.

## Commands
```bash
pip install -r requirements.txt            # Python 3.11+
python -m pytest -q                        # must pass after every code change (24 tests, ~5 s)
python -m grapheval run                    # full pipeline, offline mode, ~2 s, deterministic (seed 42)
python -m grapheval run --n 100 --seed 7   # other size / seed
python -m grapheval check-llm --backend claude_code --model haiku   # 1 call: is the LLM backend usable?
python -m grapheval run --backend claude_code --model haiku --stages rephrase   # LLM rewrites questions
python -m grapheval ask "ลาป่วยกี่วันต้องมีใบรับรองแพทย์"     # try the chatbot
python -m grapheval scan                   # PDPA scan of data/raw_docs
python -m grapheval kappa --file outputs/annotation/expert_review_sheet.xlsx
python -m grapheval approve --reviewer "<name>" --decision approved
python -m grapheval report                 # rebuild outputs/report/index.html from the last results
```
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

## LLM backends (`grapheval/llm.py`, `[llm]` in `config.toml`)
- `offline` (default): no LLM, rule + template. Everything works without any key.
- `claude_code`: shells out to `claude -p --output-format json --tools "" --strict-mcp-config` from a temp dir,
  using the user's Claude Code login. ~5–10 s per call; `concurrency` runs calls in parallel.
- `anthropic` (ANTHROPIC_API_KEY) and `openai_compat` (Typhoon / Ollama / vLLM via `base_url`).
- `stages` picks which steps use the LLM: `extract`, `rephrase`, `answer`, `judge`. A full LLM run is
  ~1,100 calls; `--stages rephrase` is ~300. Responses are cached in `outputs/cache/llm/`.

## Rules
- Never invent expert ratings, κ values, or timings. κ comes only from `python -m grapheval kappa` on a sheet
  that real people filled in. LLM review results are not expert ratings and never go in the `A_*`/`B_*` columns.
- Do not hand-edit generated results (`outputs/testset`, `outputs/eval`, `outputs/kg`, `outputs/report`); change code or data and rerun. `outputs/review/` is scratch space for `/review-questions`.
- Ask the user before any run that calls a paid or quota-limited LLM (any backend other than `offline`),
  and say roughly how many calls it will make. Prefer `--model haiku` and `--n` small for trials.
- Numbers, dates, conditions and negation are extracted with regex in `extract.py`, never by the LLM.
- Every generated question must stay answerable from its evidence (`Generator.answerable`), and the question
  text must not contain its own answer.
- Keep runs deterministic: randomness goes through the configured seed.
- `data/raw_docs` is a fictional company ("บริษัท ตัวอย่างอาหาร จำกัด"). Never add real employee data or real
  internal policies; run `python -m grapheval scan` after adding documents.
- Never read or print `.env` files or API keys.
- After changing `generate.py`, `extract.py`, or `ontology.py`: run the tests, rerun the pipeline, and report how
  coverage and single/multi-hop accuracy changed compared with the previous `outputs/eval/metrics.json`.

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
