import io

import pytest
from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import Document, Invoice, engine, init_db
from app.schemas import InvoiceData, Source


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/test.db")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("API_KEY", "test-key")
    monkeypatch.setenv("SEARCH_ENABLED", "false")
    monkeypatch.setenv("EAGER_JOBS", "true")
    settings.cache_clear()
    engine.cache_clear()
    init_db()
    from app import jobs
    from app.main import app

    monkeypatch.setattr(
        jobs,
        "extract_invoices",
        lambda pages: [
            InvoiceData(
                invoice_number="INV-1",
                supplier_name="Acme",
                total="110",
                currency="USD",
                sources={"total": Source(page=1, quote="Total: 110")},
            )
        ],
    )
    with TestClient(app, headers={"X-API-Key": "test-key"}) as test_client:
        yield test_client
    engine().dispose()
    engine.cache_clear()
    settings.cache_clear()


def pdf_bytes():
    data = io.BytesIO()
    pdf = canvas.Canvas(data)
    pdf.drawString(40, 750, "Invoice number: INV-1 Supplier: Acme Total: 110 USD")
    pdf.save()
    return data.getvalue()


def upload(client, content=None, filename="invoice.pdf"):
    response = client.post("/api/documents", files=[("files", (filename, content or pdf_bytes()))])
    assert response.status_code == 202, response.text
    return response.json()[0]["id"]


def test_auth_required(client):
    assert client.get("/api/documents", headers={"X-API-Key": "wrong"}).status_code == 401


def test_upload_process_correct_and_audit(client):
    doc_id = upload(client)
    result = client.get(f"/api/documents/{doc_id}").json()
    assert result["document"]["status"] == "review"
    assert result["pages"][0]["text"].startswith("Invoice")
    item = result["invoices"][0]
    corrected = item["data"] | {"total": "120"}
    response = client.patch(
        f"/api/invoices/{item['id']}", json={"version": 1, "data": corrected, "reason": "Checked source"}
    )
    assert response.status_code == 200, response.text
    assert response.json()["version"] == 2
    assert (
        client.patch(
            f"/api/invoices/{item['id']}", json={"version": 1, "data": corrected, "reason": "Stale edit"}
        ).status_code
        == 409
    )
    history = client.get(f"/api/documents/{doc_id}").json()["history"]
    assert any(e["kind"] == "corrected" for e in history)


def test_corrupt_file_failure_and_retry(client):
    doc_id = upload(client, b"bad pdf")
    assert client.get(f"/api/documents/{doc_id}").json()["document"]["status"] == "failed"
    assert client.post(f"/api/documents/{doc_id}/retry").status_code == 202


def test_invalid_extension_and_path_safe_filename(client):
    assert client.post("/api/documents", files={"files": ("bad.exe", b"x")}).status_code == 415
    doc_id = upload(client, filename="../../invoice.pdf")
    assert client.get(f"/api/documents/{doc_id}").json()["document"]["filename"] == "invoice.pdf"


def test_identical_upload_reuses_document(client):
    data = pdf_bytes()
    first = upload(client, data)
    assert upload(client, data) == first


def test_retry_preserves_corrections(client):
    doc_id = upload(client)
    with Session(engine()) as db:
        row = db.scalar(select(Invoice).where(Invoice.document_id == doc_id))
        row.corrected = True
        row.data = row.data | {"total": "999"}
        db.get(Document, doc_id).status = "failed"
        db.commit()
    client.post(f"/api/documents/{doc_id}/retry")
    result = client.get(f"/api/documents/{doc_id}").json()
    assert result["invoices"][0]["data"]["total"] == "999"


def test_keyword_search_and_compare(client):
    doc_id = upload(client)
    results = client.get("/api/search", params={"q": "INV-1", "mode": "keyword"})
    assert results.status_code == 200, results.text
    assert results.json()["results"][0]["document_id"] == doc_id
    assert client.post("/api/compare", json={"left_id": doc_id, "right_id": doc_id}).status_code == 422


