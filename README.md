# LedgerLens

A local document intelligence application for **AI Engineer Task 1.3**. Upload PDF, JPG, PNG, TIFF, XLSX, XLS, or CSV files; extract invoice JSON; check financial arithmetic; review and correct fields; compare documents; and search their contents.

**Previously verified:** 49 tests passed, 0 failures, 0 skips, with 85% Python statement coverage. The real browser workflow and a scanned-invoice workflow across the separated containers also passed. These are saved results, not tests run during this documentation update. See [test results and evaluated files](docs/evaluation.md).

- [Architecture and data flow](architecture.md)
- [Evaluation and limitations](docs/evaluation.md)
- [Recorded walkthrough](docs/walkthrough.webm)
- [Prompts, model licenses, and AI development disclosure](docs/ai-disclosure.md)

## Technology and assessment coverage

| Task | Implementation |
|---|---|
| 1 · Document processing | Native PDF text, independent Indra OCR service, multi-frame TIFF, XLSX/XLS/CSV readers, page checkpoints and visible errors |
| 2 · AI extraction | Local Qwen3 4B through llama.cpp, schema-constrained JSON, source quotations, missing-value handling, direct extraction for known spreadsheet layouts |
| 3 · Validation | Decimal arithmetic, line-item and invoice totals, duplicate identification, PDF/PDF and PDF/spreadsheet reconciliation |
| 4 · API | FastAPI upload, status, results, source download, corrections, retries, search and comparison; Celery background jobs |
| 5 · Storage and search | PostgreSQL records and audit history; Qdrant dense + BM25 retrieval, reciprocal rank fusion and MiniLM reranking |
| 6 · Frontend | React/TypeScript review workspace, served separately by Nginx |
| 7 · Verification | Regression tests, real OCR/search checks, labeled synthetic extraction dataset, saved browser recording |

We chose **Qwen3-4B-Instruct-2507, Q4_K_M quantization, served by llama.cpp** for control over model files, inference settings, and document processing. OCR, extraction, embeddings, and reranking run locally. No hosted LLM account, provider token quota, provider rate limit, or per-token API charge is involved.

Local inference still has limits: the LLM server has a 16,384-token context, extraction requests cap output at 6,000 tokens, and throughput depends on hardware. The recorded CPU evaluation took about 50 seconds per representative PDF/image invoice. Explicit spreadsheet layouts can bypass the LLM. Indra uses ONNX Runtime; OpenVINO is not enabled in this implementation.

## Requirements

- Git, Docker Engine/Desktop with **Docker Compose v2**, and Python **3.12** with `venv` support.
- At least **12 GB free disk space** for models, Python dependencies, images, and build cache; allow additional space for documents.
- Preferably **16 GB or more RAM** available to the application; evaluation used approximately 30 GiB. No GPU is required.
- Internet access for initial dependency, image, and model downloads. Processing uses local assets once setup is complete.
- Node 22+ is only needed for frontend development outside Docker.

The recorded environment was Linux x86-64. Commands below use Bash; on Windows use WSL2 with Docker integration. Other platforms have not been independently verified. The synthetic fixture generator expects the DejaVu Sans font at `/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf`; on Ubuntu/Debian install `fonts-dejavu-core` if it is missing.

## Clone and run

### 1. Clone and install the Python setup tools

Replace the placeholder URL with this repository's GitHub clone URL:

```bash
git clone https://github.com/YOUR_USERNAME/YOUR_REPOSITORY.git ledgerlens
cd ledgerlens
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.lock
python -m pip install --no-deps -e .
```

Run subsequent commands from the repository root, with this virtual environment active. The host Python environment downloads models and runs optional evaluations; the application itself runs in Docker.

### 2. Create `.env`

