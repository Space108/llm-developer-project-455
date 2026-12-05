#!/usr/bin/env bash
# Шаг 11, задача 3: подмена модели (check_version красный) и норма. .env и versions.json не правятся.
cd /mnt/d/llm-developer-project-455
source .venv/bin/activate
set -a; . ./.env; set +a
set +e

echo "== A: норма =="
python -m scripts.check_version --skip-battery 2>&1 | tail -12
echo "EXIT_A:${PIPESTATUS[0]}"

echo
echo "== B: подмена LLM_LOCAL_MODEL=bank-qwen3:ft1 =="
LLM_LOCAL_MODEL=bank-qwen3:ft1 python -m scripts.check_version --skip-battery 2>&1 | tail -12
echo "EXIT_B:${PIPESTATUS[0]}"
