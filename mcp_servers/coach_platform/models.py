"""Pydantic workout models, zone definitions, and validation helpers."""

import re
import warnings
from enum import Enum
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import (
    BaseModel,
    Field,
    PrivateAttr,
    TypeAdapter,
    field_validator,
    model_validator,
)


class ZoneDefinition(BaseModel):
    """Lower and upper bounds of a training zone."""

    name: str
    start: int
    end: int


class SportZone(Enum):
    """Base Enum class handling zone lookups."""

    @classmethod
    def get_zone(cls, value: str) -> Optional[ZoneDefinition]:
        """Return the ZoneDefinition associated with the Enum member name."""
        try:
            member = cls[value]
            return member.value
        except KeyError:
            return None


class CyclingPowerZone(SportZone):
    """Coggan Power Zones (% FTP)."""

    Z1 = ZoneDefinition(name="Active Recovery", start=0, end=55)
    Z2 = ZoneDefinition(name="Endurance", start=56, end=75)
    Z3 = ZoneDefinition(name="Tempo", start=76, end=90)
    Z4 = ZoneDefinition(name="Threshold", start=91, end=105)
    Z5 = ZoneDefinition(name="VO2 Max", start=106, end=120)
    Z6 = ZoneDefinition(name="Anaerobic", start=121, end=150)
    Z7 = ZoneDefinition(name="Neuromuscular", start=151, end=1000)


class RunningHRZone(SportZone):
    """Running Heart Rate Zones (% LTHR / Max HR)."""

    Z1 = ZoneDefinition(name="Recovery", start=0, end=84)
    Z2 = ZoneDefinition(name="Aerobic", start=85, end=89)
    Z3 = ZoneDefinition(name="Tempo", start=90, end=94)
    Z4 = ZoneDefinition(name="Sub Threshold", start=95, end=99)
    Z5 = ZoneDefinition(name="Super Threshold", start=100, end=102)
    Z6 = ZoneDefinition(name="Aerobic Capacity", start=103, end=105)
    Z7 = ZoneDefinition(name="Anaerobic", start=106, end=1000)


class WorkoutType(str, Enum):
    """Supported sport types for workouts."""

    RUN = "Run"
    BIKE = "Bike"
    SWIM = "Swim"
    OTHER = "Other"


class Zone(BaseModel):
    """Intensity parser normalizing raw strings (e.g., 'Z2', '70-80% HR')."""

    z: str = Field(..., description="Raw intensity string")

    _start: Optional[int] = PrivateAttr(default=None)
    _end: Optional[int] = PrivateAttr(default=None)
    _unit: str = PrivateAttr(default="")  # "LTHR" or ""

    @model_validator(mode="after")
    def parse_content(self):
        """Parse raw string `z` to extract unit, start, and end bounds."""
        raw = self.z.strip().upper()

        if "HR" in raw:
            self._unit = "LTHR"
            raw = raw.replace("HR", "").strip()
        else:
            self._unit = ""

        if raw.startswith("Z"):
            match = re.match(r"(Z\d+)", raw)
            if match:
                zone_key = match.group(1)
                if self._unit == "LTHR":
                    definition = RunningHRZone.get_zone(zone_key)
                else:
                    definition = CyclingPowerZone.get_zone(zone_key)
                if definition:
                    self._start = definition.start
                    self._end = definition.end
                return self

        raw_nums = raw.replace("%", "").strip()
        numbers = [int(n) for n in re.findall(r"\d+", raw_nums)]

        if len(numbers) >= 2:
            self._start = min(numbers)
            self._end = max(numbers)
        elif len(numbers) == 1:
            val = numbers[0]
            self._start = val - 2
            self._end = val + 2

        return self

    def to_value(self) -> str:
        """Format zone as a percentage range string."""
        unit_str = f" {self._unit}" if self._unit else ""
        if self._start is not None and self._end is not None:
            return f"{self._start}%{unit_str} - {self._end}%{unit_str}"
        return self.z

    @property
    def start(self) -> Optional[int]:
        return self._start

    @property
    def end(self) -> Optional[int]:
        return self._end

    @property
    def unit(self) -> str:
        return self._unit


class Step(BaseModel):
    """A single atomic interval in a structured workout."""

    duration: int
    zone: Zone
    cadence: str | None = None
    description: str | None = None

    @field_validator("duration", mode="before")
    @classmethod
    def parse_duration(cls, v: Union[str, int]) -> int:
        if isinstance(v, int):
            if v <= 0:
                raise ValueError(f"Duration must be positive: {v}")
            return v

        v_clean = v.strip().lower()
        if v_clean.isdigit():
            total = int(v_clean)
            if total <= 0:
                raise ValueError(f"Duration must be positive: '{v}'")
            return total

        pattern = re.compile(
            r"(?:(?P<h>\d+)\s*h)?\s*(?:(?P<m>\d+)\s*m)?\s*(?:(?P<s>\d+)\s*s)?"
        )
        match = pattern.match(v_clean)
        if not match or not any(match.groupdict().values()):
            pattern_lazy = re.compile(r"^(?P<h>\d+)\s*h\s*(?P<m>\d+)$")
            match = pattern_lazy.match(v_clean)

        if match:
            parts = match.groupdict()
            h = int(parts.get("h") or 0)
            m = int(parts.get("m") or 0)
            s = int(parts.get("s") or 0)
            total = (h * 3600) + (m * 60) + s
            if total > 0:
                return total

        raise ValueError(f"Invalid duration format: '{v}'")


class Steps(BaseModel):
    """A repeatable block of steps (e.g., 10x 30s on / 30s off)."""

    steps: List[Step]
    repetitions: int = 1

    @property
    def duration(self) -> int:
        """Total duration of this block in seconds."""
        return sum(s.duration for s in self.steps) * self.repetitions


