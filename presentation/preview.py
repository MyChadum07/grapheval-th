"""Local preview and checks for the GraphEval-TH slide deck.

The deck itself lives on claude.ai (a Slides artifact). `deck/` is a copy of its files, so editing them
here does NOT change the deck online: see README.md for how changes get back.

    python presentation/preview.py           # writes preview.html and speaker_notes.md from deck/
    python presentation/preview.py --check   # also renders every slide with Playwright:
                                             #   presentation/_check/NN-<id>.png and _check/report.json

preview.html is an ordinary browser page that imitates the Slides viewer (1920x1080 canvas, deck.css,
connectors drawn as SVG). Spacing, line breaks and table columns can differ a little from the real viewer.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DECK = HERE / "deck"
ASSETS = HERE / "assets"
OUT_HTML = HERE / "preview.html"
OUT_NOTES = HERE / "speaker_notes.md"
CHECK_DIR = HERE / "_check"
SOURCE_VERSION = "1795894957-b4b0"  # artifact version this copy was taken from (2026-11-29)

ASIDE_RE = re.compile(r"<aside>(.*?)</aside>", re.S)
TITLE_RE = re.compile(r'<(h1|h2)[^>]*class="[^"]*\b(?:title|display)\b[^"]*"[^>]*>(.*?)</\1>', re.S)
STATEMENT_RE = re.compile(r'<p[^>]*class="[^"]*\bstatement\b[^"]*"[^>]*>(.*?)</p>', re.S)
BLOB_RE = re.compile(r'/_blob/([0-9a-f]+)')
TAG_RE = re.compile(r"<[^>]+>")


def load_deck():
    meta = json.loads((DECK / "deck.json").read_text(encoding="utf-8"))
    blob_map = json.loads((ASSETS / "blob_map.json").read_text(encoding="utf-8"))
    slides = []
    for sid in meta["order"]:
        path = DECK / "slides" / f"{sid}.html"
        slides.append((sid, path.read_text(encoding="utf-8")))
    return meta, blob_map, slides


def plain(fragment: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(TAG_RE.sub("", fragment))).strip()


def slide_title(src: str) -> str:
    m = TITLE_RE.search(src)
    if m:
        return plain(m.group(2))
    m = STATEMENT_RE.search(src)
    return plain(m.group(1)) if m else ""


def slide_notes(src: str) -> list[str]:
    m = ASIDE_RE.search(src)
    if not m:
        return []
    return [line.strip() for line in html.unescape(m.group(1)).splitlines() if line.strip()]


PAGE_CSS = """
html, body { margin: 0; background: #C9CFDB; }
body { padding: 24px; counter-reset: page; }
.report { width: 1920px; margin: 0 auto 32px; background: #fff; border-radius: 12px; padding: 24px 32px;
  box-sizing: border-box; font: 18px/1.5 Tahoma, sans-serif; color: #15203D; }
.report h1 { font: 600 26px/1.3 Tahoma, sans-serif; margin: 0 0 8px; }
.report p, .report li { font-size: 18px; line-height: 1.5; margin: 0; }
.report ul { margin: 6px 0 0; padding-left: 24px; }
.report .warn { color: #9A4A0A; font-weight: 600; }
.report a { color: #2B59D6; }
.slide-wrap { width: 1920px; margin: 0 auto 48px; }
.slide-head { font: 600 20px/1.4 Tahoma, sans-serif; color: #15203D; margin: 0 0 8px; }
.slide-wrap > section { width: 1920px; height: 1080px; position: relative; overflow: hidden;
  box-shadow: 0 2px 14px rgba(18, 27, 54, .25); }
.slide-wrap > section > aside { display: none; }
x-connector { display: none; }
table.t { border-collapse: collapse; }
table.t th, table.t td { padding: 0.35em 0.6em; text-align: left; vertical-align: top;
  border-bottom: 1px solid #D3D9E5; }
.slide-notes { background: #fff; border-radius: 0 0 12px 12px; padding: 16px 28px; margin: 0;
  font: 19px/1.6 Tahoma, sans-serif; color: #15203D; white-space: pre-wrap; }
.flagged { outline: 4px solid #D0021B !important; outline-offset: -2px; }
"""

PAGE_JS = r"""
(function () {
  var NS = 'http://www.w3.org/2000/svg';
  var sections = Array.prototype.slice.call(document.querySelectorAll('.slide-wrap > section'));

  // The Slides viewer aligns a whole column from the header cell's text-align.
  sections.forEach(function (s) {
    s.querySelectorAll('table').forEach(function (t) {
      var rows = t.rows; if (!rows.length) return;
      var aligns = Array.prototype.map.call(rows[0].cells, function (c) { return c.style.textAlign; });
      for (var r = 1; r < rows.length; r++) {
        Array.prototype.forEach.call(rows[r].cells, function (c, i) {
          if (aligns[i] && !c.style.textAlign) c.style.textAlign = aligns[i];
        });
      }
    });
  });

  // Draw <x-connector> (straight lines, the only route this deck uses) as SVG in its host.
  var drawn = 0;
  sections.forEach(function (s) {
    s.querySelectorAll('x-connector').forEach(function (c) {
      var host = c.parentElement;
      var x1 = +c.getAttribute('x1'), y1 = +c.getAttribute('y1');
      var x2 = +c.getAttribute('x2'), y2 = +c.getAttribute('y2');
      var color = c.style.color || '#15203D';
      var w = parseFloat(c.style.borderWidth) || 2;
      var head = c.getAttribute('head') || 'end';
      var len = Math.hypot(x2 - x1, y2 - y1) || 1, ux = (x2 - x1) / len, uy = (y2 - y1) / len;
      var hl = 4 * w, hw = 2 * w;
      var svg = document.createElementNS(NS, 'svg');
      svg.setAttribute('width', host.clientWidth || 1920);
      svg.setAttribute('height', host.clientHeight || 1080);
      svg.style.cssText = 'position:absolute;left:0;top:0;overflow:visible;pointer-events:none';
      function tri(px, py, dx, dy) {
        var bx = px - dx * hl, by = py - dy * hl;
        var p = document.createElementNS(NS, 'polygon');
        p.setAttribute('points', [px, py, bx - dy * hw, by + dx * hw, bx + dy * hw, by - dx * hw].join(' '));
        p.setAttribute('fill', color);
        svg.appendChild(p);
        return [bx, by];
      }
      var sx = x1, sy = y1, ex = x2, ey = y2;
      if (head === 'end' || head === 'both') { var e = tri(x2, y2, ux, uy); ex = e[0]; ey = e[1]; }
      if (head === 'both') { var b = tri(x1, y1, -ux, -uy); sx = b[0]; sy = b[1]; }
      var line = document.createElementNS(NS, 'line');
      line.setAttribute('x1', sx); line.setAttribute('y1', sy);
      line.setAttribute('x2', ex); line.setAttribute('y2', ey);
      line.setAttribute('stroke', color); line.setAttribute('stroke-width', w);
      line.setAttribute('stroke-linecap', 'round');
      svg.insertBefore(line, svg.firstChild);
      host.appendChild(svg);
      drawn++;
    });
  });

  var canvas = document.createElement('canvas').getContext('2d');
  function longestRun(el) {
    var cs = getComputedStyle(el);
    canvas.font = cs.fontStyle + ' ' + cs.fontWeight + ' ' + cs.fontSize + ' ' + cs.fontFamily;
    var best = 0, word = '';
    (el.textContent || '').split(/\s+/).forEach(function (t) {
      if (!t) return;
      var m = canvas.measureText(t).width;
      if (m > best) { best = m; word = t; }
    });
    return [best, word];
  }
  function innerWidth(el) {
    var cs = getComputedStyle(el);
    return el.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
  }
  function snippet(el) {
    var t = (el.textContent || el.getAttribute('alt') || el.tagName).replace(/\s+/g, ' ').trim();
    return t.length > 60 ? t.slice(0, 60) + '…' : t;
  }

  function run() {
    var fontsOk = { Kanit: false, Sarabun: false };
    document.fonts.forEach(function (f) {
      var fam = f.family.replace(/["']/g, '');
      if (fam in fontsOk && f.status === 'loaded') fontsOk[fam] = true;
    });
    var report = { fonts: fontsOk, connectors: drawn, slides: [] };
    sections.forEach(function (s, idx) {
      var sr = s.getBoundingClientRect();
      var bottomLimit = s.querySelector('.footer') ? 920 : 952;
      var issues = [];
      function flag(el, why) { el.classList.add('flagged'); issues.push({ text: snippet(el), why: why }); }
      s.querySelectorAll('p, h1, h2, h3, li, td, th, img, table, .node, .track').forEach(function (el) {
        if (el.closest('aside') || el.closest('.footer') || el.closest('svg')) return;
        var r = el.getBoundingClientRect();
        if (!r.width && !r.height) return;
        var bottom = r.bottom - sr.top, right = r.right - sr.left, left = r.left - sr.left, top = r.top - sr.top;
        if (bottom > bottomLimit + 1) flag(el, 'ล้นขอบล่าง: y=' + Math.round(bottom) + ' (เกิน ' + bottomLimit + ')');
        if (right > 1792 + 1) flag(el, 'ล้นขอบขวา: x=' + Math.round(right) + ' (เกิน 1792)');
        if (left < 128 - 1) flag(el, 'ล้นขอบซ้าย: x=' + Math.round(left));
        if (top < 128 - 1) flag(el, 'ล้นขอบบน: y=' + Math.round(top));
        if (el.classList.contains('node') && el.scrollHeight > el.clientHeight + 2) {
          flag(el, 'ข้อความล้นกล่อง: สูง ' + el.scrollHeight + ' จาก ' + el.clientHeight + 'px');
        }
        if (/^(P|H1|H2|H3|LI|TD|TH)$/.test(el.tagName)) {
          var lr = longestRun(el), w = innerWidth(el);
          if (lr[0] > w + 1) {
            flag(el, 'วลีไม่มีช่องว่างยาว ' + Math.round(lr[0]) + 'px เกินกล่อง ' + Math.round(w) +
              'px: "' + lr[1] + '" (Slides ตัดบรรทัดเฉพาะที่ช่องว่าง)');
          }
        }
      });
      report.slides.push({ n: idx + 1, id: s.id, issues: issues });
    });
    window.__slideReport = report;
    renderReport(report);
  }

  function renderReport(rep) {
    var box = document.getElementById('report');
    var total = rep.slides.reduce(function (a, s) { return a + s.issues.length; }, 0);
    var h = '<h1>รายงานจุดเสี่ยง (ตรวจในเบราว์เซอร์นี้)</h1>';
    if (!rep.fonts.Kanit || !rep.fonts.Sarabun) {
      h += '<p class="warn">ฟอนต์ Kanit/Sarabun ไม่ได้โหลด (ต้องต่อเน็ต) ความกว้างข้อความจึงไม่ตรงกับสไลด์จริง</p>';
    }
    h += '<p>เส้นเชื่อมที่วาด: ' + rep.connectors + ' เส้น · จุดที่พบ: ' + total + '</p><ul>';
    rep.slides.forEach(function (s) {
      if (!s.issues.length) return;
      h += '<li><a href="#wrap-' + s.id + '">หน้า ' + s.n + ' (' + s.id + ')</a>: ' +
        s.issues.map(function (i) { return i.why + ' — ' + i.text.replace(/</g, '&lt;'); }).join('; ') + '</li>';
    });
    h += '</ul>';
    box.innerHTML = h;
  }

  window.addEventListener('load', function () { document.fonts.ready.then(function () { setTimeout(run, 150); }); });
})();
"""


def build_preview(meta, blob_map, slides) -> list[str]:
    missing = []

    def swap(m):
        name = blob_map.get(m.group(1))
        if not name:
            missing.append(m.group(1))
            return m.group(0)
        return f"assets/{name}"

    font_links = "".join(
        f'<link rel="stylesheet" href="{html.escape(f["href"])}">\n'
        for f in meta.get("faces", {}).values()
        if f.get("href", "").startswith("https://fonts.googleapis.com/")
    )
    parts = []
    for n, (sid, src) in enumerate(slides, 1):
        body = BLOB_RE.sub(swap, src)
        notes = "\n".join(slide_notes(src))
        parts.append(
            f'<div class="slide-wrap" id="wrap-{sid}">\n'
            f'<p class="slide-head">หน้า {n} · {sid} · {html.escape(slide_title(src))}</p>\n'
            f"{body.strip()}\n"
            f'<p class="slide-notes"><b>บันทึกผู้บรรยาย</b>\n{html.escape(notes)}</p>\n'
            f"</div>"
        )
    page = (
        "<!DOCTYPE html>\n<html lang=\"th\">\n<head>\n<meta charset=\"utf-8\">\n"
        f"<title>{html.escape(meta.get('title', 'Slides'))} — preview</title>\n"
        f"{font_links}"
        '<link rel="stylesheet" href="deck/deck.css">\n'
        f"<style>{PAGE_CSS}</style>\n</head>\n<body>\n"
        '<div id="report" class="report"><p>กำลังตรวจ…</p></div>\n'
        + "\n".join(parts)
        + f"\n<script>{PAGE_JS}</script>\n</body>\n</html>\n"
    )
    OUT_HTML.write_text(page, encoding="utf-8")
    return missing


def build_notes(meta, slides) -> None:
    lines = [
        f"# {meta.get('title', 'Slides')} — บันทึกผู้บรรยาย",
        "",
        f"สร้างจาก `deck/` ด้วย `python presentation/preview.py` (สำเนาจากสไลด์เวอร์ชัน `{SOURCE_VERSION}`)",
        "อย่าแก้ไฟล์นี้ด้วยมือ: แก้ `<aside>` ในไฟล์สไลด์ แล้วรันคำสั่งใหม่",
        "",
    ]
    for n, (sid, src) in enumerate(slides, 1):
        lines.append(f"## {n}. {slide_title(src)} (`{sid}`)")
        lines.append("")
        for note in slide_notes(src) or ["(ไม่มีบันทึก)"]:
            lines.append(note)
            lines.append("")
    OUT_NOTES.write_text("\n".join(lines), encoding="utf-8")


def check() -> int:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("Playwright is not installed: pip install playwright && python -m playwright install chromium")
        return 2
    CHECK_DIR.mkdir(exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1968, "height": 1200})
        page.goto(OUT_HTML.as_uri())
        page.wait_for_function("window.__slideReport !== undefined", timeout=60000)
        report = page.evaluate("window.__slideReport")
        for n, section in enumerate(page.locator(".slide-wrap > section").all(), 1):
            section.screenshot(path=str(CHECK_DIR / f"{n:02d}-{section.get_attribute('id')}.png"))
        browser.close()
    (CHECK_DIR / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    fonts = report["fonts"]
    if not all(fonts.values()):
        print("WARNING: Kanit/Sarabun did not load (no internet?), widths will not match the real deck:", fonts)
    total = 0
    for s in report["slides"]:
        for issue in s["issues"]:
            total += 1
            print(f"slide {s['n']:2d} {s['id']}: {issue['why']} | {issue['text']}")
    print(f"connectors drawn: {report['connectors']}, issues: {total}, screenshots: {CHECK_DIR}")
    return 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="render every slide with Playwright and report issues")
    args = ap.parse_args()
    meta, blob_map, slides = load_deck()
    missing = build_preview(meta, blob_map, slides)
    build_notes(meta, slides)
    print(f"wrote {OUT_HTML.name} and {OUT_NOTES.name}: {len(slides)} slides")
    if missing:
        print("images with no file in assets/blob_map.json:", ", ".join(sorted(set(missing))))
    return check() if args.check else 0


if __name__ == "__main__":
    sys.exit(main())
