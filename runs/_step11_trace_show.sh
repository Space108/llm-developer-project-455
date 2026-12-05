#!/usr/bin/env bash
# Шаг 11, задача 4: trace_show на живых ходах. Сначала свежий диалог (запрос → «да»), потом показ.
cd /mnt/d/llm-developer-project-455
source .venv/bin/activate
set -a; . ./.env; set +a
export EMBED_URL="${EMBED_URL:-http://embed-disabled.invalid/v1/embeddings}"
bash runs/_start_stand.sh 2>&1 | tail -1   # api подхватывает актуальный код
# два одинаковых диалога блока подряд: раньше связь по аргументам+окну была НЕОДНОЗНАЧНОЙ
python runs/_step11_trace.py > /tmp/_trace_run1.log 2>&1
python runs/_step11_trace.py > /tmp/_trace_run.log 2>&1
tail -n 3 /tmp/_trace_run.log
echo "--- ход-запрос из последнего диалога (должен быть в 3 таблицах):"
grep -A8 'anna: запись' /tmp/_trace_run.log | head -14

EXEC=$(python - <<'PY'
from core import db
r = db.fetchone("select trace_id from audit_log where what='block_card' and outcome='executed' order by id desc limit 1")
print(r["trace_id"])
PY
)
READ=$(python - <<'PY'
from core import db
r = db.fetchone("select l.trace_id from llm_calls l join tool_calls t using(trace_id) where t.tool='get_my_overview' order by l.id desc limit 1")
print(r["trace_id"])
PY
)
DENY=$(python - <<'PY'
from core import db
r = db.fetchone("select trace_id from audit_log where what='actions' and outcome='denied' order by id desc limit 1")
print(r["trace_id"])
PY
)

echo; echo "################ 1. ход-исполнение («да») → подтягивает запрос"
python -m scripts.trace_show "$EXEC"
echo "EXIT:$?"
echo; echo "################ 2. чтение"
python -m scripts.trace_show "$READ"
echo; echo "################ 3. отказ без прав"
python -m scripts.trace_show "$DENY"
echo; echo "################ 4. --last"
python -m scripts.trace_show --last
echo; echo "################ 5. несуществующий trace_id (ждём EXIT:1)"
python -m scripts.trace_show tr_nope
echo "EXIT:$?"