class BaseWorkout(BaseModel):
    """Shared base model for structured endurance workouts."""

    name: str
    start_date_local: Optional[str] = None
    category: str = "WORKOUT"
    description: str
    steps: List[Steps]
    color: Optional[str] = None
    workout_id: Optional[Union[int, str]] = None
    distance_planned: Optional[float] = None
    elevation_gain_planned: Optional[float] = None
    original_workout: Optional[Dict] = Field(
        default=None,
        description="The original macro-plan workout before adaptation",
    )

    @property
    def moving_time(self) -> int:
        return sum(block.duration for block in self.steps)


class RunWorkout(BaseWorkout):
    """Structured running / trail workout (enforces LTHR zones)."""

    type: Literal["Run"] = "Run"

    @model_validator(mode="after")
    def enforce_lthr_zones(self):
        """Force LTHR zone lookup for running workouts."""
        for block in self.steps:
            for step in block.steps:
                z = step.zone
                if z._unit in ["", "HR"]:
                    z._unit = "LTHR"
                    raw_key = z.z.strip().upper().replace("HR", "").strip()
                    if raw_key.startswith("Z"):
                        match = re.match(r"(Z\d+)", raw_key)
                        if match:
                            definition = RunningHRZone.get_zone(match.group(1))
                            if definition:
                                z._start = definition.start
                                z._end = definition.end
        return self

    def to_intervals_description(self) -> str:
        lines = [f"Description: {self.description}\n"]
        for block in self.steps:
            if block.repetitions > 1:
                lines.append(f"{block.repetitions}x")
            for step in block.steps:
                line = f"- {step.duration}s {step.zone.to_value()}"
                if step.description:
                    line += f" {step.description}"
                lines.append(line)
            lines.append("")
        return "\n".join(lines)


class RideWorkout(BaseWorkout):
    """Structured cycling workout (uses % FTP zones)."""

    type: Literal["Ride", "Bike"] = "Ride"

    def to_intervals_description(self) -> str:
        lines = [f"Description: {self.description}\n"]
        for block in self.steps:
            if block.repetitions > 1:
                lines.append(f"{block.repetitions}x")
            for step in block.steps:
                lines.append(
                    f"- {step.duration}s {step.zone.to_value()}"
                    + f" {step.description or ''}"
                )
                if step.cadence:
                    lines[-1] += f" rpm={step.cadence}"
            lines.append("")
        return "\n".join(lines)


class StrengthExercise(BaseModel):
    """A single strength exercise."""

    name: str
    sets: int
    reps: str
    weight: Optional[str] = None
    rest: Optional[str] = None
    notes: Optional[str] = None


class StrengthBlock(BaseModel):
    """A block of exercises (e.g., superset, circuit)."""

    name: Optional[str] = None
    exercises: List[StrengthExercise]
    repetitions: int = 1


class StrengthWorkout(BaseModel):
    """[DEPRECATED] Legacy plain-text strength workout model.

    Use Peaksware Strength v2 (`upsert_strength_workout` /
    `TrainingPeaksStrengthClient`) instead, which tracks structured exercises,
    sets, reps, weights, and compliance.
    """

    name: str
    start_date_local: Optional[str] = None
    description: str
    type: Literal["WeightTraining", "Strength"] = "WeightTraining"
    blocks: List[StrengthBlock]
    estimated_duration: Optional[int] = None  # seconds
    color: Optional[str] = None
    category: str = "WORKOUT"
    workout_id: Optional[Union[int, str]] = None
    original_workout: Optional[Dict] = Field(
        default=None,
        description="The original macro-plan workout before adaptation",
    )

    @model_validator(mode="after")
    def _warn_deprecated(self):
        warnings.warn(
            "Legacy StrengthWorkout (v1 plain-text) is deprecated; "
            "use Strength v2 (`upsert_strength_workout`) instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        return self

    def to_intervals_description(self) -> str:
        """Convert to readable plain-text format."""
        lines: list[str] = []
        for block in self.blocks:
            if block.name:
                lines.append(f"━━━ {block.name.upper()} ━━━")
                lines.append("")
            if block.repetitions > 1:
                lines.append(f"🔄 {block.repetitions} Rounds")
                lines.append("")
            for exercise in block.exercises:
                lines.append(f"• {exercise.name}")
                details = [f"{exercise.sets} sets × {exercise.reps} reps"]
                if exercise.weight:
                    details.append(f"Weight: {exercise.weight}")
                if exercise.rest:
                    details.append(f"Rest: {exercise.rest}")
                lines.append(f"  {' | '.join(details)}")
                if exercise.notes:
                    lines.append(f"  💡 {exercise.notes}")
                lines.append("")
            lines.append("")
        return "\n".join(lines).strip()


WorkoutUnion = Annotated[
    Union[RunWorkout, RideWorkout, StrengthWorkout],
    Field(discriminator="type"),
]

_workout_adapter = TypeAdapter(WorkoutUnion)


def Workout(**data) -> WorkoutUnion:
    """Validate and instantiate the appropriate workout subclass."""
    if "type" not in data:
        text_to_search = (
            str(data.get("name", "")).lower()
            + " "
            + str(data.get("description", "")).lower()
        )
        if re.search(r"\b(musculation|strength|weight|renfo|core)\b", text_to_search):
            data["type"] = "WeightTraining"
        elif re.search(
            r"\b(v[eé]lo|ride|bike|cyclisme|home trainer)\b", text_to_search
        ):
            data["type"] = "Ride"
        elif re.search(r"\b(trail|cap|course|run|footing|jogging)\b", text_to_search):
            data["type"] = "Run"
        else:
            data["type"] = "Run"

    return _workout_adapter.validate_python(data)
