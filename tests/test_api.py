from collections.abc import Generator
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import User


def test_api_verifies_user_and_enqueues_record() -> None:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)
    with testing_session() as db:
        db.add(User(id=1, name="Test user"))
        db.commit()

    def override_db() -> Generator[Session, None, None]:
        with testing_session() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as client:
            missing = client.post(
                "/api/v1/smart-url-records",
                headers={"X-User-ID": "99"},
                json={"smart_url": "https://surl.shemaroome.com/v2/smart_urls/abc"},
            )
            assert missing.status_code == 404

            with patch("app.api.process_smart_url.delay", return_value=Mock(id="task-123")):
                response = client.post(
                    "/api/v1/smart-url-records",
                    headers={"X-User-ID": "1"},
                    json={"smart_url": "https://surl.shemaroome.com/v2/smart_urls/abc"},
                )
            assert response.status_code == 202
            body = response.json()
            assert body["user_id"] == 1
            assert body["status"] == "queued"
            assert body["celery_task_id"] == "task-123"
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
