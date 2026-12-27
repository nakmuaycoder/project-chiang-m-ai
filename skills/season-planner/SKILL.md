---
name: season-planner
description: Runs the annual macro-planning workflow (once per season or on major replan) — historical audit, phase selection (Base, Build, Specific, Taper, Recovery/Rest), block volume progression & ramp guardrails, and handover to data/season_plan.json. Does NOT generate or upload individual workouts (delegated to block-planner).
---

# Season Planner

Design the athlete's annual trail, cross-training, and strength macro-cycle (`data/season_plan.json`). Run once per season (or when race priorities change significantly). Follow all rules in `rules/AGENTS.md` and `data/athlete_profile.md`.

## Hard Guardrails

- Follow `rules/AGENTS.md` (Decision Hierarchy, Data Quality Gate, Trail TSS Underestimation Guardrail, `auth_expired` immediate stop).
- **Macro-Only Scope**: Do **not** generate individual daily workouts or call `bulk_upsert_workouts` / `bulk_upsert_workouts_from_file` in this skill. Block-level workout creation belongs strictly to `block-planner`.
- Use token-efficient summaries (`get_season_summary`, `get_day_notes`, cached `get_metrics`) rather than dumping multi-year raw workout lists.

---

## Phase 1: Historical Audit

1. **Refresh recent cache**:
   - Call `sync_data(start_date, end_date)` covering the last 60–90 days through today.
2. **Pull macro aggregates**:
   - Call `get_season_summary(start_date, end_date, group_by="month")` across the past 12–24+ months for volume, TSS, discipline split, `D+`, long sessions (`>3h`), and consistency.
   - Call `get_season_summary(start_date, end_date, group_by="week")` for the last 12–16 weeks to inspect actual ramp rates, taper execution, and assimilation drops.
   - Call `get_day_notes(start_date, end_date)` and cached `get_metrics` for injury/illness flags, post-race recovery breaks, and CTL/ATL/TSB history.
3. **Run Data Quality Gate & TSS Cross-Check**:
   - Flag missing elevation (`D+ == 0` on trail/run sessions) or corrupted telemetry before interpreting baselines.
   - Never rely on TSS alone for high-`D+` trail months; cross-check against distance, duration, and `D+`.
4. **Baseline, Consistency & Limiter Diagnosis**:
   - Explicitly separate **monthly median baseline** from **outlier peak months** (never anchor Season Start volume on an isolated peak month).
   - Compute `peak_month / median_month` for distance and `D+` to flag boom-and-bust volume swings.
   - Contextualize volume dips via `get_day_notes` (e.g., injury layoff or extended post-100K recovery) before labeling consistency as poor.
   - Audit pre-race load ramps to flag past over-reaching before target races.
   - Diagnose limiters across three axes: **Physiological** (aerobic base, uphill power-hiking torque, `D+`/`>3h` durability), **Mechanical** (`D-` eccentric tolerance, impact load), and **Mental** (saturation past ~65–70 km).

---

## Phase 2: Macro-Cycle, Phase Selection & Volume Progression

1. **Lock objectives & calendar**:
   - Confirm **Priority A** races (20–50 km up to 70 km, speed + vertical focus) and **Priority B** races (e.g., short 100K for UTMB Index and long-duration stimulus), plus travel/life constraints.
2. **Select continuous season phases**:
   - Structure the full timeline with zero gaps or overlaps using explicit phase types:
     - `base` (General / Specific aerobic & mechanical foundation)
     - `build` (Progressive volume, `D+`, uphill torque, back-to-backs)
     - `peak` (Race-specific density, `D+`, long-duration & pacing specificity)
     - `taper` (Volume reduction while keeping brief intensity/tension; typically 10–14 days for A-races)
     - `recovery` (Post-race unloading, zero-impact cross-training, full reset)
