"""Unit & security test suite for PDF Table Extractor."""

from __future__ import annotations

import asyncio
import csv
import io
import socket
import unittest

import httpx
import pymupdf

from src.extractor import PDFParseError, extract_tables_from_pdf, extract_tables_isolated
from src.ssrf import PDFDownloadError, SSRFBlockedError, _pin_request, is_ip_public, safe_fetch_pdf, validate_public_url


def _make_ruled_pdf(pages: int = 2) -> bytes:
    doc = pymupdf.open()
    doc.set_metadata({"title": "Test Financial Report", "author": "QA Suite"})
    for p_num in range(1, pages + 1):
        page = doc.new_page(width=612, height=792)
        page.insert_text((50, 50), f"Summary Page {p_num}", fontsize=14)
        rows = [
            ["SKU", "Product", "Price", "Units"],
            [f"A-{p_num}01", "Widget Pro", "$19.99", "120"],
            [f"A-{p_num}02", "Cable Kit", "$9.50", "340"],
        ]
        ox, oy, rh = 50.0, 90.0, 24.0
        cw = [90.0, 150.0, 90.0, 80.0]
        tw, th = sum(cw), rh * len(rows)
        for r in range(len(rows) + 1):
            page.draw_line((ox, oy + r * rh), (ox + tw, oy + r * rh), width=0.8)
        x = ox
        for w in cw:
            page.draw_line((x, oy), (x, oy + th), width=0.8)
            x += w
        page.draw_line((ox + tw, oy), (ox + tw, oy + th), width=0.8)
        for r_idx, row in enumerate(rows):
            xc = ox
            for c_idx, cell in enumerate(row):
                page.insert_text((xc + 5, oy + r_idx * rh + 16), cell, fontsize=10)
                xc += cw[c_idx]
    data = doc.tobytes()
    doc.close()
    return data


def _make_borderless_pdf() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    rows = [
        ("Region", "Revenue", "Growth"),
        ("North America", "$450,000", "+18%"),
        ("Europe", "$310,000", "+12%"),
        ("LATAM", "$145,000", "+29%"),
    ]
    xs = [60, 230, 380]
    y = 100
    for row in rows:
        for x, val in zip(xs, row):
            page.insert_text((x, y), val, fontsize=11)
        y += 22
    data = doc.tobytes()
    doc.close()
    return data


class TestExtractor(unittest.TestCase):
    def test_extracts_ruled_tables_json_csv_markdown(self) -> None:
        pdf_bytes = _make_ruled_pdf(pages=2)
        res = extract_tables_from_pdf(
            pdf_bytes,
            source_url="https://example.com/report.pdf",
            max_pages=10,
            strategy="auto",
            include_csv=True,
            include_markdown=True,
            include_page_text=True,
        )
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["pageCount"], 2)
        self.assertEqual(res["tableCount"], 2)
        self.assertEqual(res["totalDataRows"], 4)
        self.assertEqual(res["metadata"]["title"], "Test Financial Report")
        t1 = res["tables"][0]
        self.assertEqual(t1["headers"], ["SKU", "Product", "Price", "Units"])
        self.assertEqual(t1["records"][0]["SKU"], "A-101")
        self.assertEqual(t1["records"][1]["Price"], "$9.50")

        parsed_csv = list(csv.reader(io.StringIO(t1["csv"])))
        self.assertEqual(parsed_csv[0], ["SKU", "Product", "Price", "Units"])
        self.assertEqual(len(parsed_csv), 3)
        self.assertIn("| SKU | Product | Price | Units |", t1["markdown"])
        self.assertEqual(len(res["pagesText"]), 2)

    def test_respects_max_pages_limit(self) -> None:
        pdf_bytes = _make_ruled_pdf(pages=3)
        res = extract_tables_from_pdf(pdf_bytes, max_pages=1)
        self.assertEqual(res["pageCount"], 3)
        self.assertEqual(res["pagesProcessed"], 1)
        self.assertTrue(res["truncatedPages"])
        self.assertEqual(res["tableCount"], 1)

    def test_borderless_table_auto_fallback(self) -> None:
        pdf_bytes = _make_borderless_pdf()
        res = extract_tables_from_pdf(pdf_bytes, strategy="auto")
        self.assertGreaterEqual(res["tableCount"], 1)
        t0 = res["tables"][0]
        self.assertIn(t0["detectionStrategy"], {"lines", "text"})
        self.assertEqual(t0["headers"], ["Region", "Revenue", "Growth"])
        self.assertEqual(t0["records"][2]["Region"], "LATAM")
        self.assertEqual(t0["records"][2]["Growth"], "+29%")

        res_text = extract_tables_from_pdf(pdf_bytes, strategy="text")
        self.assertGreaterEqual(res_text["tableCount"], 1)
        self.assertEqual(res_text["tables"][0]["detectionStrategy"], "text")

    def test_rejects_non_pdf_bytes(self) -> None:
        with self.assertRaises(PDFParseError):
            extract_tables_from_pdf(b"<html><body>not a pdf</body></html>")


