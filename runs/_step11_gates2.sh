#!/usr/bin/env bash
# Шаг 11, задача 6: (1) гейт на облаке (строка «baseline облака ≥ гейта»), (2) штатный локальный гейт -> runs/last зелёный.
# .env не правится: LLM_PROVIDER_ORDER=cloud только в окружении первого блока.
cd /mnt/d/llm-developer-project-455
source .venv/bin/activate
export PYTHONPATH=.
export EMBED_URL="${EMBED_URL:-http://embed-disabled.invalid/v1/embeddings}"
set +e

echo "######## 1. облако: стенд с LLM_PROVIDER_ORDER=cloud + gate"
export LLM_PROVIDER_ORDER=cloud
bash runs/_start_stand.sh 2>&1 | tail -1
set -a; . ./.env; set +a
export LLM_PROVIDER_ORDER=cloud
python -m evals.run_evals --gate --label step11-cloud-gate-r2 --notes "step11: provider_order=cloud, deepseek-flash, gate" 2>&1 | tail -30
echo "CLOUD_GATE_EXIT:${PIPESTATUS[0]}"

echo; echo "######## 2. возврат стенда на штатный порядок + локальный gate"
unset LLM_PROVIDER_ORDER
set -a; . ./.env; set +a
bash runs/_start_stand.sh 2>&1 | tail -1
python -m evals.run_evals --gate --label step11-local-gate-r3 --notes "step11: штатный порядок local,cloud,gemini, принятая конфигурация v0.5" 2>&1 | tail -30
echo "LOCAL_GATE_EXIT:${PIPESTATUS[0]}"
python - <<'PY'
import json
from pathlib import Path
man = json.loads(Path("runs/last/manifest.json").read_text(encoding="utf-8"))
print("runs/last:", man.get("run"), man.get("provider"), man.get("inference", {}).get("provider_order"), "rev", man.get("git_rev"))
PY
