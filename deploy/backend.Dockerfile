FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HF_HOME=/models/huggingface
WORKDIR /app
COPY requirements.lock pyproject.toml ./
COPY app/ app/
RUN pip install --no-cache-dir -c requirements.lock .
COPY scripts/ scripts/
RUN useradd --uid 10001 --create-home app && mkdir /data /models && chown app:app /data /models
USER app
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
