"""
Feature Agent — an MCP server exposing feature-engineering tools.

Run standalone:  python -m quantdesk.feature_agent.server

Tools exposed:
    build_features_for_ticker(ticker, start, end) -> engineered feature table (JSON)
"""
from __future__ import annotations

import json

from mcp.server.fastmcp import FastMCP

from quantdesk.db import read_ohlcv
from quantdesk.feature_agent.features import make_training_frame
from quantdesk.utils.logging import get_logger

log = get_logger(__name__)
mcp = FastMCP("quantdesk-feature-agent")


@mcp.tool()
def build_features_for_ticker(ticker: str, start: str, end: str) -> str:
    """Build the engineered feature + target table for a ticker over a date range.

    Reads cached OHLCV from the shared SQLite store (populated by the Data
    Agent) and returns engineered features + the next-day-direction target
    as JSON records, with lookahead-safe NaN rows already dropped.
    """
    df = read_ohlcv(ticker, start, end)
    if df.empty:
        return json.dumps(
            {"ticker": ticker, "error": "no cached OHLCV found; call get_ohlcv first"}
        )
    frame = make_training_frame(df)
    records = json.loads(frame.reset_index().to_json(orient="records", date_format="iso"))
    log.info("Built %d feature rows for %s [%s -> %s]", len(records), ticker, start, end)
    return json.dumps({"ticker": ticker, "n_rows": len(records), "records": records})


if __name__ == "__main__":
    mcp.run(transport="stdio")
