/* ผู้ช่วย HR · บริษัท ครัวตัวอย่าง — หน้าแชท + โหมดเชื่อม GraphEval-TH (ไม่ใช้ไลบรารีภายนอก) */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const S = { cfg: null, emp: "E09", mode: "normal", geOnline: false, run: null, prev: null, lastSummary: null, filter: "all",
            busy: false, answerMode: "rules", llm: null, testsetSize: 0, llmSec: [0, 0] };
const SKIP_CHECK = new Set(["greeting", "help"]);
const GROUP_TH = { single: "single-hop", multi: "multi-hop", persona: "รายบุคคล" };
const TPL_TH = {
  annual_remaining: "พักร้อนคงเหลือ", annual_entitlement: "สิทธิ์พักร้อน", annual_used: "พักร้อนที่ใช้ไป",
  carry_status: "วันลาสะสมปีก่อน", sick_used: "ลาป่วยที่ใช้ไป", business_remaining: "ลากิจคงเหลือ",
  weekly_off: "วันหยุดประจำสัปดาห์", approver: "ผู้อนุมัติ", workdays_range: "นับวันลาตามช่วงวันที่",
  next_holiday: "วันหยุดถัดไป", opd_remaining: "วงเงิน OPD คงเหลือ", pvd_rate: "อัตราเงินสมทบ PVD",
  attendance_bonus: "เบี้ยขยันเดือนนี้", probation: "วันผ่านทดลองงาน", birthday: "ลาวันเกิด",
  maternity_end: "วันสิ้นสุดลาคลอด", maternity_paid: "ค่าจ้างช่วงลาคลอด", spouse: "ลาช่วยภรรยาคลอด",
  religious: "ลาบวชซ้ำ", privacy: "ความเป็นส่วนตัว", holiday_named: "วันหยุดตามชื่อเทศกาล", leave_request: "ร่างใบลา",
};
const SUGGEST = {
  _: ["ฉันเหลือวันลาพักร้อนกี่วัน", "วันหยุดถัดไปของฉันคือวันไหน", "ถ้าลา 4–8 ธ.ค. ใช้วันลากี่วัน", "ขอลาพักร้อน 21–22 ธ.ค.",
      "ใบลาของฉันอนุมัติหรือยัง", "ลาป่วยกี่วันต้องมีใบรับรองแพทย์"],
  E06: ["ลาคลอดของฉันสิ้นสุดวันไหน", "บริษัทจ่ายค่าจ้างช่วงลาคลอดให้ฉันถึงวันไหน"],
  E10: ["ปีนี้ฉันมีสิทธิ์ลาพักร้อนทั้งหมดกี่วัน", "ฉันลาวันเกิดได้เดือนไหน"],
  E11: ["ผมจะผ่านทดลองงานวันไหน", "ผมเหลือวันลาพักร้อนกี่วัน"],
  E13: ["ใบลาที่รออนุมัติ", "ทีมฉันใครลาบ้างสัปดาห์นี้"],
  E16: ["ผมยังลาช่วยภรรยาคลอดได้อีกไหม", "ผมหยุดประจำสัปดาห์วันไหน"],
  E18: ["ผมขอลาบวชได้อีกไหม"],
  E19: ["ถ้าลา 4–8 ธ.ค. ใช้วันลากี่วัน", "วันหยุดถัดไปของฉันคือวันไหน"],
  E25: ["เดือนนี้ผมจะได้เบี้ยขยันไหม"],
  E26: ["ปีนี้ฉันลาพักร้อนไปแล้วกี่วัน"],
};

