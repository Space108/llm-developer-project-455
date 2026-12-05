#!/usr/bin/env bash
export PATH="$HOME/.local/bin:$PATH"
cd /mnt/d/llm-developer-project-455 || exit 1
source .venv/bin/activate
set -a; source .env; set +a
echo "== check_docs =="; python scripts/check_docs.py --strict | tail -1
echo "== pytest evals =="; python -m pytest evals -q 2>&1 | tail -1
echo "== failover =="; python tests/test_providers_failover.py 2>&1 | tail -1
echo "== TODO( =="; git grep -n "TODO(" -- inference scripts evals app core kb tests || echo "пусто"
echo "== смок целиком =="; python tests/smoke.py 2>&1 | tail -1
echo "== аудит уровней и артефактов =="; python runs/_check_final_audit.py 2>&1 | tail -2
echo "== verify =="; make verify 2>&1 | tail -3
echo "== ссылки README на пути =="
python - <<'PY'
import re, subprocess, pathlib
text = pathlib.Path("README.md").read_text(encoding="utf-8")
tracked = set(subprocess.check_output(["git", "ls-files"], text=True).splitlines())
bad = []
for m in set(re.findall(r"`((?:runs|docs|models|scripts|data|evals)/[\w./\-]+)`", text)):
    p = m.rstrip("/")
    if not any(t == p or t.startswith(p + "/") for t in tracked):
        bad.append(m)
print("не в git:", sorted(bad) if bad else "нет")
PY
