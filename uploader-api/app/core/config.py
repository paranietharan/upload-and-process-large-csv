
from functools import lru_cache
from pydantic import Field

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Student Import API"
    aws_region: str
    s3_bucket_name: str
    database_url: str
    import_batch_size: int = Field(1000, ge=1, le=10000)
    max_csv_bytes: int = Field(1073741824, ge=1)
    worker_poll_seconds: float = Field(5, ge=0.1)
    cors_origins: list[str] = []

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
