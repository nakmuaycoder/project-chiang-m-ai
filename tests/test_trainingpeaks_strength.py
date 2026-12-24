"""Unit tests for Peaksware Strength v2 provider and MCP tools."""

from datetime import date, timedelta
from unittest.mock import MagicMock, patch

import pytest
from coach_platform import server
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

    # Unknown parameter rejected (using valid catalogue ID 5218)
    with pytest.raises(ValueError, match="unknown parameter"):
        build_strength_blocks(
            [
                {
                    "type": "SingleExercise",
                    "exercises": [{"id": "5218", "sets": [{"Foo": 1}]}],
                }
            ]
        )

    # Superset mismatched set counts rejected (using valid catalogue IDs)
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


@patch.object(TrainingPeaksClient, "_get_access_token", return_value="tok")
@patch.object(TrainingPeaksClient, "_get_athlete_id", return_value=42)
def test_upsert_strength_create_and_full_doc_update(_mock_ath, _mock_tok):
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

    # Update does full-document round-trip preserving existing server fields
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
        {"id": "999", "date": future, "title": "Strength B", "blocks": _sample_blocks()}
    )
    assert res_update["success"] is True
    assert res_update["action"] == "updated"
    updated_payload = session.post.call_args.kwargs["json"]
    assert updated_payload["customServerField"] == "keep-me"
    assert updated_payload["title"] == "Strength B"


@patch.object(TrainingPeaksClient, "_get_access_token", return_value="tok")
@patch.object(TrainingPeaksClient, "_get_athlete_id", return_value=42)
def test_strength_safety_guard_blocks_past_and_completed(_mock_ath, _mock_tok):
    tp = TrainingPeaksClient()
    session = MagicMock()
    past_r = MagicMock()
    past_r.status_code = 200
    past_r.json.return_value = {
        "data": {
            "id": "10",
            "prescribedDate": _past(2),
            "snapshot": {"completedSets": 0},
        }
    }
    session.get.return_value = past_r
    tp._session = session

    client = TrainingPeaksStrengthClient(tp)
    with pytest.raises(ValueError, match="past strength workout"):
        client.delete_strength_workout("10")

    done_r = MagicMock()
    done_r.status_code = 200
    done_r.json.return_value = {
        "data": {
            "id": "11",
            "prescribedDate": _future(2),
            "executedDurationInSeconds": 1800,
            "snapshot": {"completedSets": 3},
        }
    }
    session.get.return_value = done_r
    with pytest.raises(ValueError, match="completed strength workout"):
        client.delete_strength_workout("11")


def test_strength_mcp_tools_dry_run_and_auth_error(monkeypatch):
    provider = MagicMock()
    monkeypatch.setattr(server, "_get_strength_provider", lambda: provider)

    future = _future(2)
    dry = server.upsert_strength_workout(
        {"date": future, "title": "Core", "blocks": _sample_blocks()}
    )
    assert dry["dry_run"] is True
    assert dry["action"] == "create"
    provider.upsert_strength_workout.assert_not_called()

    dry_del = server.delete_strength_workout("123")
    assert dry_del["dry_run"] is True
    provider.delete_strength_workout.assert_not_called()

    provider.get_strength_workouts.side_effect = PlatformAuthError("HTTP 401")
    err = server.get_strength_workouts(future, future)
    assert err[0]["error"] == "auth_expired"


def test_legacy_strength_v1_emits_deprecation_warning():
    from coach_platform.models import StrengthWorkout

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

    # Via MCP tool wrapper
    err = server.search_exercises(query="", muscle_group=None)
    assert err["count"] == 0
    assert "error" in err
