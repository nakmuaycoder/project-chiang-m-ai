"""Unit tests for coach_platform.providers.trainingpeaks."""

from datetime import date, timedelta
from unittest.mock import MagicMock, patch

import pytest
from coach_platform.models import Workout
from coach_platform.providers.base import PlatformAuthError
from coach_platform.providers.trainingpeaks import TrainingPeaksClient


def _future_date(days: int = 3) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


def _past_date(days: int = 3) -> str:
    return (date.today() - timedelta(days=days)).isoformat()


@patch("coach_platform.providers.trainingpeaks.requests.get")
def test_token_exchange_raises_platform_auth_error_on_401(mock_get):
    resp = MagicMock()
    resp.status_code = 401
    mock_get.return_value = resp

    client = TrainingPeaksClient()
    with patch("coach_platform.config.Settings.get_tp_cookie", return_value="bad"):
        with pytest.raises(PlatformAuthError, match="401"):
            client._get_access_token()


@patch("requests.Session.get")
@patch.object(TrainingPeaksClient, "_get_access_token", return_value="tok")
@patch.object(TrainingPeaksClient, "_get_athlete_id", return_value=42)
def test_get_workouts_raises_platform_auth_error_on_403(_mock_ath, _mock_tok, mock_get):
    resp = MagicMock()
    resp.status_code = 403
    mock_get.return_value = resp

    client = TrainingPeaksClient()
    with pytest.raises(PlatformAuthError, match="403"):
        client.get_workouts("2026-01-01", "2026-01-07")


@patch("requests.Session.get")
@patch("requests.Session.post")
@patch.object(TrainingPeaksClient, "_get_access_token", return_value="tok")
@patch.object(TrainingPeaksClient, "_get_athlete_id", return_value=42)
def test_get_workouts_preserves_workout_id_and_planned_fields(
    _mock_ath, _mock_tok, mock_post, mock_get
):
    get_r = MagicMock()
    get_r.status_code = 200
    get_r.json.return_value = [
        {
            "workoutId": 999111,
            "title": "Trail Long Run",
            "workoutTypeValueId": 3,
            "workoutDay": "2026-06-01T00:00:00",
            "totalTimePlanned": 2.5,
            "tssPlanned": 140.0,
            "elevationGainPlanned": 800.0,
            "totalTime": 2.4,
            "tssActual": 135.0,
            "elevationGain": 790.0,
        },
        {
            "workoutId": 999112,
            "title": "Day Note Ignored Here",
            "workoutTypeValueId": 100,
            "workoutDay": "2026-06-01T00:00:00",
        },
    ]
    mock_get.return_value = get_r

    post_r = MagicMock()
    post_r.status_code = 200
    post_r.json.return_value = {
        "dataElements": [
            {
                "identifier": "HeartRate",
                "zones": [{"min": 0, "max": 120}, {"min": 121, "max": 150}],
            }
        ],
        "data": [{"time": 0, "HeartRate": 115}, {"time": 120, "HeartRate": 130}],
    }
    mock_post.return_value = post_r

    client = TrainingPeaksClient()
    records = client.get_workouts("2026-06-01", "2026-06-01")
    assert len(records) == 1
    assert records[0]["workoutId"] == 999111
    assert records[0]["PlannedTSS"] == 140.0
    assert records[0]["PlannedElevation"] == 800.0
    assert records[0]["HRZone2Minutes"] == 2


@patch("coach_platform.providers.trainingpeaks.requests.put")
@patch("coach_platform.providers.trainingpeaks.requests.get")
@patch.object(TrainingPeaksClient, "_get_access_token", return_value="tok")
@patch.object(TrainingPeaksClient, "_get_athlete_id", return_value=42)
def test_update_workout_puts_future_planned_workout(
    _mock_ath, _mock_tok, mock_get, mock_put
):
    future = _future_date(5)
    existing_r = MagicMock()
    existing_r.status_code = 200
    existing_r.json.return_value = {
        "workoutId": 555,
        "workoutDay": f"{future}T00:00:00",
        "totalTime": None,
    }
    mock_get.return_value = existing_r

    put_r = MagicMock()
    put_r.status_code = 200
    put_r.text = '{"workoutId": 555}'
    put_r.json.return_value = {"workoutId": 555}
    mock_put.return_value = put_r

    workout = Workout(
        name="Updated Tempo Run",
        description="Steady Z3",
        type="Run",
        start_date_local=future,
        steps=[{"repetitions": 1, "steps": [{"duration": "45m", "zone": {"z": "Z2"}}]}],
    )
    client = TrainingPeaksClient()
    res = client.update_workout(555, workout)

    assert res["success"] is True
    assert res["action"] == "updated"
    assert res["workout_id"] == 555
    mock_put.assert_called_once()
    sent_json = mock_put.call_args.kwargs["json"]
    assert sent_json["workoutId"] == 555
    assert sent_json["workoutDay"] == future
    assert "structure" in sent_json


