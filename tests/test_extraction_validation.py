from decimal import Decimal

import httpx
import pytest

from app.schemas import InvoiceData, LineItem, PageData


def invoice(**changes):
    data = dict(
        invoice_number="INV-1",
        invoice_date="2026-01-02",
        supplier_name="Acme",
        customer_name="Buyer",
        subtotal="100",
        tax="10",
        total="110",
        currency="USD",
        line_items=[LineItem(description="Service", quantity=2, unit_price=50, amount=100)],
    )
    return InvoiceData(**(data | changes))


def test_decimal_validation_and_wrong_total():
    from app.validation import validate_invoice

    assert not validate_invoice(invoice())
    issues = validate_invoice(invoice(total="111"))
    assert any(i.code == "total_mismatch" for i in issues)


def test_missing_amount_is_not_invented():
    from app.validation import validate_invoice

    item = invoice(total=None)
    assert any(i.field == "total" and i.code == "missing" for i in validate_invoice(item))
    assert item.total is None


def test_line_item_arithmetic():
    from app.validation import validate_invoice

    item = invoice(line_items=[LineItem(quantity="0.1", unit_price="0.2", amount="1")])
    assert any(i.code == "line_mismatch" for i in validate_invoice(item))


def test_cross_document_currency_and_amount_mismatch():
    from app.validation import compare_invoices

    result = compare_invoices([invoice()], [invoice(total="120", currency="EUR")])
    assert result[0]["status"] == "mismatch"
    assert set(result[0]["differences"]) >= {"total", "currency"}


def test_extractor_rejects_ungrounded_field():
    from app.extraction import extract_invoices

    payload = {
        "invoices": [
            {
                "invoice_number": "FAKE",
                "total": "110",
                "sources": {
                    "invoice_number": {"page": 1, "quote": "FAKE"},
                    "total": {"page": 1, "quote": "Total: 110"},
                },
            }
        ]
    }
    transport = httpx.MockTransport(
        lambda req: httpx.Response(
            200, json={"choices": [{"message": {"content": __import__("json").dumps(payload)}}]}
        )
    )
    with httpx.Client(transport=transport) as client:
        result = extract_invoices([PageData(number=1, text="Total: 110", source="digital")], client)
    assert result[0].invoice_number is None
    assert result[0].total == Decimal("110")
    assert "invoice_number" in result[0].uncertain_fields


def test_extractor_fails_invalid_json():
    from app.extraction import extract_invoices

    transport = httpx.MockTransport(
        lambda req: httpx.Response(200, json={"choices": [{"message": {"content": "not json"}}]})
    )
    with httpx.Client(transport=transport) as client, pytest.raises(ValueError):
        extract_invoices([PageData(number=1, text="Invoice", source="digital")], client)


def test_valid_quote_does_not_justify_invented_amount():
    from app.extraction import extract_invoices

    payload = {"invoices": [{"total": "999", "sources": {"total": {"page": 1, "quote": "Total: 110"}}}]}
    transport = httpx.MockTransport(
        lambda req: httpx.Response(
            200, json={"choices": [{"message": {"content": __import__("json").dumps(payload)}}]}
        )
    )
    with httpx.Client(transport=transport) as client:
        result = extract_invoices([PageData(number=1, text="Total: 110", source="digital")], client)
    assert result[0].total is None


def test_comparison_ignores_decimal_formatting():
    from app.validation import compare_invoices

    assert compare_invoices([invoice(total="110.00")], [invoice(total="110")])[0]["status"] == "matched"


def test_date_and_line_items_must_exist_in_source():
    from app.extraction import extract_invoices

    payload = {
        "invoices": [
            {
                "invoice_date": "2099-12-31",
                "line_items": [{"description": "Invented", "amount": "999"}],
                "sources": {
                    "invoice_date": {"page": 1, "quote": "Date: 2026-01-01"},
                    "line_items.0": {"page": 1, "quote": "Description Amount"},
                },
            }
        ]
    }
    transport = httpx.MockTransport(
        lambda req: httpx.Response(
            200, json={"choices": [{"message": {"content": __import__("json").dumps(payload)}}]}
        )
    )
    with httpx.Client(transport=transport) as client:
        item = extract_invoices(
            [PageData(number=1, text="Date: 2026-01-01\nDescription Amount", source="digital")], client
        )[0]
    assert item.invoice_date is None
    assert not item.line_items or item.line_items[0].amount is None