3. **Define block volumes, progression & specificity guardrails**:
   - Anchor blocks on the default **`3:1` cadence** (3 progressive build weeks + 1 assimilation week; allow `2:1` if fatigue history warrants it).
   - Enforce safe progression rules explicitly:
     - **Starting volume**: Anchored to current 4–6 week rolling average / historical median, not an isolated peak.
     - **Build progression**: Cap week-over-week or block-over-block volume and `D+` growth (**+5% to +10% max** volume, **+12% max** `D+` per step; keep `peak_month / median_month <= 1.45`). Never ramp running impact, `D+`, and intensity simultaneously—absorb extra aerobic volume on Bike/HT/Stepper.
     - **Assimilation week (Week 4)**: Drop total volume/`D+` by **25–35%** while keeping light frequency and mobility.
     - **Taper curve**: Step volume down cleanly (e.g., ~70% at `J-14..J-8`, ~40–50% race week) without eliminating brief intensity touches.
     - **Post-race recovery**: Mandatory **1 week** after 50–70K A-races and **2–3 weeks** after 100K+ races before rebuilding.
     - **Return-to-training rule**: After any injury layoff (>10 days) or post-100K recovery, rebuild over 2–3 graduated weeks (starting at 50–60% of median baseline, absorbing extra aerobic volume on Bike/HT/Stepper first).
   - **Intensity Distribution (Anti-Grey-Zone)**: Anchor quality on **1–2 targeted sessions/week** depending on phase (threshold `%LTHR` on runnable terrain, VO2max/short climbs, or low-cadence/high-torque HT `%FTP`). Use Bike/HT or uphill efforts to absorb high-intensity work without excessive pounding impact; keep all remaining volume strictly easy Z1/Z2.
   - **Long-Run Cap**: Never program 60–100 km training runs to "simulate" an ultra; cap routine long trail runs around **30–45 km** (or 4–6 h max) and rely on Sat/Sun back-to-backs plus intermediate race stepping stones (50–70 km).
   - **Distance Progression & Mental Durability**: Consolidate intermediate formats (50–70 km) and self-supported long runs before scheduling 100K+ race jumps; track subjective mental fatigue in weekly reviews rather than assuming a single root cause.
   - **Heat Acclimation Block**: Whenever an A or B race takes place in warm/humid conditions (e.g., Thailand, late spring/summer southern France), schedule a dedicated **10–14 day heat acclimation block** (indoor HT without excessive cooling or warm-hour Z2 runs) finishing ~5–7 days before race day.
   - Respect the 5-session/week skeleton from `data/athlete_profile.md` (Mon Basic Fit strength, Thu stretching/proprio, Sat bike/HT, Sun long trail; husky Z2 runs kept enjoyable).
4. **Present & iterate in text first**:
   - Output a clean **Season Roadmap Table** (Phase, Dates, Weeks, Type, Start->Peak Weekly Hours & `D+`, Cross-Training/Strength Split, Focus).
   - **Do NOT write `data/season_plan.json` until the athlete explicitly validates the phases, volumes, and progression curve.**

---

## Phase 3: Handover (`data/season_plan.json`)

Once validated, write `data/season_plan.json` matching this schema:

```json
{
  "athlete_name": "String",
  "season_year": 2027,
  "default_periodization": "3:1",
  "progression_rules": {
    "max_weekly_volume_ramp_pct": 10,
    "max_weekly_dplus_ramp_pct": 12,
    "max_peak_to_median_monthly_ratio": 1.45,
    "assimilation_volume_drop_pct": 30,
    "taper_duration_days_a_race": 14,
    "post_race_recovery_weeks_50k_70k": 1,
    "post_race_recovery_weeks_100k_plus": 3,
    "return_from_injury_ramp_weeks": 3
  },
  "objectives": [
    {
      "name": "String",
      "date": "YYYY-MM-DD",
      "priority": "A | B",
      "distance_km": 0,
      "elevation_m": 0,
      "heat_acclimation_required": false,
      "pacing_profile": "String"
    }
  ],
  "phases": [
    {
      "name": "String (e.g., Build 1 — Garlaban Vertical)",
      "type": "base | build | peak | taper | recovery",
      "start_date": "YYYY-MM-DD",
      "end_date": "YYYY-MM-DD",
      "cadence": "3:1 | 2:1 | taper | recovery",
      "focus": "String (Physiological, mechanical, and mental objective)",
      "weekly_targets": {
        "start_hours": 0,
        "peak_hours": 0,
        "assimilation_hours": 0,
        "run_trail_hours_peak": 0,
        "bike_ht_hours_peak": 0,
        "stepper_hours_peak": 0,
        "strength_sessions": 0,
        "start_dplus_m": 0,
        "peak_dplus_m": 0
      },
      "intensity_guidelines": "String (1-2 quality sessions/week; Bike %FTP, runnable %LTHR, steep trail HR cap + RPE)"
    }
  ]
}
```

### Sanity Checks Before Finishing
- Phase `N+1` `start_date` is strictly the calendar day after Phase `N` `end_date` (continuous timeline).
- Every phase-to-phase jump obeys `progression_rules` (no sudden volume or `D+` cliff).
- Taper, heat acclimation (if flagged), and post-race recovery phases are explicitly present around every A-race and 100K+ B-race.
- Confirm valid JSON parsing, then inform the athlete they can run `block-planner` to generate the first 4-week block.
