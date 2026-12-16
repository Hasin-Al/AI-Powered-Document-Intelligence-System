"""Generate a labeled fixture corpus and measure the real OCR/extraction pipeline.

python scripts/evaluate.py --generate-only
python scripts/evaluate.py              # requires a running llama.cpp server
"""

import argparse
import csv
import json
import os
import platform
import statistics
import time
from pathlib import Path

from openpyxl import Workbook
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.pdfgen import canvas

os.environ.setdefault("INDRA_OCR_MODEL_DIR", str(Path("models/indra").resolve()))
os.environ.setdefault("HF_HOME", str(Path("models/huggingface").resolve()))

FIELDS = [
    "invoice_number",
    "invoice_date",
    "supplier_name",
    "customer_name",
    "subtotal",
    "tax",
    "total",
    "currency",
]
LABEL = dict(
    zip(
        FIELDS,
        ["INV-1042", "2026-12-01", "Acme Services", "Northstar Ltd", "100.00", "10.00", "110.00", "USD"],
    )
)
LINES = [
    "INVOICE",
    "Invoice number: INV-1042",
    "Invoice date: 2026-12-01",
    "Supplier name: Acme Services",
    "Customer name: Northstar Ltd",
    "Currency: USD",
    "Description | Quantity | Unit price | Amount",
    "Consulting | 2 | 50.00 | 100.00",
    "Subtotal: 100.00",
    "Tax: 10.00",
    "Total: 110.00",
]


def fixtures(directory: Path):
    directory.mkdir(parents=True, exist_ok=True)
    manifest = []

    def register(name, expected=None, invalid=False):
        manifest.append(
            {"file": name, "expected": LABEL if expected is None else expected, "invalid": invalid}
        )

    pdf = canvas.Canvas(str(directory / "invoice.pdf"))
    for i, line in enumerate(LINES):
        pdf.drawString(50, 780 - i * 24, line)
    pdf.save()
    register("invoice.pdf")
    image = Image.new("RGB", (1400, 1600), "white")
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 28)
    draw = ImageDraw.Draw(image)
    for i, line in enumerate(LINES):
        draw.text((70, 100 + i * 75), line, fill="black", font=font)
    for extension in ["png", "jpg", "tiff"]:
        image.save(directory / f"invoice.{extension}")
        register(f"invoice.{extension}")
    image.save(directory / "scanned.pdf", "PDF", resolution=150)
    register("scanned.pdf")
    image.rotate(3, expand=True, fillcolor="white").filter(ImageFilter.GaussianBlur(0.6)).save(
        directory / "degraded.png"
    )
    register("degraded.png")
    image.save(directory / "multipage.tiff", save_all=True, append_images=[image.copy()])
    register("multipage.tiff")
    book = Workbook()
    sheet = book.active
    sheet.title = "Invoice"
    for key, value in LABEL.items():
        sheet.append([key, value])
    sheet.append(["Description", "Quantity", "Unit price", "Amount"])
    sheet.append(["Consulting", 2, 50, 100])
    book.save(directory / "invoice.xlsx")
    register("invoice.xlsx")
    import xlwt

    legacy = xlwt.Workbook()
    sheet = legacy.add_sheet("Invoice")
    for row, (key, value) in enumerate(LABEL.items()):
        sheet.write(row, 0, key)
        sheet.write(row, 1, value)
    legacy.save(str(directory / "invoice.xls"))
    register("invoice.xls")
    with (directory / "invoice.csv").open("w", newline="") as output:
        writer = csv.writer(output)
        writer.writerows(LABEL.items())
    register("invoice.csv")
    incomplete = canvas.Canvas(str(directory / "missing-fields.pdf"))
    incomplete.drawString(50, 780, "Invoice number: INV-MISSING")
    incomplete.drawString(50, 750, "Supplier name: Example Supplier")
    incomplete.save()
    register(
        "missing-fields.pdf",
        {
            key: {"invoice_number": "INV-MISSING", "supplier_name": "Example Supplier"}.get(key)
            for key in FIELDS
        },
    )
    (directory / "corrupt.pdf").write_bytes(b"corrupted PDF fixture")
    register("corrupt.pdf", {}, True)
    (directory / "labels.json").write_text(json.dumps(manifest, indent=2))
    return manifest


