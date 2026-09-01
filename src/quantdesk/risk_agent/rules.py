"""
Risk rules, kept as pure functions over positions/equity curves so they're
directly unit-testable and so the Orchestrator can call them as a final
gate before "recommending" any position -- exactly the kind of guardrail a
real trading system needs between "the model said long" and "we're
actually long."
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from quantdesk.config import RISK_LIMITS, RiskLimits


@dataclass
class RiskCheckResult:
    approved: bool
    reasons: list[str]
    adjusted_weight: float


def check_position(
    ticker: str,
    proposed_weight: float,
    current_weights: dict[str, float],
    limits: RiskLimits = RISK_LIMITS,
) -> RiskCheckResult:
    """Check a single proposed position weight against portfolio risk limits.

    Clamps rather than outright rejecting where sensible (position-size
    limit), but hard-rejects when the *portfolio-level* limit (gross
    exposure) would be breached, since that can't be fixed by shrinking one
    position alone without recomputing the whole book.
    """
    reasons: list[str] = []
    adjusted = proposed_weight

    if abs(adjusted) > limits.max_position_weight:
        reasons.append(
            f"proposed weight {proposed_weight:.2%} exceeds max_position_weight "
            f"{limits.max_position_weight:.2%}; clamped"
        )
        adjusted = limits.max_position_weight * (1 if adjusted > 0 else -1)

    other_gross = sum(abs(w) for t, w in current_weights.items() if t != ticker)
    prospective_gross = other_gross + abs(adjusted)
    approved = True
    if prospective_gross > limits.max_gross_exposure:
        reasons.append(
            f"prospective gross exposure {prospective_gross:.2%} would exceed "
            f"max_gross_exposure {limits.max_gross_exposure:.2%}; position rejected"
        )
        approved = False
        adjusted = 0.0

    return RiskCheckResult(approved=approved, reasons=reasons, adjusted_weight=adjusted)


def check_drawdown_halt(equity_curve: pd.Series, limits: RiskLimits = RISK_LIMITS) -> RiskCheckResult:
    """Check whether trading should be halted based on realized drawdown so far."""
    if equity_curve.empty:
        return RiskCheckResult(approved=True, reasons=[], adjusted_weight=1.0)

    running_max = equity_curve.cummax()
    drawdown = equity_curve / running_max - 1.0
    current_dd = float(drawdown.iloc[-1])

    reasons = []
    approved = True
    if current_dd <= -limits.max_rolling_drawdown:
        reasons.append(
            f"current drawdown {current_dd:.2%} breaches max_rolling_drawdown "
            f"-{limits.max_rolling_drawdown:.2%}; halting new positions"
        )
        approved = False

    if len(equity_curve) >= 2:
        daily_return = equity_curve.iloc[-1] / equity_curve.iloc[-2] - 1.0
        if daily_return <= -limits.max_daily_drawdown:
            reasons.append(
                f"single-day loss {daily_return:.2%} breaches max_daily_drawdown "
                f"-{limits.max_daily_drawdown:.2%}; halting new positions"
            )
            approved = False

    return RiskCheckResult(approved=approved, reasons=reasons, adjusted_weight=1.0 if approved else 0.0)
