"""Deterministic action arbitration, independent of Qt and the host."""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any


@dataclass(frozen=True)
class Action:
    animation: str
    text: str = ""
    priority: int = 10
    duration: float = 1.5


class BehaviorEngine:
    def __init__(self, reactions: dict[str, Any]) -> None:
        self.reactions = reactions
        self.base = "idle"
        self.current = Action("idle", duration=0)
        self.until = 0.0
        self.cooldowns: dict[str, float] = {}

    def trigger(self, name: str, now: float) -> Action | None:
        rule = self.reactions.get(name)
        if not rule or now < self.cooldowns.get(name, 0):
            return None
        action = Action(str(rule["animation"]), str(rule.get("text", "")),
                        int(rule.get("priority", 10)), float(rule.get("duration", 1.5)))
        if now < self.until and action.priority < self.current.priority:
            return None
        self.current = action
        self.until = now + action.duration
        self.cooldowns[name] = now + float(rule.get("cooldown", 1))
        return action

    def settle(self, now: float) -> str:
        if now >= self.until:
            self.current = Action(self.base, duration=0)
        return self.current.animation

    def reset(self) -> None:
        self.cooldowns.clear()
        self.until = 0
        self.current = Action(self.base, duration=0)


class MetricRules:
    def __init__(self, rules: list[dict[str, Any]]) -> None:
        self.rules = rules
        self.previous: dict[str, float] = {}
        self.fired: set[int] = set()

    def update(self, metrics: dict[str, Any]) -> list[str]:
        events = []
        phase = metrics.get("phase")
        for index, rule in enumerate(self.rules):
            value = metrics.get(rule["metric"])
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                continue
            threshold = float(rule["threshold"])
            required_phase = str(rule.get("phase", "live"))
            if required_phase != "any" and required_phase != phase:
                continue
            operator = str(rule.get("operator", ">="))
            passed = {">=": value >= threshold, ">": value > threshold,
                      "<=": value <= threshold, "<": value < threshold}.get(operator, False)
            if index not in self.fired and passed:
                self.fired.add(index)
                events.append(str(rule["event"]))
        return events

    def reset(self) -> None:
        self.previous.clear()
        self.fired.clear()
