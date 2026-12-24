---
name: daily-adaptation
description: Runs the morning readiness check (HRV, RHR, sleep, yesterday's RPE/feeling, load) and creates non-destructive [SUGGESTION] workout alternatives in TrainingPeaks without ever deleting or overwriting original planned sessions. Also logs evening RPE/pain to Day Notes and hands off to nutrition-coach.
---

# Daily Adaptation

Evaluate today's and near-term (`J..J+3`) readiness using objective and subjective signals, and propose **non-destructive** `[SUGGESTION]` workouts when adaptation is required. Follow all rules in `rules/AGENTS.md` and `data/athlete_profile.md`.

## Hard Guardrails

- Follow `rules/AGENTS.md` strictly (5-level Decision Hierarchy, Data Quality Gate, Trail TSS Underestimation Guardrail, `dry_run=True` preview, `auth_expired` stop, SMS hygiene).
- **Strict Non-Destructive Rule**:
  - **NEVER** call `delete_workout` or `delete_strength_workout`.
  - **NEVER** modify or overwrite an original planned workout or any completed (`totalTime > 0`) workout.
  - When recommending an adaptation, **create an additional workout** whose title starts with `[SUGGESTION] ` (e.g., `[SUGGESTION] Easy Z2 HT — 1h` or `[SUGGESTION] Full Rest / Mobility`).
  - Only update an existing workout via `workout_id` if its title **already starts with `[SUGGESTION]`** (prevents duplicate suggestions if re-run the same day).
- **Zero-Write Green Rule**: If readiness is **Green**, create **nothing** and perform **zero TrainingPeaks writes**.
- **Taper Protection (`J-14..J0` before an A-race)**: Green HRV during taper is expected—never suggest adding volume or intensity.

---

## Morning Routine (`J..J+3`)

### Step 1: Sync Recent Window
- Call `sync_data(start_date, end_date)` covering `J-42..J+3` (minimum `J-30..J+3`). Handle `auth_expired` immediately per `rules/AGENTS.md`.

### Step 2: Load Readiness, Yesterday's RPE & Upcoming Workouts
1. Call `get_readiness_report(days=30)` to inspect **HRV** (trend & z-score), **RHR** delta, **sleep** duration/quality, sickness/injury flags, **TSB**, and **ACWR**.
2. Call `get_workouts(start_date=today-2d, end_date=today+3d, detail="compact", source="cache")`:
   - Inspect **yesterday's completed workout(s)** (`today-1d`, and `today-2d` if back-to-back) for native TrainingPeaks **RPE**, **feeling**, and actual vs planned duration/TSS/`D+`.
   - Inspect upcoming planned workouts (`today..today+3d`) and check whether a `[SUGGESTION]` workout already exists.
3. Call `get_day_notes(start_date=today-7d, end_date=today+3d)` to catch evening RPE logs, soreness, foot/tendon alerts, or mental fatigue notes.
4. Combine with any metrics reported by the athlete in the current chat turn (HRV, sleep, yesterday's RPE, pain, weather/heat).
5. Run the **Data Quality Gate** and **Trail TSS Underestimation Guardrail** before making decisions.
6. Fetch `detail="full"` (`source="cache"`) only if needed to inspect an existing planned session's structure before designing the `[SUGGESTION]` alternative.

### Step 3: Silent Diagnosis & 4-State Decision Framework

Run the diagnosis silently in the exact Decision Hierarchy order from `rules/AGENTS.md` (explicitly weighing **HRV + sleep + yesterday's RPE + pain/mental flags + 42d load/D+**), then classify:

| Status | Signals | Coaching Action |
| :--- | :--- | :--- |
| **Green** | Stable/rising HRV, normal RHR, solid sleep, normal yesterday RPE, no pain/sickness, manageable load/`D+` | Keep original planned workout. **Zero TP writes.** |
| **Amber — Mechanical / Impact** | Good HRV/RHR/sleep, but high mechanical RPE yesterday or localized leg/foot/tendon soreness / heavy `D-` DOMS | Create `[SUGGESTION]` pivoting running impact to zero-impact cross-training (road bike, low-cadence HT, or stepper). On strength days, suggest upper-body / back / core. |
| **Amber — Systemic / Mental** | Moderate HRV drop, poor sleep, elevated RHR, unexpectedly high yesterday RPE, rising load/`D+`, or mental staleness | Create `[SUGGESTION]` trimming intensity/volume (cap at Z2 / controlled tempo) or swapping a rigid structured run for an unpressured Z2 trail run with the husky. |
| **Red** | Sharp HRV drop / strongly negative z-score, sickness/injury flag, notably elevated RHR, very poor sleep, or severe exhaustion | Create `[SUGGESTION]` easy Z1/Z2 recovery or full rest / mobility. On double-session days, suggest a single light recovery or full rest. |

### Intensity, Heat & Strength Interference Rules
- Cycling suggestions use Coggan `%FTP` by duration; runnable trail uses `%LTHR`; steep/technical trail uses **HR cap + RPE / vertical effort**.
- Apply the **Heat Pacing & Cardiac Drift Rule** in hot/humid conditions (lower early uphill HR/RPE cap by 5–10 bpm / 1 RPE notch).
- Never suggest moving heavy lower-body strength within 48 h before a key long trail run or high-`D+` session.

### Step 4: Build Non-Destructive `[SUGGESTION]` Workout
When status is Amber or Red:
- Leave the original planned workout untouched (do **not** reuse its `workout_id`).
- For structured strength `[SUGGESTION]` alternatives, use `search_exercises` + `upsert_strength_workout(..., dry_run=True)` instead of `bulk_upsert_workouts`.
- Create a new workout payload:
  - `name`: `[SUGGESTION] <Short Descriptive Title>`
  - `start_date_local`: target date (`today`, or `J+1..J+3` if rescheduling)
  - `description`: Start with `"Alternative to planned: <Original Title> (<Original Dur / TSS>)."` followed by the concise metric-backed rationale (HRV z-score, sleep, RHR delta, yesterday's RPE, load/`D+`, pain/mental flag) and full session structure.

### Step 5: Preview, Confirm & Optional Morning SMS
1. Preview the new `[SUGGESTION]` workout via `bulk_upsert_workouts(workouts, dry_run=True)`.
2. Output a concise **Decision Table** (no internal monologue, no filler):

   | Date | Status | Original Planned (Untouched) | `[SUGGESTION]` Workout | Rationale (HRV / Sleep / Yesterday RPE / Load) |
   | :--- | :--- | :--- | :--- | :--- |

3. Apply with `dry_run=False` only after explicit user confirmation (or explicit auto mode request).
4. If sending a morning recap SMS, follow `rules/AGENTS.md` (`list_recipients()`, `send_sms(..., recipient="<lang or name>", dry_run=True)`, plain text, no emojis).

### Step 6: Hand Off to Nutrition Coach (Double-Count Warning)
- Hand off to **`nutrition-coach` (`morning_plan`)**.
- **Double-Count Guard**: Because both the original workout and the `[SUGGESTION]` workout now exist on the same TrainingPeaks date, explicitly verify that `calculate_daily_nutrition` does **not** sum both workouts' TSS/duration/`D+`. Flag if double-counted and report the fueling tier matching the **single chosen session**.

---

## Evening Check-In (RPE & Feedback Log)

When the athlete reports evening RPE, mechanical sensations, or mental state for today's session(s):
1. Format a concise TrainingPeaks Day Note entry (e.g., `[RPE] 7/10 | Legs: heavy quads post-D- | Mental: solid | Notes: husky run, 3L pack`).
2. Preview via `bulk_upsert_day_notes(notes, dry_run=True)` (merging cleanly with any existing nutrition Day Note on that date).
3. Apply with `dry_run=False` after confirmation (or auto mode), then hand off to **`nutrition-coach` (`evening_actual`)** if requested.
