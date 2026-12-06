"""Generate a clean 2-page sample PDF with ruled financial and pricing tables."""

from __future__ import annotations

from pathlib import Path

import pymupdf


def _draw_table(page: pymupdf.Page, origin_x: float, origin_y: float, col_widths: list[float], row_height: float, rows: list[list[str]]) -> None:
    total_w = sum(col_widths)
    total_h = row_height * len(rows)

    # Header shading
    header_rect = pymupdf.Rect(origin_x, origin_y, origin_x + total_w, origin_y + row_height)
    page.draw_rect(header_rect, color=(0.15, 0.25, 0.45), fill=(0.90, 0.93, 0.98), width=0.8)

    # Outer border + grid lines
    for r_idx in range(len(rows) + 1):
        y = origin_y + r_idx * row_height
        page.draw_line((origin_x, y), (origin_x + total_w, y), color=(0.2, 0.2, 0.2), width=0.7)

    x = origin_x
    for w in col_widths:
        page.draw_line((x, origin_y), (x, origin_y + total_h), color=(0.2, 0.2, 0.2), width=0.7)
        x += w
    page.draw_line((origin_x + total_w, origin_y), (origin_x + total_w, origin_y + total_h), color=(0.2, 0.2, 0.2), width=0.7)

    # Cell text
    for r_idx, row in enumerate(rows):
        y_text = origin_y + r_idx * row_height + row_height * 0.68
        x_cell = origin_x
        fontname = "helv"
        fontsize = 10.0 if r_idx == 0 else 9.5
        for c_idx, cell in enumerate(row):
            page.insert_text((x_cell + 6, y_text), cell, fontsize=fontsize, fontname=fontname, color=(0.05, 0.05, 0.05))
            x_cell += col_widths[c_idx]


def build_sample_pdf(out_path: Path) -> None:
    doc = pymupdf.open()
    doc.set_metadata({
        "title": "Acme Cloud — FY2026 Quarterly Financials & Plan Matrix",
        "author": "PDF Table Extractor Sample Fixture",
        "subject": "Structured Financial and Pricing Tables",
        "creator": "PyMuPDF",
    })

    # Page 1: Quarterly Financials
    p1 = doc.new_page(width=612, height=792)
    p1.insert_text((50, 60), "Acme Cloud Inc. — FY2026 Quarterly Performance", fontsize=16, fontname="helv")
    p1.insert_text((50, 82), "Public Sample Document for Automated PDF Table Extraction", fontsize=10, fontname="helv", color=(0.35, 0.35, 0.35))

    rows_p1 = [
        ["Quarter", "Revenue (USD)", "Gross Margin", "Active Customers", "Net Retention"],
        ["Q1 2026", "$1,240,500", "81.4%", "412", "114%"],
        ["Q2 2026", "$1,485,200", "82.1%", "489", "116%"],
        ["Q3 2026", "$1,712,900", "83.0%", "564", "118%"],
        ["Q4 2026", "$2,045,800", "83.8%", "658", "121%"],
    ]
    _draw_table(p1, 50, 110, [85, 115, 95, 115, 95], 26, rows_p1)

    # Page 2: Plan Pricing Matrix
    p2 = doc.new_page(width=612, height=792)
    p2.insert_text((50, 60), "SaaS Subscription Plans & API Quotas", fontsize=15, fontname="helv")
    rows_p2 = [
        ["Plan Tier", "Monthly Price", "Included Requests", "Overage Rate", "SLA Uptime"],
        ["Starter", "$29", "10,000", "$0.004 / req", "99.5%"],
        ["Growth", "$99", "50,000", "$0.0025 / req", "99.9%"],
        ["Scale", "$299", "250,000", "$0.0015 / req", "99.95%"],
        ["Enterprise", "Custom", "Unlimited", "Volume Tier", "99.99%"],
    ]
    _draw_table(p2, 50, 100, [95, 95, 115, 110, 85], 26, rows_p2)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out_path)
    doc.close()


if __name__ == "__main__":
    target = Path(__file__).resolve().parent / "sample-quarterly-financials.pdf"
    build_sample_pdf(target)
    print(f"Generated {target} ({target.stat().st_size} bytes)")
