"""Scheduled activity in the producer's local time. Intervals include their start only."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

Scene = Literal["stage", "home", "sport", "school", "cold", "beach", "casual"]


@dataclass(frozen=True)
class Activity:
    job_id: str
    name: str
    location: str | None
    scene: Scene | None
    start: datetime
    end: datetime


@dataclass(frozen=True)
class ActivityWindow:
    current: Activity | None = None
    next_change: datetime | None = None
