from __future__ import annotations

from desktop_pet.history_insight import (
    GameContext,
    HistoryRecord,
    build_history_query,
    comparison_for_forecast,
    context_from_metrics,
    forecast_next_game,
    quote_for_forecast,
    records_from_rows,
    sample_bbbv_for_round,
    start_quote_for_forecast,
    summary_for_forecast,
)


def _make_rows(
    outcomes: list[bool],
    *,
    bbbv: float | None = 66.0,
    bbbv_solved_loss: float | None = 18.0,
    rtime_win: float = 22.0,
    rtime_loss: float = 6.0,
    start_ts: float = 1_700_000_000.0,
    gap: float = 30.0,
) -> list[dict]:
    rows = []
    ts = start_ts
    for idx, won in enumerate(outcomes, start=1):
        duration = rtime_win if won else rtime_loss
        rows.append({
            "replay_id": idx,
            "game_state": 6 if won else 5,
            "bbbv": bbbv,
            "bbbv_solved": bbbv if won else bbbv_solved_loss,
            "rtime": duration,
            "start_time": ts,
            "end_time": ts + duration,
            "cl": 80,
            "ce": 60,
        })
        ts += duration + gap
    return list(reversed(rows))


def test_context_uses_only_supported_integer_metrics():
    context = context_from_metrics({
        "level": 4,
        "mode": 0,
        "rows": 16,
        "cols": 16,
        "mines": 40,
        "bbbv": 66,
    })
    assert context == GameContext(4, 0, 16, 16, 40)
    assert context_from_metrics({"level": True, "rows": 16.0}) == GameContext()
    assert context_from_metrics({"level": 0, "mode": 99, "rows": 16, "cols": 16, "mines": 40}) == GameContext(
        None, None, 16, 16, 40
    )


def test_query_strictly_requires_both_level_and_mode():
    assert build_history_query(GameContext()) is None
    assert build_history_query(GameContext(level=4, mode=None, rows=16, cols=16, mines=40)) is None
    assert build_history_query(GameContext(level=None, mode=0, rows=16, cols=16, mines=40)) is None

    query = build_history_query(GameContext(4, 5, 16, 16, 40), limit=150)
    assert query is not None
    assert query.label == "中级经典无猜 16×16/40雷"
    assert "game_state IN (5, 6)" in query.sql
    assert "level = ?" in query.sql
    assert "mode = ?" in query.sql
    assert "row = ?" in query.sql
    assert "column = ?" in query.sql
    assert "mine_num = ?" in query.sql
    assert "bbbv_solved" in query.sql
    assert "ORDER BY replay_id DESC LIMIT ?" in query.sql
    assert query.params == (4, 5, 16, 16, 40, 150)


def test_query_allows_level_and_mode_without_board_shape():
    query = build_history_query(GameContext(5, 0), limit=80)
    assert query is not None
    assert query.label == "高级标准"
    assert "level = ?" in query.sql
    assert "mode = ?" in query.sql
    assert "row = ?" not in query.sql
    assert query.params == (5, 0, 80)


def test_records_from_rows_excludes_unfinished_and_assisted_joking_states():
    rows = [
        {"replay_id": 14, "game_state": 8, "bbbv": 180, "bbbv_solved": 180, "rtime": 12.0},  # jowin, excluded
        {"replay_id": 13, "game_state": 7, "bbbv": 170, "bbbv_solved": 40, "rtime": 5.0},   # jofail, excluded
        {"replay_id": 12, "game_state": 6, "bbbv": 70, "bbbv_solved": 70, "rtime": 25.0, "end_time": 1_700_000_500_000},
        {"replay_id": 11, "game_state": 3, "bbbv": 60, "bbbv_solved": 10, "rtime": 4.0},    # playing, excluded
        {"replay_id": 10, "game_state": 5, "bbbv": 65, "bbbv_solved": 0, "rtime": 1.2, "end_time": 1_700_000_000_000},
    ]
    records = records_from_rows(rows)
    assert [r.replay_id for r in records] == [10, 12]
    assert [r.won for r in records] == [False, True]
    assert records[0].bbbv_solved == 0.0
    assert records[0].end_time == 1_700_000_000.0
    assert records[1].end_time == 1_700_000_500.0


def test_rolling_forecast_tracks_upward_regime_shift_beyond_flat_average():
    rows = _make_rows([False] * 20 + [True] * 10)
    records = records_from_rows(rows)
    forecast = forecast_next_game(records, "高级标准", level=5)

    assert forecast.sample_count == 30
    assert forecast.wins == 10
    assert round(forecast.baseline_win_rate, 1) == 33.3
    assert forecast.predicted_win_rate > forecast.baseline_win_rate + 20.0
    assert forecast.win_trend == "up"
    assert forecast.win_brier_skill is not None and forecast.win_brier_skill >= 0.0
    assert forecast.streak == 10
    assert forecast.confidence == "high"
    assert forecast.predicted_bbbv_solved is not None and forecast.predicted_bbbv_solved > 40.0

    quote = quote_for_forecast(forecast)
    assert "滚动推断" in quote
    assert "高级标准" in quote
    assert "高于均值 33%" in quote
    assert "10 连胜" in quote


