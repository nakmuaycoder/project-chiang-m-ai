"""Unit tests for coach_platform.gpx_tools."""

import gpxpy
import gpxpy.gpx
import pytest
from coach_platform.gpx_tools import (
    CheckpointInput,
    EnrichedGpxResult,
    enrich_gpx_checkpoints,
)


def _make_sample_gpx_xml() -> str:
    """Create a synthetic north-south GPX trace (~11.1 km total) with varied D+/D-."""
    gpx = gpxpy.gpx.GPX()
    track = gpxpy.gpx.GPXTrack(name="Sample Trail")
    segment = gpxpy.gpx.GPXTrackSegment()

    # 0.01 deg latitude ~= 1.112 km; 11 points => ~10.0 km or 11 points => 10 intervals
    elevations = [100, 200, 350, 300, 450, 600, 500, 400, 550, 450, 300]
    for i, ele in enumerate(elevations):
        segment.points.append(
            gpxpy.gpx.GPXTrackPoint(
                latitude=45.0 + i * 0.01,
                longitude=6.0,
                elevation=float(ele),
            )
        )

    track.segments.append(segment)
    gpx.tracks.append(track)
    return gpx.to_xml()


def test_enrich_gpx_injects_waypoints_and_preserves_track(tmp_path):
    src = tmp_path / "race.gpx"
    src.write_text(_make_sample_gpx_xml(), encoding="utf-8")

    result = enrich_gpx_checkpoints(
        gpx_source=str(src),
        checkpoints=[
            {
                "name": "CP1 Refuge",
                "distance_km": 3.3,
                "description": "Water & snacks",
                "symbol": "Drinking Water",
            },
            CheckpointInput(
                name="CP2 Col",
                distance_km=6.7,
                description="Cut-off 14:00 / Crew OK",
            ),
        ],
    )

    assert isinstance(result, EnrichedGpxResult)
    assert result.output_path == str(tmp_path / "race_checkpoints.gpx")
    assert result.waypoints_added == 2
    assert result.warnings == []
    assert result.total_distance_km == pytest.approx(11.12, abs=0.1)
    # Gains: 100 + 150 + 150 + 150 + 150 = 700
    assert result.total_elevation_gain_m == pytest.approx(700.0, abs=0.1)

    enriched = gpxpy.parse((tmp_path / "race_checkpoints.gpx").read_text("utf-8"))
    assert len(enriched.waypoints) == 2
    assert enriched.waypoints[0].name == "CP1 Refuge"
    assert enriched.waypoints[0].description == "Water & snacks"
    assert enriched.waypoints[0].symbol == "Drinking Water"
    assert enriched.waypoints[0].latitude == pytest.approx(45.03, abs=1e-6)
    assert enriched.waypoints[0].elevation == pytest.approx(300.0, abs=1e-6)

    assert enriched.waypoints[1].name == "CP2 Col"
    assert enriched.waypoints[1].description == "Cut-off 14:00 / Crew OK"
    assert enriched.waypoints[1].latitude == pytest.approx(45.06, abs=1e-6)
    assert enriched.waypoints[1].elevation == pytest.approx(500.0, abs=1e-6)

    # Original track points are preserved verbatim
    orig = gpxpy.parse(src.read_text("utf-8"))
    orig_pts = orig.tracks[0].segments[0].points
    new_pts = enriched.tracks[0].segments[0].points
    assert len(new_pts) == len(orig_pts)
    for o, n in zip(orig_pts, new_pts):
        assert n.latitude == o.latitude
        assert n.longitude == o.longitude
        assert n.elevation == o.elevation

    # Segments: Start -> CP1 (0->3), CP1 -> CP2 (3->6), CP2 -> Finish (6->10)
    assert len(result.segments) == 3
    assert [s.from_name for s in result.segments] == ["Start", "CP1 Refuge", "CP2 Col"]
    assert [s.to_name for s in result.segments] == ["CP1 Refuge", "CP2 Col", "Finish"]
    # 0->3: 100->200->350->300 => gain 250, loss 50
    assert result.segments[0].elevation_gain_m == pytest.approx(250.0, abs=0.1)
    assert result.segments[0].elevation_loss_m == pytest.approx(50.0, abs=0.1)
    # 3->6: 300->450->600->500 => gain 300, loss 100
    assert result.segments[1].elevation_gain_m == pytest.approx(300.0, abs=0.1)
    assert result.segments[1].elevation_loss_m == pytest.approx(100.0, abs=0.1)
    # 6->10: 500->400->550->450->300 => gain 150, loss 350
    assert result.segments[2].elevation_gain_m == pytest.approx(150.0, abs=0.1)
    assert result.segments[2].elevation_loss_m == pytest.approx(350.0, abs=0.1)


