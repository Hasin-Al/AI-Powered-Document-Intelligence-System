"""Durable orchestration: checkpoint pages, preserve corrections, isolate index failure."""

import logging
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

from celery import Celery
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.config import settings
from app.db import Document, Invoice, Page, engine, now, record
from app.extraction import extract_invoices, group_pages
from app.processing import read_pages
from app.schemas import InvoiceData, PageData
from app.search import index_document
from app.validation import identity_key, validate_invoice

log = logging.getLogger(__name__)
celery = Celery("ledgerlens", broker=settings().redis_url)
celery.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    task_serializer="json",
    accept_content=["json"],
    broker_transport_options={"visibility_timeout": 21600},
)


def page_data(page: Page) -> PageData:
    return PageData(
        number=page.number,
        text=page.text,
        source=page.source,
        sheet=page.sheet,
        evidence=page.evidence,
        error=page.error,
    )


def refresh_validation(db: Session, invoice: Invoice):
    old_key = invoice.identity_key
    data = InvoiceData.model_validate(invoice.data)
    invoice.identity_key = identity_key(data)
    invoice.invoice_number = data.invoice_number.casefold() if data.invoice_number else None
    invoice.search_text = "\n".join(
        f"{key}: {value}" for key, value in invoice.data.items() if key != "sources"
    )
    db.flush()
    keys = {key for key in (old_key, invoice.identity_key) if key}
    affected = db.scalars(select(Invoice).where(Invoice.identity_key.in_(keys))).all() if keys else []
    if invoice not in affected:
        affected.append(invoice)
    for item in affected:
        duplicate = bool(
            item.identity_key and sum(other.identity_key == item.identity_key for other in affected) > 1
        )
        item.issues = [
            issue.model_dump() for issue in validate_invoice(InvoiceData.model_validate(item.data), duplicate)
        ]
    db.flush()
    for doc_id in {item.document_id for item in affected}:
        document = db.get(Document, doc_id)
        if document.status in {"completed", "review"}:
            update_document_status(db, document)


class SupersededJob(Exception):
    """A replacement generation owns this document now."""