class TestSSRFAndDownload(unittest.TestCase):
    def test_blocks_private_and_special_ips(self) -> None:
        blocked = [
            "127.0.0.1",
            "10.0.0.1",
            "172.16.5.10",
            "192.168.1.1",
            "100.64.0.5",
            "169.254.169.254",
            "::1",
            "fc00::1",
            "fe80::1",
            "::ffff:127.0.0.1",
        ]
        for ip in blocked:
            self.assertFalse(is_ip_public(ip), f"Expected {ip} to be blocked")
        self.assertTrue(is_ip_public("93.184.216.34"))
        self.assertTrue(is_ip_public("1.1.1.1"))

    def test_blocks_bad_schemes_and_internal_hosts(self) -> None:
        for bad_url in [
            "file:///etc/passwd",
            "ftp://example.com/a.pdf",
            "http://localhost/secret.pdf",
            "http://169.254.169.254/latest/meta-data/",
            "http://user:pass@example.com/a.pdf",
            "https://metadata.google.internal/computeMetadata/v1/",
        ]:
            with self.assertRaises(SSRFBlockedError, msg=f"Should block {bad_url}"):
                validate_public_url(bad_url)

    def test_blocks_redirect_to_private_ip(self) -> None:
        def fake_resolver(host, port, **kwargs):
            if host == "public.example":
                return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]
            if host == "internal.example":
                return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.8", port))]
            raise OSError("unknown host")

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(302, headers={"Location": "http://internal.example/secret.pdf"})

        transport = httpx.MockTransport(handler)
        with self.assertRaises(SSRFBlockedError):
            asyncio.run(
                safe_fetch_pdf(
                    "https://public.example/redirect.pdf",
                    resolver=fake_resolver,
                    transport=transport,
                )
            )

    def test_enforces_max_file_size_and_pdf_magic(self) -> None:
        pdf_bytes = _make_ruled_pdf(pages=1)

        def fake_resolver(host, port, **kwargs):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

        # Oversized stream rejected
        oversized_transport = httpx.MockTransport(lambda req: httpx.Response(200, content=pdf_bytes))
        with self.assertRaises(PDFDownloadError):
            asyncio.run(
                safe_fetch_pdf(
                    "https://public.example/big.pdf",
                    max_bytes=100,
                    resolver=fake_resolver,
                    transport=oversized_transport,
                )
            )

        # Non-PDF HTML rejected
        html_transport = httpx.MockTransport(
            lambda req: httpx.Response(200, headers={"content-type": "text/html"}, content=b"<html>nope</html>")
        )
        with self.assertRaises(PDFDownloadError):
            asyncio.run(
                safe_fetch_pdf(
                    "https://public.example/not-a-pdf",
                    resolver=fake_resolver,
                    transport=html_transport,
                )
            )

        # Valid PDF succeeds
        ok_transport = httpx.MockTransport(
            lambda req: httpx.Response(200, headers={"content-type": "application/pdf"}, content=pdf_bytes)
        )
        dl = asyncio.run(
            safe_fetch_pdf(
                "https://public.example/valid.pdf",
                max_bytes=5_000_000,
                resolver=fake_resolver,
                transport=ok_transport,
            )
        )
        self.assertEqual(dl.status_code, 200)
        self.assertTrue(dl.content.startswith(b"%PDF-"))


class IsolationAndPinningTests(unittest.TestCase):
    def test_isolated_extraction_matches_in_process(self) -> None:
        pdf = _make_ruled_pdf(pages=2)
        direct = extract_tables_from_pdf(pdf, source_url="x")
        isolated = extract_tables_isolated(pdf, source_url="x")
        self.assertEqual(direct, isolated)

    def test_isolated_extraction_propagates_parse_errors(self) -> None:
        with self.assertRaises(PDFParseError):
            extract_tables_isolated(b"not a pdf")

    def test_pin_request_uses_validated_ip_and_keeps_host(self) -> None:
        url, headers, ext = _pin_request("https://example.com/a.pdf", ["93.184.216.34"])
        self.assertEqual(url, "https://93.184.216.34/a.pdf")
        self.assertEqual(headers, {"Host": "example.com"})
        self.assertEqual(ext, {"sni_hostname": "example.com"})

    def test_pin_request_ipv6_and_custom_port(self) -> None:
        url, headers, _ = _pin_request("http://example.com:8080/x", ["2606:2800:220:1::1"])
        self.assertEqual(url, "http://[2606:2800:220:1::1]:8080/x")
        self.assertEqual(headers, {"Host": "example.com:8080"})

    def test_fetch_connects_to_pinned_ip(self) -> None:
        seen = {}

        def handler(req: httpx.Request) -> httpx.Response:
            seen["host"] = req.url.host
            seen["header"] = req.headers["host"]
            return httpx.Response(200, content=_make_ruled_pdf(1))

        def resolver(host, port, **kw):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

        res = asyncio.run(safe_fetch_pdf("https://example.com/r.pdf", resolver=resolver,
                                         transport=httpx.MockTransport(handler)))
        self.assertEqual(seen["host"], "93.184.216.34")
        self.assertEqual(seen["header"], "example.com")
        self.assertEqual(res.final_url, "https://example.com/r.pdf")


if __name__ == "__main__":
    unittest.main()
