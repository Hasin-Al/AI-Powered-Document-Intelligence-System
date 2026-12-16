"""Exercise the real UI and record the assessment walkthrough (no mocked requests).

Start the Docker application, generate fixtures, then run:
PLAYWRIGHT_BROWSERS_PATH=models/playwright python scripts/walkthrough.py
Uses an installed Chrome by default; set CHROME_PATH for another installation.
"""

import json
import os
import re
import time
from pathlib import Path
from uuid import uuid4

import httpx
from playwright.sync_api import expect, sync_playwright
from pypdf import PdfReader
from reportlab.pdfgen import canvas

from app.config import settings


def run():
    base = os.getenv("APP_URL", "http://127.0.0.1:8000")
    artifacts = Path("test-results/browser")
    artifacts.mkdir(parents=True, exist_ok=True)
    run_id = uuid4().hex[:6].upper()
    invoice_number = f"DEMO-{run_id}"
    pdf_name, csv_name = f"demo-{run_id}.pdf", f"demo-{run_id}.csv"
    pdf = canvas.Canvas(str(artifacts / pdf_name))
    source_text = PdfReader("test-results/fixtures/invoice.pdf").pages[0].extract_text()
    for i, line in enumerate(source_text.replace("INV-1042", invoice_number).splitlines()):
        pdf.drawString(50, 780 - i * 24, line)
    pdf.save()
    (artifacts / csv_name).write_text(
        Path("test-results/fixtures/invoice.csv").read_text().replace("INV-1042", invoice_number)
    )
    errors = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=os.getenv("CHROME_PATH", "/opt/google/chrome/chrome"),
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        context = browser.new_context(
            viewport={"width": 1440, "height": 1000},
            record_video_dir=str(artifacts),
            record_video_size={"width": 1440, "height": 1000},
        )
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(base)
        page.get_by_label("Workspace key").fill(settings().api_key)
        page.get_by_role("button", name="Open workspace").click()
        expect(page.get_by_role("heading", name="Clarity, on record.")).to_be_visible()
        page.wait_for_timeout(1500)
        page.get_by_label("Upload documents").set_input_files(
            [str(artifacts / pdf_name), str(artifacts / csv_name)]
        )
        with httpx.Client(base_url=base, headers={"X-API-Key": settings().api_key}) as client:
            deadline = time.monotonic() + 600
            while time.monotonic() < deadline:
                documents = client.get("/api/documents").json()["items"]
                selected = [doc for doc in documents if doc["filename"] in {pdf_name, csv_name}]
                if len(selected) >= 2 and all(
                    doc["status"] not in {"queued", "processing", "extracting"} for doc in selected
                ):
                    break
                page.wait_for_timeout(2000)
            else:
                raise RuntimeError("Processing did not finish within ten minutes")
            assert all(doc["status"] in {"review", "completed"} for doc in selected), selected
            ids = {doc["filename"]: doc["id"] for doc in selected}
        page.wait_for_timeout(4500)
        page.screenshot(path=str(artifacts / "documents.png"), full_page=True)
        page.get_by_role("button", name=f"Review {pdf_name}", exact=True).click()
        expect(page.get_by_role("heading", name=invoice_number, exact=True)).to_be_visible(timeout=15000)
        version = int(page.get_by_text(re.compile(r"INVOICE / VERSION \d+")).inner_text().split()[-1])
        page.get_by_text("Edit extracted fields and line items", exact=True).click()
        editor = page.get_by_label("Invoice JSON")
        data = json.loads(editor.input_value())
        data["customer_name"] = "Northstar Limited"
        editor.fill(json.dumps(data, indent=2))
        page.get_by_label("Reason for correction").fill("Walkthrough: demonstrate a manual correction")
        page.get_by_role("button", name="Save correction").click()
        expect(page.get_by_text(f"INVOICE / VERSION {version + 1}")).to_be_visible(timeout=15000)
        page.wait_for_timeout(1800)
        page.screenshot(path=str(artifacts / "review.png"), full_page=True)
        page.get_by_role("button", name="Search", exact=True).first.click()
        page.get_by_label("Search documents").fill("consulting services")
        page.get_by_role("button", name="Search", exact=True).last.click()
        expect(page.locator(".result").first).to_be_visible(timeout=20000)
        page.wait_for_timeout(1800)
        page.get_by_role("button", name="Cross-check", exact=True).click()
        page.get_by_label("First document").select_option(ids[pdf_name])
        page.get_by_label("Compare with").select_option(ids[csv_name])
        page.get_by_role("button", name="Compare records").click()
        expect(page.get_by_text("mismatch", exact=True)).to_be_visible(timeout=10000)
        page.wait_for_timeout(1800)
        page.get_by_role("button", name="Documents", exact=False).first.click()
        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(500)
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        page.screenshot(path=str(artifacts / "mobile.png"), full_page=True)
        video = page.video
        context.close()
        video.save_as("docs/walkthrough.webm")
        browser.close()
    if errors:
        raise AssertionError(errors)
    (artifacts / "results.json").write_text(
        json.dumps(
            {
                "passed": True,
                "checks": [
                    "login",
                    "multi-upload",
                    "processing",
                    "source review",
                    "correction",
                    "search",
                    "cross-check",
                    "mobile overflow",
                    "no browser exceptions",
                ],
            },
            indent=2,
        )
    )
    print("Browser walkthrough passed; video: docs/walkthrough.webm")


if __name__ == "__main__":
    run()
