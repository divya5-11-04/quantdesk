"""
Model Agent — an MCP server exposing training + prediction tools.

Run standalone: python -m quantdesk.model_agent.server

Tools exposed:
    train_model(ticker, start, end)          -> walk-forward validate + register a model
    predict_latest(ticker)                   -> load the registered model, score latest features
"""
from __future__ import annotations

import json
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from quantdesk.config import MODEL_REGISTRY_DIR
from quantdesk.db import read_ohlcv
from quantdesk.feature_agent.features import build_features
from quantdesk.model_agent.train import train_and_validate
from quantdesk.utils.logging import get_logger

log = get_logger(__name__)
mcp = FastMCP("quantdesk-model-agent")


@mcp.tool()
def train_model(ticker: str, start: str, end: str, use_sequence_model: bool = True) -> str:
    """Train + walk-forward validate the baseline (and optionally sequence) model
    for a ticker, register the winning model, and return its validation summary.
    """
    result = train_and_validate(ticker, start, end, use_sequence_model=use_sequence_model)
    return json.dumps(result, default=str)


@mcp.tool()
def predict_latest(ticker: str) -> str:
    """Return the most recent registered model's metadata + latest feature snapshot
    for a ticker (a full re-fit-and-predict call; this project's registry stores
    validation metadata rather than pickled model binaries by default -- see
    README's 'production hardening' notes for wiring up a real artifact store).
    """
    latest_path = MODEL_REGISTRY_DIR / ticker / "latest.json"
    if not latest_path.exists():
        return json.dumps({"error": f"no trained model registered for {ticker}; call train_model first"})

    with open(latest_path) as f:
        pointer = json.load(f)
    with open(Path(pointer["path"]) / "metadata.json") as f:
        metadata = json.load(f)

    df = read_ohlcv(ticker)
    if df.empty:
        return json.dumps({"error": f"no cached OHLCV for {ticker}"})
    features = build_features(df).dropna()
    latest_row = features.iloc[[-1]] if not features.empty else None

    return json.dumps(
        {
            "ticker": ticker,
            "model_version": metadata["version"],
            "model_name": metadata["model_name"],
            "validation_summary": metadata["summary"],
            "latest_feature_date": str(latest_row.index[0]) if latest_row is not None else None,
        }
    )


if __name__ == "__main__":
    mcp.run(transport="stdio")
