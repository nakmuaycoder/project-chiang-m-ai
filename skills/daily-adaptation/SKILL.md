---
name: daily-adaptation
description: Runs the morning readiness check (HRV, RHR, sleep, yesterday's RPE/feeling, load), proposes workout adaptations in chat with dry_run=True without pushing anything, optionally pings the athlete by SMS in scheduled mode, and updates both the TrainingPeaks workout and daily nutrition only after explicit confirmation. Also logs evening RPE/pain to Day Notes.
---

# Daily Adaptation

Evaluate today's and near-term (`J..J+3`) readiness using objective and subjective signals, **propose** targeted adaptations without pushing anything to TrainingPeaks, and update the planned workout + daily nutrition only once the athlete confirms. Follow all rules in `rules/AGENTS.md` and `data/athlete_profile.md`.

## Hard Guardrails

- Follow `rules/AGENTS.md` strictly (5-level Decision Hierarchy, Data Quality Gate, Trail TSS Underestimation Guardrail, immutable `totalTime > 0` / past workouts, `dry_run=True` preview, `auth_expired` stop, SMS hygiene).
- **Propose-First Rule**:
  - **NEVER** call `delete_workout` or `delete_strength_workout`.
  - **NEVER** modify past workouts or any completed (`totalTime > 0`) workout.
  - **NEVER** push a workout update (`dry_run=False`) before explicit user confirmation.
  - When updating a future uncompleted workout after confirmation, update it **in place via its `workout_id`** and preserve the original planned workout title, duration, and TSS inside `description` so nothing is lost.
- **Zero-Write Green Rule**: If readiness is **Green**, perform **zero TrainingPeaks workout writes** and proceed directly to `nutrition-coach` (`morning_plan`).
- **Taper Protection (`J-14..J0` before an A-race)**: Green HRV during taper is expected—never propose adding volume or intensity.

---

## Morning Routine (`J..J+3`)

### Step 1: Sync Recent Window
- Call `sync_data(start_date, end_date)` covering `J-42..J+3` (minimum `J-30..J+3`). Handle `auth_expired` immediately per `rules/AGENTS.md`.

### Step 2: Load Readiness, Yesterday's RPE & Upcoming Workouts
1. Call `get_readiness_report(days=30)` to inspect **HRV** (trend & z-score), **RHR** delta, **sleep** duration/quality, sickness/injury flags, **TSB**, and **ACWR**.
2. Call `get_workouts(start_date=today-2d, end_date=today+3d, detail="compact", source="cache")` (and `get_strength_workouts(today, today+3d)` if a Monday strength session falls in the window):
   - Inspect **yesterday's completed workout(s)** (`today-1d`, and `today-2d` if back-to-back) for native TrainingPeaks **RPE**, **feeling**, and actual vs planned duration/TSS/`D+`.
   - Inspect upcoming planned workouts (`today..today+3d`).
3. Call `get_day_notes(start_date=today-7d, end_date=today+3d)` to catch evening RPE logs, soreness, foot/tendon alerts, or mental fatigue notes.
4. Combine with any metrics reported by the athlete in the current chat turn (HRV, sleep, yesterday's RPE, pain, weather/heat).
5. Run the **Data Quality Gate** and **Trail TSS Underestimation Guardrail** before making decisions.
6. Fetch `detail="full"` (`source="cache"`) only for the specific future uncompleted workout(s) that may need adjustment.

### Step 3: Silent Diagnosis & 4-State Decision Framework

Run the diagnosis silently in the exact Decision Hierarchy order from `rules/AGENTS.md` (explicitly weighing **HRV + sleep + yesterday's RPE + pain/mental flags + 42d load/D+**), then classify:

| Status | Signals | Coaching Action |
| :--- | :--- | :--- |
| **Green** | Stable/rising HRV, normal RHR, solid sleep, normal yesterday RPE, no pain/sickness, manageable load/`D+` | Keep original planned workout. **Zero TP workout writes.** |
| **Amber — Mechanical / Impact** | Good HRV/RHR/sleep, but high mechanical RPE yesterday or localized leg/foot/tendon soreness / heavy `D-` DOMS | Propose pivoting running impact to zero-impact cross-training (road bike, low-cadence HT, or stepper). On strength days, propose upper-body / back / core. |
| **Amber — Systemic / Mental** | Moderate HRV drop, poor sleep, elevated RHR, unexpectedly high yesterday RPE, rising load/`D+`, or mental staleness | Propose trimming intensity/volume (cap at Z2 / controlled tempo) or swapping a rigid structured run for an unpressured Z2 trail run with the husky. |
| **Red** | Sharp HRV drop / strongly negative z-score, sickness/injury flag, notably elevated RHR, very poor sleep, or severe exhaustion | Propose easy Z1/Z2 recovery or full rest / mobility. On double-session days, propose a single light recovery or full rest. |

### Intensity, Heat & Strength Interference Rules
- Cycling proposals use Coggan `%FTP` by duration; runnable trail uses `%LTHR`; steep/technical trail uses **HR cap + RPE / vertical effort**.
- Apply the **Heat Pacing & Cardiac Drift Rule** in hot/humid conditions (lower early uphill HR/RPE cap by 5–10 bpm / 1 RPE notch).
- Never propose moving heavy lower-body strength within 48 h before a key long trail run or high-`D+` session.

### Step 4: Prepare Dry-Run Proposal (Push Nothing Yet)
When status is Amber or Red:
- Build the updated workout payload reusing the existing **`workout_id`** (never touching past or completed workouts):
  - `description`: Start with `"Original planned: <Original Title> (<Original Dur / TSS>)."` followed by the concise metric-backed rationale (HRV z-score, sleep, RHR delta, yesterday's RPE, load/`D+`, pain/mental flag) and full adapted session structure.
- Preview via `bulk_upsert_workouts(workouts, dry_run=True)` (or `search_exercises` + `upsert_strength_workout(..., dry_run=True)` for structured strength sessions).
- Also preview today's updated nutrition impact (noting the expected fueling tier for the proposed session) without writing Day Notes yet.

### Step 5: Present Decision Table & Handle Confirmation (Interactive vs Scheduled Option A)
1. Output a concise **Decision Table** (no internal monologue, no filler):

   | Date | Status | Planned (Current) | Proposed Update | Rationale (HRV / Sleep / Yesterday RPE / Load) |
   | :--- | :--- | :--- | :--- | :--- |

2. **Scheduled / Unattended Run (Option A)**:
   - Do **NOT** push anything to TrainingPeaks.
   - Call `list_recipients()` and send **one** short ping SMS (`dry_run=False`) **strictly to the athlete's own recipient** (never to secondary/household recipients), e.g.:
     `[COACH] Amber (HRV -1.4z). Proposition: 1h HT Z2 au lieu du seuil. Ouvre Antigravity pour valider.`
   - Stop and wait for the athlete's reply in this conversation.
3. **Interactive Run**:
   - Ask the athlete to confirm (or tweak) the proposal before applying.

### Step 6: Apply on Confirmation & Update Nutrition
Once the athlete explicitly confirms (e.g., "OK", "valide", or adjusted instructions):
1. Apply the confirmed workout update with `dry_run=False` (`bulk_upsert_workouts` or `upsert_strength_workout`).
2. Immediately run **`nutrition-coach` (`morning_plan`)** so TrainingPeaks Day Notes and FR/TH nutrition SMS are updated from the newly saved workout (single source of truth, zero duplicate workouts).

---

## Evening Check-In (RPE & Feedback Log)

When the athlete reports evening RPE, mechanical sensations, or mental state for today's session(s):
1. Format a concise TrainingPeaks Day Note entry (e.g., `[RPE] 7/10 | Legs: heavy quads post-D- | Mental: solid | Notes: husky run, 3L pack`).
2. Preview via `bulk_upsert_day_notes(notes, dry_run=True)` (merging cleanly with any existing nutrition Day Note on that date).
3. Apply with `dry_run=False` after confirmation (or auto mode), then hand off to **`nutrition-coach` (`evening_actual`)** if requested.
