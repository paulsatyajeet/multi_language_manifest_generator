import logging
import posixpath
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import boto3
import httpx
from botocore.exceptions import ClientError

from app.config import Settings
from app.manifest import audio_tracks, default_variants, safe_track_name

logger = logging.getLogger(__name__)
_SAFE_RUN_ID = re.compile(r"[^A-Za-z0-9_-]+")


class ProcessingError(RuntimeError):
    pass


@dataclass(frozen=True)
class PreparedUpload:
    source_url: str
    audio_name: str
    key: str
    local_path: Path


def _validate_url(url: str, allowed_hosts: tuple[str, ...], description: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise ProcessingError(f"{description} must use http or https")
    if not parsed.hostname or parsed.hostname.lower() not in allowed_hosts:
        host = parsed.hostname or "<missing>"
        raise ProcessingError(f"{description} host is not allowed: {host}")
    if any(part == ".." for part in parsed.path.split("/")):
        raise ProcessingError(f"{description} path cannot contain '..'")


def build_requested_url(smart_url: str, settings: Settings) -> str:
    _validate_url(smart_url, settings.allowed_smart_url_hosts, "smart_url")
    return str(
        httpx.URL(smart_url).copy_merge_params(
            {
                "service_id": settings.smart_url_service_id,
                "play_url": "yes",
                "protocol": "hls",
                "rental": "true",
                "rental_duration": "96",
                "us": settings.smart_url_us_token,
            }
        )
    )


def fetch_playback_urls(
    smart_url: str, settings: Settings, client: httpx.Client
) -> tuple[str, list[str]]:
    requested_url = build_requested_url(smart_url, settings)
    response = client.get(requested_url)
    response.raise_for_status()
    try:
        payload = response.json()
    except ValueError as exc:
        raise ProcessingError("Smart URL returned invalid JSON") from exc

    adaptive_urls = payload.get("adaptive_urls")
    if not isinstance(adaptive_urls, list):
        raise ProcessingError("Smart URL response has no adaptive_urls list")

    urls: list[str] = []
    for item in adaptive_urls:
        if not isinstance(item, dict) or not isinstance(item.get("playback_url"), str):
            continue
        playback_url = item["playback_url"]
        _validate_url(playback_url, settings.allowed_manifest_hosts, "playback_url")
        if playback_url not in urls:
            urls.append(playback_url)
    if not urls:
        raise ProcessingError("Smart URL response contains no usable playback URLs")
    return requested_url, urls


def create_s3_client(settings: Settings) -> Any:
    arguments: dict[str, Any] = {
        "service_name": "s3",
        "region_name": settings.aws_region,
        "aws_access_key_id": settings.aws_access_key_id,
        "aws_secret_access_key": settings.aws_secret_access_key,
    }
    if settings.aws_session_token:
        arguments["aws_session_token"] = settings.aws_session_token
    return boto3.client(**arguments)


def _uploaded_url(settings: Settings, key: str) -> str:
    if settings.s3_public_base_url:
        return f"{settings.s3_public_base_url.rstrip('/')}/{key}"
    return f"s3://{settings.s3_bucket}/{key}"


def prepare_manifest(
    source_url: str,
    settings: Settings,
    client: httpx.Client,
    preview_root: Path,
) -> tuple[dict[str, Any], list[PreparedUpload]]:
    response = client.get(source_url)
    response.raise_for_status()
    source = response.text
    tracks = audio_tracks(source)
    parsed = urlparse(source_url)
    directory = posixpath.dirname(parsed.path.lstrip("/"))
    filename = posixpath.basename(parsed.path)
    stem, extension = posixpath.splitext(filename)
    extension = extension or ".m3u8"

    used_names: dict[str, int] = {}
    generated: list[dict[str, Any]] = []
    prepared_uploads: list[PreparedUpload] = []
    for track, content in default_variants(source):
        safe_name = safe_track_name(track.name)
        used_names[safe_name] = used_names.get(safe_name, 0) + 1
        if used_names[safe_name] > 1:
            safe_name = f"{safe_name}_{used_names[safe_name]}"
        generated_filename = f"{stem}_{safe_name}{extension}"
        key = posixpath.join(directory, generated_filename) if directory else generated_filename
        local_path = preview_root.joinpath(*key.split("/"))
        local_path.parent.mkdir(parents=True, exist_ok=True)
        local_path.write_text(content, encoding="utf-8")
        prepared_uploads.append(
            PreparedUpload(
                source_url=source_url,
                audio_name=track.name,
                key=key,
                local_path=local_path,
            )
        )
        generated.append(
            {
                "audio_name": track.name,
                "language": track.language,
                "s3_key": key,
                "url": _uploaded_url(settings, key),
                "local_file": str(local_path),
                "upload_status": "planned",
            }
        )

    return (
        {
            "source_url": source_url,
            "audio_tracks": [
                {"name": track.name, "language": track.language, "default": track.is_default}
                for track in tracks
            ],
            "generated": generated,
        },
        prepared_uploads,
    )


def _log_upload_plan(settings: Settings, uploads: list[PreparedUpload]) -> None:
    logger.info(
        "UPLOAD PLAN READY: files=%d bucket=%s region=%s dry_run=%s",
        len(uploads),
        settings.s3_bucket,
        settings.aws_region,
        settings.s3_dry_run,
    )
    for index, upload in enumerate(uploads, start=1):
        logger.info(
            "PLANNED FILE %d/%d: local_file=%s default_audio=%r source=%s "
            "destination=s3://%s/%s size_bytes=%d",
            index,
            len(uploads),
            upload.local_path,
            upload.audio_name,
            upload.source_url,
            settings.s3_bucket,
            upload.key,
            upload.local_path.stat().st_size,
        )


def _validate_bucket_at_upload_boundary(settings: Settings, s3_client: Any) -> None:
    logger.info(
        "All files are staged and logged. Performing final bucket check: bucket=%s region=%s",
        settings.s3_bucket,
        settings.aws_region,
    )
    try:
        s3_client.head_bucket(Bucket=settings.s3_bucket)
    except ClientError as exc:
        error = exc.response.get("Error", {})
        code = error.get("Code", "unknown")
        message = error.get("Message", str(exc))
        raise ProcessingError(
            f"Final S3 bucket check failed for {settings.s3_bucket!r} "
            f"({code}: {message}). No uploads were attempted."
        ) from exc
    logger.info("Final bucket check passed: bucket=%s", settings.s3_bucket)


def _set_upload_status(results: list[dict[str, Any]], status: str) -> None:
    for result in results:
        for generated in result["generated"]:
            generated["upload_status"] = status


def process_all_manifests(
    smart_url: str,
    settings: Settings,
    client: httpx.Client | None = None,
    s3_client: Any | None = None,
    preview_run_id: str = "manual",
) -> tuple[str, list[str], list[dict[str, Any]]]:
    owns_client = client is None
    client = client or httpx.Client(
        timeout=settings.smart_url_request_timeout_seconds,
        follow_redirects=False,
        headers={"User-Agent": "manifest-generator/1.0"},
    )
    try:
        requested_url, source_urls = fetch_playback_urls(smart_url, settings, client)
        safe_run_id = _SAFE_RUN_ID.sub("_", preview_run_id).strip("_") or "manual"
        preview_root = Path(settings.manifest_preview_dir) / safe_run_id
        results: list[dict[str, Any]] = []
        uploads: list[PreparedUpload] = []
        for source_url in source_urls:
            result, manifest_uploads = prepare_manifest(source_url, settings, client, preview_root)
            results.append(result)
            uploads.extend(manifest_uploads)

        _log_upload_plan(settings, uploads)
        uploader = s3_client or create_s3_client(settings)
        _validate_bucket_at_upload_boundary(settings, uploader)

        if settings.s3_dry_run:
            _set_upload_status(results, "skipped_dry_run")
            logger.warning(
                "S3_DRY_RUN=true: bucket was checked, but all %d uploads were skipped",
                len(uploads),
            )
            return requested_url, source_urls, results

        for index, upload in enumerate(uploads, start=1):
            uploader.put_object(
                Bucket=settings.s3_bucket,
                Key=upload.key,
                Body=upload.local_path.read_bytes(),
                ContentType="application/vnd.apple.mpegurl",
            )
            logger.info(
                "UPLOADED FILE %d/%d: local_file=%s destination=s3://%s/%s",
                index,
                len(uploads),
                upload.local_path,
                settings.s3_bucket,
                upload.key,
            )
        _set_upload_status(results, "uploaded")
        return requested_url, source_urls, results
    finally:
        if owns_client:
            client.close()
