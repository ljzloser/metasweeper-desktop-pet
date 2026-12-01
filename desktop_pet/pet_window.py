"""Frameless, transparent, always-on-top desktop pet window."""
from __future__ import annotations

import math
import random
import time
from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QMenu, QWidget

from .model import (
    PetMood,
    PetSettings,
    PetState,
    PetStateStore,
    clamp_position,
    default_position,
)

# Drawing space; the whole pet is rendered in these coordinates and then
# scaled to the configured window size.
_CANVAS = 188.0
_BODY_R = 60.0
_BODY_Y = 6.0


class SpeechBubble(QWidget):
    """Tiny click-through bubble shown above the pet."""

    def __init__(self) -> None:
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowType.ToolTip
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._text = ""
        self._font = QFont("Microsoft YaHei UI", 9)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)

    def show_message(self, text: str, anchor: QWidget, duration_ms: int = 3500) -> None:
        self._text = text
        metrics = QFontMetrics(self._font)
        bounds = metrics.boundingRect(
            QRect(0, 0, 260, 1000),
            Qt.TextFlag.TextWordWrap,
            text,
        )
        width = max(96, min(260, bounds.width() + 30))
        height = bounds.height() + 30
        self.resize(width, height)

        anchor_point = anchor.mapToGlobal(QPoint(anchor.width() // 2, 0))
        x = anchor_point.x() - width // 2
        y = anchor_point.y() - height + 2

        screen = anchor.screen() or QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            if y < area.top():
                bottom = anchor.mapToGlobal(QPoint(0, anchor.height()))
                y = bottom.y() - 2
            x = min(max(x, area.left()), area.right() - width + 1)
            y = min(max(y, area.top()), area.bottom() - height + 1)

        self.move(x, y)
        self.show()
        self.raise_()
        self.update()
        self._hide_timer.start(max(800, duration_ms))

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        body = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 11.0)
        path = QPainterPath()
        path.addRoundedRect(body, 10.0, 10.0)

        painter.setPen(QPen(QColor("#cfc6ae"), 1.2))
        painter.setBrush(QColor(255, 253, 245, 245))
        painter.drawPath(path)

        tail = QPainterPath()
        tail.moveTo(self.width() / 2.0 - 7.0, self.height() - 10.0)
        tail.lineTo(self.width() / 2.0 + 7.0, self.height() - 10.0)
        tail.lineTo(self.width() / 2.0, self.height() - 1.0)
        tail.closeSubpath()
        painter.setPen(QPen(QColor("#cfc6ae"), 1.2))
        painter.setBrush(QColor(255, 253, 245, 245))
        painter.drawPath(tail)

        painter.setPen(QColor("#3a3326"))
        painter.setFont(self._font)
        painter.drawText(
            QRectF(14.0, 9.0, self.width() - 28.0, self.height() - 28.0),
            Qt.AlignmentFlag.AlignLeft
            | Qt.AlignmentFlag.AlignVCenter
            | Qt.TextFlag.TextWordWrap,
            self._text,
        )


class PetWindow(QWidget):
    """A small drawn mine with a face, living on the desktop."""

    poked = Signal()

    def __init__(self, state_path: Path, settings: PetSettings) -> None:
        super().__init__(None)
        self._store = PetStateStore(state_path)
        self._state = self._store.load()
        self._settings = settings

        self._mood = PetMood.IDLE
        self._mood_started = time.monotonic()
        self._mood_until = 0.0
        self._last_activity = time.monotonic()
        self._next_blink = self._last_activity + random.uniform(2.5, 5.5)
        self._blink_until = 0.0
        self._poke_at = -10.0
        self._paused = False
        self._dragging = False
        self._drag_offset: QPoint | None = None
        self._drag_origin: QPoint | None = None
        self._bubble: SpeechBubble | None = None

        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

        self._apply_window_flags()
        self.resize(self._window_size())
        self._restore_position()
        self._timer.start(self._interval())

    # ── public API ────────────────────────────────────────────────────

    @property
    def mood(self) -> PetMood:
        return self._mood

    @property
    def paused(self) -> bool:
        return self._paused

    def show_pet(self) -> None:
        self._last_activity = time.monotonic()
        if self._mood == PetMood.SLEEP:
            self._mood = PetMood.IDLE
        self._clamp_to_screen()
        self.show()
        self.raise_()
        self.update()

    def hide_pet(self) -> None:
        if self._bubble is not None:
            self._bubble.hide()
        self.hide()
        self._save_state()

    def close_pet(self) -> None:
        self._timer.stop()
        if self._bubble is not None:
            self._bubble.close()
            self._bubble = None
        self._save_state()
        self.close()
        self.deleteLater()

    def set_mood(self, mood: PetMood, duration_ms: int = 0) -> None:
        now = time.monotonic()
        self._last_activity = now
        if mood == self._mood and duration_ms == 0 and now < self._mood_until:
            # A status event can arrive after the finished event. Keep the
            # timed win/lose reaction instead of clearing its deadline.
            return
        self._mood = mood
        self._mood_started = now
        self._mood_until = now + duration_ms / 1000.0 if duration_ms > 0 else 0.0
        self.update()

    def say(self, text: str, duration_ms: int = 3500) -> None:
        if not text or not self._settings.speech_bubble:
            return
        if self._bubble is None:
            self._bubble = SpeechBubble()
        self._bubble.show_message(text, self, duration_ms)

    def poke(self) -> None:
        self._poke_at = time.monotonic()
        self._last_activity = self._poke_at
        if self._mood == PetMood.SLEEP:
            self._mood = PetMood.IDLE
        self.update()

    def set_paused(self, paused: bool) -> None:
        self._paused = paused
        if paused:
            self._timer.stop()
        else:
            self._timer.start(self._interval())
        self.update()

    def reset_position(self) -> None:
        screen = self._screen_for_widget()
        if screen is None:
            return
        self.move(default_position(self.size(), screen.availableGeometry()))
        self._save_state()
        self.update()

    def apply_settings(self, settings: PetSettings) -> None:
        was_visible = self.isVisible()
        self._settings = settings
        self._apply_window_flags()
        self.resize(self._window_size())
        self._clamp_to_screen()
        self._timer.setInterval(self._interval())
        if not self._paused and not self._timer.isActive():
            self._timer.start(self._interval())
        if was_visible:
            self.show()
            self.raise_()
        if not settings.speech_bubble and self._bubble is not None:
            self._bubble.hide()
        self.update()

    # ── geometry / state ──────────────────────────────────────────────

    def _interval(self) -> int:
        return max(16, int(1000 / max(8, self._settings.animation_fps)))

    def _window_size(self) -> QSize:
        side = max(72, int(round(_CANVAS * self._settings.scale)))
        return QSize(side, side)

    def _apply_window_flags(self) -> None:
        flags = (
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        if self._settings.always_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        if self._settings.click_through:
            flags |= Qt.WindowType.WindowTransparentForInput
        self.setWindowFlags(flags)

    def _screen_by_name(self, name: str):
        screens = QGuiApplication.screens()
        for screen in screens:
            if screen.name() == name:
                return screen
        return QGuiApplication.primaryScreen()

    def _screen_for_widget(self):
        center = self.frameGeometry().center()
        return (
            QGuiApplication.screenAt(center)
            or self.screen()
            or QGuiApplication.primaryScreen()
        )

    def _restore_position(self) -> None:
        screen = self._screen_by_name(self._state.screen)
        if screen is None:
            return
        area = screen.availableGeometry()
        if self._state.x is None or self._state.y is None:
            position = default_position(self.size(), area)
        else:
            position = clamp_position(
                QPoint(self._state.x, self._state.y),
                self.size(),
                area,
            )
        self.move(position)

    def _clamp_to_screen(self) -> None:
        screen = self._screen_for_widget()
        if screen is None:
            return
        self.move(
            clamp_position(self.pos(), self.size(), screen.availableGeometry())
        )

    def _save_state(self) -> None:
        geometry = self.frameGeometry()
        screen = self._screen_for_widget()
        self._state = PetState(
            x=geometry.x(),
            y=geometry.y(),
            screen=screen.name() if screen is not None else "",
        )
        try:
            self._store.save(self._state)
        except OSError:
            # Position persistence is best-effort; never break the pet.
            pass

    # ── animation clock ───────────────────────────────────────────────

    def _tick(self) -> None:
        now = time.monotonic()
        if self._mood_until and now >= self._mood_until:
            self._mood = PetMood.IDLE
            self._mood_until = 0.0
        if (
            self._mood in (PetMood.IDLE, PetMood.PLAYING)
            and self._settings.idle_sleep_minutes > 0
            and now - self._last_activity
            >= self._settings.idle_sleep_minutes * 60
        ):
            self._mood = PetMood.SLEEP
        if now >= self._next_blink:
            self._blink_until = now + 0.14
            self._next_blink = now + random.uniform(2.5, 6.0)
        self.update()

    def _blink_factor(self, now: float) -> float:
        return 0.08 if now < self._blink_until else 1.0

    def _poke_progress(self, now: float) -> float | None:
        progress = (now - self._poke_at) / 0.42
        return progress if 0.0 <= progress <= 1.0 else None

    # ── mouse / menu ──────────────────────────────────────────────────

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = (
                event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            )
            self._drag_origin = event.globalPosition().toPoint()
            self._dragging = False
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            position = event.globalPosition().toPoint()
            if (
                self._drag_origin is not None
                and (position - self._drag_origin).manhattanLength() > 4
            ):
                self._dragging = True
            self.move(position - self._drag_offset)
            if self._bubble is not None:
                self._bubble.hide()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.button() == Qt.MouseButton.LeftButton and self._drag_offset is not None:
            was_dragging = self._dragging
            self._drag_offset = None
            self._drag_origin = None
            self._dragging = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self._clamp_to_screen()
            self._save_state()
            self._last_activity = time.monotonic()
            if not was_dragging:
                self.poke()
                self.poked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802 - Qt API
        menu = QMenu(self)
        poke_action = menu.addAction("打个招呼")
        pause_action = menu.addAction("继续动画" if self._paused else "暂停动画")
        reset_action = menu.addAction("重置位置")
        menu.addSeparator()
        hide_action = menu.addAction("隐藏桌宠")
        chosen = menu.exec(event.globalPos())
        if chosen is poke_action:
            self.poke()
            self.poked.emit()
        elif chosen is pause_action:
            self.set_paused(not self._paused)
        elif chosen is reset_action:
            self.reset_position()
        elif chosen is hide_action:
            self.hide_pet()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._timer.stop()
        if self._bubble is not None:
            self._bubble.close()
            self._bubble = None
        self._save_state()
        super().closeEvent(event)

    # ── painting ──────────────────────────────────────────────────────

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.setOpacity(max(0.0, min(1.0, self._settings.opacity)))

        width = self.width()
        height = self.height()
        painter.translate(width / 2.0, height / 2.0)
        factor = min(width, height) / _CANVAS
        painter.scale(factor, factor)

        now = time.monotonic()
        self._paint_pet(painter, now, now - self._mood_started)

    def _paint_pet(self, painter: QPainter, now: float, elapsed: float) -> None:
        mood = self._mood
        painter.save()

        if mood == PetMood.LOSE:
            decay = max(0.0, 1.0 - elapsed / 1.2)
            painter.translate(math.sin(elapsed * 38.0) * 3.0 * decay, 0.0)
        elif mood == PetMood.WIN:
            decay = max(0.0, 1.0 - elapsed / 2.5)
            painter.translate(0.0, -abs(math.sin(elapsed * 7.0)) * 12.0 * decay)
        elif mood == PetMood.IDLE:
            painter.translate(0.0, math.sin(now * 2.1) * 2.0)
        elif mood == PetMood.PLAYING:
            painter.translate(0.0, math.sin(now * 4.8) * 1.5)
        else:
            painter.translate(0.0, math.sin(now * 1.2) * 1.0)

        poke = self._poke_progress(now)
        if poke is not None:
            squash = math.sin(poke * math.pi)
            painter.translate(0.0, _BODY_Y + _BODY_R)
            painter.scale(1.0 + 0.12 * squash, 1.0 - 0.10 * squash)
            painter.translate(0.0, -(_BODY_Y + _BODY_R))

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 42))
        painter.drawEllipse(
            QPointF(0.0, _BODY_Y + _BODY_R + 17.0),
            _BODY_R * 0.72,
            7.0,
        )

        self._paint_spikes(painter)
        self._paint_fuse(painter, now)
        self._paint_body(painter)
        self._paint_face(painter, now, elapsed)

        if mood == PetMood.WIN:
            self._paint_sparkles(painter, elapsed)
        elif mood == PetMood.SLEEP:
            self._paint_zzz(painter, now)

        painter.restore()

    def _paint_spikes(self, painter: QPainter) -> None:
        painter.save()
        painter.translate(0.0, _BODY_Y)
        painter.setPen(QPen(QColor("#12141a"), 1.1))
        painter.setBrush(QColor("#20242e"))
        for index in range(12):
            painter.save()
            painter.rotate(index * 30.0 + 15.0)
            path = QPainterPath()
            path.moveTo(-7.0, -_BODY_R + 6.0)
            path.lineTo(0.0, -_BODY_R - 11.0)
            path.lineTo(7.0, -_BODY_R + 6.0)
            path.closeSubpath()
            painter.drawPath(path)
            painter.restore()
        painter.restore()

    def _paint_fuse(self, painter: QPainter, now: float) -> None:
        path = QPainterPath(QPointF(5.0, _BODY_Y - _BODY_R + 4.0))
        path.cubicTo(10.0, -70.0, 26.0, -66.0, 24.0, -84.0)
        painter.setPen(
            QPen(
                QColor("#b08a3e"),
                5.0,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
        )
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

        spark_radius = 3.6 + 1.2 * math.sin(now * 9.0)
        glow = QRadialGradient(QPointF(24.0, -84.0), 13.0)
        glow.setColorAt(0.0, QColor(255, 190, 60, 185))
        glow.setColorAt(1.0, QColor(255, 190, 60, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(QPointF(24.0, -84.0), 13.0, 13.0)
        painter.setBrush(QColor("#ffcc33"))
        painter.drawEllipse(QPointF(24.0, -84.0), spark_radius, spark_radius)

    def _paint_body(self, painter: QPainter) -> None:
        rect = QRectF(
            -_BODY_R,
            _BODY_Y - _BODY_R,
            _BODY_R * 2.0,
            _BODY_R * 2.0,
        )
        gradient = QRadialGradient(
            QPointF(-22.0, _BODY_Y - 24.0),
            _BODY_R * 1.55,
        )
        gradient.setColorAt(0.0, QColor("#7b8499"))
        gradient.setColorAt(0.45, QColor("#454c5e"))
        gradient.setColorAt(1.0, QColor("#1b1e26"))
        painter.setPen(QPen(QColor("#101218"), 2.4))
        painter.setBrush(gradient)
        painter.drawEllipse(rect)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 45))
        painter.drawEllipse(QRectF(-40.0, -38.0, 30.0, 17.0))

    def _paint_face(self, painter: QPainter, now: float, elapsed: float) -> None:
        mood = self._mood
        eye_y = _BODY_Y - 8.0
        eye_dx = 21.0
        eye_w = 15.0
        eye_h = 19.0

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 143, 163, 80))
        painter.drawEllipse(QPointF(-36.0, _BODY_Y + 14.0), 9.0, 5.5)
        painter.drawEllipse(QPointF(36.0, _BODY_Y + 14.0), 9.0, 5.5)

        if mood in (PetMood.WIN, PetMood.SLEEP):
            painter.setPen(
                QPen(
                    QColor("#14161d"),
                    3.4,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                )
            )
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for direction in (-1.0, 1.0):
                path = QPainterPath()
                x = direction * eye_dx
                if mood == PetMood.WIN:
                    path.moveTo(x - 7.0, eye_y + 3.0)
                    path.quadTo(x, eye_y - 6.0, x + 7.0, eye_y + 3.0)
                else:
                    path.moveTo(x - 7.0, eye_y - 1.0)
                    path.quadTo(x, eye_y + 6.0, x + 7.0, eye_y - 1.0)
                painter.drawPath(path)
        else:
            blink = self._blink_factor(now)
            if mood == PetMood.LOSE:
                eye_h *= 0.72
            height = eye_h * blink
            look_x = math.sin(now * 0.9) * 2.4 if mood == PetMood.PLAYING else 0.0
            look_y = 1.5 if mood == PetMood.PLAYING else 0.6

            for direction in (-1.0, 1.0):
                x = direction * eye_dx
                if blink < 0.2:
                    painter.setPen(
                        QPen(
                            QColor("#14161d"),
                            3.2,
                            Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap,
                        )
                    )
                    painter.drawLine(
                        QPointF(x - 7.0, eye_y),
                        QPointF(x + 7.0, eye_y),
                    )
                    continue
                painter.setPen(QPen(QColor("#14161d"), 1.2))
                painter.setBrush(QColor("#f7f3e8"))
                painter.drawEllipse(
                    QRectF(x - eye_w / 2.0, eye_y - height / 2.0, eye_w, height)
                )
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor("#1b1d26"))
                painter.drawEllipse(
                    QRectF(
                        x - 3.5 + look_x,
                        eye_y - 4.5 + look_y,
                        7.0,
                        9.0 * min(1.0, height / eye_h),
                    )
                )
                painter.setBrush(QColor(255, 255, 255, 210))
                painter.drawEllipse(
                    QPointF(x - 1.0 + look_x, eye_y - 2.5 + look_y),
                    1.3,
                    1.3,
                )

            if mood == PetMood.LOSE:
                painter.setPen(
                    QPen(
                        QColor("#14161d"),
                        2.4,
                        Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap,
                    )
                )
                painter.drawLine(
                    QPointF(-eye_dx - 8.0, eye_y - 10.0),
                    QPointF(-eye_dx + 6.0, eye_y - 15.0),
                )
                painter.drawLine(
                    QPointF(eye_dx + 8.0, eye_y - 10.0),
                    QPointF(eye_dx - 6.0, eye_y - 15.0),
                )

        mouth_y = _BODY_Y + 20.0
        if mood == PetMood.WIN:
            path = QPainterPath()
            path.moveTo(-14.0, mouth_y - 2.0)
            path.quadTo(0.0, mouth_y + 18.0, 14.0, mouth_y - 2.0)
            path.quadTo(0.0, mouth_y + 6.0, -14.0, mouth_y - 2.0)
            path.closeSubpath()
            painter.setPen(QPen(QColor("#14161d"), 1.4))
            painter.setBrush(QColor("#2a1116"))
            painter.drawPath(path)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#ff8fa3"))
            painter.drawEllipse(QPointF(0.0, mouth_y + 7.0), 6.0, 3.0)
        elif mood == PetMood.PLAYING:
            painter.setPen(QPen(QColor("#14161d"), 1.4))
            painter.setBrush(QColor("#2a1116"))
            painter.drawEllipse(QPointF(0.0, mouth_y + 2.0), 5.0, 6.0)
        elif mood == PetMood.LOSE:
            painter.setPen(
                QPen(
                    QColor("#14161d"),
                    2.6,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                )
            )
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawArc(
                QRectF(-11.0, mouth_y + 2.0, 22.0, 12.0),
                25 * 16,
                130 * 16,
            )
        elif mood == PetMood.SLEEP:
            painter.setPen(QPen(QColor("#14161d"), 1.4))
            painter.setBrush(QColor("#2a1116"))
            painter.drawEllipse(QPointF(0.0, mouth_y + 1.0), 4.0, 4.5)
        else:
            painter.setPen(
                QPen(
                    QColor("#14161d"),
                    2.6,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                )
            )
            painter.setBrush(Qt.BrushStyle.NoBrush)
            path = QPainterPath()
            path.moveTo(-9.0, mouth_y - 2.0)
            path.quadTo(0.0, mouth_y + 9.0, 9.0, mouth_y - 2.0)
            painter.drawPath(path)

    def _paint_sparkles(self, painter: QPainter, elapsed: float) -> None:
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        for index in range(6):
            angle = index * math.pi / 3.0 + elapsed * 1.6
            radius = 78.0 + 6.0 * math.sin(elapsed * 5.0 + index)
            x = math.cos(angle) * radius
            y = _BODY_Y + math.sin(angle) * radius * 0.85
            alpha = int(150 + 80 * math.sin(elapsed * 6.0 + index))
            painter.setBrush(QColor(255, 214, 92, max(0, min(255, alpha))))
            painter.save()
            painter.translate(x, y)
            painter.rotate(elapsed * 120.0 + index * 20.0)
            star = QPainterPath()
            star.moveTo(0.0, -5.0)
            star.lineTo(1.4, -1.4)
            star.lineTo(5.0, 0.0)
            star.lineTo(1.4, 1.4)
            star.lineTo(0.0, 5.0)
            star.lineTo(-1.4, 1.4)
            star.lineTo(-5.0, 0.0)
            star.lineTo(-1.4, -1.4)
            star.closeSubpath()
            painter.drawPath(star)
            painter.restore()
        painter.restore()

    def _paint_zzz(self, painter: QPainter, now: float) -> None:
        painter.save()
        painter.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        for index in range(3):
            phase = (now * 0.45 + index / 3.0) % 1.0
            alpha = int(200 * (1.0 - phase))
            painter.setPen(QColor(220, 230, 255, max(0, alpha)))
            painter.drawText(
                QPointF(32.0 + phase * 16.0, -28.0 - phase * 36.0),
                "Z",
            )
        painter.restore()
