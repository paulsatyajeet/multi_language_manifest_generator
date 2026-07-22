import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import SmartUrlRecord, User
from app.schemas import SmartUrlRecordResponse, SmartUrlRequest
from app.tasks import process_smart_url

router = APIRouter()


@router.post(
    "/smart-url-records",
    response_model=SmartUrlRecordResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def create_smart_url_record(
    payload: SmartUrlRequest,
    user_id: int = Header(alias="X-User-ID", gt=0),
    db: Session = Depends(get_db),
) -> SmartUrlRecord:
    if db.get(User, user_id) is None:
        raise HTTPException(status_code=404, detail="User does not exist")

    record = SmartUrlRecord(user_id=user_id, smart_url=str(payload.smart_url), status="queued")
    db.add(record)
    db.commit()
    db.refresh(record)
    try:
        task = process_smart_url.delay(str(record.id))
    except Exception as exc:
        record.status = "failed"
        record.error = f"Could not enqueue Celery task: {exc}"[:4000]
        db.commit()
        raise HTTPException(status_code=503, detail="Task queue is unavailable") from exc
    record.celery_task_id = task.id
    db.commit()
    db.refresh(record)
    return record


@router.get("/smart-url-records/{record_id}", response_model=SmartUrlRecordResponse)
def get_smart_url_record(
    record_id: uuid.UUID,
    user_id: int = Header(alias="X-User-ID", gt=0),
    db: Session = Depends(get_db),
) -> SmartUrlRecord:
    record = db.get(SmartUrlRecord, record_id)
    if record is None or record.user_id != user_id:
        raise HTTPException(status_code=404, detail="Record does not exist")
    return record
