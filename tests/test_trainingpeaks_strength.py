"""Unit tests for Peaksware Strength v2 provider and MCP tools."""

from datetime import date, timedelta
from unittest.mock import MagicMock, patch

import pytest
import requests
from coach_platform import server
from coach_platform.models import StrengthWorkout
from coach_platform.providers.base import PlatformAuthError
from coach_platform.providers.trainingpeaks import TrainingPeaksClient
from coach_platform.providers.trainingpeaks_strength import (
    TrainingPeaksStrengthClient,
    build_strength_blocks,
    search_exercises,
)


def _future(days: int = 3) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


def _past(days: int = 3) -> str:
    return (date.today() - timedelta(days=days)).isoformat()


def _sample_blocks():
    return [
        {
            "type": "SingleExercise",
            "title": "Banded Push Up",
            "exercises": [
                {
                    "id": "5218",
                    "title": "Banded Push Up",
                    "sets": [{"Reps": 10}, {"Reps": 10}, {"Reps": 10}],
                }
            ],
        }
    ]


def test_build_strength_blocks_valid_and_validation_errors():
    built = build_strength_blocks(_sample_blocks())
    assert len(built) == 1
    assert built[0]["blockType"] == "SingleExercise"
    presc = built[0]["prescriptions"][0]
    assert presc["exercise"]["id"] == "5218"
    assert presc["parameters"] == [{"parameter": "Reps", "inputFormat": "Integer"}]
    assert len(presc["sets"]) == 3
    assert presc["sets"][0]["parameterValues"][0]["prescribedValue"] == "10"

    # RPE is Integer inputFormat
    rpe_built = build_strength_blocks(
        [
            {
                "type": "SingleExercise",
                "exercises": [{"id": "5218", "sets": [{"Reps": 10, "RPE": 8}]}],
            }
        ]
    )
    rpe_params = rpe_built[0]["prescriptions"][0]["parameters"]
    assert {"parameter": "RPE", "inputFormat": "Integer"} in rpe_params

    # Unknown exercise ID rejected locally (prevents Peaksware HTTP 500)
    with pytest.raises(ValueError, match="not found in the Peaksware"):
        build_strength_blocks(
            [
                {
                    "type": "SingleExercise",
                    "exercises": [{"id": "999999999", "sets": [{"Reps": 10}]}],
                }
            ]
        )

    # Unknown parameter rejected
    with pytest.raises(ValueError, match="unknown parameter"):
        build_strength_blocks(
            [
                {
                    "type": "SingleExercise",
                    "exercises": [{"id": "5218", "sets": [{"Foo": 1}]}],
                }
            ]
        )

    # Invalid parameter values rejected
    for bad_set in (
        {"Reps": None},
        {"Reps": True},
        {"Reps": ""},
        {"Reps": "abc"},
        {"Reps": -5},
        {"Reps": 10.5},
        {"RPE": 8.5},
        {"RPE": 11},
        {"RPE": 0},
        {"WeightKg": -2},
        {"Duration": 0},
    ):
        with pytest.raises(ValueError):
            build_strength_blocks(
                [
                    {
                        "type": "SingleExercise",
                        "exercises": [{"id": "5218", "sets": [bad_set]}],
                    }
                ]
            )

    # Superset mismatched set counts rejected
    with pytest.raises(ValueError, match="same number of sets"):
        build_strength_blocks(
            [
                {
                    "type": "Superset",
                    "exercises": [
                        {"id": "5218", "sets": [{"Reps": 10}, {"Reps": 10}]},
                        {"id": "144", "sets": [{"Reps": 10}]},
                    ],
                }
            ]
        )


def test_build_strength_blocks_circuit_warmup_cooldown_defaults():
    blocks = build_strength_blocks(
        [
            {"type": "WarmUp", "exercises": [{"id": "71", "sets": [{"Duration": 30}]}]},
            {
                "type": "Circuit",
                "exercises": [
                    {"id": "144", "sets": [{"Reps": 10, "WeightKg": 16}]},
                    {"id": "71", "sets": [{"Duration": 45}]},
                ],
            },
            {
                "type": "CoolDown",
                "exercises": [{"id": "71", "sets": [{"Duration": 30}]}],
            },
        ]
    )
    assert [b["blockType"] for b in blocks] == ["WarmUp", "Circuit", "CoolDown"]
    assert blocks[1]["title"] == "Circuit"


