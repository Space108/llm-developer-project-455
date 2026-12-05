"""Восстановление хода по сквозному trace_id (read-only, ничего не пишет в БД).

    python -m scripts.trace_show tr_abc123def456     # один ход
    python -m scripts.trace_show --last              # последний ход с вызовами модели

Собирает строки хода из llm_calls, tool_calls и audit_log и печатает их по времени.
Не каждый ход трогает все три таблицы — так задумано контуром: чтение не аудируется,
отказ без прав обходится без инструмента, действие идёт двумя ходами (запрос → «да»).

Для хода-исполнения («да») подтягивается ход-запрос. trace_id у каждого хода свой.
Точная связь: при создании карточки оркестратор пишет в audit_log строку `prepared`
(trace_id запроса + pending_id), исполнение несёт тот же pending_id — по нему и ищем.
Запасной путь для ходов ДО появления `prepared` (старые данные) — по самому аудиту:
  - инструмент запроса = prepare_<audit.what> (block_card → prepare_block_card);
  - его аргументы входят в audit.args (например, mask);
  - вызов был ДО исполнения и не раньше чем за CARD_TTL_SEC (после TTL «да» карточка
    не принимает — окно выведено из контура, не выдумано).
Запасной путь может быть неоднозначным — тогда скрипт берёт ближайший и пишет «НЕОДНОЗНАЧНО».
pending_cards не используем: `/mock/admin/reset` (seed) её очищает.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import config, db  # noqa: E402

LINK_WINDOW_SEC = config.CARD_TTL_SEC


def chain_of(trace_id: str) -> list[tuple]:
    """Строки хода: (ts, таблица, текст), отсортированы по времени."""
    rows: list[tuple] = []
    for r in db.fetchall(
        "select ts, agent, model, provider, model_version, latency_ms from llm_calls where trace_id = %s",
        (trace_id,),
    ):
        rows.append((r["ts"], "llm_calls",
                     f"{r['agent']} · {r['model']} via {r['provider']} ver={r['model_version'] or '-'} "
                     f"{r['latency_ms']}мс"))
    for r in db.fetchall("select ts, tool, args, outcome from tool_calls where trace_id = %s", (trace_id,)):
        rows.append((r["ts"], "tool_calls", f"{r['tool']} {r['args']} → {r['outcome']}"))
    for r in db.fetchall(
        "select ts, who, what, outcome, args, before, after, detail from audit_log where trace_id = %s", (trace_id,)
    ):
        extra = ""
        if r["before"] is not None or r["after"] is not None:
            extra = f" [{r['before']} → {r['after']}]"
        rows.append((r["ts"], "audit_log",
                     f"{r['who']} {r['what']} → {r['outcome']}{extra}" + (f" ({r['detail']})" if r["detail"] else "")))
    rows.sort(key=lambda x: x[0])
    return rows


def request_turn_of(trace_id: str) -> tuple[str, str] | None:
    """Для хода-исполнения: (trace_id хода-запроса, как нашли) или None."""
    executed = db.fetchall(
        "select ts, what, args from audit_log where trace_id = %s and outcome = 'executed'", (trace_id,)
    )
    for a in executed:
        audit_args = a["args"] or {}
        # точная связь: строка prepared того же pending_id (пишется с создания карточки)
        pid = audit_args.get("pending_id")
        exact = db.fetchone(
            "select trace_id from audit_log where outcome = 'prepared' and args ->> 'pending_id' = %s "
            "and trace_id <> %s order by id desc limit 1",
            (pid, trace_id),
        ) if pid else None
        if exact:
            return exact["trace_id"], f"точная связь: audit prepared с pending_id={pid}"
        cands = db.fetchall(
            "select trace_id, args, max(ts) as ts from tool_calls "
            "where tool = %s and ts <= %s and ts > %s - make_interval(secs => %s) and trace_id <> %s "
            "group by trace_id, args order by ts desc",
            ("prepare_" + a["what"], a["ts"], a["ts"], LINK_WINDOW_SEC, trace_id),
        )
        # аргументы prepare-вызова должны входить в аргументы исполнения (mask и т.п.)
        cands = [c for c in cands if all(audit_args.get(k) == v for k, v in (c["args"] or {}).items())]
        if not cands:
            continue
        note = (f"prepare_{a['what']} с теми же аргументами за ≤{LINK_WINDOW_SEC}с до исполнения "
                f"(pending_id={audit_args.get('pending_id', '?')})")
        if len(cands) > 1:
            note += f"; НЕОДНОЗНАЧНО: подходящих запросов {len(cands)}, взят ближайший"
        return cands[0]["trace_id"], note
    return None


def show(trace_id: str, title: str = "") -> int:
    rows = chain_of(trace_id)
    print(f"{title}цепочка {trace_id}:")
    if not rows:
        print(f"{title}  (нет строк ни в llm_calls, ни в tool_calls, ни в audit_log)")
        return 0
    for ts, table, text in rows:
        print(f"{title}  {ts:%H:%M:%S.%f} [{table:10}] {text}")
    counts = {t: sum(1 for x in rows if x[1] == t) for t in ("llm_calls", "tool_calls", "audit_log")}
    print(f"{title}  строк: {counts}")
    return len(rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("trace_id", nargs="?", help="trace_id хода (tr_…)")
    parser.add_argument("--last", action="store_true", help="последний ход с вызовами модели")
    args = parser.parse_args()

    tid = args.trace_id
    if args.last:
        row = db.fetchone("select trace_id from llm_calls where trace_id is not null order by id desc limit 1")
        tid = row["trace_id"] if row else None
    if not tid:
        parser.error("нужен trace_id или --last")

    n = show(tid)
    link = request_turn_of(tid)
    if link:
        print(f"\nэто ход-исполнение; ход-запрос — {link[1]}:")
        show(link[0], "  ")
    raise SystemExit(0 if n else 1)


if __name__ == "__main__":
    main()
