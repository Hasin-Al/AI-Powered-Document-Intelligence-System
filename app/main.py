"""Task 4: authenticated REST interface; API docs at /docs."""

import hashlib
import hmac
import logging
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.config import settings
from app.db import Document, Event, Invoice, Page, engine, init_db, now, record, session
from app.jobs import enqueue, refresh_validation, reindex_document, update_document_status
from app.processing import EXTENSIONS
from app.schemas import Comparison, Correction, InvoiceData
from app.search import hybrid_search
from app.validation import compare_invoices

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app):
    if not settings().api_key or settings().api_key == "replace-with-a-random-key":
        raise RuntimeError("Set API_KEY to a random secret before starting the application")
    init_db()
    yield


app = FastAPI(title="LedgerLens", version="0.1.0", lifespan=lifespan)


@app.middleware("http")
async def limit_upload_request(request: Request, call_next):
    if request.method == "POST" and request.url.path == "/api/documents":
        length = request.headers.get("content-length")
        if length is None:
            return JSONResponse({"detail": "Content-Length is required for uploads"}, status_code=411)
        try:
            size = int(length)
        except ValueError:
            return JSONResponse({"detail": "Invalid Content-Length"}, status_code=400)
        if size > settings().max_upload_mb * 2 * 1024 * 1024 or size < 0:
            return JSONResponse({"detail": "Upload request exceeds the total size limit"}, status_code=413)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    return response


def authorize(x_api_key: str = Header(default="")):
    if not settings().api_key or not hmac.compare_digest(x_api_key, settings().api_key):
        raise HTTPException(401, "A valid workspace API key is required")


def document_or_404(db, document_id):
    document = db.get(Document, document_id)
    if not document:
        raise HTTPException(404, "Document not found")
    return document


def document_json(document):
    return {
        key: getattr(document, key)
        for key in (
            "id",
            "filename",
            "status",
            "total_pages",
            "processed_pages",
            "generation",
            "index_status",
            "error",
            "created_at",
            "updated_at",
        )
    }


def invoice_json(invoice):
    return {
        key: getattr(invoice, key) for key in ("id", "document_id", "data", "issues", "version", "corrected")
    }


def dispatch(document):
    try:
        enqueue(document.id, document.generation)
    except Exception:
        log.exception("Queue unavailable")
        with Session(engine()) as db:
            row = db.get(Document, document.id)
            row.status, row.error = "failed", "Job queue unavailable; retry when the worker is running"
            record(db, row.id, "queue_failed")
            db.commit()


@app.get("/api/health")
def health():
    return {"status": "ok", "version": "0.1.0"}


@app.post("/api/documents", status_code=202, dependencies=[Depends(authorize)])
def upload_documents(files: list[UploadFile] = File(...), db: Session = Depends(session)):
    if len(files) > 20:
        raise HTTPException(422, "Upload at most 20 files per request")
    for file in files:
        if Path(file.filename or "").suffix.lower() not in EXTENSIONS:
            raise HTTPException(415, "Supported: PDF, JPG, PNG, TIFF, XLSX, XLS, CSV")
    results, created, staged = [], [], []
    directory = settings().data_dir / "uploads"
    directory.mkdir(parents=True, exist_ok=True)
    try:
        for file in files:
            filename = (file.filename or "document").replace("\\", "/").split("/")[-1][:255]
            document_id = str(uuid4())
            path = directory / f"{document_id}{Path(filename).suffix.lower()}"
            staged.append(path)
            digest, size = hashlib.sha256(), 0
            with path.open("wb") as target:
                while chunk := file.file.read(1024 * 1024):
                    size += len(chunk)
                    if size > settings().max_upload_mb * 1024 * 1024:
                        raise HTTPException(413, f"File exceeds {settings().max_upload_mb} MB")
                    digest.update(chunk)
                    target.write(chunk)
            if not size:
                raise HTTPException(422, "Empty files are not accepted")
            existing = db.scalar(select(Document).where(Document.sha256 == digest.hexdigest()))
            if existing:
                path.unlink()
                results.append(existing)
                continue
            document = Document(
                id=document_id, filename=filename, path=str(path.resolve()), sha256=digest.hexdigest()
            )
            db.add(document)
            db.flush()
            record(db, document_id, "uploaded", bytes=size)
            results.append(document)
            created.append(document)
        db.commit()
    except Exception:
        db.rollback()
        for path in staged:
            path.unlink(missing_ok=True)
        raise
    for document in created:
        dispatch(document)
        db.refresh(document)
    return [document_json(document) for document in results]


