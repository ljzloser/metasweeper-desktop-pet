from __future__ import annotations

from plugin_sdk import WindowMode

from desktop_pet.config import DesktopPetConfig
from desktop_pet.model import PetSettings
from desktop_pet.plugin import DesktopPetPlugin


def test_plugin_info_is_stable(qapp):
    info = DesktopPetPlugin.plugin_info()
    assert info.name == "desktop_pet"
    assert info.version == "0.2.0"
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
