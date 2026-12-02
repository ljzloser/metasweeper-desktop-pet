from __future__ import annotations

from types import SimpleNamespace

import pytest

from desktop_pet.telemetry import TelemetryAdapter


def snapshot(state="playing", **values):
    fields = dict(
        success=True, game_status=state, game_time=12.0, rtime=0.0,
        mines_remaining=8, rows=9, cols=9, mines=10, bbbv=20,
        bbbv_solved=0, progress=None,
    )
    fields.update(values)
    return SimpleNamespace(**fields)


def finish(state=6, **values):
    fields = dict(
        game_state=state, rtime=12.0, bbbv=20, bbbv_solved=20,
        cl=24, ce=20, left=15, right=5, double=4,
        start_time=1, end_time=2,
    )
    fields.update(values)
    return SimpleNamespace(**fields)


@pytest.mark.parametrize("code,name", [
    (1, "game.ready"), (2, "game.playing"), (3, "game.win"),
    (4, "game.lose"), (5, "game.probability"), (6, "game.study"),
    (7, "game.replay"), (8, "game.replay_probability"),
])
def test_status_uses_actual_wire_map(code, name):
    adapter = TelemetryAdapter()
    assert adapter.status(code)[-1].name == name
    assert adapter.status(code) == []


@pytest.mark.parametrize("first", ["status", "finished"])
def test_outcomes_deduplicated_in_both_orders(first):
    adapter = TelemetryAdapter()
    adapter.status(2)
    if first == "status":
        events = adapter.status(3) + adapter.finished(finish())
    else:
        events = adapter.finished(finish()) + adapter.status(3)
    assert [event.name for event in events].count("game.win") == 1
    assert [event.name for event in events].count("game.finished") == 1
    assert adapter.finished(finish()) == []
    assert adapter.metrics["bbbvs"] == pytest.approx(20 / 12)


def test_live_placeholder_values_are_not_real_metrics():
    adapter = TelemetryAdapter()
    adapter.context(snapshot())
    assert adapter.metrics["rtime"] is None
    assert adapter.metrics["bbbv_solved"] is None
    assert adapter.metrics["progress"] is None
    assert adapter.metrics["game_time"] == 12
    assert adapter.metrics["bbbv"] == 20


def test_replay_progress_is_available():
    adapter = TelemetryAdapter()
    adapter.context(snapshot("display", rtime=12, bbbv_solved=10, progress=0.5))
    assert adapter.metrics["phase"] == "replay"
    assert adapter.metrics["progress"] == 0.5


def test_round_reset_clears_settlement_and_thresholds():
    adapter = TelemetryAdapter()
    adapter.status(2)
    adapter.finished(finish())
    adapter.context(snapshot("win"))
    assert adapter.metrics["rtime"] == 12
    adapter.status(1)
    assert adapter.metrics["rtime"] is None
    assert adapter.metrics["cl"] is None
    assert adapter.metrics["observed_left_presses"] == 0


def test_midround_assistance_transition_does_not_hide_final_result():
    adapter = TelemetryAdapter()
    adapter.status(2)
    events = adapter.finished(finish(2))
    assert not any(event.name == "game.lose" for event in events)
    assert adapter.metrics["phase"] == "live"
    events = adapter.finished(finish(8, end_time=3))
    assert [event.name for event in events] == ["game.win", "game.finished"]
    assert adapter.metrics["result_state"] == "jowin"
    assert adapter.status(3) == []


def test_new_game_after_interrupted_round_clears_metrics():
    adapter = TelemetryAdapter()
    adapter.status(2)
    adapter.finished(finish(0))
    adapter.status(2)
    assert adapter.metrics["cl"] is None


def test_mouse_counts_are_observed_not_official_and_exclude_replays():
    adapter = TelemetryAdapter()
    adapter.status(2)
    event = SimpleNamespace(button=2, row=3, col=4, old_state=1, new_state=4)
    assert adapter.mouse(event)[0].name == "pointer.left"
    assert adapter.metrics["observed_left_presses"] == 1
    assert adapter.metrics["left"] is None
    adapter.status("display")
    adapter.mouse(event)
    assert adapter.metrics["observed_left_presses"] == 0


