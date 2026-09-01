import numpy as np
import pandas as pd

from quantdesk.feature_agent.features import build_features, build_target, make_training_frame


def test_build_features_shape_and_no_full_nan_columns(ohlcv_df):
    feats = build_features(ohlcv_df)
    assert len(feats) == len(ohlcv_df)
    assert feats.shape[1] > 0
    # every column should have *some* non-NaN values (rolling windows will
    # produce leading NaNs, but not be entirely empty)
    assert (feats.notna().sum() > 0).all()


def test_build_target_is_binary_and_shifted(ohlcv_df):
    target = build_target(ohlcv_df, horizon=1)
    non_na = target.dropna()
    assert set(non_na.unique()) <= {0.0, 1.0}
    # the last `horizon` rows must be NaN (unknowable future)
    assert target.iloc[-1:].isna().all()


def test_target_matches_manual_direction_check(ohlcv_df):
    target = build_target(ohlcv_df, horizon=1)
    close = ohlcv_df["Close"]
    for i in range(len(ohlcv_df) - 2):
        expected = 1.0 if close.iloc[i + 1] > close.iloc[i] else 0.0
        assert target.iloc[i] == expected


def test_make_training_frame_has_no_nans(ohlcv_df):
    frame = make_training_frame(ohlcv_df)
    assert frame.isna().sum().sum() == 0
    assert len(frame) > 0
    assert len(frame) < len(ohlcv_df)  # rolling windows must drop some rows


def test_features_are_causal_not_leaking_future_close(ohlcv_df):
    """Truncating the input DataFrame should not change historical feature
    values -- if it did, that would mean a feature is peeking at future
    rows (e.g. via a centered rolling window instead of a trailing one)."""
    full = build_features(ohlcv_df)
    truncated = build_features(ohlcv_df.iloc[:-30])

    common_index = truncated.index
    pd.testing.assert_frame_equal(
        full.loc[common_index], truncated.loc[common_index], check_exact=False, rtol=1e-8
    )
