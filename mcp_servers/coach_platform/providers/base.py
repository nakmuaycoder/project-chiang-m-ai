"""Abstract sport platform interface for multi-provider extensibility."""

from abc import ABC, abstractmethod
from typing import Any

from coach_platform.models import WorkoutUnion


class PlatformAuthError(RuntimeError):
    """Raised explicitly when platform authentication fails (HTTP 401/403)."""


class ISportPlatform(ABC):
    """Abstract interface for training platforms (TrainingPeaks, Intervals.icu, ...)."""

    @abstractmethod
    def get_workouts(self, start_date: str, end_date: str) -> list[dict[str, Any]]:
        """Fetch normalized workouts between start_date and end_date (inclusive)."""

    @abstractmethod
    def get_metrics(self, start_date: str, end_date: str) -> list[dict[str, Any]]:
        """Fetch normalized wellness/metrics between start_date and end_date."""

    @abstractmethod
    def get_day_notes(
        self, start_date: str, end_date: str | None = None
    ) -> list[dict[str, Any]]:
        """Fetch day notes for a date or date range."""

    @abstractmethod
    def create_workout(self, workout: WorkoutUnion) -> dict[str, Any]:
        """Create a new planned workout on the platform."""

    @abstractmethod
    def update_workout(
        self, workout_id: str | int, workout: WorkoutUnion
    ) -> dict[str, Any]:
        """Update an existing mutable planned workout on the platform."""

    @abstractmethod
    def delete_workout(self, workout_id: str | int) -> dict[str, Any]:
        """Delete a mutable planned workout from the platform."""

    @abstractmethod
    def upsert_day_note(
        self,
        date_str: str,
        title: str,
        description: str = "",
        existing_note_id: str | int | None = None,
    ) -> dict[str, Any]:
        """Create or update a Day Note on the platform."""
