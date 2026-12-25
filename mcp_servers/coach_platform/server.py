"""FastMCP server exposing token-efficient TrainingPeaks & coaching tools."""

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP
from pydantic import ValidationError

from coach_platform.analytics import (
    compute_readiness_report,
    compute_season_summary,
    compute_weight_trend,
)
from coach_platform.cache import (
    CoachCache,
    load_historical_metrics_csv,
    load_historical_workouts_csv,
)
from coach_platform.config import settings
from coach_platform.gpx_tools import (
    enrich_gpx_checkpoints as _enrich_gpx_checkpoints,
)
from coach_platform.komoot_upload import (
    KomootAuthError,
    TourStatus,
    TourType,
)
from coach_platform.komoot_upload import (
    upload_gpx_to_komoot as _upload_gpx_to_komoot,
)
from coach_platform.models import StrengthWorkout, Workout
from coach_platform.nutrition_engine import (
    calculate_daily_nutrition as _compute_daily_nutrition,
)
from coach_platform.providers.base import ISportPlatform, PlatformAuthError
from coach_platform.providers.trainingpeaks import TrainingPeaksClient
from coach_platform.providers.trainingpeaks_strength import (
    TrainingPeaksStrengthClient,
    build_strength_blocks,
    validate_future_or_today_date,
    validate_order_on_day,
    validate_workout_id,
)
from coach_platform.providers.trainingpeaks_strength import (
    search_exercises as _search_exercises,
)

mcp = FastMCP("coach-platform")

_COMPACT_WORKOUT_FIELDS = (
    "workoutId",
    "WorkoutDay",
    "Title",
    "WorkoutType",
    "PlannedDuration",
    "PlannedTSS",
    "PlannedElevation",
    "TimeTotalInHours",
    "TSS",
    "Elevation",
    "DistanceInMeters",
    "HeartRateAverage",
    "Rpe",
    "Feeling",
)


def _get_provider() -> ISportPlatform:
    platform = settings.COACH_PLATFORM.strip().lower()
    if platform == "trainingpeaks":
        return TrainingPeaksClient()
    raise ValueError(f"Unsupported COACH_PLATFORM: {settings.COACH_PLATFORM!r}")


def _get_strength_provider() -> TrainingPeaksStrengthClient:
    platform = settings.COACH_PLATFORM.strip().lower()
    if platform == "trainingpeaks":
        return TrainingPeaksStrengthClient()
    raise ValueError(f"Unsupported COACH_PLATFORM: {settings.COACH_PLATFORM!r}")


def _get_cache() -> CoachCache:
    return CoachCache(settings.CACHE_DB_PATH)


def _auth_error_payload(exc: PlatformAuthError) -> dict[str, str]:
    return {
        "error": "auth_expired",
        "detail": str(exc),
        "action_required": "refresh TP_AUTH_COOKIE and alert user via send_sms",
    }


def _compact_workout(w: dict[str, Any]) -> dict[str, Any]:
    return {k: w[k] for k in _COMPACT_WORKOUT_FIELDS if k in w}


