"""Unit tests for coach_platform.server MCP tools."""

import json
from datetime import date, timedelta
from unittest.mock import MagicMock

from coach_platform import server
from coach_platform.cache import CoachCache
from coach_platform.providers.base import PlatformAuthError


def _future(days: int = 3) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


def test_get_workouts_compact_vs_full(tmp_path, monkeypatch):
    cache = CoachCache(tmp_path / "cache.sqlite")
    sample = [
        {
            "workoutId": 1,
            "WorkoutDay": "2026-04-01",
            "Title": "Easy Run",
            "WorkoutType": "Run",
            "PlannedDuration": 1.0,
            "TimeTotalInHours": 1.0,
            "TSS": 55,
            "HRZone1Minutes": 30,
            "HRZone2Minutes": 30,
            "WorkoutDescription": "Long detailed description...",
        }
    ]
    provider = MagicMock()
    provider.get_workouts.return_value = sample
    monkeypatch.setattr(server, "_get_provider", lambda: provider)
    monkeypatch.setattr(server, "_get_cache", lambda: cache)

    compact = server.get_workouts("2026-04-01", "2026-04-01", detail="compact")
    assert len(compact) == 1
    assert "workoutId" in compact[0]
    assert "HRZone1Minutes" not in compact[0]
    assert "WorkoutDescription" not in compact[0]

    full = server.get_workouts(
        "2026-04-01", "2026-04-01", detail="full", source="cache"
    )
    assert full[0]["HRZone1Minutes"] == 30


def test_bulk_upsert_workouts_defaults_to_dry_run(monkeypatch):
    provider = MagicMock()
    monkeypatch.setattr(server, "_get_provider", lambda: provider)

    workouts = [
        {
            "name": "Morning Trail",
            "description": "Easy aerobic",
            "type": "Run",
            "start_date_local": _future(2),
            "steps": [
                {"repetitions": 1, "steps": [{"duration": "45m", "zone": {"z": "Z2"}}]}
            ],
        },
        {
            "workout_id": 999,
            "name": "Tempo Ride",
            "description": "Z3 intervals",
            "type": "Ride",
            "start_date_local": _future(4),
            "steps": [
                {"repetitions": 1, "steps": [{"duration": "60m", "zone": {"z": "Z3"}}]}
            ],
        },
        {"name": "Invalid Missing Steps", "description": "Bad", "type": "Run"},
    ]

    res = server.bulk_upsert_workouts(workouts)  # dry_run defaults to True
    assert res["dry_run"] is True
    assert res["validated_count"] == 2
    assert res["error_count"] == 1
    assert res["actions"][0]["action"] == "create"
    assert res["actions"][1]["action"] == "update"
    provider.create_workout.assert_not_called()
    provider.update_workout.assert_not_called()


