"""Deterministic coaching analytics: readiness, weight trend, and season summary."""

import math
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any

HRV_TYPES = {"hrv"}
RHR_TYPES = {"pulse", "resting hr", "resting heart rate", "rhr"}
SLEEP_TYPES = {"sleep hours"}
WEIGHT_TYPES = {"weight", "weight (kg)"}
FAT_TYPES = {"percent fat", "body fat", "body fat %"}
FLAG_TYPES = {"injury", "sickness", "notes"}


def _to_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        return float(val)
    text = str(val).strip()
    if not text:
        return None
    try:
        return float(text.replace(",", "."))
    except ValueError:
        return None


def _parse_date(date_str: str | None) -> date | None:
    if not date_str:
        return None
    try:
        return datetime.strptime(str(date_str)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _mean(values: list[float]) -> float | None:
    if not values:
        return None
    return sum(values) / len(values)


def _stddev(values: list[float]) -> float | None:
    if len(values) < 2:
        return None
    avg = sum(values) / len(values)
    variance = sum((v - avg) ** 2 for v in values) / (len(values) - 1)
    return math.sqrt(variance)


def _linear_slope_per_week(points: list[tuple[date, float]]) -> float | None:
    """Compute OLS linear regression slope converted to units per 7 days."""
    if len(points) < 2:
        return None
    t0 = points[0][0]
    xs = [(d - t0).days for d, _ in points]
    ys = [v for _, v in points]
    x_mean = sum(xs) / len(xs)
    y_mean = sum(ys) / len(ys)
    denom = sum((x - x_mean) ** 2 for x in xs)
    if denom == 0:
        return None
    numer = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, ys))
    return (numer / denom) * 7.0


def _is_truthy_flag(metric_type: str, value: Any) -> bool:
    if value is None:
        return False
    text = str(value).strip().lower()
    if text in ("", "0", "0.0", "false", "no", "none", "n/a"):
        return False
    return True


def _extract_daily_metrics(
    metrics: list[dict[str, Any]], type_names: set[str]
) -> dict[date, float]:
    """Return latest numeric metric per day for the given lowercase type names."""
    by_day: dict[date, float] = {}
    for m in metrics:
        m_type = str(m.get("Type") or "").strip().lower()
        if m_type not in type_names:
            continue
        d = _parse_date(m.get("Timestamp"))
        v = _to_float(m.get("Value"))
        if d is not None and v is not None:
            by_day[d] = v
    return by_day


def _compute_pmc(
    workouts: list[dict[str, Any]], as_of: date
) -> dict[str, float | None]:
    """Compute CTL (42d EMA), ATL (7d EMA), TSB, and ACWR up to as_of."""
    daily_tss: dict[date, float] = defaultdict(float)
    for w in workouts:
        d = _parse_date(w.get("WorkoutDay"))
        if d is None or d > as_of:
            continue
        tss = _to_float(w.get("TSS"))
        if tss is not None and tss >= 0:
            daily_tss[d] += tss

    if not daily_tss:
        return {"ctl": None, "atl": None, "tsb": None, "acwr": None, "tss_7d": 0.0}

    start_d = min(daily_tss.keys())
    ctl = 0.0
    atl = 0.0
    tss_7d = 0.0
    seven_days_ago = as_of - timedelta(days=6)

    cur = start_d
    while cur <= as_of:
        load = daily_tss.get(cur, 0.0)
        if cur >= seven_days_ago:
            tss_7d += load
        # Standard TrainingPeaks Performance Management Chart EMA constants
        ctl = ctl + (load - ctl) / 42.0
        atl = atl + (load - atl) / 7.0
        cur += timedelta(days=1)

    tsb = ctl - atl
    acwr = (atl / ctl) if ctl > 0 else None
    return {
        "ctl": round(ctl, 1),
        "atl": round(atl, 1),
        "tsb": round(tsb, 1),
        "acwr": round(acwr, 2) if acwr is not None else None,
        "tss_7d": round(tss_7d, 1),
    }


