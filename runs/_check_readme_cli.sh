#!/usr/bin/env bash
# Проверка команд из README «Чат из командной строки» и «Журнал решений» на живом стеке.
SID=$(curl -s -X POST http://127.0.0.1:8000/api/session \
  -H 'Content-Type: application/json' -d '{"user":"anna"}' | python3 -c 'import sys,json; print(json.load(sys.stdin)["session_id"])')
echo "session: ${SID:0:8}…"
curl -sN -m 120 -X POST http://127.0.0.1:8000/api/chat \
  -H 'Content-Type: application/json' \
  -d "{\"session_id\":\"$SID\",\"message\":\"какой у меня баланс?\"}" | cut -c1-200
echo "== audit =="
docker exec bank-chat-ai-db-1 psql -U bank -d bank -c "select ts, trace_id, who, what, outcome from audit_log order by id desc limit 2" | head -6
