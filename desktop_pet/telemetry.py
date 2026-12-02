"""Normalize official, board-free host messages for declarative pet reactions."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping


STATUS_EVENTS = {
    "ready": "game.ready", "playing": "game.playing",
    "joking": "game.joking", "win": "game.win", "fail": "game.lose",
    "jowin": "game.win", "jofail": "game.lose", "study": "game.study",
    "show": "game.probability", "display": "game.replay",
    "showdisplay": "game.replay_probability",
}
WIRE_STATES = {
    1: "ready", 2: "playing", 3: "win", 4: "fail", 5: "show",
    6: "study", 7: "display", 8: "showdisplay",
}
FINISHED_STATES = (
    "ready", "study", "show", "playing", "joking", "fail", "win",
    "jofail", "jowin", "display", "showdisplay",
)
ACTIVE_STATES = frozenset({"playing", "joking", "show"})
TERMINAL_STATES = frozenset({"win", "fail", "jowin", "jofail"})
REPLAY_STATES = frozenset({"display", "showdisplay"})
POINTER_EVENTS = {
    1: "move", 2: "left", 3: "left_release", 4: "right",
    5: "right_release", 6: "chord", 7: "chord_release", 8: "preflag",
    9: "chord", 10: "left_toggle", 11: "right_toggle", 12: "chord_toggle",
}
FINISHED_METRICS = (
    "rtime", "left", "right", "double", "cl", "ce", "rce", "lce", "dce",
    "bbbv", "bbbv_solved", "zini", "flag", "path", "op", "isl", "pluck",
)


def _field(source: Any, name: str, default: Any = None) -> Any:
    if isinstance(source, Mapping):
        return source.get(name, default)
    return getattr(source, name, default)


def _number(value: Any) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if math.isfinite(value) else None


def _code(value: Any) -> Any:
    return value.value if isinstance(value, Enum) else value


@dataclass(frozen=True)
class PetEvent:
    name: str
    metrics: dict[str, Any] = field(default_factory=dict)
    text: str = ""


class TelemetryAdapter:
    """Stateful adapter; call only from the plugin thread, never read a board."""

    def __init__(self) -> None:
        self.metrics: dict[str, Any] = {}
        self.state = ""
        self.round_id = 0
        self.connected = False
        self._outcome = ""
        self._finished = False
        self._last_finish: tuple[Any, ...] | None = None
        self._status_timestamp = 0.0
        self._finished_timestamp = 0.0
        self._rules_fired: set[str] = set()
        self._reset_metrics()

    def _reset_metrics(self) -> None:
        self.metrics = {name: None for name in FINISHED_METRICS}
        self.metrics.update({
            "game_time": None, "progress": None, "bbbvs": None,
            "click_rate": None, "efficiency": None,
            "observed_left_presses": 0, "observed_right_presses": 0,
            "observed_chords": 0, "pointer_row": None, "pointer_col": None,
            "is_official": None, "is_fair": None,
            "round_id": self.round_id, "phase": "unavailable",
        })

    def _emit(self, name: str, text: str = "") -> PetEvent:
        return PetEvent(name, dict(self.metrics), text)

    def _new_round(self) -> None:
        self.round_id += 1
        self._outcome = ""
        self._finished = False
        self._last_finish = None
        self._finished_timestamp = 0.0
        self._rules_fired.clear()
        self._reset_metrics()

    def status(self, current: int | str | Any, last: int | str | None = None) -> list[PetEvent]:
        """Consume wire codes from GAME_EVENT_STATE_MAP, not GameBoardState."""
        if not isinstance(current, (int, str)):
            timestamp = _number(_field(current, "timestamp"))
            if timestamp is not None and timestamp > self._status_timestamp:
                self._status_timestamp = timestamp
            last = _field(current, "last_status", last)
            current = _field(current, "current_status")
        state = current if isinstance(current, str) else WIRE_STATES.get(current, "")
        if state not in STATUS_EVENTS:
            return []
        previous = self.state
        if state == previous:
            return []
        previous_round = self.round_id
        if state == "ready" or (
            state in ACTIVE_STATES
            and previous not in ACTIVE_STATES
            and (previous != "ready" or self._finished)
        ):
            self._new_round()
        elif state in REPLAY_STATES and previous not in REPLAY_STATES:
            self._new_round()
        self.state = state
        self.metrics["state"] = state
        self.metrics["phase"] = (
            "replay" if state in REPLAY_STATES else
            "finished" if state in TERMINAL_STATES else
            "live" if state in ACTIVE_STATES else "idle"
        )
        name = STATUS_EVENTS[state]
        if state in TERMINAL_STATES:
            if self._outcome == name:
                return []
            self._outcome = name
        events = []
        if self.round_id != previous_round:
            events.append(self._emit("round.reset"))
        events.append(self._emit(name))
        return events

    def mouse(self, event: Any) -> list[PetEvent]:
        """Raw input observations are not official effective-click statistics."""
        button = _code(_field(event, "button"))
        action = POINTER_EVENTS.get(button)
        if action is None:
            return []
        self.metrics["pointer_row"] = _number(_field(event, "row"))
        self.metrics["pointer_col"] = _number(_field(event, "col"))
        old_state = _code(_field(event, "old_state"))
        new_state = _code(_field(event, "new_state"))
        if button in (10, 11, 12):
            if old_state == new_state:
                action = "move"
            elif new_state in (5, 6):
                action = "chord"
            elif button == 10:
                action = "left" if new_state in (4, 7) else "left_release"
            elif button == 11:
                action = "right" if new_state in (2, 3) else "right_release"
            else:
                action = "chord_release"
        if new_state in (5, 6) and old_state not in (5, 6) and button != 1:
            action = "chord"
        counter = {
            "left": "observed_left_presses", "right": "observed_right_presses",
            "chord": "observed_chords",
        }.get(action)
        if counter and self.state in ACTIVE_STATES:
            self.metrics[counter] += 1
        return [self._emit(f"pointer.{action}")]

    def context(self, result: Any, synchronize_status: bool = True) -> list[PetEvent]:
        """Consume GetGameContextQuery or GetGameStatusQuery successful results."""
        if result is None or not _field(result, "success", True):
            return self.disconnect()
        state = _field(result, "game_status", "")
        if not synchronize_status:
            aliases = ({"playing", "joking"}, {"win", "jowin"}, {"fail", "jofail"})
            if state != self.state and not any({state, self.state} <= group for group in aliases):
                return []
            if state in STATUS_EVENTS:
                self.state = state
                self.metrics["state"] = state
            events = []
        else:
            events = self.status(state) if state else []
        self.connected = True
        self.metrics["connected"] = True
        for name in (
            "game_time", "mines_remaining", "rows", "cols", "mines", "level", "mode",
        ):
            self.metrics[name] = _number(_field(result, name))
        for name in ("level_name", "mode_name"):
            value = _field(result, name)
            self.metrics[name] = value if isinstance(value, str) else ""
        for name in ("is_official", "is_fair"):
            value = _field(result, name)
            self.metrics[name] = value if isinstance(value, bool) else None
        if not self._finished:
            self.metrics["bbbv"] = _number(_field(result, "bbbv"))
            replay = self.state in REPLAY_STATES
            self.metrics["rtime"] = _number(_field(result, "rtime")) if replay else None
            self.metrics["bbbv_solved"] = _number(_field(result, "bbbv_solved")) if replay else None
            progress = _number(_field(result, "progress")) if replay else None
            self.metrics["progress"] = progress if progress is not None and 0 <= progress <= 1 else None
        events.append(self._emit("metrics.updated"))
        return events

    def finished(self, event: Any) -> list[PetEvent]:
        """GameFinishedEvent uses GAME_STATE_ORDER indices, unlike status events."""
        code = _code(_field(event, "game_state"))
        if not isinstance(code, int) or isinstance(code, bool) or not 0 <= code < len(FINISHED_STATES):
            return []
        state = FINISHED_STATES[code]
        timestamp = _number(_field(event, "timestamp"))
        if (
            state in TERMINAL_STATES
            and self.state in ACTIVE_STATES | {"ready"}
            and timestamp is not None
            and 0 < timestamp < max(
                self._status_timestamp, self._finished_timestamp
            )
        ):
            return []
        fingerprint = (
            code, _field(event, "start_time"), _field(event, "end_time"),
            _field(event, "rtime"),
        )
        if self._last_finish == fingerprint:
            return []
        metrics = {name: _number(_field(event, name)) for name in FINISHED_METRICS}
        for name in ("is_official", "is_fair", "nf"):
            value = _field(event, name)
            metrics[name] = value if isinstance(value, bool) else None
        events = self.status(state)
        self.metrics.update(metrics)
        self.metrics["phase"] = "live" if state in ACTIVE_STATES else "finished"
        self.metrics["result_state"] = state
        self._finished = state not in ACTIVE_STATES
        self._last_finish = fingerprint
        self._finished_timestamp = timestamp or 0.0
        elapsed = self.metrics["rtime"]
        bbbv = self.metrics["bbbv"]
        solved = self.metrics["bbbv_solved"]
        clicks = self.metrics["cl"]
        effective = self.metrics["ce"]
        if elapsed is not None and elapsed > 0:
            self.metrics["bbbvs"] = solved / elapsed if solved is not None else None
            self.metrics["click_rate"] = clicks / elapsed if clicks is not None else None
        if clicks is not None and clicks > 0 and effective is not None:
            self.metrics["efficiency"] = effective / clicks
        if bbbv is not None and bbbv > 0 and solved is not None:
            self.metrics["progress"] = min(1.0, max(0.0, solved / bbbv))
        events = [PetEvent(item.name, dict(self.metrics), item.text) for item in events]
        summary = []
        if elapsed is not None:
            summary.append(f"用时 {elapsed:.2f} 秒")
        if clicks is not None:
            summary.append(f"点击 {clicks:g}")
        if solved is not None and bbbv is not None:
            summary.append(f"3BV {solved:g}/{bbbv:g}")
        events.append(self._emit("game.finished", " · ".join(summary)))
        return events

    def thresholds(self, rules: list[dict[str, Any]]) -> list[PetEvent]:
        """Emit each reached numeric threshold once per round; skip absent data."""
        events = []
        for index, rule in enumerate(rules):
            key = str(rule.get("id", index))
            metric = rule.get("metric")
            value = _number(self.metrics.get(metric))
            threshold = _number(rule.get("threshold"))
            if key in self._rules_fired or value is None or threshold is None:
                continue
            phase = rule.get("phase", "live")
            if phase != "any" and phase != self.metrics.get("phase"):
                continue
            operator = rule.get("operator", ">=")
            passed = {
                ">=": value >= threshold, ">": value > threshold,
                "<=": value <= threshold, "<": value < threshold,
            }.get(operator, False)
            name = rule.get("event")
            if passed and isinstance(name, str) and name:
                self._rules_fired.add(key)
                events.append(self._emit(name))
        return events

    def disconnect(self) -> list[PetEvent]:
        was_connected = self.connected
        self.connected = False
        self.state = ""
        self._outcome = ""
        self._finished = False
        self._last_finish = None
        self._status_timestamp = 0.0
        self._finished_timestamp = 0.0
        self._rules_fired.clear()
        self._reset_metrics()
        self.metrics["connected"] = False
        return [self._emit("host.disconnected")] if was_connected else []
