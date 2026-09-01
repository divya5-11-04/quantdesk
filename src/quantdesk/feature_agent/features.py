"""
Feature engineering, kept as pure pandas transforms on OHLCV data.

Deliberately separated from the MCP server / IO layer so this module can be
unit tested in isolation with a plain DataFrame -- no DB, no network, no
subprocess needed.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from quantdesk.config import FEATURE_WINDOWS, TARGET_HORIZON_DAYS


def build_features(df: pd.DataFrame, windows: list[int] | None = None) -> pd.DataFrame:
    """Given raw OHLCV (columns Open/High/Low/Close/Volume), return engineered features.

    All features are computed causally (only using information available up
    to and including the current row) so there is no lookahead leakage.
    """
    windows = windows or FEATURE_WINDOWS
    out = pd.DataFrame(index=df.index)

    close = df["Close"]
    volume = df["Volume"]
    ret = close.pct_change()

    out["log_return_1d"] = np.log(close / close.shift(1))

    for w in windows:
        out[f"return_{w}d"] = close.pct_change(w)
        out[f"volatility_{w}d"] = ret.rolling(w).std()
        out[f"volume_z_{w}d"] = _zscore(volume, w)
        out[f"momentum_{w}d"] = close / close.rolling(w).mean() - 1.0

    out["rsi_14"] = _rsi(close, period=14)
    out["hl_range_pct"] = (df["High"] - df["Low"]) / df["Close"]
    out["close_to_high_20d"] = close / df["High"].rolling(20).max() - 1.0
    out["close_to_low_20d"] = close / df["Low"].rolling(20).min() - 1.0

    return out


def build_target(df: pd.DataFrame, horizon: int | None = None) -> pd.Series:
    """Binary target: 1 if Close is higher ``horizon`` days ahead, else 0.

    This is intentionally the simplest sensible target (next-period
    direction). It's shifted so the label at row t is knowable only at
    t + horizon -- callers must drop the trailing rows with NaN targets
    before training.
    """
    horizon = horizon or TARGET_HORIZON_DAYS
    future_close = df["Close"].shift(-horizon)
    target = (future_close > df["Close"]).astype("float")
    target[future_close.isna()] = np.nan
    return target.rename(f"target_{horizon}d")


def make_training_frame(
    df: pd.DataFrame, windows: list[int] | None = None, horizon: int | None = None
) -> pd.DataFrame:
    """Convenience: features + target, aligned and with NaN rows dropped."""
    features = build_features(df, windows=windows)
    target = build_target(df, horizon=horizon)
    frame = features.join(target)
    return frame.dropna()


def _zscore(series: pd.Series, window: int) -> pd.Series:
    roll_mean = series.rolling(window).mean()
    roll_std = series.rolling(window).std()
    return (series - roll_mean) / roll_std.replace(0, np.nan)


def _rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.rolling(period).mean()
    avg_loss = loss.rolling(period).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    rsi = 100 - (100 / (1 + rs))
    return rsi
