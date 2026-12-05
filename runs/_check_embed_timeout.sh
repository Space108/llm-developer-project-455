#!/usr/bin/env bash
# Гипотеза: без сервера эмбеддингов embed() падает не сразу (mirrored-сеть WSL) и фолбэк kb_search не успевает.
cd /tmp/fresh455 && source .venv/bin/activate
python - <<'PY'
import time, httpx
from kb import build_snapshot as b
print("EMBED_URL =", b.EMBED_URL)
import inspect
src = inspect.getsource(b.embed)
print([l.strip() for l in src.splitlines() if "timeout" in l])
t = time.time()
try:
    b.embed(["тест"])
    print("embed: ответил")
except Exception as e:
    print("embed упал:", type(e).__name__, "за", round(time.time() - t, 1), "с")
PY
