#!/usr/bin/env bash
set -euo pipefail
cd /mnt/d/llm-developer-project-455
source .venv/bin/activate
mkdir -p runs/logs

# LM Studio :1234 мёртв; на WSL ConnectTimeout даже к :9 = 120с → MCP timeout.
# Нерезолвящийся хост падает сразу → lexical fallback в search_kb.
export EMBED_URL="${EMBED_URL:-http://embed-disabled.invalid/v1/embeddings}"

pkill -f 'python stand.py' 2>/dev/null || true
pkill -f 'pdp.service' 2>/dev/null || true
pkill -f 'guardrail.service' 2>/dev/null || true
pkill -f 'uvicorn actions.server:app' 2>/dev/null || true
pkill -f 'uvicorn app.main:app' 2>/dev/null || true
sleep 2

nohup python stand.py > runs/logs/stand.log 2>&1 &
nohup python -m pdp.service > runs/logs/pdp.log 2>&1 &
nohup python -m guardrail.service > runs/logs/guardrail.log 2>&1 &
BP=$(python -c 'from core import config; print(config.BACKEND_PORT)')
AP=$(python -c 'from core import config; print(config.ACTIONS_PORT)')
nohup uvicorn actions.server:app --host 127.0.0.1 --port "$AP" --log-level warning > runs/logs/actions.log 2>&1 &
nohup uvicorn app.main:app --host 127.0.0.1 --port "$BP" --log-level warning > runs/logs/api.log 2>&1 &

for i in $(seq 1 40); do
  code=$(curl -s -o /dev/null -w '%{http_code}' --connect-timeout 1 "http://127.0.0.1:${BP}/docs" || true)
  if [ "$code" = "200" ]; then
    echo "api docs ok after ${i}s (port ${BP}) EMBED_URL=$EMBED_URL"
    exit 0
  fi
  sleep 1
done
echo "api not up"; tail -n 50 runs/logs/*.log || true
exit 1
