import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core import db

run = ROOT / "runs" / "2026-12-05_1849_step11-silent-break"
m = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
print("manifest.provider:", m.get("provider"), "| model_version:", m.get("model_version"))
rows = db.fetchall(
    "select model, provider, count(*) n from llm_calls where ts > now() - interval '12 minutes' group by 1,2 order by 3 desc")
print("llm_calls за 12 мин:", [dict(r) for r in rows])
