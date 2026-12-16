# Evaluation report

Measured on 16 December 2026, using an AMD Ryzen 7 7700 (8 cores / 16 threads), approximately 30 GiB RAM, Linux, and CPU inference. llama.cpp used six CPU threads; Indra/FastEmbed used two. Model downloads and image builds are excluded from the timings below.

This document summarizes **previously completed runs**. No tests, benchmarks, or container startups were performed for the documentation update. The most recent saved JUnit report records 49 tests, 0 failures, 0 errors, and 0 skips in 15.060 seconds, starting at 12:35:28 on 16 December 2026 (Asia/Dhaka).

## Automated checks

- **49 tests passed**, including actual Indra OCR, actual Qdrant hybrid retrieval/reranking, and the new OCR HTTP service contract and failure handling.
- **85% Python statement coverage**. LLM boundary tests use explicit mock responses; the separate extraction evaluation below uses the real local model.
- Python lint and formatting checks passed.
- TypeScript type checking and the Vite production build passed.
- The real browser walkthrough passed all nine checks, including manual corrections, hybrid search, cross-checking and mobile overflow. No browser JavaScript exceptions were recorded.
- The four application images run as separate frontend, backend, OCR, and LLM services, alongside PostgreSQL, Redis, Qdrant, the worker, and scheduler. Compose readiness checks passed. The backend image was checked to contain neither Indra nor bundled frontend assets.
- A fresh synthetic PNG upload passed through the frontend proxy, backend worker, real OCR service, local Qwen extraction, validation, and Qdrant indexing. It preserved OCR page evidence and extracted invoice `INV-1042` with total `110`. The real browser walkthrough also passed against the separated containers.

This summary is kept for the Git submission. Raw JUnit output (`docs/test-results.xml`) and detailed extraction output (`docs/evaluation.json`) are local generated reports excluded by `.gitignore`; the README explains how to reproduce them.

### Results by test file

Counts below come from the individual cases in the saved JUnit XML, not a new test run.

| Test file | Passed | Main coverage |
|---|---:|---|
| [`test_processing.py`](../tests/test_processing.py) | 4 / 4 | Digital PDF page numbers, spreadsheet sheets/cells, CSV quoting/BOM, corrupt PDF handling |
| [`test_processing_extended.py`](../tests/test_processing_extended.py) | 7 / 7 | XLS, encrypted PDFs, page checkpoints, TIFF failure isolation, continuation flags, Excel dates, real Indra recognition |
| [`test_extraction_validation.py`](../tests/test_extraction_validation.py) | 16 / 16 | Arithmetic, missing values, invalid JSON, source grounding, dates/line items, conservative comparison, direct spreadsheet/register extraction, partial-invoice fallback |
| [`test_api_jobs.py`](../tests/test_api_jobs.py) | 14 / 14 | Authentication, upload/correction/audit, retry preservation, duplicate uploads, stale workers, batch isolation, corrected-field search, duplicate refresh, stalled-job recovery |
| [`test_ocr.py`](../tests/test_ocr.py) | 5 / 5 | OCR HTTP contract, page evidence, authorization/invalid input, worker requests, visible service failure, wrong-page rejection |
| [`test_search.py`](../tests/test_search.py) | 3 / 3 | Rank fusion, chunk references, real hybrid retrieval and correction reindexing |
| **Total** | **49 / 49** | **0 failures, 0 errors, 0 skips; 85% statement coverage** |

The OCR HTTP contract tests use a controlled engine response. The suite's separate real-Indra test and the real container smoke check below verify actual model execution. Similarly, automated LLM boundary tests use controlled responses; extraction accuracy comes from the separately recorded real-Qwen evaluation.

### Browser and container results

