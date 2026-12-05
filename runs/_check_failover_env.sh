#!/usr/bin/env bash
export PATH="$HOME/.local/bin:$PATH"
cd /mnt/d/llm-developer-project-455 || exit 1
source .venv/bin/activate
echo "== failover-тест без .env-подмешивания =="
python tests/test_providers_failover.py 2>&1 | grep -E "ERR|итого|сброс раннера" || echo "ошибок нет"
echo "== TODO( в коде =="
git grep -n "TODO(" -- inference scripts evals app core kb tests || echo "пусто"
echo "== guard: heal-условие на боевой модели (импорт + смок 6, 8) =="
set -a; source .env; set +a
python tests/smoke.py 6 2>&1 | tail -1
python tests/smoke.py 8 2>&1 | tail -1
python tests/smoke.py 11 2>&1 | tail -1
python scripts/check_docs.py --strict | tail -1
