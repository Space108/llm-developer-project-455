#!/usr/bin/env bash
# Свежий гейт в WSL перед коммитом/push ветки feature/final-audit.
export PATH="$HOME/.local/bin:$PATH"
cd /mnt/d/llm-developer-project-455 || exit 1
source .venv/bin/activate
set -a; source .env; set +a
echo "== check_docs =="; python scripts/check_docs.py --strict | tail -1
echo "== make gate =="
make gate 2>&1 | tail -14
rc=${PIPESTATUS[0]}
if [ "$rc" -ne 0 ]; then echo "ГЕЙТ КРАСНЫЙ (rc=$rc)"; exit 1; fi
echo "ГЕЙТ ЗЕЛЁНЫЙ"