def test_bulk_upsert_workouts_from_file_executes_when_dry_run_false(
    tmp_path, monkeypatch
):
    provider = MagicMock()
    provider.create_workout.return_value = {
        "success": True,
        "action": "created",
        "workout_id": 1234,
    }
    monkeypatch.setattr(server, "_get_provider", lambda: provider)

    plan_file = tmp_path / "plan.json"
    plan_file.write_text(
        json.dumps(
            {
                "workouts": [
                    {
                        "name": "Recovery Jog",
                        "description": "Z1",
                        "type": "Run",
                        "start_date_local": _future(3),
                        "steps": [
                            {
                                "repetitions": 1,
                                "steps": [{"duration": "30m", "zone": {"z": "Z1"}}],
                            }
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    dry = server.bulk_upsert_workouts_from_file(str(plan_file))
    assert dry["dry_run"] is True
    provider.create_workout.assert_not_called()

    live = server.bulk_upsert_workouts_from_file(str(plan_file), dry_run=False)
    assert live["dry_run"] is False
    assert live["succeeded"] == 1
    provider.create_workout.assert_called_once()


def test_delete_workout_dry_run_and_auth_error(monkeypatch):
    provider = MagicMock()
    monkeypatch.setattr(server, "_get_provider", lambda: provider)

    dry = server.delete_workout(555)
    assert dry["dry_run"] is True
    provider.delete_workout.assert_not_called()

    provider.delete_workout.side_effect = PlatformAuthError("Token expired (401)")
    err = server.delete_workout(555, dry_run=False)
    assert err["error"] == "auth_expired"
    assert "send_sms" in err["action_required"]


def test_sync_data_returns_structured_auth_error(monkeypatch):
    provider = MagicMock()
    provider.get_workouts.side_effect = PlatformAuthError("HTTP 401")
    monkeypatch.setattr(server, "_get_provider", lambda: provider)

    res = server.sync_data("2026-04-01", "2026-04-07")
    assert res["error"] == "auth_expired"
    assert "TP_AUTH_COOKIE" in res["action_required"]


def test_sync_data_reports_provider_errors(tmp_path, monkeypatch):
    cache = CoachCache(tmp_path / "cache.sqlite")
    provider = MagicMock()
    provider.get_workouts.side_effect = RuntimeError("HTTP 500")
    provider.get_metrics.return_value = [
        {"Timestamp": "2026-04-01 00:00:00", "Type": "HRV", "Value": "60"}
    ]
    provider.get_day_notes.return_value = []
    monkeypatch.setattr(server, "_get_provider", lambda: provider)
    monkeypatch.setattr(server, "_get_cache", lambda: cache)

    res = server.sync_data("2026-04-01", "2026-04-07")
    assert res["success"] is False
    assert res["metrics_synced"] == 1
    assert len(res["errors"]) == 1
    assert res["errors"][0]["endpoint"] == "workouts"
    assert "HTTP 500" in res["errors"][0]["error"]


def test_calculate_daily_nutrition_evening_refreshes_live(tmp_path, monkeypatch):
    cache = CoachCache(tmp_path / "cache.sqlite")
    # Seed morning planned workout with no actuals yet
    cache.upsert_workouts(
        [
            {
                "workoutId": 42,
                "WorkoutDay": "2026-04-05",
                "Title": "Long Trail",
                "WorkoutType": "Run",
                "PlannedDuration": 2.0,
                "PlannedTSS": 110.0,
                "TimeTotalInHours": "",
                "TSS": "",
            }
        ]
    )
    provider = MagicMock()
    provider.get_workouts.return_value = [
        {
            "workoutId": 42,
            "WorkoutDay": "2026-04-05",
            "Title": "Long Trail",
            "WorkoutType": "Run",
            "PlannedDuration": 2.0,
            "PlannedTSS": 110.0,
            "TimeTotalInHours": 3.5,
            "TSS": 210.0,
            "Elevation": 1300.0,
        }
    ]
    monkeypatch.setattr(server, "_get_provider", lambda: provider)
    monkeypatch.setattr(server, "_get_cache", lambda: cache)

    res = server.calculate_daily_nutrition("2026-04-05", mode="evening_actual")
    provider.get_workouts.assert_called_once_with("2026-04-05", "2026-04-05")
    assert res["actual_plan"]["total_dur"] == 3.5
    assert res["delta"]["diner_rice_g"] > 0


def test_bulk_upsert_day_notes_dry_run_and_live(monkeypatch):
    provider = MagicMock()
    provider.upsert_day_note.return_value = {
        "success": True,
        "action": "created",
        "note_id": 77,
    }
    monkeypatch.setattr(server, "_get_provider", lambda: provider)

    notes = [{"date": "2026-07-01", "title": "Plan Repas", "description": "240g"}]
    dry = server.bulk_upsert_day_notes(notes)
    assert dry["dry_run"] is True
    provider.upsert_day_note.assert_not_called()

    live = server.bulk_upsert_day_notes(notes, dry_run=False)
    assert live["dry_run"] is False
    assert live["succeeded"] == 1
    provider.upsert_day_note.assert_called_once_with(
        date_str="2026-07-01",
        title="Plan Repas",
        description="240g",
        existing_note_id=None,
    )


def test_enrich_gpx_checkpoints_tool(tmp_path):
    import gpxpy
    import gpxpy.gpx

    gpx = gpxpy.gpx.GPX()
    trk = gpxpy.gpx.GPXTrack()
    seg = gpxpy.gpx.GPXTrackSegment()
    for i, ele in enumerate([100.0, 250.0, 200.0]):
        seg.points.append(
            gpxpy.gpx.GPXTrackPoint(
                latitude=45.0 + i * 0.01, longitude=6.0, elevation=ele
            )
        )
    trk.segments.append(seg)
    gpx.tracks.append(trk)

    src = tmp_path / "mini.gpx"
    src.write_text(gpx.to_xml(), encoding="utf-8")

    res = server.enrich_gpx_checkpoints(
        gpx_source=str(src),
        checkpoints=[{"name": "CP1", "distance_km": 1.1, "description": "Water"}],
    )
    assert res["waypoints_added"] == 1
    assert len(res["segments"]) == 2
    assert res["output_path"] == str(tmp_path / "mini_checkpoints.gpx")

    err = server.enrich_gpx_checkpoints(
        gpx_source=str(tmp_path / "missing.gpx"),
        checkpoints=[],
    )
    assert err["success"] is False
    assert "not found" in err["error"].lower()


def test_estimate_race_pacing_tool():
    res = server.estimate_race_pacing(
        legs=[
            {
                "from_cp": "START",
                "to_cp": "CP1",
                "distance_km": 12.0,
                "elevation_gain_m": 600.0,
            }
        ],
        peak_km_90d=85.0,
        start_time_iso="2026-12-04T03:00:00+00:00",
    )
    assert res["model_used"] == "multiplicative_ridge_peak_km_90d"
    assert res["total_effort_km"] == 18.0
    assert res["finish_eta_iso"] is not None
    assert len(res["legs"]) == 1

    err = server.estimate_race_pacing(legs=[])
    assert err["success"] is False
    assert "at least one race leg" in err["error"].lower()
