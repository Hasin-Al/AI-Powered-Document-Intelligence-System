"""Fast, conservative extraction for explicitly labeled spreadsheet cells."""

import re
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal

from app.schemas import InvoiceData, LineItem, PageData, Source

AMOUNTS = {"subtotal", "tax", "total", "discount", "shipping", "quantity", "unit_price", "amount"}
HEADERS = set(InvoiceData.model_fields) - {"sources", "uncertain_fields", "line_items"}


def label(value):
    return re.sub(r"[\s-]+", "_", value.strip().casefold())


def cell_value(field, value):
    if value.startswith("="):
        raise ValueError("Unevaluated formula")
    if field in AMOUNTS:
        if not re.fullmatch(r"-?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?", value):
            raise ValueError("Ambiguous number")
        return Decimal(value.replace(",", ""))
    if field == "invoice_date":
        return datetime.fromisoformat(value).date() if "T" in value else date.fromisoformat(value)
    if field == "currency" and not re.fullmatch(r"[A-Z]{3}", value):
        raise ValueError("Ambiguous currency")
    return value


def extract_table(pages: list[PageData]) -> list[InvoiceData] | None:
    if len(pages) != 1 or pages[0].source != "spreadsheet":
        return None
    page = pages[0]
    rows = defaultdict(list)
    for cell in page.evidence:
        match = re.fullmatch(r"[A-Z]+(\d+)", cell.get("cell", ""))
        if match:
            rows[int(match[1])].append(cell)
    ordered = [rows[number] for number in sorted(rows)]
    if not ordered:
        return None
    keys = [label(cell["text"]) for cell in ordered[0]]
    records = []

    def assign(invoice, field, cell):
        try:
            setattr(invoice, field, cell_value(field, cell["text"]))
            invoice.sources[field] = Source(page=page.number, quote=cell["text"], cell=cell["cell"])
        except ValueError:
            invoice.uncertain_fields.append(field)

    if "invoice_number" in keys and len(set(keys) & HEADERS) >= 2 and set(keys) <= HEADERS:
        columns = {re.sub(r"\d+", "", cell["cell"]): label(cell["text"]) for cell in ordered[0]}
        new_text = page.text.split("NEW ROWS:")[-1]
        for row in ordered[1:]:
            if not any(f"{cell['cell']}: " in new_text for cell in row):
                continue
            invoice = InvoiceData()
            for cell in row:
                field = columns.get(re.sub(r"\d+", "", cell["cell"]))
                if field in HEADERS:
                    assign(invoice, field, cell)
            if invoice.invoice_number:
                records.append(invoice)
    else:
        invoice, item_columns, unknown = InvoiceData(), None, False
        for row in ordered:
            key = label(row[0]["text"])
            if len(row) == 2 and key in HEADERS:
                assign(invoice, key, row[1])
            elif {label(cell["text"]) for cell in row} >= {"description", "amount"}:
                item_columns = {re.sub(r"\d+", "", cell["cell"]): label(cell["text"]) for cell in row}
            elif item_columns:
                if "CONTINUATION" in page.text and not any(
                    f"{cell['cell']}: " in page.text.split("NEW ROWS:")[-1] for cell in row
                ):
                    continue
                item = LineItem()
                for cell in row:
                    field = item_columns.get(re.sub(r"\d+", "", cell["cell"]))
                    if field in LineItem.model_fields:
                        try:
                            setattr(item, field, cell_value(field, cell["text"]))
                            invoice.sources[f"line_items.{len(invoice.line_items)}.{field}"] = Source(
                                page=page.number, quote=cell["text"], cell=cell["cell"]
                            )
                        except ValueError:
                            invoice.uncertain_fields.append(f"line_items.{len(invoice.line_items)}.{field}")
                if item.description or item.amount is not None:
                    invoice.line_items.append(item)
            elif len(row) > 1:
                unknown = True
        if invoice.invoice_number and len(invoice.sources) >= 2 and not unknown:
            records.append(invoice)
    if "CONTINUATION" in page.text:
        for invoice in records:
            invoice.uncertain_fields.append("spreadsheet_continuation")
    return records or None


def partial_invoice(pages: list[PageData]) -> list[InvoiceData]:
    """An explicitly labeled invoice still exists when its financial fields are absent."""
    patterns = {
        "invoice_number": r"^Invoice\s*(?:number|no\.?|#)\s*[:#]\s*([\w/-]+)\s*$",
        "supplier_name": r"^Supplier\s*(?:name)?\s*:\s*(.+?)\s*$",
    }
    invoice = InvoiceData()
    for field, pattern in patterns.items():
        matches = [(p.number, match) for p in pages for match in re.finditer(pattern, p.text, re.I | re.M)]
        if len({match[1] for _, match in matches}) == 1:
            page, match = matches[0]
            setattr(invoice, field, match[1])
            invoice.sources[field] = Source(page=page, quote=match[0].strip())
    return [invoice] if invoice.invoice_number else []
