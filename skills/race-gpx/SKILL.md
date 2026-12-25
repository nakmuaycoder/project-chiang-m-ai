---
name: race-gpx
description: Enriches a raw race GPX trace with aid-station and checkpoint waypoints extracted from a race webpage or user-provided table, writes a Komoot-ready local GPX file, and summarizes distance, elevation gain, and elevation loss for each segment.
---

# Race GPX Checkpoint Enrichment

Turn a raw organizer GPX file (no waypoints) and a checkpoint/aid-station table into a local GPX enriched with `<wpt>` waypoints (ready for manual import into Komoot) plus a clear leg-by-leg breakdown.

## Workflow

1. **Gather inputs**:
   - Accept a race webpage URL (e.g., UTMB World Series) and/or a local GPX file path plus a checkpoint list/table.
   - When given a URL, fetch the static page content (if accessible) to extract:
     - The GPX download URL (if linked).
     - Each checkpoint's `name`, cumulative `distance_km`, useful `description` notes (crew/assistance access, cut-off time, life base, water/food), and optional GPX `<sym>` icon.
     - **UTMB World Series tip**: Next.js pages embed the full official checkpoint table in `<script id="__NEXT_DATA__" type="application/json">` under `props.pageProps.track.points` (fields: `name`, `distance` in meters, `cutoff`, `isAssistance`, `hasBag`, `supplies`, `hasMedical`, `hasNaak`, `hasRest`) and the official GPX link at `props.pageProps.gpxUrl`.
     - **Official GPX / D+ sanity check**: Re-exported GPX files (e.g. from Komoot) often smooth elevation heavily. If the race page reports a significantly higher official `D+` than the provided GPX, flag the gap and prefer the official `gpxUrl` when available.
     - **Intermediate recce points**: By default include only official checkpoints/aid stations (those with a `uid` or timing/cutoff flag). Include unassisted pass-through/spectator points only if the user asks for a recce trace.
   - **Garmin-friendly waypoint `<name>` convention**: Garmin watches display `<sym>` icons and `<name>` on navigation / *Up Ahead* screens, and ignore `<desc>`. Since `<sym>` already covers drink/food/restaurant/medical icons, do **not** repeat `D`/`F`/`HF` in `<name>`. Confirmed readable length on Garmin: **up to ~20 characters**:
     - `START` / `FINISH HH:MM`
     - `CP<n> [A][B] [xI+yW+zG] HH:MM`
       - `A` = assistance OK, `B` = drop bag
       - Optional user-provided carry targets for the **next leg** (never computed/decided inside this skill): `I` = iso flask, `W` = water flask, `G` = gel (e.g. `CP2 A 1I+1W+4G 20:30`, `CP5 AB 2I+3G 07:00`). Omit if not provided (e.g. `CP1 16:30`, `CP2 A 20:30`).
       - `HH:MM` = cut-off time (24h format) if available.
     - Put the full human-readable name and details (supplies, Naak, medical, crew, cut-off) in `description` (still displayed in Komoot).
   - **Suggested `<sym>` values** (for Garmin/Komoot icons): `Flag, Green` (start), `Flag, Checkered` (finish), `Restaurant` or `Food` (hot food / food), `Drinking Water` (drink only), `First Aid` (medical).
2. **Clear fallback (no headless scraping)**:
   - If the page is JS-rendered, blocked, or missing either the GPX file or checkpoint table, **stop and ask the user** for:
     - A local `.gpx` file path (or direct `.gpx` URL), and/or
     - A copy-pasted checkpoint table (name, cumulative km, optional details).
   - Confirm any ambiguous units (miles vs km) or missing names before enriching.
3. **Call `enrich_gpx_checkpoints`**:
   - Pass:
     - `gpx_source`: local path or direct HTTP(S) `.gpx` URL.
     - `checkpoints`: list of objects `{"name": str, "distance_km": float, "description": str | None}`.
     - `output_path`: optional explicit destination path (defaults to `<stem>_checkpoints.gpx` beside the local source file, or `data/gpx/<stem>_checkpoints.gpx` for URLs).
   - If `warnings` are returned (e.g., checkpoint distance `< 0` or `> total_distance_km`), report them explicitly so the user can double-check the organizer's official mileage.
   - If an error payload (`{"success": false, "error": ...}`) is returned, surface the exact reason and ask for corrected input.
4. **Present the summary**:
   - Display a clean Markdown table of segments:

     | Tronçon | Distance (km) | D+ (m) | D- (m) |
     | :--- | ---: | ---: | ---: |
     | Start → CP1 | ... | ... | ... |

   - Include totals (`total_distance_km`, `total_elevation_gain_m`, `waypoints_added`).
   - Provide the exact path to the generated `.gpx` file.
5. **Optional Komoot upload (`upload_gpx_to_komoot`)**:
   - If the user wants the enriched GPX pushed directly to Komoot, always preview first via `upload_gpx_to_komoot(gpx_path=..., name=..., sport="trailrunning", status="private", tour_type="tour_planned", dry_run=True)`.
   - Only call with `dry_run=False` after explicit user confirmation. On `komoot_auth_error`, ask the user to check `KOMOOT_EMAIL` / `KOMOOT_PASSWORD` (never ask for passwords in chat).

## Out of Scope (V1)

- No headless browser scraping (Playwright/Selenium).
- No coupling with `nutrition_engine.py` or TrainingPeaks APIs.
