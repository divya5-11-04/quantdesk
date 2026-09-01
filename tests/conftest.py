import pandas as pd
import pytest

from quantdesk.data_agent.fetch import _synthetic_ohlcv


@pytest.fixture
def ohlcv_df() -> pd.DataFrame:
    """~4 years of deterministic synthetic OHLCV for AAPL."""
    return _synthetic_ohlcv("AAPL", "2020-01-01", "2024-01-01")
