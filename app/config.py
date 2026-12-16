from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str = "sqlite:///data/ledgerlens.db"
    redis_url: str = "redis://localhost:6379/0"
    qdrant_url: str = "http://localhost:6333"
    data_dir: Path = Path("data")
    api_key: str = ""
    llm_url: str = "http://localhost:8080/v1"
    llm_model: str = "invoice-extractor"
    llm_api_key: str = "local"
    llm_timeout: int = 180
    max_upload_mb: int = 100
    max_pages: int = 2000
    max_sheet_rows: int = 100000
    max_page_chars: int = 24000
    ocr_threads: int = 2
    ocr_url: str = ""
    ocr_timeout: int = 180
    ocr_variant: str = "default"
    indra_ocr_model_dir: str | None = None
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    reranker_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    model_cache: str = "models"
    search_enabled: bool = True
    eager_jobs: bool = False


@lru_cache
def settings() -> Settings:
    return Settings()
