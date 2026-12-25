"""Minimal Komoot v007 GPX upload helper (planned routes & activities)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import gpxpy
import requests

from coach_platform.config import logger, settings

KOMOOT_UPLOAD_URL = "https://api.komoot.de/v007/tours/"
KOMOOT_TOUR_URL_TEMPLATE = "https://www.komoot.com/tour/{tour_id}"

TourStatus = Literal["private", "friends", "public"]
TourType = Literal["tour_planned", "tour_recorded"]

_VALID_STATUSES = {"private", "friends", "public"}
_VALID_TOUR_TYPES = {"tour_planned", "tour_recorded"}


class KomootAuthError(RuntimeError):
    """Raised when Komoot credentials are missing or rejected (HTTP 401/403)."""


def _extract_tour_name(
    gpx: gpxpy.gpx.GPX,
    fallback_stem: str,
    explicit_name: str | None,
) -> str:
    if explicit_name and explicit_name.strip():
        return explicit_name.strip()
    if gpx.name and gpx.name.strip():
        return gpx.name.strip()
    for track in gpx.tracks:
        if track.name and track.name.strip():
            return track.name.strip()
    return fallback_stem


def upload_gpx_to_komoot(
    gpx_path: str,
    name: str | None = None,
    sport: str = "trailrunning",
    status: TourStatus = "private",
    tour_type: TourType = "tour_planned",
    dry_run: bool = True,
) -> dict[str, Any]:
    """Upload a local GPX file to Komoot via the v007 tours endpoint.

    Defaults to ``dry_run=True`` so callers preview before creating a tour.
    Credentials are read from ``KOMOOT_EMAIL`` and ``KOMOOT_PASSWORD`` and are
    never logged or returned.
    """
    if status not in _VALID_STATUSES:
        raise ValueError(
            f"Invalid Komoot status {status!r}; "
            f"expected one of {sorted(_VALID_STATUSES)}."
        )
    if tour_type not in _VALID_TOUR_TYPES:
        raise ValueError(
            f"Invalid Komoot tour_type {tour_type!r}; "
            f"expected one of {sorted(_VALID_TOUR_TYPES)}."
        )

    path = Path(gpx_path).expanduser()
    if not path.is_file():
        raise FileNotFoundError(f"GPX file not found: {path}")

    xml_text = path.read_text(encoding="utf-8")
    gpx = gpxpy.parse(xml_text)
    tour_name = _extract_tour_name(gpx, path.stem, name)
    waypoints_count = len(gpx.waypoints)

    if dry_run:
        return {
            "success": True,
            "dry_run": True,
            "action": "upload",
            "gpx_path": str(path),
            "name": tour_name,
            "sport": sport,
            "status": status,
            "tour_type": tour_type,
            "waypoints_count": waypoints_count,
        }

    email, password = settings.get_komoot_credentials()
    if not email or not password:
        raise KomootAuthError(
            "KOMOOT_EMAIL and KOMOOT_PASSWORD must be configured to upload to Komoot."
        )

    params = {
        "data_type": "gpx",
        "sport": sport,
        "status": status,
        "type": tour_type,
        "name": tour_name,
    }
    body = gpx.to_xml().encode("utf-8")

    try:
        response = requests.post(
            KOMOOT_UPLOAD_URL,
            auth=(email, password),
            params=params,
            data=body,
            headers={"Content-Type": "application/gpx+xml"},
            timeout=settings.API_TIMEOUT,
        )
    except requests.exceptions.RequestException as exc:
        logger.error("Komoot upload transport error: %s", type(exc).__name__)
        return {
            "success": False,
            "dry_run": False,
            "error": f"Komoot upload transport error: {type(exc).__name__}",
        }

    if response.status_code in (401, 403):
        raise KomootAuthError(
            f"Komoot authentication rejected (HTTP {response.status_code})."
        )

    if response.status_code not in (201, 202):
        return {
            "success": False,
            "dry_run": False,
            "status_code": response.status_code,
            "error": f"Komoot upload failed with HTTP {response.status_code}.",
        }

    tour_id: int | str | None = None
    try:
        payload = response.json()
        if isinstance(payload, dict):
            tour_id = payload.get("id")
    except ValueError:
        tour_id = None

    upload_status = "duplicate" if response.status_code == 202 else "uploaded"
    tour_url = (
        KOMOOT_TOUR_URL_TEMPLATE.format(tour_id=tour_id)
        if tour_id is not None
        else None
    )

    return {
        "success": True,
        "dry_run": False,
        "upload_status": upload_status,
        "tour_id": tour_id,
        "url": tour_url,
        "name": tour_name,
        "sport": sport,
        "status": status,
        "tour_type": tour_type,
        "waypoints_count": waypoints_count,
    }
