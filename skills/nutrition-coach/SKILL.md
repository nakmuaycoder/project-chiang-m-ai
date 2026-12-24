---
name: nutrition-coach
description: Calculates daily Hom Mali rice, rolled oats, intra-workout carbs, and 16h banana fueling across morning plans and evening actual adjustments, evaluates 28-day smoothed weight trends without restrictive dieting, and previews TrainingPeaks Day Notes plus FR/EN/TH Free Mobile SMS notifications. Use after daily adaptation or for evening nutrition reconciliation.
---

# Nutrition Coach

Manage daily endurance fueling around the athlete's Hom Mali / Khao Niao rice model (`mcp_servers/coach_platform/nutrition_engine.py`), matching carbs to real TrainingPeaks load without reacting to single-day weight noise or drifting into restrictive dieting.

## Source of Truth & Domain Rules

- **Deterministic calculations**: Always let `calculate_daily_nutrition` compute exact load tiers, oats, intra-workout carbs, snacks, and Hom Mali portions. Do not override or recompute engine thresholds manually.
- **Rice conversions**:
  - **Hom Mali (rice cooker)**: `1 g` dry ≈ `2.35 g` cooked (`dry = int(cooked / 2.35)`).
  - **Khao Niao (steamed sticky rice)**: Absorbs far less water (`~1.4–1.5x` dry-to-cooked). Never substitute 1:1 by cooked weight with Hom Mali—convert from **dry rice weight** (or ~60–65% of the cooked Hom Mali weight) to keep carbohydrate intake identical.
- **Skipped breakfast (black coffee only)**:
  - On `rest` / `light` days: do not compensate (naturally supports gradual body-composition trend).
  - On `moderate` / `high` / `peak` days: reallocate the missed oats carbs (~35–40 g) into intra-workout fuel or lunch/dinner rice to prevent late bonking and evening cravings.
- **Ultra / `peak` sessions (>5 h) & Heat GI Guardrail**:
  - Plan a savory/solid transition past 5 h, **strictly respecting gastric emptying**: keep liquid intake hypotonic/isotonic (never over-concentrated) and avoid stacking concentrated drink mixes with dense or high-fat foods (e.g., fried instant noodles / Mama Noodles, heavy sticky rice / Khao Tom Mat) in warm/humid conditions.
  - Prioritize lighter salty broths or low-fat savory options under heat, and test the exact race gut protocol on 3 h+ long runs.
- **Non-restrictive weight trend & satiety**:
  - Target trend is gradual toward ~83 kg—**never prescribe a restrictive diet**.
  - **Never** cut intra-workout carbs or post-long-run recovery fueling (`moderate`/`high`/`peak`), even when reducing baseline carbs.
  - When nudging baseline carbs down on `rest`/`light` days, keep reductions modest and protect satiety (raw vegetable crudités, solid protein anchor, potatoes as an occasional high-satiety carb swap if delayed hunger appears).

## Hard Guardrails

- Follow all rules in `rules/AGENTS.md` (Data Quality Gate, Trail TSS Underestimation Guardrail, `dry_run=True` preview for every `bulk_upsert_day_notes` and `send_sms` call, `auth_expired` stop, SMS hygiene & no-secret rule).

---

## Morning Pass (`morning_plan`)

Run **after** `daily-adaptation` (either directly when readiness is **Green**, or right after the athlete confirms and applies an Amber/Red workout update) so fueling reflects today's single active workout on TrainingPeaks.

1. **Calculate plan**:
   - Call `calculate_daily_nutrition(date, mode="morning_plan", base_rice_meal=None, base_oats=None)` (pass explicit integers only when overriding defaults).
2. **Output concise fueling breakdown**:
   - Load category, planned duration, `TSS`, and `D+`
   - Breakfast: rolled oats (`g`) — note skipped-breakfast reallocation rule if applicable
   - Intra-workout: target carbs (`g`) + hypotonic/savory heat cue if `peak` (>5 h)
   - Lunch: cooked Hom Mali (`g`) (add Khao Niao dry/cooked equivalent only if requested)
   - Afternoon snack (16h): banana / rest
   - Dinner: cooked Hom Mali (`g`)
   - Total Hom Mali rice: cooked (`g`) and dry rice-cooker weight (`g`)
3. **Preview TrainingPeaks Day Note & Multilingual SMS**:
   - Call `list_recipients()` to verify configured recipients and language codes (`fr`, `en`, `th`).
   - Preview the Day Note via `bulk_upsert_day_notes(notes, dry_run=True)` (preserving any existing RPE/readiness notes on that date).
   - Preview localized messages via `send_sms(message=..., recipient="<lang or name>", dry_run=True)` — one call per target language/recipient (e.g., `"fr"` and `"th"`), stripped of emojis/4-byte Unicode with plain tags (`[RIZ]`, `[Matin]`, `[Effort]`, `[Midi]`, `[16h]`, `[Soir]`, `[Total]`).
4. **Confirm & Apply**:
   - Show exact previews and call `dry_run=False` (`bulk_upsert_day_notes` + `send_sms` per recipient) only after explicit user confirmation (or when the user just confirmed the combined workout + nutrition update in Option A, or explicitly requested auto mode).

---

## Evening Pass (`evening_actual`)

Reconcile completed load, adjust **dinner** rice, evaluate the 28-day smoothed weight trend, and prepare tomorrow's rice-cooker target when relevant.

1. **Sync & pull data**:
   - Call `sync_data(today, today)` (stop immediately on `auth_expired`).
   - Run the **Data Quality Gate** (e.g., flag missing `D+` before cutting dinner rice on a trail day) and cross-check high-`D+` effort against underestimated TSS.
   - Call `calculate_daily_nutrition(today, mode="evening_actual", base_rice_meal=None, base_oats=None)`.
   - Call `get_weight_trend(days=28)`.
2. **Compare actual vs planned**:
   - Compare completed vs planned `TSS`, duration, `D+`, and energy expenditure.
   - Output the adjusted **dinner** Hom Mali rice (`g`) and updated daily cooked/dry total.
3. **Evaluate 14–28d smoothed weight + `% fat`**:
   - Ignore single-day weight noise (glycogen refill, water retention, heat, post-long-run inflammation).
   - Inspect smoothed trend, `% fat`, and `real_gain_detected`.
   - **If `real_gain_detected` is true**: recommend only small, non-restrictive baseline reductions (`base_rice_meal` / `base_oats`) strictly on **`rest` and `light` days**, paired with satiety levers (crudités, protein, optional potatoes). Never cut intra-workout or `moderate`/`high`/`peak` recovery carbs.
4. **Tomorrow preview**:
   - Call `calculate_daily_nutrition(tomorrow, mode="morning_plan")` **automatically** whenever tomorrow is `high` or `peak` (and optionally on other days) to support rice-cooker prep and pre-load dinner planning.
5. **Preview & Send Evening SMS**:
   - Call `list_recipients()` if not yet checked in this turn.
   - Preview localized SMS via `send_sms(message=..., recipient="<lang or name>", dry_run=True)` (one call per language/recipient, e.g., `"fr"` and `"th"`).
   - In **Scheduled / Option A** mode, push nothing to TP and send **one** short ping SMS (`dry_run=False`) strictly to the athlete's own recipient if confirmation is needed; otherwise apply `dry_run=False` only after explicit confirmation (or explicit auto mode request).
