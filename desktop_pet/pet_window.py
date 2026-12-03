"""Generic, non-activating SVG/PNG companion window."""
from __future__ import annotations

import math
import time
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QLabel, QMenu, QWidget

from .behavior import BehaviorEngine, MetricRules
from .model import PetMood, PetSettings, PetState, PetStateStore, clamp_position, default_position
from .packs import PetPack, bundled_packs


class SpeechBubble(QLabel):
    def __init__(self) -> None:
        super().__init__(None)
        self.setWindowFlags(Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint |
                            Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setStyleSheet("background:#fff9e9;color:#253448;border:1px solid #b9c8d9;border-radius:10px;padding:10px;")
        self.setFont(QFont("Microsoft YaHei UI", 9))
        self.setWordWrap(True)
        self.setMaximumWidth(290)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def show_message(self, text: str, anchor: QWidget, duration_ms: int = 3500) -> None:
        self.setText(text[:500])
        self.adjustSize()
        screen = anchor.screen() or QGuiApplication.primaryScreen()
        position = anchor.pos() + QPoint((anchor.width() - self.width()) // 2, -self.height() - 6)
        if screen:
            area = screen.availableGeometry()
            if position.y() < area.top():
                position.setY(anchor.y() + anchor.height())
            position = clamp_position(position, self.size(), area)
        self.move(position)
        self.show()
        self._timer.start(max(800, duration_ms))


class PetWindow(QWidget):
    poked = Signal()
    visibility_changed = Signal(bool)

    def __init__(self, state_path: Path, settings: PetSettings, pack: PetPack | None = None) -> None:
        super().__init__(None)
        self._store = PetStateStore(state_path)
        self._state = self._store.load()
        self._settings = settings
        self._mood = PetMood.IDLE
        self._mood_until = 0.0
        self._last_activity = time.monotonic()
        self._paused = False
        self._paused_at = 0.0
        self._drag_offset: QPoint | None = None
        self._drag_origin: QPoint | None = None
        self._dragging = False
        self._bubble: SpeechBubble | None = None
        self._cache: dict[Path, QPixmap] = {}
        self._metrics: dict = {}
        self._animation = "idle"
        self._animation_started = time.monotonic()
        self._next_idle = time.monotonic() + 25
        self._look_direction = 0.0
        self._poke_text_provider: Callable[[], str | None] | None = None
        self._start_forecast_provider: Callable[[], str | None] | None = None
        self._comparison_provider: Callable[[], str | None] | None = None
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._geometry_repair = QTimer(self)
        self._geometry_repair.setSingleShot(True)
        self._geometry_repair.setInterval(30)
        self._geometry_repair.timeout.connect(self._repair_window_geometry)
        self._screen_handle = None
        self.set_pack(pack or bundled_packs()[0])
        self._apply_window_flags()
        self._restore_position()

    @property
    def mood(self) -> PetMood:
        return self._mood

    @property
    def paused(self) -> bool:
        return self._paused

    def set_pack(self, pack: PetPack) -> None:
        self.pack = pack
        self._engine = BehaviorEngine(pack.reactions)
        self._rules = MetricRules(pack.metric_rules)
        self._cache.clear()
        self._animation = "idle"
        self._animation_started = time.monotonic()
        self.resize(self._window_size())
        self._clamp_to_screen()
        self.setWindowTitle(pack.name)
        if self.isVisible():
            self.handle_event("pet.loaded")
        self.update()

    def set_animation(self, name: str) -> None:
        name = name if name in self.pack.animations else "idle"
        if name != self._animation:
            self._animation = name
            self._animation_started = time.monotonic()
        self.update()

    def handle_event(
        self,
        name: str,
        metrics: dict | None = None,
        text: str = "",
        *,
        use_reaction_text: bool = True,
    ) -> None:
        now = time.monotonic()
        if metrics is not None:
            self._metrics = dict(metrics)
        if name == "round.reset":
            self._rules.reset()
            self._engine.reset()
            self._engine.base = "idle"
            self._mood_until = 0
            self._last_activity = now
        if name == "host.disconnected":
            self._metrics.clear()
            self._engine.base = "idle"
            self._engine.reset()
            self.set_animation("idle")
        if name.startswith("pointer.") and not self._settings.mouse_reactions:
            return
        if name.startswith("game.") and not self._settings.game_reactions:
            return
        if name == "pointer.move":
            column = self._metrics.get("pointer_col")
            columns = self._metrics.get("cols")
            if isinstance(column, (int, float)) and isinstance(columns, (int, float)) and columns > 1:
                self._look_direction = max(-1, min(1, 2 * column / (columns - 1) - 1))
        if name in {"game.ready", "game.playing", "game.joking", "game.study", "game.probability", "game.replay", "game.replay_probability"}:
            self._engine.base = {"game.playing": "playing", "game.joking": "playing", "game.study": "study", "game.probability": "study", "game.replay": "replay", "game.replay_probability": "replay"}.get(name, "idle")
        if name in {"game.win", "game.lose", "game.finished"}:
            self._engine.base = "idle"
        if name.startswith("pointer.") and name != "pointer.move":
            self._last_activity = now
            self._mood = PetMood.IDLE
        if name.startswith("game."):
            self._last_activity = now
            self._mood = PetMood.IDLE
        if self._paused:
            return
        if name in {"metrics.updated", "game.finished"} and self._settings.metric_reactions:
            for event in self._rules.update(self._metrics):
                self.handle_event(event)
        action = self._engine.trigger(name, now)
        spoke = False
        if action:
            self.set_animation(action.animation)
            if not self._settings.quiet_mode:
                message = text or (action.text if use_reaction_text else "")
                if message:
                    duration = 5500 if name == "game.playing" and text else 3500
                    self.say(message, duration)
                    spoke = True
        if text and not spoke and name == "game.playing" and not self._settings.quiet_mode:
            self.say(text, 5500)
        if text and name == "game.finished" and not self._settings.quiet_mode:
            self.say(text, 6500)
        self.update()

    def show_pet(self) -> None:
        was_hidden = not self.isVisible()
        self._last_activity = time.monotonic()
        self._mood = PetMood.IDLE
        self._ensure_window_size()
        self._clamp_to_screen()
        self.show()
        if not self._paused:
            self._timer.start(self._interval())
        self.visibility_changed.emit(True)
        if was_hidden:
            self.handle_event("pet.loaded")

    def hide_pet(self) -> None:
        if self._bubble:
            self._bubble.hide()
        self.hide()
        self._timer.stop()
        self._save_state()
        self.visibility_changed.emit(False)

    def close_pet(self) -> None:
        self._timer.stop()
        self.close()
        self.deleteLater()

    def say(self, text: str, duration_ms: int = 3500) -> None:
        if not text or not self._settings.speech_bubble or not self.isVisible():
            return
        if self._bubble is None:
            self._bubble = SpeechBubble()
        self._bubble.show_message(text, self, duration_ms)

    def set_poke_text_provider(self, provider: Callable[[], str | None] | None) -> None:
        self._poke_text_provider = provider

    def set_forecast_providers(
        self,
        start_provider: Callable[[], str | None] | None,
        comparison_provider: Callable[[], str | None] | None,
    ) -> None:
        self._start_forecast_provider = start_provider
        self._comparison_provider = comparison_provider

    def show_start_forecast(self) -> None:
        self._show_provider_bubble(self._start_forecast_provider, 6000)

    def show_last_comparison(self) -> None:
        self._show_provider_bubble(self._comparison_provider, 6500)

    def _show_provider_bubble(
        self,
        provider: Callable[[], str | None] | None,
        duration_ms: int,
    ) -> None:
        if provider is None:
            return
        try:
            message = provider()
        except Exception:
            return
        if isinstance(message, str) and message.strip():
            self._last_activity = time.monotonic()
            self.say(message.strip(), duration_ms)

    def poke(self) -> None:
        message = None
        if self._poke_text_provider is not None:
            try:
                candidate = self._poke_text_provider()
            except Exception:
                candidate = None
            if isinstance(candidate, str) and candidate.strip():
                message = candidate.strip()
        self._last_activity = time.monotonic()
        if self._mood == PetMood.SLEEP:
            self._mood = PetMood.IDLE
        self.handle_event(
            "pet.poke",
            text=message or "",
            use_reaction_text=message is None,
        )

    def set_mood(self, mood: PetMood, duration_ms: int = 0) -> None:
        now = time.monotonic()
        if mood == self._mood and not duration_ms and now < self._mood_until:
            return
        self._mood = mood
        self._mood_until = now + duration_ms / 1000 if duration_ms else 0
        self._last_activity = now
        self.set_animation(mood.value)

    def set_paused(self, paused: bool) -> None:
        if paused == self._paused:
            return
        now = time.monotonic()
        if paused:
            self._paused_at = now
            self._timer.stop()
        else:
            self._animation_started += now - self._paused_at
            self._engine.until += now - self._paused_at
            if self.isVisible():
                self._timer.start(self._interval())
        self._paused = paused
        self.update()

    def reset_position(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen:
            self._ensure_window_size()
            self.move(default_position(self.size(), screen.availableGeometry()))
            self._save_state()

    def apply_settings(self, settings: PetSettings) -> None:
        visible = self.isVisible()
        self._settings = settings
        self._cache.clear()
        self._apply_window_flags()
        self.resize(self._window_size())
        self._clamp_to_screen()
        if visible:
            self.show_pet()
        if not settings.speech_bubble and self._bubble:
            self._bubble.hide()
        self.update()

    def _interval(self) -> int:
        return int(1000 / max(8, self._settings.animation_fps))

    def _window_size(self) -> QSize:
        width, height = self.pack.canvas
        return QSize(round(width * self._settings.scale), round(height * self._settings.scale))

    def _ensure_window_size(self) -> None:
        target = self._window_size()
        if self.size() != target:
            self.resize(target)

    def _schedule_geometry_repair(self) -> None:
        self._geometry_repair.start()

    def _repair_window_geometry(self) -> None:
        self._ensure_window_size()
        if self.isVisible():
            self._clamp_to_screen()
        self.update()

    def _attach_screen_signal(self) -> None:
        handle = self.windowHandle()
        if handle is self._screen_handle:
            return
        old_handle, self._screen_handle = self._screen_handle, handle
        if old_handle is not None:
            try:
                old_handle.screenChanged.disconnect(self._on_screen_changed)
            except (RuntimeError, TypeError):
                pass
        if handle is not None:
            handle.screenChanged.connect(self._on_screen_changed)

    def _on_screen_changed(self, screen) -> None:
        self._schedule_geometry_repair()

    def _apply_window_flags(self) -> None:
        flags = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowDoesNotAcceptFocus
        if self._settings.always_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        if self._settings.click_through:
            flags |= Qt.WindowType.WindowTransparentForInput
        self.setWindowFlags(flags)

    def _restore_position(self) -> None:
        screen = next((screen for screen in QGuiApplication.screens() if screen.name() == self._state.screen), QGuiApplication.primaryScreen())
        if screen:
            area = screen.availableGeometry()
            size = self._window_size()
            self.resize(size)
            position = default_position(size, area)
            if self._state.x is not None and self._state.y is not None:
                position = clamp_position(QPoint(self._state.x, self._state.y), size, area)
            self.move(position)

    def _clamp_to_screen(self) -> None:
        screen = QGuiApplication.screenAt(self.frameGeometry().center()) or QGuiApplication.primaryScreen()
        if screen:
            self.move(clamp_position(self.pos(), self.size(), screen.availableGeometry()))

    def _save_state(self) -> None:
        screen = QGuiApplication.screenAt(self.frameGeometry().center()) or QGuiApplication.primaryScreen()
        try:
            self._store.save(PetState(self.x(), self.y(), screen.name() if screen else ""))
        except OSError:
            pass

    def _tick(self) -> None:
        if self._paused:
            return
        now = time.monotonic()
        if self._mood_until:
            if now < self._mood_until:
                self.update()
                return
            self._mood_until = 0
            self._mood = PetMood.IDLE
        sleeping = self._settings.idle_sleep_minutes > 0 and now - self._last_activity >= self._settings.idle_sleep_minutes * 60
        if sleeping:
            if self._mood != PetMood.SLEEP:
                self.handle_event("pet.sleep")
            self._mood = PetMood.SLEEP
            self.set_animation("sleep")
        else:
            self.set_animation(self._engine.settle(now))
            if now >= self._next_idle and self._engine.base == "idle":
                self._next_idle = now + 30
                self.handle_event("pet.idle")
        self.update()

    def event(self, event) -> bool:
        if event.type() in (
            QEvent.Type.ScreenChangeInternal,
            QEvent.Type.DevicePixelRatioChange,
        ):
            self._schedule_geometry_repair()
        return super().event(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._attach_screen_signal()
        self._schedule_geometry_repair()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "pack") and event.size() != self._window_size():
            self._schedule_geometry_repair()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_origin = event.globalPosition().toPoint()
            self._drag_offset = self._drag_origin - self.pos()
            self._dragging = False
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            position = event.globalPosition().toPoint()
            if not self._dragging and (position - self._drag_origin).manhattanLength() > 4:
                self._dragging = True
                self.handle_event("pet.drag")
            if self._dragging:
                self.move(position - self._drag_offset)
                self._ensure_window_size()
                if self._bubble:
                    self._bubble.hide()
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._drag_offset is not None:
            dragged = self._dragging
            self._drag_offset = self._drag_origin = None
            self._dragging = False
            self._ensure_window_size()
            self._clamp_to_screen()
            self._save_state()
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self._last_activity = time.monotonic()
            if dragged:
                self.handle_event("pet.drop")
            else:
                self.poke()
                self.poked.emit()

    def contextMenuEvent(self, event) -> None:
        menu = QMenu(self)
        actions = {menu.addAction("查看本局预测"): self.show_start_forecast,
                   menu.addAction("查看上局复盘"): self.show_last_comparison,
                   menu.addAction("打个招呼"): self.poke,
                   menu.addAction("继续动画" if self._paused else "暂停动画"): lambda: self.set_paused(not self._paused),
                   menu.addAction("回到主屏"): self.reset_position,
                   menu.addAction("隐藏桌宠"): self.hide_pet}
        chosen = menu.exec(event.globalPos())
        if chosen in actions:
            actions[chosen]()

    def closeEvent(self, event) -> None:
        self._timer.stop()
        if self._bubble:
            self._bubble.close()
            self._bubble = None
        self._save_state()
        super().closeEvent(event)

    def _frame(self, path: Path) -> QPixmap:
        if path not in self._cache:
            if path.suffix.lower() == ".svg":
                raster = self._window_size() * 2
                if raster.width() > 2048 or raster.height() > 2048:
                    raster.scale(2048, 2048, Qt.AspectRatioMode.KeepAspectRatio)
                pixmap = QPixmap(raster)
                pixmap.fill(Qt.GlobalColor.transparent)
                painter = QPainter(pixmap)
                QSvgRenderer(str(path)).render(painter)
                painter.end()
            else:
                pixmap = QPixmap(str(path))
            cost = pixmap.width() * pixmap.height() * 4
            while self._cache and (len(self._cache) >= 16 or sum(frame.width() * frame.height() * 4 for frame in self._cache.values()) + cost > 64 * 1024 * 1024):
                self._cache.pop(next(iter(self._cache)))
            self._cache[path] = pixmap
        return self._cache[path]

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setOpacity(self._settings.opacity)
        animation = self.pack.animations.get(self._animation, self.pack.animations["idle"])
        now = self._paused_at if self._paused else time.monotonic()
        elapsed = max(0, now - self._animation_started)
        count = animation.sprite.count if animation.sprite else len(animation.frames)
        frame = int(elapsed * animation.fps)
        frame = frame % count if animation.loop else min(frame, count - 1)
        path = animation.frames[0] if animation.sprite else animation.frames[frame]
        pixmap = self._frame(path)
        source = QRectF(pixmap.rect())
        if animation.sprite:
            sprite = animation.sprite
            source = QRectF((frame % sprite.columns) * sprite.frame_width, (frame // sprite.columns) * sprite.frame_height, sprite.frame_width, sprite.frame_height)
        painter.save()
        painter.translate(self.width() / 2, self.height() / 2)
        if not self._settings.reduced_motion:
            painter.rotate(self._look_direction * 2)
            motion = animation.motion
            if motion == "bounce":
                painter.translate(0, -abs(math.sin(elapsed * 7)) * self.height() * 0.07)
            elif motion == "shake":
                painter.rotate(math.sin(elapsed * 20) * 3)
            elif motion == "breathe":
                factor = 1 + math.sin(elapsed * 2) * 0.012
                painter.scale(factor, factor)
        painter.drawPixmap(QRectF(-self.width() * 0.47, -self.height() * 0.47, self.width() * 0.94, self.height() * 0.94), pixmap, source)
        painter.restore()
        if self._settings.show_metrics and self._metrics:
            duration = self._metrics.get("game_time")
            remaining = self._metrics.get("mines_remaining")
            duration_text = f"{duration:.1f}s" if isinstance(duration, (int, float)) else "—"
            remaining_text = f"{remaining:g}" if isinstance(remaining, (int, float)) else "—"
            painter.setPen(QColor("#edf5ff"))
            painter.setBrush(QColor(21, 36, 59, 225))
            painter.drawRoundedRect(QRectF(9, self.height() - 28, self.width() - 18, 24), 8, 8)
            painter.setFont(QFont("Segoe UI", max(7, round(8 * self._settings.scale))))
            painter.drawText(QRectF(9, self.height() - 28, self.width() - 18, 24), Qt.AlignmentFlag.AlignCenter, f"{duration_text}  ·  ⚑ {remaining_text}")
        painter.end()
