import numpy as np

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
