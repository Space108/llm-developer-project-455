#!/usr/bin/env bash
# Финальный аудит: проверки по блокам «Результат шага» (5-11) и общие. Живой стенд поднят.
export PATH="$HOME/.local/bin:$PATH"
cd /mnt/d/llm-developer-project-455 || exit 1
source .venv/bin/activate
set -a; source .env; set +a

echo "== TODO( в коде (ожидаем пусто) =="
git grep -n "TODO(" -- inference scripts evals app core kb tests || echo "нет"

echo "== шаг 2: офлайн failover пула =="
python tests/test_providers_failover.py 2>&1 | tail -3

echo "== шаг 5: requirements без обучающих зависимостей =="
grep -iE "torch|unsloth|transformers|peft|trl|bitsandbytes" requirements.txt && echo "ЕСТЬ ОБУЧАЮЩИЕ ЗАВИСИМОСТИ" || echo "нет"
python - <<'PY'
import json
s = json.load(open("data/finetune/stats.json", encoding="utf-8"))
n = sum(1 for _ in open("data/finetune/dataset.jsonl", encoding="utf-8"))
print("dataset строк:", n, "| stats.total:", s["total"], "| классов:", len(s["by_class"]), "| classes_missing:", s["classes_missing"])
print("источники:", s["by_source"])
PY

echo "== шаг 8: pii_check =="
python -m evals.pii_check 2>&1 | tail -4

echo "== шаг 9: contract modes.md =="
grep -cE '^\| `(ok|local_only|cloud_only|none)`' docs/modes.md | sed 's/^/строк режимов: /'

echo "== шаг 10: economics.md (чувствительность) =="
grep -ciE "вдвое|x2|×2|2x" docs/economics.md | sed 's/^/упоминаний чувствительности: /'
grep -cE "break-even|окупаем" docs/economics.md | sed 's/^/break-even: /'

echo "== шаг 6: теги, verify =="
git tag -l 'v0.*' | tr '\n' ' '; echo
python -m scripts.check_version 2>&1 | tail -2

echo "== общий смок =="
python tests/smoke.py 2>&1 | tail -2
for g in 0 6 7 8 9 10 11 12 13; do printf "группа %s: " "$g"; python tests/smoke.py "$g" 2>&1 | tail -1; done
echo "== check_docs / pytest =="
python scripts/check_docs.py --strict | tail -1
python -m pytest evals -q 2>&1 | tail -1
