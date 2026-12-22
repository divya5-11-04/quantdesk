"""
A small PyTorch sequence model over rolling windows of engineered features.

Kept deliberately small (one LSTM layer + a linear head) -- the point of
this project is to show you can build and validate a sequence model
correctly (windowing without leakage, early stopping, comparison against a
baseline), not to win a Kaggle leaderboard with a huge architecture on a
few thousand rows of daily data.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
import torch
from torch import nn
from torch.utils.data import DataLoader, Dataset

from quantdesk.config import SEQUENCE_LENGTH


class SequenceDataset(Dataset):
    """Wraps a feature matrix + labels into overlapping fixed-length windows."""

    def __init__(self, X: np.ndarray, y: np.ndarray, seq_len: int = SEQUENCE_LENGTH):
        self.seq_len = seq_len
        self.X = X.astype(np.float32)
        self.y = y.astype(np.float32)

    def __len__(self) -> int:
        return max(0, len(self.X) - self.seq_len + 1)

    def __getitem__(self, idx: int):
        window = self.X[idx : idx + self.seq_len]
        # label corresponds to the target at the *end* of the window,
        # i.e. "predict next-day direction as of the last day in the window"
        label = self.y[idx + self.seq_len - 1]
        return torch.from_numpy(window), torch.tensor(label)


class LSTMClassifier(nn.Module):
    def __init__(self, n_features: int, hidden_size: int = 32, num_layers: int = 1, dropout: float = 0.2):
        super().__init__()
        self.lstm = nn.LSTM(
            input_size=n_features,
            hidden_size=hidden_size,
            num_layers=num_layers,
            batch_first=True,
            dropout=dropout if num_layers > 1 else 0.0,
        )
        self.head = nn.Sequential(
            nn.Linear(hidden_size, 16),
            nn.ReLU(),
            nn.Dropout(dropout),
            nn.Linear(16, 1),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        _, (h_n, _) = self.lstm(x)
        last_hidden = h_n[-1]  # (batch, hidden_size)
        return self.head(last_hidden).squeeze(-1)  # logits


@dataclass
class SequenceModelConfig:
    seq_len: int = SEQUENCE_LENGTH
    hidden_size: int = 32
    num_layers: int = 1
    dropout: float = 0.2
    lr: float = 1e-3
    batch_size: int = 32
    max_epochs: int = 30
    patience: int = 5
    random_state: int = 42


class SequenceModel:
    """Sklearn-ish wrapper: .fit(X, y) / .predict_proba(X) over a DataFrame + Series.

    Internally standardizes features (fit on train only, to avoid leakage),
    builds overlapping windows, and trains an LSTMClassifier with early
    stopping on a small held-out validation slice carved from the *end* of
    the training window (still time-respecting).
    """

    def __init__(self, config: SequenceModelConfig | None = None):
        self.config = config or SequenceModelConfig()
        self.model: LSTMClassifier | None = None
        self._mean: np.ndarray | None = None
        self._std: np.ndarray | None = None
        torch.manual_seed(self.config.random_state)

    @property
    def context_rows(self) -> int:
        """Rows of history needed before the first row that can be scored."""
        return self.config.seq_len - 1

    def _standardize_fit(self, X: np.ndarray) -> np.ndarray:
        self._mean = X.mean(axis=0)
        self._std = X.std(axis=0)
        self._std[self._std == 0] = 1.0
        return (X - self._mean) / self._std

    def _standardize_apply(self, X: np.ndarray) -> np.ndarray:
        return (X - self._mean) / self._std

    def fit(self, X: pd.DataFrame, y: pd.Series) -> "SequenceModel":
        cfg = self.config
        X_np, y_np = X.to_numpy(), y.to_numpy()

        # carve off the last 15% (time-ordered) as an internal validation
        # slice for early stopping -- never shuffled.
        n_val = max(cfg.seq_len + 1, int(len(X_np) * 0.15))
        X_train_raw, X_val_raw = X_np[:-n_val], X_np[-n_val:]
        y_train, y_val = y_np[:-n_val], y_np[-n_val:]

        X_train = self._standardize_fit(X_train_raw)
        X_val = self._standardize_apply(X_val_raw)

        train_ds = SequenceDataset(X_train, y_train, cfg.seq_len)
        val_ds = SequenceDataset(X_val, y_val, cfg.seq_len)
        if len(train_ds) == 0 or len(val_ds) == 0:
            raise ValueError(
                f"Not enough rows ({len(X_np)}) for seq_len={cfg.seq_len}; "
                "provide more history or shrink seq_len."
            )

        train_loader = DataLoader(train_ds, batch_size=cfg.batch_size, shuffle=True)
        val_loader = DataLoader(val_ds, batch_size=cfg.batch_size, shuffle=False)

        self.model = LSTMClassifier(
            n_features=X_np.shape[1], hidden_size=cfg.hidden_size,
            num_layers=cfg.num_layers, dropout=cfg.dropout,
        )
        optimizer = torch.optim.Adam(self.model.parameters(), lr=cfg.lr)
        loss_fn = nn.BCEWithLogitsLoss()

        best_val_loss = float("inf")
        best_state = None
        epochs_no_improve = 0

        for epoch in range(cfg.max_epochs):
            self.model.train()
            for xb, yb in train_loader:
                optimizer.zero_grad()
                logits = self.model(xb)
                loss = loss_fn(logits, yb)
                loss.backward()
                optimizer.step()

            val_loss = self._eval_loss(val_loader, loss_fn)
            if val_loss < best_val_loss - 1e-4:
                best_val_loss = val_loss
                best_state = {k: v.clone() for k, v in self.model.state_dict().items()}
                epochs_no_improve = 0
            else:
                epochs_no_improve += 1
                if epochs_no_improve >= cfg.patience:
                    break

        if best_state is not None:
            self.model.load_state_dict(best_state)
        return self

    def _eval_loss(self, loader: DataLoader, loss_fn: nn.Module) -> float:
        self.model.eval()
        total, n = 0.0, 0
        with torch.no_grad():
            for xb, yb in loader:
                logits = self.model(xb)
                total += loss_fn(logits, yb).item() * len(yb)
                n += len(yb)
        return total / max(n, 1)

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        """Returns one probability per row of X that has a full seq_len window
        preceding it (the first ``seq_len - 1`` rows can't be scored)."""
        X_np = self._standardize_apply(X.to_numpy())
        ds = SequenceDataset(X_np, np.zeros(len(X_np)), self.config.seq_len)
        loader = DataLoader(ds, batch_size=self.config.batch_size, shuffle=False)
        self.model.eval()
        probs = []
        with torch.no_grad():
            for xb, _ in loader:
                logits = self.model(xb)
                probs.append(torch.sigmoid(logits).numpy())
        return np.concatenate(probs) if probs else np.array([])