| Previously executed check | Result | Evidence |
|---|---|---|
| Browser login, multi-upload, processing, source review, correction, search, comparison, mobile overflow, and JavaScript errors | 9 / 9 checks passed; no browser exceptions | [`walkthrough.webm`](walkthrough.webm); generated assertion JSON at `test-results/browser/results.json` |
| Fresh `ocr-service-check.png` upload | Passed frontend proxy → worker → real OCR → local LLM → validation → Qdrant indexing; OCR page source retained; invoice `INV-1042`, total `110` | Recorded local report at `test-results/container-integration.json` |
| Frontend routing after final DNS configuration | `/`, `/api/health`, `/docs`, `/openapi.json`, and `/api/documents?limit=1` returned 200; invalid workspace key returned 401 | Previously inspected command output |
| Container readiness and image separation | Compose startup checks passed; backend contained neither Indra nor frontend assets | Previously inspected Compose and backend-image output |
| Python style and frontend build | Ruff checks/formatting, TypeScript checking, and Vite build passed | Previously inspected command output |

The scanned-invoice smoke check took 95.5 seconds including queueing while other work was running; it is not an isolated inference benchmark. Generated `test-results/` files are ignored by Git. Their results are summarized here for repository readers; the evaluation summary and video under `docs/` are included; raw JUnit XML and extraction JSON remain local. The smoke upload used the same synthetic invoice image with fresh PNG metadata to avoid hash-based upload reuse.

## Labeled extraction dataset

The fixture generator creates 11 valid documents plus one intentionally corrupted PDF. Ten valid fixtures represent the same synthetic invoice across formats; the eleventh intentionally omits financial fields. This is a reproducible smoke benchmark, **not an estimate of real-world invoice accuracy**. It does not cover varied suppliers, handwriting, multilingual retrieval, complex taxes, or realistic invoice-layout diversity. The timings below are retained from the original in-process OCR evaluation; the container integration checks above verify the subsequent service separation without claiming a fresh full-corpus timing benchmark.

| Measure | Result |
|---|---:|
| Exact normalized header fields | 88 / 88 (100%) |
| Valid documents returning a structured invoice | 11 / 11 (100%) |
| Failure rate among valid fixtures | 0 / 11 |
| Intentionally corrupted PDFs rejected | 1 / 1 |
| Expected single-invoice count | 11 / 11 |
| Mean end-to-end processing time across valid fixtures | 32.76 s |

Header accuracy covers invoice number, date, supplier, customer, subtotal, tax, total and currency. Expected absent values count as correct only when absent. Numeric equality uses Decimal, not string formatting. Line items and source references are included in the raw output for inspection; the 88-field metric is specifically **header accuracy**.

**Evaluation history:** the initial full run scored 86/88 header fields (97.73%) and processed 10/11 valid documents. The model returned an empty array for the missing-fields fixture. A narrowly scoped fallback now preserves uniquely and explicitly labeled invoice identifiers/suppliers without inventing absent amounts. That fixture was rerun successfully; the unaffected measurements were retained. `evaluation.json` records the incremental method and initial summary. This is not presented as a fresh, independent holdout evaluation.

| Evaluated filename | Format/scenario | Outcome | End-to-end time | Header fields |
|---|---|---|---:|---:|
| `invoice.pdf` | Digital PDF | Extracted | 53.530 s | 8 / 8 |
| `invoice.png` | PNG image | Extracted | 51.946 s | 8 / 8 |
| `invoice.jpg` | JPEG image | Extracted | 50.796 s | 8 / 8 |
| `invoice.tiff` | TIFF image | Extracted | 50.700 s | 8 / 8 |
| `scanned.pdf` | Image-based PDF | Extracted | 50.165 s | 8 / 8 |
| `degraded.png` | Rotated/blurred scan | Extracted | 50.405 s | 8 / 8 |
| `multipage.tiff` | Multiple TIFF frames | Extracted | 51.910 s | 8 / 8 |
| `invoice.xlsx` | Excel workbook | Extracted | 0.004 s | 8 / 8 |
| `invoice.xls` | Legacy Excel workbook | Extracted | 0.004 s | 8 / 8 |
| `invoice.csv` | CSV key/value fields | Extracted | 0.001 s | 8 / 8 |
| `missing-fields.pdf` | Incomplete invoice, focused retest | Explicit identifier/supplier retained; other scored fields null | 0.892 s | 8 / 8 |
| `corrupt.pdf` | Intentionally invalid PDF | Correctly rejected: stream ended unexpectedly | 0.000 s (rounded) | Not applicable |