@patch.object(TrainingPeaksClient, "_get_access_token", return_value="tok")
@patch.object(TrainingPeaksClient, "_get_athlete_id", return_value=42)
def test_get_strength_workouts_and_detail(_mock_ath, _mock_tok):
    tp = TrainingPeaksClient()
    session = MagicMock()
    list_r = MagicMock()
    list_r.status_code = 200
    list_r.json.return_value = [{"id": "46206968", "title": "Upper"}]
    detail_r = MagicMock()
    detail_r.status_code = 200
    detail_r.json.return_value = {"data": {"id": "46206968", "blocks": []}}
    session.get.side_effect = [list_r, detail_r]
    tp._session = session

    client = TrainingPeaksStrengthClient(tp)
    items = client.get_strength_workouts("2026-12-25", "2026-12-25")
    assert items == [{"id": "46206968", "title": "Upper"}]
    detail = client.get_strength_workout("46206968")
    assert detail == {"id": "46206968", "blocks": []}

    # Invalid range & unsafe IDs rejected (allowlist)
    with pytest.raises(ValueError, match="start_date"):
        client.get_strength_workouts("2026-12-26", "2026-12-25")
    for bad_id in ("12/34", "../foo", "..", "12%2f34"):
        with pytest.raises(ValueError, match="Invalid workout_id"):
            client.get_strength_workout(bad_id)


@patch.object(TrainingPeaksClient, "_get_access_token", return_value="tok")
@patch.object(TrainingPeaksClient, "_get_athlete_id", return_value=42)
def test_upsert_strength_create_update_and_non_json_200(_mock_ath, _mock_tok):
    tp = TrainingPeaksClient()
    session = MagicMock()
    post_r = MagicMock()
    post_r.status_code = 200
    post_r.text = '{"data": {"id": "999"}}'
    post_r.json.return_value = {"data": {"id": "999"}}
    session.post.return_value = post_r
    tp._session = session

    client = TrainingPeaksStrengthClient(tp)
    future = _future(3)
    res_create = client.upsert_strength_workout(
        {"date": future, "title": "Strength A", "blocks": _sample_blocks()}
    )
    assert res_create["success"] is True
    assert res_create["action"] == "created"
    assert res_create["workout_id"] == "999"
    sent = session.post.call_args.kwargs["json"]
    assert sent["calendarId"] == 42
    assert sent["workoutType"] == "StructuredStrength"

    # Update does full-document round-trip preserving existing server fields & order
    existing_r = MagicMock()
    existing_r.status_code = 200
    existing_r.json.return_value = {
        "data": {
            "id": "999",
            "calendarId": 42,
            "workoutType": "StructuredStrength",
            "prescribedDate": future,
            "title": "Strength A",
            "customServerField": "keep-me",
            "snapshot": {"completedSets": 0},
        }
    }
    session.get.return_value = existing_r
    res_update = client.upsert_strength_workout(
        {
            "id": "999",
            "date": future,
            "title": "Strength B",
            "order_on_day": 2,
            "blocks": _sample_blocks(),
        }
    )
    assert res_update["success"] is True
    assert res_update["action"] == "updated"
    updated_payload = session.post.call_args.kwargs["json"]
    assert updated_payload["customServerField"] == "keep-me"
    assert updated_payload["title"] == "Strength B"
    assert updated_payload["orderOnDay"] == 2

    # 200 OK with non-JSON body falls back to workout_id
    non_json_r = MagicMock()
    non_json_r.status_code = 200
    non_json_r.text = "OK"
    non_json_r.json.side_effect = ValueError("No JSON")
    session.post.return_value = non_json_r
    res_ok = client.upsert_strength_workout(
        {"id": "999", "date": future, "blocks": _sample_blocks()}
    )
    assert res_ok["success"] is True
    assert res_ok["workout_id"] == "999"


