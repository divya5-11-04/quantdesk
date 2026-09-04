"""
FastAPI serving layer.

Exposes the currently-registered model for a ticker over HTTP. Kept
deliberately simple (reads the model registry's `latest.json` pointer on
every predict call) so "promoting" a new model is just the retrain job
writing a new pointer -- no server restart needed, which is the actual
behavior you want from a "production" serving layer.

Run:
    uvicorn quantdesk.serving.api:app --host 0.0.0.0 --port 8000
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from quantdesk.config import MODEL_REGISTRY_DIR
from quantdesk.db import init_db, read_ohlcv
from quantdesk.feature_agent.features import build_features
from quantdesk.utils.logging import get_logger

log = get_logger(__name__)
app = FastAPI(title="QuantDesk Serving API", version="0.1.0")

init_db()

# very small in-process log of served predictions, used by the monitoring
# dashboard to compute latency + drift stats without a separate DB table.
_PREDICTION_LOG: list[dict] = []
_MAX_LOG_SIZE = 5000


class PredictResponse(BaseModel):
    ticker: str
    model_name: str
    model_version: str
    latest_feature_date: str | None
    latency_ms: float


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/predict/{ticker}", response_model=PredictResponse)
def predict(ticker: str) -> PredictResponse:
    """Return the latest registered model's metadata for a ticker.

    Note: this endpoint intentionally reports model *metadata* and the
    feature snapshot date rather than a raw probability, because this
    project's local registry stores validation summaries rather than a
    pickled model binary by default (see README "production hardening").
    Wiring a real pickled/ONNX artifact + `model.predict_proba` here is a
    small, isolated change to this one function.
    """
    start = time.perf_counter()
    ticker = ticker.upper()
    latest_path = MODEL_REGISTRY_DIR / ticker / "latest.json"
    if not latest_path.exists():
        raise HTTPException(status_code=404, detail=f"no trained model registered for {ticker}")

    with open(latest_path) as f:
        pointer = json.load(f)
    with open(Path(pointer["path"]) / "metadata.json") as f:
        metadata = json.load(f)

    df = read_ohlcv(ticker)
    latest_feature_date = None
    if not df.empty:
        features = build_features(df).dropna()
        if not features.empty:
            latest_feature_date = str(features.index[-1])

    latency_ms = (time.perf_counter() - start) * 1000
    response = PredictResponse(
        ticker=ticker,
        model_name=metadata["model_name"],
        model_version=metadata["version"],
        latest_feature_date=latest_feature_date,
        latency_ms=round(latency_ms, 3),
    )

    _PREDICTION_LOG.append({"timestamp": time.time(), **response.model_dump()})
    if len(_PREDICTION_LOG) > _MAX_LOG_SIZE:
        del _PREDICTION_LOG[: len(_PREDICTION_LOG) - _MAX_LOG_SIZE]

    return response


@app.get("/monitoring/predictions")
def recent_predictions(limit: int = 200) -> list[dict]:
    """Recent served predictions, for the monitoring dashboard."""
    return _PREDICTION_LOG[-limit:]


@app.get("/monitoring/registry/{ticker}")
def registry_status(ticker: str) -> dict:
    """Current registered model + validation summary for a ticker."""
    ticker = ticker.upper()
    latest_path = MODEL_REGISTRY_DIR / ticker / "latest.json"
    if not latest_path.exists():
        raise HTTPException(status_code=404, detail=f"no trained model registered for {ticker}")
    with open(latest_path) as f:
        pointer = json.load(f)
    with open(Path(pointer["path"]) / "metadata.json") as f:
        return json.load(f)
