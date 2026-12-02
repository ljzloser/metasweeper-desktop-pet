"""History-backed click insight with no board access."""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Mapping


LEVEL_NAMES = {3: "初级", 4: "中级", 5: "高级", 6: "自定义"}
MODE_NAMES = {
    0: "标准", 1: "UPK", 4: "Win7", 5: "经典无猜", 6: "强无猜",
    7: "弱无猜", 8: "准无猜", 9: "强可猜", 10: "弱可猜",
    11: "双击递归", 12: "标雷递归", 13: "双击标雷递归",
    14: "无猜双击递归", 15: "无猜标雷递归",
    16: "无猜双击标雷递归",
}
FINISHED_STATES = (5, 6, 7, 8)
WIN_STATES = (6, 8)
DEFAULT_SAMPLE_LIMIT = 50


@dataclass(frozen=True)
class GameContext:
    level: int | None = None
    mode: int | None = None
    rows: int | None = None
    cols: int | None = None
    mines: int | None = None


@dataclass(frozen=True)
class HistoryScope:
    label: str
    sql: str
    params: tuple[Any, ...]


@dataclass(frozen=True)
class HistoryStats:
    total: int
    wins: int
    avg_bbbv: float | None
    avg_time: float | None
    label: str

    @property
    def win_rate(self) -> float:
        return self.wins * 100.0 / self.total if self.total > 0 else 0.0


def _integer(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    rendered = float(value)
    return rendered if math.isfinite(rendered) else None


def context_from_metrics(metrics: Mapping[str, Any]) -> GameContext:
    """Build the history filter from board-free host metrics."""
    level = _integer(metrics.get("level"))
    mode = _integer(metrics.get("mode"))
    return GameContext(
        level=level if level in LEVEL_NAMES else None,
        mode=mode if mode in MODE_NAMES else None,
        rows=_integer(metrics.get("rows")),
        cols=_integer(metrics.get("cols")),
        mines=_integer(metrics.get("mines")),
    )


def context_key(context: GameContext) -> tuple[int | None, ...]:
    return context.level, context.mode, context.rows, context.cols, context.mines


def context_label(context: GameContext, *, detailed: bool = True) -> str:
    level = LEVEL_NAMES.get(context.level) if context.level is not None else None
    if not detailed:
        return level or "历史"
    mode = MODE_NAMES.get(context.mode, "") if context.mode is not None else ""
    label = f"{level or '同类'}{mode}"
    if all(value is not None and value > 0 for value in (context.rows, context.cols, context.mines)):
        label += f" {context.rows}×{context.cols}/{context.mines}雷"
    return label


def _stats_sql(clauses: list[str], params: tuple[Any, ...], limit: int) -> str:
    where = " AND ".join((f"game_state IN {FINISHED_STATES}", *clauses))
    wins = f"game_state IN {WIN_STATES}"
    return (
        "SELECT COUNT(*) AS total, "
        f"COALESCE(SUM(CASE WHEN {wins} THEN 1 ELSE 0 END), 0) AS wins, "
        "AVG(CASE WHEN bbbv > 0 THEN bbbv END) AS avg_bbbv, "
        "AVG(CASE WHEN rtime > 0 THEN rtime END) AS avg_time "
        f"FROM (SELECT game_state, bbbv, rtime FROM history WHERE {where} "
        "ORDER BY replay_id DESC LIMIT ?)"
    ), (*params, limit)


def build_history_scopes(
    context: GameContext,
    limit: int = DEFAULT_SAMPLE_LIMIT,
) -> list[HistoryScope]:
    """Exact context first, then the same difficulty as a sample fallback."""
    limit = max(1, min(int(limit), 200))
    exact_clauses: list[str] = []
    exact_params: list[Any] = []
    if context.level is not None:
        exact_clauses.append("level = ?")
        exact_params.append(context.level)
    if context.mode is not None:
        exact_clauses.append("mode = ?")
        exact_params.append(context.mode)
    if all(value is not None and value > 0 for value in (context.rows, context.cols, context.mines)):
        exact_clauses.extend(("row = ?", "column = ?", "mine_num = ?"))
        exact_params.extend((context.rows, context.cols, context.mines))

    if not exact_clauses:
        sql, params = _stats_sql([], (), limit)
        return [HistoryScope("全部", sql, params)]

    sql, params = _stats_sql(exact_clauses, tuple(exact_params), limit)
    scopes = [HistoryScope(context_label(context), sql, params)]
    if context.level is not None:
        broad_clauses = ["level = ?"]
        broad_params = (context.level,)
        if broad_params != tuple(exact_params) or broad_clauses != exact_clauses:
            sql, params = _stats_sql(broad_clauses, broad_params, limit)
            scopes.append(HistoryScope(context_label(context, detailed=False), sql, params))
    return scopes


def stats_from_row(row: Mapping[str, Any] | None, label: str) -> HistoryStats:
    if not isinstance(row, Mapping):
        return HistoryStats(0, 0, None, None, label)
    total_value = _integer(row.get("total"))
    wins_value = _integer(row.get("wins"))
    total = max(0, total_value or 0)
    wins = max(0, min(wins_value or 0, total))
    return HistoryStats(
        total=total,
        wins=wins,
        avg_bbbv=_finite(row.get("avg_bbbv")),
        avg_time=_finite(row.get("avg_time")),
        label=label,
    )


def quote_for_stats(stats: HistoryStats | None) -> str:
    """One short sentence for the speech bubble."""
    if stats is None or stats.total <= 0:
        return "历史里还没有同类结算，先打几局，我就能算出你本次的胜率和预计 3BV。"

    rate = round(stats.win_rate)
    bbbv = round(stats.avg_bbbv) if stats.avg_bbbv is not None else None
    metrics = f"本次胜率约 {rate}%"
    if bbbv is not None:
        metrics += f"，预计 3BV 约 {bbbv}"

    if stats.total < 3:
        return f"历史里只有 {stats.total} 局{stats.label}记录，{metrics}，先当个参考。"

    if rate >= 65:
        tail = "手感不错，稳住节奏。"
    elif rate >= 40:
        tail = "稳着来，这次有机会。"
    else:
        tail = "这次偏挑战，先把节奏打顺。"
    return f"根据历史最近 {stats.total} 局{stats.label}记录，{metrics}；{tail}"


def load_history_protocol():
    """Return the history plugin's registered Protocol, if it is installed."""
    try:
        from plugins.services.history import HistoryService
    except ImportError:
        return None
    return HistoryService
