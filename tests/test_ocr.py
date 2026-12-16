import io
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import ocr, processing
from app.config import settings


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("API_KEY", "test-key")
    settings.cache_clear()
    result = SimpleNamespace(
        text="Invoice INV-42 Total 110",
        lines=[SimpleNamespace(text="Total 110", box=[1, 2, 30, 40], conf=0.95)],
    )
    monkeypatch.setattr(ocr, "engine", lambda: SimpleNamespace(ocr=lambda image: result))
    with TestClient(ocr.app, headers={"X-API-Key": "test-key"}) as transport:
        yield transport
    settings.cache_clear()


def png():
    content = io.BytesIO()
    Image.new("RGB", (20, 20), "white").save(content, format="PNG")
    return content.getvalue()


def test_service_preserves_page_and_evidence(client):
    assert client.get("/health").status_code == 200
    response = client.post("/recognize?number=7", files={"image": ("page.png", png(), "image/png")})
    assert response.status_code == 200
    page = response.json()
    assert page["number"] == 7
    assert page["source"] == "ocr"
    assert page["text"] == "Invoice INV-42 Total 110"
    assert page["evidence"] == [{"text": "Total 110", "bbox": [1, 2, 30, 40], "confidence": 0.95}]


def test_service_rejects_unauthorized_and_invalid_images(client):
    assert (
        client.post(
            "/recognize", headers={"X-API-Key": "wrong"}, files={"image": ("page.png", png())}
        ).status_code
        == 401
    )
    assert client.post("/recognize", files={"image": ("page.png", b"broken")}).status_code == 422
    assert client.post("/recognize?number=0", files={"image": ("page.png", png())}).status_code == 422
    assert (
        client.post(
            "/recognize", headers={"Content-Length": str(ocr.MAX_REQUEST_BYTES + 1)}, content=b"x"
        ).status_code
        == 413
    )


def test_worker_calls_ocr_service(client, monkeypatch):
    monkeypatch.setattr(settings(), "ocr_url", "http://ocr:8081")

    def post(url, **kwargs):
        assert url == "http://ocr:8081/recognize"
        assert kwargs.pop("timeout") == settings().ocr_timeout
        return client.post("/recognize", **kwargs)

    monkeypatch.setattr(processing.httpx, "post", post)
    page = processing.recognize(Image.open(io.BytesIO(png())), 3)
    assert page.number == 3
    assert "INV-42" in page.text
    assert page.evidence[0]["confidence"] == 0.95


def test_remote_failure_is_visible_and_does_not_fall_back(tmp_path, monkeypatch):
    monkeypatch.setattr(settings(), "ocr_url", "http://ocr:8081")

    def unavailable(*args, **kwargs):
        raise httpx.ConnectError("OCR service unavailable")

    def unexpected(*args):
        pytest.fail("Remote failures must not silently load a local model")

    monkeypatch.setattr(processing.httpx, "post", unavailable)
    monkeypatch.setattr(ocr, "recognize_local", unexpected)
    path = tmp_path / "scan.png"
    path.write_bytes(png())
    page = next(processing.read_pages(path))
    assert page.source == "error"
    assert "OCR service unavailable" in page.error


def test_worker_rejects_wrong_page_from_ocr(monkeypatch):
    monkeypatch.setattr(settings(), "ocr_url", "http://ocr:8081")
    monkeypatch.setattr(
        processing.httpx,
        "post",
        lambda *a, **kw: httpx.Response(
            200,
            json={"number": 999, "source": "ocr", "text": "Wrong page"},
            request=httpx.Request("POST", "http://ocr:8081/recognize"),
        ),
    )
    with pytest.raises(ValueError, match="unexpected page"):
        processing.recognize(Image.open(io.BytesIO(png())), 1)
