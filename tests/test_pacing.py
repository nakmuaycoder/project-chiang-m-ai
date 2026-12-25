"""Tests for coach_platform.pacing deterministic trail pacing model."""

from __future__ import annotations

import pytest
from coach_platform.pacing import (
    adjust_next_leg_ar1,
    compute_effort_km,
    estimate_race_pacing,
    predict_pace_min_per_kmeff,
)


def test_compute_effort_km():
    assert compute_effort_km(10.0, 500.0) == pytest.approx(15.0)
    assert compute_effort_km(0.0, 0.0) == 0.0


def test_predict_pace_model_selection_and_fatigue_decay():
    pace_early, model_base, rmse_base = predict_pace_min_per_kmeff(0.0, 140.0)
    pace_late, _, _ = predict_pace_min_per_kmeff(100.0, 40.0)
    assert model_base == "multiplicative_ols_base"
    assert rmse_base == pytest.approx(19.6)
    assert pace_late > pace_early  # fatigue slows pace down

    pace_peak, model_peak, rmse_peak = predict_pace_min_per_kmeff(
        0.0, 140.0, peak_km_90d=95.0
    )
    pace_low, _, _ = predict_pace_min_per_kmeff(0.0, 140.0, peak_km_90d=65.0)
    assert model_peak == "multiplicative_ridge_peak_km_90d"
    assert rmse_peak == pytest.approx(19.0)
    assert pace_peak < pace_low  # higher peak volume predicts faster pace


def test_estimate_race_pacing_eta_and_cutoff_warning():
    legs = [
        {
            "from_cp": "START",
            "to_cp": "CP1",
            "distance_km": 10.0,
            "elevation_gain_m": 500.0,
            "elevation_loss_m": 200.0,
            "rest_min_after": 10.0,
            "cutoff_iso": "2026-12-04T06:00:00+00:00",
        },
        {
            "from_cp": "CP1",
            "to_cp": "CP2",
            "distance_km": 15.0,
            "elevation_gain_m": 1000.0,
            "elevation_loss_m": 400.0,
            "cutoff_iso": "2026-12-04T07:00:00+00:00",
        },
    ]
    res = estimate_race_pacing(
        legs=legs,
        peak_km_90d=90.0,
        start_time_iso="2026-12-04T03:00:00+00:00",
    )
    assert res.model_used == "multiplicative_ridge_peak_km_90d"
    assert res.total_distance_km == pytest.approx(25.0)
    assert res.total_elevation_gain_m == pytest.approx(1500.0)
    assert res.total_effort_km == pytest.approx(40.0)
    assert res.total_rest_min == pytest.approx(10.0)
    assert res.total_elapsed_min == pytest.approx(res.total_moving_min + 10.0)
    assert res.finish_eta_iso is not None
    assert len(res.legs) == 2
    assert res.legs[0].eta_iso is not None
    assert res.legs[0].high_min >= res.legs[0].estimated_min + res.rmse_min
    assert res.legs[1].cutoff_warning is True
    assert any("CP2" in w for w in res.warnings)


def test_estimate_race_pacing_rejects_empty_legs():
    with pytest.raises(ValueError, match="At least one race leg"):
        estimate_race_pacing([])


def test_adjust_next_leg_ar1():
    # Runner was +1.0 min/kmeff slower than base on previous leg
    adj = adjust_next_leg_ar1(
        base_pace_min_per_kmeff=8.0,
        prev_actual_pace_min_per_kmeff=8.0,
        prev_base_pace_min_per_kmeff=7.0,
        alpha=0.66,
    )
    assert adj == pytest.approx(8.66)
    # Floor protection against unrealistically fast pace
    fast = adjust_next_leg_ar1(4.0, 2.0, 8.0, alpha=0.66)
    assert fast == pytest.approx(3.5)
