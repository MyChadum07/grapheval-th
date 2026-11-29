# สไลด์นำเสนอผลโครงงาน GraphEval-TH (สำเนาในเครื่อง)

ตัวจริงคือสไลด์บน claude.ai: https://claude.ai/artifact/5BHwCAvJGMrBo9k9nnVo53
สำเนานี้ตรงกับเวอร์ชัน `1795894957-b4b0` (Version 22, 29 พ.ย. 2569: วัตถุประสงค์ 2 ข้อ หน้า 8 เป็นภาพรวม Knowledge Graph ทั้งระบบ และบันทึกผู้บรรยายเป็นบทพูดเต็ม): 23 หน้า เรียงตาม 10 องค์ประกอบของข้อเสนอ
แทรกผลจริงตามตัวชี้วัด และช่วงสาธิตแชทบอท บันทึกผู้บรรยายอยู่ใน `<aside>` ของแต่ละหน้า (ใช้แทนรายงานฉบับเขียน)
บทพูดมีที่เดียวคือ `make_presenter_sheet.py`: สร้างชีต `presenter_script.xlsx` และเขียนลง `<aside>` ทุกหน้าเมื่อใส่ `--sync-notes` ถ้าจะแก้บทพูด แก้ในสคริปต์ ไม่ต้องแก้ `<aside>` ตรง ๆ

**แก้ไฟล์ในโฟลเดอร์นี้ สไลด์บน claude.ai ไม่เปลี่ยนตาม** ดูหัวข้อ "ส่งการแก้ไขกลับ" ด้านล่าง

## ไฟล์

| ไฟล์ | คืออะไร |
|---|---|
| `deck/deck.json` | ลำดับหน้า (`order`), ส่วน (`sections`), ฟอนต์ Kanit/Sarabun |
| `deck/deck.css` | สไตล์กลางทุกหน้า (สี ขนาดตัวอักษร แผง ตาราง แท่งกราฟ แผนภาพ) |
| `deck/slides/<id>.html` | หน้าละ 1 ไฟล์ |
| `assets/` | ภาพหน้าจอแชทบอท 3 ภาพ; `blob_map.json` จับคู่ `/_blob/<id>` ในสไลด์กับไฟล์ |
| `preview.html` | ดูทุกหน้าในเบราว์เซอร์ พร้อมบันทึกผู้บรรยาย และรายงานจุดเสี่ยงด้านบน |
| `speaker_notes.md` | บันทึกผู้บรรยายทุกหน้าในไฟล์เดียว |
| `preview.py` | สร้าง `preview.html` + `speaker_notes.md` ใหม่จาก `deck/`; `--check` เรนเดอร์ทุกหน้าด้วย Playwright |
| `make_presenter_sheet.py` | บทพูดเต็มรายหน้า เดโม ถาม-ตอบ ตัวเลขต้องจำ และคำถามยิงบอท (single/multi-hop 20 ข้อ จาก `outputs/company/testset/`) → `presenter_script.xlsx`; `--sync-notes` เขียนบทพูดลง `<aside>` |
| `presenter_script.xlsx` | ชีตสำหรับผู้นำเสนอ (สร้างจากสคริปต์ด้านบน ไม่ต้องแก้มือ) |

## ดูและตรวจหน้าตา

```bash
python presentation/preview.py            # สร้าง preview.html และ speaker_notes.md ใหม่
python presentation/preview.py --check    # + presentation/_check/NN-<id>.png และ _check/report.json
python presentation/make_presenter_sheet.py presentation/presenter_script.xlsx               # สร้างชีตใหม่
python presentation/make_presenter_sheet.py presentation/presenter_script.xlsx --sync-notes  # + เขียนบทพูดลง deck/slides
```

- ต้องต่อเน็ต: ฟอนต์ Kanit/Sarabun โหลดจาก Google Fonts ถ้าไม่โหลด รายงานจะเตือน และความกว้างข้อความจะไม่ตรง
- `--check` ต้องมี Playwright (`pip install playwright` แล้ว `python -m playwright install chromium`) ไม่อยู่ใน requirements.txt
- รายงานจับ: ข้อความล้นขอบ (เนื้อหาต้องอยู่ใน x 128–1792 และ y 128–920 เมื่อมีแถบท้าย), ข้อความล้นกล่องในแผนภาพ
  และ "วลีไม่มีช่องว่างยาวกว่ากล่อง" (Slides ตัดบรรทัดเฉพาะที่ช่องว่าง วลีไทยยาว ๆ อาจถูกตัดกลางคำ)
- preview เป็นเบราว์เซอร์ธรรมดาที่เลียนแบบตัวแสดงผลของ Slides: ระยะห่าง การตัดบรรทัด และคอลัมน์ตารางอาจต่างเล็กน้อย
- `_check/` เป็นไฟล์ชั่วคราว ไม่ต้อง commit (มี `.gitignore` ในโฟลเดอร์นี้แล้ว)

