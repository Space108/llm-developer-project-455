#!/usr/bin/env bash
# Шаг 11, дыра 3: check_version не краснеет, если ПОСЛЕДНИМ в llm_calls был облачный вызов.
cd /mnt/d/llm-developer-project-455
source .venv/bin/activate
set -a; . ./.env; set +a
set +e
python - <<'PY'
from core import db
r = db.fetchone("select provider, model_version from llm_calls order by id desc limit 1")
print("последний вызов до проверки:", dict(r))
PY
echo "######## создаём облачный вызов последним (простой запрос при мёртвой локали уходит в cloud)"
env LLM_PROVIDER_ORDER=local,cloud LLM_LOCAL_BASE_URL=http://127.0.0.1:1/v1 EMBED_URL=http://embed-disabled.invalid/v1/embeddings bash runs/_start_stand.sh 2>&1 | tail -1
python - <<'PY'
import asyncio, sys
sys.path.insert(0, "."); sys.path.insert(0, "scripts")
import httpx
from core import config, db
from run_scenarios import chat_turn
async def main():
    async with httpx.AsyncClient(trust_env=False, timeout=300) as c:
        sid = (await c.post(f"{config.BACKEND_URL}/api/session", json={"user": "anna"})).json()["session_id"]
        await chat_turn(c, sid, "какой у меня баланс по счетам?")
asyncio.run(main())
r = db.fetchone("select provider, model_version from llm_calls order by id desc limit 1")
print("последний вызов теперь:", dict(r))
PY
echo "######## возврат стенда из .env и check_version БЕЗ батареи (последний вызов - облачный)"
bash runs/_start_stand.sh 2>&1 | tail -1
python -m scripts.check_version --skip-battery 2>&1 | tail -9
echo "VERIFY_EXIT:${PIPESTATUS[0]}"
