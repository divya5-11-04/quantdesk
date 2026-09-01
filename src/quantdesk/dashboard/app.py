"""
QuantDesk monitoring dashboard.

Run:
    streamlit run src/quantdesk/dashboard/app.py

Shows three things a real MLOps setup needs visibility into:
  1. What model is currently in production for each ticker, and how it
     validated (walk-forward accuracy) before being promoted.
  2. Backtest history over time (is the strategy's live-ish performance
     drifting from what validation predicted?).
  3. Serving health: recent prediction latency from the FastAPI layer.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import requests
import streamlit as st

from quantdesk.config import DEFAULT_TICKERS, MODEL_REGISTRY_DIR
from quantdesk.db import get_connection, init_db

st.set_page_config(page_title="QuantDesk Monitoring", layout="wide")
init_db()

API_BASE = "http://localhost:8000"

st.title("QuantDesk — Monitoring Dashboard")
st.caption(
    "Model registry status, backtest history, and serving health for the "
    "multi-agent trading-research system."
)

# ---------------------------------------------------------------------------
# 1. Model registry status
# ---------------------------------------------------------------------------
st.header("Model registry")
cols = st.columns(len(DEFAULT_TICKERS))
for col, ticker in zip(cols, DEFAULT_TICKERS):
    latest_path = MODEL_REGISTRY_DIR / ticker / "latest.json"
    with col:
        st.subheader(ticker)
        if not latest_path.exists():
            st.info("No model registered yet. Run:\n\n"
                    f"`python -m quantdesk.model_agent.train --ticker {ticker}`")
            continue
        with open(latest_path) as f:
            pointer = json.load(f)
        with open(Path(pointer["path"]) / "metadata.json") as f:
            metadata = json.load(f)
        st.metric("Model", metadata["model_name"])
        st.metric("Walk-forward mean accuracy", f"{metadata['summary'].get('mean_accuracy', 0):.1%}")
        st.caption(f"version: {metadata['version']}")

# ---------------------------------------------------------------------------
# 2. Backtest history
# ---------------------------------------------------------------------------
st.header("Backtest history")
with get_connection() as conn:
    try:
        runs = pd.read_sql_query(
            "SELECT * FROM backtest_runs ORDER BY created_at DESC LIMIT 50", conn
        )
    except Exception:
        runs = pd.DataFrame()

if runs.empty:
    st.info(
        "No backtest runs logged yet. Run the Backtest Agent's "
        "`run_walk_forward_backtest` tool, or `scripts/run_pipeline.sh`."
    )
else:
    st.dataframe(
        runs[
            [
                "ticker", "model_name", "sharpe", "max_drawdown",
                "hit_rate", "total_return", "n_trades", "created_at",
            ]
        ],
        use_container_width=True,
    )
    chart_ticker = st.selectbox("Sharpe over time for:", sorted(runs["ticker"].unique()))
    ticker_runs = runs[runs["ticker"] == chart_ticker].sort_values("created_at")
    st.line_chart(ticker_runs.set_index("created_at")["sharpe"])

# ---------------------------------------------------------------------------
# 3. Serving health
# ---------------------------------------------------------------------------
st.header("Serving health")
try:
    resp = requests.get(f"{API_BASE}/monitoring/predictions", params={"limit": 200}, timeout=2)
    resp.raise_for_status()
    preds = pd.DataFrame(resp.json())
    if preds.empty:
        st.info("No predictions served yet. Hit the /predict/{ticker} endpoint to populate this.")
    else:
        preds["timestamp"] = pd.to_datetime(preds["timestamp"], unit="s")
        col1, col2 = st.columns(2)
        col1.metric("Predictions served (last 200)", len(preds))
        col2.metric("Median latency (ms)", f"{preds['latency_ms'].median():.2f}")
        st.line_chart(preds.set_index("timestamp")["latency_ms"])
except requests.exceptions.RequestException:
    st.warning(
        f"Couldn't reach the serving API at {API_BASE}. Start it with:\n\n"
        "`uvicorn quantdesk.serving.api:app --reload`"
    )