The ten main fixtures describe `INV-1042`, supplier `Acme Services`, customer `Northstar Ltd`, date `2026-12-01`, subtotal `100.00`, tax `10.00`, total `110.00`, and currency `USD`. Eight line-item-bearing fixtures also contain Consulting, quantity 2, unit price 50, and amount 100. The CSV and XLS fixtures contain header fields only. Missing fields and missing line items can still trigger application review; extraction success does not mean every document is automatically approved by financial validation.

The spreadsheet results use direct cell extraction. The PDF/image results include OCR where necessary and real Qwen 4B generation. **The LLM is the throughput bottleneck on this CPU.** Roughly 50 seconds per representative invoice does not meet a thousands-of-invoices-per-day target on one worker host; production throughput requires additional capacity, a smaller evaluated model, GPU offload, or more validated template parsers. No large-scale throughput claim is made.

## Large PDF and search measurements

- A generated **1,000-page digital PDF**, with one short text line per page, yielded all 1,000 text pages in **0.367 s** (approximately 2,724 pages/s). This measures text ingestion only: it excludes OCR, LLM extraction, queueing, indexing, and complex PDF layouts. It is **not** the time to fully process a 1,000-page business document.
- Four synthetic search topics, eight labeled queries: **Recall@3 = 1.0**, **MRR = 1.0**.
- Mean hybrid search + MiniLM reranking latency: **17.53 ms**; sampled p95: **18.21 ms**. Indexing the four small documents took **0.411 s**.
- These are warm, local, small-corpus search measurements. They do not establish latency at production scale or under concurrent ingestion.

## Reproduce

```bash
# From the repository root after the README dependency/model setup:
docker compose up -d qdrant llm
RUN_MODEL_TESTS=1 RUN_SEARCH_TESTS=1 OCR_URL= \
  INDRA_OCR_MODEL_DIR="$PWD/models/indra" \
  QDRANT_URL=http://localhost:16333 HF_HUB_OFFLINE=1 \
  pytest -q --cov=app --junitxml=docs/test-results.xml

OCR_URL= LLM_URL=http://localhost:18080/v1 python scripts/evaluate.py
QDRANT_URL=http://localhost:16333 HF_HUB_OFFLINE=1 \
  python scripts/evaluate.py --search-only

# Retest a single case, explicitly retaining other results:
OCR_URL= LLM_URL=http://localhost:18080/v1 python scripts/evaluate.py \
  --dataset test-results/fixtures --only missing-fields.pdf
```

The generator and labels live in `scripts/evaluate.py`; generated fixtures and `labels.json` are placed under `test-results/fixtures/`. Supply an independently labeled corpus with `--dataset` for a meaningful generalization evaluation.

## Recorded walkthrough

Browser recording is produced by `scripts/walkthrough.py` using real API calls, not mocked network responses. It exercises login, multi-file upload, processing, source review, manual correction, hybrid search, comparison, and a mobile overflow check.

**Recorded and verified:** [Watch the walkthrough](walkthrough.webm). Each run creates fresh synthetic invoice identifiers so it exercises real background processing rather than only duplicate-upload reuse.

```bash
pip install -c requirements.lock -e '.[dev,ocr]'
docker compose up -d --wait --wait-timeout 180
python scripts/evaluate.py --generate-only
PLAYWRIGHT_BROWSERS_PATH="$PWD/models/playwright" python -m playwright install ffmpeg
PLAYWRIGHT_BROWSERS_PATH="$PWD/models/playwright" python scripts/walkthrough.py
```

The script uses `/opt/google/chrome/chrome`; set `CHROME_PATH` for another installed Chrome/Chromium. The recording is saved to `docs/walkthrough.webm`; browser screenshots and assertions go to the ignored `test-results/browser/` directory.

## Delivery boundary

Source files, setup instructions, architecture/schema, API/frontend, all format pipelines, tests, measured evaluation, prompts and AI disclosure are included. Model weights, private environment configuration, and generated working artifacts are downloaded or created locally as documented in the README. Verification was performed on localhost; no external production deployment or production-scale workload was verified.
