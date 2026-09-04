import numpy as np
import pandas as pd

from quantdesk.backtest_agent.backtest import probabilities_to_positions, run_backtest


def test_probabilities_to_positions_thresholds():
    proba = pd.Series([0.9, 0.5, 0.1, 0.56, 0.44])
    positions = probabilities_to_positions(proba, long_threshold=0.55, short_threshold=0.45)
    # only long-eligible by default (allow_short=False)
    assert list(positions) == [1, 0, 0, 1, 0]


def test_probabilities_to_positions_allows_short_when_enabled():
    proba = pd.Series([0.9, 0.5, 0.1])
    positions = probabilities_to_positions(
        proba, long_threshold=0.55, short_threshold=0.45, allow_short=True
    )
    assert list(positions) == [1, 0, -1]


def test_backtest_costs_reduce_sharpe_when_turnover_is_nonzero():
    dates = pd.date_range("2023-01-01", periods=50, freq="B")
    rng = np.random.default_rng(0)
    close = pd.Series(100 * np.exp(np.cumsum(rng.normal(0.001, 0.01, 50))), index=dates)
    # alternate long/flat every other day -> guaranteed nonzero turnover
    positions = pd.Series([1 if i % 2 == 0 else 0 for i in range(50)], index=dates)

    with_costs = run_backtest(close, positions, transaction_cost_bps=20, slippage_bps=10)
    no_costs = run_backtest(close, positions, transaction_cost_bps=0, slippage_bps=0)

    assert with_costs.total_return <= no_costs.total_return


def test_backtest_flat_position_has_zero_return_and_zero_trades():
    dates = pd.date_range("2023-01-01", periods=20, freq="B")
    close = pd.Series(np.linspace(100, 110, 20), index=dates)
    positions = pd.Series(0, index=dates)

    result = run_backtest(close, positions)
    assert result.total_return == 0.0
    assert result.n_trades == 0


def test_backtest_no_lookahead_position_today_uses_return_to_tomorrow():
    """A position entered on day t should earn the return from close[t] to
    close[t+1] -- not the return that already happened before t."""
    dates = pd.date_range("2023-01-01", periods=5, freq="B")
    # price jumps sharply on day index 2 -> 3; a position ONLY on day 1
    # should not capture that jump.
    close = pd.Series([100, 100, 100, 200, 200], index=dates)
    positions = pd.Series([0, 1, 0, 0, 0], index=dates)  # long only on day index 1

    result = run_backtest(close, positions, transaction_cost_bps=0, slippage_bps=0)
    # day1 -> day2 return is 0 (100 -> 100), so total return should be ~0,
    # not the +100% jump that happens later between day2 and day3.
    assert abs(result.total_return) < 1e-9
