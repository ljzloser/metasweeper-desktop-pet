from desktop_pet.behavior import BehaviorEngine, MetricRules


def test_priority_cooldown_and_settle():
    engine = BehaviorEngine({
        "win": {"animation": "win", "priority": 100, "duration": 5, "cooldown": 10},
        "click": {"animation": "poke", "priority": 5},
    })
    engine.base = "idle"
    assert engine.trigger("win", 10).animation == "win"
    assert engine.trigger("click", 11) is None
    assert engine.trigger("win", 16) is None
    assert engine.settle(16) == "idle"
    engine.reset()
    assert engine.trigger("win", 16).animation == "win"


def test_missing_rule_is_ignored():
    assert BehaviorEngine({}).trigger("anything", 10) is None


def test_metrics_are_once_per_round_and_phase_limited():
    rules = MetricRules([{"metric": "game_time", "threshold": 10, "event": "encourage"}])
    assert rules.update({"phase": "replay", "game_time": 11}) == []
    assert rules.update({"phase": "live", "game_time": None}) == []
    assert rules.update({"phase": "live", "game_time": 9}) == []
    assert rules.update({"phase": "live", "game_time": 10}) == ["encourage"]
    assert rules.update({"phase": "live", "game_time": 20}) == []
    rules.reset()
    assert rules.update({"phase": "live", "game_time": 11}) == ["encourage"]


def test_metric_operator_and_any_phase():
    rules = MetricRules([{"metric": "remaining", "threshold": 5, "operator": "<", "event": "near", "phase": "any"}])
    assert rules.update({"phase": "finished", "remaining": 5}) == []
    assert rules.update({"phase": "finished", "remaining": 4}) == ["near"]
