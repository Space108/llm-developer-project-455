#!/usr/bin/env bash
cd /mnt/d/llm-developer-project-455
source .venv/bin/activate
set -a; . ./.env; set +a
set +e
echo "######## make verify | $(date -Is) | git $(git rev-parse --short HEAD)"
python -m scripts.check_version 2>&1 | tail -16
echo "VERIFY_EXIT:${PIPESTATUS[0]}"
python -c "import json; print('runs/last =', json.load(open('runs/last/manifest.json', encoding='utf-8'))['run'])"
