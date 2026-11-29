# GraphEval-TH

ระบบสร้างชุดทดสอบสังเคราะห์ด้วย Knowledge Graph เพื่อประเมิน RAG Chatbot ภาษาไทยในงาน HR
*Synthetic Test-Set Generation via Knowledge Graph for Evaluating Thai HR RAG Chatbots*

โครงงานวิชา AI and Its Application — หัวข้อ 1 Synthetic Data Generation + หัวข้อ 8 Knowledge Graph and AI

**เว็บไซต์:** https://mychadum07.github.io/grapheval-th/ — รายงานผลการทดลองหลัก รายงานบริษัทสาธิต สไลด์ และคู่มืออธิบายโครงงาน
(หน้านิ่งที่ `.github/workflows/pages.yml` สร้างจาก `site/index.html`, `outputs/report/`, `outputs/company/report/` และ `presentation/`
ทุกครั้งที่ push ขึ้น `master` แชทบอทตัวจริงยังต้องรันในเครื่องด้วย `python -m hrbot`)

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

ต้องใช้ Python 3.10 ขึ้นไป (Python 3.10 ใช้แพ็กเกจ `tomli` แทน `tomllib` ซึ่งอยู่ใน requirements แล้ว)

```bash
pip install -r requirements.txt
python -m grapheval run          # รันทั้ง pipeline ในโหมด offline (ไม่ต้องมี API key)
python -m pytest -q              # ทดสอบ 65 ข้อ (~15 วินาที) รวมการรันทั้ง pipeline 2 รอบเพื่อตรวจว่าผลซ้ำได้
```

เปิด `outputs/report/index.html` ในเบราว์เซอร์เพื่อดูผล (ไฟล์เดียวจบ ฝังฟอนต์และ d3 ไว้แล้ว เปิดได้โดยไม่ต้องต่ออินเทอร์เน็ต)
ส่งออกกราฟเป็น PNG สำหรับสไลด์: `python scripts/export_figures.py` (ต้องมี Playwright) → `reports/figures/`

คำสั่งอื่น

```bash
python -m grapheval ask "ลาป่วยกี่วันต้องมีใบรับรองแพทย์"     # ถาม chatbot ต้นแบบ
python -m grapheval scan                                      # ตรวจข้อมูลส่วนบุคคลในเอกสาร
python -m grapheval kappa --file outputs/annotation/expert_review_sheet.xlsx
python -m grapheval kappa --file <ชีต> --llm-review outputs/review/llm_review.jsonl   # เทียบผลตรวจของ LLM กับผู้เชี่ยวชาญ
python -m grapheval approve --reviewer "ชื่อผู้ตรวจ" --decision approved --note "ตรวจ 60 ข้อแล้ว"
python -m grapheval report                                    # สร้างรายงานใหม่จากผลล่าสุด
python -m grapheval run --n 200 --seed 7                      # เปลี่ยนจำนวนคำถาม/seed
python -m grapheval --version
```

## แชทบอท HR สาธิต 2 โหมด (องค์กรจำลอง 26 คน)

```bash
python -m hrbot        # แชทบอท http://127.0.0.1:8000 + บริการ GraphEval-TH http://127.0.0.1:8100 แล้วเปิดเบราว์เซอร์
```

แชทบอท HR ของ "บริษัท ครัวตัวอย่าง จำกัด" (ครัวกลางสมมติ พนักงาน 26 คน 6 ฝ่าย) ตอบเรื่องวันหยุดและวันลาของแต่ละคนจาก
ข้อมูลพนักงานจำลอง และค้นระเบียบ 17 ฉบับด้วย RAG (BM25 ของ GraphEval-TH + พจนานุกรมคำพ้องภาษาพูด) มุมขวาบนสลับได้ 2 โหมด

