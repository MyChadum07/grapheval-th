# GraphEval-TH

ระบบสร้างชุดทดสอบสังเคราะห์ด้วย Knowledge Graph เพื่อประเมิน RAG Chatbot ภาษาไทยในงาน HR
*Synthetic Test-Set Generation via Knowledge Graph for Evaluating Thai HR RAG Chatbots*

โครงงานวิชา AI and Its Application — หัวข้อ 1 Synthetic Data Generation + หัวข้อ 8 Knowledge Graph and AI

---

## ทำอะไรได้บ้าง

```
เอกสาร HR ──► ตรวจ PDPA ──► สกัด Entity/Relation ──► Knowledge Graph ──► เดินกราฟ + LLM/เทมเพลต
   (md/docx/pdf)                (LLM หรือกฎ)            (networkx)            สร้างคำถาม single/multi-hop
                                                                                     │
       รายงาน HTML ◄── ประเมินผล (coverage, accuracy, เวลา, kappa) ◄── ทดสอบกับ RAG chatbot ◄─┘
```

```mermaid
flowchart LR
  A[เอกสารนโยบาย HR] --> B[PDPA scan]
  B --> C[สกัด entity / relation]
  C --> D[(Knowledge Graph)]
  D --> E[เดินกราฟเลือกข้อเท็จจริง<br/>เน้นหัวข้อที่ยังไม่ถูกถาม]
  E --> F[เทมเพลตไทย / LLM เกลาภาษา]
  F --> G[ชุดทดสอบสังเคราะห์ ~300 ข้อ]
  G --> H[RAG chatbot ต้นแบบ]
  H --> I[ประเมินผล + รายงาน]
  G --> J[ชีตผู้เชี่ยวชาญ 20%] --> K[Cohen's kappa]
```

| ส่วนในข้อเสนอ | ไฟล์ในโปรเจกต์ |
|---|---|
| เอกสารนโยบาย HR 3 หมวด (ลา สวัสดิการ เงินเดือน) จำลอง | `data/raw_docs/` (15 ไฟล์) |
| สกัด Entity/Relation → KG | `grapheval/extract.py`, `grapheval/kg.py`, `grapheval/ontology.py` |
| เดิน Graph + LLM สร้างคำถาม (single-hop / multi-hop) | `grapheval/generate.py` |
| RAG chatbot ต้นแบบ (Baseline เดียว) | `grapheval/rag.py` |
| Baseline: ชุดคำถามที่คนเขียนเอง | `data/manual_testset.jsonl` (60 ข้อ) |
| ตัวชี้วัด วัตถุประสงค์ 1–3 | `grapheval/evaluate.py`, `grapheval/annotate.py` |
| Responsible AI (PDPA, โควตาต่อหมวด, Human-in-the-loop, log) | `grapheval/pdpa.py`, `grapheval/audit.py` |
| รายงานผล | `outputs/report/index.html` |

## เริ่มใช้งาน (5 นาที)

ต้องใช้ Python 3.11 ขึ้นไป

```bash
pip install -r requirements.txt
python -m grapheval run          # รันทั้ง pipeline ในโหมด offline (ไม่ต้องมี API key)
python -m pytest -q              # ทดสอบ 24 ข้อ
```

เปิด `outputs/report/index.html` ในเบราว์เซอร์เพื่อดูผล (ต้องต่ออินเทอร์เน็ตเพื่อโหลดฟอนต์และ d3)

คำสั่งอื่น

```bash
python -m grapheval ask "ลาป่วยกี่วันต้องมีใบรับรองแพทย์"     # ถาม chatbot ต้นแบบ
python -m grapheval scan                                      # ตรวจข้อมูลส่วนบุคคลในเอกสาร
python -m grapheval kappa --file outputs/annotation/expert_review_sheet.xlsx
python -m grapheval approve --reviewer "ชื่อผู้ตรวจ" --decision approved --note "ตรวจ 60 ข้อแล้ว"
python -m grapheval report                                    # สร้างรายงานใหม่จากผลล่าสุด
python -m grapheval run --n 200 --seed 7                      # เปลี่ยนจำนวนคำถาม/seed
```

## ใช้กับ Claude Code