## สิ่งที่ให้ Claude Code ตรวจ (T19 ใน CLAUDE.md)

1. ตัวเลขทุกตัวบนสไลด์และในบันทึกผู้บรรยาย ตรงกับไฟล์ในตารางด้านล่าง ห้ามแต่งตัวเลข
2. รัน `--check` แล้วเปิดดูภาพทุกหน้า: ข้อความล้น ทับแถบท้าย ตัดบรรทัดภาษาไทยแปลก ลูกศรในหน้า `architecture` และ `kg`
   ต้องชนขอบกล่องพอดี ภาพหน้าจอใน `modes` `botrun` `bugs` อ่านออก
3. วลีที่รายงานว่ายาวกว่ากล่อง: เสนอจุดเว้นวรรคตามจังหวะอ่าน (ไม่ลดขนาดตัวอักษร)
4. อ้างอิง Yu, D. et al. (2022) "KG-based Multi-hop QA Generation" ยกมาจากข้อเสนอ แต่ยังหาเปเปอร์ชื่อนี้ไม่เจอ
   หาชื่อเต็ม ผู้แต่ง และปีที่ถูกต้อง (อยู่ในหน้า `related` และ `plan`)
5. ถ้ามีผลใหม่ (เลือกชุดที่ LLM เกลา, ผลรัน T11) จดว่าหน้าไหนต้องอัปเดต

## ที่มาของตัวเลข

`metrics` = `outputs/eval/metrics.json` เว้นแต่ระบุไฟล์อื่น

| หน้า | id | ตัวเลข | ตรวจกับ |
|---|---|---|---|
| 2 | topic | 300 ข้อ ไม่ถึง 1 วินาที, พนักงาน 26 คน ระเบียบ 17 ฉบับ | `metrics` `time`, README (data/company) |
| 3 | problem | 55.6% (40/72), 25.9% (53/205), multi-hop 3 จาก 60 | `metrics` `coverage.manual`, `manual.composition` |
| 4 | objectives | 98.6% (71/72) เทียบ 55.6%, ลด > 99% (0.78 วินาที เทียบ 32 ชม.), multi-hop 54.3% เทียบ single 95.9% | `metrics` `coverage`, `time`, `synthetic.by_hop` |
| 5 | scope | 15 ฉบับ 3 หมวด, single 9 ชนิด, multi 4 ชนิด | `metrics` `corpus`, `synthetic.composition` |
| 7 | architecture | PDPA ระดับต่ำ 2, 604 โหนด 1,348 เส้นเชื่อม 22 ชนิด, 375 → 300 ข้อ, seed 42 | `metrics` `pdpa` `kg` `candidates`, `config.toml` |
| 8 | kg | 604 โหนด 1,348 เส้น, จำนวนโหนด 11 ชนิด (ระเบียบ 15 หัวข้อ 87 ข้อย่อย 220 สิทธิ์ 62 กลุ่มพนักงาน 16 เงื่อนไข 31 ค่าตัวเลข 144 เอกสารแนบ 13 ผู้อนุมัติ 9 ช่องทาง 2 ฐานคำนวณ 5), กล่าวถึง 614, 47 เอนทิตีข้ามเอกสาร (พนักงานประจำ 9 ฉบับ); บทพูด: GE-0083 และกราฟบริษัทจำลอง 17 ฉบับ | `outputs/kg/kg_stats.json` (`node_types` `edge_types` `cross_document_entities`), `outputs/kg/graph.json` (`n_docs`), `outputs/company/kg/kg_stats.json` |
| 9 | data | 15 / 87 / 220, 375 → 300, ชุดเขียนเอง 60 ข้อ, PDPA 0/0/2, บริษัทจำลอง 17 ฉบับ 26 คน 6 แผนก ใบลา 56 ใบ ชุดเขียนเอง 42 ข้อ | `metrics` `corpus` `candidates` `pdpa`, README |
| 10 | coverage | 55.6, สุ่ม 60 ข้อ 62.8 (30 ครั้ง ช่วง 52.8–72.2), ระบบเลือก 60 ข้อ 98.6, 300 ข้อ 98.6 (71/72), ข้อย่อย 86.8 เทียบ 25.9 | `metrics` `coverage` (`synthetic_at_manual_size`, `synthetic_selected_at_manual_size`, `draws`) |
| 11 | weakspots | single 95.9 (171), multi 54.3 (129), เปรียบเทียบ 41.7 (48), รวบรวม 41.7 (12), ข้ามเอกสาร 62.1 (58), ขั้นตอน 81.8 (11), ชุดเขียนเอง 46.7 และ multi 0/3, คำซ้ำ 85.6 เทียบ 61.8 | `metrics` `synthetic.by_hop` `synthetic.by_qtype` `manual` `lexical_overlap` |
| 12 | rephrase | คำซ้ำ 61.5, ตอบถูก 60.0 / 81.3 / 31.8, ครอบคลุม 98.6, 300 ข้อราว 5 นาที, ตัวอย่าง GE-0028 และ GE-0017 | `outputs_ollama/eval/metrics.json`, `outputs_ollama/testset/synthetic_testset.jsonl` (`template_question` เทียบ `question`) |
| 13 | obj23 | 32 ชม. (ค่าประมาณจากข้อเสนอ), 0.78 วินาที, LLM เกลา ~5 นาที, ลด > 99% | `time` ในไฟล์ metrics ทั้งสอง, `config.toml` |
| 15–17 | modes, botrun, bugs | 102 ข้อ 100%, 99 ข้อ 72.7%, 329 ข้อ 85.7%, 42 ข้อ 95.2%, 530 ข้อราว 1.1 วินาที, ครอบคลุม 38.6 เทียบ 98.6, OPD 0/22 PVD 0/14 เบี้ยขยัน 0/11, บั๊ก 81.2% (ผิด 7 คน) และ 77.8% | `outputs/company/eval/metrics.json` (`synthetic` `manual` `persona.by_template` `coverage`), README ตารางผลบอท, ภาพใน `assets/` |
| 18 | localllm | ขนาดไฟล์/VRAM, เวลา, token/s, 11,231 จาก 16,303 MiB | `reports/local_llm.md` |
| 19 | finetune | held-out 271: 76.8 / 77.5 / 79.7 / 86.0 / 86.3%, วินาทีต่อคำตอบ 5.9 / 12.8 / 9.8 / 5.4, 260 ตัวอย่าง, ตัด 60, 29/4 p < 0.001 | `reports/finetune.md`, `reports/finetune_heldout.md` |
| 20 | responsible | PDPA 0/0/2, โควตา 105/97/98, ครอบคลุมรายหมวด 100/96.2/100, ชุดเขียนเองหมวดเงินเดือน 41.7 | `metrics` `pdpa` `synthetic.composition` `coverage.by_category_*` |
| 22 | next | เฉลยผิด 3 จาก 300 ข้อ (GE-0073/74/75), LLM ตรวจเบื้องต้น 17/20 | `outputs/review/llm_review.jsonl` |