| โหมดธรรมดา | เชื่อม GraphEval-TH |
|---|---|
| แชทบอทอย่างเดียว: ถามวันลาคงเหลือ วันหยุดของฉัน คำนวณวันลา ยื่น/ยกเลิก/อนุมัติใบลา ดูข้อมูลทีม | ทุกคำตอบมี **ตราประทับ** ผ่าน/ไม่ผ่าน พร้อมคำตอบที่ถูก เหตุผล และเส้นทางหลักฐานใน KG |
| แผงขวา: บัตรตอกเวลาแสดงวันลาที่ใช้/รออนุมัติ/คงเหลือ วันหยุดที่จะถึง ใบลาของฉัน | แท็บ GraphEval-TH: **▶ ยิงชุดทดสอบใส่บอท** ได้คะแนน single-hop / multi-hop / รายบุคคล + รายการข้อผิด (กดถามซ้ำได้) |
| ไม่มีการเชื่อมต่อ GraphEval เลย | เครื่องมือผู้นำเสนอ: เปิดบั๊กจำลองในบอท (อายุงาน / ปฏิทิน) เพื่อดูว่า GraphEval จับได้ |

ทั้ง 2 โหมดเลือกวิธีตอบได้ที่สวิตช์ **ตอบด้วย: ระบบกฎ | LLM** เหนือช่องพิมพ์ โหมด LLM เปิดเองเมื่อมี API key
ใน `.env` — ดู [ต่อ LLM ผ่าน API](#ต่อ-llm-ผ่าน-api-มี-key-แล้วใช้ได้ทันที)

```
 เบราว์เซอร์ ── /api/chat ──►  hrbot :8000  (กฎ HR + ข้อมูลพนักงาน + RAG)
     │                              ▲
     └─ /api/check, /api/run ─► GraphEval-TH :8100 ──HTTP──┘   ยิงคำถามใส่บอทแบบ dry_run
                                    │
             KG ของระเบียบ + ข้อมูลพนักงาน ──► คำถามรายบุคคล + เฉลยที่คำนวณเอง (ไม่ import โค้ดบอท)
```

**คำถามรายบุคคล (persona)** — `grapheval/persona.py` สร้างคำถาม 21 แบบ × พนักงานทุกคน (329 ข้อ) เช่น "ฉันเหลือวันลาพักร้อนกี่วัน",
"ถ้าลา 4–8 ธ.ค. ใช้วันลากี่วัน", "วันพ่อปีนี้ฉันได้หยุดวันไหน", "เงินเดือนของคุณธนพลเท่าไหร่" (ต้องปฏิเสธ) แล้ว **คำนวณเฉลยเอง** จากตัวเลขใน KG
(ขั้นอายุงาน 6/8/10/12 วัน, ทดลองงาน 119 วัน, วันหยุด 16 วัน, กฎหยุดชดเชย, วันลาสะสม ฯลฯ) กับข้อมูลใน `data/company/`
คำตอบถูกตัดสินด้วย key facts แบบ `near` (ตัวเลขต้องอยู่ถัดจากคำว่า "เหลือ" ไม่ใช่แค่ปรากฏที่ไหนก็ได้)

ผลของบอท v1 (offline, seed 42, ปิดบั๊กจำลอง) — ดูรายงานที่ `outputs/company/report/index.html` หรือ http://127.0.0.1:8100/report/

| ชุดทดสอบ | ข้อ | ตอบถูก |
|---|---|---|
| สังเคราะห์ single-hop | 102 | 100% |
| สังเคราะห์ multi-hop | 99 | 72.7% |
| เขียนเอง (ภาษาพูด) | 42 | 95.2% |
| รายบุคคล (persona) | 329 | 85.7% — วงเงิน OPD คงเหลือ / อัตราสมทบ PVD / เบี้ยขยันเดือนนี้ = 0% (บอทยังไม่ดึงข้อมูลรายบุคคลเรื่องนี้) |
| รายบุคคล + บั๊กอายุงาน | 329 | 81.2% (พักร้อนคงเหลือ/สิทธิ์ผิด 7 คน) |
| รายบุคคล + บั๊กปฏิทิน | 329 | 77.8% (นับวันลาของพนักงานกะ/วันเสาร์/วันหยุดผิด) |

ความครอบคลุมหัวข้อของระเบียบบริษัทนี้: ชุดสังเคราะห์ 98.6% เทียบกับชุดเขียนเอง 38.6% (ที่ขนาด 42 ข้อเท่ากัน ชุดที่ระบบเลือก 80.0%)

คำสั่งที่เกี่ยวข้อง

```bash
python -m grapheval run --config config.company.toml                                   # สร้าง/ประเมินด้วย RAG ต้นแบบ
python -m grapheval run --config config.company.toml --target http://127.0.0.1:8000/api/chat   # ประเมิน hrbot ผ่าน HTTP
python -m grapheval serve --config config.company.toml                                 # เปิดเฉพาะบริการ GraphEval-TH
python -m hrbot --no-grapheval                                                         # เปิดเฉพาะแชทบอท
python scripts/make_company_data.py                                                    # สร้างข้อมูลพนักงานจำลองใหม่ (ผลเดิมทุกครั้ง)
```

ขั้นตอนนำเสนอทีละข้อ: [`docs/demo_script.md`](docs/demo_script.md) · รายละเอียดข้อมูลจำลอง: [`data/company/README.md`](data/company/README.md)
การทดลองเดิม (`config.toml`, `data/raw_docs`, `outputs/`) ไม่เปลี่ยน — คำศัพท์ HR ของบริษัทใหม่โหลดแยกผ่าน `paths.ontology_extra`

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

## ต่อ LLM ผ่าน API (มี key แล้วใช้ได้ทันที)

ทุกอย่างใช้ได้โดยไม่ต้องมี key (แชทบอทใช้ **ระบบกฎ** + ค้นระเบียบด้วย BM25, pipeline ใช้โหมด `offline`)
เมื่อใส่ API key ของผู้ให้บริการรายใดรายหนึ่ง หรือเปิด Ollama ที่มีโมเดลไว้บนเครื่อง แชทบอทจะเปิด **โหมด LLM** เองตอนเริ่ม
`python -m hrbot` โดยไม่ต้องแก้โค้ด
และ pipeline ของ GraphEval-TH ก็ใช้ key เดียวกันได้ด้วย `--provider`

| provider | ตัวแปรใน `.env` | รุ่นเริ่มต้น | สร้าง key ที่ |
|---|---|---|---|
| `anthropic` (Claude API) | `ANTHROPIC_API_KEY` | `claude-haiku-5-5` | console.anthropic.com/settings/keys |
| `openai` | `OPENAI_API_KEY` | `gpt-6-luna` | platform.openai.com/api-keys |
| `typhoon` (โมเดลภาษาไทยของ SCB 10X) | `TYPHOON_API_KEY` | `typhoon-v2.5-30b-a3b-instruct` | playground.opentyphoon.ai |
| `gemini` | `GEMINI_API_KEY` | `gemini-3.8-flash` | aistudio.google.com/apikey |
| `ollama` (โมเดลบนเครื่องตัวเอง ใช้การ์ดจอ) | ไม่ต้องมี | Typhoon ที่ติดตั้งไว้ | ollama.com/download — ดู[หัวข้อถัดไป](#รันโมเดลบนเครื่องตัวเอง-ollama--การ์ดจอ) |
| `claude_code` (บัญชีที่ล็อกอิน Claude Code) | ไม่ต้องมี | `haiku` | — |
| `openai_compat` (gateway ขององค์กร, vLLM ฯลฯ) | `LLM_API_KEY` | ระบุเอง + `base_url` | — |

ชื่อรุ่นของผู้ให้บริการเปลี่ยนบ่อย ใช้ `python -m hrbot models` ดูรุ่นที่ key ของคุณเรียกได้จริงก่อนแก้ `model`

### วิธีที่ 1: ให้ตัวช่วยตั้งค่าให้ (แนะนำ)

```bash
python -m hrbot setup
```

เลือก provider → วาง key (ตัวอักษรไม่แสดงบนจอ) → เลือกรุ่นจากรายชื่อที่ key ใช้ได้ → ทดสอบเรียก 1 ครั้ง
แล้วบันทึก key ลง `.env` และค่าอื่นลง `hrbot.toml` (ไฟล์เดิมสำรองไว้ที่ `hrbot.toml.bak`)

### วิธีที่ 2: ใส่ key เอง

```bash
copy .env.example .env      # Windows  (macOS/Linux: cp .env.example .env)
notepad .env                # เติม key บรรทัดเดียวพอ เช่น  TYPHOON_API_KEY=sk-xxxxxxxx
```

`hrbot.toml` ตั้งไว้เป็น `provider = "auto"` คือเลือกจาก key ที่พบตามลำดับ Anthropic → OpenAI → Typhoon → Gemini
ถ้าไม่พบ key เลยแต่เปิด Ollama ที่มีโมเดลไว้ จะใช้โมเดลบนเครื่องแทน
ถ้ามีหลาย key แล้วอยากระบุเอง ให้แก้เป็น `provider = "typhoon"` เป็นต้น แก้ `.env` หรือ `hrbot.toml` แล้วต้องเปิด `python -m hrbot` ใหม่

### เปิดใช้

```bash
python -m hrbot check-llm   # ทดสอบเรียก 1 ครั้งตามค่าใน hrbot.toml
python -m hrbot models      # รายชื่อรุ่นที่ key นี้ใช้ได้ (* = รุ่นที่ตั้งไว้)
python -m hrbot             # หน้าจอขึ้น "โหมด LLM พร้อม: provider=... model=..."
```

เหนือช่องพิมพ์มีสวิตช์ **ตอบด้วย: ระบบกฎ | LLM** ถ้ายังไม่มี key ปุ่ม LLM จะกดไม่ได้และบอกให้รัน `python -m hrbot setup`
ในโหมด LLM ใต้คำตอบมีป้ายบอกว่าใครเขียน: "ตอบโดย LLM · รุ่น · เวลา", "ตอบโดยระบบกฎ — …" (เรื่องที่ตั้งใจไม่ผ่าน LLM
เช่น การยื่นใบลา) หรือ "ใช้คำตอบจากระบบกฎ — เหตุผล" สีส้ม (เรียก API ไม่สำเร็จ หรือ LLM เขียนตัวเลขไม่ตรงกับข้อมูล)

**โหมด LLM ทำงานอย่างไร**

- ระบบกฎยังคำนวณตัวเลข (วันลาคงเหลือ วันหยุดชดเชย จำนวนวันทำการ) และค้นข้อระเบียบเหมือนเดิม
  LLM ได้รับผลคำนวณ + ข้อระเบียบที่ค้นได้ แล้วเรียบเรียงเป็นคำตอบภาษาคนพร้อมอ้างข้อระเบียบ
- `guard_numbers`: ถ้า LLM เขียนตัวเลขที่ไม่มีในข้อมูล (เช่น เดาจำนวนวันลา หรือแปลง พ.ศ. เป็น ค.ศ.) จะแสดงคำตอบจากระบบกฎแทน
- การยื่น/ยกเลิก/อนุมัติใบลา และการปฏิเสธเมื่อถามข้อมูลส่วนบุคคลของคนอื่น ไม่ผ่าน LLM
- ถ้าเรียก API ไม่สำเร็จ (key ผิด โควตาหมด เน็ตหลุด) แชทไม่ล่ม แต่ตอบด้วยระบบกฎและบอกเหตุผลใต้คำตอบ
- ในโหมดเชื่อม GraphEval-TH ตราประทับตรวจข้อความที่ LLM เขียนจริง ถ้า LLM ตัดข้อมูลสำคัญทิ้ง
  (เช่น ไม่บอกวันหยุดชดเชย) จะขึ้น "ไม่ผ่าน" ใช้เทียบระบบกฎกับ LLM ตอนนำเสนอได้

**ค่าใช้จ่าย**

- ถาม 1 ข้อ = เรียก API 1 ครั้ง คำถามเดิมกับข้อมูลเดิมใช้ cache ใน `outputs/cache/llm_hrbot/` ไม่เสียซ้ำ
- ปุ่ม **▶ ยิงชุดทดสอบใส่บอท** ในโหมด LLM เรียก 1 ครั้งต่อข้อ หน้าเว็บจึงตั้งเริ่มที่สุ่ม 100 ข้อ
  (ทั้งชุด 530 ข้อ สุ่มแบบแบ่งสัดส่วนตามกลุ่ม ด้วย seed คงที่ จึงได้ชุดเดิมทุกครั้ง)
- `max_calls` ใน `hrbot.toml` เป็นเพดานจำนวนครั้งต่อการเปิดโปรแกรม 1 ครั้ง

| ค่าใน `hrbot.toml` `[llm]` | ความหมาย |
|---|---|
| `enabled` | `"auto"` เปิดเองเมื่อพบ key · `true` · `false` |
| `provider` / `model` | `"auto"` หรือชื่อ provider ในตารางข้างบน / เว้นว่าง = รุ่นเริ่มต้น |
| `base_url` / `api_key_env` | สำหรับ `openai_compat`, `ollama` หรือ gateway ขององค์กร |
| `default_mode` | หน้าเว็บเริ่มที่ `"llm"` หรือ `"rules"` |
| `temperature`, `max_tokens`, `timeout`, `max_calls`, `cache`, `guard_numbers` | ปรับการเรียก API |
| `num_ctx`, `keep_alive`, `think` | เฉพาะ Ollama: ความยาว context, เวลาที่ให้โมเดลค้างในการ์ดจอ, ปิด/เปิดโหมดคิดก่อนตอบ |

### รันโมเดลบนเครื่องตัวเอง (Ollama + การ์ดจอ)

ใช้การ์ดจอของเครื่องตอบแทน API ได้ ไม่ต้องมี key ไม่มีค่าใช้จ่ายต่อครั้ง ข้อมูลไม่ออกนอกเครื่อง และตอนนำเสนอไม่ต้องพึ่งเน็ต

1. ติดตั้ง Ollama จาก https://ollama.com/download แล้วเปิดโปรแกรมไว้ (ทำงานเบื้องหลังที่ `127.0.0.1:11434`)
   ถ้าใช้การ์ด NVIDIA ให้อัปเดตไดรเวอร์เป็นรุ่นล่าสุดก่อน
2. ดาวน์โหลดโมเดลภาษาไทย (ครั้งเดียว) เช่น
   ```bash
   ollama pull scb10x/typhoon2.1-gemma3-12b
   ```
3. เปิด `python -m hrbot` ได้เลย — ถ้าไม่มี key ใน `.env` ระบบเจอ Ollama เองและเลือกโมเดล Typhoon ที่ติดตั้งไว้
   หรือรัน `python -m hrbot setup` แล้วเลือก **5) Ollama** เพื่อเลือกโมเดลเองและวัดความเร็ว
4. ตอนเริ่ม โปรแกรมโหลดโมเดลเข้าการ์ดจอให้ก่อน (ขึ้นว่า "โหลดโมเดลเสร็จใน … วินาที") ตรวจว่ารันบนการ์ดจอทั้งตัวด้วย
   `ollama ps` — ช่อง PROCESSOR ควรเป็น `100% GPU` ถ้าขึ้นว่าแบ่งกับ CPU แปลว่าโมเดลใหญ่เกิน VRAM จะช้าลงมาก

โมเดลที่เหมาะกับการ์ดจอ 16 GB (เช่น RTX 5070 Ti) — ชื่อและขนาดตามหน้า ollama.com/scb10x

| โมเดล | ไฟล์ | เหมาะกับ |
|---|---|---|
| `scb10x/typhoon2.1-gemma3-12b` | 7.8 GB | เริ่มที่ตัวนี้: ภาษาไทยดี ลงการ์ดจอได้ทั้งตัว |
| `scb10x/typhoon2.5-qwen3-4b` | 2.5 GB | เร็วที่สุด เหมาะกับยิงชุดทดสอบหลายร้อยข้อ |
| `scb10x/typhoon2.5-qwen3-30b-a3b` | 19 GB | ใหญ่กว่า VRAM 16 GB ส่วนเกินไปอยู่ใน RAM ช้าลง (ต้องมี RAM เครื่องพอ) |

โมเดลทั่วไปอื่นใน Ollama ก็ใช้ได้ ถ้าเป็นโมเดลที่ "คิดก่อนตอบ" ระบบปิดโหมดคิดให้เอง (`think = "auto"`) เพื่อให้ตอบเร็ว
การใช้โมเดล Typhoon ถือว่ายอมรับข้อตกลงของ OpenTyphoon (opentyphoon.ai)

- ไม่ต้องตั้ง `OLLAMA_CONTEXT_LENGTH`: แชทบอทขอ context 8192 ให้เอง (`num_ctx`) ซึ่งเกินพอ (prompt ยาวสุดราว 1,700 ตัวอักษร)
- `keep_alive = "30m"` ให้โมเดลค้างในการ์ดจอ 30 นาทีหลังตอบ คำถามถัดไปจึงไม่ต้องรอโหลดใหม่
- ปุ่มยิงชุดทดสอบในโหมด LLM บอกเวลาโดยประมาณจากเวลาเฉลี่ยต่อข้อที่ถามไปแล้ว (โมเดลบนเครื่องไม่เสียเงิน แต่ใช้เวลา)
- ใช้ GraphEval เทียบโมเดลได้: ยิงชุดทดสอบด้วยรุ่น 4B แล้วสลับเป็น 12B (`python -m hrbot setup`) เทียบคะแนนกับระบบกฎ
  แล้วสรุปด้วย `python scripts/compare_live_runs.py` → `reports/chatbot_llm_comparison.md` (ผลที่วัดแล้วอยู่ในไฟล์นั้น)
- pipeline: `python -m grapheval check-llm --provider ollama` และ `python -m grapheval run --provider ollama --stages rephrase --n 30`

### ใช้ LLM ใน pipeline ของ GraphEval-TH

LLM ถูกใช้ได้ 4 จุด: สกัด entity, เกลาคำถามให้เป็นภาษาพูด, ตอบคำถามใน chatbot ต้นแบบ และเป็นกรรมการตัดสินคำตอบ (LLM-as-judge)
คำสั่งเหล่านี้อ่าน key จาก `.env` เดียวกัน

```bash
python -m grapheval check-llm --provider typhoon                         # ทดสอบ 1 ครั้ง
python -m grapheval run --provider typhoon --stages rephrase --n 30      # ลองชุดเล็ก (~30 ครั้ง)
python -m grapheval run --provider anthropic --model claude-sonnet-5-5   # ใช้ LLM ทุกขั้น (~1,100 ครั้ง)
python -m grapheval run --backend openai_compat --base-url https://<provider>/v1 --model <ชื่อรุ่น>   # API อื่น
```

- คำตอบจาก LLM ถูก cache ไว้ที่ `outputs/cache/llm/` รันซ้ำไม่เสียโควตา และมีเพดาน `max_calls` ใน `config.toml`
- ตัวเลข วันที่ เงื่อนไขอายุงาน และการปฏิเสธ (ไม่มีสิทธิ์/ไม่ได้รับ) สกัดด้วย regex เสมอ เพราะแม่นกว่า LLM เรื่องตัวเลข
- คำถามที่ LLM เขียนใหม่จะถูกตรวจว่าไม่เผยคำตอบ และเก็บคำถามต้นแบบไว้ใน `template_question` เพื่อตรวจย้อนกลับ

### ความปลอดภัยของ key

- `.env` อยู่ใน `.gitignore` ห้าม commit หรือส่งไฟล์นี้ให้ใคร โปรแกรมไม่พิมพ์ key ออกจอ (แสดงแค่ชื่อตัวแปร)
- Claude Code ในโปรเจกต์นี้ถูกตั้งไว้ไม่ให้อ่าน `.env` (`.claude/settings.json`)
- ถ้า key หลุด ให้ลบแล้วสร้างใหม่ที่หน้าเว็บของผู้ให้บริการ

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
   และกรอกเวลาที่ใช้ตรวจทั้งหมด (นาที) ในชีต “ผู้ประเมิน” — ระบบจะใช้เวลาจริงนี้แทนค่าสมมติฐานในวัตถุประสงค์ 3
3. `python -m grapheval kappa --file <ไฟล์>` → ต่อเกณฑ์: Cohen's kappa (เป้า ≥ 0.6) พร้อมช่วงความเชื่อมั่น 95% (bootstrap),
   PABAK, Gwet's AC1, ร้อยละที่เห็นตรงกัน และอัตราที่ทั้งสองคนอนุมัติ
4. `python -m grapheval approve ...` บันทึกการอนุมัติชุดทดสอบลง `outputs/audit_log.jsonl` แล้ว `python -m grapheval report`

- **อ่านค่า kappa อย่างระวัง:** ถ้าคำถามเกือบทุกข้อผ่าน kappa อาจต่ำมากทั้งที่สองคนเห็นตรงกันเกือบทุกข้อ (kappa paradox)
  เช่น เห็นตรงกัน 58 จาก 60 ข้อแต่ได้ κ ≈ 0 ขณะที่ AC1 ≈ 0.97 จึงควรรายงาน PABAK / AC1 คู่กับ κ เสมอ
- รันใหม่ไม่ทับชีตที่มีคะแนนแล้ว ระบบจะเขียนชีตใหม่เป็น `expert_review_sheet.new.xlsx` แทน
- ถ้าคำถามในชุดทดสอบเปลี่ยนหลังผู้เชี่ยวชาญให้คะแนน (เช่น รันด้วย LLM rephrase) รายงานจะแจ้งว่าผล kappa เป็นของชุดรุ่นก่อน
- ผลตรวจเบื้องต้นจาก `/review-questions` ไม่ถูกใส่ในชีตของผู้เชี่ยวชาญ (กันการชี้นำ) แต่เทียบภายหลังได้ด้วย `--llm-review`

ระบบไม่สร้างคะแนนผู้เชี่ยวชาญขึ้นเอง ค่า kappa ในรายงานจึงว่างจนกว่าจะมีคนให้คะแนนจริง
(โครงงานรอบนี้ไม่ได้จัดรอบให้ผู้เชี่ยวชาญให้คะแนน ชีตและ `docs/rater_guide.md` เตรียมไว้ให้ใช้ภายหลัง)

## ผลจากการรันตัวอย่าง (โหมด offline, seed 42)

| ตัวชี้วัด | Baseline | ผล | เป้า |
|---|---|---|---|
| ความครอบคลุมหัวข้อ (วัตถุประสงค์ 1) | 55.6% (ชุดเขียนเอง 60 ข้อ) | **98.6%** (300 ข้อ) | ≥ 80% |
| ความครอบคลุมที่ 60 ข้อเท่ากัน | 55.6% | ระบบเลือกเอง 60 ข้อ **98.6%** · สุ่ม 60 ข้อจากชุด 300 ข้อ 62.8% | – |
| ความครอบคลุมระดับข้อย่อย | 25.9% | 86.8% | – |
| Cohen's kappa (วัตถุประสงค์ 2) | – | ไม่ได้วัดในรอบนี้ (ไม่มีรอบผู้เชี่ยวชาญ) | ≥ 0.6 |
| เวลา (วัตถุประสงค์ 3) | 32 ชม. (~4 วันทำงาน) | ~2 ชม. (ประมวลผล ~1 วิ + ตรวจ 60 ข้อ × 2 นาที) | ลด ≥ 50% |
| chatbot ตอบถูก single-hop / multi-hop | 49% / 0% (n=57/3) | 96% / 54% (n=171/129) | – |
| คำในคำถาม single-hop ที่ซ้ำกับข้อความหลักฐาน | 62% | 91% | – |

ข้อสังเกตจากผล

- chatbot ต้นแบบตอบคำถาม multi-hop ผิดบ่อยกว่ามาก (เปรียบเทียบ, รวบรวมรายการ, เชื่อมข้ามเอกสาร) ชุดเขียนเองมี multi-hop แค่ 3 ข้อจึงมองไม่เห็นจุดอ่อนนี้
- ชุดเขียนเองใช้ภาษาพูด (“ลาพักร้อน”, “โอที”) chatbot แบบ BM25 จึงตอบถูกน้อย ส่วนคำถามสังเคราะห์แบบเทมเพลตยังใช้ถ้อยคำใกล้เอกสาร
  (คำในคำถาม 91% พบในข้อความต้นฉบับ เทียบกับ 62% ของชุดเขียนเอง) คะแนน single-hop จึงสูงเกินจริง ใช้โหมด LLM เพื่อเกลาภาษาให้ใกล้ผู้ใช้จริงก่อนสรุป
- ที่ 60 ข้อเท่ากัน ถ้าให้ระบบเลือกเองครอบคลุม 98.6% แต่ถ้าสุ่ม 60 ข้อจากชุด 300 ข้อได้เพียง 62.8% (ใกล้ชุดเขียนเอง 55.6%)
  ความได้เปรียบหลักจึงมาจากการเลือกคำถามที่เน้นหัวข้อที่ยังไม่ถูกถาม ไม่ใช่จากคำถามแต่ละข้อหรือจำนวนข้อ
- ตัวเลขเวลาเป็นสมมติฐานใน `config.toml` (`manual_effort_hours`, `review_minutes_per_question`) ควรจับเวลาจริงของทีม
  (เวลาตรวจจะถูกแทนด้วยค่าจริงเมื่อผู้เชี่ยวชาญกรอกในชีต “ผู้ประเมิน”)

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
  evaluate.py   coverage, coverage@N, accuracy ตามระดับ/ชนิด, retrieval recall, ความใกล้ถ้อยคำเอกสาร
  annotate.py   สุ่มแบบแบ่งชั้น, ชีต Excel, Cohen's kappa + 95% CI, PABAK, Gwet's AC1, เวลาตรวจจริง
  audit.py      audit log แบบ append-only
  report.py     รายงาน HTML
  llm.py        backend: offline / claude_code / anthropic / openai_compat / ollama + provider สำเร็จรูป + cache + เรียกพร้อมกัน
  envfile.py    อ่าน/เขียน API key ในไฟล์ .env (ไม่พิมพ์ค่า key)
  pipeline.py   ขั้นตอนทั้งหมดพร้อมจับเวลา
  cli.py        คำสั่ง command line
  thaidate.py   อ่าน/เขียนวันที่ภาษาไทย ("4–8 ธ.ค.", "วันจันทร์หน้า")
  persona.py    คำถามรายบุคคล + เฉลยที่คำนวณจาก KG และข้อมูลพนักงาน, จับคู่คำถามที่พิมพ์เอง
  target.py     เรียกแชทบอทภายนอกผ่าน HTTP (dry_run)
  service.py    บริการ GraphEval-TH สำหรับโหมดเชื่อมต่อ (/api/check, /api/run, /report/)
hrbot/          แชทบอท HR ของบริษัทจำลอง
  workcal.py    ปฏิทินทำงานรายคน (วันหยุดประจำสัปดาห์ วันหยุดตามประเพณี วันหยุดชดเชย) + บั๊กปฏิทินจำลอง
  rules.py      สิทธิ์ลาแต่ละประเภท วันลาสะสม ผู้อนุมัติ + บั๊กอายุงานจำลอง
  nlu.py        แยกเจตนาคำถามภาษาไทยแบบกฎ
  bot.py        ตอบคำถาม (รายบุคคล + RAG พร้อมคำพ้อง) และอ้างอิงข้อระเบียบ
  store.py      ข้อมูลพนักงาน/ใบลา + ใบลาที่ยื่นระหว่างสาธิต
  server.py     HTTP API + หน้าเว็บ (static/)
  settings.py   อ่าน/เขียน hrbot.toml
  llm_writer.py โหมด LLM: เรียบเรียงคำตอบจากผลของระบบกฎ + guard ตัวเลข
  setup_wizard.py  python -m hrbot setup / check-llm / models
data/company/   องค์กรจำลอง: ระเบียบ 17 ฉบับ, พนักงาน 26 คน, ใบลา 56 ใบ, ชุดเขียนเอง 42 ข้อ
hrbot.toml      ค่าตั้งโหมด LLM ของแชทบอท (ไม่มี key)
.env.example    ตัวอย่างไฟล์ .env สำหรับใส่ API key
CLAUDE.md       คู่มือโปรเจกต์สำหรับ Claude Code
.claude/        settings, skills (/run-pipeline ฯลฯ) และ subagent question-reviewer
```

## ข้อจำกัด

- เอกสารทั้งหมดเป็นของบริษัทสมมติ ไม่มีข้อมูลพนักงานจริง (ตามขอบเขต out of scope)
- ชุดเขียนเอง 60 ข้อเป็นชุดจำลองแบบที่ทีม HR มักเขียนจาก FAQ ควรแทนด้วยชุดจริงก่อนสรุปผล
- โหมด offline ตัดสินคำตอบด้วย key facts ซึ่งเข้มงวดกับรูปแบบตัวเลข/ชื่อ อาจนับคำตอบที่ถูกแต่ใช้คำต่างเป็นผิด
- คำถาม multi-hop ในโหมด offline เป็นแบบประกอบสองส่วน (“…และ…”) โหมด LLM จะหลอมเป็นคำถามเดียว
- คลังจำลองมี 15 เอกสาร 87 หัวข้อ เล็กกว่าเอกสารจริง (~200 หน้า)
- แชทบอทสาธิตใช้กฎ + BM25 เป็นค่าเริ่มต้นเพื่อให้ผลคงที่ระหว่างนำเสนอ โหมด LLM เปิดได้เมื่อมี key (คำตอบเปลี่ยนตามรุ่นของโมเดล) ตัวแยกวันที่ภาษาไทย (`grapheval/thaidate.py`) ใช้ร่วมกันระหว่างบอทกับ GraphEval
  ส่วนการคำนวณสิทธิ์และปฏิทินแยกกันคนละโค้ด
- เฉลยรายบุคคลขึ้นกับกฎที่เขียนไว้ใน `persona.py` (เช่นการนับ 119 วัน, 90 วัน) ถ้าระเบียบตีความได้หลายแบบควรให้ฝ่าย HR ยืนยัน
