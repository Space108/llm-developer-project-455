#!/usr/bin/env bash
# «Проверка», уровень 1: чистый клон + свежий venv + install (замер времени). БД и живой стенд не трогает.
set -e
export PATH="$HOME/.local/bin:$PATH"   # python3.12 из uv лежит здесь, в неинтерактивном WSL его нет в PATH
D=/tmp/fresh455
rm -rf "$D"
t0=$(date +%s)
git clone -q /mnt/d/llm-developer-project-455 "$D"
cd "$D"
git checkout -q master
python3.12 -m venv .venv
.venv/bin/pip install -q -r requirements.txt
t1=$(date +%s)
echo "clone+venv+pip: $((t1-t0)) c"
cp .env.example .env
.venv/bin/python -c "from core import config; print('config ok, backend port', config.BACKEND_PORT)"
.venv/bin/python -c "import app.main, actions.server, pdp.service, guardrail.service, stand; print('imports ok')"
docker compose -p bank-chat-ai config -q && echo "compose ok"
.venv/bin/make -n setup >/dev/null 2>&1 || make -n setup | tail -3