def compute_readiness_report(
    workouts: list[dict[str, Any]],
    metrics: list[dict[str, Any]],
    days: int = 30,
    as_of: str | None = None,
) -> dict[str, Any]:
    """Compute deterministic readiness metrics, training load, and status."""
    ref_date = _parse_date(as_of) if as_of else date.today()
    if ref_date is None:
        ref_date = date.today()

    baseline_start = ref_date - timedelta(days=max(days - 1, 1))
    recent_start = ref_date - timedelta(days=6)
    flag_window_start = ref_date - timedelta(days=13)

    hrv_daily = _extract_daily_metrics(metrics, HRV_TYPES)
    rhr_daily = _extract_daily_metrics(metrics, RHR_TYPES)
    sleep_daily = _extract_daily_metrics(metrics, SLEEP_TYPES)

    hrv_base = [v for d, v in hrv_daily.items() if baseline_start <= d < recent_start]
    hrv_7d = [v for d, v in hrv_daily.items() if recent_start <= d <= ref_date]
    hrv_base_avg = _mean(hrv_base)
    hrv_base_std = _stddev(hrv_base)
    hrv_7d_avg = _mean(hrv_7d)
    hrv_z: float | None = None
    if (
        hrv_7d_avg is not None
        and hrv_base_avg is not None
        and hrv_base_std is not None
        and hrv_base_std > 0
    ):
        hrv_z = round((hrv_7d_avg - hrv_base_avg) / hrv_base_std, 2)

    rhr_base = [v for d, v in rhr_daily.items() if baseline_start <= d < recent_start]
    rhr_7d = [v for d, v in rhr_daily.items() if recent_start <= d <= ref_date]
    rhr_base_avg = _mean(rhr_base)
    rhr_7d_avg = _mean(rhr_7d)
    rhr_delta = (
        round(rhr_7d_avg - rhr_base_avg, 2)
        if rhr_7d_avg is not None and rhr_base_avg is not None
        else None
    )

    sleep_base = [
        v for d, v in sleep_daily.items() if baseline_start <= d < recent_start
    ]
    sleep_7d = [v for d, v in sleep_daily.items() if recent_start <= d <= ref_date]
    sleep_7d_avg = _mean(sleep_7d)
    sleep_base_avg = _mean(sleep_base)

    pmc = _compute_pmc(workouts, ref_date)

    # Collect recent Injury / Sickness / Notes flags
    flags: list[dict[str, str]] = []
    for m in metrics:
        m_type = str(m.get("Type") or "").strip()
        if m_type.lower() not in FLAG_TYPES:
            continue
        d = _parse_date(m.get("Timestamp"))
        if d is None or d < flag_window_start or d > ref_date:
            continue
        val = m.get("Value")
        if _is_truthy_flag(m_type, val):
            flags.append({"date": d.isoformat(), "type": m_type, "value": str(val)})
    flags.sort(key=lambda x: x["date"], reverse=True)

    recent_health_flags_7d = [
        f
        for f in flags
        if f["type"].lower() in ("injury", "sickness")
        and _parse_date(f["date"]) is not None
        and _parse_date(f["date"]) >= recent_start
    ]
    recent_health_flags_14d = [
        f for f in flags if f["type"].lower() in ("injury", "sickness")
    ]

    # Deterministic traffic-light status
    status = "green"
    reasons: list[str] = []

    if recent_health_flags_7d:
        status = "red"
        reasons.append(
            f"Active health flag in last 7d: {recent_health_flags_7d[0]['type']}"
        )
    if hrv_z is not None and hrv_z <= -1.5:
        status = "red"
        reasons.append(f"HRV sharply below baseline (z={hrv_z})")
    if rhr_delta is not None and rhr_delta >= 5.0:
        status = "red"
        reasons.append(f"RHR elevated +{rhr_delta} bpm vs baseline")
    if pmc["acwr"] is not None and pmc["acwr"] > 1.5:
        status = "red"
        reasons.append(f"High acute/chronic load ratio (ACWR={pmc['acwr']})")
    if pmc["tsb"] is not None and pmc["tsb"] < -30:
        status = "red"
        reasons.append(f"Deep fatigue (TSB={pmc['tsb']})")

    if status != "red":
        if recent_health_flags_14d:
            status = "amber"
            reasons.append(
                f"Recent health flag in last 14d: {recent_health_flags_14d[0]['type']}"
            )
        if hrv_z is not None and hrv_z <= -0.75:
            status = "amber"
            reasons.append(f"HRV moderately below baseline (z={hrv_z})")
        if rhr_delta is not None and rhr_delta >= 2.5:
            status = "amber"
            reasons.append(f"RHR mildly elevated +{rhr_delta} bpm vs baseline")
        if pmc["acwr"] is not None and pmc["acwr"] > 1.3:
            status = "amber"
            reasons.append(f"Elevated load ramp (ACWR={pmc['acwr']})")
        if pmc["tsb"] is not None and pmc["tsb"] < -20:
            status = "amber"
            reasons.append(f"Accumulated fatigue (TSB={pmc['tsb']})")
        if sleep_7d_avg is not None and sleep_7d_avg < 6.5:
            status = "amber"
            reasons.append(f"Low 7d sleep average ({sleep_7d_avg:.2f}h)")

    if not reasons:
        reasons.append("All tracked readiness markers within normal baseline range.")

    return {
        "as_of": ref_date.isoformat(),
        "window_days": days,
        "status": status,
        "reasons": reasons,
        "hrv": {
            "avg_7d": round(hrv_7d_avg, 1) if hrv_7d_avg is not None else None,
            "baseline_avg": (
                round(hrv_base_avg, 1) if hrv_base_avg is not None else None
            ),
            "baseline_std": (
                round(hrv_base_std, 2) if hrv_base_std is not None else None
            ),
            "z_score": hrv_z,
            "samples_7d": len(hrv_7d),
            "samples_baseline": len(hrv_base),
        },
        "rhr": {
            "avg_7d": round(rhr_7d_avg, 1) if rhr_7d_avg is not None else None,
            "baseline_avg": (
                round(rhr_base_avg, 1) if rhr_base_avg is not None else None
            ),
            "delta": rhr_delta,
            "samples_7d": len(rhr_7d),
            "samples_baseline": len(rhr_base),
        },
        "sleep": {
            "avg_7d_hours": (
                round(sleep_7d_avg, 2) if sleep_7d_avg is not None else None
            ),
            "baseline_avg_hours": (
                round(sleep_base_avg, 2) if sleep_base_avg is not None else None
            ),
            "samples_7d": len(sleep_7d),
        },
        "training_load": pmc,
        "recent_flags": flags,
    }