```bash
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Copy the generated value into `API_KEY` in `.env`. Do not overwrite an existing `.env` when returning to an installation. The full template and variable explanations are in [Environment configuration](#environment-configuration).

`API_KEY` is this application's workspace password, entered in the browser and shared with the OCR service. It is **not** a Groq, OpenAI, or Hugging Face key. No external LLM API key is required.

### 3. Download all models

```bash
python scripts/download_models.py
```

Wait for **`All models ready`** before starting containers. This downloads several gigabytes into `models/`:

| Purpose | Model/assets | Destination |
|---|---|---|
| Invoice extraction | `bartowski/Qwen_Qwen3-4B-Instruct-2507-GGUF` | `models/Qwen_Qwen3-4B-Instruct-2507-Q4_K_M.gguf` |
| OCR | `datalab-to/indra-ocr` | `models/indra/` |
| Semantic retrieval | `BAAI/bge-small-en-v1.5` | FastEmbed cache under `models/` |
| Keyword retrieval | `Qdrant/bm25` assets | FastEmbed cache under `models/` |
| Reranking | `Xenova/ms-marco-MiniLM-L-6-v2` | FastEmbed cache under `models/` |

The script pins the Indra and Qwen revisions. If a download is interrupted, rerun the same command; cached assets are reused. Keep the GGUF filename unchanged because Compose mounts that exact file.

**Model weights are not stored in GitHub.** `.gitignore` excludes `models/`, `.env`, uploaded data, dependency directories, and generated working artifacts. Every evaluator downloads their own model assets using this script. Keep source code (including `tests/`), Dockerfiles, dependency manifests/lockfiles, `.env.example`, `architecture.md`, and the selected submission documents. The `docs/` allowlist keeps `evaluation.md`, `ai-disclosure.md`, and `walkthrough.webm`; raw XML/JSON reports remain local.

### 4. Build and start

```bash
docker compose up --build -d --wait --wait-timeout 180
docker compose ps
```

Open **http://localhost:8000** and enter the `API_KEY` from `.env`. Interactive API documentation is at **http://localhost:8000/docs**. Models load during startup; a slow machine may need a longer wait timeout.

```bash
curl http://localhost:8000/api/health
docker compose logs --tail=100 api worker ocr llm
```

The health request should return a JSON object with `status: "ok"`. The frontend, API, OCR, and LLM have health checks; workers wait for OCR and LLM readiness. PostgreSQL tables are created automatically by the API on first startup.

### 5. Try the app with sample files

Generate the synthetic samples without running inference or an evaluation:

```bash
python scripts/evaluate.py --generate-only
```

Files and expected labels appear in `test-results/fixtures/`. Try this sequence:

1. Upload `invoice.xlsx` for the direct spreadsheet extraction path, or `invoice.pdf` for local LLM extraction.
2. Upload `invoice.png` or `scanned.pdf` to exercise the separate OCR service.
3. Review the extracted invoice, source text, validation issues, and history. The main fixture has invoice number `INV-1042`, subtotal `100.00`, tax `10.00`, total `110.00`, and currency `USD`.
4. Search for `INV-1042` for exact lookup, then `consulting services` for semantic retrieval.
5. Compare documents, or edit a field with a correction reason and inspect the history.
6. Upload `missing-fields.pdf` to inspect null values, and `corrupt.pdf` to see a visible processing failure.

The samples deliberately reuse the same invoice identity, so uploading several formats may flag duplicates. CSV/XLS samples contain header fields only; review or incomplete-comparison outcomes are expected when line items are missing. Re-uploading an identical file returns its existing record.

## Environment configuration

Start from [.env.example](.env.example). Example contents, with a placeholder secret:

```dotenv
API_KEY=replace-with-your-generated-random-key
POSTGRES_PASSWORD=ledgerlens
DATABASE_URL=postgresql+psycopg://ledgerlens:ledgerlens@localhost:15432/ledgerlens
REDIS_URL=redis://localhost:16379/0
QDRANT_URL=http://localhost:16333
LLM_URL=http://localhost:18080/v1
LLM_MODEL=invoice-extractor
LLM_API_KEY=local
OCR_URL=http://localhost:18081
OCR_TIMEOUT=180
OCR_THREADS=2
OCR_VARIANT=default
INDRA_OCR_MODEL_DIR=models/indra
SEARCH_ENABLED=true
DATA_DIR=data
MODEL_CACHE=models
```

| Variable | Meaning |
|---|---|
| `API_KEY` | Required random workspace secret. Used by the browser/API and worker/OCR requests. Keep it private. |
| `POSTGRES_PASSWORD` | Compose database password for the local assessment setup. If changed before first startup, also update the password inside the host `DATABASE_URL`. |
| `DATABASE_URL` | SQLAlchemy connection for host-side Python tools. The default connects to the Compose PostgreSQL port. |
| `REDIS_URL` | Celery broker address for host-side workers. |
| `QDRANT_URL` | Vector database address for host-side search and evaluation. |
| `LLM_URL` | OpenAI-compatible base URL for the local llama.cpp server, including `/v1`. |
| `LLM_MODEL` | `invoice-extractor` is the alias configured by the LLM Dockerfile, not a model download name. |
| `LLM_API_KEY` | `local` is a compatibility placeholder; the local llama.cpp server has no hosted-provider account. |
| `OCR_URL` | OCR HTTP service address. Set it to an empty value only when deliberately using in-process OCR for Python tests/evaluation. |
| `OCR_TIMEOUT` | OCR request timeout in seconds. |
| `OCR_THREADS`, `OCR_VARIANT` | Local OCR execution settings; defaults are two threads and the `default` model variant. |
| `INDRA_OCR_MODEL_DIR` | Indra assets for in-process Python use. An absolute path is useful when running outside the repository root. |
| `SEARCH_ENABLED` | Enable indexing and semantic search in host-side processes. |
| `DATA_DIR`, `MODEL_CACHE` | Host directories for uploads/local state and downloaded search models. |

**Docker and host settings are different:** Compose reads `API_KEY` and `POSTGRES_PASSWORD` from `.env`, then explicitly sets internal service URLs and model paths in [compose.yaml](compose.yaml). For example, the worker uses `http://ocr:8081`, not `localhost:18081`. Other `.env` entries configure Python commands run on the host; they do not automatically override the corresponding values hardcoded in Compose. Change the relevant service's `environment` block to customize its container settings.

