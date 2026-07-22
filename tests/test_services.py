import logging
from pathlib import Path
from typing import Any

import httpx
import pytest
from botocore.exceptions import ClientError

from app.config import get_settings
from app.manifest import audio_tracks
from app.services import (
    ProcessingError,
    build_requested_url,
    prepare_manifest,
    process_all_manifests,
)

SOURCE_URL = (
    "https://d2d4pnq18gbpm5.cloudfront.net/"
    "shemaroo-vod/altplatform/ATB_sample_multiaudio/main_playlist.m3u8"
)
MANIFEST = """#EXTM3U
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",LANGUAGE="hin",NAME="Hindi Stereo",DEFAULT=NO,URI="hin.m3u8"
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",LANGUAGE="guj",NAME="Gujarati",DEFAULT=YES,URI="guj.m3u8"
"""


class FakeS3:
    def __init__(self, bucket_exists: bool = True) -> None:
        self.bucket_exists = bucket_exists
        self.events: list[tuple[str, Any]] = []

    def head_bucket(self, **kwargs: Any) -> None:
        self.events.append(("head_bucket", kwargs))
        if not self.bucket_exists:
            raise ClientError({"Error": {"Code": "404", "Message": "Not Found"}}, "HeadBucket")

    def put_object(self, **kwargs: Any) -> None:
        self.events.append(("put_object", kwargs))


def manifest_client(include_smart_url: bool = False) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "surl.shemaroome.com" and include_smart_url:
            return httpx.Response(200, json={"adaptive_urls": [{"playback_url": SOURCE_URL}]})
        if str(request.url) == SOURCE_URL:
            return httpx.Response(200, text=MANIFEST)
        raise AssertionError(f"Unexpected URL: {request.url}")

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_build_requested_url_merges_required_parameters() -> None:
    url = build_requested_url(
        "https://surl.shemaroome.com/v2/smart_urls/abc?existing=1", get_settings()
    )
    parsed = httpx.URL(url)
    assert parsed.params["existing"] == "1"
    assert parsed.params["service_id"] == "10"
    assert parsed.params["play_url"] == "yes"
    assert parsed.params["rental_duration"] == "96"


def test_build_requested_url_rejects_an_untrusted_host() -> None:
    try:
        build_requested_url("http://127.0.0.1/private", get_settings())
    except ProcessingError as exc:
        assert "not allowed" in str(exc)
    else:
        raise AssertionError("Expected ProcessingError")


def test_prepare_manifest_stages_exact_file_without_uploading(tmp_path: Path) -> None:
    client = manifest_client()
    result, uploads = prepare_manifest(SOURCE_URL, get_settings(), client, tmp_path)

    assert len(uploads) == 1
    assert uploads[0].key == (
        "shemaroo-vod/altplatform/ATB_sample_multiaudio/main_playlist_Hindi_Stereo.m3u8"
    )
    assert uploads[0].local_path.exists()
    assert [
        track.name for track in audio_tracks(uploads[0].local_path.read_text()) if track.is_default
    ] == ["Hindi Stereo"]
    assert result["generated"][0]["upload_status"] == "planned"


def test_all_files_are_logged_before_failed_bucket_check_and_no_upload_occurs(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    settings = get_settings().model_copy(
        update={
            "manifest_preview_dir": str(tmp_path),
            "s3_bucket": "does-not-exist",
            "s3_dry_run": False,
        }
    )
    s3 = FakeS3(bucket_exists=False)
    caplog.set_level(logging.INFO, logger="app.services")

    with pytest.raises(ProcessingError, match="No uploads were attempted"):
        process_all_manifests(
            "https://surl.shemaroome.com/v2/smart_urls/abc",
            settings,
            client=manifest_client(include_smart_url=True),
            s3_client=s3,
            preview_run_id="failed-bucket",
        )

    assert [event[0] for event in s3.events] == ["head_bucket"]
    assert list(tmp_path.rglob("main_playlist_Hindi_Stereo.m3u8"))
    messages = [record.getMessage() for record in caplog.records]
    planned_index = next(i for i, message in enumerate(messages) if "PLANNED FILE" in message)
    check_index = next(i for i, message in enumerate(messages) if "final bucket check" in message)
    assert planned_index < check_index
    assert "destination=s3://does-not-exist/" in messages[planned_index]


def test_dry_run_checks_bucket_but_never_puts_object(tmp_path: Path) -> None:
    settings = get_settings().model_copy(
        update={"manifest_preview_dir": str(tmp_path), "s3_dry_run": True}
    )
    s3 = FakeS3()

    _, _, results = process_all_manifests(
        "https://surl.shemaroome.com/v2/smart_urls/abc",
        settings,
        client=manifest_client(include_smart_url=True),
        s3_client=s3,
        preview_run_id="dry-run",
    )

    assert [event[0] for event in s3.events] == ["head_bucket"]
    assert results[0]["generated"][0]["upload_status"] == "skipped_dry_run"


def test_upload_only_starts_after_bucket_check_when_dry_run_is_disabled(tmp_path: Path) -> None:
    settings = get_settings().model_copy(
        update={"manifest_preview_dir": str(tmp_path), "s3_dry_run": False}
    )
    s3 = FakeS3()

    _, _, results = process_all_manifests(
        "https://surl.shemaroome.com/v2/smart_urls/abc",
        settings,
        client=manifest_client(include_smart_url=True),
        s3_client=s3,
        preview_run_id="real-run",
    )

    assert [event[0] for event in s3.events] == ["head_bucket", "put_object"]
    assert results[0]["generated"][0]["upload_status"] == "uploaded"
