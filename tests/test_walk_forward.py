import numpy as np
import pytest

from quantdesk.feature_agent.features import make_training_frame
from quantdesk.model_agent.baseline import BaselineModel
from quantdesk.model_agent.walk_forward import (
    run_walk_forward,
    summarize,
    walk_forward_splits,
)


def test_walk_forward_splits_are_strictly_time_ordered_and_non_overlapping():
    splits = list(walk_forward_splits(n=1000, train_window=500, test_window=50, step=50))
    assert len(splits) > 0
    for train_idx, test_idx in splits:
        assert train_idx.max() < test_idx.min(), "train indices must all precede test indices"
        assert len(set(train_idx) & set(test_idx)) == 0


def test_walk_forward_splits_roll_forward_by_step():
    splits = list(walk_forward_splits(n=1000, train_window=500, test_window=50, step=50))
    starts = [train_idx[0] for train_idx, _ in splits]
    diffs = np.diff(starts)
    assert (diffs == 50).all()


def test_run_walk_forward_end_to_end(ohlcv_df):
    frame = make_training_frame(ohlcv_df)
    feature_cols = [c for c in frame.columns if not c.startswith("target")]

    results = run_walk_forward(
        frame,
        feature_cols,
        "target_1d",
        model_factory=lambda: BaselineModel(n_estimators=20),
        train_window=252,
        test_window=21,
        step=21,
    )
    assert len(results) > 0
    for r in results:
        assert 0.0 <= r.accuracy <= 1.0
        assert len(r.predicted_proba) == len(r.y_true)

    summary = summarize(results)
    assert summary["n_folds"] == len(results)
    assert 0.0 <= summary["mean_accuracy"] <= 1.0


def test_models_that_need_history_get_past_rows_and_score_every_test_day(ohlcv_df):
    """Regression: a test window shorter than the sequence length produced no predictions."""
    frame = make_training_frame(ohlcv_df)
    features = [c for c in frame.columns if not c.startswith("target")]
    seen = []

    class NeedsHistory:
        context_rows = 29

        def fit(self, X, y):
            self.train_end = X.index[-1]

        def predict_proba(self, X):
            seen.append((X.index[0], self.train_end, len(X)))
            return np.full(len(X) - self.context_rows, 0.5)

    results = run_walk_forward(
        frame, features, "target_1d", NeedsHistory, train_window=100, test_window=21, step=21
    )
    assert results
    assert all(len(r.predicted_proba) == 21 for r in results)
    assert all(first <= train_end and n == 50 for first, train_end, n in seen)


def test_sequence_model_validates_on_windows_shorter_than_its_sequence(ohlcv_df):
    pytest.importorskip("torch")
    from quantdesk.model_agent.sequence_model import SequenceModel, SequenceModelConfig

    frame = make_training_frame(ohlcv_df)
    features = [c for c in frame.columns if not c.startswith("target")]
    config = SequenceModelConfig(seq_len=30, max_epochs=1)
    results = run_walk_forward(
        frame.iloc[:221], features, "target_1d", lambda: SequenceModel(config),
        train_window=200, test_window=21, step=21,
    )
    assert [len(r.predicted_proba) for r in results] == [21]