@patch.object(TrainingPeaksClient, "_get_access_token", return_value="tok")
@patch.object(TrainingPeaksClient, "_get_athlete_id", return_value=42)
def test_strength_guards_invalid_dates_past_completed_and_type(_mock_ath, _mock_tok):
    tp = TrainingPeaksClient()
    session = MagicMock()
    tp._session = session
    client = TrainingPeaksStrengthClient(tp)

    # Past & invalid dates rejected on create before any HTTP call
    with pytest.raises(ValueError, match="past date"):
        client.upsert_strength_workout({"date": _past(2), "blocks": _sample_blocks()})
    with pytest.raises(ValueError, match="Invalid date"):
        client.upsert_strength_workout(
            {"date": "2026-02-30", "blocks": _sample_blocks()}
        )
    with pytest.raises(ValueError, match="Invalid date"):
        client.upsert_strength_workout({"date": "abc", "blocks": _sample_blocks()})
    with pytest.raises(ValueError, match="Invalid date"):
        client.upsert_strength_workout(
            {"date": "2026-12-30garbage", "blocks": _sample_blocks()}
        )
    with pytest.raises(ValueError, match="Invalid date"):
        client.upsert_strength_workout(
            {"date": "2026-12-25 garbage", "blocks": _sample_blocks()}
        )
    with pytest.raises(ValueError, match="Invalid date"):
        client.upsert_strength_workout(
            {"date": "2026-12-25Tnotatime", "blocks": _sample_blocks()}
        )
    # Empty id="" must fail validation instead of silently creating a new workout
    with pytest.raises(ValueError, match="must not be empty"):
        client.upsert_strength_workout(
            {"id": "", "date": _future(2), "blocks": _sample_blocks()}
        )

    # Past workout rejected on update & delete
    past_r = MagicMock()
    past_r.status_code = 200
    past_r.json.return_value = {
        "data": {
            "id": "10",
            "workoutType": "StructuredStrength",
            "prescribedDate": _past(2),
            "snapshot": {"completedSets": 0},
        }
    }
    session.get.return_value = past_r
    with pytest.raises(ValueError, match="past strength workout"):
        client.upsert_strength_workout(
            {"id": "10", "date": _future(2), "blocks": _sample_blocks()}
        )
    with pytest.raises(ValueError, match="past strength workout"):
        client.delete_strength_workout("10")

    # Completed workout rejected on update & delete
    done_r = MagicMock()
    done_r.status_code = 200
    done_r.json.return_value = {
        "data": {
            "id": "11",
            "workoutType": "StructuredStrength",
            "prescribedDate": _future(2),
            "executedDurationInSeconds": 1800,
            "snapshot": {"completedSets": 3},
        }
    }
    session.get.return_value = done_r
    with pytest.raises(ValueError, match="completed strength workout"):
        client.upsert_strength_workout(
            {"id": "11", "date": _future(2), "blocks": _sample_blocks()}
        )
    with pytest.raises(ValueError, match="completed strength workout"):
        client.delete_strength_workout("11")

    # Unexpected workoutType rejected on update
    wrong_type_r = MagicMock()
    wrong_type_r.status_code = 200
    wrong_type_r.json.return_value = {
        "data": {
            "id": "12",
            "workoutType": "Run",
            "prescribedDate": _future(2),
            "snapshot": {"completedSets": 0},
        }
    }
    session.get.return_value = wrong_type_r
    with pytest.raises(ValueError, match="unexpected workoutType"):
        client.upsert_strength_workout(
            {"id": "12", "date": _future(2), "blocks": _sample_blocks()}
        )


@patch.object(TrainingPeaksClient, "_get_access_token", return_value="tok")
@patch.object(TrainingPeaksClient, "_get_athlete_id", return_value=42)
def test_delete_strength_workout_success_and_http_error(_mock_ath, _mock_tok):
    tp = TrainingPeaksClient()
    session = MagicMock()
    existing_r = MagicMock()
    existing_r.status_code = 200
    existing_r.json.return_value = {
        "data": {
            "id": "20",
            "workoutType": "StructuredStrength",
            "prescribedDate": _future(2),
            "snapshot": {"completedSets": 0},
        }
    }
    session.get.return_value = existing_r
    del_r = MagicMock()
    del_r.status_code = 200
    session.delete.return_value = del_r
    tp._session = session

    client = TrainingPeaksStrengthClient(tp)
    res = client.delete_strength_workout("20")
    assert res == {"success": True, "action": "deleted", "workout_id": "20"}

    # HTTP 500 error returns structured failure
    err_r = MagicMock()
    err_r.status_code = 500
    err_r.raise_for_status.side_effect = requests.HTTPError("500 Server Error")
    session.delete.return_value = err_r
    res_err = client.delete_strength_workout("20")
    assert res_err["success"] is False
    assert "500" in res_err["error"]

    # 401 raises PlatformAuthError
    auth_r = MagicMock()
    auth_r.status_code = 401
    session.delete.return_value = auth_r
    with pytest.raises(PlatformAuthError, match="401"):
        client.delete_strength_workout("20")


