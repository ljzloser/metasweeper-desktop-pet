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
    GameForecast,
    build_history_query,
    comparison_for_forecast,
    context_from_metrics,
    context_key,
    forecast_next_game,
    load_history_protocol,
    quote_for_forecast,
    records_from_rows,
    sample_bbbv_for_round,
    start_quote_for_forecast,
    summary_for_forecast,
)
from .model import PetSettings
from .packs import PackError, bundled_packs, discover_packs, install_pack
from .pet_window import PetWindow
from .telemetry import PetEvent, TelemetryAdapter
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
        self._forecast: GameForecast | None = None
        self._round_forecast: GameForecast | None = None
        self._round_forecast_shown_id: int = -1
        self._last_valid_context = None
        self._last_comparison: str = ""
        self._forecast_summary: str = "滚动预测：等待宿主"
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
            widget.set_forecast(self._forecast_summary)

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
        self._pet.set_forecast_providers(self._current_start_forecast_text, self._current_comparison_text)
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
        for event in self._enrich_forecast_events(events):
            self.run_on_gui(self._deliver, event.name, event.metrics, event.text)

    def _enrich_forecast_events(self, events: list[PetEvent]) -> list[PetEvent]:
        enriched: list[PetEvent] = []
        for item in events:
            if item.name == "round.reset":
                self._round_forecast = None
                enriched.append(item)
            elif item.name == "game.playing":
                context = self._effective_context()
                if context is not None and (
                    self._forecast is None or context_key(context) != self._history_key
                ):
                    self._maybe_refresh_history_quote(force=True)
                if self._forecast is not None and self._round_forecast_shown_id != self._adapter.round_id:
                    self._round_forecast = sample_bbbv_for_round(self._forecast)
                    self._round_forecast_shown_id = self._adapter.round_id
                    start_text = start_quote_for_forecast(self._round_forecast)
                else:
                    if self._round_forecast is None:
                        self._round_forecast = self._forecast
                    start_text = ""
                enriched.append(PetEvent(item.name, item.metrics, start_text or item.text))
            elif item.name == "game.finished":
                baseline = self._round_forecast or self._forecast
                comparison = comparison_for_forecast(baseline, item.metrics)
                self._round_forecast = None
                if comparison:
                    self._last_comparison = comparison
                    self.run_on_widget(lambda widget, value: widget.set_forecast(value), comparison)
                    enriched.append(PetEvent(item.name, item.metrics, comparison))
                else:
                    enriched.append(item)
            else:
                enriched.append(item)
        return enriched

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
        if (
            self._adapter.state == "playing"
            and self._forecast is not None
            and self._round_forecast_shown_id != self._adapter.round_id
        ):
            self._round_forecast = sample_bbbv_for_round(self._forecast)
            self._round_forecast_shown_id = self._adapter.round_id
            start_text = start_quote_for_forecast(self._round_forecast)
            if start_text:
                self.run_on_gui(self._deliver, "game.playing", dict(self._adapter.metrics), start_text)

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

    def _current_start_forecast_text(self) -> str:
        text = start_quote_for_forecast(self._round_forecast or self._forecast)
        if text:
            return text
        if self._poke_quote:
            return self._poke_quote
        return "当前还没有本局预测，等待获取同难度同模式历史记录。"

    def _current_comparison_text(self) -> str:
        return self._last_comparison or "当前还没有可查看的上局预测复盘。"

    def _effective_context(self):
        context = context_from_metrics(self._adapter.metrics)
        if context.level is not None and context.mode is not None:
            self._last_valid_context = context
            return context
        return self._last_valid_context

    def _refresh_history_quote(self) -> None:
        self._maybe_refresh_history_quote(force=True)

    def _maybe_refresh_history_quote(self, *, force: bool = False) -> None:
        if self._stopping:
            return
        now = time.monotonic()
        if not self._adapter.connected:
            self._poke_quote = None
            self._forecast = None
            self._round_forecast = None
            self._last_valid_context = None
            self._forecast_summary = "滚动预测：等待宿主"
            self._history_key = None
            self._history_refresh_at = now + 10.0
            self.run_on_widget(lambda widget, value: widget.set_forecast(value), self._forecast_summary)
            return
        context = self._effective_context()
        if context is None:
            context = context_from_metrics(self._adapter.metrics)
        key = context_key(context)
        if not force and key == self._history_key and now < self._history_refresh_at:
            return
        self._history_key = key
        self._history_refresh_at = now + 30.0
        self._forecast, self._poke_quote, self._forecast_summary = self._build_history_forecast(context)
        self.run_on_widget(lambda widget, value: widget.set_forecast(value), self._forecast_summary)

    def _build_history_forecast(self, context) -> tuple[GameForecast | None, str, str]:
        query = build_history_query(context)
        if query is None:
            return None, quote_for_forecast(None), summary_for_forecast(None)
        protocol = load_history_protocol()
        if protocol is None:
            self.logger.debug("HistoryService protocol is unavailable")
            return None, "历史记录插件还没准备好，暂时无法滚动预测。", "滚动预测：历史记录插件未就绪"
        if not self.has_service(protocol):
            self.logger.debug("HistoryService is not registered")
            return None, "历史记录插件没有启用，打开后我才能滚动预测本局走势。", "滚动预测：历史记录插件未启用"
        try:
            service = self.get_service_proxy(protocol)
            rows = service.raw_query(query.sql, query.params, timeout=1.0)
            records = records_from_rows(rows)
            forecast = forecast_next_game(records, query.label, level=context.level, now_ts=time.time())
            quote = quote_for_forecast(forecast)
            summary = summary_for_forecast(forecast)
            self.logger.debug(f"History forecast: {quote}")
            return forecast, quote, summary
        except Exception as error:
            self.logger.debug(f"History forecast unavailable: {error}")
            return None, "历史记录暂时查不到，先按自己的节奏来。", "滚动预测：暂时无法读取历史"

    def _build_history_quote(self, context) -> str:
        _, quote, _ = self._build_history_forecast(context)
        return quote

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
