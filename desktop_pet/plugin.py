"""Official SDK integration; no board subscription or control commands."""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

from PySide6.QtCore import QTimer, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import QWidget

from plugin_sdk import BasePlugin, PluginInfo, WindowMode
from shared_types.events import ButtonClickEvent, GameFinishedEvent, GameStatusChangeEvent
from shared_types.queries import GetGameContextQuery

from .behavior import Action
from .config import DesktopPetConfig
from .history_insight import (
    build_history_scopes,
    context_from_metrics,
    context_key,
    load_history_protocol,
    quote_for_stats,
    stats_from_row,
)
from .model import PetSettings
from .packs import PackError, bundled_packs, discover_packs, install_pack
from .pet_window import PetWindow
from .telemetry import TelemetryAdapter
from .widgets import DesktopPetWidget


class DesktopPetPlugin(BasePlugin[DesktopPetConfig]):
    snapshot_ready = Signal(object)
    @classmethod
    def plugin_info(cls) -> PluginInfo:
        return PluginInfo(name="desktop_pet", display_name="通用桌宠 · 雷灵", version="0.3.0",
                          author="ljzloser", description="SVG/PNG 自制桌宠、鼠标互动和无棋盘指标陪玩。",
                          icon=QIcon(str(Path(__file__).with_name("icon.svg"))), show_window=False,
                          window_mode=WindowMode.TAB, other_info=DesktopPetConfig)

    def __init__(self, info: PluginInfo) -> None:
        super().__init__(info)
        self._pet: PetWindow | None = None
        self._settings = PetSettings()
        self._adapter = TelemetryAdapter()
        self._poll_timer: QTimer | None = None
        self._stopping = False
        self._visible = False
        self._selected = ""
        self._mouse_timer: QTimer | None = None
        self._pending_move = None
        self._poke_quote: str | None = None
        self._history_key: tuple[int | None, ...] | None = None
        self._history_refresh_at = 0.0
        self._history_timer: QTimer | None = None

    def _setup_subscriptions(self) -> None:
        self.subscribe(GameStatusChangeEvent, self._on_status_changed)
        self.subscribe(GameFinishedEvent, self._on_game_finished)
        self.subscribe(ButtonClickEvent, self._on_mouse)

    def _create_widget(self) -> QWidget:
        widget = DesktopPetWidget()
        for signal, callback in ((widget.show_pet_requested, self._request_show),
                                 (widget.hide_pet_requested, self._request_hide),
                                 (widget.reset_position_requested, self._request_reset_position),
                                 (widget.poke_requested, self._request_poke),
                                 (widget.pack_selected, self._request_select),
                                 (widget.import_requested, self._request_import),
                                 (widget.uninstall_requested, self._request_uninstall),
                                 (widget.preview_requested, self._request_preview),
                                 (widget.recover_requested, self._request_recover),
                                 (widget.open_folder_requested, self._request_folder)):
            signal.connect(callback, Qt.ConnectionType.QueuedConnection)
        return widget

    def on_widget_created(self, widget: QWidget) -> None:
        if isinstance(widget, DesktopPetWidget):
            widget.set_packs(discover_packs(self.data_dir / "pets"), self._selected)
            widget.set_visible_state(self._visible)

    def on_initialized(self) -> None:
        self._stopping = False
        self._adapter = TelemetryAdapter()
        self._settings = self.other_info.snapshot()
        self.config_changed.connect(self._apply_config, Qt.ConnectionType.QueuedConnection)
        self.snapshot_ready.connect(self._apply_snapshot, Qt.ConnectionType.QueuedConnection)
        try:
            self._selected = json.loads((self.data_dir / "selection.json").read_text(encoding="utf-8")).get("pet", "")
        except (OSError, ValueError, AttributeError):
            self._selected = ""
        self.run_on_gui(self._create_pet_window)
        self._refresh_packs()
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(self._settings.poll_interval_ms)
        self._poll_timer.timeout.connect(self._poll)
        self._poll_timer.start()
        self._mouse_timer = QTimer(self)
        self._mouse_timer.setInterval(50)
        self._mouse_timer.timeout.connect(self._flush_move)
        self._mouse_timer.start()
        self._history_timer = QTimer(self)
        self._history_timer.setSingleShot(True)
        self._history_timer.timeout.connect(self._refresh_history_quote)

    def on_shutdown(self) -> None:
        self._stopping = True
        self._pending_move = None
        self._poke_quote = None
        if self._history_timer:
            self._history_timer.stop()
            self._history_timer.deleteLater()
            self._history_timer = None
        if self._mouse_timer:
            self._mouse_timer.stop()
            self._mouse_timer.deleteLater()
            self._mouse_timer = None
        if self._poll_timer:
            self._poll_timer.stop()
            self._poll_timer.deleteLater()
            self._poll_timer = None
        try:
            self.config_changed.disconnect(self._apply_config)
            self.snapshot_ready.disconnect(self._apply_snapshot)
        except (RuntimeError, TypeError):
            pass
        self.run_on_gui(self._destroy_pet)

    def _create_pet_window(self) -> None:
        if self._stopping or self._pet:
            return
        packs = discover_packs(self.data_dir / "pets")
        pack = next((pack for pack in packs if pack.id == self._selected), packs[0])
        self._selected = pack.id
        self._pet = PetWindow(self.data_dir / "state.json", self._settings, pack)
        self._pet.set_poke_text_provider(self._current_poke_text)
        self._pet.visibility_changed.connect(self._visibility, Qt.ConnectionType.QueuedConnection)
        if self._settings.show_on_start:
            self._pet.show_pet()

    def _destroy_pet(self) -> None:
        if self._pet:
            self._pet.close_pet()
            self._pet = None

    def _visibility(self, visible: bool) -> None:
        self._visible = visible
        self.run_on_widget(lambda widget, value: widget.set_visible_state(value), visible)

    def _set_status(self, text: str) -> None:
        self.run_on_widget(lambda widget, value: widget.set_status(value), text)

    def _dispatch(self, events: list) -> None:
        for event in events:
            self.run_on_gui(self._deliver, event.name, event.metrics, event.text)

    def _deliver(self, name: str, metrics: dict, text: str) -> None:
        if self._pet and not self._stopping:
            self._pet.handle_event(name, metrics, text)

    def _poll(self) -> None:
        if self._stopping or not self._visible:
            return
        try:
            result = self.query(GetGameContextQuery(), timeout=0.35)
            self.snapshot_ready.emit(result)
        except Exception as error:
            self._dispatch(self._adapter.disconnect())
            self.logger.debug(f"Pet telemetry unavailable: {error}")
    def _apply_snapshot(self, result) -> None:
        if self._stopping:
            return
        self._dispatch(self._adapter.context(result, synchronize_status=not bool(self._adapter.state)))
        self.run_on_widget(lambda widget, value: widget.set_metrics(value), dict(self._adapter.metrics))
        self._maybe_refresh_history_quote()

    def _on_status_changed(self, event) -> None:
        self._dispatch(self._adapter.status(event))

    def _on_game_finished(self, event) -> None:
        self._dispatch(self._adapter.finished(event))
        self.run_on_widget(lambda widget, value: widget.set_metrics(value), dict(self._adapter.metrics))
        if self._history_timer:
            self._history_timer.start(1200)

    def _on_mouse(self, event) -> None:
        if self._settings.mouse_reactions and self._visible:
            events = self._adapter.mouse(event)
            for item in events:
                if item.name == "pointer.move":
                    self._pending_move = item
                else:
                    self._dispatch([item])

    def _flush_move(self) -> None:
        if self._pending_move is not None:
            item, self._pending_move = self._pending_move, None
            self._dispatch([item])

    def _current_poke_text(self) -> str | None:
        return self._poke_quote

    def _refresh_history_quote(self) -> None:
        self._maybe_refresh_history_quote(force=True)

    def _maybe_refresh_history_quote(self, *, force: bool = False) -> None:
        if self._stopping:
            return
        now = time.monotonic()
        if not self._adapter.connected:
            self._poke_quote = None
            self._history_key = None
            self._history_refresh_at = now + 10.0
            return
        context = context_from_metrics(self._adapter.metrics)
        key = context_key(context)
        if not force and key == self._history_key and now < self._history_refresh_at:
            return
        self._history_key = key
        self._history_refresh_at = now + 30.0
        self._poke_quote = self._build_history_quote(context)

    def _build_history_quote(self, context) -> str:
        protocol = load_history_protocol()
        if protocol is None:
            self.logger.debug("HistoryService protocol is unavailable")
            return "历史记录插件还没准备好，暂时算不了胜率和 3BV。"
        if not self.has_service(protocol):
            self.logger.debug("HistoryService is not registered")
            return "历史记录插件没有启用，打开后我才能算胜率和 3BV。"
        try:
            service = self.get_service_proxy(protocol)
            stats = None
            for scope in build_history_scopes(context):
                row = service.raw_query_one(scope.sql, scope.params, timeout=1.0)
                candidate = stats_from_row(row, scope.label)
                if candidate.total > 0:
                    stats = candidate
                    if candidate.total >= 3:
                        break
            quote = quote_for_stats(stats)
            self.logger.debug(f"History insight: {quote}")
            return quote
        except Exception as error:
            self.logger.debug(f"History insight unavailable: {error}")
            return "历史记录暂时查不到，先按自己的节奏来。"

    def _request_show(self) -> None:
        self.run_on_gui(lambda: self._pet.show_pet() if self._pet else None)

    def _request_hide(self) -> None:
        self.run_on_gui(lambda: self._pet.hide_pet() if self._pet else None)

    def _request_reset_position(self) -> None:
        self.run_on_gui(lambda: self._pet.reset_position() if self._pet else None)

    def _request_poke(self) -> None:
        self.run_on_gui(lambda: self._pet.poke() if self._pet else None)

    def _request_preview(self, name: str) -> None:
        self.run_on_gui(self._preview, name)

    def _preview(self, name: str) -> None:
        if self._pet:
            self._pet.show_pet()
            self._pet._engine.current = Action(name, priority=100, duration=3)
            self._pet._engine.until = time.monotonic() + 3
            self._pet.set_animation(name)

    def _request_recover(self) -> None:
        self.other_info.click_through = False
        self.save_config()
        self._apply_config()
        self._request_reset_position()
        self._request_show()

    def _request_folder(self) -> None:
        directory = self.data_dir / "pets"
        directory.mkdir(parents=True, exist_ok=True)
        self.run_on_gui(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory))))

    def _request_select(self, selected: str) -> None:
        try:
            pack = next(pack for pack in discover_packs(self.data_dir / "pets") if pack.id == selected)
            self.data_dir.mkdir(parents=True, exist_ok=True)
            temp = self.data_dir / "selection.tmp"
            temp.write_text(json.dumps({"pet": pack.id}), encoding="utf-8")
            temp.replace(self.data_dir / "selection.json")
            self._selected = pack.id
            self.run_on_gui(lambda: self._pet.set_pack(pack) if self._pet else None)
        except (OSError, PackError, StopIteration) as error:
            self._set_status(f"切换失败：{error}")

    def _refresh_packs(self) -> None:
        packs = discover_packs(self.data_dir / "pets")
        selected = self._selected
        self.run_on_widget(lambda widget, value: widget.set_packs(value, selected), packs)

    def _request_import(self, path: str) -> None:
        try:
            pack = install_pack(Path(path), self.data_dir / "pets")
            self._request_select(pack.id)
            self._refresh_packs()
            self._set_status(f"已导入：{pack.name}")
        except (OSError, ValueError) as error:
            self._set_status(f"导入失败，当前宠物保持不变：{error}")

    def _request_uninstall(self, selected: str) -> None:
        if selected in {pack.id for pack in bundled_packs()}:
            self._set_status("内置示例不可卸载，可切换到其他宠物。")
            return
        root = (self.data_dir / "pets").resolve()
        candidate = root / selected
        path = candidate.resolve()
        if path.parent != root or not path.is_dir() or candidate.is_symlink() or getattr(candidate, "is_junction", lambda: False)():
            self._set_status("无效资源路径")
            return
        try:
            self._request_select(bundled_packs()[0].id)
            shutil.rmtree(path)
            self._refresh_packs()
            self._set_status("资源包已卸载")
        except OSError as error:
            self._set_status(f"卸载失败：{error}")

    def _apply_config(self, *args) -> None:
        self._settings = self.other_info.snapshot()
        if self._poll_timer:
            self._poll_timer.setInterval(self._settings.poll_interval_ms)
        settings = self._settings
        self.run_on_gui(lambda: self._pet.apply_settings(settings) if self._pet else None)
