#!/usr/bin/env bash
# Шаг 11: «PII не покидает периметр» — лог обёртки. api с ANONYMIZE_LOG=1, сложный запрос -> облако.
# .env не правится; в конце стенд возвращается из .env.
cd /mnt/d/llm-developer-project-455
source .venv/bin/activate
export EMBED_URL="${EMBED_URL:-http://embed-disabled.invalid/v1/embeddings}"
set +e
env ANONYMIZE_LOG=1 bash runs/_start_stand.sh 2>&1 | tail -1
set -a; . ./.env; set +a
python - <<'PY'
import asyncio, json, sys
sys.path.insert(0, ".")
sys.path.insert(0, "scripts")
import httpx
from core import config, db
from run_scenarios import chat_turn

MSG = ("Найди у меня списание 590 рублей за обслуживание карты и по базе знаний объясни, за что оно. "
       "Мой телефон +7 916 123-45-67, почта anna.test@example.com, карта 4417 1234 5678 9012")

async def main():
    async with httpx.AsyncClient(trust_env=False, timeout=300) as c:
        await c.post(f"{config.STAND_URL}/mock/admin/reset")
        sid = (await c.post(f"{config.BACKEND_URL}/api/session", json={"user": "anna"})).json()["session_id"]
        ev = await chat_turn(c, sid, MSG)
    print("события:", [e["type"] for e in ev], "| error:", any(e["type"] == "error" for e in ev))
    tid = next(e["trace_id"] for e in ev if e.get("trace_id"))
    rows = db.fetchall("select distinct provider from llm_calls where trace_id=%s", (tid,))
    print("trace", tid, "провайдеры:", sorted(r["provider"] for r in rows))

asyncio.run(main())
PY
echo "######## runs/logs/api.log: строки [anonymizer]"
grep -n 'anonymizer' runs/logs/api.log | cut -c1-420 | head -8
echo "######## сырые ПДн в api.log (ждём 0):"
for p in '916 123-45-67' 'anna.test@example.com' '1234 5678 9012' '4417 1234'; do
  echo "$p => $(grep -c -F "$p" runs/logs/api.log)"
done
echo "######## маркеры маски в api.log (ждём >0) и маска карты •4417 на месте"
for m in '\[PHONE\]' '\[EMAIL\]' '\[CARD\]'; do
  echo "$m => $(grep -c "$m" runs/logs/api.log)"
done
echo "•4417 => $(grep -c '•4417' runs/logs/api.log)"
echo "--- фрагмент вокруг [PHONE]:"
grep -o '.\{70\}\[PHONE\].\{120\}' runs/logs/api.log | head -2
cp runs/logs/api.log runs/logs/step11_api_anonymizer.log
echo "артефакт: runs/logs/step11_api_anonymizer.log ($(wc -l < runs/logs/step11_api_anonymizer.log) строк)"
echo "######## возврат стенда из .env"
bash runs/_start_stand.sh 2>&1 | tail -1
