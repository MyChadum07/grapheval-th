"""Export the report charts as PNG for slides (T14): screenshots of the HTML report, so they match it exactly.

    pip install playwright && python -m playwright install chromium
    python scripts/export_figures.py                                  # outputs/report -> reports/figures
    python scripts/export_figures.py --config config.company.toml     # outputs/company/report -> reports/figures/company

Works offline: the report inlines d3 and its fonts. Rebuild the report first (python -m grapheval report).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from grapheval.config import load_config, out_dir  # noqa: E402

# file name -> CSS selector in grapheval/report.py
FIGURES = {
    "01_objectives.png": "#verdicts",
    "02_key_numbers.png": "#facts",
    "03_coverage_curve.png": "#covchart",
    "04_coverage_by_category.png": "#covcat",
    "05_accuracy_by_type.png": "#accchart",
    "06_hop_table.png": "#hoptable",
    "07_knowledge_graph.png": "#kgcanvas",
    "08_pdpa.png": "#pdpabox",
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "config.toml"))
    ap.add_argument("--out", default="")
    ap.add_argument("--scale", type=float, default=2.0, help="device pixel ratio (2 = sharp on a projector)")
    a = ap.parse_args()
    cfg = load_config(a.config)
    report = out_dir(cfg, "report") / "index.html"
    if not report.exists():
        print(f"ไม่พบ {report} — รัน python -m grapheval report ก่อน")
        return 1
    dest = Path(a.out) if a.out else ROOT / "reports" / "figures" / ("" if Path(a.config).name == "config.toml"
                                                                     else Path(a.config).stem.split(".", 1)[-1])
    dest.mkdir(parents=True, exist_ok=True)
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("ต้องติดตั้ง Playwright: pip install playwright && python -m playwright install chromium")
        return 1
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1400, "height": 1000}, device_scale_factor=a.scale)
        pg.goto(report.as_uri(), wait_until="load")
        pg.evaluate("document.fonts.ready")
        pg.wait_for_timeout(3000)  # let the KG force layout settle
        for name, sel in FIGURES.items():
            el = pg.query_selector(sel)
            if not el or not el.is_visible():
                print(f"  ข้าม {name}: ไม่พบ {sel}")
                continue
            el.scroll_into_view_if_needed()
            el.screenshot(path=str(dest / name))
            print(f"  {dest / name}")
        b.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
