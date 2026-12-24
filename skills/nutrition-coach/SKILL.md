---
name: nutrition-coach
description: Calculates daily Hom Mali rice, rolled oats, intra-workout carbs, and 16h banana fueling across morning plans and evening actual adjustments, evaluates 28-day smoothed weight trends, and previews TrainingPeaks Day Notes plus FR/EN/TH Free Mobile SMS notifications. Use after daily adaptation or for evening nutrition reconciliation.
---

# Nutrition Coach

Manage daily endurance fueling around the athlete's Hom Mali Jasmine rice model, matching carbs to real training load without reacting to single-day weight noise.

## Domain Model (Hom Mali Rice Ratio & Defaults)

Grounded in `src/project_chiang_m_ai/nutrition.py`:
- **Rice cooker ratio**: `1g` dry Hom Mali rice ≈ `2.35g` cooked (`dry = int(cooked / 2.35)`).
- **Baseline defaults** (override via `base_rice_meal` / `base_oats` params or `BASE_RICE_MEAL` / `BASE_OATS` env vars):
  - `base_rice_meal`: `120g` cooked Hom Mali per meal (lunch & dinner)
  - `base_oats`: `60g` rolled oats at breakfast
- **Load tiers**:
  - `rest` (0h or 0 TSS): `0g` intra, no snack, base rice lunch & dinner
  - `light` (≤1.25h and TSS <75): `30g` intra, 1 banana (~25g carbs at 16h)
  - `moderate` (≤2.6h or TSS <160 & D+ <1000m, e.g., 2h30 Figuerolles): `120g` intra, banana snack
  - `high` (≤4.0h or TSS <260 & D+ <1800m): `200g` intra, banana snack
  - `peak` (5h+ / Ultra): `300g` intra, banana snack
- **Supported languages**: `fr`, `en`, `th`.

## Hard Guardrails

- Follow all rules in `rules/AGENTS.md`: explicit `dry_run=True` preview for **every** write (`bulk_upsert_day_notes`) and **every** SMS send (`send_sms` — note server default is `dry_run=False`). Apply with `dry_run=False` only after explicit user confirmation, unless the user explicitly requested auto mode in this turn.
- On `auth_expired` / `PlatformAuthError`, **stop immediately**, do not invent data or fall back to another platform, notify the user clearly, and trigger/offer an alert via `send_sms`.
- **Never** cut intra-workout carbs or post-long-run recovery fueling, even when reducing baseline carbs.

---

## Morning Pass (`morning_plan`)

Run **after** `daily-adaptation` so fueling reflects today's adapted workout(s).

1. **Calculate plan**:
   - Call `calculate_daily_nutrition(date, mode="morning_plan", base_rice_meal=None, base_oats=None)` (pass explicit integers only when overriding defaults).
2. **Present fueling breakdown**:
   - Category, planned duration, `TSS`, and `D+`
   - Breakfast: rolled oats (`g`)
   - Intra-workout: sports drink & gels carbs (`g`, or `0g` on rest)
   - Lunch: cooked Hom Mali rice (`g`)
   - Afternoon snack (16h): 1 banana (~25g carbs) on active days, rest (`0g`) on rest days
   - Dinner: cooked Hom Mali rice (`g`)
   - Total Hom Mali rice: cooked (`g`) and dry rice-cooker weight (`g`, `÷ 2.35`)
3. **Preview TrainingPeaks Day Note & Multilingual SMS**:
   - Call `list_recipients()` to inspect configured Free Mobile recipients and language mappings (`fr`, `en`, `th`).
   - Preview the TP Day Note via `bulk_upsert_day_notes(notes, dry_run=True)`.
   - Preview localized messages by calling `send_sms(message=..., recipient="<lang or name>", dry_run=True)` once per language/recipient (e.g., one call with `recipient="fr"` and one call with `recipient="th"` for bilingual nutrition SMS).
4. **Confirm & Send**:
   - Show the exact note and SMS previews to the user.
   - Only call `bulk_upsert_day_notes(..., dry_run=False)` and `send_sms(message=..., recipient="<lang or name>", dry_run=False)` after explicit user confirmation (or explicit auto mode request).

---

## Evening Pass (`evening_actual`)

Reconcile today's actual effort, adjust **dinner** rice, and check the long-term weight trend.

1. **Sync today & pull data**:
   - Call `sync_data(today, today)` (handle `auth_expired` immediately per guardrails).
   - Call `calculate_daily_nutrition(today, mode="evening_actual", base_rice_meal=None, base_oats=None)`.
   - Call `get_weight_trend(days=28)`.
2. **Compare actual vs planned effort**:
   - Compare completed vs planned `TSS`, duration, `D+`, and energy expenditure.
   - Adjust **dinner** cooked Hom Mali rice accordingly (and recalculate total cooked/dry rice).
3. **Evaluate smoothed 14–28d weight + `% fat` trend**:
   - Never react to a single-day weight spike.
   - Use the smoothed trend, `% fat`, and `real_gain_detected` flag to separate transient noise (glycogen refill, water retention, heat, post-long-run inflammation) from real mass gain.
   - **If `real_gain_detected` is true**: ONLY recommend small baseline reductions (e.g., `base_rice_meal` / `base_oats`) on **rest and light days**. NEVER reduce intra-workout carbs or post-long-run recovery fueling (moderate/high/peak sessions).
4. **Optional tomorrow preview**:
   - If helpful for rice-cooker prep, call `calculate_daily_nutrition(tomorrow, mode="morning_plan")` and include tomorrow's estimated total dry/cooked Hom Mali rice.
5. **Preview & send evening SMS**:
   - Call `list_recipients()` if recipients/languages are not yet verified in this turn.
   - Preview localized SMS via `send_sms(message=..., recipient="<lang or name>", dry_run=True)` (e.g., one call for `"fr"`, one call for `"th"`).
   - Apply with `dry_run=False` only after explicit user confirmation (or explicit auto mode request).

---

## Recipients & Free Mobile SMS Hygiene

- Always check `list_recipients()` before dispatching SMS notifications via `send_sms(message=..., recipient="<lang or name>", dry_run=True)`.
- The `recipient` parameter accepts `"all"`, an optional recipient `name`/alias, a language code (`"fr"`, `"th"`, `"en"`), or an index — it does **not** accept a raw `user_id`. For multilingual alerts (e.g., FR + TH), make one `send_sms` call per target language/recipient.
- **Sanitization (Free Mobile API stability)**: strip emojis and 4-byte Unicode characters (use plain bracketed tags like `[RIZ]`, `[PLAN]`, `[Matin]`, `[Effort]`, `[Midi]`, `[16h]`, `[Soir]`, `[Total]`), and collapse blank lines (`\n\n` → `\n`).
- **No-secret rule**: never include API keys, `TP_AUTH_COOKIE`, Free Mobile pass/credentials, or tokens in SMS texts, Day Notes, or chat outputs.
