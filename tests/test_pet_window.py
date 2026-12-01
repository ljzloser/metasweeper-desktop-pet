from __future__ import annotations

import time

from PySide6.QtCore import Qt

from desktop_pet.model import PetMood, PetSettings, PetStateStore
from desktop_pet.pet_window import PetWindow


def _settings(**overrides) -> PetSettings:
    values = {"speech_bubble": False, "idle_sleep_minutes": 0}
    values.update(overrides)
    return PetSettings(**values)


def test_window_defaults_and_scaling(qapp, tmp_path):
    pet = PetWindow(tmp_path / "state.json", _settings())
    try:
        assert pet.mood is PetMood.IDLE
        assert pet.width() == 188
        pet.apply_settings(_settings(scale=1.5))
        assert pet.width() == 282
    finally:
        pet.close_pet()


def test_mood_returns_to_idle_after_duration(qapp, tmp_path):
    pet = PetWindow(tmp_path / "state.json", _settings())
    try:
        pet.set_mood(PetMood.WIN, duration_ms=1)
        time.sleep(0.05)
        pet._tick()
        assert pet.mood is PetMood.IDLE
    finally:
        pet.close_pet()


def test_repeated_status_keeps_timed_reaction(qapp, tmp_path):
    pet = PetWindow(tmp_path / "state.json", _settings())
    try:
        pet.set_mood(PetMood.WIN, duration_ms=5000)
        deadline = pet._mood_until
        pet.set_mood(PetMood.WIN)
        assert pet._mood_until == deadline
    finally:
        pet.close_pet()


def test_poke_wakes_sleeping_pet(qapp, tmp_path):
    pet = PetWindow(tmp_path / "state.json", _settings())
    try:
        pet.set_mood(PetMood.SLEEP)
        pet.poke()
        assert pet.mood is PetMood.IDLE
    finally:
        pet.close_pet()


def test_speech_bubble_disabled_creates_no_window(qapp, tmp_path):
    pet = PetWindow(tmp_path / "state.json", _settings(speech_bubble=False))
    try:
        pet.say("hello")
        assert pet._bubble is None
    finally:
        pet.close_pet()


def test_click_through_sets_window_flag(qapp, tmp_path):
    pet = PetWindow(tmp_path / "state.json", _settings())
    try:
        pet.apply_settings(_settings(click_through=True))
        assert pet.windowFlags() & Qt.WindowType.WindowTransparentForInput
    finally:
        pet.close_pet()


def test_position_is_persisted(qapp, tmp_path):
    path = tmp_path / "state.json"
    pet = PetWindow(path, _settings())
    pet.move(123, 45)
    pet._save_state()
    pet.close_pet()

    state = PetStateStore(path).load()
    assert (state.x, state.y) == (123, 45)


def test_paused_stops_timer(qapp, tmp_path):
    pet = PetWindow(tmp_path / "state.json", _settings())
    try:
        assert pet._timer.isActive()
        pet.set_paused(True)
        assert not pet._timer.isActive()
        pet.set_paused(False)
        assert pet._timer.isActive()
    finally:
        pet.close_pet()
