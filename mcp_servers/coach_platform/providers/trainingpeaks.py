"""TrainingPeaks API client implementing ISportPlatform."""

import re
from datetime import date
from typing import Any, Optional

import requests
from dateutil import parser

from coach_platform.config import logger, settings
from coach_platform.models import StrengthWorkout, WorkoutUnion
from coach_platform.providers.base import ISportPlatform, PlatformAuthError

BASE_URL = "https://tpapi.trainingpeaks.com"
ANALYSIS_URL = "https://api.peakswaresb.com/workout-analysis/v1/analyze"

DEFAULT_LOW_INTENSITY = 50.0
DEFAULT_HIGH_INTENSITY = 60.0

# TrainingPeaks sport mapping: {sport_type: (family_id, type_id)}
TP_SPORT_MAP = {
    "Run": (3, 3),
    "TrailRun": (3, 3),
    "Bike": (2, 2),
    "Ride": (2, 2),
    "Swim": (1, 1),
    "WeightTraining": (9, 9),
    "Strength": (9, 9),
}

TP_WORKOUT_TYPE_MAP = {
    1: "Swim",
    2: "Bike",
    3: "Run",
    9: "Strength",
    13: "Walk",
}

TP_DAY_NOTE_FAMILY_ID = 0
TP_DAY_NOTE_VALUE_ID = 100


def _note_prefix(title: str) -> str:
    """Extract a normalized prefix for matching existing Day Notes on the same day."""
    cleaned = title.strip().lower()
    if not cleaned:
        return ""
    for sep in (":", "|", "—", " - "):
        if sep in cleaned:
            prefix = cleaned.split(sep, 1)[0].strip()
            if len(prefix) >= 8:
                return prefix
    return cleaned if len(cleaned) >= 8 else ""


