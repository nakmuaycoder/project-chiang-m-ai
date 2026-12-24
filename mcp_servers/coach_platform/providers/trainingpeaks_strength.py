"""Peaksware Strength v2 API client (StructuredStrength workouts)."""

import json
import math
import re
import uuid
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from coach_platform.config import logger, settings
from coach_platform.providers.base import PlatformAuthError
from coach_platform.providers.trainingpeaks import TrainingPeaksClient

STRENGTH_API_BASE = "https://api.peakswaresb.com"
STRENGTH_TIMEOUT = 30

BLOCK_TYPES = {"WarmUp", "SingleExercise", "Superset", "Circuit", "CoolDown"}
EQUAL_SET_BLOCKS = {"Superset", "Circuit"}
INTEGER_PARAMS = {"Reps", "RepsPerSide", "Cals", "RPE"}
WEIGHT_PARAMS = {
    "WeightKg",
    "WeightLb",
    "WeightPerSideKg",
    "WeightPerSideLb",
    "WeightPercentage",
}
KNOWN_PARAMS = (
    INTEGER_PARAMS
    | WEIGHT_PARAMS
    | {
        "Duration",
        "DistanceMeters",
        "DistanceKm",
        "DistanceFt",
        "DistanceYd",
        "DistanceMiles",
        "HeightCm",
        "HeightM",
        "HeightIn",
        "HeightFt",
        "Watts",
        "VelocityMetersPerSec",
    }
)


_WORKOUT_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def validate_iso_date(value: Any, field_name: str = "date") -> str:
    """Validate that value is a real calendar date in YYYY-MM-DD (or ISO timestamp)."""
    full = str(value or "").strip()
    if len(full) == 10:
        try:
            return date.fromisoformat(full).isoformat()
        except ValueError as exc:
            raise ValueError(
                f"Invalid {field_name} {value!r}; expected real YYYY-MM-DD date."
            ) from exc
    if len(full) > 10 and full[10] in ("T", " "):
        # Require a valid ISO-8601 datetime suffix (no arbitrary trailing garbage).
        iso_candidate = full.replace("Z", "+00:00").replace(" ", "T", 1)
        try:
            return datetime.fromisoformat(iso_candidate).date().isoformat()
        except ValueError as exc:
            raise ValueError(
                f"Invalid {field_name} {value!r}; expected valid ISO-8601 date/time."
            ) from exc
    raise ValueError(f"Invalid {field_name} {value!r}; expected real YYYY-MM-DD date.")


def validate_future_or_today_date(value: Any, field_name: str = "date") -> str:
    """Validate ISO date and reject dates in the past."""
    day_str = validate_iso_date(value, field_name=field_name)
    today_str = date.today().isoformat()
    if day_str < today_str:
        raise ValueError(
            f"Safety guard: refusing past {field_name} {day_str} "
            f"(today is {today_str})."
        )
    return day_str


def validate_date_range(start_date: str, end_date: str) -> tuple[str, str]:
    """Validate start_date and end_date ISO strings and ensure start <= end."""
    start = validate_iso_date(start_date, field_name="start_date")
    end = validate_iso_date(end_date, field_name="end_date")
    if start > end:
        raise ValueError(f"start_date ({start}) must be <= end_date ({end}).")
    return start, end


def validate_workout_id(workout_id: str | int) -> str:
    """Validate workout_id with an allowlist before interpolating into a URL path."""
    text = str(workout_id if workout_id is not None else "").strip()
    if not text:
        raise ValueError("workout_id must not be empty.")
    if not _WORKOUT_ID_RE.match(text):
        raise ValueError(f"Invalid workout_id {workout_id!r}.")
    return text


