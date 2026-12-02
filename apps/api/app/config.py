from __future__ import annotations

import os
import secrets
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

StorageMode = Literal["local", "vercel_blob", "stateless_direct"]
RuntimeMode = Literal["local", "desktop", "vercel"]

_DEFAULT_EPHEMERAL_SECRET = secrets.token_hex(32)


class Settings(BaseSettings):
    """Runtime configuration loaded from DOCFORGE_* environment variables."""

    model_config = SettingsConfigDict(
        env_prefix="DOCFORGE_",
        env_file=".env",
        extra="ignore",
    )

    runtime: Literal["auto", "local", "desktop", "vercel"] = "auto"
    storage_mode: Literal["auto", "local", "vercel_blob", "stateless_direct"] = "auto"
    max_file_mb: int = 100
    max_batch_mb: int = 300
    job_ttl_seconds: int = 1200
    com_timeout_seconds: int = 120
    max_concurrent_jobs: int = 3
    session_secret: str = Field(default_factory=lambda: _DEFAULT_EPHEMERAL_SECRET)
    temp_root: str | None = None
    disable_com: bool = False
    cors_origins: str = "http://127.0.0.1:3000,http://localhost:3000"

    @property
    def is_vercel(self) -> bool:
        return os.environ.get("VERCEL") == "1" or self.runtime == "vercel"

    @property
    def resolved_runtime(self) -> RuntimeMode:
        if self.runtime != "auto":
            return self.runtime
        if os.environ.get("VERCEL") == "1":
            return "vercel"
        return "local"

    @property
    def resolved_storage_mode(self) -> StorageMode:
        if self.storage_mode != "auto":
            return self.storage_mode
        if os.environ.get("VERCEL") == "1":
            if os.environ.get("BLOB_READ_WRITE_TOKEN"):
                return "vercel_blob"
            return "stateless_direct"
        return "local"

    @property
    def work_dir(self) -> Path:
        base = Path(self.temp_root) if self.temp_root else Path(tempfile.gettempdir()) / "docforge_office"
        base.mkdir(parents=True, exist_ok=True)
        return base

    @property
    def max_file_bytes(self) -> int:
        return self.max_file_mb * 1024 * 1024

    @property
    def max_batch_bytes(self) -> int:
        return self.max_batch_mb * 1024 * 1024


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