def _merge_workouts(
    primary: list[dict[str, Any]], fallback: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Merge cached and historical workouts, preferring workoutId deduplication."""
    seen_ids: set[str] = set()
    seen_keys: set[tuple[str, str, str]] = set()
    merged: list[dict[str, Any]] = []
    for w in primary + fallback:
        raw_id = w.get("workoutId") or w.get("workout_id")
        if raw_id is not None and str(raw_id).strip() != "":
            w_id = str(raw_id)
            if w_id in seen_ids:
                continue
            seen_ids.add(w_id)
            seen_keys.add(
                (
                    str(w.get("WorkoutDay") or "")[:10],
                    str(w.get("WorkoutType") or "").lower(),
                    str(w.get("Title") or "").strip().lower(),
                )
            )
            merged.append(w)
            continue

        key = (
            str(w.get("WorkoutDay") or "")[:10],
            str(w.get("WorkoutType") or "").lower(),
            str(w.get("Title") or "").strip().lower(),
        )
        if key not in seen_keys:
            seen_keys.add(key)
            merged.append(w)
    return merged


def _merge_metrics(
    primary: list[dict[str, Any]], fallback: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    seen: set[tuple[str, str]] = set()
    merged: list[dict[str, Any]] = []
    for m in primary + fallback:
        key = (
            str(m.get("Timestamp") or ""),
            str(m.get("Type") or "").strip().lower(),
        )
        if key not in seen:
            seen.add(key)
            merged.append(m)
    return merged


@mcp.tool()
def sync_data(start_date: str, end_date: str) -> dict[str, Any]:
    """Fetch workouts, metrics, and day notes from live platform into SQLite cache."""
    try:
        provider = _get_provider()
        cache = _get_cache()
        errors: list[dict[str, str]] = []
        w_count = m_count = n_count = 0

        try:
            workouts = provider.get_workouts(start_date, end_date)
            w_count = cache.upsert_workouts(workouts)
        except PlatformAuthError:
            raise
        except Exception as exc:
            errors.append({"endpoint": "workouts", "error": str(exc)})

        try:
            metrics = provider.get_metrics(start_date, end_date)
            m_count = cache.upsert_metrics(metrics)
        except PlatformAuthError:
            raise
        except Exception as exc:
            errors.append({"endpoint": "metrics", "error": str(exc)})

        try:
            notes = provider.get_day_notes(start_date, end_date)
            n_count = cache.upsert_day_notes(notes)
        except PlatformAuthError:
            raise
        except Exception as exc:
            errors.append({"endpoint": "day_notes", "error": str(exc)})

        return {
            "success": len(errors) == 0,
            "start_date": start_date,
            "end_date": end_date,
            "workouts_synced": w_count,
            "metrics_synced": m_count,
            "day_notes_synced": n_count,
            "errors": errors,
            "cache_db": str(cache.db_path),
        }
    except PlatformAuthError as exc:
        return _auth_error_payload(exc)


@mcp.tool()
def get_workouts(
    start_date: str,
    end_date: str,
    detail: Literal["compact", "full"] = "compact",
    source: Literal["cache", "live"] = "live",
) -> list[dict[str, Any]]:
    """Retrieve workouts in a date range in compact or full representation."""
    try:
        if source == "cache":
            items = _get_cache().get_workouts(start_date, end_date)
        else:
            items = _get_provider().get_workouts(start_date, end_date)
            _get_cache().upsert_workouts(items)
        if detail == "compact":
            return [_compact_workout(w) for w in items]
        return items
    except PlatformAuthError as exc:
        return [_auth_error_payload(exc)]


@mcp.tool()
def get_metrics(
    start_date: str,
    end_date: str,
    metric_types: list[str] | None = None,
    source: Literal["cache", "live"] = "live",
) -> list[dict[str, Any]]:
    """Retrieve wellness metrics in a date range, optionally filtered by type."""
    try:
        if source == "cache":
            return _get_cache().get_metrics(
                start_date, end_date, metric_types=metric_types
            )
        items = _get_provider().get_metrics(start_date, end_date)
        _get_cache().upsert_metrics(items)
        if metric_types:
            allowed = {t.lower() for t in metric_types}
            items = [
                m for m in items if str(m.get("Type") or "").strip().lower() in allowed
            ]
        return items
    except PlatformAuthError as exc:
        return [_auth_error_payload(exc)]


@mcp.tool()
def get_day_notes(
    start_date: str,
    end_date: str | None = None,
) -> list[dict[str, Any]]:
    """Retrieve TrainingPeaks Day Notes for a date or date range."""
    try:
        notes = _get_provider().get_day_notes(start_date, end_date)
        _get_cache().upsert_day_notes(notes)
        return [{k: v for k, v in n.items() if k != "raw_data"} for n in notes]
    except PlatformAuthError as exc:
        return [_auth_error_payload(exc)]


@mcp.tool()
def get_readiness_report(days: int = 30) -> dict[str, Any]:
    """Compute deterministic HRV/RHR/Sleep/PMC readiness report from cached data."""
    today = date.today()
    pmc_start = (today - timedelta(days=max(days, 180))).isoformat()
    end_str = today.isoformat()
    cache = _get_cache()
    workouts = _merge_workouts(
        cache.get_workouts(pmc_start, end_str),
        load_historical_workouts_csv(start_date=pmc_start, end_date=end_str),
    )
    metrics_start = (today - timedelta(days=max(days, 30))).isoformat()
    metrics = _merge_metrics(
        cache.get_metrics(metrics_start, end_str),
        load_historical_metrics_csv(start_date=metrics_start, end_date=end_str),
    )
    return compute_readiness_report(
        workouts=workouts, metrics=metrics, days=days, as_of=end_str
    )


@mcp.tool()
def get_weight_trend(days: int = 28) -> dict[str, Any]:
    """Compute smoothed 7d vs prior-7d weight and body-fat trends."""
    today = date.today()
    start_str = (today - timedelta(days=max(days, 28))).isoformat()
    end_str = today.isoformat()
    cache = _get_cache()
    metrics = _merge_metrics(
        cache.get_metrics(start_str, end_str),
        load_historical_metrics_csv(start_date=start_str, end_date=end_str),
    )
    return compute_weight_trend(metrics=metrics, days=days, as_of=end_str)


@mcp.tool()
def get_season_summary(
    start_date: str,
    end_date: str,
    group_by: Literal["week", "month"] = "month",
) -> dict[str, Any]:
    """Aggregate completed training volume, TSS, D+, sports, and health flags."""
    cache = _get_cache()
    workouts = _merge_workouts(
        cache.get_workouts(start_date, end_date),
        load_historical_workouts_csv(start_date=start_date, end_date=end_date),
    )
    metrics = _merge_metrics(
        cache.get_metrics(start_date, end_date),
        load_historical_metrics_csv(start_date=start_date, end_date=end_date),
    )
    return compute_season_summary(
        workouts=workouts,
        metrics=metrics,
        start_date=start_date,
        end_date=end_date,
        group_by=group_by,
    )


@mcp.tool()
def calculate_daily_nutrition(
    date: str,
    mode: Literal["morning_plan", "evening_actual"] = "morning_plan",
    base_rice_meal: int | None = None,
    base_oats: int | None = None,
) -> dict[str, Any]:
    """Calculate morning planned or evening actual-adjusted daily rice nutrition."""
    try:
        cache = _get_cache()
        if mode == "evening_actual":
            # Always refresh from live platform in evening mode so actuals are fresh.
            workouts = _get_provider().get_workouts(date, date)
            cache.upsert_workouts(workouts)
        else:
            workouts = cache.get_workouts(date, date)
            if not workouts:
                workouts = _get_provider().get_workouts(date, date)
                cache.upsert_workouts(workouts)
        return _compute_daily_nutrition(
            day_str=date,
            workouts=workouts,
            mode=mode,
            base_rice_meal=base_rice_meal,
            base_oats=base_oats,
        )
    except PlatformAuthError as exc:
        return _auth_error_payload(exc)


@mcp.tool()
def bulk_upsert_workouts(
    workouts: list[dict[str, Any]],
    dry_run: bool = True,
) -> dict[str, Any]:
    """Validate and create/update planned workouts (defaults to dry_run=True).

    Note: legacy Strength v1 (`WeightTraining`/`Strength`) is deprecated here;
    use `upsert_strength_workout` (Peaksware Strength v2) instead.
    """
    validated: list[tuple[Any, str | int | None]] = []
    validation_errors: list[dict[str, Any]] = []

    for idx, raw in enumerate(workouts):
        if not isinstance(raw, dict):
            validation_errors.append(
                {"index": idx, "error": "Workout item must be a dict."}
            )
            continue
        item = dict(raw)
        workout_id = item.pop("workoutId", None) or item.get("workout_id")
        try:
            model = Workout(**item)
            validated.append((model, workout_id))
        except (ValidationError, ValueError) as exc:
            validation_errors.append({"index": idx, "error": str(exc)})

    preview = []
    for model, w_id in validated:
        duration_s = (
            model.estimated_duration
            if isinstance(model, StrengthWorkout)
            else model.moving_time
        )
        preview.append(
            {
                "action": "update" if w_id is not None else "create",
                "workout_id": w_id,
                "name": model.name,
                "type": model.type,
                "start_date_local": model.start_date_local,
                "duration_seconds": duration_s,
            }
        )

    if dry_run:
        return {
            "dry_run": True,
            "validated_count": len(validated),
            "error_count": len(validation_errors),
            "actions": preview,
            "errors": validation_errors,
        }

    results: list[dict[str, Any]] = []
    try:
        provider = _get_provider()
        for model, w_id in validated:
            try:
                if w_id is not None:
                    res = provider.update_workout(w_id, model)
                else:
                    res = provider.create_workout(model)
                results.append(res)
            except ValueError as guard_err:
                results.append(
                    {
                        "success": False,
                        "workout_id": w_id,
                        "name": model.name,
                        "error": str(guard_err),
                    }
                )
    except PlatformAuthError as exc:
        return _auth_error_payload(exc)

    return {
        "dry_run": False,
        "validated_count": len(validated),
        "error_count": len(validation_errors),
        "succeeded": sum(1 for r in results if r.get("success")),
        "failed": sum(1 for r in results if not r.get("success")),
        "results": results,
        "errors": validation_errors,
    }


@mcp.tool()
def bulk_upsert_workouts_from_file(
    file_path: str,
    dry_run: bool = True,
) -> dict[str, Any]:
    """Load workouts from a JSON file and pass them to bulk_upsert_workouts."""
    path = Path(file_path)
    if not path.exists():
        return {"success": False, "error": f"File not found: {file_path}"}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return {"success": False, "error": f"Invalid JSON in {file_path}: {exc}"}

    if isinstance(payload, dict) and isinstance(payload.get("workouts"), list):
        items = payload["workouts"]
    elif isinstance(payload, list):
        items = payload
    else:
        return {
            "success": False,
            "error": "JSON file must contain a list or {'workouts': [...]} object.",
        }

    return bulk_upsert_workouts(items, dry_run=dry_run)


@mcp.tool()
def delete_workout(
    workout_id: str | int,
    dry_run: bool = True,
) -> dict[str, Any]:
    """Delete a mutable planned workout (defaults to dry_run=True)."""
    if dry_run:
        return {
            "dry_run": True,
            "action": "delete",
            "workout_id": workout_id,
            "message": "Dry run: no workout deleted.",
        }
    try:
        return _get_provider().delete_workout(workout_id)
    except PlatformAuthError as exc:
        return _auth_error_payload(exc)
    except ValueError as exc:
        return {"success": False, "workout_id": workout_id, "error": str(exc)}


@mcp.tool()
def bulk_upsert_day_notes(
    notes: list[dict[str, Any]],
    dry_run: bool = True,
) -> dict[str, Any]:
    """Validate and upsert Day Notes on TrainingPeaks (defaults to dry_run=True)."""
    validated: list[dict[str, Any]] = []
    validation_errors: list[dict[str, Any]] = []

    for idx, raw in enumerate(notes):
        if not isinstance(raw, dict):
            validation_errors.append(
                {"index": idx, "error": "Note item must be a dict."}
            )
            continue
        day_str = str(raw.get("date") or "")[:10]
        title = str(raw.get("title") or "").strip()
        if not day_str or not title:
            validation_errors.append(
                {"index": idx, "error": "Each note requires non-empty date and title."}
            )
            continue
        validated.append(
            {
                "date": day_str,
                "title": title,
                "description": str(raw.get("description") or ""),
                "existing_note_id": raw.get("existing_note_id") or raw.get("note_id"),
            }
        )

    if dry_run:
        return {
            "dry_run": True,
            "validated_count": len(validated),
            "error_count": len(validation_errors),
            "actions": [
                {
                    "date": n["date"],
                    "title": n["title"],
                    "existing_note_id": n["existing_note_id"],
                }
                for n in validated
            ],
            "errors": validation_errors,
        }

    results: list[dict[str, Any]] = []
    try:
        provider = _get_provider()
        for n in validated:
            try:
                res = provider.upsert_day_note(
                    date_str=n["date"],
                    title=n["title"],
                    description=n["description"],
                    existing_note_id=n["existing_note_id"],
                )
                results.append(res)
            except ValueError as exc:
                results.append({"success": False, "date": n["date"], "error": str(exc)})
    except PlatformAuthError as exc:
        return _auth_error_payload(exc)

    return {
        "dry_run": False,
        "validated_count": len(validated),
        "error_count": len(validation_errors),
        "succeeded": sum(1 for r in results if r.get("success")),
        "failed": sum(1 for r in results if not r.get("success")),
        "results": results,
        "errors": validation_errors,
    }


@mcp.tool()
def search_exercises(
    query: str = "",
    muscle_group: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """Search the offline Peaksware exercise library (returns IDs and native params)."""
    try:
        return _search_exercises(query=query, muscle_group=muscle_group, limit=limit)
    except ValueError as exc:
        return {"count": 0, "exercises": [], "error": str(exc)}


@mcp.tool()
def get_strength_workouts(start_date: str, end_date: str) -> list[dict[str, Any]]:
    """List TrainingPeaks Strength v2 (StructuredStrength) workouts in a date range."""
    try:
        return _get_strength_provider().get_strength_workouts(start_date, end_date)
    except PlatformAuthError as exc:
        return [_auth_error_payload(exc)]
    except Exception as exc:
        return [{"success": False, "error": str(exc)}]


@mcp.tool()
def get_strength_workout(workout_id: str | int) -> dict[str, Any]:
    """Fetch full detail (blocks, prescriptions, sets) for a Strength v2 workout."""
    try:
        return _get_strength_provider().get_strength_workout(workout_id)
    except PlatformAuthError as exc:
        return _auth_error_payload(exc)
    except Exception as exc:
        return {"success": False, "workout_id": workout_id, "error": str(exc)}


@mcp.tool()
def upsert_strength_workout(
    workout: dict[str, Any],
    dry_run: bool = True,
) -> dict[str, Any]:
    """Validate and create/update a Strength v2 workout (defaults to dry_run=True)."""
    if not isinstance(workout, dict):
        return {"success": False, "error": "workout must be a dict."}
    try:
        day_str = validate_future_or_today_date(
            workout.get("date") or workout.get("prescribedDate"), field_name="date"
        )
        raw_id = (
            workout.get("id")
            if workout.get("id") is not None
            else workout.get("workout_id")
        )
        workout_id = validate_workout_id(raw_id) if raw_id is not None else None
        validate_order_on_day(workout.get("order_on_day"))
        blocks_wire = build_strength_blocks(workout.get("blocks") or [])
    except ValueError as exc:
        return {"success": False, "dry_run": dry_run, "error": str(exc)}

    if dry_run:
        return {
            "dry_run": True,
            "action": "update" if workout_id is not None else "create",
            "workout_id": workout_id,
            "date": day_str,
            "title": str(workout.get("title") or "Strength Workout"),
            "blocks_count": len(blocks_wire),
        }

    try:
        return _get_strength_provider().upsert_strength_workout(
            workout, _blocks_wire=blocks_wire
        )
    except PlatformAuthError as exc:
        return _auth_error_payload(exc)
    except Exception as exc:
        return {"success": False, "workout_id": workout_id, "error": str(exc)}


@mcp.tool()
def delete_strength_workout(
    workout_id: str | int,
    dry_run: bool = True,
) -> dict[str, Any]:
    """Delete a mutable Strength v2 workout (defaults to dry_run=True)."""
    try:
        wid = validate_workout_id(workout_id)
    except ValueError as exc:
        return {"success": False, "dry_run": dry_run, "error": str(exc)}
    if dry_run:
        return {
            "dry_run": True,
            "action": "delete",
            "workout_id": wid,
            "message": "Dry run: no strength workout deleted.",
        }
    try:
        return _get_strength_provider().delete_strength_workout(wid)
    except PlatformAuthError as exc:
        return _auth_error_payload(exc)
    except Exception as exc:
        return {"success": False, "workout_id": wid, "error": str(exc)}


@mcp.tool()
def enrich_gpx_checkpoints(
    gpx_source: str,
    checkpoints: list[dict[str, Any]],
    output_path: str | None = None,
) -> dict[str, Any]:
    """Inject race checkpoints as waypoints into a GPX trace and summarize legs."""
    try:
        result = _enrich_gpx_checkpoints(
            gpx_source=gpx_source,
            checkpoints=checkpoints,
            output_path=output_path,
        )
        return result.model_dump()
    except (ValidationError, ValueError, FileNotFoundError) as exc:
        return {"success": False, "error": str(exc)}
    except Exception as exc:
        return {"success": False, "error": str(exc)}


@mcp.tool()
def upload_gpx_to_komoot(
    gpx_path: str,
    name: str | None = None,
    sport: str = "trailrunning",
    status: TourStatus = "private",
    tour_type: TourType = "tour_planned",
    dry_run: bool = True,
) -> dict[str, Any]:
    """Upload a local GPX file to Komoot as a planned tour (dry_run=True default)."""
    try:
        return _upload_gpx_to_komoot(
            gpx_path=gpx_path,
            name=name,
            sport=sport,
            status=status,
            tour_type=tour_type,
            dry_run=dry_run,
        )
    except KomootAuthError as exc:
        return {
            "success": False,
            "error": "komoot_auth_error",
            "detail": str(exc),
            "action_required": "check KOMOOT_EMAIL and KOMOOT_PASSWORD in .env",
        }
    except (ValueError, FileNotFoundError) as exc:
        return {"success": False, "dry_run": dry_run, "error": str(exc)}
    except Exception as exc:
        return {"success": False, "dry_run": dry_run, "error": type(exc).__name__}


def main() -> None:
    """Run the coach-platform FastMCP stdio server."""
    mcp.run()


if __name__ == "__main__":
    main()