def active_document(db, document_id, generation):
    document = db.scalar(
        select(Document)
        .where(Document.id == document_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if not document or document.generation != generation:
        raise SupersededJob()
    document.updated_at = now()
    return document


def update_document_status(db: Session, document: Document):
    items = db.scalars(select(Invoice).where(Invoice.document_id == document.id)).all()
    errors = db.scalar(
        select(func.count()).select_from(Page).where(Page.document_id == document.id, Page.error.is_not(None))
    )
    document.status = (
        "partial" if errors else "review" if not items or any(i.issues for i in items) else "completed"
    )


def enqueue(document_id: str, generation: int):
    if settings().eager_jobs:
        process_document(document_id, generation)
    else:
        process_document.delay(document_id, generation)


@celery.task(bind=True, name="process_document")
def process_document(task, document_id: str, generation: int):
    with Session(engine()) as db:
        # A broker redelivery after worker loss must be able to reclaim its own generation.
        if task.request.delivery_info and task.request.delivery_info.get("redelivered"):
            replaced = db.execute(
                update(Document)
                .where(
                    Document.id == document_id,
                    Document.generation == generation,
                    Document.status.in_(["processing", "extracting"]),
                )
                .values(status="queued", generation=generation + 1)
            )
            db.commit()
            if replaced.rowcount:
                generation += 1
        claimed = db.execute(
            update(Document)
            .where(Document.id == document_id, Document.generation == generation, Document.status == "queued")
            .values(status="processing", error=None)
        )
        db.commit()
        if not claimed.rowcount:
            return
        document = db.get(Document, document_id)
        record(db, document_id, "processing_started", generation=generation)
        db.commit()
        try:
            saved = db.scalars(select(Page).where(Page.document_id == document_id)).all()
            skip = {p.number for p in saved if not p.error}
            for result in read_pages(Path(document.path), skip=skip):
                document = active_document(db, document_id, generation)
                page = db.scalar(
                    select(Page).where(Page.document_id == document_id, Page.number == result.number)
                )
                if page is None:
                    page = Page(document_id=document_id, **result.model_dump())
                    db.add(page)
                else:
                    for key, value in result.model_dump().items():
                        setattr(page, key, value)
                document.processed_pages = len(skip | {result.number})
                skip.add(result.number)
                document.total_pages = max(document.total_pages, result.number)
                db.commit()
            stored_pages = db.scalars(
                select(Page).where(Page.document_id == document_id).order_by(Page.number)
            ).all()
            pages = [page_data(p) for p in stored_pages if not p.extracted]
            if not any(p.text.strip() for p in stored_pages):
                raise ValueError("No readable text found; inspect page errors and retry")
            document = active_document(db, document_id, generation)
            document.status = "extracting"
            db.commit()
            ordinal = 0
            failures = []
            for group in group_pages(pages):
                try:
                    document = active_document(db, document_id, generation)
                    db.commit()
                    extracted = extract_invoices(group)
                    document = active_document(db, document_id, generation)
                    for position, result in enumerate(extracted):
                        ordinal += 1
                        # Stable positions prevent an earlier failed group from shifting later manual edits.
                        position_key = group[0].number * 10000 + position
                        item = db.scalar(
                            select(Invoice).where(
                                Invoice.document_id == document_id, Invoice.ordinal == position_key
                            )
                        )
                        if item is None:
                            item = Invoice(
                                id=str(uuid4()),
                                document_id=document_id,
                                ordinal=position_key,
                                data=result.model_dump(mode="json"),
                            )
                            db.add(item)
                        elif not item.corrected:
                            item.data = result.model_dump(mode="json")
                        refresh_validation(db, item)
                    for page in stored_pages:
                        if page.number in {p.number for p in group}:
                            page.extracted = True
                    record(
                        db, document_id, "extracted", pages=[p.number for p in group], invoices=len(extracted)
                    )
                    db.commit()
                except SupersededJob:
                    raise
                except Exception as exc:
                    db.rollback()
                    document = active_document(db, document_id, generation)
                    failures.append({"pages": [p.number for p in group], "error": str(exc)[:500]})
                    record(db, document_id, "extraction_failed", **failures[-1])
                    db.commit()
            document = active_document(db, document_id, generation)
            ordinal = db.scalar(
                select(func.count()).select_from(Invoice).where(Invoice.document_id == document_id)
            )
            if failures:
                document.status = "partial" if ordinal else "failed"
                document.error = f"Extraction failed for {len(failures)} page group(s); see history"
            else:
                update_document_status(db, document)
                document.error = None
            record(db, document_id, "processing_finished", invoices=ordinal, failures=len(failures))
            db.commit()
        except SupersededJob:
            db.rollback()
            return
        except Exception as exc:
            db.rollback()
            try:
                document = active_document(db, document_id, generation)
            except SupersededJob:
                return
            document.status = "failed"
            document.error = str(exc)[:1000]
            record(db, document_id, "processing_failed", error=document.error)
            db.commit()
            log.exception("Document processing failed: %s", document_id)
    reindex_document(document_id)


@celery.task(name="recover_jobs")
def recover_jobs():
    """Recover committed uploads that never reached Redis and workers lost mid-job."""
    with Session(engine()) as db:
        stalled = db.scalars(
            select(Document)
            .where(
                Document.status.in_(["queued", "processing", "extracting"]),
                Document.updated_at < now() - timedelta(minutes=30),
            )
            .with_for_update(skip_locked=True)
        ).all()
        pending = []
        for document in stalled:
            document.generation += 1
            document.status = "queued"
            document.updated_at = now()
            record(db, document.id, "recovered", generation=document.generation)
            pending.append((document.id, document.generation))
        db.commit()
    for document_id, generation in pending:
        enqueue(document_id, generation)


celery.conf.beat_schedule = {"recover-stalled-jobs": {"task": "recover_jobs", "schedule": 60.0}}


@celery.task(name="reindex_document")
def reindex_document(document_id: str):
    with Session(engine()) as db:
        # Lock prevents a correction from racing an older index write on PostgreSQL.
        document = db.scalar(select(Document).where(Document.id == document_id).with_for_update())
        if not document:
            return
        if not settings().search_enabled:
            document.index_status = "disabled"
            db.commit()
            return
        try:
            pages = [
                page_data(p)
                for p in db.scalars(select(Page).where(Page.document_id == document_id).order_by(Page.number))
            ]
            invoices = [i.data for i in db.scalars(select(Invoice).where(Invoice.document_id == document_id))]
            index_document(document_id, document.filename, pages, invoices)
            document.index_status = "ready"
            record(db, document_id, "indexed")
        except Exception as exc:
            document.index_status = "failed"
            record(db, document_id, "index_failed", error=str(exc)[:500])
            log.exception("Indexing failed: %s", document_id)
        db.commit()
