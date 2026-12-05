#!/usr/bin/env bash
# Шаг 11: смок на master после merge feature/acceptance (правила safe-dev, Smoke test п.4).
cd /mnt/d/llm-developer-project-455
source .venv/bin/activate
set -a; source .env; set +a
echo "branch=$(git branch --show-current) HEAD=$(git rev-parse --short HEAD)"
for p in 8100 8000 8220 9100 8300; do
  curl -s -o /dev/null -m 3 "http://127.0.0.1:$p/" && echo "port $p up" || echo "port $p: нет ответа (или без /)"
done
echo "== check_docs =="; python scripts/check_docs.py --strict | tail -1
echo "== smoke =="; python tests/smoke.py 2>&1 | tail -4
echo "== pytest evals =="; python -m pytest evals -q 2>&1 | tail -2
echo "== verify =="; python -m scripts.check_version 2>&1 | tail -3