def compute_weight_trend(
    metrics: list[dict[str, Any]],
    days: int = 28,
    as_of: str | None = None,
) -> dict[str, Any]:
    """Compute smoothed 7d vs prior-7d weight and body-fat trends."""
    ref_date = _parse_date(as_of) if as_of else date.today()
    if ref_date is None:
        ref_date = date.today()

    window_start = ref_date - timedelta(days=max(days - 1, 1))
    curr_start = ref_date - timedelta(days=6)
    prior_end = ref_date - timedelta(days=7)
    prior_start = ref_date - timedelta(days=13)

    def summarize(type_names: set[str]) -> dict[str, Any]:
        daily = _extract_daily_metrics(metrics, type_names)
        window_pts = sorted(
            (d, v) for d, v in daily.items() if window_start <= d <= ref_date
        )
        curr_vals = [v for d, v in window_pts if curr_start <= d <= ref_date]
        prior_vals = [v for d, v in window_pts if prior_start <= d <= prior_end]
        curr_avg = _mean(curr_vals)
        prior_avg = _mean(prior_vals)
        delta = (
            round(curr_avg - prior_avg, 2)
            if curr_avg is not None and prior_avg is not None
            else None
        )
        slope = _linear_slope_per_week(window_pts)
        return {
            "current_7d_avg": round(curr_avg, 2) if curr_avg is not None else None,
            "prior_7d_avg": round(prior_avg, 2) if prior_avg is not None else None,
            "delta": delta,
            "slope_per_week": round(slope, 3) if slope is not None else None,
            "current_7d_samples": len(curr_vals),
            "prior_7d_samples": len(prior_vals),
            "total_samples": len(window_pts),
            "latest_value": round(window_pts[-1][1], 2) if window_pts else None,
            "latest_date": window_pts[-1][0].isoformat() if window_pts else None,
        }

    weight = summarize(WEIGHT_TYPES)
    fat = summarize(FAT_TYPES)

    # Guard against single-day spikes: require >= 3 points in each 7d rolling window
    enough_weight_samples = (
        weight["current_7d_samples"] >= 3 and weight["prior_7d_samples"] >= 3
    )
    weight_delta = weight["delta"]
    weight_slope = weight["slope_per_week"]
    fat_delta = fat["delta"]
    enough_fat_samples = fat["current_7d_samples"] >= 2 and fat["prior_7d_samples"] >= 2

    real_gain_detected = False
    interpretation = "Insufficient data to confirm a real weight trend."

    if enough_weight_samples and weight_delta is not None and weight_slope is not None:
        if weight_delta >= 0.4 and weight_slope >= 0.15:
            if enough_fat_samples and fat_delta is not None and fat_delta < -0.2:
                real_gain_detected = False
                interpretation = (
                    "Weight increased but % body fat declined — likely lean mass / "
                    "recomposition rather than fat gain."
                )
            else:
                real_gain_detected = True
                interpretation = (
                    f"Consistent upward weight trend: +{weight_delta} kg (7d vs prior "
                    f"7d, slope +{weight_slope} kg/week)."
                )
        elif weight_delta <= -0.4 and weight_slope <= -0.15:
            interpretation = (
                f"Consistent downward weight trend: {weight_delta} kg (7d vs prior 7d)."
            )
        else:
            interpretation = (
                "Weight is stable within normal day-to-day water/glycogen fluctuation."
            )

    return {
        "as_of": ref_date.isoformat(),
        "window_days": days,
        "weight": weight,
        "percent_fat": fat,
        "real_gain_detected": real_gain_detected,
        "interpretation": interpretation,
    }


