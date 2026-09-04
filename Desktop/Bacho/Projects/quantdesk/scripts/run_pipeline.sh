#!/usr/bin/env bash
# Run the full QuantDesk pipeline for the default ticker universe:
# refresh OHLCV data -> train + walk-forward validate a model ->
# run a stitched out-of-sample backtest -> log everything.
#
# This calls the agent *logic* directly (not through MCP/the orchestrator)
# so it can run unattended in cron/CI without an ANTHROPIC_API_KEY. Use
# `quantdesk.orchestrator.orchestrator` for the interactive, Claude-driven
# version of this same workflow.
set -euo pipefail

cd "$(dirname "$0")/.."
export PYTHONPATH="src:${PYTHONPATH:-}"

TICKERS=("AAPL" "MSFT" "GOOGL" "AMZN" "SPY")
START_DATE="${QUANTDESK_START_DATE:-2015-01-01}"
END_DATE="${QUANTDESK_END_DATE:-$(date +%Y-%m-%d)}"

echo "=== QuantDesk pipeline: ${START_DATE} -> ${END_DATE} ==="

for ticker in "${TICKERS[@]}"; do
  echo ""
  echo "--- ${ticker} ---"
  echo "[1/2] Training + walk-forward validating..."
  python3 -m quantdesk.model_agent.train \
    --ticker "${ticker}" --start "${START_DATE}" --end "${END_DATE}"

  echo "[2/2] Running stitched out-of-sample backtest..."
  python3 -c "
from quantdesk.db import read_ohlcv, init_db, log_backtest_run
from quantdesk.feature_agent.features import make_training_frame
from quantdesk.model_agent.baseline import BaselineModel
from quantdesk.model_agent.walk_forward import walk_forward_splits
from quantdesk.backtest_agent.backtest import probabilities_to_positions, run_backtest, result_to_dict
import pandas as pd, uuid, json

init_db()
df = read_ohlcv('${ticker}', '${START_DATE}', '${END_DATE}')
frame = make_training_frame(df)
feature_cols = [c for c in frame.columns if not c.startswith('target')]

all_proba = []
for train_idx, test_idx in walk_forward_splits(len(frame)):
    model = BaselineModel().fit(frame.iloc[train_idx][feature_cols], frame.iloc[train_idx]['target_1d'])
    proba = model.predict_proba(frame.iloc[test_idx][feature_cols])
    all_proba.append(pd.Series(proba, index=frame.iloc[test_idx].index))

if all_proba:
    proba_series = pd.concat(all_proba).sort_index()
    positions = probabilities_to_positions(proba_series)
    close = df.loc[proba_series.index, 'Close']
    result = run_backtest(close, positions)
    metrics = result_to_dict(result)
    run_id = str(uuid.uuid4())
    log_backtest_run({
        'run_id': run_id, 'model_name': 'baseline_gbm', 'model_version': 'walk_forward_stitched',
        'ticker': '${ticker}', 'start_date': str(proba_series.index[0]), 'end_date': str(proba_series.index[-1]),
        **metrics,
    })
    print(json.dumps({'ticker': '${ticker}', 'metrics': metrics}, indent=2))
else:
    print('Not enough history for a backtest fold for ${ticker}')
"
done

echo ""
echo "=== Pipeline complete. Launch the dashboard to inspect results: ==="
echo "    streamlit run src/quantdesk/dashboard/app.py"
