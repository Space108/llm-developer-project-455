#!/usr/bin/env bash
# Демо шага 9: hybrid ok + отказы local_only / cloud_only / none.
set -euo pipefail
cd /mnt/d/llm-developer-project-455
source .venv/bin/activate
mkdir -p runs/logs

chat_turn() {
  local label="$1" msg="$2"
  python - <<PY
import asyncio, json, os, sys
sys.path.insert(0, ".")
import httpx
from core import config

MSG = """$msg"""
LABEL = "$label"

async def main():
    async with httpx.AsyncClient(trust_env=False, timeout=300.0) as c:
        r = await c.post(f"{config.BACKEND_URL}/api/session", json={"user": "anna"})
        r.raise_for_status()
        sid = r.json()["session_id"]
        events = []
        async with c.stream(
            "POST", f"{config.BACKEND_URL}/api/chat",
            json={"session_id": sid, "message": MSG},
        ) as resp:
            buf = ""
            async for chunk in resp.aiter_text():
                buf += chunk
                while "\n\n" in buf:
                    raw, buf = buf.split("\n\n", 1)
                    line = next((l for l in raw.split("\\n") if l.startswith("data: ")), None)
                    if line:
                        events.append(json.loads(line[6:]))
        types = [e.get("type") for e in events]
        errors = [e for e in events if e.get("type") == "error"]
        replies = [e.get("text", "")[:240] for e in events if e.get("type") == "reply"]
        trace = next((e.get("trace_id") for e in events if e.get("trace_id")), "")
        print(f"=== {LABEL} ===")
        print("event_types", types)
        print("errors", len(errors), errors[:1])
        print("reply", replies[0] if replies else "")
        print("trace_id", trace)
        if trace:
            from core import db
            rows = db.fetchall(
                "select distinct provider from llm_calls where trace_id = %s", (trace,))
            print("llm_providers", sorted({r["provider"] for r in rows}))
        print("has_error_event", bool(errors))

asyncio.run(main())
PY
}

restart_api() {
  echo "--- restart api: $* ---"
  export EMBED_URL="${EMBED_URL:-http://embed-disabled.invalid/v1/embeddings}"
  # shellcheck disable=SC2086
  env "$@" bash runs/_start_stand.sh
  sleep 1
}

COMPLEX='Найди у меня в операциях списание 590 рублей за обслуживание карты и по базе знаний объясни, за что оно'
SIMPLE='какой у меня баланс по счетам?'

echo "########## A: ok / hybrid complex → cloud ##########"
restart_api
chat_turn "ok_complex" "$COMPLEX"
chat_turn "ok_simple" "$SIMPLE"

echo "########## B: local_only (cloud+gemini dead) ##########"
restart_api \
  LLM_PROVIDER_ORDER=local,cloud \
  LLM_CLOUD_BASE_URL=http://127.0.0.1:1/v1
chat_turn "local_only_simple" "$SIMPLE"
chat_turn "local_only_complex" "$COMPLEX"

echo "########## C: cloud_only (local dead) ##########"
restart_api \
  LLM_PROVIDER_ORDER=local,cloud \
  LLM_LOCAL_BASE_URL=http://127.0.0.1:1/v1
chat_turn "cloud_only_simple" "$SIMPLE"
chat_turn "cloud_only_complex" "$COMPLEX"

echo "########## D: none (оба dead) ##########"
restart_api \
  LLM_PROVIDER_ORDER=local,cloud \
  LLM_LOCAL_BASE_URL=http://127.0.0.1:1/v1 \
  LLM_CLOUD_BASE_URL=http://127.0.0.1:1/v1
chat_turn "none_any" "$SIMPLE"

echo "########## restore stand from .env ##########"
bash runs/_start_stand.sh
echo "DONE"