Changing `POSTGRES_PASSWORD` does not reset credentials in an already initialized PostgreSQL volume. Keep the existing password when reusing its data. The application is a private, shared-key assessment workspace, not a multitenant public service.

## Containers, ports, and lifecycle

| Service | Image definition | Host port | Purpose |
|---|---|---:|---|
| `frontend` | [frontend.Dockerfile](deploy/frontend.Dockerfile) | 8000 | React assets and same-origin Nginx API proxy |
| `api` | [backend.Dockerfile](deploy/backend.Dockerfile) | 8001 | Direct FastAPI access |
| `worker`, `scheduler` | Same backend image | None | Document jobs and stalled-job recovery |
| `ocr` | [ocr.Dockerfile](deploy/ocr.Dockerfile) | 18081 | Independent Indra service |
| `llm` | [llm.Dockerfile](deploy/llm.Dockerfile) | 18080 | Local Qwen inference |
| `postgres` | PostgreSQL 17 | 15432 | Records, extracted fields, and audit history |
| `redis` | Redis 7 | 16379 | Background-job queue |
| `qdrant` | Qdrant v1.20.1 | 16333 | Hybrid retrieval index |

All published ports bind to localhost. Model assets are mounted read-only. Document, PostgreSQL, Redis, and Qdrant data use named volumes; the OCR and LLM images do not contain model weights.

```bash
# Stop containers while preserving them and all data:
docker compose stop
# Start an existing installation again:
docker compose up -d --wait --wait-timeout 180
# Follow processing logs; Ctrl+C exits only the log viewer:
docker compose logs -f worker ocr llm
# Remove containers/network, while keeping persistent volumes:
docker compose down
```

Do not add `--volumes` to `down` unless you intend to delete stored data.

For frontend, OCR, or LLM code changes, rebuild that service with `docker compose up --build -d frontend` (replace `frontend` with `ocr` or `llm`). For backend changes, rebuild all consumers with `docker compose up --build -d api worker scheduler`. The frontend proxy refreshes Docker DNS so it can reconnect after backend replacement.

## How to run tests and evaluations

These commands are for someone reproducing the saved checks. They were **not executed again for this documentation update**. Run from the repository root with the virtual environment active:

```bash
python -m pip install -c requirements.lock -e '.[dev,ocr]'
```

### Automated suite without live model services

```bash
RUN_MODEL_TESTS= RUN_SEARCH_TESTS= OCR_URL= python -m pytest -q
```

The two opt-in real OCR/search tests are skipped in this mode. API/job tests use temporary SQLite databases and explicit LLM test responses; they do not need a running extraction server.

### Full suite with real OCR and search

Download models first and start Qdrant. Indra runs in-process for this suite:

```bash
docker compose up -d qdrant
RUN_MODEL_TESTS=1 RUN_SEARCH_TESTS=1 OCR_URL= \
  INDRA_OCR_MODEL_DIR="$PWD/models/indra" \
  QDRANT_URL=http://localhost:16333 HF_HUB_OFFLINE=1 \
  python -m pytest -q --cov=app --cov-report=term-missing \
  --junitxml=docs/test-results.xml
```