def test_enrich_gpx_edge_cases_zero_negative_and_beyond_end(tmp_path):
    src = tmp_path / "edge.gpx"
    src.write_text(_make_sample_gpx_xml(), encoding="utf-8")
    out = tmp_path / "custom" / "out.gpx"

    result = enrich_gpx_checkpoints(
        gpx_source=str(src),
        checkpoints=[
            {"name": "Start CP", "distance_km": 0.0},
            {"name": "Negative CP", "distance_km": -2.5},
            {"name": "Beyond End", "distance_km": 99.0},
        ],
        output_path=str(out),
    )

    assert out.is_file()
    assert result.waypoints_added == 3
    assert len(result.warnings) == 2
    assert "negative" in result.warnings[0].lower()
    assert "exceeds" in result.warnings[1].lower()

    enriched = gpxpy.parse(out.read_text("utf-8"))
    assert enriched.waypoints[0].latitude == pytest.approx(45.0, abs=1e-6)
    assert enriched.waypoints[1].latitude == pytest.approx(45.0, abs=1e-6)
    assert enriched.waypoints[2].latitude == pytest.approx(45.10, abs=1e-6)


def test_enrich_gpx_empty_checkpoints_returns_single_segment(tmp_path):
    src = tmp_path / "empty.gpx"
    src.write_text(_make_sample_gpx_xml(), encoding="utf-8")

    result = enrich_gpx_checkpoints(gpx_source=str(src), checkpoints=[])
    assert result.waypoints_added == 0
    assert result.warnings == []
    assert len(result.segments) == 1
    seg = result.segments[0]
    assert seg.from_name == "Start"
    assert seg.to_name == "Finish"
    assert seg.distance_km == result.total_distance_km
    assert seg.elevation_gain_m == pytest.approx(700.0, abs=0.1)
    assert seg.elevation_loss_m == pytest.approx(500.0, abs=0.1)


def test_enrich_gpx_http_url_downloads_without_network(tmp_path, monkeypatch):
    class FakeResponse:
        text = _make_sample_gpx_xml()

        def raise_for_status(self):
            return None

    called_urls = []

    def fake_get(url, timeout=10):
        called_urls.append((url, timeout))
        return FakeResponse()

    monkeypatch.setattr("coach_platform.gpx_tools.requests.get", fake_get)
    out = tmp_path / "downloaded_enriched.gpx"

    result = enrich_gpx_checkpoints(
        gpx_source="https://example.org/courses/ultra-100.gpx",
        checkpoints=[{"name": "Aid 1", "distance_km": 5.5}],
        output_path=str(out),
    )

    assert (
        called_urls and called_urls[0][0] == "https://example.org/courses/ultra-100.gpx"
    )
    assert result.output_path == str(out)
    assert result.waypoints_added == 1


def test_enrich_gpx_missing_track_points_raises(tmp_path):
    src = tmp_path / "no_pts.gpx"
    src.write_text(gpxpy.gpx.GPX().to_xml(), encoding="utf-8")

    with pytest.raises(ValueError, match="no track points"):
        enrich_gpx_checkpoints(gpx_source=str(src), checkpoints=[])


def test_enrich_gpx_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        enrich_gpx_checkpoints(
            gpx_source=str(tmp_path / "does_not_exist.gpx"),
            checkpoints=[],
        )
