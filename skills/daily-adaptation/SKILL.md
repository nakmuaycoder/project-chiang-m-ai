---
name: daily-adaptation
description: Runs the morning readiness and workout adaptation routine — syncs recent history, evaluates HRV/RHR/sleep/TSB/ACWR with a Green/Amber/Red framework, previews safe workout edits via bulk_upsert_workouts(dry_run=True), offers an SMS recap, and hands off to nutrition-coach. Use for daily check-ins and fatigue-based workout adjustments.
---

# Daily Adaptation

Adapt today's (and near-term `J..J+3`) planned training based on objective readiness signals while protecting consistency, recovery, and completed history.

## Hard Guardrails

- Follow all rules in `rules/AGENTS.md` (Bike `%FTP`, Run `%LTHR`, never modify/delete past or `totalTime > 0` workouts, `dry_run=True` preview before confirmation).
- On `auth_expired` / `PlatformAuthError`, **stop immediately** — do not invent data or fall back to another platform. Alert the user clearly and send/offer an alert via `send_sms(message, recipient=None, dry_run=...)`.

---

## Step 1: Sync Recent Window

1. Call `sync_data(start_date, end_date)` covering the last **30–42 days** up to `today + 3 days` (`J-42`..`J+3` preferred; minimum `J-30`..`J+3`).
2. Check for `auth_expired` / `PlatformAuthError`:
   - Stop immediately if authentication expired.
   - Notify the user that `TP_AUTH_COOKIE` must be refreshed.
   - Send or offer a concise, secret-free alert via `send_sms` (explicitly using `dry_run=True` if asking first, or `dry_run=False` when the user authorized auto alerts).

## Step 2: Load Readiness & Upcoming Workouts

1. Call `get_readiness_report(days=30)` to inspect HRV trend / z-score, RHR delta, sleep, sickness/injury signals, TSB, and ACWR.
2. Call `get_workouts(start_date=today, end_date=today+3d, detail="compact", source="cache")`.
3. Optionally call `get_day_notes(start_date=today-7d, end_date=today+3d)` to catch qualitative illness, soreness, travel, or logistics notes.
4. For any uncompleted workout scheduled today (or targeted for editing in `J..J+3`), fetch `detail="full"` (`source="cache"`) only for that narrow window so original steps and fields can be preserved.
5. **Skip immutable workouts**: never modify or delete past workouts or any workout with `totalTime > 0`.

## Step 3: Graduated Decision Framework

Classify readiness using the combined signal (HRV, RHR, sleep, subjective notes, sickness/injury, TSB/ACWR):

| Status | Signals | Coaching Action |
| :--- | :--- | :--- |
| **Green** | Stable or rising HRV (normal/positive z-score), normal RHR, solid sleep, no sickness/injury, manageable TSB/ACWR | Keep planned workouts intact. Optionally append a brief `"good readiness"` note to the workout `description`. |
| **Amber** | Moderate HRV drop, mildly elevated RHR, poor sleep, rising soreness/fatigue, or elevated TSB/ACWR | Reduce intensity or volume of the key session (e.g., trim interval reps, cap intensity at upper Z2 / controlled tempo) or shift hard work within `J..J+3` while preserving aerobic stimulus. |
| **Red** | Sharp HRV drop / strongly negative z-score, sickness or injury flag, notably elevated RHR, or extreme fatigue | Convert hard sessions to easy Z1/Z2 recovery or a full rest day. On double-session days, drop or consolidate secondary sessions to protect recovery. |

### Zone & Double-Session Rules
- Keep Bike targets in Coggan `%FTP` and Run targets in `%LTHR`.
- On **double-session days**, assess combined daily TSS/duration. If Amber or Red, prioritize the primary aerobic/key session or consolidate into one light recovery session.

## Step 4: Preserve Original Workout Details & Reasoning

For every adapted workout:
- Preserve `source_id`, `name`, `start_date_local`, `category`, `type`, and structured step schema so reconciliation stays clean.
- Preserve the **original workout details** (original title/duration/TSS/key steps) inside the adapted workout's `description`, followed by a concise coaching rationale citing the triggering metrics (e.g., HRV z-score, RHR delta, sleep, TSB/ACWR, note flag).
- Only use `delete_workout(workout_id, dry_run=True)` if a future uncompleted (`totalTime == 0`) session must be removed completely rather than converted to easy recovery/rest.

## Step 5: Preview, Confirm & Optional Morning Recap SMS

1. Preview writes with `bulk_upsert_workouts(workouts, dry_run=True)` (and `delete_workout(workout_id, dry_run=True)` if applicable).
2. Present a clear **Before / After Table**:

   | Date | Workout | Status | Before (Dur / TSS / Zones) | After (Dur / TSS / Zones) | Reasoning |
   | :--- | :--- | :--- | :--- | :--- | :--- |

3. Request explicit user confirmation before calling `bulk_upsert_workouts(..., dry_run=False)` (or `delete_workout(..., dry_run=False)`), unless the user explicitly requested auto mode in this turn.
4. After confirmation/application, offer (or preview via `send_sms(message, recipient=None, dry_run=True)`) a concise, plain-text, emoji-free morning recap SMS summarizing readiness status and today's adapted session.

## Step 6: Hand Off to Nutrition Coach

Once today's adapted workout plan is finalized, hand off cleanly to the **`nutrition-coach` morning pass** (`calculate_daily_nutrition(today, mode="morning_plan")`) so oats, intra-workout carbs, Hom Mali rice portions, and the 16h banana snack match the **adapted** load rather than the stale original plan.
