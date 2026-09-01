import pandas as pd

from quantdesk.config import RiskLimits
from quantdesk.risk_agent.rules import check_drawdown_halt, check_position

LIMITS = RiskLimits(
    max_position_weight=0.25,
    max_gross_exposure=1.0,
    max_daily_drawdown=0.05,
    max_rolling_drawdown=0.20,
)


def test_position_within_limits_is_approved_unchanged():
    result = check_position("AAPL", 0.1, {}, LIMITS)
    assert result.approved
    assert result.adjusted_weight == 0.1
    assert result.reasons == []


def test_position_over_size_limit_is_clamped_but_approved():
    result = check_position("AAPL", 0.4, {}, LIMITS)
    assert result.approved
    assert result.adjusted_weight == LIMITS.max_position_weight
    assert result.reasons


def test_position_breaching_gross_exposure_is_rejected():
    result = check_position("AAPL", 0.3, {"MSFT": 0.5, "GOOGL": 0.5}, LIMITS)
    assert not result.approved
    assert result.adjusted_weight == 0.0


def test_drawdown_within_limits_is_approved():
    equity = pd.Series([1.0, 1.01, 0.99, 1.02])
    result = check_drawdown_halt(equity, LIMITS)
    assert result.approved


def test_rolling_drawdown_breach_halts_trading():
    equity = pd.Series([1.0, 0.9, 0.85, 0.78, 0.79])  # ~-22% from peak
    result = check_drawdown_halt(equity, LIMITS)
    assert not result.approved


def test_single_day_drawdown_breach_halts_trading():
    equity = pd.Series([1.0, 1.0, 0.94])  # -6% in one day
    result = check_drawdown_halt(equity, LIMITS)
    assert not result.approved


def test_empty_equity_curve_is_approved_by_default():
    result = check_drawdown_halt(pd.Series(dtype=float), LIMITS)
    assert result.approved
