"""MuPDF-powered deterministic PDF table extraction to JSON records, CSV & Markdown."""

from __future__ import annotations

import csv
import hashlib
import io
import re
from typing import Any

import pymupdf

WHITESPACE_RE = re.compile(r"\s+")


class PDFParseError(RuntimeError):
    """Raised when binary bytes cannot be opened or parsed as a PDF."""


def _clean_cell(val: Any) -> str:
    if val is None:
        return ""
    text = str(val).replace("\r\n", "\n").replace("\r", "\n").strip()
    return WHITESPACE_RE.sub(" ", text)


def _normalize_headers(raw_header: list[str]) -> list[str]:
    """Produce unique, non-empty column header names."""
    seen: dict[str, int] = {}
    headers: list[str] = []
    for idx, cell in enumerate(raw_header):
        base = cell.strip() or f"col_{idx + 1}"
        count = seen.get(base, 0) + 1
        seen[base] = count
        headers.append(base if count == 1 else f"{base}_{count}")
    return headers


def _rows_to_csv(rows: list[list[str]]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    for row in rows:
        writer.writerow(row)
    return buf.getvalue()


def _rows_to_markdown(headers: list[str], data_rows: list[list[str]]) -> str:
    if not headers:
        return ""
    esc = lambda s: s.replace("|", "\\|")
    lines = [
        "| " + " | ".join(esc(h) for h in headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in data_rows:
        padded = row + [""] * max(0, len(headers) - len(row))
        lines.append("| " + " | ".join(esc(c) for c in padded[: len(headers)]) + " |")
    return "\n".join(lines)


def _select_header_index(rows: list[list[str]]) -> int:
    """Skip single-cell banner title rows (common in government/financial tables)."""
    if len(rows) < 2:
        return 0
    first_non_empty = sum(1 for c in rows[0] if c)
    second_non_empty = sum(1 for c in rows[1] if c)
    if first_non_empty == 1 and second_non_empty >= 2:
        return 1
    return 0


def _clean_table_matrix(raw_rows: list[list[Any]], clean_empty_rows: bool) -> list[list[str]]:
    matrix: list[list[str]] = []
    for row in raw_rows:
        cleaned = [_clean_cell(c) for c in row]
        if clean_empty_rows and not any(cleaned):
            continue
        matrix.append(cleaned)

    if not matrix:
        return []

    # Drop columns that are 100% empty across every row
    col_count = max(len(r) for r in matrix)
    padded = [r + [""] * (col_count - len(r)) for r in matrix]
    keep_cols = [c for c in range(col_count) if any(r[c] for r in padded)]
    if not keep_cols:
        return []
    return [[r[c] for c in keep_cols] for r in padded]


def _detect_page_tables(page: pymupdf.Page, strategy: str) -> tuple[list[Any], str]:
    """Run PyMuPDF table finder with requested strategy."""
    if strategy == "lines":
        finder = page.find_tables(vertical_strategy="lines", horizontal_strategy="lines")
        return list(finder.tables), "lines"

    if strategy == "text":
        finder = page.find_tables(vertical_strategy="text", horizontal_strategy="text")
        return list(finder.tables), "text"

    # strategy == "auto": prefer lines, fall back to text if no valid multi-col tables found
    finder = page.find_tables(vertical_strategy="lines", horizontal_strategy="lines")
    valid = [t for t in finder.tables if t.col_count >= 2 and t.row_count >= 2]
    if valid:
        return valid, "lines"

    finder_text = page.find_tables(vertical_strategy="text", horizontal_strategy="text")
    valid_text = [t for t in finder_text.tables if t.col_count >= 2 and t.row_count >= 2]
    return valid_text, "text"


def extract_tables_from_pdf(
    pdf_bytes: bytes,
    *,
    source_url: str = "",
    max_pages: int = 25,
    strategy: str = "auto",
    include_csv: bool = True,
    include_markdown: bool = True,
    include_page_text: bool = False,
    clean_empty_rows: bool = True,
) -> dict[str, Any]:
    """Extract all structured tables and metadata from PDF bytes."""
    if not pdf_bytes or b"%PDF-" not in pdf_bytes[:1024]:
        raise PDFParseError("Input bytes do not appear to be a valid PDF document.")

    if strategy not in {"auto", "lines", "text"}:
        raise ValueError(f"Invalid tableStrategy '{strategy}'. Must be 'auto', 'lines', or 'text'.")

    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise PDFParseError(f"Failed to open PDF document: {exc}") from exc

    if doc.is_encrypted:
        doc.close()
        raise PDFParseError("Encrypted/password-protected PDFs are not supported.")

    total_pages = len(doc)
    pages_to_scan = min(total_pages, max(1, int(max_pages)))
    meta = doc.metadata or {}

    tables_out: list[dict[str, Any]] = []
    pages_text: list[dict[str, Any]] = []
    global_table_idx = 0

    try:
        for page_idx in range(pages_to_scan):
            page = doc[page_idx]
            page_num = page_idx + 1

            if include_page_text:
                pages_text.append({
                    "pageNumber": page_num,
                    "text": page.get_text("text").strip(),
                })

            detected, used_strategy = _detect_page_tables(page, strategy)
            for table_idx_on_page, tab in enumerate(detected, start=1):
                raw_matrix = tab.extract()
                matrix = _clean_table_matrix(raw_matrix, clean_empty_rows=clean_empty_rows)
                if len(matrix) < 2 or len(matrix[0]) < 2:
                    continue

                header_idx = _select_header_index(matrix)
                banner_title = matrix[0][0] if header_idx == 1 else None
                headers = _normalize_headers(matrix[header_idx])
                data_rows = matrix[header_idx + 1 :]
                records = [
                    {headers[i]: (row[i] if i < len(row) else "") for i in range(len(headers))}
                    for row in data_rows
                ]

                global_table_idx += 1
                bbox = [round(float(v), 2) for v in tab.bbox] if getattr(tab, "bbox", None) else None

                entry: dict[str, Any] = {
                    "tableIndex": global_table_idx,
                    "pageNumber": page_num,
                    "tableIndexOnPage": table_idx_on_page,
                    "detectionStrategy": used_strategy,
                    "bannerTitle": banner_title,
                    "rowCount": len(data_rows),
                    "colCount": len(headers),
                    "bbox": bbox,
                    "headers": headers,
                    "records": records,
                    "rows": [headers, *data_rows],
                }
                if include_csv:
                    entry["csv"] = _rows_to_csv([headers, *data_rows])
                if include_markdown:
                    entry["markdown"] = _rows_to_markdown(headers, data_rows)

                tables_out.append(entry)
    finally:
        doc.close()

    total_rows = sum(t["rowCount"] for t in tables_out)
    result: dict[str, Any] = {
        "sourceUrl": source_url,
        "status": "ok",
        "sha256": hashlib.sha256(pdf_bytes).hexdigest(),
        "byteSize": len(pdf_bytes),
        "pageCount": total_pages,
        "pagesProcessed": pages_to_scan,
        "truncatedPages": total_pages > pages_to_scan,
        "metadata": {
            "title": (meta.get("title") or "").strip(),
            "author": (meta.get("author") or "").strip(),
            "subject": (meta.get("subject") or "").strip(),
            "creator": (meta.get("creator") or "").strip(),
        },
        "tableCount": len(tables_out),
        "totalDataRows": total_rows,
        "tables": tables_out,
    }
    if include_page_text:
        result["pagesText"] = pages_text

    return result


# --- Process-isolated extraction -------------------------------------------------
# glibc keeps fragmented MuPDF arenas after large PDFs, so in-process gc.collect()
# does not return RSS to the OS. A single recycled worker process gives a hard RSS
# reset every N tasks and contains segfaults from corrupt C streams.
import multiprocessing as _mp
import os as _os
from concurrent.futures import ProcessPoolExecutor as _PPE
from concurrent.futures.process import BrokenProcessPool as _Broken

_POOL: _PPE | None = None
MAX_TASKS_PER_CHILD = int(_os.environ.get("PDF_MAX_TASKS_PER_CHILD", "10"))


def _get_pool() -> _PPE:
    global _POOL
    if _POOL is None:
        # max_tasks_per_child requires a non-fork start method (Python 3.11+).
        _POOL = _PPE(
            max_workers=1,
            mp_context=_mp.get_context("spawn"),
            max_tasks_per_child=MAX_TASKS_PER_CHILD,
        )
    return _POOL


def _reset_pool() -> None:
    global _POOL
    if _POOL is not None:
        _POOL.shutdown(wait=False, cancel_futures=True)
        _POOL = None


def _extract_kwargs_call(pdf_bytes: bytes, kwargs: dict[str, Any]) -> dict[str, Any]:
    return extract_tables_from_pdf(pdf_bytes, **kwargs)


def extract_tables_isolated(pdf_bytes: bytes, **kwargs: Any) -> dict[str, Any]:
    """Run extract_tables_from_pdf in a recycled worker process (blocking call)."""
    try:
        return _get_pool().submit(_extract_kwargs_call, pdf_bytes, kwargs).result()
    except _Broken as exc:
        _reset_pool()
        raise PDFParseError(f"PDF parser worker crashed (corrupt or hostile PDF): {exc}") from exc
