---
name: add-hr-doc
description: Convert an HR policy document (md, docx, pdf, or pasted text) into the GraphEval-TH corpus format, add any new entities to the ontology, and check it with the PDPA scan, tests and a pipeline run.
argument-hint: "[path-to-document or 'paste']"
disable-model-invocation: true
---

Add a new HR policy document to the corpus. Source: $ARGUMENTS
(If no path was given, ask the user to paste the text or give a file path.)

1. Read the source. If it is a .docx or .pdf, read it with the project's reader
   (`python -c "from grapheval.corpus import _read_text; print(_read_text(__import__('pathlib').Path(r'<path>')))"`;
   install `python-docx` or `pypdf` if the error asks for it).
2. Privacy first. If the text contains names of real people, ID numbers, phone numbers, salaries of individuals,
   or anything that looks like a real company's internal policy, stop and ask the user to anonymise it.
   This corpus must stay fictional.
3. Pick the category (`leave` = การลา, `welfare` = สวัสดิการ, `salary` = เงินเดือนและค่าตอบแทน) and the next free
   document id in that folder (`HR-LV-NN`, `HR-WF-NN`, `HR-PY-NN`; list `data/raw_docs/<category>/` to see used ids).
4. Write `data/raw_docs/<category>/<ID>_<short_english_slug>.md` in exactly this shape:
   ```
   # <ชื่อระเบียบ>

   - รหัสเอกสาร: <ID>
   - หมวด: <การลา | สวัสดิการ | เงินเดือนและค่าตอบแทน>
   - ฉบับที่: 1
   - มีผลบังคับใช้: <date>
   - ผู้รับผิดชอบเอกสาร: ฝ่ายทรัพยากรบุคคล

   > เอกสารจำลองเพื่อการศึกษาในโครงงาน GraphEval-TH ของบริษัทสมมติ "บริษัท ตัวอย่างอาหาร จำกัด" ไม่ใช่นโยบายจริงขององค์กรใด

   ## 1. วัตถุประสงค์
   1.1 ...
   ## 2. <หัวข้อ>
   2.1 <one fact per clause>
   ```
   Rules for clauses: one fact per numbered clause; write numbers with units ("15 วันทำการ", "20,000 บาท",
   "ร้อยละ 5"); name the benefit in every clause (not "สิทธิ์ดังกล่าว"); state approvers as
   "ต้องได้รับอนุมัติจาก<ตำแหน่ง>" and documents as "ต้องแนบ<เอกสาร>"; cite other policies as "(HR-XX-NN)".
5. Run `python -m grapheval scan`. If any finding has severity `high`, stop and show it to the user.
6. Check that the extractor understands the new clauses:
   ```
   python -c "from grapheval.corpus import load_corpus; from grapheval.extract import extract_offline; c=load_corpus('data/raw_docs'); [print(f.clause_id, '|', f.primary, '|', [m['canonical'] for m in f.mentions if m['start']>=0]) for f in extract_offline(c) if f.doc_id=='<ID>']"
   ```
   Any benefit, document, approver or employee group that is missing from the mentions must be added to the
   matching table in `grapheval/ontology.py` (canonical name plus aliases, longest form first).
   New benefits go in `BENEFITS` inside the block for their category, because `BENEFIT_CATEGORY` uses the order.
7. Run `python -m pytest -q`, then `python -m grapheval run`.
8. Report in Thai: the new file path, how many sections and clauses it has, how many generated questions now use
   it (count rows in `outputs/testset/synthetic_testset.jsonl` whose `docs` include the new id), and the new
   overall section coverage.
