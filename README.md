# PDF Table Extractor to JSON, CSV & Markdown

Fast, browserless Apify Actor powered by **MuPDF (C-backed PyMuPDF)** that downloads publicly accessible PDFs and extracts structured tables into **normalized JSON records**, **RFC-4180 CSV**, and **LLM-ready Markdown** — complete with page numbers, bounding boxes, and document metadata.

Built for **operations teams, finance/revops analysts, data engineers, n8n/Make automation workflows, and AI/RAG pipelines** that need clean tabular data out of financial reports, invoices, price sheets, catalogs, and public government PDFs without spinning up slow headless browsers.

---

## Key Features

- **Ultra-fast & browserless:** Native MuPDF table detection processes multi-page PDFs in milliseconds with minimal compute usage.
- **Dual detection engine (`auto`, `lines`, `text`):** Detects bordered/ruled tables first and automatically falls back to text-aligned column extraction on borderless pages.
- **3 structured outputs per table:**
  - `records`: Array of `{column: value}` JSON objects ready for spreadsheets, SQL, Airtable, or n8n.
  - `csv`: Valid RFC-4180 CSV string.
  - `markdown`: Clean Markdown table ready for LLM prompts and RAG ingestion.
- **Zero charge on failures (Pay-Per-Event):** Charged `$0.01` (`pdf-processed`) **only** when a PDF is downloaded and parsed successfully. Failed URLs, 404s, non-PDFs, oversized files, or blocked hosts cost `$0`.
- **Hardened security:** Strict SSRF protection validates DNS on every redirect hop and blocks all private, loopback, link-local, CGNAT, and cloud metadata IPs. Streaming size caps protect against memory bombs.

---

## Input Example

```json
{
  "pdfUrls": [
    "https://raw.githubusercontent.com/PabloIan92/pdf-table-extractor/main/examples/sample-quarterly-financials.pdf",
    "https://raw.githubusercontent.com/jsvine/pdfplumber/stable/examples/pdfs/background-checks.pdf"
  ],
  "tableStrategy": "auto",
  "outputMode": "per_table",
  "maxPagesPerPdf": 25,
  "includeCsv": true,
  "includeMarkdown": true,
  "includePageText": false,
  "maxFileSizeMb": 20,
  "maxConcurrency": 3
}
```

---

## Output Example (`outputMode: "per_table"`)

```json
{
  "requestedUrl": "https://raw.githubusercontent.com/PabloIan92/pdf-table-extractor/main/examples/sample-quarterly-financials.pdf",
  "sourceUrl": "https://raw.githubusercontent.com/PabloIan92/pdf-table-extractor/main/examples/sample-quarterly-financials.pdf",
  "status": "ok",
  "pdfTitle": "Acme Cloud — FY2026 Quarterly Financials & Plan Matrix",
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

A run-level KPI summary (`pdfsSucceeded`, `pdfsFailed`, `totalTablesExtracted`, `totalDataRows`, `chargedEvents`, `durationMs`) is also written to the Key-Value Store under record **`SUMMARY`**.

---

## Pricing (Pay-Per-Event)

| Event | Price (USD) | When Charged |
| :--- | :---: | :--- |
| `pdf-processed` | **$0.01** | Once per PDF successfully downloaded and parsed |
| `apify-actor-start` | $0.00005 | Once per Actor run start |

> **Fair billing guarantee:** Unreachable URLs, non-PDF files, encrypted PDFs, oversized documents, and SSRF-blocked addresses are never billed.

---

## Use Cases

- **Financial & Accounting Ops:** Convert public quarterly earnings, vendor rate cards, and invoice PDFs directly into CSV/JSON for Google Sheets, Excel, or ERP import.
- **AI Agents & RAG Pipelines:** Feed clean Markdown tables from technical datasheets and regulatory PDFs into LLMs without garbled text columns.
- **n8n / Make / Zapier Automations:** Trigger extraction via Apify API whenever a new public report or supplier price list is published.
- **Compliance & Research:** Batch-extract tables from government bulletins, public tenders, and statistical disclosures.

---

## Scope & Compliance

- Processes **publicly accessible HTTP(S) PDF URLs** only.
- Does not bypass authentication, paywalls, or access controls.
- Scanned image-only PDFs without an embedded text layer require OCR prior to extraction.
