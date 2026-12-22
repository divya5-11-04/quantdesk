"""
Central configuration for QuantDesk.

Every agent imports from here instead of hardcoding paths/params, so the
whole system can be reconfigured (tickers, DB location, model hyperparams)
from one place.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
ROOT_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT_DIR / "data"
SAMPLE_DATA_DIR = DATA_DIR / "sample"
DB_PATH = Path(os.environ.get("QUANTDESK_DB_PATH", DATA_DIR / "quantdesk.db"))
MODEL_REGISTRY_DIR = Path(
    os.environ.get("QUANTDESK_MODEL_DIR", ROOT_DIR / "model_registry")
)
MLFLOW_TRACKING_URI = os.environ.get(
    "MLFLOW_TRACKING_URI", f"sqlite:///{(ROOT_DIR / 'mlflow.db').as_posix()}"
)

# ---------------------------------------------------------------------------
# Universe / data
# ---------------------------------------------------------------------------
DEFAULT_TICKERS = ["AAPL", "MSFT", "GOOGL", "AMZN", "SPY"]
DEFAULT_LOOKBACK_DAYS = 365 * 3  # 3 years of history for training

# ---------------------------------------------------------------------------
# Feature engineering
# ---------------------------------------------------------------------------
FEATURE_WINDOWS = [5, 10, 20, 60]  # rolling windows (trading days)
SEQUENCE_LENGTH = 30  # lookback window fed to the sequence model

# ---------------------------------------------------------------------------
# Modeling / validation
# ---------------------------------------------------------------------------
TARGET_HORIZON_DAYS = 1  # predict next-day direction
WALK_FORWARD_TRAIN_WINDOW = 252 * 2  # ~2 years
WALK_FORWARD_TEST_WINDOW = 21  # ~1 month
WALK_FORWARD_STEP = 21

# ---------------------------------------------------------------------------
# Backtest economics — deliberately not zero. A backtest with no costs is a
# fantasy backtest; Tower-type reviewers will look for exactly this.
# ---------------------------------------------------------------------------
TRANSACTION_COST_BPS = 5.0  # 5 basis points per trade (round-trip split half/half)
SLIPPAGE_BPS = 2.0

# ---------------------------------------------------------------------------
# Risk limits (used by the Risk Agent)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class RiskLimits:
    max_position_weight: float = 0.25       # max weight in a single ticker
    max_gross_exposure: float = 1.0         # no leverage by default
    max_daily_drawdown: float = 0.05        # halt trading past -5% in a day
    max_rolling_drawdown: float = 0.20      # halt strategy past -20% peak-to-trough
    tickers: list[str] = field(default_factory=lambda: list(DEFAULT_TICKERS))


RISK_LIMITS = RiskLimits()

# ---------------------------------------------------------------------------
# Serving / retraining
# ---------------------------------------------------------------------------
API_HOST = os.environ.get("QUANTDESK_API_HOST", "0.0.0.0")
API_PORT = int(os.environ.get("QUANTDESK_API_PORT", "8000"))
PROMOTION_MIN_IMPROVEMENT = 0.0  # candidate must be >= current on val Sharpe to be promoted
