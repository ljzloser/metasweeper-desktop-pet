from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize

from desktop_pet.model import (
    PetMood,
    PetSettings,
    PetState,
    PetStateStore,
    clamp_position,
    default_position,
    format_seconds,
    mood_for_finished_state,
    mood_for_game_status,
)


def test_game_status_mapping():
    assert mood_for_game_status(3) is PetMood.PLAYING
    assert mood_for_game_status(4) is PetMood.PLAYING
    assert mood_for_game_status(6) is PetMood.WIN
    assert mood_for_game_status(8) is PetMood.WIN
    assert mood_for_game_status(5) is PetMood.LOSE
    assert mood_for_game_status(7) is PetMood.LOSE
    for status in (0, 1, 2, 9, 10):
        assert mood_for_game_status(status) is PetMood.IDLE


def test_finished_state_mapping():
    assert mood_for_finished_state(6) is PetMood.WIN
    assert mood_for_finished_state(8) is PetMood.WIN
    assert mood_for_finished_state(5) is PetMood.LOSE
    assert mood_for_finished_state(7) is PetMood.LOSE
    assert mood_for_finished_state(0) is PetMood.IDLE


def test_format_seconds():
    assert format_seconds(12.34) == "12.34"
    assert format_seconds(75.5) == "1:15.50"
    assert format_seconds(-3) == "0.00"


def test_state_store_roundtrip(tmp_path):
    path = tmp_path / "state.json"
    store = PetStateStore(path)
    store.save(PetState(x=120, y=340, screen="DISPLAY1"))
    assert store.load() == PetState(x=120, y=340, screen="DISPLAY1")


def test_state_store_tolerates_corrupt_file(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("{not json", encoding="utf-8")
    assert PetStateStore(path).load() == PetState()


def test_clamp_position_keeps_window_visible():
    area = QRect(0, 0, 1000, 800)
    size = QSize(100, 100)
    assert clamp_position(QPoint(-50, 2000), size, area) == QPoint(0, 700)
    assert clamp_position(QPoint(500, 400), size, area) == QPoint(500, 400)


def test_clamp_position_handles_oversized_window():
    area = QRect(0, 0, 100, 100)
    size = QSize(200, 200)
    assert clamp_position(QPoint(30, 30), size, area) == QPoint(0, 0)


def test_default_position_uses_bottom_right_margin():
    area = QRect(0, 0, 1000, 800)
    size = QSize(100, 100)
    assert default_position(size, area, margin=40) == QPoint(860, 660)


def test_default_settings():
    settings = PetSettings()
    assert settings.scale == 1.0
    assert settings.speech_bubble is True
    assert settings.animation_fps == 20