@app.get("/api/documents", dependencies=[Depends(authorize)])
def list_documents(
    status: str | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(session),
):
    query = select(Document)
    if status:
        query = query.where(Document.status == status)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(query.order_by(Document.created_at.desc()).offset(offset).limit(limit))
    return {"items": [document_json(row) for row in rows], "total": total}


@app.get("/api/documents/{document_id}", dependencies=[Depends(authorize)])
def get_document(document_id: str, page_offset: int = Query(0, ge=0), db: Session = Depends(session)):
    document = document_or_404(db, document_id)
    pages = db.scalars(
        select(Page)
        .where(Page.document_id == document_id)
        .order_by(Page.number)
        .offset(page_offset)
        .limit(20)
    )
    events = db.scalars(
        select(Event).where(Event.document_id == document_id).order_by(Event.id.desc()).limit(100)
    )
    return {
        "document": document_json(document),
        "pages": [
            {key: getattr(p, key) for key in ("number", "text", "source", "sheet", "evidence", "error")}
            for p in pages
        ],
        "invoices": [
            invoice_json(i)
            for i in db.scalars(
                select(Invoice).where(Invoice.document_id == document_id).order_by(Invoice.ordinal)
            )
        ],
        "history": [{"kind": e.kind, "details": e.details, "created_at": e.created_at} for e in events],
    }


@app.get("/api/documents/{document_id}/file", dependencies=[Depends(authorize)])
def download_document(document_id: str, db: Session = Depends(session)):
    document = document_or_404(db, document_id)
    return FileResponse(
        document.path, filename=document.filename, headers={"X-Content-Type-Options": "nosniff"}
    )


