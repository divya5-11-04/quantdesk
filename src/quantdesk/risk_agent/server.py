"""
Risk Agent — an MCP server exposing portfolio risk-check tools.

Run standalone: python -m quantdesk.risk_agent.server

Tools exposed:
    check_position_limits(ticker, proposed_weight, current_weights_json)
    check_drawdown_halt(equity_curve_json)
"""
from __future__ import annotations

import json

import pandas as pd
from mcp.server.fastmcp import FastMCP

from quantdesk.risk_agent.rules import check_drawdown_halt as _check_drawdown_halt
from quantdesk.risk_agent.rules import check_position as _check_position
from quantdesk.utils.logging import get_logger

log = get_logger(__name__)
mcp = FastMCP("quantdesk-risk-agent")


@mcp.tool()
def check_position_limits(ticker: str, proposed_weight: float, current_weights_json: str = "{}") -> str:
    """Check a proposed position weight (e.g. 0.2 for 20% of the book) against
    portfolio risk limits. ``current_weights_json`` is a JSON object of the
    rest of the book's current weights, e.g. '{"MSFT": 0.15, "SPY": 0.3}'.
    """
    current_weights = json.loads(current_weights_json)
    result = _check_position(ticker, proposed_weight, current_weights)
    log.info("Risk check for %s (proposed=%.2f): approved=%s", ticker, proposed_weight, result.approved)
    return json.dumps(
        {"approved": result.approved, "reasons": result.reasons, "adjusted_weight": result.adjusted_weight}
    )


@mcp.tool()
def check_drawdown(equity_curve_json: str) -> str:
    """Check whether trading should be halted given an equity curve.

    ``equity_curve_json`` should be a JSON list of cumulative equity values,
    e.g. '[1.0, 1.01, 0.98, 0.91]'.
    """
    values = json.loads(equity_curve_json)
    equity_curve = pd.Series(values)
    result = _check_drawdown_halt(equity_curve)
    return json.dumps(
        {"approved": result.approved, "reasons": result.reasons, "adjusted_weight": result.adjusted_weight}
    )


if __name__ == "__main__":
    mcp.run(transport="stdio")
