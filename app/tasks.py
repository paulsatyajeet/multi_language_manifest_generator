import logging
import uuid

from app.celery_app import celery_app
from app.config import get_settings
from app.database import SessionLocal
from app.models import SmartUrlRecord
from app.services import process_all_manifests

logger = logging.getLogger(__name__)


@celery_app.task(name="process_smart_url")
def process_smart_url(record_id: str) -> None:
    db = SessionLocal()
    try:
        record = db.get(SmartUrlRecord, uuid.UUID(record_id))
        if record is None:
            logger.error("Record %s no longer exists", record_id)
            return
        record.status = "processing"
        record.error = None
        db.commit()

        settings = get_settings()
        requested_url, source_urls, results = process_all_manifests(
            record.smart_url, settings, preview_run_id=record_id
        )
        record.requested_url = requested_url
        record.source_manifest_urls = source_urls
        record.manifest_results = results
        record.status = "dry_run_completed" if settings.s3_dry_run else "completed"
        db.commit()
    except Exception as exc:
        db.rollback()
        record = db.get(SmartUrlRecord, uuid.UUID(record_id))
        if record is not None:
            record.status = "failed"
            record.error = str(exc)[:4000]
            db.commit()
        logger.exception("Failed to process record %s", record_id)
        raise
    finally:
        db.close()
