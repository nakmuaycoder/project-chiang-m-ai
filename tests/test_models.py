"""Unit tests for coach_platform.models."""

import pytest
from coach_platform.models import (
    RideWorkout,
    RunWorkout,
    Step,
    StrengthWorkout,
    Workout,
    Zone,
)
from pydantic import ValidationError


def test_type_inference_run():
    workout = Workout(
        name="[Coach] W10 : Trail/CAP Strides [40min]",
        description="Trail strides",
        steps=[],
    )
    assert isinstance(workout, RunWorkout)
    assert workout.type == "Run"


def test_type_inference_ride():
    workout = Workout(
        name="[Coach] W10 : Vélo Endurance [Z2]",
        description="Easy ride",
        steps=[],
    )
    assert isinstance(workout, RideWorkout)
    assert workout.type == "Ride"


def test_type_inference_strength():
    with pytest.warns(DeprecationWarning, match="StrengthWorkout.*deprecated"):
        workout = Workout(
            name="[Coach] W10 : Musculation Haut du corps [45min]",
            description="Upper body",
            blocks=[
                {
                    "name": "General",
                    "exercises": [{"name": "Push-ups", "sets": 3, "reps": "12"}],
                }
            ],
            estimated_duration=2700,
        )
    assert isinstance(workout, StrengthWorkout)
    assert workout.type == "WeightTraining"
    assert "━━━ GENERAL ━━━" in workout.to_intervals_description()


def test_zone_parsing_and_run_lthr_enforcement():
    zone_pct = Zone(z="70-80%")
    assert zone_pct.start == 70
    assert zone_pct.end == 80

    zone_hr = Zone(z="80-90% HR")
    assert zone_hr.unit == "LTHR"
    assert "LTHR" in zone_hr.to_value()

    zone_z2 = Zone(z="Z2")
    assert (zone_z2.start, zone_z2.end) == (56, 75)

    run = Workout(
        name="Easy Run",
        description="Base",
        type="Run",
        steps=[{"repetitions": 1, "steps": [{"duration": "30m", "zone": {"z": "Z2"}}]}],
    )
    z = run.steps[0].steps[0].zone
    assert z.unit == "LTHR"
    assert (z.start, z.end) == (85, 89)


def test_duration_parsing_and_moving_time():
    assert Step(duration="1h 30m", zone={"z": "Z2"}).duration == 5400
    assert Step(duration="45m", zone={"z": "Z3"}).duration == 2700
    assert Step(duration="30s", zone={"z": "100%"}).duration == 30

    workout = Workout(
        name="Test Run",
        description="Intervals",
        type="Run",
        steps=[
            {
                "repetitions": 2,
                "steps": [
                    {"duration": "10m", "zone": {"z": "Z2"}},
                    {"duration": "5m", "zone": {"z": "Z3"}},
                ],
            },
            {"repetitions": 1, "steps": [{"duration": "15m", "zone": {"z": "Z1"}}]},
        ],
    )
    assert workout.moving_time == 2700


def test_step_rejects_non_positive_duration():
    for bad in (0, -30, "0", "0s"):
        with pytest.raises(ValidationError):
            Step(duration=bad, zone={"z": "Z2"})
