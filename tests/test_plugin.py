from __future__ import annotations

from plugin_sdk import WindowMode

from desktop_pet.config import DesktopPetConfig
from desktop_pet.history_insight import GameContext
from desktop_pet.model import PetSettings
from desktop_pet.plugin import DesktopPetPlugin


def test_plugin_info_is_stable(qapp):
    info = DesktopPetPlugin.plugin_info()
    assert info.name == "desktop_pet"
    assert info.version == "0.3.0"
    assert info.show_window is False
    assert info.window_mode is WindowMode.TAB
    assert info.other_info is DesktopPetConfig


def test_config_snapshot_defaults():
    config = DesktopPetConfig()
    assert config.snapshot() == PetSettings()


def test_config_snapshot_reflects_values():
    config = DesktopPetConfig()
    config.scale = 1.4
    config.click_through = True
    config.animation_fps = 24
    snapshot = config.snapshot()
    assert snapshot.scale == 1.4
    assert snapshot.click_through is True
    assert snapshot.animation_fps == 24


def test_history_quote_uses_registered_service(qapp, monkeypatch):
    plugin = DesktopPetPlugin(DesktopPetPlugin.plugin_info())
    protocol = object()
    captured = {}

    class Service:
        def raw_query(self, sql, params, timeout=10.0):
            captured["sql"] = sql
            captured["params"] = params
            return [
                {
                    "replay_id": i,
                    "game_state": 6 if i > 6 else 5,
                    "bbbv": 66,
                    "bbbv_solved": 66 if i > 6 else 20,
                    "rtime": 24.0 if i > 6 else 6.0,
                }
                for i in range(12, 0, -1)
            ]

    monkeypatch.setattr("desktop_pet.plugin.load_history_protocol", lambda: protocol)
    monkeypatch.setattr(plugin, "has_service", lambda candidate: candidate is protocol)
    monkeypatch.setattr(plugin, "get_service_proxy", lambda candidate: Service())
    quote = plugin._build_history_quote(GameContext(4, 0, 16, 16, 40))
    assert "level = ?" in captured["sql"]
    assert "mode = ?" in captured["sql"]
    assert captured["params"] == (4, 0, 16, 16, 40, 150)
    assert "中级标准" in quote
    assert "滚动推断" in quote
    assert "3BV/s" in quote


def test_history_quote_skips_query_when_mode_or_level_missing(qapp, monkeypatch):
    plugin = DesktopPetPlugin(DesktopPetPlugin.plugin_info())
    called = False

    def fail_if_called():
        nonlocal called
        called = True
        return object()

    monkeypatch.setattr("desktop_pet.plugin.load_history_protocol", fail_if_called)
    quote = plugin._build_history_quote(GameContext(4, None, 16, 16, 40))
    assert not called
    assert "跨模式" in quote


def test_game_start_pops_forecast_and_finish_outputs_comparison(qapp, monkeypatch):
    from desktop_pet.telemetry import PetEvent

    plugin = DesktopPetPlugin(DesktopPetPlugin.plugin_info())
    protocol = object()

    class Service:
        def raw_query(self, sql, params, timeout=10.0):
            return [
                {
                    "replay_id": i,
                    "game_state": 6 if i > 4 else 5,
                    "bbbv": 64,
                    "bbbv_solved": 64 if i > 4 else 20,
                    "rtime": 24.0 if i > 4 else 6.0,
                }
                for i in range(12, 0, -1)
            ]

    monkeypatch.setattr("desktop_pet.plugin.load_history_protocol", lambda: protocol)
    monkeypatch.setattr(plugin, "has_service", lambda candidate: candidate is protocol)
    monkeypatch.setattr(plugin, "get_service_proxy", lambda candidate: Service())

    plugin._adapter.connected = True
    plugin._adapter.metrics.update({"level": 4, "mode": 0, "rows": 16, "cols": 16, "mines": 40})
    plugin._adapter.round_id = 1

    start_events = plugin._enrich_forecast_events([PetEvent("game.playing", dict(plugin._adapter.metrics))])
    assert "开局预测（中级标准" in start_events[0].text
    assert plugin._round_forecast is not None

    # Second game.playing in the same round does not pop a duplicate start forecast.
    repeat_events = plugin._enrich_forecast_events([PetEvent("game.playing", dict(plugin._adapter.metrics))])
    assert repeat_events[0].text == ""

    finish_events = plugin._enrich_forecast_events([
        PetEvent(
            "game.finished",
            {"result_state": "win", "rtime": 21.0, "bbbv": 64.0, "bbbv_solved": 64.0, "bbbvs": 64.0 / 21.0},
            "用时 21.00 秒",
        )
    ])
    assert "预测复盘" in finish_events[0].text
    assert "实测胜利" in finish_events[0].text
    assert "预测胜率" in finish_events[0].text
    assert plugin._round_forecast is None
    assert "预测复盘" in plugin._current_comparison_text()
    assert "开局预测" in plugin._current_start_forecast_text()

    # Regression: round.reset on ready clears adapter.metrics before next poll,
    # yet starting the next game immediately must still pop the start forecast.
    reset_events = plugin._adapter.status(1)  # ready -> _reset_metrics()
    plugin._enrich_forecast_events(reset_events)
    assert plugin._adapter.metrics.get("level") is None
    next_play_events = plugin._enrich_forecast_events(plugin._adapter.status(2))
    playing = next(e for e in next_play_events if e.name == "game.playing")
    assert "开局预测（中级标准" in playing.text