class TrainingPeaksClient(ISportPlatform):
    """Client for TrainingPeaks API using cookie-to-Bearer authentication."""

    def __init__(self, session: requests.Session | None = None):
        self._access_token: str | None = None
        self._athlete_id: int | None = None
        self._session = session or requests.Session()

    @staticmethod
    def _check_auth_response(response: requests.Response, context: str = "") -> None:
        """Raise PlatformAuthError explicitly on HTTP 401/403."""
        if response.status_code in (401, 403):
            suffix = f" ({context})" if context else ""
            raise PlatformAuthError(
                f"TrainingPeaks authentication failed with HTTP "
                f"{response.status_code}{suffix}. Please refresh TP_AUTH_COOKIE."
            )

    def _get_access_token(self) -> str:
        """Exchange Production_tpAuth cookie for a Bearer token."""
        if self._access_token:
            return self._access_token

        cookie = settings.get_tp_cookie()
        if not cookie:
            raise PlatformAuthError(
                "TP_AUTH_COOKIE is not set or empty. "
                "Please configure TP_AUTH_COOKIE or TRAININGPEAKS_COOKIE."
            )

        url = f"{BASE_URL}/users/v3/token"
        headers = {
            "Cookie": f"Production_tpAuth={cookie}",
            "Accept": "application/json",
        }

        response = requests.get(url, headers=headers, timeout=settings.API_TIMEOUT)
        self._check_auth_response(response, context="token exchange")
        response.raise_for_status()
        data = response.json()

        if data.get("success") and "token" in data:
            self._access_token = data["token"]["access_token"]
            return self._access_token
        raise PlatformAuthError("Failed to extract access token from TP response.")

    def _get_athlete_id(self) -> int:
        """Fetch and cache the current athlete ID."""
        if self._athlete_id is not None:
            return self._athlete_id

        token = self._get_access_token()
        url = f"{BASE_URL}/users/v3/user"
        headers = {"Authorization": f"Bearer {token}"}

        response = requests.get(url, headers=headers, timeout=settings.API_TIMEOUT)
        self._check_auth_response(response, context="user profile")
        response.raise_for_status()

        user_data = response.json()
        athletes = user_data.get("user", {}).get("athletes", [])
        if not athletes:
            raise ValueError(
                "No athletes found associated with this TrainingPeaks account."
            )
        self._athlete_id = int(athletes[0]["athleteId"])
        return self._athlete_id

    def _auth_headers(self, json_content: bool = False) -> dict[str, str]:
        token = self._get_access_token()
        headers = {"Authorization": f"Bearer {token}"}
        if json_content:
            headers["Content-Type"] = "application/json"
        return headers

    def _fetch_workout_by_id(self, workout_id: str | int) -> dict[str, Any]:
        """Fetch a single workout by ID for safety validation."""
        athlete_id = self._get_athlete_id()
        url = f"{BASE_URL}/fitness/v6/athletes/{athlete_id}/workouts/{workout_id}"
        response = requests.get(
            url, headers=self._auth_headers(), timeout=settings.API_TIMEOUT
        )
        self._check_auth_response(response, context=f"get workout {workout_id}")
        response.raise_for_status()
        return response.json()

    def _guard_mutable_workout(
        self,
        workout_id: str | int,
        target_date: str | None = None,
        action: str = "modify",
    ) -> dict[str, Any]:
        """Block updates/deletes on past or already-completed workouts."""
        today_str = date.today().isoformat()

        if target_date:
            normalized_target = target_date[:10]
            if normalized_target < today_str:
                raise ValueError(
                    f"Safety guard: refusing to {action} workout {workout_id} "
                    f"to past date {normalized_target} (today is {today_str})."
                )

        existing = self._fetch_workout_by_id(workout_id)
        existing_day = str(existing.get("workoutDay") or "")[:10]
        if existing_day and existing_day < today_str:
            raise ValueError(
                f"Safety guard: refusing to {action} past workout {workout_id} "
                f"dated {existing_day} (today is {today_str})."
            )

        total_time = existing.get("totalTime")
        if total_time is not None and float(total_time) > 0:
            raise ValueError(
                f"Safety guard: refusing to {action} completed workout {workout_id} "
                f"(totalTime={total_time}h)."
            )

        tss_actual = existing.get("tssActual")
        if tss_actual is not None and float(tss_actual) > 0:
            raise ValueError(
                f"Safety guard: refusing to {action} completed workout {workout_id} "
                f"(tssActual={tss_actual})."
            )

        distance_actual = existing.get("distance")
        if distance_actual is not None and float(distance_actual) > 0:
            raise ValueError(
                f"Safety guard: refusing to {action} completed workout {workout_id} "
                f"(distance={distance_actual}m)."
            )

        return existing

    def _build_workout_payload(
        self,
        workout: WorkoutUnion,
        athlete_id: int,
        workout_id: str | int | None = None,
    ) -> dict[str, Any]:
        """Build the TrainingPeaks API payload for create or update."""
        start_date = workout.start_date_local
        if not start_date:
            raise ValueError(f"Workout '{workout.name}' is missing a start date.")

        dt_object = parser.isoparse(start_date)
        day_str = dt_object.strftime("%Y-%m-%d")

        family_id, type_id = TP_SPORT_MAP.get(workout.type, (3, 3))

        payload: dict[str, Any] = {
            "athleteId": athlete_id,
            "workoutDay": day_str,
            "title": workout.name,
            "description": (
                workout.to_intervals_description()
                if isinstance(workout, StrengthWorkout)
                else (workout.description or "")
            ),
            "workoutTypeFamilyId": family_id,
            "workoutTypeValueId": type_id,
        }

        if workout_id is not None:
            payload["workoutId"] = (
                int(workout_id) if str(workout_id).isdigit() else workout_id
            )

        if not isinstance(workout, StrengthWorkout):
            tp_data = self._format_tp_structure(workout)
            payload["structure"] = tp_data["wire"]
            payload["totalTimePlanned"] = tp_data["metrics"]["duration_hours"]
            payload["ifPlanned"] = tp_data["metrics"]["if"]
            payload["tssPlanned"] = tp_data["metrics"]["tss"]
            if workout.distance_planned is not None:
                payload["distancePlanned"] = workout.distance_planned
            if workout.elevation_gain_planned is not None:
                payload["elevationGainPlanned"] = workout.elevation_gain_planned
        else:
            logger.warning(
                "Deprecated: pushing legacy Strength v1 plain-text workout "
                f"'{workout.name}' via /fitness/v6. Use upsert_strength_workout "
                "(Strength v2) instead."
            )
            if workout.estimated_duration:
                payload["totalTimePlanned"] = workout.estimated_duration / 3600.0

        return payload

    def create_workout(self, workout: WorkoutUnion) -> dict[str, Any]:
        """Create a new workout on TrainingPeaks via POST."""
        athlete_id = self._get_athlete_id()
        url = f"{BASE_URL}/fitness/v6/athletes/{athlete_id}/workouts"
        headers = self._auth_headers(json_content=True)

        try:
            payload = self._build_workout_payload(workout, athlete_id)
            logger.info(
                f"Creating TP workout: {workout.name} ({payload['workoutDay']})"
            )
            response = requests.post(
                url, headers=headers, json=payload, timeout=settings.API_TIMEOUT
            )
            self._check_auth_response(response, context="create_workout")
            response.raise_for_status()
            workout_id = response.json().get("workoutId")
            return {"success": True, "action": "created", "workout_id": workout_id}
        except PlatformAuthError:
            raise
        except Exception as exc:
            logger.error(f"TP create_workout error: {exc}")
            return {"success": False, "workout_id": None, "error": str(exc)}

    def update_workout(
        self, workout_id: str | int, workout: WorkoutUnion
    ) -> dict[str, Any]:
        """Update an existing mutable planned workout via PUT."""
        target_date = workout.start_date_local
        if not target_date:
            raise ValueError(f"Workout '{workout.name}' is missing a start date.")

        # Safety guard raises ValueError if past or completed
        self._guard_mutable_workout(
            workout_id, target_date=target_date, action="update"
        )

        athlete_id = self._get_athlete_id()
        url = f"{BASE_URL}/fitness/v6/athletes/{athlete_id}/workouts/{workout_id}"
        headers = self._auth_headers(json_content=True)

        try:
            payload = self._build_workout_payload(
                workout, athlete_id, workout_id=workout_id
            )
            logger.info(f"Updating TP workout {workout_id}: {workout.name}")
            response = requests.put(
                url, headers=headers, json=payload, timeout=settings.API_TIMEOUT
            )
            self._check_auth_response(response, context="update_workout")
            response.raise_for_status()
            returned_id = response.json().get("workoutId") if response.text else None
            return {
                "success": True,
                "action": "updated",
                "workout_id": returned_id or workout_id,
            }
        except PlatformAuthError:
            raise
        except Exception as exc:
            logger.error(f"TP update_workout error: {exc}")
            return {"success": False, "workout_id": workout_id, "error": str(exc)}

    def delete_workout(self, workout_id: str | int) -> dict[str, Any]:
        """Delete a mutable planned workout from TrainingPeaks."""
        # Safety guard raises ValueError if past or completed
        self._guard_mutable_workout(workout_id, action="delete")

        athlete_id = self._get_athlete_id()
        url = f"{BASE_URL}/fitness/v6/athletes/{athlete_id}/workouts/{workout_id}"
        headers = self._auth_headers()

        try:
            response = requests.delete(
                url, headers=headers, timeout=settings.API_TIMEOUT
            )
            self._check_auth_response(response, context="delete_workout")
            response.raise_for_status()
            return {"success": True, "action": "deleted", "workout_id": workout_id}
        except PlatformAuthError:
            raise
        except Exception as exc:
            logger.error(f"TP delete_workout error: {exc}")
            return {"success": False, "workout_id": workout_id, "error": str(exc)}

    def _format_tp_structure(self, workout: WorkoutUnion) -> dict[str, Any]:
        """Convert structured workout steps to TrainingPeaks wire format."""
        wire_blocks = []
        cumulative_seconds = 0
        total_duration = sum(block.duration for block in workout.steps)

        polyline = []
        poly_cumulative = 0

        for block in workout.steps:
            block_duration = block.duration
            begin = cumulative_seconds
            end = cumulative_seconds + block_duration

            inner_steps = []
            for step in block.steps:
                low = (
                    step.zone.start
                    if step.zone.start is not None
                    else DEFAULT_LOW_INTENSITY
                )
                high = (
                    step.zone.end
                    if step.zone.end is not None
                    else DEFAULT_HIGH_INTENSITY
                )

                tp_class = "active"
                desc = (step.description or "").lower()
                if any(kw in desc for kw in ["warm", "échauff"]):
                    tp_class = "warmUp"
                elif any(kw in desc for kw in ["cool", "retour au calme"]):
                    tp_class = "coolDown"
                elif any(kw in desc for kw in ["rest", "récup", "repos"]):
                    tp_class = "rest"

                inner_steps.append(
                    {
                        "name": step.description or tp_class,
                        "type": "step",
                        "length": {"value": step.duration, "unit": "second"},
                        "targets": [{"minValue": float(low), "maxValue": float(high)}],
                        "intensityClass": tp_class,
                        "openDuration": False,
                    }
                )

            for _rep in range(block.repetitions):
                for step in block.steps:
                    high = (
                        step.zone.end
                        if step.zone.end is not None
                        else DEFAULT_HIGH_INTENSITY
                    )
                    t_start = (
                        poly_cumulative / total_duration if total_duration > 0 else 0
                    )
                    poly_cumulative += step.duration
                    t_end = (
                        poly_cumulative / total_duration if total_duration > 0 else 0
                    )
                    intensity = float(high) / 100.0
                    polyline.extend(
                        [
                            [round(t_start, 4), 0],
                            [round(t_start, 4), round(intensity, 4)],
                            [round(t_end, 4), round(intensity, 4)],
                            [round(t_end, 4), 0],
                        ]
                    )

            is_rep = block.repetitions > 1
            wire_blocks.append(
                {
                    "type": "repetition" if is_rep else "step",
                    "length": {"value": block.repetitions, "unit": "repetition"},
                    "steps": inner_steps,
                    "begin": begin,
                    "end": end,
                }
            )
            cumulative_seconds = end

        # Calculate NP-style IF and TSS
        weighted_sum = 0.0
        for block in workout.steps:
            for _ in range(block.repetitions):
                for step in block.steps:
                    low = (
                        step.zone.start
                        if step.zone.start is not None
                        else DEFAULT_LOW_INTENSITY
                    )
                    high = (
                        step.zone.end
                        if step.zone.end is not None
                        else DEFAULT_HIGH_INTENSITY
                    )
                    midpoint = (low + high) / 2.0
                    weighted_sum += step.duration * (midpoint**4)

        intensity_factor = 0.0
        tss = 0.0
        if total_duration > 0:
            intensity_factor = (weighted_sum / total_duration) ** 0.25 / 100.0
            tss = (total_duration * intensity_factor**2 * 100.0) / 3600.0

        intensity_metric = (
            "percentOfFtp"
            if workout.type in ["Bike", "Ride"]
            else "percentOfThresholdHr"
        )

        return {
            "wire": {
                "structure": wire_blocks,
                "polyline": polyline,
                "primaryLengthMetric": "duration",
                "primaryIntensityMetric": intensity_metric,
                "primaryIntensityTargetOrRange": "range",
            },
            "metrics": {
                "duration_hours": total_duration / 3600.0,
                "if": round(intensity_factor, 3),
                "tss": round(tss, 1),
            },
        }

    def get_workouts(
        self, start_date: str, end_date: str, include_zones: bool = True
    ) -> list[dict[str, Any]]:
        """Fetch normalized workouts between start_date and end_date inclusive."""
        token = self._get_access_token()
        athlete_id = self._get_athlete_id()
        url = (
            f"{BASE_URL}/fitness/v6/athletes/{athlete_id}/"
            f"workouts/{start_date}/{end_date}"
        )
        headers = {"Authorization": f"Bearer {token}"}

        def val_or_empty(val: Any) -> Any:
            return val if val is not None else ""

        logger.info(f"Fetching TP workouts from {start_date} to {end_date}")
        response = self._session.get(url, headers=headers, timeout=settings.API_TIMEOUT)
        self._check_auth_response(response, context="get_workouts")
        response.raise_for_status()
        workouts = response.json()
        if not isinstance(workouts, list):
            raise RuntimeError(
                f"Unexpected TP workouts response type: {type(workouts).__name__}"
            )

        records: list[dict[str, Any]] = []
        for w in workouts:
            if not isinstance(w, dict):
                continue
            workout_id = w.get("workoutId")
            if not workout_id:
                continue
            # Skip Day Notes (returned separately by get_day_notes)
            if w.get("workoutTypeValueId") == TP_DAY_NOTE_VALUE_ID:
                continue

            athlete_comments_list: list[str] = []
            coach_comments_list: list[str] = []
            for c in w.get("workoutComments") or []:
                try:
                    dt_created = parser.isoparse(c["dateCreated"])
                    dt_str = dt_created.strftime("%m/%d/%Y")
                    formatted = f" *{dt_str} {c['commenterName']}: {c['comment']}*"
                    if c.get("isCoach"):
                        coach_comments_list.append(formatted)
                    else:
                        athlete_comments_list.append(formatted)
                except Exception:
                    pass

            record: dict[str, Any] = {
                "workoutId": workout_id,
                "Title": val_or_empty(w.get("title")),
                "WorkoutType": TP_WORKOUT_TYPE_MAP.get(
                    w.get("workoutTypeValueId"), val_or_empty(w.get("userTags"))
                ),
                "WorkoutDescription": val_or_empty(w.get("description")),
                "PlannedDuration": val_or_empty(w.get("totalTimePlanned")),
                "PlannedDistanceInMeters": val_or_empty(w.get("distancePlanned")),
                "PlannedTSS": val_or_empty(w.get("tssPlanned")),
                "PlannedIF": val_or_empty(w.get("ifPlanned")),
                "PlannedElevation": val_or_empty(w.get("elevationGainPlanned")),
                "WorkoutDay": (w.get("workoutDay")[:10] if w.get("workoutDay") else ""),
                "CoachComments": "\n".join(coach_comments_list),
                "DistanceInMeters": val_or_empty(w.get("distance")),
                "PowerAverage": val_or_empty(w.get("powerAverage")),
                "PowerMax": val_or_empty(w.get("powerMaximum")),
                "Energy": val_or_empty(w.get("energy")),
                "AthleteComments": "\n".join(athlete_comments_list),
                "TimeTotalInHours": val_or_empty(w.get("totalTime")),
                "VelocityAverage": val_or_empty(w.get("velocityAverage")),
                "VelocityMax": val_or_empty(w.get("velocityMaximum")),
                "CadenceAverage": val_or_empty(w.get("cadenceAverage")),
                "CadenceMax": val_or_empty(w.get("cadenceMaximum")),
                "HeartRateAverage": val_or_empty(w.get("heartRateAverage")),
                "HeartRateMax": val_or_empty(w.get("heartRateMaximum")),
                "TorqueAverage": val_or_empty(w.get("torqueAverage")),
                "TorqueMax": val_or_empty(w.get("torqueMaximum")),
                "IF": val_or_empty(w.get("if")),
                "TSS": val_or_empty(w.get("tssActual")),
                "Rpe": val_or_empty(w.get("rpe")),
                "Feeling": val_or_empty(w.get("feeling")),
                "Elevation": val_or_empty(w.get("elevationGain")),
            }
            for i in range(1, 11):
                record[f"HRZone{i}Minutes"] = ""
                record[f"PWRZone{i}Minutes"] = ""

            total_time = w.get("totalTime")
            if include_zones and total_time and total_time > 0:
                self._populate_zone_analysis(token, athlete_id, workout_id, record)

            records.append(record)

        return records

    def _populate_zone_analysis(
        self,
        token: str,
        athlete_id: int,
        workout_id: str | int,
        record: dict[str, Any],
    ) -> None:
        """Fetch time-in-zone minutes from peakswaresb analysis endpoint."""
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        payload = {"workoutId": workout_id, "viewingPersonId": athlete_id}

        try:
            analysis_r = self._session.post(
                ANALYSIS_URL,
                headers=headers,
                json=payload,
                timeout=settings.API_TIMEOUT,
            )
            self._check_auth_response(analysis_r, context="workout analysis")
            analysis_r.raise_for_status()
            if analysis_r.status_code != 200:
                return

            analysis_data = analysis_r.json()
            if not isinstance(analysis_data, dict):
                return

            data_elements = analysis_data.get("dataElements")
            if not isinstance(data_elements, list):
                data_elements = []

            hr_element = next(
                (
                    de
                    for de in data_elements
                    if isinstance(de, dict) and de.get("identifier") == "HeartRate"
                ),
                None,
            )
            pwr_element = next(
                (
                    de
                    for de in data_elements
                    if isinstance(de, dict) and de.get("identifier") == "Power"
                ),
                None,
            )

            hr_zones = hr_element.get("zones") if hr_element else []
            pwr_zones = pwr_element.get("zones") if pwr_element else []
            if not isinstance(hr_zones, list):
                hr_zones = []
            if not isinstance(pwr_zones, list):
                pwr_zones = []

            data_points = analysis_data.get("data")
            if not isinstance(data_points, list):
                data_points = []

            hr_zone_seconds = [0.0] * 10
            pwr_zone_seconds = [0.0] * 10

            for i in range(1, len(data_points)):
                prev_pt = data_points[i - 1]
                curr_pt = data_points[i]
                if not isinstance(prev_pt, dict) or not isinstance(curr_pt, dict):
                    continue
                t_curr = curr_pt.get("time")
                t_prev = prev_pt.get("time")
                if t_curr is None or t_prev is None:
                    continue
                dt = t_curr - t_prev
                if dt <= 0:
                    continue

                self._accumulate_zone(
                    curr_pt.get("HeartRate"), hr_zones, hr_zone_seconds, dt
                )
                self._accumulate_zone(
                    curr_pt.get("Power"), pwr_zones, pwr_zone_seconds, dt
                )

            for idx in range(10):
                if idx < len(hr_zones):
                    record[f"HRZone{idx + 1}Minutes"] = round(hr_zone_seconds[idx] / 60)
                if idx < len(pwr_zones):
                    record[f"PWRZone{idx + 1}Minutes"] = round(
                        pwr_zone_seconds[idx] / 60
                    )
        except PlatformAuthError:
            raise
        except Exception as exc:
            logger.warning(f"No zone analysis for workout {workout_id}: {exc}")

    @staticmethod
    def _accumulate_zone(
        value: Any, zones: list[Any], buckets: list[float], dt: float
    ) -> None:
        if value is None:
            return
        for idx, z in enumerate(zones):
            if not isinstance(z, dict):
                continue
            z_min = z.get("min") if z.get("min") is not None else 0
            z_max = z.get("max") if z.get("max") is not None else 999
            if z_max == 0:
                z_max = 999
            if z_min <= value <= z_max:
                if idx < 10:
                    buckets[idx] += dt
                break

    def get_metrics(self, start_date: str, end_date: str) -> list[dict[str, Any]]:
        """Fetch normalized wellness/metrics data between start_date and end_date."""
        athlete_id = self._get_athlete_id()
        url = (
            f"{BASE_URL}/metrics/v3/athletes/{athlete_id}/"
            f"consolidatedtimedmetrics/{start_date}/{end_date}"
        )
        headers = self._auth_headers()

        label_map = {
            "Time in Deep Sleep": "Time In Deep Sleep",
            "Time in Light Sleep": "Time In Light Sleep",
            "Time in REM Sleep": "Time In REM Sleep",
        }

        logger.info(f"Fetching TP metrics from {start_date} to {end_date}")
        response = self._session.get(url, headers=headers, timeout=settings.API_TIMEOUT)
        self._check_auth_response(response, context="get_metrics")
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, list):
            raise RuntimeError(
                f"Unexpected TP metrics response type: {type(data).__name__}"
            )

        records: list[dict[str, Any]] = []
        for day in data:
            if not isinstance(day, dict):
                continue
            day_ts = day.get("timeStamp")
            if not day_ts:
                continue

            for detail in day.get("details") or []:
                if not isinstance(detail, dict):
                    continue
                label = label_map.get(detail.get("label", ""), detail.get("label", ""))
                val = detail.get("value")
                val_str = self._format_metric_value(label, val)
                detail_ts = detail.get("time") or day_ts
                records.append(
                    {
                        "Timestamp": detail_ts.replace("T", " "),
                        "Type": label,
                        "Value": val_str,
                    }
                )
        return records

    @staticmethod
    def _format_metric_value(label: str, val: Any) -> str:
        if isinstance(val, list):
            parts = []
            names = ("Min", "Max", "Avg")
            for idx, name in enumerate(names):
                if idx < len(val) and val[idx] is not None:
                    item = (
                        int(val[idx])
                        if isinstance(val[idx], (int, float))
                        else val[idx]
                    )
                    parts.append(f"{name} : {item}")
            return " / ".join(parts)
        if isinstance(val, (int, float)):
            if isinstance(val, float) and label == "Sleep Hours":
                return str(round(val, 2))
            if isinstance(val, float) and val.is_integer():
                return str(int(val))
            return str(val)
        if val is not None:
            return str(val)
        return ""

    def get_day_notes(
        self, start_date: str, end_date: Optional[str] = None
    ) -> list[dict[str, Any]]:
        """Fetch Day Notes (workoutTypeValueId == 100) for a date or date range."""
        if end_date is None:
            end_date = start_date

        athlete_id = self._get_athlete_id()
        url = (
            f"{BASE_URL}/fitness/v6/athletes/{athlete_id}/"
            f"workouts/{start_date}/{end_date}"
        )
        headers = self._auth_headers()

        logger.info(f"Fetching TP Day Notes from {start_date} to {end_date}")
        response = self._session.get(url, headers=headers, timeout=settings.API_TIMEOUT)
        self._check_auth_response(response, context="get_day_notes")
        response.raise_for_status()
        items = response.json()
        if not isinstance(items, list):
            raise RuntimeError(
                f"Unexpected TP day_notes response type: {type(items).__name__}"
            )

        notes: list[dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            if item.get("workoutTypeValueId") == TP_DAY_NOTE_VALUE_ID:
                notes.append(
                    {
                        "note_id": item.get("workoutId"),
                        "date": str(item.get("workoutDay") or "")[:10],
                        "title": item.get("title", ""),
                        "description": item.get("description", ""),
                        "comments": item.get("workoutComments", []),
                        "raw_data": item,
                    }
                )
        return notes

    def upsert_day_note(
        self,
        date_str: str,
        title: str,
        description: str = "",
        existing_note_id: str | int | None = None,
    ) -> dict[str, Any]:
        """Update existing Day Note (matching ID or title prefix) or create new one."""
        day_only = date_str[:10]
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", day_only):
            raise ValueError(f"Invalid date_str '{date_str}'; expected YYYY-MM-DD.")

        athlete_id = self._get_athlete_id()
        headers = self._auth_headers(json_content=True)

        target_id = existing_note_id
        if target_id is None:
            existing_notes = self.get_day_notes(day_only, day_only)
            desired_prefix = _note_prefix(title)
            for note in existing_notes:
                existing_title = str(note.get("title") or "")
                existing_prefix = _note_prefix(existing_title)
                if existing_title.strip().lower() == title.strip().lower() or (
                    desired_prefix
                    and existing_prefix
                    and (
                        existing_title.strip().lower().startswith(desired_prefix)
                        or existing_prefix == desired_prefix
                    )
                ):
                    target_id = note.get("note_id")
                    break

        payload: dict[str, Any] = {
            "athleteId": athlete_id,
            "workoutDay": f"{day_only}T00:00:00",
            "title": title,
            "description": description,
            "workoutTypeFamilyId": TP_DAY_NOTE_FAMILY_ID,
            "workoutTypeValueId": TP_DAY_NOTE_VALUE_ID,
        }

        try:
            if target_id is not None:
                payload["workoutId"] = (
                    int(target_id) if str(target_id).isdigit() else target_id
                )
                url = (
                    f"{BASE_URL}/fitness/v6/athletes/{athlete_id}/workouts/{target_id}"
                )
                logger.info(f"Updating TP Day Note {target_id} on {day_only}")
                response = requests.put(
                    url, headers=headers, json=payload, timeout=settings.API_TIMEOUT
                )
                self._check_auth_response(response, context="upsert_day_note PUT")
                response.raise_for_status()
                return {
                    "success": True,
                    "action": "updated",
                    "note_id": target_id,
                    "date": day_only,
                }

            url = f"{BASE_URL}/fitness/v6/athletes/{athlete_id}/workouts"
            logger.info(f"Creating TP Day Note '{title}' on {day_only}")
            response = requests.post(
                url, headers=headers, json=payload, timeout=settings.API_TIMEOUT
            )
            self._check_auth_response(response, context="upsert_day_note POST")
            response.raise_for_status()
            data = response.json() if response.text else {}
            note_id = data.get("workoutId")
            return {
                "success": True,
                "action": "created",
                "note_id": note_id,
                "date": day_only,
            }
        except PlatformAuthError:
            raise
        except Exception as exc:
            logger.error(f"TP upsert_day_note error: {exc}")
            return {
                "success": False,
                "note_id": target_id,
                "date": day_only,
                "error": str(exc),
            }
