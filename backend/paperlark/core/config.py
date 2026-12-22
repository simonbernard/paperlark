import os
from pathlib import Path

from pydantic import BaseModel, Field


class Settings(BaseModel):
    database_url: str = Field(min_length=1, repr=False)
    data_dir: Path = Path("/data")
    worker_poll_seconds: float = Field(default=2, gt=0)
    worker_lease_seconds: int = Field(default=60, ge=3)
    worker_max_attempts: int = Field(default=3, ge=1)
    vision_url: str = "http://ollama-cpu:11434"
    vision_model: str = Field(default="qwen3.5:9b", min_length=1)
    # Text calls use the same endpoint as vision calls.
    text_model: str = Field(default="qwen3.5:9b", min_length=1)
    embedding_model: str = Field(default="qwen3-embedding:0.6b", min_length=1)
    pipeline_tester_enabled: bool = False
    pipeline_upload_max_bytes: int = Field(default=50 * 1024 * 1024, ge=1)

    @classmethod
    def from_env(cls) -> "Settings":
        values = {
            "database_url": os.environ.get("DATABASE_URL"),
            "data_dir": os.environ.get("DATA_DIR", "/data"),
            "worker_poll_seconds": os.environ.get("WORKER_POLL_SECONDS", "2"),
            "worker_lease_seconds": os.environ.get("WORKER_LEASE_SECONDS", "60"),
            "worker_max_attempts": os.environ.get("WORKER_MAX_ATTEMPTS", "3"),
            "vision_url": os.environ.get("VISION_URL", "http://ollama-cpu:11434"),
            "vision_model": os.environ.get("VISION_MODEL", "qwen3.5:9b"),
            "text_model": os.environ.get("TEXT_MODEL", "qwen3.5:9b"),
            "embedding_model": os.environ.get("EMBEDDING_MODEL", "qwen3-embedding:0.6b"),
            "pipeline_tester_enabled": os.environ.get("PIPELINE_TESTER_ENABLED", "false"),
            "pipeline_upload_max_bytes": os.environ.get(
                "PIPELINE_UPLOAD_MAX_BYTES", str(50 * 1024 * 1024)
            ),
        }
        return cls.model_validate(values)
