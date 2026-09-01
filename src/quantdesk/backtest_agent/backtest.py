"""
Backtest engine.

Turns a series of model probabilities into positions and P&L, charging
transaction costs + slippage on every position change. A backtest with
zero costs and no turnover penalty is not a backtest a quant reviewer
will trust -- so costs are on by default and can't be silently zeroed
without an explicit argument.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from quantdesk.config import SLIPPAGE_BPS, TRANSACTION_COST_BPS


@dataclass
class BacktestResult:
    equity_curve: pd.Series
    daily_returns: pd.Series
    positions: pd.Series
    sharpe: float
    max_drawdown: float
    hit_rate: float
    total_return: float
    n_trades: int
    annualized_return: float
    annualized_vol: float


def probabilities_to_positions(
    proba: pd.Series, long_threshold: float = 0.55, short_threshold: float = 0.45,
    allow_short: bool = False,
) -> pd.Series:
    """Convert model probabilities into a discrete position: -1 / 0 / +1.

    A deliberately conservative rule: only take a position when the model is
    reasonably confident (proba clears a threshold away from 0.5), rather
    than going long/short on every single prediction -- that alone
    materially reduces turnover (and therefore costs) versus naive
    thresholding at 0.5.
    """
    positions = pd.Series(0, index=proba.index, dtype=int)
    positions[proba >= long_threshold] = 1
    if allow_short:
        positions[proba <= short_threshold] = -1
    return positions


def run_backtest(
    close: pd.Series,
    positions: pd.Series,
    transaction_cost_bps: float = TRANSACTION_COST_BPS,
    slippage_bps: float = SLIPPAGE_BPS,
    trading_days_per_year: int = 252,
) -> BacktestResult:
    """Run a simple next-bar-execution backtest.

    ``positions`` at time t is assumed decided using information available
    up to t (the caller's responsibility -- e.g. probabilities computed from
    features known as of t), and is applied to the return realized from t to
    t+1, i.e. no lookahead: you can't trade on today's close using
    tomorrow's return.
    """
    aligned = positions.reindex(close.index).fillna(0)
    asset_returns = close.pct_change().shift(-1)  # return earned by holding from t to t+1

    strategy_returns = aligned * asset_returns

    position_changes = aligned.diff().abs().fillna(aligned.abs())
    cost_per_unit_change = (transaction_cost_bps + slippage_bps) / 10_000.0
    costs = position_changes * cost_per_unit_change

    net_returns = (strategy_returns - costs).fillna(0)
    net_returns = net_returns.iloc[:-1]  # drop final NaN row (no next-day return)

    equity_curve = (1 + net_returns).cumprod()
    running_max = equity_curve.cummax()
    drawdown = equity_curve / running_max - 1.0

    total_return = float(equity_curve.iloc[-1] - 1.0) if len(equity_curve) else 0.0
    n_periods = len(net_returns)
    ann_return = (
        float((1 + total_return) ** (trading_days_per_year / n_periods) - 1) if n_periods > 0 else 0.0
    )
    ann_vol = float(net_returns.std() * np.sqrt(trading_days_per_year)) if n_periods > 1 else 0.0
    sharpe = float(ann_return / ann_vol) if ann_vol > 0 else 0.0

    traded_mask = aligned != 0
    hit_rate = (
        float((strategy_returns[traded_mask] > 0).mean()) if traded_mask.any() else 0.0
    )
    n_trades = int(position_changes[position_changes > 0].count())

    return BacktestResult(
        equity_curve=equity_curve,
        daily_returns=net_returns,
        positions=aligned,
        sharpe=sharpe,
        max_drawdown=float(drawdown.min()) if len(drawdown) else 0.0,
        hit_rate=hit_rate,
        total_return=total_return,
        n_trades=n_trades,
        annualized_return=ann_return,
        annualized_vol=ann_vol,
    )


def result_to_dict(result: BacktestResult) -> dict:
    return {
        "sharpe": round(result.sharpe, 4),
        "max_drawdown": round(result.max_drawdown, 4),
        "hit_rate": round(result.hit_rate, 4),
        "total_return": round(result.total_return, 4),
        "annualized_return": round(result.annualized_return, 4),
        "annualized_vol": round(result.annualized_vol, 4),
        "n_trades": result.n_trades,
    }
