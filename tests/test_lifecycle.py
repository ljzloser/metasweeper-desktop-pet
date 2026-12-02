from __future__ import annotations

import time
from types import SimpleNamespace

from PySide6.QtCore import QThread

from desktop_pet.plugin import DesktopPetPlugin
from desktop_pet.packs import pack_directory


def wait_for(qapp, predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return
        time.sleep(0.005)
    assert predicate()


def test_sdk_lifecycle_initial_tab_config_and_reenable(qapp, tmp_path, monkeypatch):
    from plugin_manager import app_paths
    monkeypatch.setattr(app_paths, "_data_dir_override", str(tmp_path))
    plugin = DesktopPetPlugin(DesktopPetPlugin.plugin_info())
    result = SimpleNamespace(success=True, game_status="playing", game_time=12,
                             bbbv=20, mines_remaining=8, progress=None)
    monkeypatch.setattr(plugin, "query", lambda *args, **kwargs: result)
    try:
        plugin.initialize()
        wait_for(qapp, lambda: plugin._pet is not None and plugin._visible)
        wait_for(qapp, lambda: plugin.widget._packs.count() == 2)
        assert plugin._poll_timer.thread() is plugin._thread
        assert plugin._pet.thread() is QThread.currentThread()
        plugin.other_info.quiet_mode = True
        wait_for(qapp, lambda: plugin._pet._settings.quiet_mode)
        wait_for(qapp, lambda: plugin._adapter.metrics.get("game_time") == 12)
        plugin.widget._packs.setCurrentIndex(1)
        wait_for(qapp, lambda: plugin._pet.pack.id == "orbit")
        plugin.widget._hide_button.click() if hasattr(plugin.widget, "_hide_button") else plugin._pet.hide_pet()
        wait_for(qapp, lambda: not plugin._visible)
        assert not plugin._pet._timer.isActive()
        plugin.shutdown()
        wait_for(qapp, lambda: plugin._pet is None)
        assert not plugin._thread.isRunning()
        assert plugin._poll_timer is None
        assert plugin._mouse_timer is None
        plugin.initialize()
        wait_for(qapp, lambda: plugin._pet is not None and plugin._visible)
        assert plugin._pet.pack.id == "orbit"
        wait_for(qapp, lambda: plugin.widget._packs.count() == 2)
    finally:
        plugin.shutdown()
        wait_for(qapp, lambda: plugin._pet is None)


def test_import_switch_and_uninstall_custom_pack(qapp, tmp_path, monkeypatch):
    from pathlib import Path
    from plugin_manager import app_paths
    monkeypatch.setattr(app_paths, "_data_dir_override", str(tmp_path / "host"))
    plugin = DesktopPetPlugin(DesktopPetPlugin.plugin_info())
    monkeypatch.setattr(plugin, "query", lambda *args, **kwargs: None)
    source = Path(__file__).resolve().parents[1] / "skills/metasweeper-pet-author/assets/starter-pet"
    archive = pack_directory(source, tmp_path / "starter.zip")
    try:
        plugin.initialize()
        wait_for(qapp, lambda: plugin._pet is not None and plugin._visible)
        plugin.call_in_plugin_thread(plugin._request_import, str(archive))
        wait_for(qapp, lambda: plugin.widget._packs.count() == 3)
        custom_id = plugin._selected
        wait_for(qapp, lambda: plugin._pet.pack.id == custom_id)
        assert custom_id not in {"leiling", "orbit"}
        plugin.call_in_plugin_thread(plugin._request_uninstall, custom_id)
        wait_for(qapp, lambda: plugin.widget._packs.count() == 2)
        wait_for(qapp, lambda: plugin._pet.pack.id == "leiling")
        assert not (plugin.data_dir / "pets" / custom_id).exists()
    finally:
        plugin.shutdown()
        wait_for(qapp, lambda: plugin._pet is None)