// ------------------------------------------------------------------ http
async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) throw new Error(`${path}: ${r.status}`);
  return r.json();
}
async function ge(path, body, ms = 8000) {
  const ctl = new AbortController();
  const t = setTimeout(() => ctl.abort(), ms);
  try {
    const r = await fetch(S.cfg.grapheval_url + path, { signal: ctl.signal, ...(body === undefined ? {} :
      { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }) });
    if (!r.ok) throw new Error(`GraphEval ${path}: ${r.status}`);
    return await r.json();
  } finally { clearTimeout(t); }
}
const store = {
  get(k, d) { try { return localStorage.getItem(k) ?? d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch { /* storage may be unavailable */ } },
};

function toast(msg, err = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast" + (err ? " err" : "");
  t.hidden = false;
  clearTimeout(toast.t);
  toast.t = setTimeout(() => { t.hidden = true; }, 3800);
}
const emp = id => S.cfg.employees.find(e => e.emp_id === id);
const nameOf = id => { const e = emp(id); return e ? `คุณ${e.name.split(" ")[0]}` : id; };

// ------------------------------------------------------------------ answer rendering
function refsToChips(html, sources) {
  // "(HR-LV-03 ข้อ 3.3)" or "(HR-LV-05 ข้อ 3.1, 3.2)" or "(HR-LV-03 ข้อ 4.2, HR-LV-08 ข้อ 2.4)"
  return html.replace(/\(((?:HR-[A-Z]{2}-\d{2} ข้อ [\d.]+(?:, [\d.]+)*(?:, )?)+)\)/g, (m, inner) => {
    const ids = [];
    let doc = "";
    for (const part of inner.split(/,\s*/)) {
      const mm = part.match(/(HR-[A-Z]{2}-\d{2}) ข้อ ([\d.]+)/);
      if (mm) { doc = mm[1]; ids.push(`${mm[1]}#${mm[2]}`); } else if (doc && /^[\d.]+$/.test(part)) ids.push(`${doc}#${part}`);
    }
    return ids.map(id => `<button type="button" class="ref" data-ref="${esc(id)}" aria-expanded="false" title="ดูข้อความระเบียบ">${esc(id.replace("#", " ข้อ "))}</button>`).join("");
  });
}

function renderAnswer(out) {
  const lines = String(out.answer || "").split("\n").filter(Boolean);
  const [lead, ...rest] = lines;
  const bullets = rest.filter(l => /^\s*[•⚠]/.test(l) || /^\s{2,}/.test(l));
  const notes = rest.filter(l => !bullets.includes(l));
  const fmt = l => refsToChips(esc(l.replace(/^\s*•\s*/, "")), out.sources);
  let h = `<div class="body"><p class="lead">${fmt(lead || "")}</p>`;
  if (bullets.length) h += `<ul>${bullets.map(l => `<li>${fmt(l)}</li>`).join("")}</ul>`;
  for (const n of notes) h += `<p class="note">${fmt(n)}</p>`;
  h += `<div class="clauses"></div></div>`;
  return h;
}

function wireRefs(el, sources) {
  const byId = Object.fromEntries((sources || []).map(s => [s.id, s]));
  el.querySelectorAll(".ref").forEach(b => b.addEventListener("click", () => {
    const box = $(".clauses", el);
    const id = b.dataset.ref;
    const open = b.getAttribute("aria-expanded") === "true";
    el.querySelectorAll(".ref").forEach(x => x.setAttribute("aria-expanded", "false"));
    box.innerHTML = "";
    if (open) return;
    b.setAttribute("aria-expanded", "true");
    const s = byId[id];
    box.innerHTML = s ? `<div class="clause"><b>${esc(s.doc_title)} · ข้อ ${esc(id.split("#")[1])}</b>${esc(s.text)}</div>`
                      : `<div class="clause">ไม่พบข้อความของ ${esc(id)}</div>`;
  }));
}

function addUser(text) {
  const d = document.createElement("div");
  d.className = "msg user";
  d.textContent = text;
  $("#log").append(d);
  scrollLog();
}

function addBot(out, question) {
  const d = document.createElement("article");
  d.className = "msg bot";
  d.innerHTML = renderAnswer(out);
  wireRefs(d, out.sources);
  const acts = (out.actions || []).filter(a => a.type !== "suggest");
  if (acts.length) {
    const box = document.createElement("div");
    box.className = "actions";
    for (const a of acts) box.append(actionButton(a));
    d.append(box);
  }
  for (const a of (out.actions || []).filter(a => a.type === "suggest")) {
    const box = document.createElement("div");
    box.className = "suggest";
    for (const s of a.items) box.append(chip(s));
    d.append(box);
  }
  // footer: who wrote this answer (skipped = by design, e.g. filing leave; fallback = the LLM call or guard failed)
  if (out.llm && out.llm.used && out.llm.seconds != null) {   // running average, for the local-model time estimate
    S.llmSec[0] += out.llm.seconds; S.llmSec[1] += 1; renderRunNote();
  }
  if (out.llm && (out.llm.used || S.answerMode === "llm") && !(out.llm.skipped && !out.llm.reason)) {
    const by = document.createElement("div");
    by.className = "by" + (out.llm.used || out.llm.skipped ? "" : " fallback");
    by.textContent = out.llm.used
      ? `ตอบโดย LLM · ${out.llm.model}${out.llm.seconds != null ? ` · ${out.llm.seconds} วิ` : ""}`
      : out.llm.skipped ? `ตอบโดยระบบกฎ — ${out.llm.reason}`
      : `ใช้คำตอบจากระบบกฎ — ${out.llm.reason || "LLM ไม่ได้ใช้"}`;
    d.append(by);
  }
  $("#log").append(d);
  scrollLog();
  if (S.mode === "connected" && question && !SKIP_CHECK.has(out.intent)) checkAnswer(d, question, out);
  return d;
}

function actionButton(a) {
  const b = document.createElement("button");
  b.type = "button";
  if (a.type === "confirm_leave") {
    b.className = "btn";
    b.textContent = a.label || "ยืนยันส่งใบลา";
    b.onclick = async () => {
      b.disabled = true;
      const r = await api("/api/leave/confirm", { draft: a.draft });
      if (r.ok) { b.textContent = "ส่งใบลาแล้ว"; toast(r.message); refreshSide(); }
      else { b.disabled = false; toast(r.error || "ส่งใบลาไม่สำเร็จ", true); }
    };
  } else if (a.type === "cancel_leave") {
    b.className = "btn danger";
    b.textContent = a.label || "ยกเลิกใบลา";
    b.onclick = async () => {
      b.disabled = true;
      const r = await api("/api/leave/cancel", { id: a.id, emp_id: S.emp });
      if (r.ok) { b.textContent = "ยกเลิกแล้ว"; toast(r.message); refreshSide(); } else { b.disabled = false; toast(r.error, true); }
    };
  } else if (a.type === "decide_leave") {
    const wrap = document.createElement("span");
    wrap.style.display = "inline-flex";
    wrap.style.gap = "6px";
    const ok = document.createElement("button"), no = document.createElement("button");
    ok.type = no.type = "button";
    ok.className = "btn"; ok.textContent = `อนุมัติ ${a.label}`;
    no.className = "btn danger"; no.textContent = "ไม่อนุมัติ";
    const go = async decision => {
      ok.disabled = no.disabled = true;
      const r = await api("/api/leave/decide", { id: a.id, emp_id: S.emp, decision });
      toast(r.ok ? r.message : r.error, !r.ok);
      if (r.ok) refreshSide(); else ok.disabled = no.disabled = false;
    };
    ok.onclick = () => go("approve");
    no.onclick = () => go("reject");
    wrap.append(ok, no);
    return wrap;
  }
  return b;
}

function chip(text) {
  const c = document.createElement("button");
  c.type = "button";
  c.className = "chip";
  c.textContent = text;
  c.onclick = () => send(text);
  return c;
}
function scrollLog() { const l = $("#log"); l.scrollTop = l.scrollHeight; }

// ------------------------------------------------------------------ GraphEval verdicts
const STAMP = {
  pass: ["ผ่าน", "ถูกต้องตาม KG"], fail: ["ไม่ผ่าน", "คำตอบผิด"], grounded: ["อ้างอิงได้", "ตัวเลขตรงระเบียบ"],
  ungrounded: ["ตรวจสอบ", "ตัวเลขไม่ตรงระเบียบ"], unknown: ["ไม่มีข้อสอบ", "ตรวจอัตโนมัติไม่ได้"], pending: ["…", "กำลังตรวจ"],
  offline: ["ไม่ได้เชื่อม", "GraphEval-TH ปิดอยู่"],
};

function factText(f) {
  if (f.none) return `ต้องไม่มี “${f.none.join(" / ")}”`;
  if (f.near) return `“${(f.any || []).join(" / ")}” ใกล้คำว่า ${f.near.slice(0, 2).map(x => `“${x}”`).join(" หรือ ")}`;
  if (f.polarity) return `ตอบ${f.polarity === "neg" ? "ปฏิเสธ" : "ยืนยัน"}ตามข้อ ${f.clause || ""}`;
  return `“${(f.any || []).slice(0, 2).join(" / ")}”`;
}

function renderVerdict(v) {
  const kind = v.verdict || "unknown";
  const cls = kind === "pass" || kind === "grounded" ? (kind === "pass" ? "pass" : "") : kind === "fail" || kind === "ungrounded" ? "fail" : kind === "pending" || kind === "offline" || kind === "unknown" ? "pending" : "";
  const [word, sub] = STAMP[kind] || STAMP.unknown;
  let head = "", exp = "";
  if (kind === "pass") { head = v.mode === "persona" ? "GraphEval: ตรงกับค่าที่คำนวณจาก KG" : "GraphEval: ตรงกับคำตอบในชุดทดสอบ"; exp = v.expected ? `คำตอบที่ถูก: ${v.expected}` : ""; }
  else if (kind === "fail") { head = `GraphEval: ควรเป็น ${v.expected || "-"}`; exp = v.explain || ""; }
  else if (kind === "pending") { head = "GraphEval-TH กำลังตรวจคำตอบนี้"; }
  else if (kind === "offline") { head = "เชื่อม GraphEval-TH ไม่ได้"; exp = "เปิดบริการด้วย  python -m hrbot  หรือ  python -m grapheval serve --config config.company.toml"; }
  else { head = `GraphEval: ${v.explain || ""}`; }
  if (kind === "pass" && v.explain && v.explain !== v.expected) exp += (exp ? " — " : "") + v.explain;
  let det = "";
  const path = v.path || [], evs = v.evidence || [], facts = v.facts || [];
  if (path.length || evs.length || facts.length) {
    det = `<details><summary>ดูหลักฐาน${evs.length ? ` (${evs.length} ข้อระเบียบ)` : ""}</summary>`;
    if (v.matched_question) det += `<div class="ev"><p><b>ข้อสอบที่ตรงกัน</b>${esc(v.matched_question)} <span class="muted">(ความคล้าย ${Math.round((v.similarity || 0) * 100)}%)</span></p></div>`;
    if (path.length) det += `<ul class="path">${path.map(p => `<li>${esc(p)}</li>`).join("")}</ul>`;
    if (facts.length) det += `<ul class="facts">${facts.map(f => `<li class="${f.ok ? "" : "no"}">${esc(factText(f.fact))}</li>`).join("")}</ul>`;
    if (evs.length) det += `<div class="ev">${evs.map(e => `<p><b>${esc(e.id)}</b>${esc(e.text)}</p>`).join("")}</div>`;
    det += `</details>`;
  }
  return `<div class="verdict ${cls}"><div class="stamp${kind === "pending" ? "" : " land"}" role="img" aria-label="${esc(word)}">${esc(word)}<small>${esc(sub)}</small></div>` +
    `<div class="vtext"><div class="vhead">${esc(head)}</div>${exp ? `<div class="vexp">${esc(exp)}</div>` : ""}${det}</div></div>`;
}

async function checkAnswer(el, question, out) {
  el.insertAdjacentHTML("beforeend", renderVerdict({ verdict: "pending" }));
  const slot = el.lastElementChild;
  let v;
  try {
    v = await ge("/api/check", { question, answer: out.answer, emp_id: S.emp, selected_clauses: out.selected_clauses });
  } catch { v = { verdict: "offline" }; setGeStatus(false); }
  slot.outerHTML = renderVerdict(v);
  scrollLog();
}

// ------------------------------------------------------------------ chat flow
async function send(text) {
  const q = (text ?? $("#q").value).trim();
  if (!q || S.busy) return;
  $("#q").value = "";
  autoGrow();
  addUser(q);
  S.busy = true;
  const typing = document.createElement("div");
  typing.className = "typing";
  typing.innerHTML = S.answerMode === "llm" ? "<i></i><i></i><i></i> กำลังให้ LLM เรียบเรียงคำตอบ" : "<i></i><i></i><i></i> กำลังค้นข้อมูล";
  $("#log").append(typing);
  scrollLog();
  try {
    const out = await api("/api/chat", { question: q, emp_id: S.emp });
    typing.remove();
    addBot(out, q);
    if (/request_leave|approvals|leave_status|cancel_leave/.test(out.intent)) refreshSide();
  } catch (e) {
    typing.remove();
    toast("ติดต่อแชทบอทไม่ได้ ตรวจว่าเปิด python -m hrbot อยู่", true);
  } finally { S.busy = false; }
}

function greet() {
  const e = emp(S.emp);
  const first = e.name.split(" ")[0];
  addBot({ answer: `สวัสดีค่ะ คุณ${first} (${e.position}) ฉันคือผู้ช่วย HR ของบริษัท ครัวตัวอย่าง\n` +
    `ถามเรื่องวันลาคงเหลือ วันหยุดของคุณ การยื่นใบลา หรือระเบียบสวัสดิการได้เลยค่ะ`, intent: "greeting", sources: [], actions: [] });
}

function renderChips() {
  const list = [...(SUGGEST[S.emp] || []), ...SUGGEST._].filter((x, i, a) => a.indexOf(x) === i).slice(0, 7);
  const box = $("#chips");
  box.innerHTML = "";
  for (const s of list) box.append(chip(s));
}

// ------------------------------------------------------------------ side panel: me
function punchCard(a) {
  const ent = a.entitlement, usedEnt = Math.max(0, a.used - a.carry_used), pend = a.pending;
  const cells = [];
  const total = Math.max(ent, usedEnt);
  for (let i = 0; i < Math.ceil(total); i++) {
    const left = usedEnt - i;
    if (left >= 1) cells.push("used");
    else if (left > 0) cells.push("half");
    else cells.push("");
  }
  let p = pend;
  for (let i = 0; i < cells.length && p > 0; i++) if (cells[i] === "") { cells[i] = "pend"; p -= 1; }
  return `<div class="punch" role="img" aria-label="สิทธิ์ ${ent} วัน ใช้ไป ${usedEnt} วัน รออนุมัติ ${pend} วัน">${cells.map(c => `<i class="${c}"></i>`).join("")}</div>`;
}

async function refreshMe() {
  const m = await api(`/api/me?emp_id=${S.emp}`);
  const a = m.annual;
  const off = m.weekly_off.map(w => "วัน" + ["จันทร์", "อังคาร", "พุธ", "พฤหัสบดี", "ศุกร์", "เสาร์", "อาทิตย์"][w]).join("และ");
  const bdTxt = { used: "ใช้แล้ว", available_now: "ใช้ได้ภายในเดือนนี้", upcoming: "ใช้ได้ในเดือนเกิด", forfeited: "เดือนเกิดผ่านไปแล้ว",
                  probation: "ยังไม่มีสิทธิ์ (ทดลองงาน)", not_eligible: "ไม่มีสิทธิ์" }[m.birthday.status];
  let h = `<div class="person"><b>คุณ${esc(m.name)} (${esc(m.nickname)})</b><span>${esc(m.position)} · ${esc(m.department)}</span>` +
    `<span>${esc(m.schedule.name)} · หยุด${esc(off)}${m.shift_now ? ` · สัปดาห์นี้${esc(m.shift_now)}` : ""}</span>` +
    `${m.supervisor ? `<span>ผู้บังคับบัญชาชั้นต้น: ${esc(m.supervisor)}</span>` : ""}</div>`;
  h += `<h3>ลาพักผ่อนประจำปี 2569</h3><div class="card-row"><span class="big">${a.remaining}<small>วันคงเหลือ</small></span>` +
    `<span class="muted">สิทธิ์ ${a.entitlement} วัน</span></div>${punchCard(a)}` +
    `<div class="legend"><span><i class="used"></i>ใช้แล้ว ${Math.max(0, a.used - a.carry_used)}</span><span><i class="pend"></i>รออนุมัติ ${a.pending}</span><span><i></i>คงเหลือ</span></div>` +
    `<p class="basis">${esc(a.basis)}${a.carry_in ? ` · ยกมาจากปี 2568 ${a.carry_in} วัน (ใช้ ${a.carry_used}${a.carry_expired ? `, หมดอายุ ${a.carry_expired}` : ""})` : ""}</p>`;
  h += `<div class="minis"><div class="mini"><b>${m.sick.used}<small class="muted"> / ${m.sick.quota}</small></b><span>ลาป่วยที่ใช้ไป (วัน)</span></div>` +
    `<div class="mini"><b>${m.business.quota - m.business.used}<small class="muted"> / ${m.business.quota}</small></b><span>ลากิจคงเหลือ (วัน)</span></div>` +
    `<div class="mini"><b style="font-size:15px">${esc(bdTxt)}</b><span>ลาวันเกิด</span></div>` +
    `<div class="mini"><b style="font-size:15px">${m.requests.filter(r => r.status === "pending").length} ใบ</b><span>รออนุมัติ</span></div></div>`;
  h += `<h3>วันหยุดตามประเพณีที่จะถึง</h3><ul class="days">`;
  for (const d of m.holidays) {
    const dt = new Date(d.date + "T00:00:00");
    const mon = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."][dt.getMonth()];
    h += `<li><span class="cal"><small>${mon}</small><b>${dt.getDate()}</b></span><span>${esc(d.name)}<span class="sub">${esc(d.date_th)}` +
      `${d.substitute_th ? ` · คุณหยุดชดเชย${esc(d.substitute_th)}` : ""}</span></span></li>`;
  }
  h += `</ul><h3>ใบลาของฉัน</h3><ul class="reqs">`;
  for (const r of m.requests) {
    h += `<li><span>${esc(r.type)} ${esc(r.range)} <span class="muted">(${esc(r.days)} วัน)</span></span><span class="status ${r.status}">${esc(r.status_th)}</span></li>`;
  }
  if (!m.requests.length) h += `<li class="muted">ยังไม่มีใบลาในปีนี้</li>`;
  h += `</ul>`;
  $("#pane-me").innerHTML = h;
  $("#tab-team").hidden = !m.is_manager;
}

async function refreshTeam() {
  const e = emp(S.emp);
  if (!e.roles.includes("manager")) { $("#pane-team").innerHTML = ""; return; }
  const t = await api(`/api/team?emp_id=${S.emp}`);
  let h = `<h3>ใบลาที่รอคุณอนุมัติ (${t.approvals.length})</h3>`;
  if (!t.approvals.length) h += `<p class="muted">ไม่มีใบลาค้างอนุมัติ</p>`;
  for (const a of t.approvals) {
    h += `<div class="approval" data-id="${esc(a.id)}"><b>${esc(a.emp)}</b> <span class="muted">${esc(a.position)}</span>` +
      `<div>${esc(a.type)} ${esc(a.range)} (${esc(a.days)} วัน)</div>` +
      a.issues.map(x => `<p class="issue">ขัดระเบียบ: ${esc(x)}</p>`).join("") +
      a.warnings.map(x => `<p class="warn">ข้อควรระวัง: ${esc(x)}</p>`).join("") +
      `<div class="btns"><button type="button" class="btn" data-d="approve">อนุมัติ</button><button type="button" class="btn danger" data-d="reject">ไม่อนุมัติ</button></div></div>`;
  }
  h += `<h3>ทีมของคุณลาใน 14 วันข้างหน้า</h3><ul class="reqs">`;
  for (const u of t.upcoming) h += `<li><span>${esc(u.emp)} · ${esc(u.type)} ${esc(u.range)}</span><span class="status ${u.status_th === "รออนุมัติ" ? "pending" : "approved"}">${esc(u.status_th)}</span></li>`;
  if (!t.upcoming.length) h += `<li class="muted">ไม่มีใครลา</li>`;
  h += `</ul>`;
  const pane = $("#pane-team");
  pane.innerHTML = h;
  pane.querySelectorAll(".approval button").forEach(b => b.onclick = async () => {
    const id = b.closest(".approval").dataset.id;
    const r = await api("/api/leave/decide", { id, emp_id: S.emp, decision: b.dataset.d });
    toast(r.ok ? r.message : r.error, !r.ok);
    refreshSide();
  });
}

function refreshSide() { refreshMe().catch(() => {}); refreshTeam().catch(() => {}); }

// ------------------------------------------------------------------ GraphEval pane
async function loadGeSummary() {
  try {
    const s = await ge("/api/summary");
    const t = s.testset;
    $("#testset").textContent = `ชุดทดสอบ: single-hop ${t.single} · multi-hop ${t.multi} · รายบุคคล ${t.persona} ข้อ (สร้างจาก ${s.docs} ระเบียบ ${s.clauses} ข้อ)`;
    S.testsetSize = t.single + t.multi + t.persona;
    renderRunNote();
    $("#reportLink").href = S.cfg.grapheval_url + (s.report || "/report/");
    setGeStatus(true);
  } catch { setGeStatus(false); }
}

function setGeStatus(on) {
  S.geOnline = on;
  $("#gedot").className = "dot " + (on ? "on" : "off");
  const rib = $("#ribbon");
  rib.classList.toggle("warn", !on);
  $("#ribbonText").textContent = on ? "GraphEval-TH ตรวจทุกคำตอบ เทียบกับ Knowledge Graph ของระเบียบและข้อมูลพนักงาน"
    : "เชื่อม GraphEval-TH ไม่ได้ — เปิดบริการด้วย python -m hrbot (หรือ python -m grapheval serve --config config.company.toml)";
  $("#runBtn").disabled = !on;
}

async function startRun() {
  const btn = $("#runBtn");
  btn.disabled = true;
  const bar = $("#progress");
  bar.hidden = false;
  $("i", bar).style.width = "0";
  $("span", bar).textContent = "กำลังเริ่ม…";
  try {
    const { run_id } = await ge("/api/run", { sample: Number($("#runSample").value) || 0 }, 15000);
    for (;;) {
      await new Promise(r => setTimeout(r, 400));
      const v = await ge(`/api/run/${run_id}`, undefined, 15000);
      if (v.status === "error") throw new Error(v.error);
      $("i", bar).style.width = `${Math.round(100 * v.done / Math.max(v.n, 1))}%`;
      $("span", bar).textContent = `${v.done} / ${v.n} ข้อ`;
      if (v.status === "done") { S.prev = S.lastSummary; S.lastSummary = v.summary; S.run = v; renderRun(); break; }
    }
  } catch (e) { toast(`ยิงชุดทดสอบไม่สำเร็จ: ${e.message}`, true); }
  btn.disabled = false;
  setTimeout(() => { bar.hidden = true; }, 900);
}

function pct(x) { return x == null ? "–" : `${Math.round(x * 1000) / 10}%`; }

function renderRun() {
  const v = S.run, s = v.summary, prev = S.prev;
  let h = `<div class="scores">`;
  for (const g of ["single", "multi", "persona"]) {
    const x = s.by_group[g];
    if (!x) continue;
    let delta = "";
    if (prev && prev.by_group[g]) {
      const d = Math.round((x.accuracy - prev.by_group[g].accuracy) * 1000) / 10;
      if (d) delta = ` <span class="delta ${d < 0 ? "down" : "up"}">${d > 0 ? "+" : ""}${d}</span>`;
    }
    h += `<div class="score"><span>${GROUP_TH[g]}</span><b>${pct(x.accuracy)}</b><small>ถูก ${x.correct}/${x.n}${delta}</small></div>`;
  }
  h += `</div><p class="muted" style="font-size:12.5px;margin:0">ใช้เวลา ${v.seconds} วินาที · ${prev ? "ตัวเลขสีแดง/เขียว = เปลี่ยนจากการยิงครั้งก่อน" : "ยิงซ้ำหลังเปิดบั๊กจำลองเพื่อเทียบผล"}</p>`;
  const tpl = Object.entries(s.by_template).sort((a, b) => a[1].accuracy - b[1].accuracy);
  if (tpl.length) {
    h += `<h3>คำถามรายบุคคล แยกตามเรื่อง</h3><ul class="tpl">`;
    for (const [k, x] of tpl) h += `<li><span class="name" title="${esc(k)}">${esc(TPL_TH[k] || k)}</span><span class="barwrap"><span class="bar" style="width:${Math.round(x.accuracy * 100)}%;display:block"></span></span><span class="num">${x.correct}/${x.n}</span></li>`;
    h += `</ul>`;
  }
  const fails = v.failures || [];
  h += `<h3>ข้อที่บอทตอบผิด (${fails.length})</h3><div class="filters" role="group" aria-label="กรองตามประเภท">` +
    ["all", "single", "multi", "persona"].map(f => `<button type="button" data-f="${f}" aria-pressed="${S.filter === f}">${f === "all" ? "ทั้งหมด" : GROUP_TH[f]}</button>`).join("") +
    `</div><ul class="fails" id="fails"></ul>`;
  $("#runResult").innerHTML = h;
  $("#runResult").querySelectorAll(".filters button").forEach(b => b.onclick = () => { S.filter = b.dataset.f; renderRun(); });
  const list = fails.filter(f => S.filter === "all" || f.group === S.filter).slice(0, 80);
  const ul = $("#fails");
  for (const f of list) {
    const li = document.createElement("li");
    const who = f.emp_id ? `ถามในนาม${nameOf(f.emp_id)}` : `ถามในนาม${nameOf(S.cfg.default_emp)}`;
    li.innerHTML = `<div class="fq">${esc(f.question)}</div><div class="meta">${esc(GROUP_TH[f.group])}${f.template ? ` · ${esc(TPL_TH[f.template] || f.template)}` : ""} · ${esc(who)}</div>` +
      `<div class="exp">ควรเป็น: ${esc(f.expected)}</div><div class="got">บอทตอบ: ${esc((f.answer || "").replace(/\n/g, " / "))}</div>` +
      (f.explain ? `<div class="why">${esc(f.explain)}</div>` : "");
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = "ถามซ้ำในแชท";
    b.onclick = async () => {
      const target = f.emp_id || S.cfg.default_emp;
      if (target !== S.emp) await setUser(target, false);
      send(f.question);
    };
    li.append(b);
    ul.append(li);
  }
  if (!list.length) ul.innerHTML = `<li class="muted">ไม่มีข้อที่ตอบผิดในกลุ่มนี้</li>`;
}

async function loadBugs() {
  try {
    const b = await api("/api/admin/bugs");
    $("#bugTenure").checked = !!b.tenure;
    $("#bugCalendar").checked = !!b.calendar;
  } catch { /* bot offline */ }
}
async function setBug(key, on) {
  const b = await api("/api/admin/bugs", { [key]: on });
  toast(`${key === "tenure" ? "บั๊กอายุงาน" : "บั๊กปฏิทิน"}: ${b[key] ? "เปิด" : "ปิด"} (คำตอบต่อจากนี้ได้รับผล)`);
  refreshSide();
}

// ------------------------------------------------------------------ answer source: rules / LLM
function renderAnswerMode() {
  const L = S.llm || {};
  document.querySelectorAll("#answerMode button").forEach(b => {
    b.setAttribute("aria-pressed", String(b.dataset.am === S.answerMode));
    if (b.dataset.am === "llm") {
      b.disabled = !L.available;
      b.title = L.available ? `${L.provider_label} · ${L.model}` : (L.error || "ยังไม่ได้ตั้งค่า LLM");
    }
  });
  $("#amHint").textContent = L.available
    ? (S.answerMode === "llm" ? `${L.provider_label} · ${L.model}` : "")
    : "LLM ยังไม่ได้ตั้งค่า — รัน python -m hrbot setup";
  renderRunNote();
}

function renderRunNote() {
  const note = $("#runNote"), sel = $("#runSample");
  if (!note || !sel) return;
  const llm = S.answerMode === "llm";
  note.hidden = !llm;
  if (llm) {
    const n = Number(sel.value) || S.testsetSize || 530;
    const per = S.llmSec[1] ? S.llmSec[0] / S.llmSec[1] : null;
    note.textContent = !(S.llm && S.llm.local)
      ? `โหมด LLM: บอทจะเรียก API ประมาณ ${n} ครั้ง (คำถามที่เคยถามแล้วใช้ cache ไม่เสียซ้ำ) แนะนำ 50–100 ข้อ`
      : per
        ? `โมเดลบนเครื่อง: ไม่มีค่าใช้จ่าย ${n} ข้อใช้เวลาราว ${Math.max(1, Math.round(n * per / 60))} นาที (เฉลี่ย ${per.toFixed(1)} วินาที/ข้อ จากที่ถามไปแล้ว)`
        : `โมเดลบนเครื่อง: ไม่มีค่าใช้จ่าย แต่ใช้เวลาตามความเร็วการ์ดจอ — ลองถามในแชทสัก 2–3 ข้อเพื่อดูเวลาต่อข้อ`;
  }
}

async function setAnswerMode(m) {
  try {
    const r = await api("/api/admin/answer_mode", { mode: m });
    S.answerMode = r.mode;
    S.llm = r.llm;
    if (m === "llm" && $("#runSample").value === "0") $("#runSample").value = "100";
    toast(m === "llm" ? `ตอบด้วย LLM: ${r.llm.provider_label} · ${r.llm.model}` : "ตอบด้วยระบบกฎ");
  } catch {
    toast("เปิดโหมด LLM ไม่ได้ — ตรวจ hrbot.toml / .env แล้วรัน python -m hrbot check-llm", true);
  }
  renderAnswerMode();
}

// ------------------------------------------------------------------ mode, user, tabs
function setMode(m) {
  S.mode = m;
  document.body.dataset.mode = m;
  store.set("hrbot.mode", m);
  document.querySelectorAll(".mode button").forEach(b => b.setAttribute("aria-checked", String(b.dataset.mode === m)));
  $("#ribbon").hidden = m !== "connected";
  $("#tab-ge").hidden = m !== "connected";
  if (m === "connected") { loadGeSummary(); loadBugs(); }
  else if (!$("#pane-ge").hidden) selectTab("me");
}

function selectTab(t) {
  document.querySelectorAll(".tabs button").forEach(b => b.setAttribute("aria-selected", String(b.dataset.tab === t)));
  for (const p of ["me", "team", "ge"]) $(`#pane-${p}`).hidden = p !== t;
  if (t === "team") refreshTeam();
}

async function setUser(id, clear = true) {
  S.emp = id;
  store.set("hrbot.emp", id);
  $("#who").value = id;
  if (clear) { $("#log").innerHTML = ""; greet(); }
  else addBot({ answer: `สลับผู้ใช้เป็น${nameOf(id)} (${emp(id).position})`, intent: "greeting", sources: [], actions: [] });
  renderChips();
  await refreshMe().catch(() => {});
  if (!emp(id).roles.includes("manager") && !$("#pane-team").hidden) selectTab("me");
}

function autoGrow() { const q = $("#q"); q.style.height = "auto"; q.style.height = Math.min(q.scrollHeight, 140) + "px"; }

async function init() {
  S.cfg = await api("/api/config");
  S.llm = S.cfg.llm;
  S.answerMode = S.cfg.answer_mode || "rules";
  document.querySelectorAll("#answerMode button").forEach(b => b.onclick = () => setAnswerMode(b.dataset.am));
  $("#runSample").onchange = renderRunNote;
  renderAnswerMode();
  $("#today").innerHTML = `วันที่ของข้อมูล <b>${esc(S.cfg.today_th)}</b>`;
  const sel = $("#who");
  const groups = {};
  for (const e of S.cfg.employees) (groups[e.department_name] ||= []).push(e);
  for (const [dept, list] of Object.entries(groups)) {
    const og = document.createElement("optgroup");
    og.label = dept;
    for (const e of list) og.append(new Option(`${e.emp_id} คุณ${e.name} — ${e.position}`, e.emp_id));
    sel.append(og);
  }
  sel.onchange = () => setUser(sel.value);
  document.querySelectorAll(".mode button").forEach(b => b.onclick = () => setMode(b.dataset.mode));
  document.querySelectorAll(".tabs button").forEach(b => b.onclick = () => selectTab(b.dataset.tab));
  $("#ask").onsubmit = ev => { ev.preventDefault(); send(); };
  $("#q").addEventListener("keydown", ev => { if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); send(); } });
  $("#q").addEventListener("input", autoGrow);
  $("#runBtn").onclick = startRun;
  $("#bugTenure").onchange = e => setBug("tenure", e.target.checked);
  $("#bugCalendar").onchange = e => setBug("calendar", e.target.checked);
  $("#resetBtn").onclick = async () => {
    await api("/api/admin/reset", {});
    $("#bugTenure").checked = $("#bugCalendar").checked = false;
    toast("ล้างใบลาที่ยื่นระหว่างสาธิตและปิดบั๊กจำลองแล้ว");
    refreshSide();
  };
  const params = new URLSearchParams(location.search);
  const want = params.get("emp") || store.get("hrbot.emp", S.cfg.default_emp);
  await setUser(S.cfg.employees.some(e => e.emp_id === want) ? want : S.cfg.default_emp);
  setMode(params.get("mode") === "connected" || (params.get("mode") !== "normal" && store.get("hrbot.mode", "normal") === "connected") ? "connected" : "normal");
  try { await ge("/api/health", undefined, 2500); setGeStatus(true); } catch { setGeStatus(false); }
}

init().catch(e => { document.body.insertAdjacentHTML("afterbegin", `<p style="padding:20px;color:#BF3A2B">เปิดหน้าแชทไม่สำเร็จ: ${esc(e.message)} — ตรวจว่า python -m hrbot ยังทำงานอยู่</p>`); });