This command writes a local JUnit report, excluded from Git. The previous run passed **49/49** tests in **15.06 seconds**, with **85% coverage**. LLM responses in these tests are controlled test data; actual Qwen extraction is measured separately below.

### Real-model extraction evaluation

With the full Compose stack running:

```bash
# Local OCR + actual llama.cpp extraction, matching the original benchmark path:
OCR_URL= LLM_URL=http://localhost:18080/v1 python scripts/evaluate.py
# Use the separate OCR container instead:
OCR_URL=http://localhost:18081 LLM_URL=http://localhost:18080/v1 python scripts/evaluate.py
# Evaluate your own files and labels.json:
OCR_URL= LLM_URL=http://localhost:18080/v1 \
  python scripts/evaluate.py --dataset /path/to/dataset
# Small hybrid-search benchmark:
QDRANT_URL=http://localhost:16333 HF_HUB_OFFLINE=1 \
  python scripts/evaluate.py --search-only
```

These commands update the local, Git-ignored `docs/evaluation.json`. The generated dataset has 11 valid documents and one intentionally corrupt PDF. Its saved result is **88/88 correct header fields**, **11/11 valid documents extracted**, and **1/1 corrupt files rejected**, following a focused retest of the missing-fields case. This small synthetic result is not a production accuracy claim. See [per-file results and evaluation history](docs/evaluation.md).

### Browser walkthrough and static checks

The browser walkthrough uses the running full stack, creates fresh synthetic uploads, makes a demonstrative correction, and saves a video:

```bash
python scripts/evaluate.py --generate-only
PLAYWRIGHT_BROWSERS_PATH="$PWD/models/playwright" python -m playwright install ffmpeg
PLAYWRIGHT_BROWSERS_PATH="$PWD/models/playwright" python scripts/walkthrough.py
```

Install Chrome/Chromium first. The script defaults to `/opt/google/chrome/chrome`; set `CHROME_PATH` to your installed browser executable if different. Set `APP_URL` if the frontend is not at `http://127.0.0.1:8000`. Output is `docs/walkthrough.webm`; screenshots and assertion JSON go under ignored `test-results/browser/`.

```bash
ruff check app tests scripts
ruff format --check app tests scripts
# Docker builds also run TypeScript checking and the frontend production build:
docker compose build frontend
```

## Saved verification files

| File | Existing evidence |
|---|---|
| `docs/test-results.xml` (local, ignored) | Generated JUnit details; the previous 49-test result is summarized in `docs/evaluation.md` |
| [docs/evaluation.md](docs/evaluation.md) | Coverage, counts by test file, per-document results, browser/container checks, methodology and limits |
| `docs/evaluation.json` (local, ignored) | Generated extraction details and benchmark measurements; reproducible using the evaluation commands |
| [docs/walkthrough.webm](docs/walkthrough.webm) | Recorded real UI workflow against the separated services |

## What to include in GitHub

- **Keep:** `app/` (including `app/db.py`), `frontend/` source, `tests/`, `scripts/`, `deploy/`, `compose.yaml`, dependency manifests and lockfiles, `.env.example`, README, and `architecture.md`.
- **Keep from `docs/`:** `evaluation.md` for the measured test summary, `ai-disclosure.md` for prompts/disclosure, and `walkthrough.webm` for the required recording.
- **Ignore:** actual database files/dumps, uploads, model weights, private `.env` files, caches, installed dependencies, generated frontend builds, raw XML/JSON test reports, and working screenshots/videos under `test-results/`.

The database schema is source code in `app/db.py`; PostgreSQL starts through Compose and the API creates its tables. Reviewers download models and can generate synthetic sample documents, so an existing database dump is unnecessary. Docker named volumes are managed outside the repository. Keep test source because automated tests are an explicit assessment deliverable; a summary can replace committing every generated report, but cannot replace the tests themselves.

Ignore rules do not remove files that were already committed; inspect the staged file list before publishing. This workspace update prepares the submission files and does not publish a Git repository.

## Development outside Docker

Use the host URLs in `.env`. Stop overlapping Compose processes, then start supporting services:

```bash
docker compose stop frontend api worker scheduler
docker compose up -d postgres redis qdrant llm ocr
uvicorn app.main:app --reload --host 127.0.0.1 --port 8001
```

In separate terminals, from the repository root with the virtual environment active:

```bash
celery -A app.jobs:celery worker --loglevel=info --concurrency=2
```

