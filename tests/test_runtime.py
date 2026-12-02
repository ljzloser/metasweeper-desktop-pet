from __future__ import annotations

from dataclasses import replace

import pytest
from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtGui import QColor, QImage, QPainter

from desktop_pet.behavior import MetricRules
from desktop_pet.model import PetSettings
from desktop_pet.packs import Animation, SpriteSheet, bundled_packs
from desktop_pet.pet_window import PetWindow


@pytest.fixture
def pet(qapp, tmp_path):
    window = PetWindow(
        tmp_path / "state.json",
        PetSettings(speech_bubble=False, idle_sleep_minutes=0, show_metrics=False, reduced_motion=True),
        bundled_packs()[0],
    )
    yield window
    window.close_pet()


def test_switch_pack_preserves_position_and_replaces_behavior(pet):
    pet.move(100, 100)
    pet.handle_event("game.playing")
    pet._frame(pet.pack.animations["idle"].frames[0])
    replacement = next(pack for pack in bundled_packs() if pack.id != pet.pack.id)
    pet.set_pack(replacement)
    assert pet.pos() == QPoint(100, 100)
    assert pet.size() == QSize(*replacement.canvas)
    assert pet.windowTitle() == replacement.name
    assert pet._animation == "idle"
    assert pet._engine.base == "idle"
    assert pet._cache == {}


def test_switch_to_different_canvas_resizes_without_repositioning(pet):
    pet.move(100, 100)
    replacement = replace(pet.pack, canvas=(240, 160))
    pet.set_pack(replacement)
    assert pet.pos() == QPoint(100, 100)
    assert pet.size() == QSize(240, 160)


def test_hidden_window_never_runs_animation_timer_after_settings_or_resume(pet):
    assert not pet.isVisible()
    assert not pet._timer.isActive()
    pet.show_pet()
    assert pet._timer.isActive()
    pet.hide_pet()
    assert not pet._timer.isActive()
    pet.apply_settings(replace(pet._settings, scale=1.3, animation_fps=30))
    pet.set_paused(True)
    pet.set_paused(False)
    assert not pet.isVisible()
    assert not pet._timer.isActive()
    pet.show_pet()
    assert pet._timer.isActive()
    assert pet._timer.interval() == 33


def test_visible_settings_preserve_visibility_flags_and_timer(pet):
    pet.show_pet()
    pet.apply_settings(replace(pet._settings, click_through=True, always_on_top=False, animation_fps=25))
    assert pet.isVisible()
    assert pet.windowFlags() & Qt.WindowType.WindowTransparentForInput
    assert not pet.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    assert pet.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
    assert pet.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert pet._timer.interval() == 40
    assert pet._timer.isActive()
    pet.apply_settings(replace(pet._settings, click_through=False, always_on_top=True))
    assert not pet.windowFlags() & Qt.WindowType.WindowTransparentForInput
    assert pet.windowFlags() & Qt.WindowType.WindowStaysOnTopHint


