"""
Data Agent — an MCP server exposing market-data tools.

Run standalone (for the Orchestrator to spawn over stdio):

    python -m quantdesk.data_agent.server

Tools exposed:
    get_ohlcv(ticker, start, end)          -> fetch + cache OHLCV, return as JSON records
    refresh_universe(tickers, start, end)  -> bulk-refresh the default ticker universe
"""
from __future__ import annotations

import json
from typing import Any

from mcp.server.fastmcp import FastMCP

from quantdesk.config import DEFAULT_TICKERS, DEFAULT_LOOKBACK_DAYS
from quantdesk.data_agent.fetch import fetch_ohlcv
from quantdesk.db import init_db, read_ohlcv, upsert_ohlcv
from quantdesk.utils.logging import get_logger

log = get_logger(__name__)
mcp = FastMCP("quantdesk-data-agent")

init_db()


@mcp.tool()
def get_ohlcv(ticker: str, start: str, end: str) -> str:
    """Fetch OHLCV data for a ticker between two dates (YYYY-MM-DD).

    Checks the local SQLite cache first; if the requested range isn't
    fully cached, fetches fresh data (real market data via yfinance, with
    an offline-safe synthetic fallback) and upserts it into the cache.

    Returns a JSON string: {"ticker": ..., "n_rows": ..., "records": [...]}.
    """
    cached = read_ohlcv(ticker, start, end)
    if not cached.empty and len(cached) > 0:
        log.info("Cache hit for %s [%s -> %s]: %d rows", ticker, start, end, len(cached))
        df = cached
    else:
        df = fetch_ohlcv(ticker, start, end)
        upsert_ohlcv(df, ticker)

    records = json.loads(df.reset_index().to_json(orient="records", date_format="iso"))
    return json.dumps({"ticker": ticker, "n_rows": len(records), "records": records})


@mcp.tool()
def refresh_universe(tickers: list[str] | None = None, lookback_days: int | None = None) -> str:
    """Refresh OHLCV data for a list of tickers (defaults to the configured universe).

    Returns a JSON summary of rows written per ticker.
    """
    import datetime as dt

    tickers = tickers or DEFAULT_TICKERS
    lookback_days = lookback_days or DEFAULT_LOOKBACK_DAYS
    end = dt.date.today().isoformat()
    start = (dt.date.today() - dt.timedelta(days=lookback_days)).isoformat()

    summary: dict[str, Any] = {}
    for ticker in tickers:
        df = fetch_ohlcv(ticker, start, end)
        n = upsert_ohlcv(df, ticker)
        summary[ticker] = n
        log.info("Refreshed %s: %d rows [%s -> %s]", ticker, n, start, end)
    return json.dumps({"start": start, "end": end, "rows_written": summary})


if __name__ == "__main__":
    mcp.run(transport="stdio")