def normalized(value, field):
    if value is None:
        return None
    if field in {"subtotal", "tax", "total"}:
        from decimal import Decimal

        return Decimal(str(value))
    return str(value).strip().casefold()


def benchmark_large_pdf(directory):
    from app.processing import read_pages

    path = directory / "1000-pages.pdf"
    pdf = canvas.Canvas(str(path))
    for number in range(1000):
        pdf.drawString(40, 750, f"Digital PDF throughput fixture page {number + 1}. Supplier: Acme Services.")
        pdf.showPage()
    pdf.save()
    start = time.perf_counter()
    count = sum(1 for page in read_pages(path) if page.text and not page.error)
    elapsed = time.perf_counter() - start
    return {
        "pages": count,
        "seconds": round(elapsed, 3),
        "pages_per_second": round(count / elapsed, 2),
        "scope": "Digital text ingestion only; excludes OCR, LLM extraction, indexing and queue time",
    }


def benchmark_search():
    from uuid import uuid4

    from qdrant_client import models as qm

    from app.schemas import PageData
    from app.search import COLLECTION, hybrid_search, index_document, vector_client

    corpus = [
        (
            "consulting.pdf",
            "Acme Services consulting and software development invoice. Total USD 110.",
            ["software consulting", "development services"],
        ),
        (
            "electricity.pdf",
            "City Power monthly electricity bill for the office. Energy consumption 450 kWh.",
            ["electricity consumption", "office power bill"],
        ),
        (
            "freight.pdf",
            "Harbor Logistics international freight shipping containers and customs clearance.",
            ["shipping containers", "international freight charges"],
        ),
        (
            "supplies.pdf",
            "Paperhouse office stationery invoice: printer paper, pens and notebooks.",
            ["printer paper purchase", "stationery supplies"],
        ),
    ]
    identities, latencies, reciprocal_ranks, hits = [], [], [], 0
    start = time.perf_counter()
    try:
        for filename, text, queries in corpus:
            identifier = str(uuid4())
            identities.append(identifier)
            index_document(identifier, filename, [PageData(number=1, text=text, source="digital")], [])
        indexing = time.perf_counter() - start
        for identifier, (_, _, queries) in zip(identities, corpus):
            for query in queries:
                start = time.perf_counter()
                results = hybrid_search(query, limit=10)
                latencies.append(time.perf_counter() - start)
                ranked = [row["document_id"] for row in results]
                rank = ranked.index(identifier) + 1 if identifier in ranked else 0
                reciprocal_ranks.append(1 / rank if rank else 0)
                hits += bool(rank and rank <= 3)
        return {
            "documents": len(corpus),
            "queries": len(latencies),
            "recall_at_3": hits / len(latencies),
            "mrr": statistics.mean(reciprocal_ranks),
            "mean_seconds": statistics.mean(latencies),
            "p95_seconds": sorted(latencies)[int(0.95 * (len(latencies) - 1))],
            "indexing_seconds": indexing,
            "scope": "Four synthetic topics; dense+BM25 fusion and real MiniLM reranking; local Qdrant",
        }
    finally:
        for identifier in identities:
            vector_client().delete(
                COLLECTION,
                qm.FilterSelector(
                    filter=qm.Filter(
                        must=[qm.FieldCondition(key="document_id", match=qm.MatchValue(value=identifier))]
                    )
                ),
            )


