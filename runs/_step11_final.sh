#!/usr/bin/env bash
# Шаг 11, финал после исправлений: smoke все группы, матрица, pytest evals, verify.
cd /mnt/d/llm-developer-project-455
source .venv/bin/activate
set -a; . ./.env; set +a
set +e
echo "######## smoke (все группы) | $(date -Is)"
python tests/smoke.py 2>&1 | grep -E 'FAIL|итого'
echo "SMOKE_EXIT:${PIPESTATUS[0]}"
echo "######## матрица диалогов"
python scripts/run_scenarios.py 2>&1 | tail -n 16
echo "MATRIX_EXIT:${PIPESTATUS[0]}"
echo "######## pytest evals"
python -m pytest evals -q 2>&1 | tail -4
echo "######## make verify"
python -m scripts.check_version 2>&1 | tail -14
echo "VERIFY_EXIT:${PIPESTATUS[0]}"
