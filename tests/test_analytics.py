"""Unit tests for coach_platform.analytics."""

from datetime import date, timedelta

from coach_platform.analytics import (
    compute_readiness_report,
    compute_season_summary,
    compute_weight_trend,
)


def _date_str(base: date, offset_days: int) -> str:
    return (base + timedelta(days=offset_days)).isoformat()


def test_readiness_report_green_and_red_statuses():
    ref = date(2026, 5, 1)
    workouts = [{"WorkoutDay": _date_str(ref, -i), "TSS": 60} for i in range(150)]
    # Stable baseline metrics -> green
    metrics_green = []
    for i in range(30):
        d = _date_str(ref, -i)
        metrics_green.extend(
            [
                {
                    "Timestamp": f"{d} 00:00:00",
                    "Type": "HRV",
                    "Value": str(60 + (i % 3)),
                },
                {"Timestamp": f"{d} 00:00:00", "Type": "Pulse", "Value": "48"},
                {"Timestamp": f"{d} 00:00:00", "Type": "Sleep Hours", "Value": "7.5"},
            ]
        )
    report_green = compute_readiness_report(
        workouts, metrics_green, days=30, as_of=ref.isoformat()
    )
    assert report_green["status"] == "green"
    assert report_green["hrv"]["z_score"] is not None
    assert report_green["training_load"]["ctl"] is not None

    # Sharp HRV drop + elevated RHR + sickness flag -> red
    metrics_red = []
    for i in range(30):
        d = _date_str(ref, -i)
        hrv_val = 40 if i < 7 else 65 + (i % 2)
        rhr_val = 56 if i < 7 else 48
        metrics_red.extend(
            [
                {"Timestamp": f"{d} 00:00:00", "Type": "HRV", "Value": str(hrv_val)},
                {"Timestamp": f"{d} 00:00:00", "Type": "Pulse", "Value": str(rhr_val)},
            ]
        )
    metrics_red.append(
        {
            "Timestamp": f"{_date_str(ref, -2)} 00:00:00",
            "Type": "Sickness",
            "Value": "1",
        }
    )
    report_red = compute_readiness_report(
        workouts, metrics_red, days=30, as_of=ref.isoformat()
    )
    assert report_red["status"] == "red"
    assert report_red["hrv"]["z_score"] <= -1.5
    assert report_red["rhr"]["delta"] >= 5.0
    assert len(report_red["recent_flags"]) == 1


def test_readiness_report_handles_zero_stddev():
    ref = date(2026, 5, 1)
    metrics = [
        {"Timestamp": f"{_date_str(ref, -i)} 00:00:00", "Type": "HRV", "Value": "60"}
        for i in range(10)
    ]
    report = compute_readiness_report([], metrics, days=30, as_of=ref.isoformat())
    assert report["hrv"]["z_score"] is None
    assert report["status"] == "green"


def test_weight_trend_ignores_single_day_spike_and_detects_real_gain():
    ref = date(2026, 5, 1)
    # Single-day spike of +1.5kg should NOT trigger real_gain_detected
    metrics_spike = []
    for i in range(20):
        d = _date_str(ref, -i)
        w = 72.0 if i == 0 else 70.5
        metrics_spike.append(
            {"Timestamp": f"{d} 00:00:00", "Type": "Weight", "Value": str(w)}
        )
    spike_res = compute_weight_trend(metrics_spike, days=28, as_of=ref.isoformat())
    assert spike_res["real_gain_detected"] is False

    # Sustained upward gain in both weight and % fat triggers real_gain_detected
    metrics_gain = []
    for i in range(21):
        d = _date_str(ref, -i)
        w = 71.8 if i < 7 else 70.5
        fat = 14.2 if i < 7 else 13.5
        metrics_gain.extend(
            [
                {"Timestamp": f"{d} 00:00:00", "Type": "Weight", "Value": str(w)},
                {
                    "Timestamp": f"{d} 00:00:00",
                    "Type": "Percent Fat",
                    "Value": str(fat),
                },
            ]
        )
    gain_res = compute_weight_trend(metrics_gain, days=28, as_of=ref.isoformat())
    assert gain_res["real_gain_detected"] is True
    assert gain_res["weight"]["delta"] == 1.3


def test_season_summary_aggregates_months_long_sessions_and_flags():
    workouts = [
        {
            "WorkoutDay": "2026-01-10",
            "Title": "Long Trail",
            "WorkoutType": "Run",
            "TimeTotalInHours": 3.5,
            "TSS": 190,
            "Elevation": 1400,
            "DistanceInMeters": 24000,
        },
        {
            "WorkoutDay": "2026-01-15",
            "Title": "Tempo Ride",
            "WorkoutType": "Bike",
            "TimeTotalInHours": 1.5,
            "TSS": 95,
            "Elevation": 400,
            "DistanceInMeters": 45000,
        },
        {
            "WorkoutDay": "2026-02-02",
            "Title": "Future Uncompleted",
            "WorkoutType": "Run",
            "TimeTotalInHours": 0,
            "TSS": 0,
        },
    ]
    metrics = [
        {"Timestamp": "2026-01-20 00:00:00", "Type": "Injury", "Value": "Knee"},
        {"Timestamp": "2026-01-21 00:00:00", "Type": "Injury", "Value": "Knee"},
    ]
    summary = compute_season_summary(
        workouts, metrics, "2026-01-01", "2026-02-28", group_by="month"
    )
    assert summary["totals"]["workouts_count"] == 2
    assert summary["totals"]["hours"] == 5.0
    assert summary["totals"]["tss"] == 285.0
    assert summary["totals"]["elevation_m"] == 1800
    assert len(summary["long_sessions"]) == 1
    assert summary["long_sessions"][0]["title"] == "Long Trail"
    assert len(summary["sickness_injury_periods"]) == 1
    assert summary["sickness_injury_periods"][0]["days"] == 2