def compute_season_summary(
    workouts: list[dict[str, Any]],
    metrics: list[dict[str, Any]],
    start_date: str,
    end_date: str,
    group_by: str = "month",
) -> dict[str, Any]:
    """Aggregate hours, TSS, D+, sports, long sessions (>3h), and health flags."""
    s_date = _parse_date(start_date)
    e_date = _parse_date(end_date)
    if s_date is None or e_date is None:
        raise ValueError("start_date and end_date must be in YYYY-MM-DD format.")

    totals = {
        "workouts_count": 0,
        "hours": 0.0,
        "tss": 0.0,
        "elevation_m": 0.0,
        "distance_km": 0.0,
    }
    sport_dist: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"count": 0, "hours": 0.0, "tss": 0.0, "elevation_m": 0.0}
    )
    periods: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "workouts_count": 0,
            "hours": 0.0,
            "tss": 0.0,
            "elevation_m": 0.0,
            "distance_km": 0.0,
        }
    )
    long_sessions: list[dict[str, Any]] = []

    for w in workouts:
        d = _parse_date(w.get("WorkoutDay"))
        if d is None or d < s_date or d > e_date:
            continue

        hours = _to_float(w.get("TimeTotalInHours")) or 0.0
        tss = _to_float(w.get("TSS")) or 0.0
        elev = _to_float(w.get("Elevation")) or 0.0
        dist_km = (_to_float(w.get("DistanceInMeters")) or 0.0) / 1000.0
        sport = str(w.get("WorkoutType") or "Other").strip() or "Other"

        if hours <= 0 and tss <= 0 and dist_km <= 0:
            # Skip uncompleted planned future workouts in completed season summary
            continue

        if group_by == "week":
            iso_year, iso_week, _ = d.isocalendar()
            period_key = f"{iso_year}-W{iso_week:02d}"
        else:
            period_key = d.strftime("%Y-%m")

        totals["workouts_count"] += 1
        totals["hours"] += hours
        totals["tss"] += tss
        totals["elevation_m"] += elev
        totals["distance_km"] += dist_km

        p = periods[period_key]
        p["workouts_count"] += 1
        p["hours"] += hours
        p["tss"] += tss
        p["elevation_m"] += elev
        p["distance_km"] += dist_km

        sp = sport_dist[sport]
        sp["count"] += 1
        sp["hours"] += hours
        sp["tss"] += tss
        sp["elevation_m"] += elev

        if hours > 3.0:
            long_sessions.append(
                {
                    "date": d.isoformat(),
                    "title": str(w.get("Title") or ""),
                    "type": sport,
                    "hours": round(hours, 2),
                    "tss": round(tss, 1),
                    "elevation_m": int(round(elev)),
                    "distance_km": round(dist_km, 2),
                }
            )

    long_sessions.sort(key=lambda x: x["date"])

    # Collect sickness / injury flags and group contiguous days
    raw_flags: list[dict[str, str]] = []
    for m in metrics:
        m_type = str(m.get("Type") or "").strip()
        if m_type.lower() not in ("injury", "sickness"):
            continue
        d = _parse_date(m.get("Timestamp"))
        if d is None or d < s_date or d > e_date:
            continue
        if _is_truthy_flag(m_type, m.get("Value")):
            raw_flags.append(
                {"date": d.isoformat(), "type": m_type, "value": str(m.get("Value"))}
            )
    raw_flags.sort(key=lambda x: (x["type"], x["date"]))

    health_periods: list[dict[str, Any]] = []
    for flag in raw_flags:
        f_date = _parse_date(flag["date"])
        if (
            health_periods
            and health_periods[-1]["type"].lower() == flag["type"].lower()
            and f_date is not None
            and (f_date - _parse_date(health_periods[-1]["end_date"])).days <= 2
        ):
            health_periods[-1]["end_date"] = flag["date"]
            health_periods[-1]["days"] += 1
        else:
            health_periods.append(
                {
                    "type": flag["type"],
                    "start_date": flag["date"],
                    "end_date": flag["date"],
                    "days": 1,
                    "value": flag["value"],
                }
            )

    formatted_periods = {
        k: {
            "workouts_count": v["workouts_count"],
            "hours": round(v["hours"], 2),
            "tss": round(v["tss"], 1),
            "elevation_m": int(round(v["elevation_m"])),
            "distance_km": round(v["distance_km"], 2),
        }
        for k, v in sorted(periods.items())
    }

    formatted_sports = {
        k: {
            "count": v["count"],
            "hours": round(v["hours"], 2),
            "tss": round(v["tss"], 1),
            "elevation_m": int(round(v["elevation_m"])),
        }
        for k, v in sorted(sport_dist.items())
    }

    return {
        "start_date": s_date.isoformat(),
        "end_date": e_date.isoformat(),
        "group_by": group_by,
        "totals": {
            "workouts_count": totals["workouts_count"],
            "hours": round(totals["hours"], 2),
            "tss": round(totals["tss"], 1),
            "elevation_m": int(round(totals["elevation_m"])),
            "distance_km": round(totals["distance_km"], 2),
        },
        "periods": formatted_periods,
        "sport_distribution": formatted_sports,
        "long_sessions": long_sessions,
        "sickness_injury_periods": health_periods,
    }
