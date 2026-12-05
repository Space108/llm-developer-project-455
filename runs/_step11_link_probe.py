import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core import db

a = db.fetchone("select trace_id, args from audit_log where what='block_card' and outcome='executed' order by id desc limit 1")
pid = a["args"]["pending_id"]
c = db.fetchone("select session_id, created_at from pending_cards where pending_id=%s", (pid,))
print("pending", pid, "created_at", c["created_at"])
for r in db.fetchall("select trace_id, tool, ts from tool_calls where tool like 'prepare%%' order by id desc limit 3"):
    print("prepare", r["trace_id"], r["ts"], "delta_sec =", (r["ts"] - c["created_at"]).total_seconds())
