---
name: race-prep
description: Orchestrates full ultra-trail race preparation by combining race-gpx checkpoint extraction, leg-by-leg pacing and cut-off margins, intra-race nutrition (iso/water/gels, drop bags, crew sheets), and final Garmin GPX generation with compact nutrition waypoints.
---

# Race Preparation Orchestrator

Prepare a complete, actionable race dossier and Garmin-ready GPX for any target race (e.g. Arc 100M, Chiang Mai 160k) by composing `race-gpx` with pacing, cut-off analysis, and intra-race nutrition planning.

> **Role split**:
> - `race-gpx` stays a pure, reusable GPX utility (no nutrition math).
> - `nutrition-coach` stays focused on daily fueling & 28-day weight trend.
> - `race-prep` coordinates the race-day plan across both and writes the final dossier.

## Hard Guardrails

- Follow all rules in `rules/AGENTS.md` (direct factual coaching style, heat/GI guardrails, no fabricated data, confirm missing constraints rather than guessing).
- Never claim official `D+` matches a smoothed GPX export (e.g. Komoot)—always surface discrepancies against the official course stats.

---

## 4-Step Workflow

### 1. Gather Course Structure (`race-gpx` — Pass 1)

- Use `race-gpx` to extract the official checkpoints (and `gpxUrl` if available), preferring `__NEXT_DATA__` (`props.pageProps.track.points`) on UTMB World Series pages.
- Call `enrich_gpx_checkpoints` with basic labels (`START`, `CP1 16:30`, `CP2 A 20:30`, `CP5 AB 07:00`, `FINISH HH:MM`) and `<sym>` icons to get the exact legs: `distance_km`, `elevation_gain_m`, `elevation_loss_m`, plus any `warnings`.
- If official `D+` differs meaningfully from the GPX `D+`, use official leg `D+`/`D-` for pacing and nutrition planning and note the gap clearly.

### 2. Pacing, Cut-offs & Conditions

Ask the user for (or confirm from context) any missing inputs before locking targets:
- Target finish time or effort profile (e.g. conservative finish, steady negative-fade, A-goal).
- Start date/time and expected weather/heat/night windows.
- Crew / assistance availability (which `A` checkpoints will actually have crew) and drop-bag stations (`B`).

Build a leg-by-leg pacing table:
- Call `estimate_race_pacing` with the official legs (`from_cp`, `to_cp`, `distance_km`, `elevation_gain_m`, `elevation_loss_m`, optional `rest_min_after`, optional `cutoff_iso`), `start_time_iso`, and optional `peak_km_90d` (from the athlete's 90-day pre-race training history).
- Surface the model's `estimated_min`, `high_min` upper bound (for conservative fueling), cumulative ETA vs official cut-off (`cutoff_margin_min` — flag any leg with `< 60 min` buffer via `cutoff_warning`).
- Layer qualitative adjustments explicitly if needed (terrain technicality, night slowdown, extreme heat).
- Day / Night / Heat tags for each leg.

### 3. Intra-Race Nutrition, Drop Bag & Crew Sheet

Ask for (or confirm) the athlete's race fueling setup:
- Target carbs/hour (`g/h`) — adjusted conservatively in heat/humidity.
- Exact products & carbs per unit:
  - **Iso flask (`I`)**: e.g. `500 ml`, `g carbs`, brand/flavor (flag if official aid provides it, e.g. Naak).
  - **Water flask (`W`)**: plain water (`500 ml`).
  - **Gel (`G`)**: `g carbs` per gel.
- Flask capacity carried (e.g. 2 or 3 flasks).
- Savory / solid transition plan for legs past **5 h** (hypotonic/isotonic liquids in heat; avoid stacking dense/high-fat foods with concentrated drink mixes).

For each checkpoint (covering the **next leg**):
- Compute carry quantities `xI+yW+zG` (always flagging clearly which drink is iso vs plain water).
- Specify what to **refill from aid station** vs **pull from drop bag (`B`)** vs **receive from crew (`A`)**.
- Draft a concise **Drop Bag checklist** (for each `B` checkpoint: nutrition, dry clothes/socks, headlamp batteries, anti-chafe, backup gels).
- Draft a **Crew sheet** (for each staffed `A` checkpoint: ETA window, cut-off, swap pack, food/drink prep, brief checks).

### 4. Final Garmin GPX (`race-gpx` — Pass 2) & Dossier Handover

Once the user validates the pacing and nutrition table:
1. Call `enrich_gpx_checkpoints` a second time with the finalized compact Garmin `<name>` labels (confirmed readable up to **~20 characters**):
   ```text
   START xI+yW+zG
   CP<n> [A][B] xI+yW+zG HH:MM
   FINISH HH:MM
   ```
   - Keep `<sym>` icons (`Flag, Green`, `Drinking Water`, `Food`, `Restaurant`, `First Aid`, `Flag, Checkered`).
   - Put full human-readable details (location name, supplies, Naak, medical, official cut-off, crew/drop-bag notes, next-leg nutrition summary) in `description` for Komoot.
2. Save the structured race plan to `data/races/<race-slug>.json` and a printable roadbook to `data/races/<race-slug>_roadbook.md` (with pacing table, cut-off margins, nutrition matrix, drop-bag checklist, and crew sheet).
3. Output the exact paths to the final `.gpx`, `.json`, and `_roadbook.md` files, plus a reminder to import the `.gpx` manually into Komoot or Garmin Connect.

## Out of Scope (V1)

- No automatic upload to Komoot or Garmin Connect.
- No headless browser scraping.
- No automatic modification of TrainingPeaks workouts or daily `nutrition-coach` plans.
