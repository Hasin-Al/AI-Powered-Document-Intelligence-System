"""Independent Indra OCR service and optional in-process development adapter."""

import hmac
import io
from contextlib import asynccontextmanager
from functools import lru_cache
from threading import Lock

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse
from PIL import Image, ImageOps, UnidentifiedImageError

from app.config import settings
from app.schemas import PageData

Image.MAX_IMAGE_PIXELS = 40_000_000
MAX_REQUEST_BYTES = 128 * 1024 * 1024
inference_lock = Lock()


@lru_cache(maxsize=1)
def engine():
    import indra_ocr

    return indra_ocr.load(
        path=settings().indra_ocr_model_dir,
        threads=settings().ocr_threads,
        variant=settings().ocr_variant,
        math=False,
        furniture=True,
    )


def recognize_local(image: Image.Image, number: int) -> PageData:
    import numpy as np

    if image.width * image.height > Image.MAX_IMAGE_PIXELS:
        raise ValueError("Image exceeds the 40 megapixel limit")
    gray = ImageOps.autocontrast(ImageOps.exif_transpose(image).convert("L"))
    with inference_lock:
        result = engine().ocr(np.asarray(gray))
    evidence = [
        {"text": line.text, "bbox": [float(x) for x in line.box], "confidence": float(line.conf)}
        for line in result.lines
    ]
    return PageData(number=number, text=result.text, source="ocr", evidence=evidence)


@asynccontextmanager
async def lifespan(app):
    if not settings().api_key or settings().api_key == "replace-with-a-random-key":
        raise RuntimeError("Set API_KEY before starting the OCR service")
    engine()  # Health checks succeed only after the model is loaded.
    yield


app = FastAPI(title="LedgerLens OCR", lifespan=lifespan)


def authorize(x_api_key: str = Header(default="")):
    if not settings().api_key or not hmac.compare_digest(x_api_key, settings().api_key):
        raise HTTPException(401, "A valid workspace API key is required")


@app.middleware("http")
async def limit_request(request: Request, call_next):
    if request.method == "POST":
        try:
            size = int(request.headers.get("content-length", "-1"))
        except ValueError:
            size = -1
        if size < 0:
            return JSONResponse({"detail": "Valid Content-Length is required"}, status_code=411)
        if size > MAX_REQUEST_BYTES:
            return JSONResponse({"detail": "OCR request exceeds 128 MB"}, status_code=413)
    return await call_next(request)


@app.get("/health")
def health():
    return {"status": "ok", "model": "indra-ocr"}


@app.post("/recognize", response_model=PageData, dependencies=[Depends(authorize)])
def recognize(image: UploadFile, number: int = Query(1, ge=1)):
    content = image.file.read(MAX_REQUEST_BYTES + 1)
    if len(content) > MAX_REQUEST_BYTES:
        raise HTTPException(413, "OCR image exceeds 128 MB")
    try:
        with Image.open(io.BytesIO(content)) as page:
            if page.format != "PNG":
                raise HTTPException(422, "Send one rendered PNG page")
            return recognize_local(page, number)
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as exc:
        raise HTTPException(422, "Invalid image or image exceeds the 40 megapixel limit") from exc
