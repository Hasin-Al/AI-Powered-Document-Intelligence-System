# LedgerLens architecture

LedgerLens processes invoices locally: upload → read/OCR → extract → validate → store/index → review. [README](README.md) covers setup and configuration; [evaluation](docs/evaluation.md) contains measured results.

## Services and data flow

```mermaid
flowchart LR
    UI[React / Nginx] --> API[FastAPI]
    API --> DB[(PostgreSQL)]
    API --> Files[(Document volume)]
    API --> Queue[(Redis)]
    Scheduler[Celery beat] --> Queue
    Queue --> Worker[Celery worker]
    Worker --> Files
    Worker --> OCR[Indra OCR service]
    Worker --> LLM[llama.cpp / Qwen3 4B]
    Worker --> DB
    Worker --> Search[(Qdrant)]
    API --> Search
```

Four Dockerfiles in [`deploy/`](deploy/) define **frontend, backend, OCR, and LLM** images. API, worker, and scheduler share the backend image; PostgreSQL, Redis, and Qdrant use upstream images—nine Compose services in total. The backend contains neither Indra nor frontend build assets.

## Models and technologies

| Purpose | Model / technology | Technique and reason |
|---|---|---|
| OCR | `datalab-to/indra-ocr`, default variant; ONNX Runtime CPU | Recognizes rendered pages and returns text, line bounding boxes, and confidence. Orientation correction, grayscale, and autocontrast prepare images. |
| Invoice extraction | **Qwen3-4B-Instruct-2507**, **Q4_K_M GGUF**, served by **llama.cpp** | Quantized local inference with JSON-schema-constrained output; Pydantic and source-quotation checks validate results. GGUF comes from `bartowski/Qwen_Qwen3-4B-Instruct-2507-GGUF`. |
| Semantic embeddings | `BAAI/bge-small-en-v1.5` through FastEmbed | 384-dimensional dense vectors capture meaning beyond exact words. |
| Keyword retrieval | `Qdrant/bm25` through FastEmbed | Sparse vectors with IDF adjustment retain exact-term relevance. |
| Reranking | `Xenova/ms-marco-MiniLM-L-6-v2` | A local ONNX cross-encoder scores query/passage pairs after retrieval. |
| Vector database | **Qdrant**, cosine similarity + sparse vectors | Combines dense and keyword candidates using **reciprocal rank fusion (RRF)** before reranking. |
| Application | FastAPI, Pydantic, SQLAlchemy; React/TypeScript, Nginx | Typed REST contracts, persistence, and a separate browser review interface. |
| Jobs and storage | Celery + Redis; PostgreSQL | Background processing, retries, structured records, and correction history. |

**Why local:** control over inference and document data, no hosted-provider token quotas or per-token charges. We use ONNX Runtime and llama.cpp; **OpenVINO is not enabled**. Models are downloaded separately, mounted read-only, and excluded from Git. See [model setup](README.md#3-download-all-models) and [model/license details](docs/ai-disclosure.md).

## Processing pipeline

1. **Upload:** authenticate with the workspace key, validate size/type, store the source, compute SHA-256, and enqueue work. Identical files reuse their existing record.
2. **Read:** `pypdf` extracts usable digital text; `pypdfium2` renders scanned/mixed PDFs at 200 DPI. Pillow handles images/TIFF frames; `openpyxl`, `xlrd`, and CSV readers preserve spreadsheet cell references.
3. **OCR:** the worker sends one PNG page to the independent service over authenticated HTTP. Indra loads once and serializes inference. Text, evidence, and page errors are checkpointed separately.
4. **Extract:** recognized spreadsheet layouts use deterministic cell extraction. Other page groups go to Qwen with a JSON schema and exact-source instructions. Missing/unsupported values remain null or uncertain; malformed/truncated output is rejected.
5. **Validate:** `Decimal` arithmetic checks quantity × price, line sums, subtotal/tax/discount/shipping, and currency tolerances. Normalized supplier/invoice identities detect duplicates; comparisons report incomplete evidence when fields are missing.
6. **Review and index:** persist invoices/issues, index source text and current fields, and expose results in the UI. Versioned corrections record before/after values and a reason, then trigger revalidation and reindexing.

Implementation: [`processing.py`](app/processing.py), [`ocr.py`](app/ocr.py), [`structured.py`](app/structured.py), [`extraction.py`](app/extraction.py), [`validation.py`](app/validation.py), and [`jobs.py`](app/jobs.py).

## Search strategy

**Exact invoice number → PostgreSQL lookup. Otherwise, hybrid mode → dense top 30 + BM25 top 30 → RRF → rerank top 20 → return top 10 by default.**

Source chunks contain up to 250 words with a 200-word stride, preserving page references. Corrected invoice fields are indexed too. Search supports document filters, up to 20 returned results, and optional reranking. PostgreSQL provides B-tree invoice-number and GIN full-text indexes for exact/keyword paths. Qdrant is rebuildable from stored records.

Small local models, bounded candidate sets, and exact-match shortcuts limit search work. Reranking improves relevance but adds latency; it is not itself a speed optimization. See [`search.py`](app/search.py).

## Data model and reliability

PostgreSQL is authoritative. Each document has many pages, invoices, and audit events; the schema is defined in [`db.py`](app/db.py).

| Table | Principal fields and constraints |
|---|---|
| `documents` | `id` PK; filename/path, SHA-256, status, page counts, generation, index status, errors, timestamps |
| `pages` | `id` PK, `document_id` FK; page number, source/sheet, text, evidence, error, extraction checkpoint; unique `(document_id, number)` |
| `invoices` | `id` PK, `document_id` FK; ordinal, identity/number, searchable text, JSON fields/issues, correction version; unique `(document_id, ordinal)` |
| `events` | `id` PK, `document_id` FK; event type, JSON details, timestamp; includes correction snapshots |

Original files and database/queue/index state use persistent Docker volumes. Successful page/group checkpoints allow retries to skip completed work and preserve manual edits. Generation checks and row locks prevent superseded workers from overwriting newer results; optimistic invoice versions reject stale corrections with HTTP 409.

Document status progresses through `queued → processing → extracting → completed/review`, with `partial` or `failed` for errors. Indexing has its own status, so search failures do not discard extraction results. Celery uses late acknowledgements and worker-loss redelivery; the scheduler checks every minute for jobs inactive for 30 minutes. Initial tables/indexes are created automatically; future schema changes need migrations.

## Deployment and practical limits

[Compose](compose.yaml) connects services internally as `api:8000`, `ocr:8081`, and `llm:8080`. Host ports are frontend **8000**, API **8001**, OCR **18081**, and LLM **18080**, all bound to localhost. Nginx proxies browser requests and refreshes Docker DNS. Workers wait for OCR/LLM readiness.

Compose reads the workspace key and PostgreSQL password from `.env`; its internal URLs are explicit in Compose. Host Python tools use `.env` localhost URLs. The shared key protects API/OCR requests; this is a private team workspace, not a multitenant public deployment.

The LLM uses a **16,384-token context**, **6,000-token output cap**, **six CPU threads**, and **one inference slot**. Two Celery workers share that capacity. Saved CPU measurements took about **50 seconds per representative invoice**; local operation removes provider quotas, not hardware/context limits. Complex layouts, spreadsheet continuation, handwriting, and multilingual retrieval need broader evaluation.

**Previously verified:** 49 tests passed, zero failures/skips, 85% Python statement coverage, real OCR/search and container integration checks, and the browser walkthrough. The small synthetic corpus does not establish production-scale accuracy or throughput. Details: [evaluation report](docs/evaluation.md). No tests were rerun for this documentation change.
