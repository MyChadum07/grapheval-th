---
name: review-questions
description: Audit a sample of the generated synthetic questions against their source clauses with the question-reviewer subagent, then summarise problems by question type and suggest generator fixes. Use when the user wants to check question quality before expert review.
argument-hint: "[number of questions, default 20] [qtype filter]"
---

Audit synthetic question quality. Arguments: $ARGUMENTS
(first number = sample size, default 20; an optional word such as `bridge` or `aggregation` filters by qtype).

1. Make sure `outputs/testset/synthetic_testset.jsonl` exists; if not, run `python -m grapheval run` first.
2. Draw a reproducible sample (stratified by hop) into `outputs/review/sample.jsonl`:
   ```
   python -c "import json,random,sys,pathlib; n=int(sys.argv[1]); t=sys.argv[2] if len(sys.argv)>2 else ''; rows=[json.loads(l) for l in open('outputs/testset/synthetic_testset.jsonl',encoding='utf-8')]; rows=[r for r in rows if not t or r['qtype']==t]; rng=random.Random(42); s=rng.sample([r for r in rows if r['hop']=='single'], min(n//2, sum(r['hop']=='single' for r in rows))); s+=rng.sample([r for r in rows if r['hop']=='multi'], min(n-len(s), sum(r['hop']=='multi' for r in rows))); p=pathlib.Path('outputs/review'); p.mkdir(parents=True, exist_ok=True); (p/'sample.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in s),encoding='utf-8'); print(len(s))" <N> <qtype>
   ```
3. Delegate the review to the `question-reviewer` subagent. Give it the path `outputs/review/sample.jsonl`
   and ask it to write its verdicts to `outputs/review/llm_review.jsonl`. For more than 30 questions, split the
   sample into chunks of about 15 and run several reviewer subagents in parallel, each with its own output file,
   then concatenate them.
4. Summarise for the user in Thai:
   - pass rate per criterion (ถูกต้อง, ตอบได้จากเอกสาร, เป็นธรรมชาติ, ใช้งานได้), overall and per qtype
   - the most common issue codes, each with one example question id
   - concrete fixes in `grapheval/generate.py` (or `extract.py` / `ontology.py`) that would remove the issue,
     pointing at the function to change. Do not change code unless the user asks.
5. Say clearly that this is an LLM pre-check, not the expert review: its results must not be copied into the
   `A_*` / `B_*` columns of `outputs/annotation/expert_review_sheet.xlsx`, and κ still needs two human raters.
