"""Configuration and upload guardrails for document_ingestion_service (:8011)."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

MAX_FILE_BYTES = 15 * 1024 * 1024  # 15 MiB hard ceiling
ALLOWED_EXTENSIONS: frozenset[str] = frozenset({"pdf", "png", "jpg", "webp"})
ALLOWED_MIME_TYPES: dict[str, str] = {
    "application/pdf": "pdf",
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "image/webp": "webp",
}


class DocumentIngestionSettings(BaseSettings):
    """Environment-backed settings for OCR, size limits, DB, Kafka, and offline mode."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    service_name: str = "document-ingestion-service"
    document_ingestion_port: int = 8011
    doc_max_file_bytes: int = Field(default=MAX_FILE_BYTES, ge=1, le=MAX_FILE_BYTES)
    doc_ocr_langs: str = "heb+eng"
    doc_ocr_backend: str = "mock"
    doc_offline_fallback: bool = True

    db_enabled: bool = False
    database_url: str = ""
    kafka_enabled: bool = False
    kafka_bootstrap_servers: str = "kafka:9092"
    rag_service_url: str = "http://rag-service:8003"

    jwt_secret_key: str = ""
    jwt_algorithm: str = "HS256"


@lru_cache
def get_document_settings() -> DocumentIngestionSettings:
    """Return cached DocumentIngestionSettings instance."""
    return DocumentIngestionSettings()
