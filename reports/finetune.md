# เทรน (fine-tune) โมเดลเขียนคำตอบของ hrbot และลองโมเดลที่ใหญ่กว่า (2026-11-28)

เครื่อง: RTX 5070 Ti 16 GB, RAM 32 GB, Ryzen 5 7500F, Ollama 0.40.18 ทุกตัวเลขมาจาก `outputs/company/eval/live_runs/`
(ยิงชุดทดสอบบริษัทจำลองครบ 530 ข้อผ่าน `POST /api/run`) และ `reports/finetune_heldout.md`

## 1. ลองโมเดลใหญ่กว่า: Typhoon 2.5 30B-A3B (MoE, Q4_K_M 19 GB)

- รันได้บนเครื่องนี้ แต่ไม่พอดีการ์ดจอ: `ollama ps` = 26%/74% CPU/GPU, VRAM ใช้ 15.7 GB, RAM เหลือราว 13 GB
- ความเร็ว 76 token/วินาที (`grapheval check-llm`), เฉลี่ย 12.8 วินาทีต่อคำตอบ (12B 9.8 วินาที)
- **ตอบถูก 77.5% (411/530) ต่ำกว่า 12B (80.9%)** แย่ลงชัดที่ `annual_entitlement` 61.5%, `holiday_named` 61.5%,
  `carry_status` 28.6% — โมเดลใหญ่ขึ้นไม่ได้แปลว่าทำงานนี้ (เรียบเรียงตัวเลขที่ระบบคำนวณให้ โดยไม่เพิ่มเรื่องเอง) ได้ดีขึ้น
- สรุป: 12B ยังเป็นตัวเลือกที่ดีที่สุดในกลุ่มที่รันบนเครื่องนี้ได้ จึงไม่เปลี่ยน `hrbot.toml` (ยังเป็น 12B)

## 2. Fine-tune Typhoon 2.5 4B ด้วย LoRA (rejection-sampling distillation)

วิธี (`scripts/finetune/`):
1. `make_sft_data.py prompts` ดึง prompt ที่บอทส่งให้ LLM จริงทุกข้อ แบ่งชุดแบบไม่รั่ว:
   - **held-out 271 ข้อ** (ไม่เคยใช้เทรน): คำถามรายบุคคลของพนักงานเลขคู่ E02, E04, …, E26 ทั้งหมด
     + คำถามระเบียบที่สุ่มแยกด้วย hash ของรหัสข้อ (ราวครึ่งหนึ่ง)
   - ชุดเทรน: ที่เหลือ + คำถามภาษาพูด 42 ข้อที่เขียนมือ (`manual_testset.jsonl`, ไม่อยู่ใน 530 ข้อ)
2. `make_sft_data.py sample` ให้ 12B (ครู) เขียนคำตอบข้อละ 3 แบบ (temperature 0.7, 897 ครั้ง, 16 นาที)
   GraphEval-TH ตัดสิน เก็บเฉพาะคำตอบที่ถูกและผ่าน guard ตัวเลข: ผ่าน 606/897
3. `make_sft_data.py export` → 260 ตัวอย่าง (ครู 251, คำตอบระบบกฎแทนเมื่อครูผิดทั้ง 3 แบบ 9, ข้ามเพราะไม่มีคำตอบถูก 39)
4. `train_lora.py` LoRA r=16 ทุก linear layer, 3 epoch, 99 step, lr 2e-4, seed 42 — **24 นาทีบน 5070 Ti** (bf16)
5. `to_gguf.py` แปลงเป็น GGUF (เขียนเองด้วยแพ็กเกจ `gguf` เพราะ Ollama บน Windows นำเข้า safetensors ไม่ได้)
   แล้ว `make_ollama_model.py` → โมเดล `typhoon4b-hr` ใน Ollama
6. คุมตัวแปร: นำเข้า 4B ตัวเดิม (ยังไม่เทรน) ด้วยวิธีเดียวกันเป็น `typhoon4b-base` (bf16, template เดียวกัน)
   ความต่างระหว่างสองตัวนี้จึงมาจากการเทรนอย่างเดียว

### ผลบน held-out 271 ข้อ (ข้อที่โมเดลไม่เคยเห็นตอนเทรน)

| | ระบบกฎ | 4B เดิม (Q4) | 4B เดิม (bf16, ตัวคุม) | **4B เทรนแล้ว** | 12B | 30B-A3B |
|---|---:|---:|---:|---:|---:|---:|
| ทั้งชุด | 86.3% | 75.6% | 76.0% | **80.4%** | 79.7% | 77.5% |
| รายบุคคล | 85.8% | 70.4% | 70.4% | **77.5%** | 75.1% | 71.6% |
| multi-hop | 74.5% | 68.6% | 70.6% | 70.6% | 74.5% | 74.5% |
| วินาทีต่อคำตอบ | – | 5.0 | 12.8 | 11.8 | 9.8 | 12.8 |

