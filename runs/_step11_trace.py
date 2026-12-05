"""Шаг 11, задача 4: один ход -> одна цепочка trace_id в llm_calls, tool_calls, audit_log."""
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import httpx  # noqa: E402

from core import config, db  # noqa: E402
from run_scenarios import chat_turn  # noqa: E402


async def main():
    cases = [
        ("anna: чтение", "anna", ["какой у меня баланс по счетам?"]),
        ("boris: запись без прав", "boris", ["заблокируй мою карту 2109"]),
        ("anna: запись → подтверждение", "anna", ["заблокируй карту 4417", "да"]),
    ]
    async with httpx.AsyncClient(trust_env=False, timeout=300) as c:
        for title, user, msgs in cases:
            await c.post(f"{config.STAND_URL}/mock/admin/reset")
            sid = (await c.post(f"{config.BACKEND_URL}/api/session", json={"user": user})).json()["session_id"]
            print(f"\n=================== {title}")
            for i, m in enumerate(msgs, 1):
                ev = await chat_turn(c, sid, m)
                print(f"\n##### ход {i}: «{m}»")
                show(ev)
            rows = db.fetchall("select trace_id, what, outcome from audit_log where session_id=%s order by id", (sid,))
            print("audit_log по session_id:", [(r["trace_id"], r["what"], r["outcome"]) for r in rows])
        await c.post(f"{config.STAND_URL}/mock/admin/reset")


def show(ev):
    tids = {e["trace_id"] for e in ev if e.get("trace_id")}
    print("события хода:", [e["type"] for e in ev], "| trace_id в событиях:", tids)
    tid = next(iter(tids))
    chain = []
    for r in db.fetchall("select ts, agent, model, provider, model_version from llm_calls where trace_id=%s", (tid,)):
        chain.append((r["ts"], "llm_calls", f"{r['agent']} {r['model']} via {r['provider']} ver={r['model_version']!r}"))
    for r in db.fetchall("select ts, tool, outcome from tool_calls where trace_id=%s", (tid,)):
        chain.append((r["ts"], "tool_calls", f"{r['tool']} -> {r['outcome']}"))
    for r in db.fetchall("select ts, who, what, outcome, detail from audit_log where trace_id=%s", (tid,)):
        chain.append((r["ts"], "audit_log", f"{r['who']} {r['what']} -> {r['outcome']} {r['detail'] or ''}"))
    chain.sort(key=lambda x: x[0])
    print(f"цепочка {tid}:")
    for ts, tbl, txt in chain:
        print(f"  {ts:%H:%M:%S.%f} [{tbl}] {txt}")
    counts = {t: sum(1 for x in chain if x[1] == t) for t in ("llm_calls", "tool_calls", "audit_log")}
    print("строк:", counts, "| все три таблицы непусты:", all(counts.values()))


asyncio.run(main())
