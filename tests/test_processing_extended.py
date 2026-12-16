import os

import pytest
from PIL import Image
from reportlab.pdfgen import canvas


def test_legacy_xls(tmp_path):
    import xlwt

    from app.processing import read_pages

    book = xlwt.Workbook()
    book.add_sheet("Invoice").write(0, 0, "INV-LEGACY")
    path = tmp_path / "legacy.xls"
    book.save(str(path))
    assert "INV-LEGACY" in next(read_pages(path)).text


def test_encrypted_pdf_rejected(tmp_path):
    from pypdf import PdfWriter

    from app.processing import read_pages

    path = tmp_path / "locked.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.encrypt("secret")
    writer.write(path)
    with pytest.raises(ValueError, match="Encrypted"):
        list(read_pages(path))


def test_pdf_checkpoint_skips_finished_pages(tmp_path):
    from app.processing import read_pages

    path = tmp_path / "batch.pdf"
    pdf = canvas.Canvas(str(path))
    for i in range(3):
        pdf.drawString(40, 700, f"Invoice number: INV-{i} Supplier: Acme Total: 110 USD")
        pdf.showPage()
    pdf.save()
    assert [page.number for page in read_pages(path, skip={1, 2})] == [3]


def test_tiff_frame_failure_does_not_drop_other_pages(tmp_path, monkeypatch):
    from app import processing
    from app.schemas import PageData

    path = tmp_path / "frames.tiff"
    image = Image.new("RGB", (20, 20), "white")
    image.save(path, save_all=True, append_images=[image.copy()])

    def recognize(image, number):
        if number == 1:
            raise ValueError("unreadable frame")
        return PageData(number=number, text="Second invoice", source="ocr")

    monkeypatch.setattr(processing, "recognize", recognize)
    pages = list(processing.read_pages(path))
    assert pages[0].error == "unreadable frame"
    assert pages[1].text == "Second invoice"


def test_spreadsheet_continuation_preserves_header_and_is_flagged(tmp_path):
    from app.processing import read_pages

    path = tmp_path / "large.csv"
    path.write_text("invoice_number,supplier,total\n" + "\n".join(f"INV-{i},Acme,110" for i in range(150)))
    pages = list(read_pages(path))
    assert len(pages) == 2
    assert "invoice_number" in pages[1].text
    assert "CONTINUATION" in pages[1].text


def test_excel_native_dates_remain_readable(tmp_path):
    from datetime import datetime

    from openpyxl import Workbook

    from app.extraction import extract_invoices
    from app.processing import read_pages

    path = tmp_path / "dates.xlsx"
    book = Workbook()
    book.active.append(["invoice_number", "INV-DATE"])
    book.active.append(["invoice_date", datetime(2026, 12, 1)])
    book.active.append(["total", 110])
    book.save(path)
    result = extract_invoices(list(read_pages(path)))[0]
    assert str(result.invoice_date) == "2026-12-01"


@pytest.mark.integration
@pytest.mark.skipif(
    not os.getenv("RUN_MODEL_TESTS"), reason="Set RUN_MODEL_TESTS=1 for actual Indra inference"
)
def test_actual_indra_reads_invoice_image(tmp_path):
    from app.processing import read_pages
    from scripts.evaluate import fixtures

    fixtures(tmp_path)
    page = next(read_pages(tmp_path / "invoice.png"))
    assert not page.error, page.error
    assert "1042" in page.text
    assert "110" in page.text
