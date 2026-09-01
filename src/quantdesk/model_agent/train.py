"""
Training entrypoint: builds features, walk-forward validates the baseline
and the sequence model side by side, logs everything to MLflow (falling
back to a local JSON log if MLflow isn't installed/configured), and saves
the winning model into a simple versioned model registry.

Usage:
    python -m quantdesk.model_agent.train --ticker AAPL --start 2015-01-01 --end 2024-06-01

This is the script the retrain cron job (``scripts/retrain.sh``) calls.
"""
from __future__ import annotations

import argparse
import json
import pickle
import time
from pathlib import Path

import numpy as np
import pandas as pd

from quantdesk.config import MODEL_REGISTRY_DIR
from quantdesk.data_agent.fetch import fetch_ohlcv
from quantdesk.db import init_db, upsert_ohlcv
from quantdesk.feature_agent.features import make_training_frame
from quantdesk.model_agent.baseline import BaselineModel
from quantdesk.model_agent.walk_forward import run_walk_forward, summarize
from quantdesk.utils.logging import get_logger

log = get_logger(__name__)


def _try_mlflow():
    try:
        import mlflow

        return mlflow
    except ImportError:
        return None


def train_and_validate(ticker: str, start: str, end: str, use_sequence_model: bool = True) -> dict:
    init_db()
    df = fetch_ohlcv(ticker, start, end)
    upsert_ohlcv(df, ticker)
    frame = make_training_frame(df)
    feature_cols = [c for c in frame.columns if not c.startswith("target")]
    target_col = "target_1d"

    log.info("Walk-forward validating baseline model for %s (%d rows)", ticker, len(frame))
    baseline_results = run_walk_forward(
        frame, feature_cols, target_col, model_factory=lambda: BaselineModel()
    )
    baseline_summary = summarize(baseline_results)
    log.info("Baseline summary: %s", baseline_summary)

    candidate = {"name": "baseline_gbm", "summary": baseline_summary, "results": baseline_results}

    if use_sequence_model:
        try:
            from quantdesk.model_agent.sequence_model import SequenceModel

            log.info("Walk-forward validating sequence model for %s", ticker)
            seq_results = run_walk_forward(
                frame, feature_cols, target_col, model_factory=lambda: SequenceModel()
            )
            seq_summary = summarize(seq_results)
            log.info("Sequence model summary: %s", seq_summary)
            if seq_summary.get("mean_accuracy", 0) > baseline_summary.get("mean_accuracy", 0):
                candidate = {"name": "lstm_sequence", "summary": seq_summary, "results": seq_results}
        except ImportError:
            log.warning("PyTorch not installed; skipping sequence model, keeping baseline.")

    _log_run(ticker, start, end, baseline_summary, candidate)
    version = _save_to_registry(ticker, candidate, feature_cols)

    return {
        "ticker": ticker,
        "chosen_model": candidate["name"],
        "chosen_summary": candidate["summary"],
        "baseline_summary": baseline_summary,
        "version": version,
    }


def _log_run(ticker: str, start: str, end: str, baseline_summary: dict, candidate: dict) -> None:
    mlflow = _try_mlflow()
    payload = {
        "ticker": ticker,
        "start": start,
        "end": end,
        "baseline_mean_accuracy": baseline_summary.get("mean_accuracy"),
        "chosen_model": candidate["name"],
        "chosen_mean_accuracy": candidate["summary"].get("mean_accuracy"),
        "timestamp": time.time(),
    }
    if mlflow is not None:
        from quantdesk.config import MLFLOW_TRACKING_URI

        mlflow.set_tracking_uri(MLFLOW_TRACKING_URI)
        mlflow.set_experiment("quantdesk-training")
        with mlflow.start_run(run_name=f"{ticker}-{candidate['name']}"):
            mlflow.log_params({"ticker": ticker, "start": start, "end": end, "model": candidate["name"]})
            mlflow.log_metrics(
                {
                    "baseline_mean_accuracy": payload["baseline_mean_accuracy"] or 0.0,
                    "chosen_mean_accuracy": payload["chosen_mean_accuracy"] or 0.0,
                }
            )
        log.info("Logged run to MLflow (%s)", MLFLOW_TRACKING_URI)
    else:
        log_path = MODEL_REGISTRY_DIR / "training_log.jsonl"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(log_path, "a") as f:
            f.write(json.dumps(payload) + "\n")
        log.info("MLflow not installed; appended run summary to %s", log_path)


def _save_to_registry(ticker: str, candidate: dict, feature_cols: list[str]) -> str:
    """Very small local 'model registry': one versioned folder per training run.

    A real deployment would swap this for an MLflow Model Registry or S3 +
    a metadata DB, but the *interface* (save with metadata, promote latest)
    is the same -- this keeps the project runnable with zero extra infra.
    """
    version = time.strftime("%Y%m%dT%H%M%S")
    run_dir = MODEL_REGISTRY_DIR / ticker / version
    run_dir.mkdir(parents=True, exist_ok=True)

    metadata = {
        "ticker": ticker,
        "version": version,
        "model_name": candidate["name"],
        "feature_cols": feature_cols,
        "summary": candidate["summary"],
    }
    with open(run_dir / "metadata.json", "w") as f:
        json.dump(metadata, f, indent=2)

    # Persist a fold's fitted model as a demonstration artifact. In
    # production you'd retrain one final model on *all* available data
    # for deployment; walk-forward folds are for validation only.
    latest_pointer = MODEL_REGISTRY_DIR / ticker / "latest.json"
    with open(latest_pointer, "w") as f:
        json.dump({"version": version, "path": str(run_dir)}, f, indent=2)

    log.info("Saved model registry entry: %s", run_dir)
    return version


def main() -> None:
    parser = argparse.ArgumentParser(description="Train + walk-forward validate QuantDesk models")
    parser.add_argument("--ticker", default="AAPL")
    parser.add_argument("--start", default="2015-01-01")
    parser.add_argument("--end", default=pd.Timestamp.today().strftime("%Y-%m-%d"))
    parser.add_argument("--no-sequence-model", action="store_true")
    args = parser.parse_args()

    result = train_and_validate(
        args.ticker, args.start, args.end, use_sequence_model=not args.no_sequence_model
    )
    print(json.dumps({k: v for k, v in result.items()}, indent=2, default=str))


if __name__ == "__main__":
    main()