@app.post("/api/documents/{document_id}/retry", status_code=202, dependencies=[Depends(authorize)])
def retry_document(document_id: str, db: Session = Depends(session)):
    document = document_or_404(db, document_id)
    document = db.scalar(
        select(Document)
        .where(Document.id == document_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    stale = document.updated_at.replace(tzinfo=now().tzinfo) < now() - timedelta(minutes=30)
    if document.status not in {"failed", "partial"} and not (
        stale and document.status in {"queued", "processing", "extracting"}
    ):
        raise HTTPException(409, "Only failed, partial, or stalled jobs can be retried")
    document.generation += 1
    document.status, document.error = "queued", None
    record(db, document_id, "retried", generation=document.generation)
    db.commit()
    dispatch(document)
    db.refresh(document)
    return document_json(document)


@app.patch("/api/invoices/{invoice_id}", dependencies=[Depends(authorize)])
def correct_invoice(invoice_id: str, correction: Correction, db: Session = Depends(session)):
    item = db.get(Invoice, invoice_id)
    if not item:
        raise HTTPException(404, "Invoice not found")
    document = db.scalar(select(Document).where(Document.id == item.document_id).with_for_update())
    if document.status in {"queued", "processing", "extracting"}:
        raise HTTPException(409, "Wait until processing finishes before correcting")
    before = item.data
    changed = db.execute(
        update(Invoice)
        .where(Invoice.id == invoice_id, Invoice.version == correction.version)
        .values(data=correction.data.model_dump(mode="json"), corrected=True, version=correction.version + 1)
    )
    if not changed.rowcount:
        raise HTTPException(409, "This invoice changed; reload before saving")
    db.refresh(item)
    refresh_validation(db, item)
    if document.status not in {"failed", "partial"}:
        update_document_status(db, document)
    document.index_status = "pending"
    record(
        db,
        item.document_id,
        "corrected",
        invoice_id=item.id,
        reason=correction.reason,
        before=before,
        after=item.data,
        version=item.version,
    )
    db.commit()
    schedule_index(document.id)
    return invoice_json(item)


def schedule_index(document_id):
    try:
        if settings().eager_jobs:
            reindex_document(document_id)
        else:
            reindex_document.delay(document_id)
    except Exception:
        with Session(engine()) as db:
            db.get(Document, document_id).index_status = "failed"
            record(db, document_id, "index_failed", error="Queue unavailable")
            db.commit()


@app.post("/api/documents/{document_id}/reindex", status_code=202, dependencies=[Depends(authorize)])
def reindex(document_id: str, db: Session = Depends(session)):
    document_or_404(db, document_id)
    schedule_index(document_id)
    return {"status": "scheduled"}


@app.get("/api/search", dependencies=[Depends(authorize)])
def search(
    q: str = Query(min_length=1, max_length=500),
    mode: str = Query("hybrid", pattern="^(keyword|hybrid)$"),
    document_id: str | None = None,
    rerank: bool = True,
    limit: int = Query(10, ge=1, le=20),
    db: Session = Depends(session),
):
    exact = select(Invoice, Document).join(Document).where(Invoice.invoice_number == q.casefold())
    if document_id:
        exact = exact.where(Document.id == document_id)
    exact_rows = db.execute(exact.limit(limit)).all()
    if exact_rows:
        return {
            "mode": "exact",
            "results": [
                {"document_id": d.id, "filename": d.filename, "page": 0, "text": i.search_text}
                for i, d in exact_rows
            ],
        }
    if mode == "hybrid":
        if not settings().search_enabled:
            raise HTTPException(503, "Semantic search is disabled; choose keyword search")
        try:
            return {"mode": "hybrid", "results": hybrid_search(q, limit, document_id, rerank)}
        except Exception:
            log.exception("Search unavailable")
            raise HTTPException(503, "Semantic search unavailable; check indexing or use keyword search")
    escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

    def matches(column):
        if db.bind.dialect.name == "postgresql":
            return func.to_tsvector("simple", column).op("@@")(func.plainto_tsquery("simple", q))
        return column.ilike(f"%{escaped}%", escape="\\")

    invoice_query = select(Invoice, Document).join(Document).where(matches(Invoice.search_text))
    if document_id:
        invoice_query = invoice_query.where(Document.id == document_id)
    records = [
        {"document_id": d.id, "filename": d.filename, "page": 0, "text": i.search_text[:1200]}
        for i, d in db.execute(invoice_query.limit(limit))
    ]
    query = (
        select(Page, Document)
        .join(Document)
        .where(
            or_(
                matches(Page.text),
                Document.filename.ilike(f"%{escaped}%", escape="\\"),
            )
        )
    )
    if document_id:
        query = query.where(Document.id == document_id)
    records += [
        {
            "document_id": d.id,
            "filename": d.filename,
            "page": p.number,
            "sheet": p.sheet,
            "text": p.text[:1200],
        }
        for p, d in db.execute(query.limit(limit))
    ]
    return {"mode": "keyword", "results": records[:limit]}


@app.post("/api/compare", dependencies=[Depends(authorize)])
def compare(body: Comparison, db: Session = Depends(session)):
    if body.left_id == body.right_id:
        raise HTTPException(422, "Choose two different documents")
    for document_id in (body.left_id, body.right_id):
        document_or_404(db, document_id)
    sides = [
        [
            InvoiceData.model_validate(i.data)
            for i in db.scalars(select(Invoice).where(Invoice.document_id == identifier))
        ]
        for identifier in (body.left_id, body.right_id)
    ]
    return {"results": compare_invoices(*sides)}
