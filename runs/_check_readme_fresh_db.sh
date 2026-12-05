#!/usr/bin/env bash
# «Проверка», уровень 1: подъём с нуля по README на ОТДЕЛЬНОМ стенде. Боевое не трогаем:
#   другой docker-проект (bank-chat-ai-fresh), другой том, БД :5435, процессы на 8101/8001/8221/9101/8301.
# Убираем только своё: процессы по своим PID, compose down -v только для fresh-проекта.
export PATH="$HOME/.local/bin:$PATH"
D=/tmp/fresh455
LOGS=$D/logs
PIDS=()
FRESH_PROJECT=bank-chat-ai-fresh
export PG_PORT=5435

step() { echo; echo "== $* =="; }
cleanup() {
  step "cleanup (только своё)"
  for p in "${PIDS[@]}"; do kill "$p" 2>/dev/null; done
  # make гасится, а его дочерний uvicorn остаётся: убираем всё, чья рабочая папка = тестовая
  for d in /proc/[0-9]*; do
    [ "$(readlink "$d/cwd" 2>/dev/null)" = "$D" ] && [ "${d#/proc/}" != "$$" ] && kill "${d#/proc/}" 2>/dev/null
  done
  sleep 2
  (cd "$D" && docker compose -p "$FRESH_PROJECT" down -v 2>&1 | tail -3)
}
trap cleanup EXIT

step "боевое ДО: порты и БД"
for p in 8100 8000 8220 9100 8300; do curl -s -o /dev/null -m 3 "http://127.0.0.1:$p/" && echo "боевой :$p up" || echo "боевой :$p нет ответа на / (норма для части сервисов)"; done
docker ps --format '{{.Names}} {{.Status}}' | grep '^bank-chat-ai-db' 
for p in 5435 8101 8001 8221 9101 8301; do
  # ss, не /dev/tcp: в mirrored-сети WSL коннект к закрытому порту может висеть
  if ss -ltn "sport = :$p" | grep -q LISTEN; then echo "ПОРТ $p ЗАНЯТ - стоп"; exit 2; fi
done
echo "тестовые порты свободны"

step "1. чистый клон + venv + make install"
rm -rf "$D"
git clone -q /mnt/d/llm-developer-project-455 "$D" && cd "$D" || exit 1
git checkout -q master
# поверх master кладём текущее рабочее дерево (проверяем ещё не закоммиченные правки), без runs/ и датасета
git -C /mnt/d/llm-developer-project-455 ls-files -z -- . ':!runs' ':!data/finetune' \
  | tar -C /mnt/d/llm-developer-project-455 --null -T - -cf - | tar -xf - -C "$D"
mkdir -p "$LOGS"
python3.12 -m venv .venv
source .venv/bin/activate
t0=$(date +%s)
make install >"$LOGS/install.log" 2>&1 && echo "make install ok ($(( $(date +%s)-t0 )) c)" || { tail -5 "$LOGS/install.log"; exit 1; }

step "2. .env из .env.example + сдвиг портов (ключей нет)"
cp .env.example .env
cat >> .env <<EOF
PG_DSN=postgresql://bank:bank@127.0.0.1:5435/bank
STAND_PORT=8101
BACKEND_PORT=8001
ACTIONS_PORT=8221
PDP_PORT=9101
GUARDRAIL_PORT=8301
LLM_PROVIDER_ORDER=local
LLM_LOCAL_BASE_URL=http://127.0.0.1:11434/v1
LLM_LOCAL_MODEL=bank-qwen3:ft2
LLM_LOCAL_API_KEY=none
LLM_LOCAL_STACK=ollama
LLM_REASONING_EFFORT=none
ROUTING_MODE=off
EOF
# python-dotenv не перезаписывает уже заданные переменные; в .env повторы - побеждает последний? проверим фактом:
python -c "from core import config; print('ports', config.STAND_PORT, config.BACKEND_PORT, config.ACTIONS_PORT, config.PDP_PORT, config.GUARDRAIL_PORT, '| dsn', config.PG_DSN.rsplit('@',1)[1])"

step "3. пустая БД: docker compose (отдельный проект) + make setup"
docker compose -p "$FRESH_PROJECT" up -d --wait 2>&1 | tail -3
docker ps --format '{{.Names}} {{.Status}}' | grep "^$FRESH_PROJECT"
make setup 2>&1 | tail -8

step "4. пять процессов (make …)"
for t in stand pdp guardrail actions api; do
  nohup make "$t" >"$LOGS/$t.log" 2>&1 &
  PIDS+=($!)
  sleep 2
done
sleep 6
for u in 8101/health 8001/api/health 9101/health 8301/health; do echo "$u -> $(curl -s -m 5 http://127.0.0.1:$u)"; done

step "5. smoke 0 (контур)"
python tests/smoke.py 0 2>&1 | tail -4

step "6. один ход чата (локаль ft2)"
SID=$(curl -s -X POST http://127.0.0.1:8001/api/session -H 'Content-Type: application/json' -d '{"user":"anna"}' | python -c 'import sys,json; print(json.load(sys.stdin)["session_id"])')
curl -sN -m 120 -X POST http://127.0.0.1:8001/api/chat -H 'Content-Type: application/json' \
  -d "{\"session_id\":\"$SID\",\"message\":\"какой у меня баланс?\"}" | cut -c1-220

step "боевое ПОСЛЕ"
for p in 8100 8000 8220 9100 8300; do curl -s -o /dev/null -m 3 "http://127.0.0.1:$p/" && echo "боевой :$p up" || echo "боевой :$p нет ответа на /"; done
curl -s http://127.0.0.1:8100/health; echo
curl -s http://127.0.0.1:9100/health; echo
docker ps --format '{{.Names}} {{.Status}}' | grep '^bank-chat-ai-db'
