from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration loaded from RAG_* environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="RAG_",
        extra="ignore",
    )

    data_dir: Path = Path("data")
    server_api_key: str | None = None
    bootstrap_admin_username: str | None = None
    bootstrap_admin_password: str | None = Field(default=None, repr=False)
    bootstrap_admin_display_name: str = "Administrator"
    session_ttl_hours: int = Field(default=24, ge=1, le=720)
    legacy_document_owner: Literal["public", "admin"] = "public"

    model_api_key: str = Field(default="", repr=False)
    model_base_url: str | None = None
    chat_api_key: str | None = Field(default=None, repr=False)
    chat_base_url: str | None = None
    embedding_api_key: str | None = Field(default=None, repr=False)
    embedding_base_url: str | None = None
    vision_api_key: str | None = Field(default=None, repr=False)
    vision_base_url: str | None = None
    chat_model: str = "your-chat-model"
    embedding_model: str = "your-embedding-model"
    vision_model: str | None = None
    request_timeout_seconds: float = 120.0

    embedding_batch_size: int = Field(default=64, ge=1, le=2048)
    semantic_breakpoint_percentile: float = Field(default=25.0, ge=0, le=100)
    semantic_min_chunk_chars: int = Field(default=300, ge=50)
    semantic_max_chunk_chars: int = Field(default=1600, ge=200)
    semantic_overlap_units: int = Field(default=1, ge=0, le=5)

    default_candidate_k: int = Field(default=40, ge=1, le=1000)
    default_top_k: int = Field(default=6, ge=1, le=100)
    rrf_k: int = Field(default=60, ge=1)

    upload_limit_mb: int = Field(default=50, ge=1, le=2048)
    zip_max_entries: int = Field(default=5000, ge=1)
    zip_max_uncompressed_mb: int = Field(default=250, ge=1)
    pdf_ocr_min_chars_per_page: int = Field(default=30, ge=0)

    @property
    def sqlite_path(self) -> Path:
        return self.data_dir / "rag.sqlite3"

    @property
    def faiss_path(self) -> Path:
        return self.data_dir / "faiss"

    def ensure_directories(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.faiss_path.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_directories()
    return settings
