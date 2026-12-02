"""Pure model helpers for the desktop pet.

This module deliberately avoids plugin/manager imports so the logic can be
tested without starting the host application.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from PySide6.QtCore import QPoint, QRect, QSize


class PetMood(StrEnum):
    IDLE = "idle"
    PLAYING = "playing"
    WIN = "win"
    LOSE = "lose"
    SLEEP = "sleep"


def mood_for_game_status(status: int) -> PetMood:
    """Map actual GAME_EVENT_STATE_MAP wire codes, not GameBoardState."""
    if status == 2:
        return PetMood.PLAYING
    if status == 3:
        return PetMood.WIN
    if status == 4:
        return PetMood.LOSE
    return PetMood.IDLE


def mood_for_finished_state(state: int) -> PetMood:
    """Map ``GameFinishedEvent.game_state`` to a pet mood."""
    if state in (6, 8):
        return PetMood.WIN
    if state in (5, 7):
        return PetMood.LOSE
    return PetMood.IDLE


def format_seconds(seconds: float) -> str:
    """Format a game time for the speech bubble."""
    value = max(0.0, float(seconds))
    if value < 60.0:
        return f"{value:.2f}"
    minutes, rest = divmod(value, 60.0)
    return f"{int(minutes)}:{rest:05.2f}"


@dataclass(frozen=True)
class PetSettings:
    """Immutable snapshot handed from the plugin thread to the GUI thread."""

    scale: float = 1.0
    opacity: float = 1.0
    always_on_top: bool = True
    click_through: bool = False
    game_reactions: bool = True
    speech_bubble: bool = True
    animation_fps: int = 20
    idle_sleep_minutes: int = 5
    show_on_start: bool = True
    mouse_reactions: bool = True
    metric_reactions: bool = True
    show_metrics: bool = True
    quiet_mode: bool = False
    reduced_motion: bool = False
    poll_interval_ms: int = 1000


@dataclass
class PetState:
    x: int | None = None
    y: int | None = None
    screen: str = ""


class PetStateStore:
    """Small JSON store for window position.

    Corrupt or unreadable state must never prevent the pet from appearing, so
    ``load`` always falls back to a default state.
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def load(self) -> PetState:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return PetState()
        if not isinstance(data, dict):
            return PetState()
        x = data.get("x")
        y = data.get("y")
        screen = data.get("screen", "")
        return PetState(
            x=x if isinstance(x, int) else None,
            y=y if isinstance(y, int) else None,
            screen=screen if isinstance(screen, str) else "",
        )

    def save(self, state: PetState) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"x": state.x, "y": state.y, "screen": state.screen}
        temp = self.path.with_name(self.path.name + ".tmp")
        temp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(temp, self.path)


def clamp_position(pos: QPoint, size: QSize, area: QRect) -> QPoint:
    """Keep a window fully inside ``area`` when possible."""
    max_x = max(area.left(), area.right() - size.width() + 1)
    max_y = max(area.top(), area.bottom() - size.height() + 1)
    return QPoint(
        min(max(pos.x(), area.left()), max_x),
        min(max(pos.y(), area.top()), max_y),
    )


def default_position(
    size: QSize,
    area: QRect,
    margin: int = 40,
) -> QPoint:
    """Bottom-right corner, inset by ``margin``."""
    return clamp_position(
        QPoint(
            area.right() - size.width() + 1 - margin,
            area.bottom() - size.height() + 1 - margin,
        ),
        size,
        area,
    )
