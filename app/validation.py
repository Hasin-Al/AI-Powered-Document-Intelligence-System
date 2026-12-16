"""Task 3: deterministic financial checks and cross-document reconciliation."""

import re
from decimal import Decimal

from app.schemas import InvoiceData, Issue


def identity_key(invoice: InvoiceData) -> str | None:
    if not invoice.invoice_number or not invoice.supplier_name:
        return None
    return "|".join(
        re.sub(r"\W", "", value.casefold()) for value in [invoice.supplier_name, invoice.invoice_number]
    )


def validate_invoice(invoice: InvoiceData, duplicate: bool = False) -> list[Issue]:
    issues = []

    def flag(code, field, message, severity="error"):
        issues.append(Issue(code=code, field=field, message=message, severity=severity))

    required = [
        "invoice_number",
        "invoice_date",
        "supplier_name",
        "customer_name",
        "subtotal",
        "tax",
        "total",
        "currency",
    ]
    for field in required:
        if getattr(invoice, field) in (None, ""):
            flag("missing", field, f"{field.replace('_', ' ').capitalize()} is missing")
    for field in invoice.uncertain_fields:
        flag("uncertain", field, "Source is ambiguous or could not be verified", "warning")
    tolerance = Decimal("1") if invoice.currency in {"JPY", "KRW"} else Decimal("0.01")
    if invoice.currency in {"BHD", "KWD", "OMR", "JOD", "TND"}:
        tolerance = Decimal("0.001")
    for field in ("subtotal", "tax", "total", "discount", "shipping"):
        amount = getattr(invoice, field)
        if amount is not None and amount < 0:
            flag("negative", field, "Negative amount requires review (possibly a credit note)", "warning")
    if all(getattr(invoice, field) is not None for field in ("subtotal", "tax", "total")):
        expected = invoice.subtotal + invoice.tax - (invoice.discount or 0) + (invoice.shipping or 0)
        if abs(expected - invoice.total) > tolerance:
            flag("total_mismatch", "total", f"Expected {expected}; extracted {invoice.total}")
    if not invoice.line_items:
        flag("missing", "line_items", "No line items extracted", "warning")
    for index, line in enumerate(invoice.line_items):
        field = f"line_items.{index}"
        for name in ("description", "quantity", "unit_price", "amount"):
            if getattr(line, name) in (None, ""):
                flag("missing", f"{field}.{name}", f"Line {name.replace('_', ' ')} is missing")
        if all(value is not None for value in (line.quantity, line.unit_price, line.amount)):
            if abs(line.quantity * line.unit_price - line.amount) > tolerance:
                flag("line_mismatch", field, "Quantity × unit price does not equal line amount")
    if (
        invoice.line_items
        and all(line.amount is not None for line in invoice.line_items)
        and invoice.subtotal is not None
    ):
        amount = sum((line.amount for line in invoice.line_items), Decimal(0))
        if abs(amount - invoice.subtotal) > tolerance:
            flag(
                "subtotal_mismatch", "subtotal", f"Line items sum to {amount}; subtotal is {invoice.subtotal}"
            )
    if duplicate:
        flag(
            "duplicate",
            "invoice_number",
            "Another record has the same supplier and invoice number",
            "warning",
        )
    return issues


def compare_invoices(left: list[InvoiceData], right: list[InvoiceData]) -> list[dict]:
    result, used = [], set()
    fields = [
        "invoice_date",
        "customer_name",
        "subtotal",
        "tax",
        "total",
        "currency",
        "discount",
        "shipping",
        "line_items",
    ]
    for invoice in left:
        key = identity_key(invoice)
        matches = [i for i, other in enumerate(right) if key and identity_key(other) == key]
        if len(matches) != 1:
            result.append(
                {
                    "invoice_number": invoice.invoice_number,
                    "status": "ambiguous" if matches else "missing_right",
                    "differences": {},
                }
            )
            continue
        index = matches[0]
        if index in used:
            result.append(
                {"invoice_number": invoice.invoice_number, "status": "ambiguous", "differences": {}}
            )
            continue
        used.add(index)
        a, b = invoice.model_dump(mode="json"), right[index].model_dump(mode="json")
        differences = {
            field: {"left": a[field], "right": b[field]}
            for field in fields
            if getattr(invoice, field) != getattr(right[index], field)
        }
        incomplete = (
            any(
                a[f] is None or b[f] is None
                for f in ("total", "currency", "invoice_date", "subtotal", "tax", "customer_name")
            )
            or not invoice.line_items
            or not right[index].line_items
            or bool(invoice.uncertain_fields or right[index].uncertain_fields)
            or any(
                line.description is None or line.amount is None
                for line in invoice.line_items + right[index].line_items
            )
        )
        result.append(
            {
                "invoice_number": invoice.invoice_number,
                "status": "mismatch" if differences else "incomplete" if incomplete else "matched",
                "differences": differences,
            }
        )
    for i, invoice in enumerate(right):
        if i not in used:
            result.append(
                {"invoice_number": invoice.invoice_number, "status": "missing_left", "differences": {}}
            )
    return result
