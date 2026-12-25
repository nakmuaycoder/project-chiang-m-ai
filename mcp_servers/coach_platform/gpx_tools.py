"""GPX checkpoint enrichment and segment summary utilities."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import gpxpy
import gpxpy.gpx
import requests
from pydantic import BaseModel, Field

from coach_platform.config import settings


class CheckpointInput(BaseModel):
    """Input definition for a race checkpoint / aid station."""

    name: str = Field(..., min_length=1, description="Checkpoint name")
    distance_km: float = Field(
        ..., description="Cumulative distance from start in kilometers"
    )
    description: str | None = Field(
        default=None,
        description="Optional details (crew access, cut-off time, life base, etc.)",
    )
    symbol: str | None = Field(
        default=None,
        description="Optional GPX <sym> icon name (e.g. 'Food', 'Water', 'First Aid')",
    )


class SegmentSummary(BaseModel):
    """Computed metrics for a segment between two consecutive checkpoints."""

    from_name: str
    to_name: str
    distance_km: float
    elevation_gain_m: float
    elevation_loss_m: float


class EnrichedGpxResult(BaseModel):
    """Structured result returned after enriching a GPX trace with waypoints."""

    output_path: str
    total_distance_km: float
    total_elevation_gain_m: float
    waypoints_added: int
    segments: list[SegmentSummary]
    warnings: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class _TrackSample:
    point: gpxpy.gpx.GPXTrackPoint
    cum_distance_m: float
    cum_gain_m: float
    cum_loss_m: float


def _is_http_url(source: str) -> bool:
    parsed = urlparse(source.strip())
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _load_gpx_content(gpx_source: str) -> tuple[str, Path | None, str]:
    """Load raw GPX XML from a local path or HTTP(S) URL.

    Returns ``(xml_text, local_source_path_or_none, default_stem)``.
    """
    source = gpx_source.strip()
    if not source:
        raise ValueError("gpx_source must not be empty.")

    if _is_http_url(source):
        response = requests.get(source, timeout=settings.API_TIMEOUT)
        response.raise_for_status()
        parsed = urlparse(source)
        url_name = Path(parsed.path).stem or "race"
        return response.text, None, url_name

    path = Path(source).expanduser()
    if not path.is_file():
        raise FileNotFoundError(f"GPX file not found: {path}")
    return path.read_text(encoding="utf-8"), path, path.stem


def _resolve_output_path(
    output_path: str | None,
    local_source: Path | None,
    default_stem: str,
) -> Path:
    if output_path and output_path.strip():
        target = Path(output_path).expanduser()
    elif local_source is not None:
        target = local_source.with_name(f"{default_stem}_checkpoints.gpx")
    else:
        target = Path("data") / "gpx" / f"{default_stem}_checkpoints.gpx"

    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def _build_track_samples(gpx: gpxpy.gpx.GPX) -> list[_TrackSample]:
    """Flatten all ``<trkpt>`` entries with cumulative distance, D+, and D-."""
    samples: list[_TrackSample] = []
    cum_dist = 0.0
    cum_gain = 0.0
    cum_loss = 0.0
    prev: gpxpy.gpx.GPXTrackPoint | None = None

    for track in gpx.tracks:
        for segment in track.segments:
            for pt in segment.points:
                if prev is not None:
                    step_dist = pt.distance_2d(prev)
                    if step_dist is not None:
                        cum_dist += float(step_dist)
                    if pt.elevation is not None and prev.elevation is not None:
                        delta_ele = float(pt.elevation) - float(prev.elevation)
                        if delta_ele > 0:
                            cum_gain += delta_ele
                        elif delta_ele < 0:
                            cum_loss += -delta_ele

                samples.append(
                    _TrackSample(
                        point=pt,
                        cum_distance_m=cum_dist,
                        cum_gain_m=cum_gain,
                        cum_loss_m=cum_loss,
                    )
                )
                prev = pt

    return samples


def _find_closest_index(samples: list[_TrackSample], target_m: float) -> int:
    """Return index of the track sample with cumulative distance closest to target_m."""
    best_idx = 0
    best_diff = abs(samples[0].cum_distance_m - target_m)
    for idx in range(1, len(samples)):
        diff = abs(samples[idx].cum_distance_m - target_m)
        if diff < best_diff:
            best_diff = diff
            best_idx = idx
    return best_idx


def _build_segment_summaries(
    samples: list[_TrackSample],
    matched_checkpoints: list[tuple[int, CheckpointInput]],
) -> list[SegmentSummary]:
    """Compute distance, D+, and D- between consecutive matched checkpoints."""
    last_idx = len(samples) - 1
    anchors: list[tuple[int, str]] = []

    ordered = sorted(
        matched_checkpoints, key=lambda item: (item[0], item[1].distance_km)
    )

    if not ordered:
        anchors = [(0, "Start"), (last_idx, "Finish")]
    else:
        if ordered[0][0] > 0:
            anchors.append((0, "Start"))
        for idx, cp in ordered:
            anchors.append((idx, cp.name))
        if ordered[-1][0] < last_idx:
            anchors.append((last_idx, "Finish"))

    segments: list[SegmentSummary] = []
    for (start_idx, start_name), (end_idx, end_name) in zip(anchors, anchors[1:]):
        s_start = samples[start_idx]
        s_end = samples[end_idx]
        segments.append(
            SegmentSummary(
                from_name=start_name,
                to_name=end_name,
                distance_km=round(
                    (s_end.cum_distance_m - s_start.cum_distance_m) / 1000.0, 2
                ),
                elevation_gain_m=round(s_end.cum_gain_m - s_start.cum_gain_m, 1),
                elevation_loss_m=round(s_end.cum_loss_m - s_start.cum_loss_m, 1),
            )
        )
    return segments


def enrich_gpx_checkpoints(
    gpx_source: str,
    checkpoints: list[CheckpointInput | dict[str, Any]],
    output_path: str | None = None,
) -> EnrichedGpxResult:
    """Inject race checkpoints as ``<wpt>`` entries into a GPX trace and summarize legs.

    Preserves the original ``<trk>`` data intact and writes the enriched GPX to disk.
    """
    validated_checkpoints = [
        cp if isinstance(cp, CheckpointInput) else CheckpointInput.model_validate(cp)
        for cp in checkpoints
    ]

    xml_text, local_source, default_stem = _load_gpx_content(gpx_source)
    gpx = gpxpy.parse(xml_text)

    samples = _build_track_samples(gpx)
    if not samples:
        raise ValueError("GPX source contains no track points (<trkpt>).")

    total_distance_m = samples[-1].cum_distance_m
    total_distance_km = total_distance_m / 1000.0
    total_gain_m = samples[-1].cum_gain_m

    warnings: list[str] = []
    matched: list[tuple[int, CheckpointInput]] = []

    for cp in validated_checkpoints:
        target_m = cp.distance_km * 1000.0
        if target_m < 0:
            warnings.append(
                f"Checkpoint '{cp.name}' distance ({cp.distance_km} km) is negative; "
                "clamped to start of trace (0.0 km)."
            )
            idx = 0
        elif target_m > total_distance_m:
            warnings.append(
                f"Checkpoint '{cp.name}' distance ({cp.distance_km} km) exceeds GPX "
                f"length ({total_distance_km:.2f} km); clamped to end of trace."
            )
            idx = len(samples) - 1
        else:
            idx = _find_closest_index(samples, target_m)

        pt = samples[idx].point
        wpt = gpxpy.gpx.GPXWaypoint(
            latitude=pt.latitude,
            longitude=pt.longitude,
            elevation=pt.elevation,
            name=cp.name,
            description=cp.description,
            symbol=cp.symbol,
        )
        gpx.waypoints.append(wpt)
        matched.append((idx, cp))

    segments = _build_segment_summaries(samples, matched)
    target_path = _resolve_output_path(output_path, local_source, default_stem)
    target_path.write_text(gpx.to_xml(), encoding="utf-8")

    return EnrichedGpxResult(
        output_path=str(target_path),
        total_distance_km=round(total_distance_km, 2),
        total_elevation_gain_m=round(total_gain_m, 1),
        waypoints_added=len(matched),
        segments=segments,
        warnings=warnings,
    )
