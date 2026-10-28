---
name: analyze-failures
description: Find where the RAG chatbot fails on the synthetic and manual test sets (by hop, question type, category), classify the root causes, and propose or implement fixes to the chatbot. Use when the user asks why the chatbot is wrong or how to improve multi-hop accuracy.
argument-hint: "[qtype or hop to focus on, optional]"
---

Analyse chatbot failures. Focus (optional): $ARGUMENTS

1. Read `outputs/eval/results_synthetic.jsonl` and `outputs/eval/results_manual.jsonl`
   (run `python -m grapheval run` first if they are missing). Each row has `correct`, `facts_ok`, `retrieved`,
   `sections`, `selected_clauses`, `evidence`, `hop`, `qtype`, `question`, `reference`, `answer`.
2. Build a failure table by hop and by qtype with a short Python one-liner, not by reading every row.
3. Classify each failure into one cause, using the fields rather than guesses:
   - `retrieval_miss`: some evidence section is not in `retrieved`
   - `selection_miss`: sections were retrieved but an evidence clause is not in `selected_clauses`
   - `vocabulary_gap`: retrieval failed and the question uses colloquial words absent from the policy text
     (e.g. โอที, ลาพักร้อน, ผ่านโปร)
   - `answer_format`: the right clause was selected but a key fact still did not match (`facts_ok` has False)
   Show counts per cause and 2–3 example question ids for the biggest causes.
4. Propose fixes in `grapheval/rag.py` ranked by expected gain, for example: more `answer_clauses` for
   multi-hop questions, splitting "…และ…" questions into sub-queries and merging retrieved sections,
   a small synonym map applied to the query before BM25, or using the KG to add sections linked by
   cross-references. Estimate which failures each fix would address.
5. Only if the user agrees: implement one fix at a time, run `python -m pytest -q` and `python -m grapheval run`,
   and compare single-hop and multi-hop accuracy on both the synthetic and the manual sets before and after.
   Report a fix as an improvement only if the manual set does not get worse, so the chatbot is not tuned to the
   synthetic set alone.
