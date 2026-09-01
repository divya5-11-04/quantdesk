"""
Baseline model: gradient-boosted trees on engineered tabular features.

This exists on purpose, not as a throwaway. In market prediction, a
well-regularized GBM on good features is a legitimately strong baseline,
and any fancier model (the LSTM in ``sequence_model.py``) has to actually
beat it on walk-forward validation to justify its complexity. Reporting
"our deep model beat a sensible baseline by X" is far more credible than
reporting a deep model's number in isolation.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

try:
    from xgboost import XGBClassifier

    _HAS_XGBOOST = True
except ImportError:  # pragma: no cover - exercised when xgboost isn't installed
    from sklearn.ensemble import GradientBoostingClassifier

    _HAS_XGBOOST = False


@dataclass
class BaselineModel:
    """Thin, sklearn-compatible wrapper so callers don't care which backend is used."""

    n_estimators: int = 200
    max_depth: int = 3
    learning_rate: float = 0.05
    random_state: int = 42
    model: object = None
    backend: str = "xgboost" if _HAS_XGBOOST else "sklearn_gbm"

    def __post_init__(self) -> None:
        if _HAS_XGBOOST:
            self.model = XGBClassifier(
                n_estimators=self.n_estimators,
                max_depth=self.max_depth,
                learning_rate=self.learning_rate,
                subsample=0.8,
                colsample_bytree=0.8,
                eval_metric="logloss",
                random_state=self.random_state,
                n_jobs=-1,
            )
        else:
            self.model = GradientBoostingClassifier(
                n_estimators=self.n_estimators,
                max_depth=self.max_depth,
                learning_rate=self.learning_rate,
                random_state=self.random_state,
            )

    def fit(self, X: pd.DataFrame, y: pd.Series) -> "BaselineModel":
        self.model.fit(X, y)
        return self

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        return self.model.predict_proba(X)[:, 1]

    def predict(self, X: pd.DataFrame, threshold: float = 0.5) -> np.ndarray:
        return (self.predict_proba(X) >= threshold).astype(int)

    def feature_importances(self, feature_names: list[str]) -> pd.Series:
        importances = getattr(self.model, "feature_importances_", None)
        if importances is None:
            return pd.Series(dtype=float)
        return pd.Series(importances, index=feature_names).sort_values(ascending=False)
