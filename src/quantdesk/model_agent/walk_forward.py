"""
Walk-forward validation.

Random train/test splits leak future information into training for time
series (a row from March can end up training a model evaluated on
January). This module deliberately only ever trains on a contiguous past
window and evaluates on the immediately following window, then rolls
forward -- the only validation scheme that resembles how the model would
actually be used live.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterator

import numpy as np
import pandas as pd

from quantdesk.config import (
    WALK_FORWARD_STEP,
    WALK_FORWARD_TEST_WINDOW,
    WALK_FORWARD_TRAIN_WINDOW,
)


@dataclass
class FoldResult:
    fold: int
    train_start: str
    train_end: str
    test_start: str
    test_end: str
    accuracy: float
    predicted_proba: pd.Series
    y_true: pd.Series


def walk_forward_splits(
    n: int,
    train_window: int = WALK_FORWARD_TRAIN_WINDOW,
    test_window: int = WALK_FORWARD_TEST_WINDOW,
    step: int = WALK_FORWARD_STEP,
) -> Iterator[tuple[np.ndarray, np.ndarray]]:
    """Yield (train_idx, test_idx) index arrays for successive walk-forward folds."""
    start = 0
    while start + train_window + test_window <= n:
        train_idx = np.arange(start, start + train_window)
        test_idx = np.arange(start + train_window, start + train_window + test_window)
        yield train_idx, test_idx
        start += step


def run_walk_forward(
    frame: pd.DataFrame,
    feature_cols: list[str],
    target_col: str,
    model_factory: Callable[[], object],
    train_window: int = WALK_FORWARD_TRAIN_WINDOW,
    test_window: int = WALK_FORWARD_TEST_WINDOW,
    step: int = WALK_FORWARD_STEP,
) -> list[FoldResult]:
    """Run walk-forward validation and return per-fold results.

    ``model_factory`` must return a fresh, unfit model instance implementing
    ``.fit(X, y)`` and ``.predict_proba(X) -> np.ndarray`` (see BaselineModel).
    A model that needs history to score a row declares it as ``context_rows``.
    A fresh model is trained per fold -- this is intentionally more
    expensive than one train/test split, because it's the only way to get
    an honest read on out-of-sample performance over time.
    """
    results: list[FoldResult] = []
    X_all = frame[feature_cols]
    y_all = frame[target_col]

    for fold, (train_idx, test_idx) in enumerate(
        walk_forward_splits(len(frame), train_window, test_window, step)
    ):
        X_train, y_train = X_all.iloc[train_idx], y_all.iloc[train_idx]
        y_test = y_all.iloc[test_idx]

        model = model_factory()
        model.fit(X_train, y_train)
        # Sequence models need the days before the first test day to score it. Those rows are
        # features from the past, so passing them leaks nothing; no labels are involved.
        context = getattr(model, "context_rows", 0)
        if context > test_idx[0]:
            raise ValueError(f"model needs {context} rows of history, only {test_idx[0]} exist")
        proba = model.predict_proba(X_all.iloc[test_idx[0] - context : test_idx[-1] + 1])
        if len(proba) != len(test_idx):
            raise ValueError(f"expected {len(test_idx)} predictions, got {len(proba)}")
        preds = (proba >= 0.5).astype(int)
        accuracy = float((preds == y_test.values).mean())

        results.append(
            FoldResult(
                fold=fold,
                train_start=str(frame.index[train_idx[0]]),
                train_end=str(frame.index[train_idx[-1]]),
                test_start=str(frame.index[test_idx[0]]),
                test_end=str(frame.index[test_idx[-1]]),
                accuracy=accuracy,
                predicted_proba=pd.Series(proba, index=frame.index[test_idx]),
                y_true=y_test,
            )
        )
    return results


def summarize(results: list[FoldResult]) -> dict:
    """Aggregate fold-level metrics into a single summary dict."""
    if not results:
        return {"n_folds": 0}
    accs = [r.accuracy for r in results]
    return {
        "n_folds": len(results),
        "mean_accuracy": float(np.mean(accs)),
        "std_accuracy": float(np.std(accs)),
        "min_accuracy": float(np.min(accs)),
        "max_accuracy": float(np.max(accs)),
    }
