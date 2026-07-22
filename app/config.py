from functools import lru_cache
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Multi-language Manifest Generator"
    app_env: str = "development"
    log_level: str = "INFO"
    database_url: str
    celery_broker_url: str
    celery_result_backend: str

    aws_access_key_id: str
    aws_secret_access_key: str
    aws_session_token: str | None = None
    aws_region: str = "ap-south-1"
    s3_bucket: str
    s3_public_base_url: str | None = None
    s3_dry_run: bool = True
    manifest_preview_dir: str = "generated_manifests"

    smart_url_service_id: int = 10
    smart_url_us_token: str
    smart_url_request_timeout_seconds: float = Field(default=30, gt=0, le=120)
    allowed_smart_url_hosts: Annotated[tuple[str, ...], NoDecode] = ("surl.shemaroome.com",)
    allowed_manifest_hosts: Annotated[tuple[str, ...], NoDecode] = (
        "d2d4pnq18gbpm5.cloudfront.net",
    )

    @field_validator("allowed_smart_url_hosts", "allowed_manifest_hosts", mode="before")
    @classmethod
    def split_hosts(cls, value: object) -> object:
        if isinstance(value, str):
            return tuple(item.strip().lower() for item in value.split(",") if item.strip())
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
