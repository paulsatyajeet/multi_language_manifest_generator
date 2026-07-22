# Multi-language Manifest Generator

FastAPI accepts one JSON input (`smart_url`) and an `X-User-ID` header. It verifies that the
user exists, creates a `smart_url_record`, and sends the long-running HLS/S3 work to Celery.
PostgreSQL stores progress and results; Redis is the Celery broker/result backend.

## Processing plan and behavior

1. Validate `X-User-ID` against the `users` table and store a queued record.
2. Append the configured Smart URL query parameters and fetch `adaptive_urls`.
3. Fetch each `adaptive_urls[].playback_url` HLS master manifest.
4. Find `EXT-X-MEDIA` audio entries and the current `DEFAULT=YES` rendition.
5. For each other rendition, create a copy where exactly that rendition is the default. For
   example, `main_playlist.m3u8` produces `main_playlist_Hindi_Stereo.m3u8`.
6. Stage every exact upload file under `generated_manifests/<record-id>/` and log its local
   filename, selected default audio, byte size, source URL, bucket, and complete S3 key.
7. Only after every file is staged and logged, call `HeadBucket`. If it fails, the task stops
   with an explicit guarantee that no upload was attempted.
8. If `S3_DRY_RUN=true`, stop successfully after bucket validation. Only when it is explicitly
   set to `false` does the worker call `PutObject`, using the staged file bytes.

The API only enqueues work and returns HTTP 202. Poll the record endpoint until its status is
`completed` or `failed`.

## Configuration and passwords

The working local configuration is in `.env`, which is ignored by Git. Copy `.env.example`
when setting up another environment. Change these values before any shared or production use:

- `POSTGRES_PASSWORD` and the matching password inside `DATABASE_URL`.
- `POSTGRES_PORT` defaults to `55432` to avoid common local PostgreSQL collisions.
- `REDIS_PASSWORD` and the matching passwords inside both Celery URLs.
- AWS credentials, region, and `S3_BUCKET`.
- `SMART_URL_US_TOKEN`.

`S3_DRY_RUN=true` is the safe default. `MANIFEST_PREVIEW_DIR` controls where exact local
previews are staged; that directory is ignored by Git.

Use an IAM role instead of long-lived AWS keys in production when possible. The S3 identity
needs `s3:PutObject` for `<bucket>/<source-path>/*`. `ALLOWED_SMART_URL_HOSTS` and
`ALLOWED_MANIFEST_HOSTS` are explicit SSRF controls; add comma-separated hosts only when
required. The worker does not follow HTTP redirects.

## Install and run

Prerequisites: Python 3.12+, Docker, and Docker Compose.

```bash
make install
docker compose up -d postgres redis
.venv/bin/alembic upgrade head
.venv/bin/python -m app.scripts.create_user "Local user" --id 1
```

Start FastAPI in one terminal:

```bash
.venv/bin/uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Start Celery in a second terminal:

```bash
.venv/bin/celery -A app.celery_app:celery_app worker --loglevel=INFO
```

Submit the supplied Smart URL:

```bash
curl -i -X POST http://localhost:8000/api/v1/smart-url-records \
  -H 'Content-Type: application/json' \
  -H 'X-User-ID: 1' \
  -d '{"smart_url":"https://surl.shemaroome.com/v2/smart_urls/6a606cd1c046b2237d1c536a"}'
```

Poll using the returned `id`:

```bash
curl -H 'X-User-ID: 1' http://localhost:8000/api/v1/smart-url-records/RECORD_ID
```

### Safe S3 review workflow

Keep `S3_DRY_RUN=true`, restart the worker after every `.env` change, and submit a job. With a
valid bucket the final status is `dry_run_completed`; no `PutObject` call is made. Review the
exact staged files and audio defaults:

```bash
find generated_manifests/RECORD_ID -type f -name '*.m3u8' -print | sort
rg '#EXT-X-MEDIA:TYPE=AUDIO.*DEFAULT=YES' generated_manifests/RECORD_ID
```

The worker log prints `UPLOAD PLAN READY` followed by one `PLANNED FILE` line per upload. Each
line contains `local_file=...` and `destination=s3://<bucket>/<key>`. It then prints the final
bucket check. An invalid bucket deliberately fails only after all preview files and plan lines
exist.

Only after reviewing those files and destinations should an authorized operator set:

```dotenv
S3_DRY_RUN=false
```

Restart the worker and submit a new job. A completed real run stores `upload_status: uploaded`;
a safe dry run stores `upload_status: skipped_dry_run`.

Interactive API documentation is at <http://localhost:8000/docs>; health is at
<http://localhost:8000/health>.

## Verification and operations

```bash
make test
make lint
docker compose ps
```

Stop infrastructure with `docker compose down`. This preserves named PostgreSQL and Redis
volumes; add `--volumes` only when intentionally deleting local data.

## Production notes

- Run Alembic once during deployment, then start separate API and worker processes.
- Put FastAPI behind TLS and authenticated access; `X-User-ID` is an identifier/ownership
  check, not authentication by itself.
- Replace local passwords, restrict inbound PostgreSQL/Redis ports, use managed secrets, and
  enable S3 encryption/versioning as required.
- Scale Celery independently. S3 object keys are deterministic, so a retry safely overwrites
  the same generated manifest instead of creating duplicates.