def test_loss_streak_and_predicted_bbbv_adjust_win_probability():
    import random

    # Longer loss streak monotonically increases base_predicted_win_rate.
    short_loss = forecast_next_game(
        records_from_rows(_make_rows([True] * 10 + [False] * 2)),
        "中级标准",
        level=4,
        rng=random.Random(1),
    )
    long_loss = forecast_next_game(
        records_from_rows(_make_rows([True] * 10 + [False] * 8)),
        "中级标准",
        level=4,
        rng=random.Random(1),
    )
    assert long_loss.streak == -8
    assert long_loss.base_predicted_win_rate > short_loss.base_predicted_win_rate

    # Lower sampled 3BV gives higher predicted win rate and shorter expected win time.
    from dataclasses import replace
    from desktop_pet.history_insight import _adjust_prob_for_bbbv

    p_easy = _adjust_prob_for_bbbv(0.30, 120.0, 170.0, 23.0)
    p_mid = _adjust_prob_for_bbbv(0.30, 170.0, 170.0, 23.0)
    p_hard = _adjust_prob_for_bbbv(0.30, 215.0, 170.0, 23.0)
    assert p_easy > p_mid > p_hard

    quote = quote_for_forecast(long_loss)
    assert "连输 8 局" in quote


def test_speed_and_decomposed_win_time_track_improvement():
    # Speed improves steadily from 2.0 3BV/s to ~4.2 3BV/s on ~160 3BV boards.
    records = [
        HistoryRecord(
            replay_id=i + 1,
            won=True,
            bbbv=160.0,
            bbbv_solved=160.0,
            rtime=160.0 / (2.0 + i * 0.2),
        )
        for i in range(12)
    ]
    forecast = forecast_next_game(records, "高级标准", level=5)
    assert forecast.predicted_bbbvs is not None and forecast.predicted_bbbvs > 3.5
    assert forecast.bbbvs_trend == "faster"
    assert forecast.bbbvs_skill is not None and forecast.bbbvs_skill > 0.2
    assert forecast.predicted_win_time is not None and forecast.predicted_win_time < 48.0
    assert forecast.win_time_low is not None and forecast.win_time_high is not None
    assert forecast.win_time_low < forecast.predicted_win_time < forecast.win_time_high
    assert forecast.win_time_trend == "faster"
    assert "3BV/s↑" in quote_for_forecast(forecast)


def test_bbbv_prior_and_iid_guardrail():
    # Empty Expert history uses theoretical difficulty prior & band probabilities.
    prior_only = forecast_next_game([], "高级标准", level=5)
    assert prior_only.predicted_bbbv == 168.0
    assert prior_only.bbbv_prob_low is not None and prior_only.bbbv_prob_high is not None
    assert "理论分布" in quote_for_forecast(prior_only)

    # Purely alternating/uncorrelated 3BV sequence stays anchored near the posterior mean (no gambler's fallacy).
    oscillating = [150, 185, 145, 190, 155, 180, 148, 188, 152, 184, 150, 186]
    records = [
        HistoryRecord(replay_id=i + 1, won=True, bbbv=float(b), bbbv_solved=float(b), rtime=60.0)
        for i, b in enumerate(oscillating)
    ]
    fc = forecast_next_game(records, "高级标准", level=5)
    assert fc.predicted_bbbv is not None
    assert 160.0 <= fc.predicted_bbbv <= 176.0


def test_small_empty_and_missing_context_fallbacks():
    missing_quote = quote_for_forecast(None)
    assert "跨模式" in missing_quote
    assert "等待同难度同模式" in summary_for_forecast(None)

    empty = forecast_next_game([], "初级标准")
    assert empty.confidence == "none"
    assert "还没有初级标准记录" in quote_for_forecast(empty)

    small_records = records_from_rows(_make_rows([True, False, True], bbbv=None, bbbv_solved_loss=None))
    small = forecast_next_game(small_records, "初级标准")
    assert small.confidence == "low"
    quote = quote_for_forecast(small)
    assert "只有 3 局" in quote
    assert "3BV" not in quote


def test_start_quote_and_finish_comparison_cover_win_and_loss():
    rows = _make_rows([False] * 5 + [True] * 10, bbbv=66.0, rtime_win=24.0)
    forecast = forecast_next_game(records_from_rows(rows), "中级标准", level=4)

    start_text = start_quote_for_forecast(forecast)
    assert "开局预测（中级标准）" in start_text
    assert "胜率" in start_text
    assert "3BV/s" in start_text

    win_compare = comparison_for_forecast(
        forecast,
        {"result_state": "win", "rtime": 20.0, "bbbv": 64.0, "bbbv_solved": 64.0, "bbbvs": 3.2},
    )
    assert "预测复盘" in win_compare
    assert "实测胜利" in win_compare
    assert "预测胜率" in win_compare
    assert "快" in win_compare
    assert "3.20 3BV/s" in win_compare

    loss_compare = comparison_for_forecast(
        forecast,
        {"result_state": "fail", "rtime": 8.5, "bbbv": 85.0, "bbbv_solved": 25.0},
    )
    assert "预测复盘" in loss_compare
    assert "实测失败" in loss_compare
    assert "推进 25/85 3BV" in loss_compare
    assert "偏大" in loss_compare
    assert start_quote_for_forecast(None) == ""
    assert comparison_for_forecast(None, {"result_state": "win", "rtime": 20.0}) == ""


def test_sampled_bbbv_varies_across_rounds_within_posterior_distribution():
    import random

    base = forecast_next_game([], "高级标准", level=5, rng=random.Random(1))
    rng = random.Random(42)
    draws = [round(sample_bbbv_for_round(base, rng=rng).sampled_bbbv) for _ in range(20)]
    assert len(set(draws)) >= 10
    assert min(draws) >= 100 and max(draws) <= 230
