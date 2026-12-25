"""Unit tests for coach_platform.komoot_upload."""

import logging
from unittest.mock import MagicMock

import gpxpy.gpx
import pytest
import requests
from coach_platform import server
from coach_platform.komoot_upload import (
    KOMOOT_UPLOAD_URL,
    KomootAuthError,
    upload_gpx_to_komoot,
)


def _write_sample_gpx(tmp_path, name: str = "Arc 100M Test") -> str:
    gpx = gpxpy.gpx.GPX()
    gpx.name = name
    track = gpxpy.gpx.GPXTrack(name=name)
    seg = gpxpy.gpx.GPXTrackSegment()
    seg.points.append(gpxpy.gpx.GPXTrackPoint(45.0, 6.0, elevation=100.0))
    seg.points.append(gpxpy.gpx.GPXTrackPoint(45.01, 6.0, elevation=200.0))
    track.segments.append(seg)
    gpx.tracks.append(track)
    gpx.waypoints.append(
        gpxpy.gpx.GPXWaypoint(45.0, 6.0, elevation=100.0, name="START")
    )
    path = tmp_path / "sample.gpx"
    path.write_text(gpx.to_xml(), encoding="utf-8")
    return str(path)


def test_upload_defaults_to_dry_run(tmp_path, monkeypatch):
    gpx_path = _write_sample_gpx(tmp_path)
    post = MagicMock()
    monkeypatch.setattr("coach_platform.komoot_upload.requests.post", post)

    res = upload_gpx_to_komoot(gpx_path=gpx_path)
    assert res["success"] is True
    assert res["dry_run"] is True
    assert res["name"] == "Arc 100M Test"
    assert res["waypoints_count"] == 1
    assert res["tour_type"] == "tour_planned"
    assert res["status"] == "private"
    post.assert_not_called()


def test_upload_success_201_and_duplicate_202(tmp_path, monkeypatch):
    gpx_path = _write_sample_gpx(tmp_path)
    monkeypatch.setenv("KOMOOT_EMAIL", "runner@example.com")
    monkeypatch.setenv("KOMOOT_PASSWORD", "super-secret-pw")

    resp_201 = MagicMock(status_code=201)
    resp_201.json.return_value = {"id": 123456}
    post = MagicMock(return_value=resp_201)
    monkeypatch.setattr("coach_platform.komoot_upload.requests.post", post)

    res = upload_gpx_to_komoot(
        gpx_path=gpx_path,
        name="Custom Title",
        sport="trailrunning",
        dry_run=False,
    )
    assert res["success"] is True
    assert res["upload_status"] == "uploaded"
    assert res["tour_id"] == 123456
    assert res["url"] == "https://www.komoot.com/tour/123456"
    assert post.call_args.args[0] == KOMOOT_UPLOAD_URL
    assert post.call_args.kwargs["params"]["type"] == "tour_planned"
    assert post.call_args.kwargs["params"]["name"] == "Custom Title"

    resp_202 = MagicMock(status_code=202)
    resp_202.json.return_value = {"id": 123456}
    post.return_value = resp_202
    dup = upload_gpx_to_komoot(gpx_path=gpx_path, dry_run=False)
    assert dup["success"] is True
    assert dup["upload_status"] == "duplicate"


def test_upload_auth_errors_and_missing_creds(tmp_path, monkeypatch):
    gpx_path = _write_sample_gpx(tmp_path)
    monkeypatch.delenv("KOMOOT_EMAIL", raising=False)
    monkeypatch.delenv("KOMOOT_PASSWORD", raising=False)
    monkeypatch.setattr("coach_platform.komoot_upload.settings.KOMOOT_EMAIL", None)
    monkeypatch.setattr("coach_platform.komoot_upload.settings.KOMOOT_PASSWORD", None)

    with pytest.raises(KomootAuthError):
        upload_gpx_to_komoot(gpx_path=gpx_path, dry_run=False)

    monkeypatch.setenv("KOMOOT_EMAIL", "runner@example.com")
    monkeypatch.setenv("KOMOOT_PASSWORD", "bad-pw")
    monkeypatch.setattr(
        "coach_platform.komoot_upload.requests.post",
        MagicMock(return_value=MagicMock(status_code=401)),
    )
    with pytest.raises(KomootAuthError):
        upload_gpx_to_komoot(gpx_path=gpx_path, dry_run=False)


def test_upload_transport_error_does_not_leak_secrets(tmp_path, monkeypatch, caplog):
    gpx_path = _write_sample_gpx(tmp_path)
    secret = "ultra-secret-komoot-pw"  # pragma: allowlist secret
    monkeypatch.setenv("KOMOOT_EMAIL", "runner@example.com")
    monkeypatch.setenv("KOMOOT_PASSWORD", secret)

    def boom(*args, **kwargs):
        raise requests.exceptions.ConnectionError(f"failed with {secret}")

    monkeypatch.setattr("coach_platform.komoot_upload.requests.post", boom)
    with caplog.at_level(logging.ERROR):
        res = upload_gpx_to_komoot(gpx_path=gpx_path, dry_run=False)

    assert res["success"] is False
    assert "ConnectionError" in res["error"]
    assert secret not in res["error"]
    assert secret not in caplog.text


def test_upload_validation_errors(tmp_path):
    gpx_path = _write_sample_gpx(tmp_path)
    with pytest.raises(ValueError, match="Invalid Komoot status"):
        upload_gpx_to_komoot(gpx_path=gpx_path, status="invalid")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="Invalid Komoot tour_type"):
        upload_gpx_to_komoot(gpx_path=gpx_path, tour_type="invalid")  # type: ignore[arg-type]
    with pytest.raises(FileNotFoundError):
        upload_gpx_to_komoot(gpx_path=str(tmp_path / "missing.gpx"))


def test_server_upload_gpx_to_komoot_auth_payload(tmp_path, monkeypatch):
    gpx_path = _write_sample_gpx(tmp_path)
    monkeypatch.delenv("KOMOOT_EMAIL", raising=False)
    monkeypatch.delenv("KOMOOT_PASSWORD", raising=False)
    monkeypatch.setattr("coach_platform.komoot_upload.settings.KOMOOT_EMAIL", None)
    monkeypatch.setattr("coach_platform.komoot_upload.settings.KOMOOT_PASSWORD", None)

    preview = server.upload_gpx_to_komoot(gpx_path=gpx_path)
    assert preview["dry_run"] is True

    res = server.upload_gpx_to_komoot(gpx_path=gpx_path, dry_run=False)
    assert res["success"] is False
    assert res["error"] == "komoot_auth_error"
