# QuantDesk

**A multi-agent, MCP-orchestrated trading-research system** — five specialist
agents (data, features, modeling, backtesting, risk) exposed as real [Model
Context Protocol](https://modelcontextprotocol.io) servers, coordinated by a
Claude-driven orchestrator, feeding a walk-forward-validated PyTorch model
through a small but real MLOps pipeline (versioned registry, FastAPI serving,
monitoring dashboard, gated auto-retraining).

![How it works: LLM orchestrator calling five MCP agent servers, then a promotion gate](docs/media/how-it-works.gif)

*Animated overview of the system's flow (an illustration, not a screen recording).*

Built end-to-end using [Claude Code](https://claude.com/product/claude-code)
— see [§ How this was built](#how-this-was-built).

```
                        ┌─────────────────────┐
                        │   Orchestrator Agent │
                        │ (Claude + MCP tool-  │
                        │      calling)         │
                        └──────────┬───────────┘
                                   │  MCP tool calls (stdio)
        ┌───────────┬─────────────┼─────────────┬────────────┐
        ▼           ▼             ▼             ▼            ▼
   ┌─────────┐ ┌──────────┐ ┌──────────┐ ┌───────────┐ ┌──────────┐
   │  Data   │ │ Feature  │ │  Model   │ │ Backtest  │ │   Risk   │
   │  Agent  │ │  Agent   │ │  Agent   │ │  Agent    │ │  Agent   │
   └────┬────┘ └────┬─────┘ └────┬─────┘ └─────┬─────┘ └────┬─────┘
        │           │            │             │            │
   get_ohlcv   build_features  train_model  run_walk_forward check_position_
   refresh_    _for_ticker     predict_     _backtest        limits,
   universe                    latest                        check_drawdown
        │           │            │             │            │
        └───────────┴──────┬─────┴─────────────┴────────────┘
                            ▼
                    SQLite (data/quantdesk.db)
                            │
            ┌───────────────┴───────────────┐
            ▼                               ▼
   FastAPI serving (/predict)      Streamlit monitoring dashboard
            │
   model_registry/ (versioned, auto-promoted by scripts/retrain.sh)
```

---

## Why it's built this way

This project intentionally mirrors five specific requirements from the kind
of role it's aimed at (systematic-trading / AI-infra internships):

| What the system does | Why |
|---|---|
| Every agent capability is a real **MCP server** (`FastMCP`), not a Python function called directly | Demonstrates actual MCP integration and multi-agent tool-calling, not a single monolithic script pretending to be "agentic" |
| The **Orchestrator** plans its own sequence of tool calls via Claude, rather than following a hardcoded script | Real agent orchestration — the model decides which agent to call next based on what the previous tool returned |
| **Walk-forward validation only** — never a random train/test split | A random split leaks future information into training for time series; walk-forward is the only scheme that resembles live use |
| **Transaction costs + slippage are on by default** in every backtest, and there's a unit test proving costs reduce reported performance | A backtest with zero costs is not a backtest a systematic-trading reviewer will trust |
| A baseline GBM model is trained *alongside* the LSTM, and the LSTM only gets promoted if it **beats the baseline** on walk-forward accuracy | In market prediction, a well-tuned baseline is a legitimately strong bar — reporting "the fancy model won" only means something if it actually won |
| The **retrain script has a promotion gate** — a new model only replaces production if it's at least as good on validation | "Maintaining models in production" made concrete, not decorative |
| Every external dependency (yfinance, XGBoost, PyTorch, MLflow) has a **graceful fallback** (synthetic data / sklearn GBM / baseline-only / local JSON log) | The pipeline runs and is testable even without network access or every optional package installed — see `requirements-minimal.txt` |

---

## Repo layout

```
src/quantdesk/
  config.py                 # single source of truth for paths/params/risk limits
  db.py                      # SQLite layer (real parameterized SQL, no ORM)
  data_agent/
    fetch.py                 # yfinance + deterministic synthetic fallback
    server.py                # MCP server: get_ohlcv, refresh_universe
  feature_agent/
    features.py               # pure pandas feature engineering (unit-testable)
    server.py                 # MCP server: build_features_for_ticker
  model_agent/
    baseline.py                # XGBoost / sklearn GBM baseline
    sequence_model.py           # PyTorch LSTM classifier
    walk_forward.py             # walk-forward split + validation harness
    train.py                    # training entrypoint, MLflow logging, registry save
    server.py                   # MCP server: train_model, predict_latest
  backtest_agent/
    backtest.py                 # cost-aware, no-lookahead backtest engine
    server.py                   # MCP server: run_walk_forward_backtest
  risk_agent/
    rules.py                    # position-limit + drawdown-halt rules
    server.py                   # MCP server: check_position_limits, check_drawdown
  orchestrator/
    mcp_client.py                # spawns all 5 MCP servers, unifies their tools
    orchestrator.py               # Claude tool-calling loop over the fleet
  serving/api.py                 # FastAPI: /predict/{ticker}, /monitoring/*
  dashboard/app.py                # Streamlit monitoring dashboard
tests/                             # 20 tests: features, backtest, risk, walk-forward
scripts/
  run_pipeline.sh                  # refresh data -> train -> backtest, whole universe
  retrain.sh                       # scheduled retrain with a promotion gate
```

---

## Quickstart

```bash
git clone <this-repo>
cd quantdesk
pip install -r requirements.txt        # full system (torch, mcp, fastapi, mlflow, ...)
# or: pip install -r requirements-minimal.txt   # just the testable core (no network needed)

# 1. Run the whole pipeline for the default 5-ticker universe
#    (data refresh -> train + walk-forward validate -> backtest -> log to SQLite)
bash scripts/run_pipeline.sh

# 2. Serve the latest registered models
uvicorn quantdesk.serving.api:app --reload
curl localhost:8000/predict/AAPL

# 3. Launch the monitoring dashboard
streamlit run src/quantdesk/dashboard/app.py

# 4. Run the interactive, Claude-driven orchestrator
#    (requires ANTHROPIC_API_KEY)
export ANTHROPIC_API_KEY=sk-...
python -m quantdesk.orchestrator.orchestrator \
  "Research a next-day-direction strategy for AAPL using 3 years of data and tell me honestly if it's worth trading"

# 5. Run tests
pytest tests/ -v --cov=quantdesk

# Or run everything in containers:
docker compose up --build
```

No market-data API key is required to try this: `data_agent/fetch.py` tries
`yfinance` first and falls back to a deterministic, seeded synthetic OHLCV
generator if there's no network access or the fetch fails, so the whole
pipeline — including CI — runs offline. A small pre-generated sample
(`data/sample/AAPL_sample_ohlcv.csv`) is included for quick inspection
without running anything.

---

## Results — reported honestly

Walk-forward mean next-day-direction accuracy on synthetic OHLCV (baseline
GBM, 3–4 years of history, ~27–52 folds depending on ticker):

| Ticker | Mean accuracy | Backtest Sharpe (cost-aware) | Max drawdown |
|---|---|---|---|
| AAPL | ~56–58% | ~2.6 | ~-22% |
| MSFT | ~55–56% | ~2.1 | ~-46% |
| GOOGL | ~55% | ~4.6 | ~-15% |
| AMZN | ~55% | ~0.7 | ~-43% |
| SPY | ~54% | ~0.1 | ~-35% |

**Read this the way a reviewer would, not the way a pitch deck would:**
mean accuracy hovering a few points above 50% is what you should *expect*
from a single-ticker, daily-direction, publicly-available-features model —
it is a small, noisy, real edge signal at best, not a proven alpha source.
The backtest Sharpe numbers vary widely across tickers and folds (see
`min_accuracy`/`max_accuracy` in each fold's summary), which is itself the
finding: performance is regime- and ticker-dependent, and a single
aggregate Sharpe on synthetic data should not be taken as a claim about
real markets. The honest conclusion the Orchestrator is instructed to give
is: *directionally interesting, not something to trade on without much
more validation (real data, more tickers, transaction-cost sensitivity
analysis, and out-of-sample testing on data the model never touched during
development).*

This calibration is deliberate — see `orchestrator.py`'s system prompt,
which explicitly instructs the Orchestrator to be skeptical of implausibly
good results rather than to present them as a clear win.

---

## Production-hardening notes (what's simplified here, and how to fix it)

Being upfront about this is more useful than pretending the repo is already
production infrastructure:

- **Model registry stores validation metadata, not a pickled model
  artifact**, so `/predict/{ticker}` returns model metadata + the latest
  feature snapshot date rather than a live probability. Wiring a real
  artifact (pickle/ONNX + `model.predict_proba`) into `train.py`'s
  `_save_to_registry` and `serving/api.py`'s `predict()` is a small,
  isolated change — deliberately left as the natural "next PR."
- **SQLite, not Postgres** — `db.py` is the only file that would need to
  change (swap the connection string) to move to Postgres for
  concurrent/production use.
- **MCP servers are spawned as subprocesses over stdio** rather than run as
  persistent services. `orchestrator/mcp_client.py` isolates this choice —
  switching to long-running HTTP/SSE MCP servers only touches that file.
- **Synthetic-data fallback** means offline/CI runs aren't validating
  against real market dynamics — real usage should set up a paid data feed
  and remove reliance on the fallback for anything beyond demos/CI.

---

## How this was built

This repo was scaffolded and iterated on using **Claude Code** — used to
generate the initial agent/MCP-server structure, write and immediately
execute sanity checks for each module (feature engineering, backtest cost
sensitivity, risk-limit clamping, walk-forward split ordering) before
moving to the next piece, and catch real bugs along the way (e.g. a missing
`init_db()` call surfaced immediately by running the training entrypoint
end-to-end rather than assuming it would work). That test-as-you-build loop
is the same "agentic coding tool accelerating development" workflow
described in the internship's own responsibilities.

---

## License

MIT — see [LICENSE](LICENSE).
