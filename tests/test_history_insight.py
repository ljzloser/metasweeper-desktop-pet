from __future__ import annotations

from desktop_pet.history_insight import (
    GameContext,
    build_history_scopes,
    context_from_metrics,
    quote_for_stats,
    stats_from_row,
)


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


def test_scopes_prefer_exact_then_difficulty():
    scopes = build_history_scopes(GameContext(4, 0, 16, 16, 40), limit=50)
    assert len(scopes) == 2
    assert scopes[0].label == "中级标准 16×16/40雷"
    assert "level = ?" in scopes[0].sql
    assert "mode = ?" in scopes[0].sql
    assert "row = ?" in scopes[0].sql
    assert scopes[0].params[-1] == 50
    assert scopes[1].label == "中级"
    assert list(scopes[1].params) == [4, 50]


def test_scope_without_context_uses_recent_history():
    scopes = build_history_scopes(GameContext(), limit=10)
    assert len(scopes) == 1
    assert scopes[0].label == "全部"
    assert scopes[0].params == (10,)


def test_unknown_level_still_filters_by_known_board_shape():
    scopes = build_history_scopes(GameContext(None, 0, 16, 16, 40))
    assert len(scopes) == 1
    assert scopes[0].label == "同类标准 16×16/40雷"
    assert "level = ?" not in scopes[0].sql
    assert "row = ?" in scopes[0].sql


def test_stats_and_quote_include_win_rate_and_expected_bbbv():
    stats = stats_from_row(
        {"total": 50, "wins": 16, "avg_bbbv": 66.08, "avg_time": 13.3},
        "中级标准",
    )
    assert stats.win_rate == 32
    quote = quote_for_stats(stats)
    assert "最近 50 局中级标准记录" in quote
    assert "胜率约 32%" in quote
    assert "预计 3BV 约 66" in quote


def test_small_sample_is_marked_as_reference():
    stats = stats_from_row({"total": 2, "wins": 1, "avg_bbbv": 40}, "初级")
    quote = quote_for_stats(stats)
    assert "只有 2 局" in quote
    assert "先当个参考" in quote


def test_empty_history_has_actionable_fallback():
    quote = quote_for_stats(stats_from_row(None, "高级"))
    assert "还没有同类结算" in quote
    assert "先打几局" in quote


def test_missing_bbbv_is_not_fabricated():
    stats = stats_from_row({"total": 10, "wins": 5}, "中级")
    quote = quote_for_stats(stats)
    assert "胜率约 50%" in quote
    assert "3BV" not in quote
