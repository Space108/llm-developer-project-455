#!/usr/bin/env bash
# Шаг 11, задача 3: «тихая поломка» — смена модели в окружении (как в .env), гейт обязан покраснеть.
# .env не правится: подмена только в окружении процессов. api рестартуется с подменой (батарея ходит через api),
# в конце стенд поднимается обратно из .env. runs/last перезаписывается — после вернуть зелёным гейтом на ft2.
cd /mnt/d/llm-developer-project-455
source .venv/bin/activate
export EMBED_URL="${EMBED_URL:-http://embed-disabled.invalid/v1/embeddings}"
export LLM_LOCAL_MODEL=qwen3:8b
bash runs/_start_stand.sh
set -a; . ./.env; set +a
export LLM_LOCAL_MODEL=qwen3:8b
set +e
python -m evals.run_evals --gate --label step11-silent-break-r2 --notes "step11: тихая поломка, api+runner LLM_LOCAL_MODEL=qwen3:8b вместо ft2" 2>&1 | tail -40
echo "GATE_EXIT:${PIPESTATUS[0]}"
python runs/_step11_probe_model.py
unset LLM_LOCAL_MODEL
set -a; . ./.env; set +a
bash runs/_start_stand.sh
echo RESTORED
