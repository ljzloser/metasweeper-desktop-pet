"""Desktop pet plugin entry point."""
from __future__ import annotations

import random
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QWidget

from plugin_sdk import BasePlugin, PluginInfo, WindowMode
from shared_types.events import GameFinishedEvent, GameStatusChangeEvent
from utils.plugin_i18n import PluginTranslate

from .config import DesktopPetConfig
from .model import (
    PetMood,
    PetSettings,
    format_seconds,
    mood_for_finished_state,
    mood_for_game_status,
)
from .pet_window import PetWindow
from .widgets import DesktopPetWidget

_translate = PluginTranslate("DesktopPet")


class DesktopPetPlugin(BasePlugin[DesktopPetConfig]):
    """A small desktop companion that reacts to official game events."""

    @classmethod
    def plugin_info(cls) -> PluginInfo:
        return PluginInfo(
            name="desktop_pet",
            display_name=_translate("DesktopPet", "黄土狗桌宠"),
            version="0.2.0",
            author="ljzloser",
            description=_translate(
                "DesktopPet",
                "桌面黄土狗：拖动换位置，右键打开菜单；开始、胜利、失败时会切换表情。",
            ),
            icon=QIcon(str(Path(__file__).with_name("icon.svg"))),
            show_window=False,
            window_mode=WindowMode.TAB,
            other_info=DesktopPetConfig,
        )

    def __init__(self, info: PluginInfo) -> None:
        super().__init__(info)
        self._pet: PetWindow | None = None
        self._settings: PetSettings = PetSettings()
        self._stopping = False

    # ── lifecycle ─────────────────────────────────────────────────────

    def _setup_subscriptions(self) -> None:
        self.subscribe(GameStatusChangeEvent, self._on_status_changed)
        self.subscribe(GameFinishedEvent, self._on_game_finished)

    def _create_widget(self) -> QWidget:
        widget = DesktopPetWidget()
        widget.show_pet_requested.connect(
            self._request_show, Qt.ConnectionType.QueuedConnection
        )
        widget.hide_pet_requested.connect(
            self._request_hide, Qt.ConnectionType.QueuedConnection
        )
        widget.reset_position_requested.connect(
            self._request_reset_position, Qt.ConnectionType.QueuedConnection
        )
        widget.poke_requested.connect(
            self._request_poke, Qt.ConnectionType.QueuedConnection
        )
        return widget

    def on_initialized(self) -> None:
        self._stopping = False
        self._settings = self.other_info.snapshot()
        self.config_changed.connect(
            self._on_config_changed, Qt.ConnectionType.QueuedConnection
        )
        self.run_on_gui(self._create_pet_window)
        self.logger.info("Desktop pet initialized")

    def on_widget_created(self, widget: QWidget) -> None:
        if isinstance(widget, DesktopPetWidget):
            widget.set_visible_state(
                self._pet is not None and self._pet.isVisible()
            )

    def on_shutdown(self) -> None:
        self._stopping = True
        try:
            self.config_changed.disconnect(self._on_config_changed)
        except (RuntimeError, TypeError):
            pass
        self.run_on_gui(self._destroy_pet)

    # ── GUI-thread callbacks ──────────────────────────────────────────

    def _create_pet_window(self) -> None:
        if self._stopping or self._pet is not None:
            return
        try:
            pet = PetWindow(self.data_dir / "state.json", self._settings)
            pet.poked.connect(
                self._on_pet_poked, Qt.ConnectionType.QueuedConnection
            )
            self._pet = pet
            if self._settings.show_on_start:
                pet.show_pet()
                self._set_status("桌宠已显示")
            else:
                self._set_status("桌宠已隐藏")
        except Exception as error:  # pragma: no cover - defensive GUI guard
            self.logger.error(f"Cannot create desktop pet window: {error}")
            self._set_status("桌宠创建失败，请查看插件日志")

    def _destroy_pet(self) -> None:
        pet = self._pet
        self._pet = None
        if pet is not None:
            pet.close_pet()
        self._set_status("桌宠已停止")

    def _apply_mood(self, mood: PetMood) -> None:
        if self._pet is not None:
            self._pet.set_mood(mood)

    def _finish_reaction(self, mood: PetMood, text: str) -> None:
        if self._pet is None:
            return
        duration = 6000 if mood == PetMood.WIN else 4000
        self._pet.set_mood(mood, duration_ms=duration)
        if text:
            self._pet.say(text, duration_ms=4200)
        self._set_status(
            "桌宠：胜利" if mood == PetMood.WIN else "桌宠：失败"
        )

    def _say(self, text: str) -> None:
        if self._pet is not None:
            self._pet.say(text)

    def _show_pet(self) -> None:
        if self._pet is None:
            return
        self._pet.show_pet()
        self._set_status("桌宠已显示")

    def _hide_pet(self) -> None:
        if self._pet is None:
            return
        self._pet.hide_pet()
        self._set_status("桌宠已隐藏")

    def _reset_position(self) -> None:
        if self._pet is not None:
            self._pet.reset_position()

    def _poke_pet(self) -> None:
        if self._pet is not None:
            self._pet.poke()

    def _apply_settings(self, settings: PetSettings) -> None:
        if self._pet is not None:
            self._pet.apply_settings(settings)
            self._set_status(
                "桌宠已显示" if self._pet.isVisible() else "桌宠已隐藏"
            )

    def _set_status(self, text: str) -> None:
        self.run_on_widget(
            lambda widget, value: widget.set_status(value),
            text,
        )

    # ── plugin-thread request handlers ────────────────────────────────

    def _request_show(self) -> None:
        self.run_on_gui(self._show_pet)

    def _request_hide(self) -> None:
        self.run_on_gui(self._hide_pet)

    def _request_reset_position(self) -> None:
        self.run_on_gui(self._reset_position)

    def _request_poke(self) -> None:
        self.run_on_gui(self._poke_pet)
        self._on_pet_poked()

    def _on_pet_poked(self) -> None:
        texts = [
            _translate("DesktopPet", "汪！"),
            _translate("DesktopPet", "别戳啦！"),
            _translate("DesktopPet", "再戳就咬你！"),
        ]
        self.run_on_gui(self._say, str(random.choice(texts)))

    # ── game events ───────────────────────────────────────────────────

    def _on_status_changed(self, event: GameStatusChangeEvent) -> None:
        if not self._settings.game_reactions:
            return
        self.run_on_gui(
            self._apply_mood, mood_for_game_status(event.current_status)
        )

    def _on_game_finished(self, event: GameFinishedEvent) -> None:
        if not self._settings.game_reactions:
            return
        mood = mood_for_finished_state(event.game_state)
        if mood == PetMood.IDLE:
            self.run_on_gui(self._apply_mood, mood)
            return
        if mood == PetMood.WIN:
            text = str(
                _translate("DesktopPet", "赢了！{time} 秒").format(
                    time=format_seconds(event.rtime)
                )
            )
        else:
            text = str(_translate("DesktopPet", "这局不算，再来！"))
        self.run_on_gui(self._finish_reaction, mood, text)

    def _on_config_changed(self, name: str, value: object) -> None:
        self._settings = self.other_info.snapshot()
        self.run_on_gui(self._apply_settings, self._settings)