def validate_order_on_day(value: Any) -> int | None:
    """Validate optional order_on_day as a non-negative integer (reject bools)."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"Invalid order_on_day {value!r}; expected integer.")
    if isinstance(value, int):
        order = value
    elif isinstance(value, str) and value.strip().isdigit():
        order = int(value.strip())
    else:
        raise ValueError(f"Invalid order_on_day {value!r}; expected integer.")
    if order < 0:
        raise ValueError(f"Invalid order_on_day {value!r}; must be >= 0.")
    return order


@lru_cache(maxsize=1)
def _load_exercise_catalogue() -> dict[str, dict[str, Any]]:
    """Load the compact offline Peaksware exercise catalogue keyed by string ID."""
    path = Path(__file__).resolve().parent / "exercises.json"
    return json.loads(path.read_text(encoding="utf-8"))


def search_exercises(
    query: str = "",
    muscle_group: str | None = None,
    limit: int | None = 20,
) -> dict[str, Any]:
    """Search the built-in Peaksware exercise library offline (no API call)."""
    q = (query or "").strip().lower()
    mg = (muscle_group or "").strip().lower()
    raw_limit = 20 if limit is None else int(limit)
    limit_clamped = max(1, min(raw_limit, 100))
    if not q and not mg:
        raise ValueError("Provide a search 'query' or a 'muscle_group'.")

    catalogue = _load_exercise_catalogue()
    matches: list[dict[str, Any]] = []
    for ex in catalogue.values():
        title = ex.get("title", "")
        if q and q not in title.lower():
            continue
        if mg:
            groups = " ".join(
                ex.get("muscle_groups", []) + ex.get("secondary_muscle_groups", [])
            ).lower()
            if mg not in groups:
                continue
        matches.append(
            {
                "id": ex["id"],
                "title": title,
                "muscle_groups": ex.get("muscle_groups", []),
                "parameters": ex.get("parameters", []),
            }
        )

    if q:
        matches.sort(
            key=lambda e: (
                e["title"].lower() != q,
                not e["title"].lower().startswith(q),
                e["title"].lower(),
            )
        )
    else:
        matches.sort(key=lambda e: e["title"].lower())
    matches = matches[:limit_clamped]
    return {"count": len(matches), "exercises": matches}


def _input_format(parameter: str) -> str:
    return "Integer" if parameter in INTEGER_PARAMS else "Decimal"


def _validate_param_value(param: str, val: Any, ctx: str) -> None:
    """Validate type and range of a single Strength v2 parameter value."""
    if val is None or isinstance(val, bool):
        raise ValueError(f"{ctx}.{param} must be a numeric value, got {val!r}.")
    if isinstance(val, str):
        text = val.strip()
        if not text:
            raise ValueError(f"{ctx}.{param} must not be empty.")
        try:
            num = float(text)
        except ValueError as exc:
            raise ValueError(f"{ctx}.{param} must be numeric, got {val!r}.") from exc
    elif isinstance(val, (int, float)):
        num = float(val)
    else:
        raise ValueError(f"{ctx}.{param} must be numeric, got {type(val).__name__}.")

    if not math.isfinite(num):
        raise ValueError(f"{ctx}.{param} must be a finite number, got {val!r}.")

    if param in INTEGER_PARAMS:
        if not num.is_integer():
            raise ValueError(
                f"{ctx}.{param} must be a whole number (Integer), got {val!r}."
            )
        if param == "RPE" and not (1 <= int(num) <= 10):
            raise ValueError(f"{ctx}.RPE must be between 1 and 10, got {val!r}.")
        if int(num) <= 0:
            raise ValueError(f"{ctx}.{param} must be > 0, got {val!r}.")
    elif param in WEIGHT_PARAMS:
        if num < 0:
            raise ValueError(f"{ctx}.{param} must be >= 0, got {val!r}.")
    else:
        if num <= 0:
            raise ValueError(f"{ctx}.{param} must be > 0, got {val!r}.")


def _validate_blocks(
    blocks: list[dict[str, Any]], catalogue: dict[str, dict[str, Any]]
) -> None:
    """Validate structured strength blocks before sending to Peaksware.

    Note: We intentionally allow any parameter in KNOWN_PARAMS (e.g. WeightKg or
    RPE) even when the imperial catalogue snapshot lists only WeightLb or Reps,
    because Peaksware's live API accepts metric weights and RPE columns.
    """
    if not blocks or not isinstance(blocks, list):
        raise ValueError("At least one block with one exercise is required.")

    for bi, block in enumerate(blocks):
        if not isinstance(block, dict):
            raise ValueError(f"block[{bi}] must be a dict.")
        btype = block.get("type") or block.get("blockType") or "SingleExercise"
        if btype not in BLOCK_TYPES:
            raise ValueError(
                f"block[{bi}].type {btype!r} is invalid. "
                f"Allowed: {sorted(BLOCK_TYPES)}."
            )
        exercises = block.get("exercises") or []
        if not exercises:
            raise ValueError(f"block[{bi}] ({btype}) has no exercises.")

        set_counts: list[int] = []
        for ei, ex in enumerate(exercises):
            if not isinstance(ex, dict):
                raise ValueError(f"block[{bi}].exercises[{ei}] must be a dict.")
            eid = str(ex.get("id") or ex.get("exercise_id") or "").strip()
            if not eid:
                raise ValueError(
                    f"block[{bi}].exercises[{ei}] requires a non-empty exercise 'id'."
                )
            if eid not in catalogue:
                raise ValueError(
                    f"block[{bi}].exercises[{ei}] id {eid!r} not found in the "
                    "Peaksware exercise library. Call search_exercises() first."
                )
            sets = ex.get("sets") or []
            if not sets or not isinstance(sets, list):
                raise ValueError(
                    f"block[{bi}].exercises[{ei}] (id={eid}) requires non-empty 'sets'."
                )
            set_counts.append(len(sets))
            for si, s in enumerate(sets):
                if not isinstance(s, dict) or not s:
                    raise ValueError(
                        f"block[{bi}].exercises[{ei}].sets[{si}] must be a "
                        "non-empty map of parameter -> value."
                    )
                unknown = [p for p in s if p not in KNOWN_PARAMS]
                if unknown:
                    raise ValueError(
                        f"block[{bi}].exercises[{ei}].sets[{si}] has unknown "
                        f"parameter(s) {unknown}. Allowed: {sorted(KNOWN_PARAMS)}."
                    )
                ctx = f"block[{bi}].exercises[{ei}].sets[{si}]"
                for p, val in s.items():
                    _validate_param_value(p, val, ctx)

        if btype in EQUAL_SET_BLOCKS and len(set(set_counts)) > 1:
            raise ValueError(
                f"block[{bi}] ({btype}) requires the same number of sets for every "
                f"exercise (got {set_counts})."
            )


def _format_prescribed_value(parameter: str, val: Any) -> str:
    if parameter in INTEGER_PARAMS:
        return str(int(float(val)))
    return str(val).strip()


def _build_prescription(
    ex: dict[str, Any], catalogue: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    eid = str(ex.get("id") or ex.get("exercise_id")).strip()
    sets_in: list[dict[str, Any]] = ex["sets"]

    param_names: list[str] = []
    for s in sets_in:
        for p in s:
            if p not in param_names:
                param_names.append(p)

    parameters = [
        {"parameter": p, "inputFormat": _input_format(p)} for p in param_names
    ]
    built_sets = []
    for s in sets_in:
        param_values = [
            {
                "parameter": p,
                "inputFormat": _input_format(p),
                "prescribedValue": _format_prescribed_value(p, val),
                "executedValue": None,
                "id": str(uuid.uuid4()),
            }
            for p, val in s.items()
        ]
        built_sets.append(
            {
                "parameterValues": param_values,
                "isComplete": False,
                "setOrigin": "Prescribed",
                "id": str(uuid.uuid4()),
            }
        )

    prescription: dict[str, Any] = {
        "exercise": {"id": eid},
        "parameters": parameters,
        "sets": built_sets,
        "coachNotes": ex.get("coach_notes") or ex.get("coachNotes"),
        "id": str(uuid.uuid4()),
    }
    title = ex.get("title") or catalogue.get(eid, {}).get("title")
    if title:
        prescription["exercise"]["title"] = title
    return prescription


def build_strength_blocks(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Validate and convert simplified block definitions to Peaksware wire format."""
    catalogue = _load_exercise_catalogue()
    _validate_blocks(blocks, catalogue)
    built_blocks: list[dict[str, Any]] = []
    for block in blocks:
        btype = block.get("type") or block.get("blockType") or "SingleExercise"
        prescriptions = [
            _build_prescription(ex, catalogue) for ex in block["exercises"]
        ]
        default_title = (
            btype
            if btype in EQUAL_SET_BLOCKS and len(prescriptions) > 1
            else (prescriptions[0]["exercise"].get("title") or btype)
        )
        title = block.get("title") or default_title
        built_blocks.append(
            {
                "title": title,
                "coachNotes": block.get("coach_notes") or block.get("coachNotes"),
                "prescriptions": prescriptions,
                "parameters": [],
                "blockType": btype,
                "isComplete": False,
                "id": str(uuid.uuid4()),
            }
        )
    return built_blocks


