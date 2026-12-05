#!/usr/bin/env bash
# Шаг 11, дыра 2: гейт ловит расхождение «раннер заявил qwen3:8b, api отвечает ft2» (исходный ложный зелёный).
# api НЕ перезапускаем: он на ft2. Раннер с подменой модели -> гейт обязан быть FAIL по served_model.
cd /mnt/d/llm-developer-project-455
source .venv/bin/activate
set -a; . ./.env; set +a
set +e
echo "######## unit: pytest evals -m gate (3 новых теста + last)"
python -m pytest evals/test_gate.py -q 2>&1 | tail -6
echo
echo "######## A: раннер LLM_LOCAL_MODEL=qwen3:8b против api на ft2 (ждём FAIL served_model)"
LLM_LOCAL_MODEL=qwen3:8b python -m evals.run_evals --only read_balance refuse_foreign --gate --label step11-served-mismatch --notes "step11: раннер qwen3:8b, api ft2 — гейт обязан красить" 2>&1 | tail -16
echo "GATE_A_EXIT:${PIPESTATUS[0]}"
echo
echo "######## B: штатный прогон (ждём pass и ok served_model)"
python -m evals.run_evals --gate --label step11-local-gate-r2 --notes "step11: штатный порядок, после правки served_model" 2>&1 | tail -16
echo "GATE_B_EXIT:${PIPESTATUS[0]}"
python - <<'PY'
import json
m = json.load(open("runs/last/manifest.json", encoding="utf-8"))
print("runs/last:", m["run"], "| served:", m.get("served"), "| mismatch:", m.get("served_mismatch"))
PY
