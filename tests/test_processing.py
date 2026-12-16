import pytest
from openpyxl import Workbook
from reportlab.pdfgen import canvas


def test_digital_pdf_preserves_page_numbers(tmp_path):
    from app.processing import read_pages

    path = tmp_path / "invoice.pdf"
    pdf = canvas.Canvas(str(path))
    for n in range(2):
        pdf.drawString(40, 750, f"Invoice number: INV-{n} Supplier: Acme Total: 110.00 USD")
        pdf.showPage()
    pdf.save()
    pages = list(read_pages(path))
    assert [p.number for p in pages] == [1, 2]
    assert "INV-1" in pages[1].text
    assert pages[0].source == "digital"


def test_spreadsheet_keeps_sheets_and_cell_references(tmp_path):
    from app.processing import read_pages

    path = tmp_path / "book.xlsx"
    book = Workbook()
    book.active.append(["invoice_number", "total", "currency"])
    book.active.append(["INV-42", 110, "USD"])
    book.create_sheet("Second").append(["Supplier", "Acme"])
    book.save(path)
    pages = list(read_pages(path))
    assert len(pages) == 2
    assert "INV-42" in pages[0].text
    assert pages[0].evidence[0]["cell"] == "A1"
    assert pages[1].sheet == "Second"


def test_csv_bom_and_quoted_commas(tmp_path):
    from app.processing import read_pages

    path = tmp_path / "invoice.csv"
    path.write_text('\ufeffsupplier,total\n"Acme, Inc",110.25\n')
    page = next(read_pages(path))
    assert "Acme, Inc" in page.text


def test_corrupt_pdf_fails(tmp_path):
    from app.processing import read_pages

    path = tmp_path / "bad.pdf"
    path.write_bytes(b"not a pdf")
    with pytest.raises(ValueError, match="read"):
        list(read_pages(path))
