---
name: block-planner
description: Generates and safely uploads the next 3–4 week training block from data/season_plan.json into TrainingPeaks via bulk_upsert_workouts_from_file(dry_run=True/False). Use at the start of each new training block.
---

# Block Planner

Translate the active phase of `data/season_plan.json` into concrete, executable TrainingPeaks workouts for the upcoming block (typically 4 weeks `3:1`). Follow all rules in `rules/AGENTS.md` and `data/athlete_profile.md`.

## Hard Guardrails

- Follow `rules/AGENTS.md` (Decision Hierarchy, Data Quality Gate, Trail TSS Underestimation Guardrail, immutable `totalTime > 0` history, `dry_run=True` preview, `auth_expired` stop).
- Never generate workouts for past dates.
- Never place heavy lower-body strength within 48 h before a key long trail run or high-`D+` session.

---

## Step 1: Load Macro Plan & Recent Reality

1. Read `data/season_plan.json` and `data/athlete_profile.md`.
2. Call `sync_data(today - 35d, today + 28d)`.
3. Call `get_season_summary(today - 28d, today, group_by="week")` and `get_readiness_report(days=14)` to verify whether actual recent volume, `D+`, and fatigue match the phase's `start_hours` / `start_dplus_m`.
   - If the athlete is carrying high fatigue, recovering from an injury/100K, or missed volume in the prior block, adjust Week 1 entry load downward rather than forcing a dangerous jump.

## Step 2: Build the Block Schedule (`3:1` Progression)

1. Map each week of the upcoming block (W1 -> W2 -> W3 progressive build respecting `progression_rules`, W4 assimilation drop; or taper/recovery curve if in those phases).
2. Anchor workouts to the 5-session/week skeleton (`data/athlete_profile.md`):
   - **Monday**: Basic Fit strength (uphill strength, eccentric `D-`, back/lats for poles) — Run OFF. Build structured strength sessions using `search_exercises` + `upsert_strength_workout(..., dry_run=True)` (Peaksware Strength v2).
   - **Tuesday / Wednesday / Friday**: 1–2 targeted quality sessions (threshold `%LTHR` on runnable terrain, short climbs/VO2max, low-cadence/high-torque HT `%FTP`, or stepper) plus easy husky Z2 trail runs (keep husky runs unpressured).
   - **Thursday**: Stretching + proprioception — Run OFF.
   - **Saturday**: Cycling (Road or low-cadence/high-torque Home Trainer, `%FTP` by duration).
   - **Sunday**: Long trail run (capped around **30–45 km / 4–6 h max**; Sat/Sun back-to-back allowed).
3. Embed field-execution cues directly in workout descriptions:
   - **Self-Paced Start Discipline**: On key long runs and race-prep simulations, explicitly cue independent pacing (ignore external pace/group pull in the first third; strictly obey early uphill HR/RPE caps) to prevent early glycogen burn and late neuromuscular cramping.
   - **Heat Pacing & Acclimation**: If in a heat-acclimation window or warm season, include early-climb HR/RPE cap reductions (5–10 bpm / 1 RPE notch) and gut-fueling practice.
   - **Self-Supported Long Runs**: In specific build blocks, schedule self-supported long trail loops (testing hydration and >5 h low-fat/hypotonic fueling) rather than relying on frequent ultra-distance races.
4. Save the endurance block to `data/block_<phase_slug>_<start_date>.json`, preserving `workout_id` only if reconciling an existing uncompleted future workout.

## Step 3: Mandatory Dry-Run Preview & Confirmation

1. Call `bulk_upsert_workouts_from_file(file_path, dry_run=True)` for endurance sessions and `upsert_strength_workout(..., dry_run=True)` for structured Monday strength sessions.
2. Present a concise **Weekly Block Summary**:
   - File path & date range
   - Total workouts (creates vs updates)
   - Per-week table: Hours, `D+`, estimated TSS, discipline split (Trail / Bike-HT / Stepper / Strength)
   - Confirmation that **zero** past or completed (`totalTime > 0`) workouts are touched
3. Apply with `dry_run=False` (`bulk_upsert_workouts_from_file` and `upsert_strength_workout`) only after explicit user confirmation (or explicit auto mode request in this turn).