def test_win_outranks_mouse_and_returns_to_idle(pet, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr("desktop_pet.pet_window.time.monotonic", lambda: clock[0])
    pet.handle_event("game.playing")
    pet.handle_event("game.win")
    assert pet._animation == "win"
    pet.handle_event("pointer.left")
    assert pet._animation == "win"
    assert pet._engine.base == "idle"
    clock[0] += 7
    pet._tick()
    assert pet._animation == "idle"


@pytest.mark.parametrize("event", ["game.playing", "game.study", "game.replay", "game.win", "game.lose"])
def test_disabled_game_reactions_cannot_change_animation_or_base(pet, event):
    pet.apply_settings(replace(pet._settings, game_reactions=False))
    pet.handle_event(event)
    pet._tick()
    assert pet._engine.base == "idle"
    assert pet._animation == "idle"


@pytest.mark.parametrize("event,animation", [("pointer.left", "playing"), ("pointer.right", "playing"), ("pointer.chord", "poke")])
def test_bundled_mouse_trigger_names_are_runtime_names(pet, event, animation):
    pet.handle_event(event)
    assert pet._animation == animation


def test_disabled_mouse_reactions_leave_animation_and_activity_unchanged(pet):
    pet.apply_settings(replace(pet._settings, mouse_reactions=False))
    previous_activity = pet._last_activity
    pet.handle_event("pointer.left")
    assert pet._animation == "idle"
    assert pet._last_activity == previous_activity


def test_metric_phase_and_once_per_round_handled_by_window(pet):
    replacement = replace(
        pet.pack,
        reactions={"milestone.test": {"animation": "win", "duration": 2, "cooldown": 0}},
        metric_rules=[{"metric": "progress", "threshold": .5, "phase": "replay", "event": "milestone.test"}],
    )
    pet.set_pack(replacement)
    pet.handle_event("metrics.updated", {"phase": "live", "progress": .8})
    assert pet._animation == "idle"
    pet.handle_event("metrics.updated", {"phase": "replay", "progress": .8})
    assert pet._animation == "win"
    pet.set_animation("idle")
    pet.handle_event("metrics.updated", {"phase": "replay", "progress": .9})
    assert pet._animation == "idle"
    pet.handle_event("round.reset")
    pet.handle_event("metrics.updated", {"phase": "replay", "progress": .9})
    assert pet._animation == "win"


@pytest.mark.parametrize("operator,value,expected", [(">", 1, False), (">=", 1, True), ("<", 1, False), ("<=", 1, True)])
def test_metric_comparison_boundaries(operator, value, expected):
    rules = MetricRules([{"metric": "game_time", "operator": operator, "threshold": 1, "event": "test"}])
    assert bool(rules.update({"phase": "live", "game_time": value})) is expected


@pytest.mark.parametrize("phase", ["live", "finished", "replay"])
def test_any_phase_metric_rule(phase):
    rules = MetricRules([{"metric": "game_time", "threshold": 1, "phase": "any", "event": "test"}])
    assert rules.update({"phase": phase, "game_time": 2}) == ["test"]


@pytest.mark.parametrize("value", [None, True, "10", float("nan"), float("inf")])
def test_invalid_metric_values_never_trigger(value):
    rules = MetricRules([{"metric": "game_time", "threshold": 1, "event": "test"}])
    assert rules.update({"phase": "live", "game_time": value}) == []


def test_svg_render_and_cache_invalidation_on_scale(pet):
    path = pet.pack.animations["idle"].frames[0]
    pixmap = pet._frame(path)
    assert not pixmap.isNull()
    assert pixmap.size() == pet.size() * 2
    assert pixmap.toImage().pixelColor(pixmap.width() // 2, pixmap.height() // 2).alpha() > 0
    assert pet._frame(path).cacheKey() == pixmap.cacheKey()
    pet.apply_settings(replace(pet._settings, scale=1.5))
    assert not pet._cache
    resized = pet._frame(path)
    assert resized.size() == pet.size() * 2
    assert resized.cacheKey() != pixmap.cacheKey()


def test_frame_cache_is_bounded(pet, tmp_path):
    source = pet.pack.animations["idle"].frames[0].read_text(encoding="utf-8")
    paths = []
    for index in range(20):
        path = tmp_path / f"frame-{index}.svg"
        path.write_text(source, encoding="utf-8")
        paths.append(path)
        assert not pet._frame(path).isNull()
        assert len(pet._cache) <= 16
    assert paths[0] not in pet._cache
    assert paths[-1] in pet._cache


@pytest.mark.parametrize("loop,elapsed,expected", [(True, 0, "red"), (True, 1, "blue"), (True, 2, "red"), (False, 2, "blue")])
def test_png_sprite_render_selects_correct_frame(pet, tmp_path, monkeypatch, loop, elapsed, expected):
    sheet = QImage(64, 32, QImage.Format.Format_ARGB32)
    sheet.fill(QColor("red"))
    painter = QPainter(sheet)
    painter.fillRect(32, 0, 32, 32, QColor("blue"))
    painter.end()
    path = tmp_path / "sprite.png"
    assert sheet.save(str(path))
    animation = Animation([path], fps=1, loop=loop, sprite=SpriteSheet(32, 32, 2, 2), motion="none")
    pet.set_pack(replace(pet.pack, animations={"idle": animation}, reactions={}, metric_rules=[]))
    pet._animation_started = 100
    monkeypatch.setattr("desktop_pet.pet_window.time.monotonic", lambda: 100 + elapsed)
    rendered = pet.grab().toImage()
    color = rendered.pixelColor(rendered.width() // 2, rendered.height() // 2)
    assert color == QColor(expected)


def test_static_png_render(pet, tmp_path):
    image = QImage(32, 32, QImage.Format.Format_ARGB32)
    image.fill(QColor("#12c678"))
    path = tmp_path / "pet.png"
    assert image.save(str(path))
    pet.set_pack(replace(pet.pack, animations={"idle": Animation([path], motion="none")}, reactions={}, metric_rules=[]))
    rendered = pet.grab().toImage()
    assert rendered.pixelColor(rendered.width() // 2, rendered.height() // 2) == QColor("#12c678")
