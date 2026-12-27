"""Deterministic checkpoint-to-checkpoint trail pacing model.

Calibrated on 43 official UTMB moving segments across 9 races (20K to 100M),
strictly excluding checkpoint rest time (exit[n] -> entry[n+1]).

Default models (evaluated with Leave-One-Race-Out CV):
- 2-feature multiplicative OLS (done_kmeff, rem_kmeff):
  MAE = 13.5 min, RMSE = 19.6 min, R2_CV = +0.866
- 3-feature multiplicative Ridge (done_kmeff, rem_kmeff, peak_km_90d, lam=3):
  MAE = 13.0 min, RMSE = 19.0 min, R2_CV = +0.873
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from pydantic import BaseModel, Field

# Calibrated multiplicative pace coefficients (min / effort-km)
BASE_OLS_COEFFS: dict[str, float] = {
    "intercept": 5.067921,
    "done_kmeff": 0.043943,
    "rem_kmeff": 0.006018,
}

PEAK_KM_RIDGE_COEFFS: dict[str, float] = {
    "intercept": 6.910385,
    "done_kmeff": 0.045047,
    "rem_kmeff": 0.008293,
    "peak_km_90d": -0.023960,
}

DEFAULT_MIN_PACE_MIN_PER_KMEFF = 3.5
DEFAULT_RMSE_MIN_BASE = 19.6
DEFAULT_RMSE_MIN_PEAK = 19.0
DEFAULT_AR1_ALPHA = 0.66


class LegInput(BaseModel):
    """Input description of a single race leg between two checkpoints."""

    from_cp: str = Field(..., description="Origin checkpoint name.")
    to_cp: str = Field(..., description="Destination checkpoint name.")
    distance_km: float = Field(..., ge=0.0, description="Leg distance in km.")
    elevation_gain_m: float = Field(
        default=0.0, ge=0.0, description="Leg positive elevation gain (D+) in meters."
    )
    elevation_loss_m: float = Field(
        default=0.0, ge=0.0, description="Leg negative elevation loss (D-) in meters."
    )
    rest_min_after: float = Field(
        default=0.0,
        ge=0.0,
        description="Planned stop duration at destination checkpoint (minutes).",
    )
    cutoff_iso: str | None = Field(
        default=None,
        description="Optional official cutoff ISO datetime at destination checkpoint.",
    )


class LegPacingEstimate(BaseModel):
    """Predicted moving time, confidence band, and ETA for a single leg."""

    from_cp: str
    to_cp: str
    distance_km: float
    elevation_gain_m: float
    elevation_loss_m: float
    effort_km: float
    done_effort_km: float
    rem_effort_km: float
    estimated_pace_min_per_kmeff: float
    estimated_kmeff_per_h: float
    estimated_min: float
    low_min: float
    high_min: float
    rest_min_after: float
    cum_moving_min: float
    cum_total_min: float
    eta_iso: str | None = None
    cutoff_iso: str | None = None
    cutoff_margin_min: float | None = None
    cutoff_warning: bool = False


class RacePacingResult(BaseModel):
    """Full race pacing forecast returned by `estimate_race_pacing`."""

    model_used: str
    rmse_min: float
    peak_km_90d: float | None = None
    total_distance_km: float
    total_elevation_gain_m: float
    total_effort_km: float
    total_moving_min: float
    total_rest_min: float
    total_elapsed_min: float
    finish_eta_iso: str | None = None
    legs: list[LegPacingEstimate]
    warnings: list[str] = Field(default_factory=list)


def compute_effort_km(distance_km: float, elevation_gain_m: float = 0.0) -> float:
    """Compute effort-km as ``distance_km + elevation_gain_m / 100``."""
    return max(0.0, distance_km) + max(0.0, elevation_gain_m) / 100.0


def predict_pace_min_per_kmeff(
    done_kmeff: float,
    rem_kmeff: float,
    peak_km_90d: float | None = None,
) -> tuple[float, str, float]:
    """Predict segment pace (min / effort-km) using calibrated multiplicative model."""
    if peak_km_90d is not None and peak_km_90d > 0:
        c = PEAK_KM_RIDGE_COEFFS
        raw_pace = (
            c["intercept"]
            + c["done_kmeff"] * done_kmeff
            + c["rem_kmeff"] * rem_kmeff
            + c["peak_km_90d"] * peak_km_90d
        )
        return (
            max(DEFAULT_MIN_PACE_MIN_PER_KMEFF, raw_pace),
            "multiplicative_ridge_peak_km_90d",
            DEFAULT_RMSE_MIN_PEAK,
        )

    c = BASE_OLS_COEFFS
    raw_pace = (
        c["intercept"] + c["done_kmeff"] * done_kmeff + c["rem_kmeff"] * rem_kmeff
    )
    return (
        max(DEFAULT_MIN_PACE_MIN_PER_KMEFF, raw_pace),
        "multiplicative_ols_base",
        DEFAULT_RMSE_MIN_BASE,
    )


def adjust_next_leg_ar1(
    base_pace_min_per_kmeff: float,
    prev_actual_pace_min_per_kmeff: float,
    prev_base_pace_min_per_kmeff: float,
    alpha: float = DEFAULT_AR1_ALPHA,
) -> float:
    """Adjust the next leg's predicted pace using the previous leg's residual (AR1)."""
    clamped_alpha = max(0.0, min(1.0, alpha))
    residual = prev_actual_pace_min_per_kmeff - prev_base_pace_min_per_kmeff
    return max(
        DEFAULT_MIN_PACE_MIN_PER_KMEFF,
        base_pace_min_per_kmeff + clamped_alpha * residual,
    )


def _parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def estimate_race_pacing(
    legs: list[dict[str, Any] | LegInput],
    peak_km_90d: float | None = None,
    start_time_iso: str | None = None,
    safety_margin_pct: float = 15.0,
    cutoff_warning_min: float = 60.0,
) -> RacePacingResult:
    """Estimate moving time, uncertainty bounds, ETAs, and cutoff margins per leg.

    Args:
        legs: Ordered list of race legs (``LegInput`` or matching dicts).
        peak_km_90d: Optional best weekly running distance (km) in the 90 days prior
            to race day. When provided and > 0, activates the 3-feature Ridge model.
        start_time_iso: Optional race start ISO datetime used to compute ETAs.
        safety_margin_pct: Minimum upper-bound margin percentage for fueling planning.
        cutoff_warning_min: Flag legs whose cutoff margin is below this threshold.
    """
    parsed_legs = [
        leg if isinstance(leg, LegInput) else LegInput.model_validate(leg)
        for leg in legs
    ]
    if not parsed_legs:
        raise ValueError("At least one race leg is required.")

    start_dt = _parse_iso(start_time_iso) if start_time_iso else None
    leg_kmeffs = [
        compute_effort_km(leg.distance_km, leg.elevation_gain_m) for leg in parsed_legs
    ]
    total_kmeff = sum(leg_kmeffs)
    total_dist_km = sum(leg.distance_km for leg in parsed_legs)
    total_dp = sum(leg.elevation_gain_m for leg in parsed_legs)

    _, model_used, rmse_min = predict_pace_min_per_kmeff(0.0, total_kmeff, peak_km_90d)

    done_kmeff = 0.0
    cum_moving_min = 0.0
    cum_total_min = 0.0
    total_rest_min = 0.0
    warnings: list[str] = []
    estimates: list[LegPacingEstimate] = []

    for leg, seg_kmeff in zip(parsed_legs, leg_kmeffs):
        rem_kmeff = max(0.0, total_kmeff - done_kmeff)
        pace, _, _ = predict_pace_min_per_kmeff(done_kmeff, rem_kmeff, peak_km_90d)
        est_min = seg_kmeff * pace
        eff_kmh = (60.0 / pace) if pace > 0 else 0.0

        margin_pct_min = est_min * (max(0.0, safety_margin_pct) / 100.0)
        high_delta = max(rmse_min, margin_pct_min) if seg_kmeff > 0 else 0.0
        low_min = max(0.0, est_min - rmse_min) if seg_kmeff > 0 else 0.0
        high_min = est_min + high_delta

        cum_moving_min += est_min
        eta_dt = (
            start_dt + timedelta(minutes=cum_total_min + est_min) if start_dt else None
        )
        eta_iso = eta_dt.isoformat() if eta_dt else None

        cutoff_margin_min: float | None = None
        cutoff_warning = False
        if leg.cutoff_iso and eta_dt:
            cutoff_dt = _parse_iso(leg.cutoff_iso)
            cutoff_margin_min = round((cutoff_dt - eta_dt).total_seconds() / 60.0, 1)
            if cutoff_margin_min < cutoff_warning_min:
                cutoff_warning = True
                warnings.append(
                    f"Tight cutoff at {leg.to_cp}: {cutoff_margin_min:+.0f} min margin."
                )

        cum_total_min += est_min + leg.rest_min_after
        total_rest_min += leg.rest_min_after

        estimates.append(
            LegPacingEstimate(
                from_cp=leg.from_cp,
                to_cp=leg.to_cp,
                distance_km=round(leg.distance_km, 2),
                elevation_gain_m=round(leg.elevation_gain_m, 1),
                elevation_loss_m=round(leg.elevation_loss_m, 1),
                effort_km=round(seg_kmeff, 2),
                done_effort_km=round(done_kmeff, 2),
                rem_effort_km=round(rem_kmeff, 2),
                estimated_pace_min_per_kmeff=round(pace, 3),
                estimated_kmeff_per_h=round(eff_kmh, 2),
                estimated_min=round(est_min, 1),
                low_min=round(low_min, 1),
                high_min=round(high_min, 1),
                rest_min_after=round(leg.rest_min_after, 1),
                cum_moving_min=round(cum_moving_min, 1),
                cum_total_min=round(cum_total_min, 1),
                eta_iso=eta_iso,
                cutoff_iso=leg.cutoff_iso,
                cutoff_margin_min=cutoff_margin_min,
                cutoff_warning=cutoff_warning,
            )
        )
        done_kmeff += seg_kmeff

    finish_eta_iso = (
        (start_dt + timedelta(minutes=cum_total_min)).isoformat() if start_dt else None
    )

    return RacePacingResult(
        model_used=model_used,
        rmse_min=rmse_min,
        peak_km_90d=round(peak_km_90d, 1) if peak_km_90d is not None else None,
        total_distance_km=round(total_dist_km, 2),
        total_elevation_gain_m=round(total_dp, 1),
        total_effort_km=round(total_kmeff, 2),
        total_moving_min=round(cum_moving_min, 1),
        total_rest_min=round(total_rest_min, 1),
        total_elapsed_min=round(cum_total_min, 1),
        finish_eta_iso=finish_eta_iso,
        legs=estimates,
        warnings=warnings,
    )
