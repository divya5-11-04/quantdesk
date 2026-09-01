#!/usr/bin/env bash
# Scheduled retraining job (intended for a weekly cron entry).
#
# Retrains a ticker's model on the latest available data and only replaces
# the "production" model (the `latest.json` pointer other services read)
# if the new candidate's walk-forward mean accuracy is >= the currently
# registered model's. This is the concrete version of "maintaining models
# in production" from the JD -- a retrain that can only make things worse
# never gets promoted silently.
#
# Usage: scripts/retrain.sh AAPL
set -euo pipefail

cd "$(dirname "$0")/.."
export PYTHONPATH="src:${PYTHONPATH:-}"

TICKER="${1:?Usage: scripts/retrain.sh <TICKER>}"
START_DATE="${QUANTDESK_START_DATE:-2015-01-01}"
END_DATE="${QUANTDESK_END_DATE:-$(date +%Y-%m-%d)}"

python3 -c "
import json
from pathlib import Path
from quantdesk.config import MODEL_REGISTRY_DIR
from quantdesk.model_agent.train import train_and_validate
from quantdesk.utils.logging import get_logger

log = get_logger('retrain')
ticker = '${TICKER}'

latest_path = MODEL_REGISTRY_DIR / ticker / 'latest.json'
current_accuracy = None
if latest_path.exists():
    pointer = json.loads(latest_path.read_text())
    metadata = json.loads((Path(pointer['path']) / 'metadata.json').read_text())
    current_accuracy = metadata['summary'].get('mean_accuracy')
    log.info('Current production model for %s: %s (val acc=%.4f)',
              ticker, metadata['model_name'], current_accuracy or 0.0)

result = train_and_validate(ticker, '${START_DATE}', '${END_DATE}')
candidate_accuracy = result['chosen_summary'].get('mean_accuracy', 0.0)
log.info('Candidate model for %s: %s (val acc=%.4f)',
          ticker, result['chosen_model'], candidate_accuracy)

# train_and_validate() already wrote the candidate as the new 'latest'
# registry entry (see model_agent/train.py::_save_to_registry). If it
# doesn't clear the bar, roll the pointer back to the previous version.
if current_accuracy is not None and candidate_accuracy < current_accuracy:
    log.warning(
        'Candidate (%.4f) did not beat current production model (%.4f); '
        'rolling back the registry pointer -- NOT promoting.',
        candidate_accuracy, current_accuracy,
    )
    latest_path.write_text(json.dumps(pointer, indent=2))
else:
    log.info('Candidate promoted to production for %s.', ticker)
"
