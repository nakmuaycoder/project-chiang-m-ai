---
name: weekly-review
description: Runs the end-of-week training audit and next-week micro-adjustment workflow — checks telemetry quality and trail TSS bias, compares planned vs actual volume/D+/TSS/RPE/HRV/polarization, isolates physiological vs mechanical vs mental limiters, and previews safe adjustments for the upcoming week. Use every Sunday evening or Monday morning.
---

# Weekly Review

Close the feedback loop between macro blocks (`season-planner` / `block-planner`) and daily adjustments (`daily-adaptation`). Follow all rules in `rules/AGENTS.md` and `data/athlete_profile.md`.

## Hard Guardrails

- Follow `rules/AGENTS.md` (Decision Hierarchy, Data Quality Gate, Trail TSS Underestimation Guardrail, immutable `totalTime > 0` history, `dry_run=True` preview, `auth_expired` stop).
- Never modify past weeks or completed workouts (`totalTime > 0`).

---

## Step 1: Sync & Pull Weekly Window

1. Call `sync_data(week_start, today + 7d)`.
2. Call `get_season_summary(week_start - 21d, today, group_by="week")` (4-week rolling view to verify position in the `3:1` cycle and detect volume swings).
3. Call `get_workouts(week_start, today + 7d, detail="compact", source="cache")` (and `get_strength_workouts(week_start, today + 7d)` when reviewing or adjusting Monday strength).
4. Call `get_readiness_report(days=14)` and `get_day_notes(week_start, today)` to capture HRV/RHR trends, evening RPE logs, mechanical flags, and mental notes.
5. Optionally call `get_weight_trend(days=28)` to verify energy balance across the week.

## Step 2: Data Quality Gate & TSS Cross-Check

- Verify that trail/run sessions include valid `D+`, duration, and TSS.
- Cross-check TSS against distance, duration, `D+`, and subjective RPE (flag underestimated high-`D+` mechanical load).
- Flag corrupted or missing telemetry before scoring compliance or adjusting next week.

## Step 3: Weekly Scoreboard & Root-Cause Split

Output a compact, factual scoreboard (no fluff, no compliments):

| Metric | Planned | Actual | Delta / Status |
| :--- | :--- | :--- | :--- |
| Total Hours | | | |
| Trail / Run Hours & `D+` | | | |
| Cross-Training (Bike/HT/Stepper) | | | |
| Strength / Mobility | | | |
| Total TSS & ACWR / TSB | | | |
| Avg HRV / RHR / RPE | — | | |
| Intensity Split (Z1-Z2 / Z3 / Z4-Z5) | Polarized (~80/20) | | Flag grey-zone Z3 drift |
| Consistency Check (4-week rolling) | Within `progression_rules` | | Flag >+15% jump or TSS underestimation |

If compliance dropped, fatigue spiked, or a key session failed, classify the primary driver explicitly:
- **Physiological load**: ramp rate too steep, insufficient assimilation, cumulative fatigue.
- **Mechanical impact**: `D-` soreness, foot/tendon overload -> shift next week's volume ratio toward Bike/HT/Stepper.
- **Fueling / GI**: low carb availability, heat GI stall, or poor recovery -> flag for `nutrition-coach`.
- **Mental fatigue**: staleness or monotony -> swap one structured run next week for an unpressured Z2 trail run with the husky.

## Step 4: Next-Week (`S+1`) Micro-Adjustment

1. Compare next week's planned sessions against the active phase in `data/season_plan.json` and the weekly diagnosis.
2. If everything is on track, state **"No changes to S+1"** and perform **zero TP writes**.
3. If adjustments are needed:
   - Fetch `detail="full"` only for the targeted future uncompleted workouts.
   - Preserve `workout_id`, original workout details in `description`, and concise rationale (or create `[SUGGESTION]` alternatives if preferred by the athlete). Use `upsert_strength_workout(..., dry_run=True)` when adjusting structured Monday strength sessions.
   - Preview via `bulk_upsert_workouts(workouts, dry_run=True)` with a Before / After table.
   - Apply with `dry_run=False` only after explicit confirmation (or auto mode).
   - If the mismatch is structural across multiple weeks, recommend updating `data/season_plan.json` via `season-planner`.