```bash
mkdir -p data
celery -A app.jobs:celery beat --schedule=data/celerybeat-schedule
```

For frontend development with Node 22+:

```bash
cd frontend
npm ci
npm run dev
```

Open the Vite URL printed in the terminal. Its `/api` proxy targets port 8001. SQLite is available for development by setting `DATABASE_URL=sqlite:///data/ledgerlens.db`; PostgreSQL is the Compose default and supports the worker locking used by this deployment.

## API reference

Supply `X-API-Key: <your workspace key>` for application endpoints except `/api/health`. In the interactive API docs, enter the value in the endpoint's `x-api-key` header field.

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/api/documents` | Upload multipart `files`, up to 20 files |
| GET | `/api/documents` | List documents; supports `status`, `offset`, and `limit` |
| GET | `/api/documents/{id}` | Results, pages, and recent history; supports `page_offset` |
| GET | `/api/documents/{id}/file` | Download the original source |
| POST | `/api/documents/{id}/retry` | Resume failed or incomplete processing |
| PATCH | `/api/invoices/{id}` | Correct with `{version, data, reason}`; stale versions return 409 |
| POST | `/api/documents/{id}/reindex` | Rebuild a document's search index |
| GET | `/api/search?q=...&mode=hybrid` | Semantic + keyword retrieval; optional reranking |
| GET | `/api/search?q=...&mode=keyword` | Exact invoice-number or keyword lookup |
| POST | `/api/compare` | Reconcile `{left_id, right_id}` |

Search also accepts `document_id`, `limit` (1–20), and `rerank=false`. Default upload limits are 100 MB/file and 200 MB/request; processing limits are 2,000 pages, 100,000 rows/sheet, 40 megapixels/image, and 256 MB expanded XLSX content. Encrypted PDFs need an unlocked copy.

## Troubleshooting

| Symptom | Action |
|---|---|
| Workspace key rejected | Use `API_KEY` from your private `.env`. After changing it, recreate `api`, `worker`, `scheduler`, and `ocr` with `docker compose up -d api worker scheduler ocr`. |
| LLM/OCR will not become healthy | Finish `python scripts/download_models.py`; check `docker compose logs llm ocr`. Ensure the exact model paths exist. |
| Documents remain queued | Check `docker compose ps` and worker logs; confirm OCR/LLM readiness and Redis availability. |
| Document is `review` or `partial` | Inspect validation issues, source text, and page errors. Correct uncertain data or retry after resolving the processing failure. |
| Search fails but extraction exists | Check Qdrant and `index_status`; use keyword mode or the reindex endpoint. |
| Model extraction is slow | CPU extraction takes about 50 seconds/invoice in the saved benchmark. Queue time adds to this; two worker processes still share one LLM inference slot. |
| Port already allocated | Stop the conflicting service or adjust Compose host-port mappings and corresponding host URLs. |
| Disk full during build/download | Free disk space and retry. Keep model files and database volumes if you need the existing installation. |
| Fixture generation cannot load a font | Install `fonts-dejavu-core` on Ubuntu/Debian; the generator uses the Linux font path stated under Requirements. |

## Repository layout

```text
app/                # Readers, OCR service, extraction, validation, API, jobs, storage, search
frontend/src/       # React interface and API client
deploy/             # Four Dockerfiles and Nginx configuration
compose.yaml        # Service wiring, ports, health checks, and persistent volumes
scripts/            # Model downloads, fixture/evaluation runner, browser walkthrough
tests/              # Six test modules
requirements.lock   # Pinned Python environment and container dependency constraints
pyproject.toml      # Package metadata, runtime/optional dependencies, tooling settings
.env.example        # Public configuration template; copy to private .env
architecture.md     # System diagram, model choices, techniques, and database schema
docs/               # Included: evaluation summary, walkthrough video, AI disclosure
```

## Known limits

The tested corpus is small and synthetic. Source checks do not prove OCR digits are correct. Complex invoice boundaries, handwriting, multilingual retrieval, credit-note rules, and arbitrary spreadsheet continuation layouts need further evaluation or explicit review. A 1,000-page text-ingestion measurement is not a complete 1,000-page OCR/LLM benchmark. English retrieval models are the default, and the measured CPU LLM throughput is not sufficient for a thousands-of-invoices-per-day claim on this single host. See [evaluation](docs/evaluation.md) and [architecture](architecture.md) for the implementation boundaries.