def evaluate(directory, manifest, only=None):
    from app.extraction import extract_invoices, group_pages
    from app.processing import read_pages

    previous = (
        json.loads(Path("docs/evaluation.json").read_text()) if Path("docs/evaluation.json").exists() else {}
    )
    results = [row for row in previous.get("results", []) if row["file"] != only] if only else []
    correct, count = 0, 0
    for entry in manifest:
        if only and entry["file"] != only:
            continue
        start = time.perf_counter()
        row = {"file": entry["file"], "expected_invalid": entry["invalid"]}
        try:
            pages = list(read_pages(directory / entry["file"]))
            row["processing_seconds"] = round(time.perf_counter() - start, 3)
            if any(p.error for p in pages):
                raise ValueError("; ".join(p.error for p in pages if p.error))
            extracted = [invoice for group in group_pages(pages) for invoice in extract_invoices(group)]
            actual = extracted[0].model_dump(mode="json") if extracted else {}
            row["extracted"] = actual
            row["invoice_count"] = len(extracted)
            row["expected_invoice_count"] = 1
            row["fields_correct"] = sum(
                normalized(actual.get(field), field) == normalized(expected, field)
                for field, expected in entry["expected"].items()
            )
            row["field_count"] = len(entry["expected"])
            count += row["field_count"]
            correct += row["fields_correct"]
            row["success"] = bool(extracted) and not entry["invalid"]
        except Exception as exc:
            row["success"] = False
            row["error"] = str(exc)
            if not entry["invalid"]:
                count += len(entry["expected"])
        row["seconds"] = round(time.perf_counter() - start, 3)
        results.append(row)
        print(f"{row['file']}: {'OK' if row['success'] else 'FAILED'} ({row['seconds']}s)", flush=True)
        Path("docs/evaluation.json").write_text(
            json.dumps({"status": "in_progress", "results": results}, indent=2)
        )
    valid = [row for row in results if not row["expected_invalid"]]
    labels = {entry["file"]: entry for entry in manifest}
    correct = sum(row.get("fields_correct", 0) for row in valid)
    count = sum(len(labels[row["file"]]["expected"]) for row in valid)
    success = sum(row["success"] for row in valid)
    report = {
        "status": "complete",
        "dataset": "Synthetic English fixtures, one invoice template plus missing-fields case; not a production benchmark",
        "hardware": platform.platform(),
        "cpu_count": os.cpu_count(),
        "fields_correct": correct,
        "field_count": count,
        "field_accuracy": correct / count if count else 0,
        "valid_documents": len(valid),
        "document_success_rate": success / len(valid),
        "document_failure_rate": 1 - success / len(valid),
        "mean_document_seconds": statistics.mean(row["seconds"] for row in valid),
        "expected_corrupt_rejections": sum(not row["success"] for row in results if row["expected_invalid"]),
        "results": results,
    }
    report["single_invoice_count_accuracy"] = sum(row.get("invoice_count") == 1 for row in valid) / len(valid)
    if only:
        report["evaluation_mode"] = (
            f"Initial full run with {only} retested after a targeted fix; unaffected measurements retained"
        )
        report["initial_summary"] = {
            key: previous[key]
            for key in ("field_accuracy", "document_success_rate", "document_failure_rate")
            if key in previous
        }
    report["large_pdf_ingestion"] = benchmark_large_pdf(directory)
    if "search" in previous:
        report["search"] = previous["search"]
    Path("docs/evaluation.json").write_text(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--generate-only", action="store_true")
    parser.add_argument("--search-only", action="store_true")
    parser.add_argument(
        "--only", help="Retest one fixture and retain other measured cases; records this in the report"
    )
    parser.add_argument(
        "--dataset", type=Path, help="Directory containing files and labels.json; otherwise generate fixtures"
    )
    args = parser.parse_args()
    directory = args.dataset or Path("test-results/fixtures")
    manifest = json.loads((directory / "labels.json").read_text()) if args.dataset else fixtures(directory)
    if args.search_only:
        path = Path("docs/evaluation.json")
        report = json.loads(path.read_text()) if path.exists() else {}
        report["search"] = benchmark_search()
        path.write_text(json.dumps(report, indent=2))
        print(json.dumps(report["search"], indent=2))
    elif not args.generate_only:
        evaluate(directory, manifest, args.only)