def test_incomplete_invoices_do_not_match():
    from app.validation import compare_invoices

    record = invoice(subtotal=None, tax=None, customer_name=None, line_items=[])
    assert compare_invoices([record], [record])[0]["status"] == "incomplete"


def test_structured_spreadsheet_extracts_without_llm(tmp_path):
    from app.extraction import extract_invoices
    from app.processing import read_pages

    path = tmp_path / "invoice.csv"
    path.write_text("invoice_number,INV-FAST\nsupplier_name,Acme\ntotal,110.00\ncurrency,USD\n")
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda request: pytest.fail("Structured fields should not call the LLM")
        )
    ) as client:
        item = extract_invoices(list(read_pages(path)), client)[0]
    assert item.invoice_number == "INV-FAST"
    assert item.total == Decimal("110")
    assert item.sources["total"].cell == "B3"


def test_structured_spreadsheet_preserves_unknown_formula(tmp_path):
    from app.extraction import extract_invoices
    from app.processing import read_pages

    path = tmp_path / "invoice.csv"
    path.write_text("invoice_number,INV-FAST\nsupplier_name,Acme\ntotal,=SUM(B4:B5)\ncurrency,USD\n")
    item = extract_invoices(list(read_pages(path)))[0]
    assert item.total is None
    assert "total" in item.uncertain_fields


def test_verified_explicit_amount_and_per_cell_line_sources():
    from app.extraction import extract_invoices

    payload = {
        "invoices": [
            {
                "total": None,
                "line_items": [{"description": "Service", "quantity": 2, "amount": "110.00"}],
                "sources": {
                    "total": {"page": 1, "quote": "Total: 110.00"},
                    "line_items.0.description": {"page": 1, "quote": "Service"},
                    "line_items.0.quantity": {"page": 1, "quote": "2"},
                    "line_items.0.amount": {"page": 1, "quote": "110.00"},
                },
            }
        ]
    }
    transport = httpx.MockTransport(
        lambda req: httpx.Response(
            200, json={"choices": [{"message": {"content": __import__("json").dumps(payload)}}]}
        )
    )
    with httpx.Client(transport=transport) as client:
        item = extract_invoices(
            [PageData(number=1, text="Service | 2 | 110.00\nTotal: 110.00", source="digital")], client
        )[0]
    assert item.total == Decimal("110")
    assert item.line_items[0].description == "Service"
    assert item.line_items[0].amount == Decimal("110")


def test_register_extracts_multiple_invoices_without_llm(tmp_path):
    from app.extraction import extract_invoices
    from app.processing import read_pages

    path = tmp_path / "register.csv"
    path.write_text("invoice_number,supplier_name,total,currency\nINV-1,Acme,110,USD\nINV-2,Acme,220,USD\n")
    result = extract_invoices(list(read_pages(path)))
    assert [item.invoice_number for item in result] == ["INV-1", "INV-2"]
    assert result[1].total == Decimal("220")


def test_empty_line_items_do_not_prove_reconciliation():
    from app.validation import compare_invoices, validate_invoice

    item = invoice(line_items=[LineItem()])
    assert compare_invoices([item], [item])[0]["status"] == "incomplete"
    assert any(issue.field == "line_items.0.description" for issue in validate_invoice(item))


def test_empty_model_response_preserves_explicit_partial_invoice():
    from app.extraction import extract_invoices

    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json={"choices": [{"message": {"content": '{"invoices": []}'}}]})
    )
    with httpx.Client(transport=transport) as client:
        records = extract_invoices(
            [
                PageData(
                    number=1,
                    text="Invoice number: INV-MISSING\nSupplier name: Example Supplier",
                    source="digital",
                )
            ],
            client,
        )
    assert len(records) == 1
    assert records[0].invoice_number == "INV-MISSING"
    assert records[0].supplier_name == "Example Supplier"
    assert records[0].total is None