def test_strength_mcp_tools_dry_run_validation_and_errors(monkeypatch):
    provider = MagicMock()
    monkeypatch.setattr(server, "_get_strength_provider", lambda: provider)

    future = _future(2)
    dry = server.upsert_strength_workout(
        {"date": future, "title": "Core", "blocks": _sample_blocks()}
    )
    assert dry["dry_run"] is True
    assert dry["action"] == "create"
    provider.upsert_strength_workout.assert_not_called()

    # Invalid & past dates fail even in dry_run=True
    for bad_date in ("2026-02-30", "2026-12-30garbage", "yesterday", _past(2)):
        res_bad = server.upsert_strength_workout(
            {"date": bad_date, "title": "Core", "blocks": _sample_blocks()},
            dry_run=True,
        )
        assert res_bad["success"] is False
        assert "error" in res_bad

    # Empty id="" and invalid order_on_day must fail validation even in dry_run=True
    res_empty_id = server.upsert_strength_workout(
        {"id": "", "date": future, "title": "Core", "blocks": _sample_blocks()},
        dry_run=True,
    )
    assert res_empty_id["success"] is False
    assert "empty" in res_empty_id["error"]
    for bad_order in ("abc", True, -1):
        res_bad_order = server.upsert_strength_workout(
            {
                "date": future,
                "title": "Core",
                "order_on_day": bad_order,
                "blocks": _sample_blocks(),
            },
            dry_run=True,
        )
        assert res_bad_order["success"] is False

    dry_del = server.delete_strength_workout("123")
    assert dry_del["dry_run"] is True
    provider.delete_strength_workout.assert_not_called()

    # Invalid workout_id rejected even in delete dry_run=True
    for bad_wid in ("", "../foo"):
        bad_del = server.delete_strength_workout(bad_wid, dry_run=True)
        assert bad_del["success"] is False
        assert "error" in bad_del

    # Unexpected error on live delete/upsert returns structured failure
    provider.delete_strength_workout.side_effect = RuntimeError("GET 500")
    assert server.delete_strength_workout("123", dry_run=False)["success"] is False
    provider.upsert_strength_workout.side_effect = RuntimeError("GET 500")
    assert (
        server.upsert_strength_workout(
            {"id": "123", "date": future, "blocks": _sample_blocks()},
            dry_run=False,
        )["success"]
        is False
    )

    provider.get_strength_workouts.side_effect = PlatformAuthError("HTTP 401")
    err = server.get_strength_workouts(future, future)
    assert err[0]["error"] == "auth_expired"

    provider.get_strength_workouts.side_effect = RuntimeError("timeout")
    err2 = server.get_strength_workouts(future, future)
    assert err2[0]["success"] is False
    assert "timeout" in err2[0]["error"]

    provider.get_strength_workout.side_effect = RuntimeError("404")
    err3 = server.get_strength_workout("999")
    assert err3["success"] is False
    assert "404" in err3["error"]


def test_legacy_strength_v1_emits_deprecation_warning():
    with pytest.warns(DeprecationWarning, match="StrengthWorkout.*deprecated"):
        StrengthWorkout(
            name="Old Strength",
            description="Legacy",
            blocks=[
                {
                    "name": "Core",
                    "exercises": [{"name": "Plank", "sets": 3, "reps": "45s"}],
                }
            ],
        )


def test_search_exercises_offline():
    res = search_exercises(query="goblet squat", limit=5)
    assert res["count"] >= 1
    assert res["exercises"][0]["title"] == "Goblet Squat"
    assert res["exercises"][0]["id"] == "144"
    assert "Reps" in res["exercises"][0]["parameters"]

    # limit=0 clamps to 1 (not 20)
    clamped = search_exercises(muscle_group="quads", limit=0)
    assert clamped["count"] == 1

    # Via MCP tool wrapper
    err = server.search_exercises(query="", muscle_group=None)
    assert err["count"] == 0
    assert "error" in err