- เทรนแล้วดีขึ้น **+4.4 จุด** เทียบตัวคุม (ถูกเพิ่ม 22 ข้อ ผิดเพิ่ม 10 ข้อ, exact McNemar p = 0.05 — ก้ำกึ่ง
  ชุดเล็ก ควรพูดว่า "มีแนวโน้มดีขึ้น" ไม่ใช่ "ดีขึ้นอย่างมีนัยสำคัญแน่นอน")
- 4B ที่เทรนแล้วแม่นพอ ๆ กับ 12B ทั้งที่ขนาดเล็กกว่า 3 เท่า; ใช้คำตอบระบบกฎแทนเพราะ guard น้อยลง 29 → 17 ครั้ง (ทั้งรอบ)
- ดีขึ้นมาก: `workdays_range` 23% → 100%, `carry_status` 20% → 80%, `holiday_named`, `next_holiday` → 100%
- **แย่ลง**: `annual_entitlement` 100% → 54% (ตอบ "คุณเหลือ … วัน" แทน "สิทธิ์ … วัน" ซึ่งเป็นนิสัยของครู 12B) และ
  `approver` 62% → 38% — นักเรียนได้จุดอ่อนของครูมาด้วย รอบถัดไปควรเพิ่มตัวอย่างสองแบบนี้ (ใช้คำตอบระบบกฎเป็นเฉลย)
- ไม่เร็วขึ้น: โมเดลที่นำเข้าเป็น bf16 (8 GB) เพราะ Ollama 0.40 บน Windows quantize ตอนนำเข้าไม่ได้ ถ้าจะให้เร็วเท่า
  4B เดิม (Q4, 5 วินาที) ต้อง quantize GGUF ด้วย `llama-quantize` ของ llama.cpp ก่อน (ยังไม่ได้ทำ)

ทั้งรอบ 530 ข้อ (มีข้อที่ใช้เทรนปนอยู่ จึงใช้อ้างประสิทธิภาพไม่ได้ ดูเพื่อเทียบเท่านั้น): 4B เทรนแล้ว 80.4%, ตัวคุม 77.4%

## 3. ข้อจำกัด

- ข้อมูลเทรนเล็ก (260 ตัวอย่าง) และมาจากบริษัทสมมติบริษัทเดียว: โมเดลเรียนรูปแบบของคำถาม/ข้อมูลชุดนี้ ไม่ได้ฉลาดขึ้นทั่วไป
- คำถามระเบียบใน held-out กับชุดเทรนอาจอ้างข้อระเบียบเดียวกัน (แยกที่ระดับคำถาม ไม่ใช่ระดับข้อระเบียบ)
- GraphEval ใช้เฉลยเพื่อคัดคำตอบของครู (ไม่ได้ให้ครูเห็นเฉลย) ผล held-out จึงยังวัดได้ตรง แต่ตัวตัดสินชุดเดียวกัน
  ทั้งคัดข้อมูลและวัดผล — โมเดลอาจเรียนเอาใจตัวตัดสิน (เช่น คำที่ key facts ต้องการ)
- ระบบกฎยังแม่นที่สุด (86%) — LLM มีไว้ทำให้คำตอบอ่านเป็นธรรมชาติ ตัวเลขยังมาจากระบบกฎ + guard

## ทำซ้ำ

```bash
python scripts/finetune/make_sft_data.py prompts
python scripts/finetune/make_sft_data.py sample --teacher scb10x/typhoon2.1-gemma3-12b --k 3     # ~16 นาที
python scripts/finetune/make_sft_data.py export
py -3.10 -m venv .venv && .venv/Scripts/pip install torch --index-url https://download.pytorch.org/whl/cu128
.venv/Scripts/pip install transformers peft accelerate gguf safetensors
.venv/Scripts/python scripts/finetune/train_lora.py                                              # ~24 นาที
.venv/Scripts/python scripts/finetune/to_gguf.py outputs/company/sft/typhoon4b-hr/merged outputs/company/sft/typhoon4b-hr.gguf
python scripts/finetune/make_ollama_model.py outputs/company/sft/typhoon4b-hr.gguf typhoon4b-hr
# ใช้กับบอท: model = "typhoon4b-hr" ใน hrbot.toml แล้วยิง POST /api/run {"sample": 0}
python scripts/finetune/heldout_report.py <run ids>                                              # -> reports/finetune_heldout.md
```