โปรเจกต์นี้ตั้งค่าไว้ให้ทำงานกับ [Claude Code](https://code.claude.com/docs/en/setup) แล้ว 2 แบบ

**แบบที่ 1: ให้ Claude Code ช่วยพัฒนาโปรเจกต์** — เปิด Terminal ที่โฟลเดอร์ `grapheval-th` แล้วพิมพ์ `claude`
(ครั้งแรกให้กดยอมรับ trust dialog) Claude Code จะอ่าน `CLAUDE.md` เพื่อรู้จักโปรเจกต์ และมีคำสั่งให้ใช้

| คำสั่ง | ทำอะไร |
|---|---|
| `/run-pipeline` | รัน pipeline แล้วสรุปผลเทียบเป้า 3 ข้อ และเทียบกับรอบก่อน |
| `/add-hr-doc <ไฟล์>` | แปลงเอกสาร HR ใหม่เป็นรูปแบบของโปรเจกต์ เพิ่ม entity ใน ontology ตรวจ PDPA แล้วรันใหม่ |
| `/review-questions 20` | ให้ subagent `question-reviewer` ตรวจคำถามตัวอย่างเทียบเอกสารต้นฉบับ (ตรวจเบื้องต้นก่อนส่งผู้เชี่ยวชาญ) |
| `/analyze-failures` | วิเคราะห์ว่า chatbot ตอบผิดเพราะอะไร (ดึงเอกสารพลาด, เลือกข้อผิด, คำพ้อง) และเสนอวิธีแก้ |
| `/final-report` | ร่างรายงานฉบับสมบูรณ์ภาษาไทยจากผลจริงใน `outputs/` ไว้ที่ `reports/final_report_draft.md` |

ไฟล์ที่เกี่ยวข้อง: `CLAUDE.md`, `.claude/settings.json` (อนุญาตให้รันเทสต์/pipeline แบบ offline ได้โดยไม่ต้องถามทุกครั้ง),
`.claude/skills/*/SKILL.md`, `.claude/agents/question-reviewer.md`

**แบบที่ 2: ใช้ Claude Code เป็น LLM ของ pipeline** (backend `claude_code`) — ใช้บัญชีที่ล็อกอิน Claude Code ไว้
(Pro, Max, Team, Enterprise หรือ Console) ไม่ต้องมี API key ในโปรเจกต์

```bash
python -m grapheval check-llm --backend claude_code --model haiku          # ทดสอบ 1 ครั้ง
python -m grapheval run --backend claude_code --model haiku --stages rephrase --n 30   # ลองชุดเล็ก
python -m grapheval run --backend claude_code --stages rephrase            # เกลาคำถาม 300 ข้อ (~300 ครั้ง)
python -m grapheval run --backend claude_code                              # ใช้ LLM ทุกขั้น (~1,100 ครั้ง)
```

- แต่ละครั้งใช้เวลาราว 5–10 วินาที ระบบเรียกพร้อมกัน 4 คำขอ (`--concurrency`) และนับรวมในโควตาการใช้งานของบัญชี
- เลือกขั้นที่ใช้ LLM ได้ด้วย `--stages` (`extract`, `rephrase`, `answer`, `judge`)
- คำตอบถูก cache ไว้ รันซ้ำไม่เรียกซ้ำ

## ใช้ LLM ผ่าน API

โหมด `offline` รันได้ทันทีโดยใช้ตัวสกัดแบบกฎ + เทมเพลตภาษาไทย เมื่อมี API ให้สลับ backend ได้โดยไม่ต้องแก้โค้ด
LLM ถูกใช้ 4 จุด: สกัด entity, เกลาคำถามให้เป็นภาษาพูด, ตอบคำถามใน chatbot และเป็นกรรมการตัดสินคำตอบ (LLM-as-judge)

```bash
# Claude API
export ANTHROPIC_API_KEY=...
python -m grapheval run --backend anthropic --model claude-sonnet-5-5

# API แบบ OpenAI-compatible เช่น Typhoon, vLLM (ดู base_url และชื่อโมเดลจากเอกสารของผู้ให้บริการ)
export LLM_API_KEY=...
python -m grapheval run --backend openai_compat --base-url https://<provider>/v1 --model <model-name>

# โมเดลบนเครื่องผ่าน Ollama
python -m grapheval run --backend openai_compat --base-url http://localhost:11434/v1 --model <model-name>
```

- คำตอบจาก LLM ถูก cache ไว้ที่ `outputs/cache/llm/` รันซ้ำไม่เสียโควตา และมีเพดาน `max_calls` ใน `config.toml`
- ก่อนรันยาว ให้ทดสอบด้วย `python -m grapheval check-llm --backend ...`
- ตัวเลข วันที่ เงื่อนไขอายุงาน และการปฏิเสธ (ไม่มีสิทธิ์/ไม่ได้รับ) สกัดด้วย regex เสมอ เพราะแม่นกว่า LLM เรื่องตัวเลข
- คำถามที่ LLM เขียนใหม่จะถูกตรวจว่าไม่เผยคำตอบ และเก็บคำถามต้นแบบไว้ใน `template_question` เพื่อตรวจย้อนกลับ

## ใช้กับเอกสารของตัวเอง

1. วางไฟล์ `.md` `.docx` หรือ `.pdf` ใน `data/raw_docs/` รูปแบบที่ระบบอ่าน:
   ```
   # ชื่อระเบียบ
   - รหัสเอกสาร: HR-LV-01
   - หมวด: การลา            (การลา | สวัสดิการ | เงินเดือนและค่าตอบแทน)
   ## 2. หัวข้อ
   2.1 ข้อความข้อย่อย
   ```
2. ในโหมด offline ให้เพิ่มชื่อสิทธิ์ เอกสาร ผู้อนุมัติ ใหม่ ๆ ใน `grapheval/ontology.py` (โหมด LLM ค้นพบเองได้)
3. แทน `data/manual_testset.jsonl` ด้วยชุดคำถามจริงที่ทีมเขียน (รูปแบบเดียวกัน) เพื่อเปรียบเทียบ coverage
4. `python -m grapheval run`

## ขั้นตอนตรวจโดยผู้เชี่ยวชาญ (วัตถุประสงค์ 2)

1. หลังรัน ระบบสุ่มคำถาม 20% แบบแบ่งชั้นตามหมวดและระดับไว้ใน `outputs/annotation/expert_review_sheet.xlsx`
2. ผู้เชี่ยวชาญ HR/QA 2 คนกรอก 1/0 แยกกันใน 4 เกณฑ์: ถูกต้อง, ตอบได้จากเอกสาร, เป็นธรรมชาติ, ใช้งานได้
3. `python -m grapheval kappa --file <ไฟล์>` → Cohen's kappa ต่อเกณฑ์ (เป้า ≥ 0.6) และอัตราที่ทั้งสองคนอนุมัติ
4. `python -m grapheval approve ...` บันทึกการอนุมัติชุดทดสอบลง `outputs/audit_log.jsonl` แล้ว `python -m grapheval report`

ระบบไม่สร้างคะแนนผู้เชี่ยวชาญขึ้นเอง ค่า kappa ในรายงานจึงว่างจนกว่าจะมีคนให้คะแนนจริง

## ผลจากการรันตัวอย่าง (โหมด offline, seed 42)

| ตัวชี้วัด | Baseline | ผล | เป้า |
|---|---|---|---|
| ความครอบคลุมหัวข้อ (วัตถุประสงค์ 1) | 55.6% (ชุดเขียนเอง 60 ข้อ) | **98.6%** (300 ข้อ) · 62.8% ที่ 60 ข้อเท่ากัน | ≥ 80% |
| ความครอบคลุมระดับข้อย่อย | 25.9% | 86.8% | – |
| Cohen's kappa (วัตถุประสงค์ 2) | – | รอผู้เชี่ยวชาญ | ≥ 0.6 |
| เวลา (วัตถุประสงค์ 3) | 32 ชม. (~4 วันทำงาน) | ~2 ชม. (ประมวลผล ~1 วิ + ตรวจ 60 ข้อ × 2 นาที) | ลด ≥ 50% |
| chatbot ตอบถูก single-hop / multi-hop | 49% / 0% (n=57/3) | 96% / 54% (n=171/129) | – |

ข้อสังเกตจากผล

- chatbot ต้นแบบตอบคำถาม multi-hop ผิดบ่อยกว่ามาก (เปรียบเทียบ, รวบรวมรายการ, เชื่อมข้ามเอกสาร) ชุดเขียนเองมี multi-hop แค่ 3 ข้อจึงมองไม่เห็นจุดอ่อนนี้
- ชุดเขียนเองใช้ภาษาพูด (“ลาพักร้อน”, “โอที”) chatbot แบบ BM25 จึงตอบถูกน้อย ส่วนคำถามสังเคราะห์แบบเทมเพลตยังใช้ถ้อยคำใกล้เอกสาร คะแนน single-hop จึงสูงเกินจริง ใช้โหมด LLM เพื่อเกลาภาษาให้ใกล้ผู้ใช้จริงก่อนสรุป
- ที่จำนวนข้อเท่ากัน ส่วนต่างความครอบคลุมเหลือราว 7 จุด ความได้เปรียบหลักมาจากการสร้างได้มากและเลือกคำถามที่เน้นหัวข้อที่ยังไม่ถูกถาม
- ตัวเลขเวลาเป็นสมมติฐานใน `config.toml` (`manual_effort_hours`, `review_minutes_per_question`) ควรจับเวลาจริงของทีม

## ชนิดคำถามที่สร้าง

| ระดับ | ชนิด | ตัวอย่าง |
|---|---|---|
| single | จำนวน/วงเงิน, กำหนดเวลา, เงื่อนไข, วันที่, เอกสาร, ผู้อนุมัติ, ช่องทาง, มีสิทธิ์หรือไม่ | ลาป่วยตั้งแต่กี่วันทำการติดต่อกันขึ้นไปต้องแนบใบรับรองแพทย์ |
| multi | เปรียบเทียบ | ระหว่างลาพักร้อน (อายุงานไม่ถึง 3 ปี) กับลากิจ อย่างใดได้จำนวนวันมากกว่ากัน และต่างกันกี่วัน |
| multi | เชื่อมข้ามเอกสาร (bridge) | ค่าล่วงเวลาในวันหยุดได้กี่เท่าของอัตราค่าจ้างรายชั่วโมง และอัตราค่าจ้างรายชั่วโมงคำนวณจากค่าจ้างรายวันหารด้วยเท่าไร |
| multi | รวบรวมรายการ | มีสิทธิ์หรือสวัสดิการใดบ้างที่ต้องใช้สำเนาใบมรณบัตร |
| multi | ขั้นตอนการใช้สิทธิ์ | หากต้องการลาอุปสมบท ต้องแนบเอกสารใด ต้องได้รับอนุมัติจากใคร และต้องยื่นล่วงหน้ากี่วัน |

ทุกคำถามเก็บ `evidence` (เลขข้อในเอกสาร), `path` (โหนดที่เดินในกราฟ) และ `key_facts` ที่ใช้ตัดสินคำตอบ

## ผลลัพธ์ที่ได้ (`outputs/`)

| ไฟล์ | เนื้อหา |
|---|---|
| `testset/synthetic_testset.jsonl` `.csv` `.xlsx` | ชุดทดสอบสังเคราะห์ |
| `testset/testset_manifest.json` | สถานะ (draft/approved), hash, ผู้อนุมัติ |
| `kg/graph.json` `graph.graphml` `triples.csv` | Knowledge Graph (เปิดใน Gephi / นำเข้า Neo4j ได้) |
| `eval/metrics.json`, `results_*.jsonl` | ผลประเมินทั้งหมด และคำตอบของ chatbot รายข้อ |
| `annotation/expert_review_sheet.xlsx` | ชีตให้ผู้เชี่ยวชาญให้คะแนน |
| `pdpa_scan.json`, `audit_log.jsonl` | ผลตรวจข้อมูลส่วนบุคคล และบันทึกการสร้าง/อนุมัติ |
| `report/index.html` | รายงานผลแบบโต้ตอบได้ |

## โครงสร้างโค้ด

```
grapheval/
  corpus.py     อ่านเอกสาร -> Document / Section / Clause
  pdpa.py       ตรวจเลขบัตรประชาชน (checksum), ชื่อบุคคล, เบอร์, อีเมล, เลขบัญชี
  ontology.py   พจนานุกรม entity ด้าน HR + entity resolution
  extract.py    สกัด entity, จำนวน (บทบาท: ค่า/กำหนดเวลา/เงื่อนไข), วันที่, การอ้างอิง, การปฏิเสธ
  kg.py         สร้างกราฟ networkx + export
  generate.py   สร้างคำถาม 13 ชนิด, เลือกแบบเน้นความครอบคลุม + โควตาต่อหมวด, เกลาภาษา
  rag.py        BM25 (PyThaiNLP) + ตัวตอบ extractive / LLM
  evaluate.py   coverage, coverage@N, accuracy ตามระดับ/ชนิด, retrieval recall
  annotate.py   สุ่มแบบแบ่งชั้น, ชีต Excel, Cohen's kappa
  audit.py      audit log แบบ append-only
  report.py     รายงาน HTML
  llm.py        backend: offline / claude_code / anthropic / openai_compat + cache + เรียกพร้อมกัน
  pipeline.py   ขั้นตอนทั้งหมดพร้อมจับเวลา
  cli.py        คำสั่ง command line
CLAUDE.md       คู่มือโปรเจกต์สำหรับ Claude Code
.claude/        settings, skills (/run-pipeline ฯลฯ) และ subagent question-reviewer
```

## ข้อจำกัด

- เอกสารทั้งหมดเป็นของบริษัทสมมติ ไม่มีข้อมูลพนักงานจริง (ตามขอบเขต out of scope)
- ชุดเขียนเอง 60 ข้อเป็นชุดจำลองแบบที่ทีม HR มักเขียนจาก FAQ ควรแทนด้วยชุดจริงก่อนสรุปผล
- โหมด offline ตัดสินคำตอบด้วย key facts ซึ่งเข้มงวดกับรูปแบบตัวเลข/ชื่อ อาจนับคำตอบที่ถูกแต่ใช้คำต่างเป็นผิด
- คำถาม multi-hop ในโหมด offline เป็นแบบประกอบสองส่วน (“…และ…”) โหมด LLM จะหลอมเป็นคำถามเดียว
- คลังจำลองมี 15 เอกสาร 87 หัวข้อ เล็กกว่าเอกสารจริง (~200 หน้า)
