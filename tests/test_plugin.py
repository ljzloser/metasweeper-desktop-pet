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

    class Service:
        def raw_query_one(self, sql, params, timeout=10.0):
            return {"total": 50, "wins": 16, "avg_bbbv": 66.08, "avg_time": 13.3}

    monkeypatch.setattr("desktop_pet.plugin.load_history_protocol", lambda: protocol)
    monkeypatch.setattr(plugin, "has_service", lambda candidate: candidate is protocol)
    monkeypatch.setattr(plugin, "get_service_proxy", lambda candidate: Service())
    quote = plugin._build_history_quote(GameContext(4, 0, 16, 16, 40))
    assert "最近 50 局中级标准" in quote
    assert "胜率约 32%" in quote
    assert "预计 3BV 约 66" in quote
