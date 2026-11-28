"""Countdown bands for the bus arrival board."""

import os
import re
from dataclasses import dataclass, fields


@dataclass(frozen=True)
class CountdownStyle:
    red_max_minutes: int = 2
    yellow_max_minutes: int = 4
    blue_max_minutes: int = 7
    countdown_red_bg: str = "#FF4C4C"
    countdown_yellow_bg: str = "#FFD54F"
    countdown_blue_bg: str = "#79C9FF"
    countdown_green_bg: str = "#78D99A"
    countdown_ink: str = "#111827"
    single_deck_ink: str = "#142B60"
    double_deck_ink: str = "#12442D"

    def __post_init__(self):
        if not 0 <= self.red_max_minutes < self.yellow_max_minutes < self.blue_max_minutes:
            raise ValueError("Expected 0 <= RED_MAX_MINUTES < YELLOW_MAX_MINUTES < BLUE_MAX_MINUTES")
        invalid_colors = [
            field.name.upper() for field in fields(self)
            if field.type is str and not re.fullmatch(r"#[0-9a-fA-F]{6}", getattr(self, field.name))
        ]
        if invalid_colors:
            raise ValueError("Expected #RRGGBB for " + ", ".join(invalid_colors))

    @classmethod
    def from_env(cls):
        """Read optional overrides after the application has loaded its .env file."""
        overrides = {}
        for field in fields(cls):
            name = field.name.upper()
            raw = os.getenv(name)
            if raw is None:
                continue
            value = raw.strip()
            if field.type is int:
                try:
                    value = int(value)
                except ValueError:
                    raise ValueError(f"{name} must be a whole number of minutes") from None
            overrides[field.name] = value
        return cls(**overrides)

    def colors(self, minutes, bus_type):
        if minutes <= self.red_max_minutes:
            return self.countdown_red_bg, self.countdown_ink
        if minutes <= self.yellow_max_minutes:
            return self.countdown_yellow_bg, self.countdown_ink
        background = self.countdown_blue_bg if minutes <= self.blue_max_minutes else self.countdown_green_bg
        ink = {"SD": self.single_deck_ink, "DD": self.double_deck_ink}.get(bus_type, self.countdown_ink)
        return background, ink
