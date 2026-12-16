FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 INDRA_OCR_MODEL_DIR=/models/indra
WORKDIR /app
COPY requirements.lock ./
RUN pip install --no-cache-dir -c requirements.lock fastapi uvicorn pydantic-settings python-multipart pillow indra-ocr
COPY app/__init__.py app/config.py app/schemas.py app/ocr.py app/
RUN useradd --uid 10001 --create-home app
USER app
EXPOSE 8081
CMD ["uvicorn", "app.ocr:app", "--host", "0.0.0.0", "--port", "8081"]