def test_mouse_second_button_is_a_chord_not_a_flag():
    adapter = TelemetryAdapter()
    adapter.status(2)
    event = SimpleNamespace(button=4, row=3, col=4, old_state=4, new_state=5)
    assert adapter.mouse(event)[0].name == "pointer.chord"
    assert adapter.metrics["observed_chords"] == 1
    assert adapter.metrics["observed_right_presses"] == 0


def test_missing_and_nonfinite_metrics_never_trigger_rules():
    adapter = TelemetryAdapter()
    adapter.context(snapshot(game_time=float("nan")))
    rules = [{"metric": "game_time", "threshold": 10, "event": "milestone.time"}]
    assert adapter.thresholds(rules) == []
    adapter.context(snapshot(game_time=11))
    assert adapter.thresholds(rules)[0].name == "milestone.time"
    assert adapter.thresholds(rules) == []
    adapter.status("ready")
    adapter.context(snapshot(game_time=11))
    assert adapter.thresholds(rules)[0].name == "milestone.time"


def test_disconnect_clears_stale_metrics_and_deduplicates():
    adapter = TelemetryAdapter()
    adapter.context(snapshot())
    assert adapter.context(None)[0].name == "host.disconnected"
    assert adapter.metrics["game_time"] is None
    assert adapter.metrics["connected"] is False
    assert adapter.context(None) == []


def test_event_metrics_are_copies():
    adapter = TelemetryAdapter()
    event = adapter.context(snapshot())[0]
    adapter.metrics["game_time"] = 99
    assert event.metrics.get("game_time") != 99


def test_pending_pub_status_cannot_repeat_queried_victory():
    adapter = TelemetryAdapter()
    adapter.status(2)
    previous = dict(adapter.metrics)
    assert adapter.context(snapshot("win"), synchronize_status=False) == []
    assert adapter.metrics == previous
    assert adapter.status(2) == []
    events = adapter.finished(finish())
    assert [event.name for event in events].count("game.win") == 1
    assert adapter.status(3) == []


@pytest.mark.parametrize("wire,refined", [(2, "joking"), (3, "jowin"), (4, "jofail")])
def test_matching_alias_refines_without_reactions_or_round_reset(wire, refined):
    adapter = TelemetryAdapter()
    adapter.status(wire)
    previous_round = adapter.round_id
    events = adapter.context(snapshot(refined), synchronize_status=False)
    assert [event.name for event in events] == ["metrics.updated"]
    assert adapter.state == refined
    assert adapter.metrics["state"] == refined
    assert adapter.round_id == previous_round


def test_matching_snapshot_updates_without_duplicate_status():
    adapter = TelemetryAdapter()
    adapter.status(2)
    events = adapter.context(snapshot(game_time=15), synchronize_status=False)
    assert [event.name for event in events] == ["metrics.updated"]
    assert adapter.metrics["game_time"] == 15


@pytest.mark.parametrize("next_state", [1, 2])
def test_old_finished_after_new_round_is_rejected_using_host_timestamp(next_state):
    adapter = TelemetryAdapter()
    adapter.status(SimpleNamespace(current_status=2, last_status=1, timestamp=10))
    adapter.status(SimpleNamespace(current_status=1, last_status=2, timestamp=20))
    if next_state == 2:
        adapter.status(SimpleNamespace(current_status=2, last_status=1, timestamp=21))
    before = dict(adapter.metrics)
    assert adapter.finished(finish(timestamp=19)) == []
    assert adapter.metrics == before


def test_status_before_finished_still_keeps_summary_with_earlier_timestamp():
    adapter = TelemetryAdapter()
    adapter.status(SimpleNamespace(current_status=2, timestamp=10))
    adapter.status(SimpleNamespace(current_status=3, timestamp=21))
    events = adapter.finished(finish(timestamp=20))
    assert [event.name for event in events] == ["game.finished"]
    assert adapter.metrics["cl"] == 24
