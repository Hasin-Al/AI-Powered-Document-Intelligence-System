"""Task 1: bounded, streaming readers; failed pages remain visible."""

import csv
import io
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile

import httpx
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from PIL import Image, ImageOps, ImageSequence
from pypdf import PdfReader

from app.config import settings
from app.schemas import PageData

EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".xlsx", ".xls", ".csv"}
Image.MAX_IMAGE_PIXELS = 40_000_000


def recognize(image: Image.Image, number: int) -> PageData:
    if image.width * image.height > Image.MAX_IMAGE_PIXELS:
        raise ValueError("Image exceeds the 40 megapixel limit")
    if not settings().ocr_url:
        from app.ocr import recognize_local

        return recognize_local(image, number)
    content = io.BytesIO()
    ImageOps.exif_transpose(image).convert("RGB").save(content, format="PNG")
    response = httpx.post(
        f"{settings().ocr_url.rstrip('/')}/recognize",
        params={"number": number},
        headers={"X-API-Key": settings().api_key},
        files={"image": ("page.png", content.getvalue(), "image/png")},
        timeout=settings().ocr_timeout,
    )
    response.raise_for_status()
    page = PageData.model_validate(response.json())
    if page.number != number or page.source != "ocr":
        raise ValueError("OCR service returned an unexpected page")
    return page


def spreadsheet_pages(path: Path):
    """Chunk sheets without dropping rows; retain original row/cell addresses."""
    suffix = path.suffix.lower()
    handle = None
    book = None
    try:
        if suffix == ".xlsx":
            with ZipFile(path) as archive:
                if sum(item.file_size for item in archive.infolist()) > 256 * 1024 * 1024:
                    raise ValueError("Spreadsheet expands beyond 256 MB")
            book = load_workbook(path, read_only=True, data_only=False)
            sheets = ((sheet.title, sheet.iter_rows(values_only=True)) for sheet in book)
        elif suffix == ".xls":
            import xlrd

            book = xlrd.open_workbook(path, on_demand=True)

            def legacy_rows(sheet):
                for number in range(sheet.nrows):
                    yield [
                        xlrd.xldate_as_datetime(cell.value, book.datemode)
                        if cell.ctype == xlrd.XL_CELL_DATE
                        else cell.value
                        for cell in sheet.row(number)
                    ]

            sheets = ((sheet.name, legacy_rows(sheet)) for sheet in book.sheets())
        else:
            handle = path.open(encoding="utf-8-sig", newline="")
            sample = handle.read(8192)
            handle.seek(0)
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            except csv.Error:
                dialect = csv.excel
            sheets = [(path.stem, csv.reader(handle, dialect))]
        number = 0
        for name, rows in sheets:
            lines, evidence, size = [], [], 0
            context_lines, context_cells = [], []
            for row_number, row in enumerate(rows, 1):
                if row_number > settings().max_sheet_rows:
                    raise ValueError("Sheet exceeds configured row limit")
                cells = [
                    {
                        "cell": f"{get_column_letter(i)}{row_number}",
                        "text": value.isoformat() if isinstance(value, datetime) else str(value),
                        "sheet": name,
                    }
                    for i, value in enumerate(row, 1)
                    if value is not None and str(value).strip()
                ]
                if not cells:
                    continue
                line = " | ".join(f"{cell['cell']}: {cell['text']}" for cell in cells)
                if row_number <= 12:
                    context_lines.append(line)
                    context_cells.extend(cells)
                if len(line) > settings().max_page_chars:
                    raise ValueError(f"Row {row_number} exceeds extraction size limit")
                if lines and (size + len(line) > settings().max_page_chars or len(lines) >= 100):
                    number += 1
                    yield PageData(
                        number=number,
                        text="\n".join(lines),
                        source="spreadsheet",
                        sheet=name,
                        evidence=evidence,
                    )
                    prefix = (
                        "CONTINUATION — repeated sheet context (do not extract these rows again):\n"
                        + "\n".join(context_lines)
                        + "\nNEW ROWS:"
                    )
                    lines, evidence, size = [prefix], list(context_cells), len(prefix)
                lines.append(line)
                evidence.extend(cells)
                size += len(line) + 1
            if lines:
                number += 1
                yield PageData(
                    number=number, text="\n".join(lines), source="spreadsheet", sheet=name, evidence=evidence
                )
    finally:
        if handle:
            handle.close()
        if book and suffix == ".xlsx":
            book.close()
        if book and suffix == ".xls":
            book.release_resources()


def read_pages(path: Path, skip: set[int] | None = None):
    skip = skip or set()
    suffix = path.suffix.lower()
    if suffix not in EXTENSIONS:
        raise ValueError("Unsupported file type")
    try:
        if suffix in {".xlsx", ".xls", ".csv"}:
            for page in spreadsheet_pages(path):
                if page.number > settings().max_pages:
                    raise ValueError("Document exceeds configured page limit")
                if page.number not in skip:
                    yield page
            return
        if suffix == ".pdf":
            import pypdfium2 as pdfium

            reader = PdfReader(path)
            if reader.is_encrypted:
                raise ValueError("Encrypted PDFs are not supported; upload an unlocked copy")
            if len(reader.pages) > settings().max_pages:
                raise ValueError("Document exceeds configured page limit")
            renderer = None
            try:
                for number, page in enumerate(reader.pages, 1):
                    if number in skip:
                        continue
                    try:
                        text = page.extract_text() or ""
                        resources = page.get("/Resources", {})
                        resources = resources.get_object() if hasattr(resources, "get_object") else resources
                        # Mixed pages are rendered to avoid losing text embedded in images.
                        has_images = bool(resources.get("/XObject"))
                        if len(text.strip()) >= 30 and not has_images:
                            yield PageData(number=number, text=text, source="digital")
                        else:
                            renderer = renderer or pdfium.PdfDocument(str(path))
                            rendered_page = renderer[number - 1]
                            if (
                                rendered_page.get_width() * rendered_page.get_height() * (200 / 72) ** 2
                                > 40_000_000
                            ):
                                raise ValueError("PDF page exceeds render pixel limit")
                            bitmap = rendered_page.render(scale=200 / 72)
                            try:
                                yield recognize(bitmap.to_pil(), number)
                            finally:
                                bitmap.close()
                                rendered_page.close()
                    except Exception as exc:
                        yield PageData(number=number, source="error", error=str(exc)[:500])
            finally:
                if renderer:
                    renderer.close()
        else:
            with Image.open(path) as image:
                if getattr(image, "n_frames", 1) > settings().max_pages:
                    raise ValueError("Image exceeds frame limit")
                for number, frame in enumerate(ImageSequence.Iterator(image), 1):
                    if number not in skip:
                        try:
                            yield recognize(frame.copy(), number)
                        except Exception as exc:
                            yield PageData(number=number, source="error", error=str(exc)[:500])
    except Exception as exc:
        raise ValueError(f"Could not read document: {exc}") from exc
