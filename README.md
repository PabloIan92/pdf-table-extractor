# PDF Table Extractor to JSON, CSV & Markdown

Stop fighting broken copy-paste formatting or slow headless browsers to pull tables out of PDFs. This browserless Apify Actor uses native **MuPDF (PyMuPDF)** to extract structured tables from public PDF URLs into normalized **JSON records**, **RFC-4180 CSV**, and **LLM-ready Markdown** in under 60 seconds, with page numbers and bounding boxes included.

Built for **data engineers, finance/revops teams, n8n/Make automation developers, and AI/RAG pipelines**.

[Run on Apify Store](https://apify.com/pabloian92/pdf-table-extractor) | [GitHub Source](https://github.com/PabloIan92/pdf-table-extractor)

## Quickstart (Copy-Paste in <60 Seconds)

Trigger a synchronous run via the Apify REST API (or click **Try for free** on the [Apify Actor page](https://apify.com/pabloian92/pdf-table-extractor)):

```bash
curl -X POST "https://api.apify.com/v2/acts/pabloian92~pdf-table-extractor/run-sync-get-dataset-items?token=YOUR_APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "pdfUrls": [
      "https://raw.githubusercontent.com/PabloIan92/pdf-table-extractor/main/examples/sample-quarterly-financials.pdf"
    ],
    "tableStrategy": "auto",
    "outputMode": "per_table",
    "maxPagesPerPdf": 25,
    "includeCsv": true,
    "includeMarkdown": true
  }'
```

Or run via the Apify CLI:

```bash
apify call pabloian92/pdf-table-extractor --input='{"pdfUrls":["https://raw.githubusercontent.com/PabloIan92/pdf-table-extractor/main/examples/sample-quarterly-financials.pdf"]}'
```

## Key Capabilities

- **Browserless MuPDF engine:** Parses multi-page text-based PDFs natively in C without Chromium startup overhead, keeping memory and run times low.
- **3 table detection strategies (`auto`, `lines`, `text`):** Detects bordered/ruled tables first and automatically falls back to text-aligned column extraction on borderless layouts.
- **3 structured outputs per table:**
  - `records`: Array of `{column: value}` JSON objects ready for SQL, Airtable, Google Sheets, or n8n.
  - `csv`: RFC-4180 compliant CSV string.
  - `markdown`: Clean Markdown table ready for LLM prompts and RAG vector ingestion.
- **Verified extraction core:** Covered by 13 automated unit tests (`pytest`) validating table parsing, strategy fallback, CSV/Markdown rendering, and SSRF guards.
- **Measured memory (10 PDFs x 5 pages, ~255 KB each):** isolated recycled worker ends at 127 MB RSS vs 263 MB in-process, with the same runtime (~74 s vs 71 s).
- **Run-level `SUMMARY` KPI report:** Writes `pdfsSucceeded`, `pdfsFailed`, `totalTablesExtracted`, `totalDataRows`, `chargedEvents`, and `durationMs` to the default Key-Value Store under `SUMMARY`.

## Sample Output (`outputMode: "per_table"`)

Real output structure returned for the bundled sample quarterly financials PDF:

```json
{
  "requestedUrl": "https://raw.githubusercontent.com/PabloIan92/pdf-table-extractor/main/examples/sample-quarterly-financials.pdf",
  "sourceUrl": "https://raw.githubusercontent.com/PabloIan92/pdf-table-extractor/main/examples/sample-quarterly-financials.pdf",
  "status": "ok",
  "pdfTitle": "Acme Cloud - FY2026 Quarterly Financials & Plan Matrix",
  "pageCount": 2,
  "pagesProcessed": 2,
  "tableCountInPdf": 2,
  "tableIndex": 1,
  "pageNumber": 1,
  "tableIndexOnPage": 1,
  "detectionStrategy": "lines",
  "rowCount": 4,
  "colCount": 5,
  "bbox": [50.0, 110.0, 555.0, 240.0],
  "headers": ["Quarter", "Revenue (USD)", "Gross Margin", "Active Customers", "Net Retention"],
  "records": [
    {
      "Quarter": "Q1 2026",
      "Revenue (USD)": "$1,240,500",
      "Gross Margin": "81.4%",
      "Active Customers": "412",
      "Net Retention": "114%"
    }
  ],
  "csv": "Quarter,Revenue (USD),Gross Margin,Active Customers,Net Retention\nQ1 2026,\"$1,240,500\",81.4%,412,114%\n...",
  "markdown": "| Quarter | Revenue (USD) | Gross Margin | Active Customers | Net Retention |\n| --- | --- | --- | --- | --- |\n| Q1 2026 | $1,240,500 | 81.4% | 412 | 114% |"
}
```

## Transparent Pay-Per-Event Pricing & ROI

| Event | Price (USD) | Effective Rate | When Charged |
| :--- | :---: | :---: | :--- |
| `pdf-processed` | **$0.01** | $10 per 1,000 PDFs | Once per PDF successfully downloaded and parsed |
| `apify-actor-start` | **$0.00005** | One-time per run | Actor run initialization |

- **Manual vs. Automated ROI:** Manually re-keying or cleaning tables from 50 supplier price sheets or quarterly PDFs takes hours of analyst time. Automated extraction runs in seconds for **$0.50** total (`50 x $0.01`).
- **Apify Free Tier:** Apify's free tier ($5/month platform credit) covers up to **490+ PDFs per month** at $0.01/PDF.
- **Zero-charge guarantee on failures:** Unreachable URLs, 404s, non-PDF responses, encrypted PDFs, oversized files, and SSRF-blocked hosts are never billed.

## Security, Zero-Credentials & Privacy

- **Zero-credentials & read-only:** Requires no target logins, cookies, or API keys. Fetches only publicly accessible HTTP(S) PDF URLs.
- **Strict SSRF protection:** Validates DNS resolution on every request and redirect hop, blocking loopback addresses, RFC1918 private networks, CGNAT ranges, link-local addresses, and cloud metadata endpoints.
- **Stateless & no data stored externally:** Runs inside your isolated Apify container with streaming file-size caps (20 MB default via `maxFileSizeMb`). Output is written only to your own Apify Dataset and Key-Value Store.

## Input Parameters

| Parameter | Type | Default | Description |
| :--- | :--- | :---: | :--- |
| `pdfUrls` | `string[]` | required | List of public HTTP(S) PDF URLs to process |
| `tableStrategy` | `string` | `"auto"` | Table detection mode: `auto`, `lines`, or `text` |
| `outputMode` | `string` | `"per_table"` | Emit one dataset item per table (`per_table`) or per PDF (`per_pdf`) |
| `maxPagesPerPdf` | `integer` | `25` | Maximum pages to scan per PDF |
| `includeCsv` | `boolean` | `true` | Include RFC-4180 CSV string per table |
| `includeMarkdown` | `boolean` | `true` | Include LLM-ready Markdown table per table |
| `includePageText` | `boolean` | `false` | Include raw extracted text per page |
| `maxFileSizeMb` | `integer` | `20` | Streaming download size cap in MB |
| `maxConcurrency` | `integer` | `3` | Concurrent PDF download/parse workers |

## FAQ & Limitations

### Does this Actor work on scanned image-only PDFs?
No. It extracts tables from PDFs with an embedded text layer using native MuPDF vector/text geometry. Scanned image-only PDFs require an OCR pass before table extraction.

### What happens if a URL times out, returns 404, or exceeds the 20 MB size cap?
The Actor logs the failure reason in the dataset/summary without crashing the batch and charges **$0** for that URL (`pdf-processed` fires only on successful parses).

### Can I pass authenticated or internal intranet PDF links?
No. By design, the Actor is read-only for public HTTP(S) URLs and blocks private networks, loopback hosts, and cloud metadata endpoints to prevent SSRF abuse. For private files, generate a short-lived signed HTTPS URL (such as an S3 or GCS pre-signed URL) before passing it in `pdfUrls`.
