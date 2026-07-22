import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, HttpUrl


class SmartUrlRequest(BaseModel):
    smart_url: HttpUrl


class SmartUrlRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: int
    smart_url: str
    requested_url: str | None
    source_manifest_urls: list[str]
    manifest_results: list[dict[str, Any]]
    status: str
    celery_task_id: str | None
    error: str | None
    created_at: datetime
    updated_at: datetime
