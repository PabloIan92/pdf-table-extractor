"""Apify Actor entrypoint for PDF Table Extractor."""

from __future__ import annotations

import asyncio
import gc
import time
from typing import Any

from apify import Actor

from .extractor import PDFParseError, extract_tables_isolated
from .ssrf import PDFDownloadError, SSRFBlockedError, safe_fetch_pdf

# MuPDF C internals are not thread-safe and table detection is memory-intensive;
# serialize PDF parsing while keeping network downloads concurrent.
_PARSE_LOCK = asyncio.Lock()


async def _process_one_pdf(
    url: str,
    *,
    max_pages: int,
    strategy: str,
    output_mode: str,
    include_csv: bool,
    include_markdown: bool,
    include_page_text: bool,
    max_bytes: int,
) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        downloaded = await safe_fetch_pdf(url, max_bytes=max_bytes)
        async with _PARSE_LOCK:
            extracted = await asyncio.to_thread(
                extract_tables_isolated,
                downloaded.content,
                source_url=downloaded.final_url,
                max_pages=max_pages,
                strategy=strategy,
                include_csv=include_csv,
                include_markdown=include_markdown,
                include_page_text=include_page_text,
            )
            del downloaded
            gc.collect()
        extracted["requestedUrl"] = url
        extracted["durationMs"] = int((time.perf_counter() - started) * 1000)

        # Charge ONLY after confirmed successful download + parse
        charge_res = await Actor.charge(event_name="pdf-processed", count=1)
        charged = bool(getattr(charge_res, "charged_count", 1) > 0) if charge_res is not None else True
        extracted["charged"] = charged

        if output_mode == "per_table":
            if extracted["tables"]:
                for tbl in extracted["tables"]:
                    item = {
                        "requestedUrl": url,
                        "sourceUrl": extracted["sourceUrl"],
                        "status": "ok",
                        "pdfTitle": extracted["metadata"]["title"],
                        "pageCount": extracted["pageCount"],
                        "pagesProcessed": extracted["pagesProcessed"],
                        "tableCountInPdf": extracted["tableCount"],
                        "sha256": extracted["sha256"],
                        **tbl,
                    }
                    await Actor.push_data(item)
            else:
                await Actor.push_data({
                    "requestedUrl": url,
                    "sourceUrl": extracted["sourceUrl"],
                    "status": "ok_no_tables",
                    "pdfTitle": extracted["metadata"]["title"],
                    "pageCount": extracted["pageCount"],
                    "pagesProcessed": extracted["pagesProcessed"],
                    "tableCountInPdf": 0,
                    "sha256": extracted["sha256"],
                    "note": "PDF processed successfully but no multi-column tables were detected.",
                })
        else:
            await Actor.push_data(extracted)

        return {
            "url": url,
            "status": "ok",
            "pagesProcessed": extracted["pagesProcessed"],
            "tableCount": extracted["tableCount"],
            "totalDataRows": extracted["totalDataRows"],
            "charged": charged,
            "durationMs": extracted["durationMs"],
        }

    except (SSRFBlockedError, PDFDownloadError, PDFParseError, ValueError) as exc:
        duration_ms = int((time.perf_counter() - started) * 1000)
        error_type = type(exc).__name__
        Actor.log.warning(f"Skipping '{url}' ({error_type}): {exc}")
        await Actor.push_data({
            "requestedUrl": url,
            "status": "error",
            "errorType": error_type,
            "error": str(exc),
            "charged": False,
            "durationMs": duration_ms,
        })
        return {
            "url": url,
            "status": "error",
            "errorType": error_type,
            "error": str(exc),
            "charged": False,
            "durationMs": duration_ms,
        }


async def main() -> None:
    async with Actor:
        started_all = time.perf_counter()
        actor_input = await Actor.get_input() or {}

        raw_urls = actor_input.get("pdfUrls") or []
        if isinstance(raw_urls, str):
            raw_urls = [raw_urls]
        pdf_urls = [u.strip() for u in raw_urls if isinstance(u, str) and u.strip()]

        if not pdf_urls:
            await Actor.fail(status_message="Input 'pdfUrls' must contain at least one public HTTP(S) PDF URL.")
            return

        max_pages = max(1, min(200, int(actor_input.get("maxPagesPerPdf", 25))))
        strategy = str(actor_input.get("tableStrategy", "auto")).lower()
        if strategy not in {"auto", "lines", "text"}:
            strategy = "auto"
        output_mode = str(actor_input.get("outputMode", "per_table")).lower()
        if output_mode not in {"per_table", "per_pdf"}:
            output_mode = "per_table"

        include_csv = bool(actor_input.get("includeCsv", True))
        include_markdown = bool(actor_input.get("includeMarkdown", True))
        include_page_text = bool(actor_input.get("includePageText", False))
        max_mb = max(1, min(50, int(actor_input.get("maxFileSizeMb", 20))))
        max_concurrency = max(1, min(10, int(actor_input.get("maxConcurrency", 3))))

        Actor.log.info(
            f"Starting PDF Table Extractor: urls={len(pdf_urls)}, strategy={strategy}, "
            f"outputMode={output_mode}, maxPages={max_pages}, maxFileSizeMb={max_mb}"
        )

        sem = asyncio.Semaphore(max_concurrency)

        async def _guarded(u: str) -> dict[str, Any]:
            async with sem:
                return await _process_one_pdf(
                    u,
                    max_pages=max_pages,
                    strategy=strategy,
                    output_mode=output_mode,
                    include_csv=include_csv,
                    include_markdown=include_markdown,
                    include_page_text=include_page_text,
                    max_bytes=max_mb * 1024 * 1024,
                )

        results = await asyncio.gather(*(_guarded(u) for u in pdf_urls))

        succeeded = [r for r in results if r["status"] == "ok"]
        failed = [r for r in results if r["status"] != "ok"]
        summary = {
            "totalUrls": len(pdf_urls),
            "pdfsSucceeded": len(succeeded),
            "pdfsFailed": len(failed),
            "totalTablesExtracted": sum(r.get("tableCount", 0) for r in succeeded),
            "totalDataRows": sum(r.get("totalDataRows", 0) for r in succeeded),
            "chargedEvents": sum(1 for r in succeeded if r.get("charged")),
            "durationMs": int((time.perf_counter() - started_all) * 1000),
            "results": results,
        }
        await Actor.set_value("SUMMARY", summary)
        Actor.log.info(
            f"Completed: {summary['pdfsSucceeded']}/{summary['totalUrls']} PDFs ok, "
            f"{summary['totalTablesExtracted']} tables, {summary['totalDataRows']} rows, "
            f"chargedEvents={summary['chargedEvents']} in {summary['durationMs']}ms"
        )