def test_retry_does_not_replace_later_invoice_after_earlier_group_failure(client, monkeypatch):
    from app import jobs

    data = io.BytesIO()
    pdf = canvas.Canvas(data)
    for number in [1, 2]:
        pdf.drawString(40, 750, f"Invoice number: INV-{number} Supplier: Acme Total: 110 USD")
        pdf.showPage()
    pdf.save()

    def first_attempt(pages):
        if pages[0].number == 1:
            raise ValueError("Temporary inference failure")
        return [InvoiceData(invoice_number="INV-2", supplier_name="Acme", total="110")]

    monkeypatch.setattr(jobs, "extract_invoices", first_attempt)
    doc_id = upload(client, data.getvalue())
    with Session(engine()) as db:
        item = db.scalar(select(Invoice).where(Invoice.document_id == doc_id))
        item.corrected = True
        item.data = item.data | {"total": "222"}
        db.commit()
    monkeypatch.setattr(
        jobs,
        "extract_invoices",
        lambda pages: [
            InvoiceData(invoice_number=f"INV-{pages[0].number}", supplier_name="Acme", total="110")
        ],
    )
    client.post(f"/api/documents/{doc_id}/retry")
    rows = client.get(f"/api/documents/{doc_id}").json()["invoices"]
    assert {i["data"]["invoice_number"]: i["data"]["total"] for i in rows} == {"INV-1": "110", "INV-2": "222"}


def test_retry_skips_successful_extraction_checkpoints(client, monkeypatch):
    from app import jobs

    doc_id = upload(client)
    with Session(engine()) as db:
        db.get(Document, doc_id).status = "partial"
        db.commit()
    monkeypatch.setattr(
        jobs, "extract_invoices", lambda pages: pytest.fail("Successful group was extracted twice")
    )
    client.post(f"/api/documents/{doc_id}/retry")
    assert len(client.get(f"/api/documents/{doc_id}").json()["invoices"]) == 1


def test_stale_worker_cannot_commit_results(client, monkeypatch):
    from app import jobs

    def replace_generation(pages):
        with Session(engine()) as db:
            document = db.scalar(select(Document).where(Document.status == "extracting"))
            document.generation += 1
            document.status = "queued"
            db.commit()
        return [InvoiceData(invoice_number="STALE")]

    monkeypatch.setattr(jobs, "extract_invoices", replace_generation)
    doc_id = upload(client)
    result = client.get(f"/api/documents/{doc_id}").json()
    assert result["document"]["status"] == "queued"
    assert not result["invoices"]


def test_batch_upload_does_not_hide_partial_success(client):
    response = client.post(
        "/api/documents", files=[("files", ("good.pdf", pdf_bytes())), ("files", ("empty.pdf", b""))]
    )
    assert response.status_code == 422
    assert client.get("/api/documents").json()["total"] == 0


def test_keyword_search_includes_corrections(client):
    doc_id = upload(client)
    item = client.get(f"/api/documents/{doc_id}").json()["invoices"][0]
    client.patch(
        f"/api/invoices/{item['id']}",
        json={
            "version": 1,
            "data": item["data"] | {"invoice_number": "CORRECTED-42"},
            "reason": "Verified source",
        },
    )
    results = client.get("/api/search", params={"q": "CORRECTED-42", "mode": "keyword"}).json()["results"]
    assert results and results[0]["document_id"] == doc_id


def test_duplicates_update_both_sides_and_clear_after_identity_change(client):
    first = upload(client, pdf_bytes())
    second = upload(client, pdf_bytes() + b"\n")
    a = client.get(f"/api/documents/{first}").json()["invoices"][0]
    b = client.get(f"/api/documents/{second}").json()["invoices"][0]
    assert any(issue["code"] == "duplicate" for issue in a["issues"])
    assert any(issue["code"] == "duplicate" for issue in b["issues"])
    client.patch(
        f"/api/invoices/{b['id']}",
        json={
            "version": 1,
            "data": b["data"] | {"invoice_number": "DIFFERENT"},
            "reason": "Different invoice",
        },
    )
    a = client.get(f"/api/documents/{first}").json()["invoices"][0]
    assert not any(issue["code"] == "duplicate" for issue in a["issues"])


def test_scheduler_recovers_stalled_generation(client):
    from datetime import timedelta

    from app.db import now
    from app.jobs import recover_jobs

    doc_id = upload(client)
    with Session(engine()) as db:
        document = db.get(Document, doc_id)
        document.status = "processing"
        document.updated_at = now() - timedelta(minutes=31)
        db.commit()
    recover_jobs()
    result = client.get(f"/api/documents/{doc_id}").json()
    assert result["document"]["generation"] == 2
    assert result["document"]["status"] == "review"
    assert len(result["invoices"]) == 1
