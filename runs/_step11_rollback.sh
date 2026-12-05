#!/usr/bin/env bash
# Шаг 11, задача 3: откат на принятой конфигурации. v0.5 -> v0.3 (другие routing_mode и порядок провайдеров) -> v0.5.
# .env не правится: окружение версии подаётся env-переопределениями. Коммиты versions.json - локально, без push.
WIN_GIT="/mnt/c/Program Files/Git/cmd/git.exe"
mkdir -p /tmp/wingitbin
ln -sf "$WIN_GIT" /tmp/wingitbin/git
export PATH="/tmp/wingitbin:$PATH"
hash -r

cd /mnt/d/llm-developer-project-455
source .venv/bin/activate
export EMBED_URL="${EMBED_URL:-http://embed-disabled.invalid/v1/embeddings}"
set -a; . ./.env; set +a
set +e

cur() { python - <<'PY'
import json; print(json.load(open("versions.json", encoding="utf-8"))["current"])
PY
}

echo "branch: $(git branch --show-current) | current: $(cur)"

echo; echo "######## 1. rollback v0.3 (окружение пока от v0.5)"
python -m scripts.rollback v0.3 2>&1 | tail -15
echo "ROLLBACK1_EXIT:${PIPESTATUS[0]} | current: $(cur)"

echo; echo "######## 2. check_version при НЕизменённом окружении (ждём FAIL по inference_params)"
python -m scripts.check_version --skip-battery 2>&1 | tail -12
echo "CHECK_STALE_EXIT:${PIPESTATUS[0]}"

echo; echo "######## 3. окружение v0.3 (ROUTING_MODE=off, order=local,cloud) + перезапуск api + полный check_version (ждём зелёный)"
OV="ROUTING_MODE=off LLM_PROVIDER_ORDER=local,cloud"
env $OV bash runs/_start_stand.sh 2>&1 | tail -2
env $OV python -m scripts.check_version 2>&1 | tail -16
echo "CHECK_V03_EXIT:${PIPESTATUS[0]}"

echo; echo "######## 4. возврат: стенд из .env, rollback v0.5, полный check_version"
bash runs/_start_stand.sh 2>&1 | tail -2
python -m scripts.rollback v0.5 2>&1 | tail -15
echo "ROLLBACK2_EXIT:${PIPESTATUS[0]} | current: $(cur)"
python -m scripts.check_version 2>&1 | tail -16
echo "CHECK_V05_EXIT:${PIPESTATUS[0]}"

echo; echo "######## git"
git log -3 --format='%h %an %s'
echo "--- trailers (должно быть пусто):"
git log -2 --format=%B | grep -iE 'co-authored-by|made-with' || echo "(нет)"
python - <<'PY'
import json
d = json.load(open("versions.json", encoding="utf-8"))
print("current =", d["current"]); print("_rollbacks[-2:] =", d["_rollbacks"][-2:])
PY
