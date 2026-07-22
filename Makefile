.PHONY: install infra-up infra-down migrate user api worker test lint

install:
	python3 -m venv .venv
	.venv/bin/python -m pip install --upgrade pip
	.venv/bin/pip install -r requirements-dev.txt

infra-up:
	docker compose up -d postgres redis

infra-down:
	docker compose down

migrate:
	.venv/bin/alembic upgrade head

user:
	.venv/bin/python -m app.scripts.create_user "Local user" --id 1

api:
	.venv/bin/uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

worker:
	.venv/bin/celery -A app.celery_app:celery_app worker --loglevel=INFO

test:
	.venv/bin/pytest

lint:
	.venv/bin/ruff check .

