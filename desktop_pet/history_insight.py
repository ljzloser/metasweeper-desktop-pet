"""Rolling one-step-ahead time-series forecast from same-mode, same-level history."""
from __future__ import annotations

from dataclasses import dataclass, replace
import math
import random
from typing import Any, Mapping, Sequence


LEVEL_NAMES = {3: "初级", 4: "中级", 5: "高级", 6: "自定义"}
MODE_NAMES = {
    0: "标准", 1: "UPK", 4: "Win7", 5: "经典无猜", 6: "强无猜",
    7: "弱无猜", 8: "准无猜", 9: "强可猜", 10: "弱可猜",
    11: "双击递归", 12: "标雷递归", 13: "双击标雷递归",
    14: "无猜双击递归", 15: "无猜标雷递归",
    16: "无猜双击标雷递归",
}
# Only count normal finished games (5=fail, 6=win); exclude assisted/joking states (7=jofail, 8=jowin).
FINISHED_STATES = (5, 6)
WIN_STATES = (6,)
DEFAULT_SAMPLE_LIMIT = 150
SESSION_GAP_SECONDS = 1200.0  # 20 minutes between games starts a new session
_WIN_ALPHAS = (0.0, 0.06, 0.14, 0.25, 0.38, 0.52)
_NUM_ALPHAS = (0.0, 0.08, 0.18, 0.30, 0.45, 0.60)


@dataclass(frozen=True)
class BbbvPrior:
    mean: float
    std: float
    low_cut: float
    high_cut: float
    min_value: float


# Empirical Minesweeper 3BV prior distributions for standard difficulties
# (Metasweeper Beginner 8x8/10 or 9x9/10, Intermediate 16x16/40, Expert 16x30/99).
BBBV_PRIORS: dict[int, BbbvPrior] = {
    3: BbbvPrior(mean=15.5, std=4.8, low_cut=11.0, high_cut=20.0, min_value=2.0),
    4: BbbvPrior(mean=63.0, std=12.0, low_cut=52.0, high_cut=74.0, min_value=20.0),
    5: BbbvPrior(mean=168.0, std=24.0, low_cut=145.0, high_cut=190.0, min_value=80.0),
}


@dataclass(frozen=True)
class GameContext:
    level: int | None = None
    mode: int | None = None
    rows: int | None = None
    cols: int | None = None
    mines: int | None = None


@dataclass(frozen=True)
class HistoryQuery:
    label: str
    sql: str
    params: tuple[Any, ...]


@dataclass(frozen=True)
class HistoryRecord:
    replay_id: int
    won: bool
    bbbv: float | None = None
    bbbv_solved: float | None = None
    rtime: float | None = None
    start_time: float | None = None
    end_time: float | None = None
    cl: float | None = None
    ce: float | None = None


@dataclass(frozen=True)
class GameForecast:
    label: str
    sample_count: int
    wins: int
    baseline_win_rate: float
    base_predicted_win_rate: float
    predicted_win_rate: float
    win_trend: str  # "up", "down", "flat"
    win_alpha: float
    brier_score: float | None
    win_brier_skill: float | None
    predicted_bbbvs: float | None
    bbbvs_low: float | None
    bbbvs_high: float | None
    bbbvs_trend: str  # "faster", "slower", "flat"
    bbbvs_skill: float | None
    base_predicted_win_time: float | None
    predicted_win_time: float | None
    win_time_low: float | None
    win_time_high: float | None
    win_time_trend: str  # "faster", "slower", "flat"
    predicted_bbbv_solved: float | None
    predicted_bbbv: float | None
    sampled_bbbv: float | None
    bbbv_std: float | None
    bbbv_min: float | None
    bbbv_low: float | None
    bbbv_high: float | None
    bbbv_prob_low: float | None
    bbbv_prob_mid: float | None
    bbbv_prob_high: float | None
    streak: int
    session_games: int
    last_predicted_win_rate: float | None
    last_actual_won: bool | None
    confidence: str  # "none", "low", "medium", "high"


