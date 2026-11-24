---
name: final-report
description: Draft the final project report (Thai) for the AI and Its Application course from the latest GraphEval-TH results, with every number taken from the output files.
argument-hint: "[optional: sections to focus on]"
disable-model-invocation: true
---

Draft the final report in Thai. Extra instructions from the user: $ARGUMENTS

1. Gather the material (read, do not guess):
   - `outputs/eval/metrics.json` (coverage, accuracy, time, kg, pdpa, kappa, corpus, candidates)
   - `outputs/testset/testset_manifest.json` and the last lines of `outputs/audit_log.jsonl`
   - `outputs/annotation/kappa_result.json` if it exists
   - `README.md` and `CLAUDE.md` for method and limitations
   - the proposal PDF if the user points to it
   - 3 example questions per hop from `outputs/testset/synthetic_testset.jsonl`, including their evidence
2. Write `reports/final_report_draft.md` with these sections:
   บทคัดย่อ · ที่มาและปัญหา · วัตถุประสงค์และตัวชี้วัด · ขอบเขต · วิธีการ (ข้อมูล, การสร้าง KG, การสร้างคำถาม
   single/multi-hop, การเลือกคำถามแบบเน้นความครอบคลุม, chatbot ต้นแบบ, การประเมิน) · ผลการทดลอง (ตารางเทียบเป้า
   ทั้ง 3 ข้อ, กราฟหรือตารางความครอบคลุมตามจำนวนข้อ, ความแม่นยำ single vs multi-hop แยกประเภท) · อภิปรายผล ·
   Responsible AI (PDPA, ความเป็นธรรมต่อหมวด, human-in-the-loop, audit log) · ข้อจำกัดและงานต่อไป · สรุป
3. Rules:
   - Every number must come from the files above; write the file and key next to it in an HTML comment,
     e.g. `<!-- metrics.json: coverage.synthetic.section_coverage -->`.
   - If κ is missing, write that expert review is pending and leave the value blank. Never estimate it.
   - Say which backend generated the questions (`manifest.generator`) and that the baseline manual set is simulated
     unless the user says it was replaced with the team's real set.
   - Mention both same-size coverage comparisons (`coverage.synthetic_selected_at_manual_size`: the system picks as
     many questions as the manual set; `coverage.synthetic_at_manual_size`: random subsets) so the comparison is fair.
   - Use `synthetic.lexical_overlap` vs `manual.lexical_overlap` when discussing why single-hop accuracy is high.
   - Report κ with `kappa_ci95`, `pabak` and `gwet_ac1`; explain the kappa paradox if κ is low but agreement is high.
     Never use a κ whose `stale` flag is true as the current result.
   - The time result depends on `time.assumptions` (`review_minutes_source` = measured or assumed); state them.
4. Tell the user where the draft is and list anything they must fill in themselves.
