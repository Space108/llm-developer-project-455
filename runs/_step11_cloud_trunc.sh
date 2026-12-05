#!/usr/bin/env bash
# Шаг 11, дыра 1: обрезанный ответ облака при мёртвой локали. 5 повторов, ответ целиком + что вернули агент и редактор.
cd /mnt/d/llm-developer-project-455
source .venv/bin/activate
export EMBED_URL="${EMBED_URL:-http://embed-disabled.invalid/v1/embeddings}"
set +e
env LLM_PROVIDER_ORDER=local,cloud LLM_LOCAL_BASE_URL=http://127.0.0.1:1/v1 LLM_CAPTURE_DIR=/tmp/step11_capture bash runs/_start_stand.sh 2>&1 | tail -1
set -a; . ./.env; set +a
rm -rf /tmp/step11_capture; mkdir -p /tmp/step11_capture
python - <<'PY'
import asyncio, json, sys
sys.path.insert(0, ".")
sys.path.insert(0, "scripts")
import httpx
from core import config, db
from run_scenarios import chat_turn

async def main():
    async with httpx.AsyncClient(trust_env=False, timeout=300) as c:
        for i in range(5):
            sid = (await c.post(f"{config.BACKEND_URL}/api/session", json={"user": "anna"})).json()["session_id"]
            ev = await chat_turn(c, sid, "какой у меня баланс по счетам?")
            rep = [e.get("text", "") for e in ev if e["type"] == "reply"]
            tid = next((e["trace_id"] for e in ev if e.get("trace_id")), "")
            rows = db.fetchall("select agent, provider, output_tokens from llm_calls where trace_id=%s order by id", (tid,))
            print(f"--- #{i+1} {tid} reply={rep!r}")
            print("    llm:", [(r["agent"][:28], r["provider"], r["output_tokens"]) for r in rows])
asyncio.run(main())
PY
echo "######## capture (что реально вернула модель на каждом шаге)"
ls /tmp/step11_capture | head -30
cp -r /tmp/step11_capture runs/logs/step11_cloud_trunc_capture
echo "######## возврат стенда из .env"
bash runs/_start_stand.sh 2>&1 | tail -1
