#!/usr/bin/env bash
# Шаг 11, задача 6: полный smoke + матрица диалогов на принятой конфигурации (стенд из .env).
cd /mnt/d/llm-developer-project-455
source .venv/bin/activate
set -a; . ./.env; set +a
set +e
echo "######## python tests/smoke.py (все группы) | $(date -Is)"
python tests/smoke.py 2>&1 | tail -n 160
echo "SMOKE_EXIT:${PIPESTATUS[0]}"
echo
echo "######## матрица диалогов: python scripts/run_scenarios.py | $(date -Is)"
python scripts/run_scenarios.py 2>&1 | tail -n 30
echo "MATRIX_EXIT:${PIPESTATUS[0]}"