## ส่งการแก้ไขกลับ

- จดสิ่งที่พบใน `presentation/REVIEW.md`: หน้า (id), ข้อความเดิม → ที่ควรเป็น, เหตุผลหรือไฟล์ที่ใช้ยืนยัน
- หรือแก้ไฟล์ใน `deck/` ตรง ๆ ตามกฎด้านล่าง แล้วรัน `--check` ให้ผ่าน จากนั้นผู้ใช้บอก Claude ในแชทว่า
  "อัปโหลดสไลด์จาก presentation/deck" Claude ในแชทอ่านไฟล์จากโฟลเดอร์นี้ได้ และจะอัปเดตสไลด์ออนไลน์ให้
- ถ้าผู้ใช้แก้ในสไลด์ออนไลน์เองด้วย สำเนานี้จะเก่า ให้ Claude ในแชทดึงสำเนาใหม่มาไว้ที่นี่ก่อน

## กฎถ้าจะแก้ไฟล์สไลด์

- 1 ไฟล์ = `<section id="<id>">` เดียว ไม่มี `<style>` `<script>` `<html>` `<head>`; `<aside>` ต้องอยู่ท้ายสุด (ไม่เกิน 4,000 ตัวอักษร)
- ตัวอักษรทุกที่ไม่ต่ำกว่า 24px; ใช้ class ที่มีใน `deck.css` ก่อนเพิ่มสไตล์ใหม่ ถ้าแก้ `deck.css` ต้องอัปโหลดคู่กับสไลด์
- เนื้อหาอยู่ใน x 128–1792, y 128–920 (หน้าที่มีแถบท้าย); ไม่เกิน 200 element ต่อหน้า; div หนึ่งมีลูก
  `position:absolute` ได้ไม่เกิน 24 (นับ `<x-connector>` ด้วย); กล่องที่ตั้ง width เองต้องคิดรวม padding และขอบ
- รูปใช้ `src="/_blob/<id>"` ตาม `assets/blob_map.json` เท่านั้น
- ตาราง: แถวหัวแถวเดียว เซลล์ตั้งได้แค่ `text-align` `width` `color` `padding`
- ห้ามเปลี่ยน id ของหน้า ถ้าเพิ่มหรือลบหน้า ต้องแก้ `order` ใน `deck.json` ด้วย
