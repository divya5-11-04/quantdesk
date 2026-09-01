"""
Backtest Agent — an MCP server exposing backtesting tools.

Run standalone: python -m quantdesk.backtest_agent.server

Tools exposed:
    run_walk_forward_backtest(ticker, start, end) -> full walk-forward
        train/predict/backtest loop, stitched into one out-of-sample equity
        curve, with results logged to the backtest_runs table.
"""
from __future__ import annotations

import json
import uuid

import pandas as pd

from mcp.server.fastmcp import FastMCP

from quantdesk.backtest_agent.backtest import (
    probabilities_to_positions,
    result_to_dict,
    run_backtest,
)
from quantdesk.db import init_db, log_backtest_run, read_ohlcv
from quantdesk.feature_agent.features import make_training_frame
from quantdesk.model_agent.baseline import BaselineModel
from quantdesk.model_agent.walk_forward import walk_forward_splits
from quantdesk.utils.logging import get_logger

log = get_logger(__name__)
mcp = FastMCP("quantdesk-backtest-agent")
init_db()


@mcp.tool()
def run_walk_forward_backtest(
    ticker: str, start: str, end: str, long_threshold: float = 0.55
) -> str:
    """Run a full out-of-sample backtest: for each walk-forward fold, train on
    the past window, predict the following window, and stitch the
    out-of-sample predictions into one continuous equity curve with
    transaction costs applied. This is the single most important tool in
    the system for judging whether a model is actually useful.
    """
    df = read_ohlcv(ticker, start, end)
    if df.empty:
        return json.dumps({"error": f"no cached OHLCV for {ticker}; call get_ohlcv first"})

    frame = make_training_frame(df)
    feature_cols = [c for c in frame.columns if not c.startswith("target")]

    all_proba = []
    for train_idx, test_idx in walk_forward_splits(len(frame)):
        train_frame = frame.iloc[train_idx]
        test_frame = frame.iloc[test_idx]
        model = BaselineModel().fit(train_frame[feature_cols], train_frame["target_1d"])
        proba = model.predict_proba(test_frame[feature_cols])
        all_proba.append(pd.Series(proba, index=test_frame.index))

    if not all_proba:
        return json.dumps({"error": "not enough history for a single walk-forward fold"})

    proba_series = pd.concat(all_proba).sort_index()
    positions = probabilities_to_positions(proba_series, long_threshold=long_threshold)
    close = df.loc[proba_series.index, "Close"]
    result = run_backtest(close, positions)
    metrics = result_to_dict(result)

    run_id = str(uuid.uuid4())
    log_backtest_run(
        {
            "run_id": run_id,
            "model_name": "baseline_gbm",
            "model_version": "walk_forward_stitched",
            "ticker": ticker,
            "start_date": str(proba_series.index[0]),
            "end_date": str(proba_series.index[-1]),
            "sharpe": metrics["sharpe"],
            "max_drawdown": metrics["max_drawdown"],
            "hit_rate": metrics["hit_rate"],
            "total_return": metrics["total_return"],
            "n_trades": metrics["n_trades"],
        }
    )
    log.info("Backtest %s for %s: %s", run_id, ticker, metrics)

    return json.dumps({"run_id": run_id, "ticker": ticker, "metrics": metrics})


if __name__ == "__main__":
    mcp.run(transport="stdio")
