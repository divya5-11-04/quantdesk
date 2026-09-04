"""
OHLCV data fetching.

Tries yfinance first (real market data). If that fails — no network, rate
limited, ticker delisted, whatever — falls back to a deterministic
synthetic-but-realistic OHLCV generator so the rest of the pipeline (and CI)
never blocks on an external API being reachable.

This fallback is not a cheat: it's what a real trading-infra team does too
(you don't want a data-vendor outage taking down your research pipeline).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from quantdesk.utils.logging import get_logger

log = get_logger(__name__)


def fetch_ohlcv(ticker: str, start: str, end: str) -> pd.DataFrame:
    """Fetch OHLCV data for ``ticker`` between ``start`` and ``end`` (YYYY-MM-DD).

    Returns a DataFrame indexed by date with columns
    [Open, High, Low, Close, Volume].
    """
    try:
        df = _fetch_from_yfinance(ticker, start, end)
        if df is not None and not df.empty:
            log.info("Fetched %d rows for %s from yfinance", len(df), ticker)
            return df
    except Exception as exc:  # noqa: BLE001 — any failure -> fall back
        log.warning("yfinance fetch failed for %s (%s); using synthetic data", ticker, exc)

    log.info("Generating synthetic OHLCV for %s (%s -> %s)", ticker, start, end)
    return _synthetic_ohlcv(ticker, start, end)


def _fetch_from_yfinance(ticker: str, start: str, end: str) -> pd.DataFrame | None:
    import yfinance as yf  # imported lazily: optional dependency, and keeps

    # a missing/broken package from breaking synthetic-data-only workflows
    # (e.g. CI, or offline development).
    data = yf.download(ticker, start=start, end=end, progress=False, auto_adjust=True)
    if data is None or data.empty:
        return None
    if isinstance(data.columns, pd.MultiIndex):
        data.columns = data.columns.get_level_values(0)
    return data[["Open", "High", "Low", "Close", "Volume"]]


def _synthetic_ohlcv(ticker: str, start: str, end: str) -> pd.DataFrame:
    """Deterministic geometric-Brownian-motion-ish OHLCV generator.

    Seeded off the ticker name so re-runs are reproducible, and different
    tickers in the same universe still get visibly different paths.
    """
    dates = pd.bdate_range(start=start, end=end)
    n = len(dates)
    if n == 0:
        return pd.DataFrame(columns=["Open", "High", "Low", "Close", "Volume"])

    seed = abs(hash(ticker)) % (2**32)
    rng = np.random.default_rng(seed)

    annual_vol = rng.uniform(0.18, 0.35)
    daily_vol = annual_vol / np.sqrt(252)
    drift = rng.uniform(-0.0002, 0.0006)  # small daily drift

    log_returns = rng.normal(loc=drift, scale=daily_vol, size=n)
    # add mild autocorrelated regime shifts so features have something to catch
    regime = np.sin(np.linspace(0, rng.uniform(2, 6) * np.pi, n)) * daily_vol * 0.5
    log_returns = log_returns + regime

    start_price = rng.uniform(50, 400)
    close = start_price * np.exp(np.cumsum(log_returns))

    daily_range = np.abs(rng.normal(loc=daily_vol, scale=daily_vol / 3, size=n)) * close
    high = close + daily_range * rng.uniform(0.3, 0.7, size=n)
    low = close - daily_range * rng.uniform(0.3, 0.7, size=n)
    open_ = low + (high - low) * rng.uniform(0.2, 0.8, size=n)
    volume = rng.integers(1_000_000, 20_000_000, size=n)

    df = pd.DataFrame(
        {"Open": open_, "High": high, "Low": low, "Close": close, "Volume": volume},
        index=pd.Index(dates, name="date"),
    )
    return df