class TrainingPeaksStrengthClient:
    """Client for Peaksware Strength v2 API (`api.peakswaresb.com`)."""

    def __init__(self, tp_client: TrainingPeaksClient | None = None):
        self._tp = tp_client or TrainingPeaksClient()

    def _headers(self, json_content: bool = False) -> dict[str, str]:
        return self._tp._auth_headers(json_content=json_content)

    def _check_auth(self, response: Any, context: str = "") -> None:
        TrainingPeaksClient._check_auth_response(response, context=context)

    def get_strength_workouts(
        self, start_date: str, end_date: str
    ) -> list[dict[str, Any]]:
        """List StructuredStrength workouts in [start_date, end_date] inclusive."""
        start, end = validate_date_range(start_date, end_date)
        athlete_id = self._tp._get_athlete_id()
        url = (
            f"{STRENGTH_API_BASE}/rx/activity/v1/workouts/calendar/"
            f"{athlete_id}/{start}/{end}"
        )
        logger.info(f"Fetching TP Strength v2 workouts from {start} to {end}")
        response = self._tp._session.get(
            url,
            headers=self._headers(),
            timeout=max(settings.API_TIMEOUT, STRENGTH_TIMEOUT),
        )
        self._check_auth(response, context="get_strength_workouts")
        response.raise_for_status()
        items = response.json()
        if not isinstance(items, list):
            raise RuntimeError(
                f"Unexpected Strength v2 list response type: {type(items).__name__}"
            )
        return items

    def get_strength_workout(self, workout_id: str | int) -> dict[str, Any]:
        """Fetch full Strength v2 workout detail including blocks, sets, and files."""
        wid = validate_workout_id(workout_id)
        url = f"{STRENGTH_API_BASE}/rx/activity/v1/workouts/{wid}"
        response = self._tp._session.get(
            url,
            headers=self._headers(),
            timeout=max(settings.API_TIMEOUT, STRENGTH_TIMEOUT),
        )
        self._check_auth(response, context=f"get_strength_workout {wid}")
        response.raise_for_status()
        payload = response.json()
        if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
            return payload["data"]
        return payload

    def _guard_mutable_strength_workout(
        self,
        existing: dict[str, Any],
        target_date: str | None = None,
        action: str = "modify",
    ) -> None:
        today_str = date.today().isoformat()
        wid = existing.get("id")

        if target_date:
            validate_future_or_today_date(target_date, field_name="date")

        wtype = existing.get("workoutType")
        if wtype and wtype != "StructuredStrength":
            raise ValueError(
                f"Safety guard: refusing to {action} workout {wid} with unexpected "
                f"workoutType={wtype!r} (expected 'StructuredStrength')."
            )

        prescribed_day = str(existing.get("prescribedDate") or "")[:10]
        if prescribed_day and prescribed_day < today_str:
            raise ValueError(
                f"Safety guard: refusing to {action} past strength workout {wid} "
                f"dated {prescribed_day} (today is {today_str})."
            )

        exec_dur = existing.get("executedDurationInSeconds")
        completed_sets = (existing.get("snapshot") or {}).get("completedSets") or 0
        if (
            (exec_dur is not None and float(exec_dur) > 0)
            or existing.get("completedDateTime")
            or int(completed_sets) > 0
        ):
            raise ValueError(
                f"Safety guard: refusing to {action} completed strength workout {wid}."
            )

    def upsert_strength_workout(
        self,
        workout: dict[str, Any],
        *,
        _blocks_wire: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Create or update (full-document round-trip) a StructuredStrength workout."""
        day_str = validate_future_or_today_date(
            workout.get("date") or workout.get("prescribedDate"), field_name="date"
        )
        blocks_wire = (
            _blocks_wire
            if _blocks_wire is not None
            else build_strength_blocks(workout.get("blocks") or [])
        )
        raw_id = (
            workout.get("id")
            if workout.get("id") is not None
            else workout.get("workout_id")
        )
        workout_id = validate_workout_id(raw_id) if raw_id is not None else None
        order_on_day = validate_order_on_day(workout.get("order_on_day"))
        athlete_id = self._tp._get_athlete_id()

        action = "updated" if workout_id is not None else "created"
        try:
            if workout_id is not None:
                # Peaksware rejects partial payloads: GET full doc, mutate, POST back.
                existing = self.get_strength_workout(workout_id)
                self._guard_mutable_strength_workout(
                    existing, target_date=day_str, action="update"
                )
                payload = dict(existing)
                payload["prescribedDate"] = day_str
                if "title" in workout and workout["title"] is not None:
                    payload["title"] = str(workout["title"])
                if "instructions" in workout and workout["instructions"] is not None:
                    payload["instructions"] = str(workout["instructions"])
                if order_on_day is not None:
                    payload["orderOnDay"] = order_on_day
                payload["blocks"] = blocks_wire
            else:
                payload = {
                    "calendarId": athlete_id,
                    "workoutType": "StructuredStrength",
                    "prescribedDate": day_str,
                    "title": str(workout.get("title") or "Strength Workout"),
                    "instructions": str(workout.get("instructions") or ""),
                    "blocks": blocks_wire,
                }
                if order_on_day is not None:
                    payload["orderOnDay"] = order_on_day

            url = f"{STRENGTH_API_BASE}/rx/activity/v1/workouts/save"
            logger.info(
                f"{'Updating' if action == 'updated' else 'Creating'} "
                f"TP Strength v2 workout '{payload.get('title')}' on {day_str}"
            )
            response = self._tp._session.post(
                url,
                headers=self._headers(json_content=True),
                json=payload,
                timeout=max(settings.API_TIMEOUT, STRENGTH_TIMEOUT),
            )
            self._check_auth(response, context="upsert_strength_workout")
            response.raise_for_status()
            data: Any = {}
            if response.text:
                try:
                    data = response.json()
                except ValueError:
                    logger.warning(
                        "Peaksware save returned 200 with non-JSON body; "
                        "falling back to workout_id."
                    )
            saved_id = (
                data.get("data", {}).get("id")
                if isinstance(data, dict) and isinstance(data.get("data"), dict)
                else (data.get("id") if isinstance(data, dict) else workout_id)
            )
            return {
                "success": True,
                "action": action,
                "workout_id": saved_id or workout_id,
                "date": day_str,
            }
        except (PlatformAuthError, ValueError):
            raise
        except Exception as exc:
            logger.error(f"TP Strength v2 save error: {exc}")
            return {
                "success": False,
                "action": action,
                "workout_id": workout_id,
                "error": str(exc),
            }

    def delete_strength_workout(self, workout_id: str | int) -> dict[str, Any]:
        """Delete a mutable Strength v2 workout from Peaksware."""
        wid = validate_workout_id(workout_id)
        try:
            existing = self.get_strength_workout(wid)
            self._guard_mutable_strength_workout(existing, action="delete")

            url = f"{STRENGTH_API_BASE}/rx/activity/v1/workouts/{wid}"
            response = self._tp._session.delete(
                url,
                headers=self._headers(),
                timeout=max(settings.API_TIMEOUT, STRENGTH_TIMEOUT),
            )
            self._check_auth(response, context="delete_strength_workout")
            response.raise_for_status()
            return {"success": True, "action": "deleted", "workout_id": wid}
        except (PlatformAuthError, ValueError):
            raise
        except Exception as exc:
            logger.error(f"TP Strength v2 delete error: {exc}")
            return {"success": False, "workout_id": wid, "error": str(exc)}
