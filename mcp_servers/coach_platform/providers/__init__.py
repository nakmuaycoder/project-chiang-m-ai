"""Sport platform provider abstractions and implementations."""

from coach_platform.providers.base import ISportPlatform, PlatformAuthError
from coach_platform.providers.trainingpeaks import TrainingPeaksClient

__all__ = ["ISportPlatform", "PlatformAuthError", "TrainingPeaksClient"]
