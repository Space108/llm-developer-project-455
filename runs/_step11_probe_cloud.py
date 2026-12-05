import json, sys
from datetime import datetime, timedelta
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core import db

# manifest.date — локальное время МСК (UTC+3); ts в БД — UTC
for run in ("2026-12-05_1917_step11-cloud-gate", "2026-12-05_1918_step11-local-gate"):
    base = ROOT / "runs" / run
    m = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    res = json.loads((base / "metrics.json").read_text(encoding="utf-8"))["results"]
    end = datetime.fromisoformat(m["date"]) - timedelta(hours=3)
    dur = sum(r["latency_s"] for r in res) + 8
    start = end - timedelta(seconds=dur)
    rows = db.fetchall(
        "select provider, model, agent like %s as router, count(*) n from llm_calls "
        "where ts >= %s::timestamptz at time zone 'UTC' and ts <= %s::timestamptz at time zone 'UTC' group by 1,2,3 order by 4 desc",
        ("%router%", start.isoformat() + "+00", end.isoformat() + "+00"))
    print(run, f"окно {dur:.0f}с | per-scenario llm_calls сумма:", sum(r["llm_calls"] for r in res))
    for r in rows:
        print("   ", dict(r))