@patch("coach_platform.providers.trainingpeaks.requests.get")
@patch.object(TrainingPeaksClient, "_get_access_token", return_value="tok")
@patch.object(TrainingPeaksClient, "_get_athlete_id", return_value=42)
def test_safety_guard_blocks_past_workout_update_and_delete(
    _mock_ath, _mock_tok, mock_get
):
    past = _past_date(2)
    existing_r = MagicMock()
    existing_r.status_code = 200
    existing_r.json.return_value = {
        "workoutId": 777,
        "workoutDay": f"{past}T00:00:00",
        "totalTime": None,
    }
    mock_get.return_value = existing_r

    workout = Workout(
        name="Should Fail",
        description="Nope",
        type="Run",
        start_date_local=_future_date(2),
        steps=[{"repetitions": 1, "steps": [{"duration": "30m", "zone": {"z": "Z2"}}]}],
    )
    client = TrainingPeaksClient()
    with pytest.raises(ValueError, match="past workout"):
        client.update_workout(777, workout)
    with pytest.raises(ValueError, match="past workout"):
        client.delete_workout(777)


@patch("coach_platform.providers.trainingpeaks.requests.get")
@patch.object(TrainingPeaksClient, "_get_access_token", return_value="tok")
@patch.object(TrainingPeaksClient, "_get_athlete_id", return_value=42)
def test_safety_guard_blocks_completed_workout_delete(_mock_ath, _mock_tok, mock_get):
    today = date.today().isoformat()
    existing_r = MagicMock()
    existing_r.status_code = 200
    existing_r.json.return_value = {
        "workoutId": 888,
        "workoutDay": f"{today}T00:00:00",
        "totalTime": 1.25,
    }
    mock_get.return_value = existing_r

    client = TrainingPeaksClient()
    with pytest.raises(ValueError, match="completed workout"):
        client.delete_workout(888)


@patch("coach_platform.providers.trainingpeaks.requests.put")
@patch("coach_platform.providers.trainingpeaks.requests.post")
@patch("requests.Session.get")
@patch.object(TrainingPeaksClient, "_get_access_token", return_value="tok")
@patch.object(TrainingPeaksClient, "_get_athlete_id", return_value=42)
def test_upsert_day_note_updates_existing_prefix_else_creates(
    _mock_ath, _mock_tok, mock_get, mock_post, mock_put
):
    # First call: existing note matches prefix -> PUT
    get_r = MagicMock()
    get_r.status_code = 200
    get_r.json.return_value = [
        {
            "workoutId": 321,
            "workoutDay": "2026-07-10T00:00:00",
            "title": "Plan Repas Demain : 240g",
            "description": "Old",
            "workoutTypeValueId": 100,
        }
    ]
    mock_get.return_value = get_r

    put_r = MagicMock()
    put_r.status_code = 200
    mock_put.return_value = put_r

    client = TrainingPeaksClient()
    res_upd = client.upsert_day_note(
        "2026-07-10", "Plan Repas Demain : 320g", "Updated rice"
    )
    assert res_upd["success"] is True
    assert res_upd["action"] == "updated"
    assert res_upd["note_id"] == 321
    mock_put.assert_called_once()
    mock_post.assert_not_called()

    # Second call: no matching note -> POST
    get_r.json.return_value = []
    post_r = MagicMock()
    post_r.status_code = 200
    post_r.text = '{"workoutId": 654}'
    post_r.json.return_value = {"workoutId": 654}
    mock_post.return_value = post_r

    res_new = client.upsert_day_note("2026-07-11", "Race Briefing", "Check poles")
    assert res_new["success"] is True
    assert res_new["action"] == "created"
    assert res_new["note_id"] == 654
    mock_post.assert_called_once()


def test_format_tp_structure_polyline_alternates_repetitions():
    workout = Workout(
        name="30/30 Intervals",
        description="Alternating",
        type="Ride",
        steps=[
            {
                "repetitions": 2,
                "steps": [
                    {"duration": 30, "zone": {"z": "Z5"}},
                    {"duration": 30, "zone": {"z": "Z1"}},
                ],
            }
        ],
    )
    client = TrainingPeaksClient()
    formatted = client._format_tp_structure(workout)
    polyline = formatted["wire"]["polyline"]
    # 4 points per step * 2 steps * 2 reps = 16 points
    assert len(polyline) == 16
    # Peak intensity order: Z5 (1.2), Z1 (0.55), Z5 (1.2), Z1 (0.55)
    peaks = [polyline[i][1] for i in range(1, len(polyline), 4)]
    assert peaks == [1.2, 0.55, 1.2, 0.55]


@patch("coach_platform.providers.trainingpeaks.requests.get")
@patch.object(TrainingPeaksClient, "_get_access_token", return_value="tok")
@patch.object(TrainingPeaksClient, "_get_athlete_id", return_value=42)
def test_safety_guard_blocks_manual_tss_workout(_mock_ath, _mock_tok, mock_get):
    today = date.today().isoformat()
    existing_r = MagicMock()
    existing_r.status_code = 200
    existing_r.json.return_value = {
        "workoutId": 889,
        "workoutDay": f"{today}T00:00:00",
        "totalTime": None,
        "tssActual": 65.0,
    }
    mock_get.return_value = existing_r

    client = TrainingPeaksClient()
    with pytest.raises(ValueError, match="tssActual"):
        client.delete_workout(889)