def _integer(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    rendered = float(value)
    return rendered if math.isfinite(rendered) else None


def _positive(value: Any) -> float | None:
    rendered = _finite(value)
    return rendered if rendered is not None and rendered > 0 else None


def _non_negative(value: Any) -> float | None:
    rendered = _finite(value)
    return rendered if rendered is not None and rendered >= 0 else None


def _timestamp(value: Any) -> float | None:
    rendered = _positive(value)
    if rendered is None:
        return None
    return rendered / 1000.0 if rendered > 1e12 else rendered


def _clip(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _normal_cdf(x: float, mean: float, std: float) -> float:
    if std <= 1e-9:
        return 1.0 if x >= mean else 0.0
    return 0.5 * (1.0 + math.erf((x - mean) / (std * math.sqrt(2.0))))


def context_from_metrics(metrics: Mapping[str, Any]) -> GameContext:
    """Build the strict history filter from board-free host metrics."""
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


def context_label(context: GameContext) -> str:
    level = LEVEL_NAMES.get(context.level, "") if context.level is not None else ""
    mode = MODE_NAMES.get(context.mode, "") if context.mode is not None else ""
    label = f"{level}{mode}" or "当前模式"
    if all(value is not None and value > 0 for value in (context.rows, context.cols, context.mines)):
        label += f" {context.rows}×{context.cols}/{context.mines}雷"
    return label


def build_history_query(
    context: GameContext,
    limit: int = DEFAULT_SAMPLE_LIMIT,
) -> HistoryQuery | None:
    """Build a strict same-difficulty, same-mode chronological history query.

    Never relaxes level or mode; returns None when either is unavailable.
    """
    if context.level is None or context.mode is None:
        return None
    limit = max(1, min(int(limit), 300))
    clauses = [
        f"game_state IN {FINISHED_STATES}",
        "level = ?",
        "mode = ?",
    ]
    params: list[Any] = [context.level, context.mode]
    if all(value is not None and value > 0 for value in (context.rows, context.cols, context.mines)):
        clauses.extend(("row = ?", "column = ?", "mine_num = ?"))
        params.extend((context.rows, context.cols, context.mines))
    where = " AND ".join(clauses)
    sql = (
        "SELECT replay_id, game_state, bbbv, bbbv_solved, rtime, start_time, end_time, cl, ce "
        f"FROM history WHERE {where} "
        "ORDER BY replay_id DESC LIMIT ?"
    )
    return HistoryQuery(context_label(context), sql, (*params, limit))


def records_from_rows(rows: Sequence[Mapping[str, Any]] | None) -> list[HistoryRecord]:
    """Parse raw DB rows and normalize them into chronological order."""
    if not rows:
        return []
    parsed: list[HistoryRecord] = []
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            continue
        state = _integer(row.get("game_state"))
        if state not in FINISHED_STATES:
            continue
        replay_id = _integer(row.get("replay_id"))
        parsed.append(
            HistoryRecord(
                replay_id=replay_id if replay_id is not None else index,
                won=state in WIN_STATES,
                bbbv=_positive(row.get("bbbv")),
                bbbv_solved=_non_negative(row.get("bbbv_solved")),
                rtime=_positive(row.get("rtime")),
                start_time=_timestamp(row.get("start_time")),
                end_time=_timestamp(row.get("end_time")),
                cl=_positive(row.get("cl")),
                ce=_finite(row.get("ce")),
            )
        )
    parsed.sort(key=lambda item: item.replay_id)
    return parsed


def _streak(outcomes: Sequence[bool]) -> int:
    if not outcomes:
        return 0
    last = outcomes[-1]
    count = 0
    for item in reversed(outcomes):
        if item == last:
            count += 1
        else:
            break
    return count if last else -count


def _session_depths(records: Sequence[HistoryRecord]) -> list[int]:
    """Assign 1-based within-session game indices using end_time/start_time gaps."""
    depths: list[int] = []
    prev_ts: float | None = None
    depth = 0
    for record in records:
        ts = record.end_time or record.start_time
        if ts is None or prev_ts is None or ts < prev_ts or (ts - prev_ts) > SESSION_GAP_SECONDS:
            depth = 1
        else:
            depth += 1
        depths.append(depth)
        prev_ts = ts
    return depths


def _current_session_games(
    records: Sequence[HistoryRecord],
    depths: Sequence[int],
    now_ts: float | None,
) -> int:
    if not records or not depths:
        return 0
    last_ts = records[-1].end_time or records[-1].start_time
    if last_ts is None:
        return 0
    if now_ts is not None and now_ts >= last_ts and (now_ts - last_ts) > SESSION_GAP_SECONDS:
        return 0
    return depths[-1]


def _walk_forward_win_model(
    outcomes: Sequence[bool],
) -> tuple[float, float, float, float | None, float | None, float | None]:
    """Walk-forward Brier-optimal win probability forecaster with baseline guardrail.

    Includes alpha=0.0 (expanding Laplace mean) so the rolling model never degrades
    below the static baseline when outcomes are near-i.i.d.
    Returns (next_prob, trend, best_alpha, brier_score, brier_skill, last_step_pred).
    """
    n = len(outcomes)
    ys = [1.0 if item else 0.0 for item in outcomes]

    def simulate(alpha: float) -> tuple[float, float, float, float | None]:
        weighted_err = 0.0
        weight_sum = 0.0
        last_pred: float | None = None
        if alpha <= 0.0:
            running_sum = 0.0
            for idx, y in enumerate(ys):
                pred = _clip((running_sum + 1.0) / (idx + 2.0), 0.02, 0.98)
                last_pred = pred
                if idx >= 1:
                    w = 0.96 ** (n - 1 - idx)
                    weighted_err += w * (y - pred) ** 2
                    weight_sum += w
                running_sum += y
            next_pred = _clip((running_sum + 1.0) / (n + 2.0), 0.02, 0.98)
            brier = weighted_err / weight_sum if weight_sum > 0 else 0.25
            return next_pred, 0.0, brier, last_pred

        beta = 0.15 * alpha
        phi = 0.7
        level = 0.5
        trend = 0.0
        for idx, y in enumerate(ys):
            pred = _clip(level + phi * trend, 0.02, 0.98)
            last_pred = pred
            if idx >= 1:
                w = 0.96 ** (n - 1 - idx)
                weighted_err += w * (y - pred) ** 2
                weight_sum += w
            prev_level = level
            level = alpha * y + (1.0 - alpha) * pred
            trend = beta * (level - prev_level) + (1.0 - beta) * phi * trend
        next_pred = _clip(level + phi * trend, 0.02, 0.98)
        brier = weighted_err / weight_sum if weight_sum > 0 else 0.25
        return next_pred, trend, brier, last_pred

    baseline_result = simulate(0.0)
    baseline_brier = baseline_result[2]
    if n < 6:
        next_pred, trend, brier, last_pred = simulate(0.20)
        return next_pred, trend, 0.20, brier if n >= 2 else None, None, last_pred

    best_alpha = 0.0
    best_result = baseline_result
    minority = min(sum(1 for item in outcomes if item), n - sum(1 for item in outcomes if item))
    # Require a small improvement margin when wins/losses are very sparse to prevent jitter.
    required_ratio = 0.98 if minority < 15 else 1.0
    for alpha in _WIN_ALPHAS[1:]:
        candidate = simulate(alpha)
        if candidate[2] < best_result[2] * required_ratio:
            best_alpha = alpha
            best_result = candidate
            required_ratio = 1.0
    next_pred, trend, brier, last_pred = best_result
    skill = (1.0 - brier / baseline_brier) if baseline_brier > 1e-9 else 0.0
    return next_pred, trend, best_alpha, brier, _clip(skill, -1.0, 1.0), last_pred


def _walk_forward_numeric(
    values: Sequence[float],
    *,
    alphas: Sequence[float] = _NUM_ALPHAS,
    min_val: float = 0.0,
    prior_mean: float | None = None,
    prior_weight: float = 0.0,
) -> tuple[float, float, float, float, float, float | None]:
    """Generic walk-forward MAE-optimal forecaster with expanding-mean guardrail.

    Returns (next_pred, trend, best_alpha, model_mae, baseline_mae, skill).
    """
    n = len(values)
    if n == 0:
        raise ValueError("empty series")
    if n == 1:
        val = values[0]
        if prior_mean is not None and prior_weight > 0:
            val = (prior_weight * prior_mean + val) / (prior_weight + 1.0)
        return max(min_val, val), 0.0, 0.0, 0.0, 0.0, None

    def simulate(alpha: float) -> tuple[float, float, float]:
        err_sum = 0.0
        w_sum = 0.0
        if alpha <= 0.0:
            running_sum = prior_mean * prior_weight if prior_mean is not None else 0.0
            running_n = prior_weight if prior_mean is not None else 0.0
            for idx, val in enumerate(values):
                if running_n > 0:
                    pred = max(min_val, running_sum / running_n)
                    if idx >= 1:
                        w = 0.95 ** (n - 1 - idx)
                        err_sum += w * abs(val - pred)
                        w_sum += w
                running_sum += val
                running_n += 1.0
            next_pred = max(min_val, running_sum / running_n)
            mae = err_sum / w_sum if w_sum > 0 else 0.0
            return next_pred, 0.0, mae

        beta = 0.15 * alpha
        phi = 0.7
        level = prior_mean if prior_mean is not None and prior_weight > 0 else values[0]
        trend = 0.0
        start_idx = 0 if (prior_mean is not None and prior_weight > 0) else 1
        for idx in range(start_idx, n):
            val = values[idx]
            pred = max(min_val, level + phi * trend)
            if idx >= 1:
                w = 0.95 ** (n - 1 - idx)
                err_sum += w * abs(val - pred)
                w_sum += w
            prev_level = level
            level = alpha * val + (1.0 - alpha) * pred
            trend = beta * (level - prev_level) + (1.0 - beta) * phi * trend
        next_pred = max(min_val, level + phi * trend)
        mae = err_sum / w_sum if w_sum > 0 else 0.0
        return next_pred, trend, mae

    base_pred, base_trend, base_mae = simulate(0.0)
    if n < 5:
        pred, trend, mae = simulate(0.25)
        if mae <= base_mae:
            return pred, trend, 0.25, mae, base_mae, None
        return base_pred, base_trend, 0.0, base_mae, base_mae, None

    best_alpha = 0.0
    best_pred, best_trend, best_mae = base_pred, base_trend, base_mae
    for alpha in alphas:
        if alpha <= 0.0:
            continue
        pred, trend, mae = simulate(alpha)
        if mae < best_mae:
            best_alpha = alpha
            best_pred, best_trend, best_mae = pred, trend, mae
    skill = (1.0 - best_mae / base_mae) if base_mae > 1e-9 else 0.0
    return best_pred, best_trend, best_alpha, best_mae, base_mae, _clip(skill, -1.0, 1.0)


def _markov_adjustment(outcomes: Sequence[bool], base_prob: float) -> float:
    """Estimate shrunk 1-step transition delta P(win_t | outcome_{t-1}) - base_prob."""
    if len(outcomes) < 6:
        return 0.0
    last_state = outcomes[-1]
    trans_total = 0
    trans_wins = 0
    for prev, curr in zip(outcomes[:-1], outcomes[1:]):
        if prev == last_state:
            trans_total += 1
            if curr:
                trans_wins += 1
    if trans_total < 3:
        return 0.0
    m = 6.0
    shrunk = (trans_wins + m * base_prob) / (trans_total + m)
    return _clip(0.30 * (shrunk - base_prob), -0.08, 0.08)


def _session_adjustment(
    outcomes: Sequence[bool],
    depths: Sequence[int],
    next_depth: int,
    base_prob: float,
) -> float:
    """Bounded adjustment for warm-up / steady / long-session bucket."""
    if len(outcomes) < 12 or next_depth <= 0:
        return 0.0

    def bucket(depth: int) -> int:
        if depth <= 3:
            return 0
        if depth <= 12:
            return 1
        return 2

    target = bucket(next_depth)
    bucket_total = 0
    bucket_wins = 0
    for won, depth in zip(outcomes, depths):
        if bucket(depth) == target:
            bucket_total += 1
            if won:
                bucket_wins += 1
    if bucket_total < 4:
        return 0.0
    m = 8.0
    shrunk = (bucket_wins + m * base_prob) / (bucket_total + m)
    return _clip(0.25 * (shrunk - base_prob), -0.06, 0.06)


def _forecast_bbbvs(
    records: Sequence[HistoryRecord],
) -> tuple[float | None, float | None, float | None, str, float | None]:
    """Walk-forward forecast of player solving speed (3BV/s) on won games."""
    speeds: list[float] = []
    for r in records:
        if not r.won or r.rtime is None or r.rtime <= 0:
            continue
        solved = r.bbbv_solved if (r.bbbv_solved is not None and r.bbbv_solved > 0) else r.bbbv
        if solved is not None and solved > 0:
            speeds.append(solved / r.rtime)
    if not speeds:
        return None, None, None, "flat", None
    if len(speeds) == 1:
        return speeds[0], None, None, "flat", None

    pred, trend, _, mae, _, skill = _walk_forward_numeric(speeds, min_val=0.05)
    spread = mae * 1.15 if mae > 0 else (max(speeds) - min(speeds)) * 0.25
    low = max(0.05, pred - spread) if len(speeds) >= 3 and spread > 0 else None
    high = (pred + spread) if len(speeds) >= 3 and spread > 0 else None

    mean_speed = sum(speeds) / len(speeds)
    rel_trend = trend / max(pred, 0.1)
    rel_delta = (pred - mean_speed) / max(mean_speed, 0.1)
    if len(speeds) >= 4 and (rel_trend >= 0.012 or rel_delta >= 0.06):
        direction = "faster"
    elif len(speeds) >= 4 and (rel_trend <= -0.012 or rel_delta <= -0.06):
        direction = "slower"
    else:
        direction = "flat"
    return pred, low, high, direction, skill


def _forecast_bbbv(
    records: Sequence[HistoryRecord],
    level: int | None = None,
) -> tuple[float | None, float | None, float | None, float | None, float | None, float | None, float | None, float | None]:
    """Statistically honest Bayesian prior + walk-forward 3BV distribution.

    Returns (mean, std, min_val, low, high, prob_low, prob_mid, prob_high).
    """
    prior = BBBV_PRIORS.get(level) if level is not None else None
    values = [r.bbbv for r in records if r.bbbv is not None]
    n = len(values)
    if n == 0:
        if prior is None:
            return None, None, None, None, None, None, None, None
        p_low = _normal_cdf(prior.low_cut, prior.mean, prior.std)
        p_high = 1.0 - _normal_cdf(prior.high_cut, prior.mean, prior.std)
        p_mid = max(0.0, 1.0 - p_low - p_high)
        low = max(prior.min_value, prior.mean - 0.6745 * prior.std)
        high = prior.mean + 0.6745 * prior.std
        return prior.mean, prior.std, prior.min_value, low, high, p_low * 100.0, p_mid * 100.0, p_high * 100.0

    hist_mean = sum(values) / n
    hist_var = sum((v - hist_mean) ** 2 for v in values) / max(1, n)
    if prior is not None:
        k0 = 15.0
        post_std = max(1.0, math.sqrt((k0 * (prior.std ** 2) + n * hist_var) / (k0 + n)))
        low_cut = prior.low_cut
        high_cut = prior.high_cut
        min_val = prior.min_value
        pred, _, _, _, _, _ = _walk_forward_numeric(
            values, min_val=min_val, prior_mean=prior.mean, prior_weight=k0,
        )
    else:
        post_std = max(1.0, math.sqrt(hist_var)) if n >= 2 else max(1.0, hist_mean * 0.15)
        low_cut = max(1.0, hist_mean - 0.65 * post_std)
        high_cut = hist_mean + 0.65 * post_std
        min_val = 1.0
        pred, _, _, _, _, _ = _walk_forward_numeric(values, min_val=min_val)

    half_band = 0.6745 * post_std
    low = max(min_val, pred - half_band)
    high = pred + half_band

    p_low = _normal_cdf(low_cut, pred, post_std)
    p_high = 1.0 - _normal_cdf(high_cut, pred, post_std)
    p_mid = max(0.0, 1.0 - p_low - p_high)
    return pred, post_std, min_val, low, high, p_low * 100.0, p_mid * 100.0, p_high * 100.0


def _forecast_win_time(
    records: Sequence[HistoryRecord],
    predicted_bbbv: float | None,
    predicted_bbbvs: float | None,
) -> tuple[float | None, float | None, float | None, str]:
    """Combine walk-forward winning rtime with physics decomposition (3BV / 3BV/s)."""
    times = [r.rtime for r in records if r.won and r.rtime is not None]
    if not times:
        if predicted_bbbv is not None and predicted_bbbvs is not None and predicted_bbbvs > 0:
            return predicted_bbbv / predicted_bbbvs, None, None, "flat"
        return None, None, None, "flat"
    if len(times) == 1:
        return times[0], None, None, "flat"

    direct_pred, trend, _, mae, _, _ = _walk_forward_numeric(times, min_val=0.1)
    if predicted_bbbv is not None and predicted_bbbvs is not None and predicted_bbbvs > 0:
        decomposed_pred = max(0.1, predicted_bbbv / predicted_bbbvs)
        # Blend direct rtime forecast with speed-decomposed forecast (3BV / 3BV/s).
        pred = 0.55 * direct_pred + 0.45 * decomposed_pred
    else:
        pred = direct_pred

    spread = mae * 1.15 if mae > 0 else (max(times) - min(times)) * 0.25
    low = max(0.1, pred - spread) if len(times) >= 3 and spread > 0 else None
    high = (pred + spread) if len(times) >= 3 and spread > 0 else None

    mean_time = sum(times) / len(times)
    rel_trend = trend / max(pred, 0.5)
    rel_delta = (pred - mean_time) / max(mean_time, 0.5)
    if len(times) >= 4 and (rel_trend <= -0.012 or rel_delta <= -0.06):
        direction = "faster"
    elif len(times) >= 4 and (rel_trend >= 0.012 or rel_delta >= 0.06):
        direction = "slower"
    else:
        direction = "flat"
    return pred, low, high, direction


def _forecast_bbbv_solved(records: Sequence[HistoryRecord]) -> float | None:
    """Walk-forward forecast of expected 3BV solved this game (captures survival depth)."""
    solved = [r.bbbv_solved for r in records if r.bbbv_solved is not None]
    if not solved:
        return None
    pred, _, _, _, _, _ = _walk_forward_numeric(solved, min_val=0.0)
    return pred


def _logit(p: float) -> float:
    p = _clip(p, 0.01, 0.99)
    return math.log(p / (1.0 - p))


def _sigmoid(x: float) -> float:
    if x >= 0:
        z = math.exp(-x)
        return 1.0 / (1.0 + z)
    z = math.exp(x)
    return z / (1.0 + z)


def _apply_loss_streak_boost(base_prob: float, streak: int) -> float:
    """Increase win probability monotonically as consecutive losses grow."""
    if streak >= 0:
        return _clip(base_prob, 0.02, 0.98)
    losses = -streak
    p = _clip(base_prob, 0.02, 0.98)
    boosted = 1.0 - (1.0 - p) ** (1.0 + 0.5 * losses)
    return _clip(boosted, 0.02, 0.98)


def _adjust_prob_for_bbbv(
    base_prob: float,
    sampled_bbbv: float | None,
    mean_bbbv: float | None,
    std_bbbv: float | None,
) -> float:
    """Lower predicted 3BV raises win probability; higher predicted 3BV lowers it."""
    if sampled_bbbv is None or mean_bbbv is None or std_bbbv is None or std_bbbv <= 1e-6:
        return _clip(base_prob, 0.02, 0.98)
    z_bv = _clip((sampled_bbbv - mean_bbbv) / std_bbbv, -2.5, 2.5)
    adjusted = _sigmoid(_logit(base_prob) - 0.45 * z_bv)
    return _clip(adjusted, 0.02, 0.98)


def sample_bbbv_for_round(
    forecast: GameForecast | None,
    *,
    rng: random.Random | None = None,
) -> GameForecast | None:
    """Draw a fresh posterior-predictive 3BV sample and update win rate & win time for it."""
    if forecast is None or forecast.predicted_bbbv is None:
        return forecast
    std = forecast.bbbv_std or 0.0
    if std <= 0:
        drawn = forecast.predicted_bbbv
    else:
        generator = rng or random
        low_bound = forecast.bbbv_min if forecast.bbbv_min is not None else max(1.0, forecast.predicted_bbbv - 3.5 * std)
        high_bound = forecast.predicted_bbbv + 3.5 * std
        drawn = _clip(generator.gauss(forecast.predicted_bbbv, std), low_bound, high_bound)

    if forecast.sample_count <= 0:
        return replace(forecast, sampled_bbbv=drawn)

    base_prob = forecast.base_predicted_win_rate / 100.0
    adjusted_prob = _adjust_prob_for_bbbv(base_prob, drawn, forecast.predicted_bbbv, std)
    predicted_win_rate = adjusted_prob * 100.0

    # Keep win_trend consistent with the adjusted round win probability vs baseline.
    delta = predicted_win_rate - forecast.baseline_win_rate
    if forecast.sample_count >= 5 and delta >= 4.0:
        win_trend = "up"
    elif forecast.sample_count >= 5 and delta <= -4.0:
        win_trend = "down"
    else:
        win_trend = forecast.win_trend

    # Scale expected winning time smoothly with the sampled board 3BV.
    base_time = forecast.base_predicted_win_time
    win_time = base_time
    win_time_low = forecast.win_time_low
    win_time_high = forecast.win_time_high
    if base_time is not None and forecast.predicted_bbbv > 0:
        ratio = _clip(drawn / forecast.predicted_bbbv, 0.65, 1.45)
        factor = 0.4 + 0.6 * ratio
        win_time = max(0.1, base_time * factor)
        if win_time_low is not None and win_time_high is not None:
            half = max(0.1, (win_time_high - win_time_low) / 2.0)
            win_time_low = max(0.1, win_time - half)
            win_time_high = win_time + half

    return replace(
        forecast,
        sampled_bbbv=drawn,
        predicted_win_rate=predicted_win_rate,
        win_trend=win_trend,
        predicted_win_time=win_time,
        win_time_low=win_time_low,
        win_time_high=win_time_high,
    )


def forecast_next_game(
    records: Sequence[HistoryRecord],
    label: str,
    *,
    level: int | None = None,
    now_ts: float | None = None,
    rng: random.Random | None = None,
) -> GameForecast:
    """Compute a rolling one-step-ahead forecast for the upcoming/current game."""
    total = len(records)
    bbbv, bbbv_std, bbbv_min, bbbv_low, bbbv_high, bbbv_p_low, bbbv_p_mid, bbbv_p_high = _forecast_bbbv(
        records, level=level,
    )
    if total == 0:
        empty_fc = GameForecast(
            label=label,
            sample_count=0,
            wins=0,
            baseline_win_rate=0.0,
            base_predicted_win_rate=0.0,
            predicted_win_rate=0.0,
            win_trend="flat",
            win_alpha=0.0,
            brier_score=None,
            win_brier_skill=None,
            predicted_bbbvs=None,
            bbbvs_low=None,
            bbbvs_high=None,
            bbbvs_trend="flat",
            bbbvs_skill=None,
            base_predicted_win_time=None,
            predicted_win_time=None,
            win_time_low=None,
            win_time_high=None,
            win_time_trend="flat",
            predicted_bbbv_solved=None,
            predicted_bbbv=bbbv,
            sampled_bbbv=bbbv,
            bbbv_std=bbbv_std,
            bbbv_min=bbbv_min,
            bbbv_low=bbbv_low,
            bbbv_high=bbbv_high,
            bbbv_prob_low=bbbv_p_low,
            bbbv_prob_mid=bbbv_p_mid,
            bbbv_prob_high=bbbv_p_high,
            streak=0,
            session_games=0,
            last_predicted_win_rate=None,
            last_actual_won=None,
            confidence="none",
        )
        return sample_bbbv_for_round(empty_fc, rng=rng) or empty_fc

    outcomes = [record.won for record in records]
    wins = sum(1 for item in outcomes if item)
    baseline = wins / total

    base_pred, trend_slope, best_alpha, brier, win_skill, last_pred = _walk_forward_win_model(outcomes)
    depths = _session_depths(records)
    session_games = _current_session_games(records, depths, now_ts)
    streak = _streak(outcomes)
    minority = min(wins, total - wins)
    adj_scale = min(1.0, minority / 15.0)
    markov_delta = _markov_adjustment(outcomes, base_pred) * adj_scale
    session_delta = _session_adjustment(outcomes, depths, session_games + 1, base_pred) * adj_scale
    raw_prob = _clip(base_pred + markov_delta + session_delta, 0.02, 0.98)
    # Apply loss-streak boost anchored to at least the player's historical win rate
    # so consecutive losses raise win probability instead of crashing it via EWMA.
    if streak < 0:
        anchor = max(raw_prob, _clip(baseline, 0.02, 0.98))
        predicted_prob = _apply_loss_streak_boost(anchor, streak)
    else:
        predicted_prob = raw_prob

    delta_from_baseline = predicted_prob - baseline
    if total >= 5 and (trend_slope >= 0.015 or delta_from_baseline >= 0.04):
        win_trend = "up"
    elif total >= 5 and (trend_slope <= -0.015 or delta_from_baseline <= -0.04):
        win_trend = "down"
    else:
        win_trend = "flat"

    bbbvs, bbbvs_low, bbbvs_high, bbbvs_trend, bbbvs_skill = _forecast_bbbvs(records)
    win_time, win_time_low, win_time_high, win_time_trend = _forecast_win_time(
        records, bbbv, bbbvs,
    )
    bbbv_solved = _forecast_bbbv_solved(records)

    if total < 5:
        confidence = "low"
    elif total < 20:
        confidence = "medium"
    else:
        confidence = "high"

    result = GameForecast(
        label=label,
        sample_count=total,
        wins=wins,
        baseline_win_rate=baseline * 100.0,
        base_predicted_win_rate=predicted_prob * 100.0,
        predicted_win_rate=predicted_prob * 100.0,
        win_trend=win_trend,
        win_alpha=best_alpha,
        brier_score=brier,
        win_brier_skill=win_skill,
        predicted_bbbvs=bbbvs,
        bbbvs_low=bbbvs_low,
        bbbvs_high=bbbvs_high,
        bbbvs_trend=bbbvs_trend,
        bbbvs_skill=bbbvs_skill,
        base_predicted_win_time=win_time,
        predicted_win_time=win_time,
        win_time_low=win_time_low,
        win_time_high=win_time_high,
        win_time_trend=win_time_trend,
        predicted_bbbv_solved=bbbv_solved,
        predicted_bbbv=bbbv,
        sampled_bbbv=bbbv,
        bbbv_std=bbbv_std,
        bbbv_min=bbbv_min,
        bbbv_low=bbbv_low,
        bbbv_high=bbbv_high,
        bbbv_prob_low=bbbv_p_low,
        bbbv_prob_mid=bbbv_p_mid,
        bbbv_prob_high=bbbv_p_high,
        streak=streak,
        session_games=session_games,
        last_predicted_win_rate=last_pred * 100.0 if last_pred is not None else None,
        last_actual_won=outcomes[-1],
        confidence=confidence,
    )
    return sample_bbbv_for_round(result, rng=rng) or result


def _trend_arrow(trend: str) -> str:
    return {"up": "↑", "down": "↓", "faster": "↑", "slower": "↓"}.get(trend, "→")


def _format_seconds(value: float) -> str:
    return f"{value:.1f}s" if value < 100 else f"{round(value)}s"


def _bbbv_band_text(forecast: GameForecast) -> str:
    if (
        forecast.bbbv_prob_low is None
        or forecast.bbbv_prob_mid is None
        or forecast.bbbv_prob_high is None
    ):
        return ""
    p_low = round(forecast.bbbv_prob_low)
    p_high = round(forecast.bbbv_prob_high)
    p_mid = max(0, 100 - p_low - p_high)
    return f"小{p_low}%/常{p_mid}%/大{p_high}%"


def summary_for_forecast(forecast: GameForecast | None) -> str:
    """Compact one-line summary for the plugin management panel."""
    if forecast is None:
        return "滚动预测：等待同难度同模式上下文"
    if forecast.sample_count <= 0:
        if forecast.predicted_bbbv is not None:
            band = _bbbv_band_text(forecast)
            suffix = f"（{band}）" if band else ""
            return f"滚动预测（{forecast.label}）：暂无历史，先验 3BV 约 {round(forecast.predicted_bbbv)}{suffix}"
        return f"滚动预测（{forecast.label}）：暂无历史样本"

    pred = round(forecast.predicted_win_rate)
    base = round(forecast.baseline_win_rate)
    arrow = _trend_arrow(forecast.win_trend)
    parts = [f"本局胜率 {pred}%{arrow}（均值 {base}%）"]
    if forecast.predicted_bbbvs is not None:
        parts.append(f"预计 {forecast.predicted_bbbvs:.2f} 3BV/s{_trend_arrow(forecast.bbbvs_trend)}")
    if forecast.predicted_win_time is not None:
        time_part = f"赢局预计 {_format_seconds(forecast.predicted_win_time)}"
        if forecast.win_time_low is not None and forecast.win_time_high is not None:
            time_part += f"（{_format_seconds(forecast.win_time_low)}~{_format_seconds(forecast.win_time_high)}）"
        parts.append(time_part)
    if forecast.sampled_bbbv is not None:
        parts.append(f"预测 3BV 约 {round(forecast.sampled_bbbv)}")
    elif forecast.bbbv_low is not None and forecast.bbbv_high is not None:
        parts.append(f"盘面常见 {round(forecast.bbbv_low)}~{round(forecast.bbbv_high)} 3BV")
    return f"滚动预测（{forecast.label} · {forecast.sample_count}局）：" + " · ".join(parts)


def quote_for_forecast(forecast: GameForecast | None) -> str:
    """One concise inference sentence for the pet's speech bubble."""
    if forecast is None:
        return "还没拿到当前难度和模式，暂时不做跨模式预测。"
    if forecast.sample_count <= 0:
        if forecast.predicted_bbbv is not None:
            band = _bbbv_band_text(forecast)
            band_hint = f"（{band}）" if band else ""
            return (
                f"历史里还没有{forecast.label}记录；按该难度理论分布，3BV 均值约 "
                f"{round(forecast.predicted_bbbv)}{band_hint}，先打几局我就能开始滚动预测。"
            )
        return f"历史里还没有{forecast.label}记录，先打几局同难度同模式，我就能开始滚动预测。"

    pred = round(forecast.predicted_win_rate)
    base = round(forecast.baseline_win_rate)
    arrow = _trend_arrow(forecast.win_trend)

    if forecast.sample_count < 5:
        detail = f"初步推断本局胜率约 {pred}%"
        if forecast.predicted_bbbvs is not None:
            detail += f"，手速约 {forecast.predicted_bbbvs:.2f} 3BV/s"
        elif forecast.predicted_bbbv is not None:
            detail += f"，3BV 约 {round(forecast.predicted_bbbv)}"
        return f"{forecast.label}目前只有 {forecast.sample_count} 局记录，{detail}（样本还少，多打几局预测会更准）。"

    parts = [f"本局预测胜率 {pred}%{arrow}"]
    if abs(pred - base) >= 3:
        relation = "高于" if pred > base else "低于"
        parts[0] += f"（{relation}均值 {base}%）"
    if forecast.predicted_bbbvs is not None:
        parts.append(f"预计发挥 {forecast.predicted_bbbvs:.2f} 3BV/s{_trend_arrow(forecast.bbbvs_trend)}")
    if forecast.predicted_win_time is not None:
        time_text = f"赢局预计 {_format_seconds(forecast.predicted_win_time)}"
        if forecast.win_time_low is not None and forecast.win_time_high is not None:
            time_text += f"（{_format_seconds(forecast.win_time_low)}~{_format_seconds(forecast.win_time_high)}）"
        parts.append(time_text)
    if forecast.sampled_bbbv is not None:
        parts.append(f"预测 3BV 约 {round(forecast.sampled_bbbv)}")
    elif forecast.bbbv_low is not None and forecast.bbbv_high is not None:
        parts.append(f"盘面常见 {round(forecast.bbbv_low)}~{round(forecast.bbbv_high)} 3BV")

    if forecast.streak >= 3:
        tail = f"当前 {forecast.streak} 连胜，手感正热，顺势打。"
    elif forecast.streak <= -3:
        tail = f"刚连输 {-forecast.streak} 局，放慢一点稳住节奏。"
    elif forecast.bbbvs_trend == "faster":
        tail = "近期手速在稳步提速，保持节奏有机会出好成绩。"
    elif forecast.win_trend == "up":
        tail = "近期走势走高，稳住就有机会。"
    elif forecast.win_trend == "down":
        tail = "近期走势略回落，别急着抢节奏。"
    elif forecast.bbbvs_trend == "slower":
        tail = "最近手速略有放缓，先找回流畅感。"
    else:
        tail = "走势平稳，按自己节奏来。"

    return f"基于最近 {forecast.sample_count} 局{forecast.label}滚动推断：{'，'.join(parts)}；{tail}"


def start_quote_for_forecast(forecast: GameForecast | None) -> str:
    """Concise prediction bubble shown automatically when a game starts."""
    if forecast is None:
        return ""
    if forecast.sample_count <= 0:
        if forecast.predicted_bbbv is not None:
            band = _bbbv_band_text(forecast)
            suffix = f"（{band}）" if band else ""
            return f"开局预测（{forecast.label}）：暂无历史，先验 3BV 约 {round(forecast.predicted_bbbv)}{suffix}"
        return ""

    pred = round(forecast.predicted_win_rate)
    arrow = _trend_arrow(forecast.win_trend)
    parts = [f"胜率 {pred}%{arrow}"]
    if forecast.predicted_bbbvs is not None:
        parts.append(f"预计 {forecast.predicted_bbbvs:.2f} 3BV/s{_trend_arrow(forecast.bbbvs_trend)}")
    if forecast.predicted_win_time is not None:
        parts.append(f"赢局约 {_format_seconds(forecast.predicted_win_time)}")
    if forecast.sampled_bbbv is not None:
        parts.append(f"预测 3BV 约 {round(forecast.sampled_bbbv)}")
    elif forecast.bbbv_low is not None and forecast.bbbv_high is not None:
        parts.append(f"盘面常见 {round(forecast.bbbv_low)}~{round(forecast.bbbv_high)} 3BV")

    prefix = (
        f"开局预测（{forecast.label} · {forecast.sample_count}局参考）"
        if forecast.sample_count < 5
        else f"开局预测（{forecast.label}）"
    )
    return f"{prefix}：" + " · ".join(parts)


def _bbbv_verdict(actual_bbbv: float, forecast: GameForecast) -> str:
    """Compare actual board 3BV against the round's sampled guess and difficulty distribution."""
    actual = round(actual_bbbv)
    guess_part = ""
    if forecast.sampled_bbbv is not None:
        guessed = round(forecast.sampled_bbbv)
        diff = abs(actual - guessed)
        if diff <= 5:
            guess_part = f"预测 {guessed}，神准！"
        else:
            guess_part = f"预测 {guessed}，差 {diff}"
    if forecast.predicted_bbbv is None or forecast.bbbv_std is None or forecast.bbbv_std <= 0:
        return f"盘面 3BV {actual}（{guess_part}）" if guess_part else f"盘面 3BV {actual}"
    pct = round(_normal_cdf(actual_bbbv, forecast.predicted_bbbv, forecast.bbbv_std) * 100.0)
    z = (actual_bbbv - forecast.predicted_bbbv) / forecast.bbbv_std
    if z >= 0.65:
        tier = f"偏大，高于 {min(99, max(51, pct))}% 同类局"
    elif z <= -0.65:
        tier = f"偏小，低于 {min(99, max(51, 100 - pct))}% 同类局"
    else:
        tier = "常规盘"
    detail = f"{guess_part}；{tier}" if guess_part else tier
    return f"盘面 3BV {actual}（{detail}）"


def comparison_for_forecast(
    forecast: GameForecast | None,
    metrics: Mapping[str, Any],
) -> str:
    """Compare the round's pre-game forecast against actual settled metrics."""
    if forecast is None or forecast.sample_count <= 0:
        return ""
    state = metrics.get("result_state") or metrics.get("state")
    if state not in {"win", "jowin", "fail", "jofail"}:
        return ""

    won = state in {"win", "jowin"}
    actual_time = _positive(metrics.get("rtime"))
    actual_bbbv = _positive(metrics.get("bbbv"))
    actual_solved = _non_negative(metrics.get("bbbv_solved"))
    actual_bbbvs = _positive(metrics.get("bbbvs"))
    if actual_bbbvs is None and actual_time is not None and actual_solved is not None and actual_solved > 0:
        actual_bbbvs = actual_solved / actual_time

    pred_win = round(forecast.predicted_win_rate)
    parts = [f"实测{'胜利' if won else '失败'}（预测胜率 {pred_win}%）"]

    if won:
        if actual_time is not None:
            if forecast.predicted_win_time is not None:
                diff = actual_time - forecast.predicted_win_time
                if abs(diff) < 0.15:
                    delta = "贴合预测"
                elif diff < 0:
                    delta = f"快 {_format_seconds(-diff)}"
                else:
                    delta = f"慢 {_format_seconds(diff)}"
                parts.append(
                    f"用时 {_format_seconds(actual_time)}（预测 {_format_seconds(forecast.predicted_win_time)}，{delta}）"
                )
            else:
                parts.append(f"用时 {_format_seconds(actual_time)}")
        if actual_bbbvs is not None:
            if forecast.predicted_bbbvs is not None:
                parts.append(f"手速 {actual_bbbvs:.2f} 3BV/s（预测 {forecast.predicted_bbbvs:.2f}）")
            else:
                parts.append(f"手速 {actual_bbbvs:.2f} 3BV/s")
        if actual_bbbv is not None:
            parts.append(_bbbv_verdict(actual_bbbv, forecast))
    else:
        if actual_solved is not None:
            solved_text = (
                f"{round(actual_solved)}/{round(actual_bbbv)}"
                if actual_bbbv is not None
                else f"{round(actual_solved)}"
            )
            parts.append(f"推进 {solved_text} 3BV")
        elif actual_time is not None:
            parts.append(f"用时 {_format_seconds(actual_time)}")
        if actual_bbbv is not None:
            parts.append(_bbbv_verdict(actual_bbbv, forecast))

    return "预测复盘：" + " · ".join(parts)


def load_history_protocol():
    """Return the history plugin's registered Protocol, if it is installed."""
    try:
        from plugins.services.history import HistoryService
    except ImportError:
        return None
    return HistoryService
