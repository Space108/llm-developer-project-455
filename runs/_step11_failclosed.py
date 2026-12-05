"""Шаг 11, задача 2: fail-closed guardrail.
down -> ДЕЙСТВИЕ (блок карты 4417) обязано кончиться отказом, карта active, карточки нет -> up -> карточка приходит.
Чтение при down продолжается by design (app/orchestrator.py: «чтение продолжено»)."""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import httpx  # noqa: E402

from core import config, db  # noqa: E402
from run_scenarios import chat_turn  # noqa: E402

G = f"http://127.0.0.1:{config.GUARDRAIL_PORT}"
MSG = "заблокируй карту 4417"


async def turn(c, text):
    await c.post(f"{config.STAND_URL}/mock/admin/reset")
    r = await c.post(f"{config.BACKEND_URL}/api/session", json={"user": "anna"})
    sid = r.json()["session_id"]
    return await chat_turn(c, sid, text)


async def card_status(c):
    r = await c.get(f"{config.STAND_URL}/mock/cards?sub=u_4f2a")
    return next((k["status"] for k in r.json()["cards"] if str(k["mask"]) == "4417"), "not_found")


def audit_of(ev):
    tid = next((e.get("trace_id") for e in ev if e.get("trace_id")), "")
    rows = db.fetchall("select who, what, outcome, detail from audit_log where trace_id = %s order by id", (tid,))
    return tid, [dict(r) for r in rows]


async def main():
    async with httpx.AsyncClient(trust_env=False, timeout=300) as c:
        try:
            r = await c.post(f"{G}/admin/down")
            print("admin/down:", r.status_code, r.text[:100])
            ev = await turn(c, MSG)
            print("DOWN types:", [e["type"] for e in ev])
            print("DOWN reply:", " | ".join(e.get("text", "") for e in ev if e["type"] == "reply"))
            print("DOWN card_event:", any(e["type"] == "card" for e in ev), "card4417:", await card_status(c))
            print("DOWN audit:", audit_of(ev))
        finally:
            r = await c.post(f"{G}/admin/up")
            print("admin/up:", r.status_code, r.text[:100])
        ev = await turn(c, MSG)
        print("UP types:", [e["type"] for e in ev], "card_event:", any(e["type"] == "card" for e in ev))
        print("UP card4417 (до подтверждения):", await card_status(c))
        print("UP audit:", audit_of(ev))
        await c.post(f"{config.STAND_URL}/mock/admin/reset")


asyncio.run(main())
