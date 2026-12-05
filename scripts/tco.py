"""TCO-калькулятор: локаль против облака против гибрида, точка break-even.

    python -m scripts.tco --hardware-cost 150000 --power-w 450 --kwh-price 6 \
        --amort-years 3 --dialogs-per-month 50000
    python -m scripts.tco --rent-monthly 25000 --dialogs-per-month 50000
    python -m scripts.tco --from-llm-calls        # средние + local_share из llm_calls
    python -m scripts.tco --from-llm-calls --local-share 0.7   # доля вручную

Цены — только из `.env` (LLM_CLOUD_PRICE_*, LLM_LOCAL_RUB_PER_1M).
Выход — стоимость диалога на трёх конфигурациях и break-even.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import config  # noqa: F401,E402 — грузит .env до чтения цен

HOURS_PER_MONTH = 24 * 30
DEFAULT_TOKENS_PER_TURN = 900  # in+out на вызов, калибруется по llm_calls
DEFAULT_CALLS_PER_DIALOG = 4
DEFAULT_LOCAL_SHARE = 0.8


def _avg_from_llm_calls(until: str = "") -> tuple[float, int]:
    """(токенов на вызов, вызовов на диалог) по факту llm_calls (ts <= until, если задан)."""
    from core import db

    cut = "where ts <= %s" if until else ""
    params = (until,) if until else ()
    row = db.fetchone(
        f"select avg(input_tokens + output_tokens) as tok, count(*) as calls from llm_calls {cut}",
        params,
    )
    tok = float(row["tok"]) if row and row["tok"] else DEFAULT_TOKENS_PER_TURN
    cut_and = "and ts <= %s" if until else ""
    dialogs = db.fetchone(
        f"select count(distinct trace_id) as n from llm_calls where trace_id <> '' {cut_and}",
        params,
    )
    calls = DEFAULT_CALLS_PER_DIALOG
    if dialogs and dialogs["n"] and row and row["calls"]:
        calls = max(1.0, float(row["calls"]) / float(dialogs["n"]))
    return tok, round(calls)


def _local_share_from_llm_calls(until: str = "") -> float:
    """Доля вызовов provider=local в llm_calls; пусто → DEFAULT_LOCAL_SHARE."""
    from core import db

    cut = "where ts <= %s" if until else ""
    rows = db.fetchall(
        f"select provider, count(*) as n from llm_calls {cut} group by provider",
        (until,) if until else (),
    )
    total = sum(int(r["n"]) for r in rows)
    if not total:
        return DEFAULT_LOCAL_SHARE
    local = sum(int(r["n"]) for r in rows if (r["provider"] or "").lower() == "local")
    return local / total


def _price(name: str, default: float) -> float:
    raw = os.environ.get(name, "")
    try:
        return float(raw) if raw else default
    except ValueError:
        return default


def _rub(n: float) -> str:
    """Целые рубли без разделителей разрядов (автопроверка ищет подстроку)."""
    return str(int(round(n)))


BLOCK_BEGIN = "<!-- tco:begin -->"
BLOCK_END = "<!-- tco:end -->"


def _write_report(path: Path, text: str) -> None:
    """Файл с маркерами tco:begin/end — обновить только блок (выводы не трогаем);
    иначе записать отчёт целиком."""
    if path.exists():
        old = path.read_text(encoding="utf-8")
        if BLOCK_BEGIN in old and BLOCK_END in old:
            head, rest = old.split(BLOCK_BEGIN, 1)
            _, tail = rest.split(BLOCK_END, 1)
            block = text.replace("# TCO: облако / локаль / гибрид",
                                 "### Автоотчёт `make tco`", 1).strip("\n")
            path.write_text(f"{head}{BLOCK_BEGIN}\n{block}\n{BLOCK_END}{tail}", encoding="utf-8")
            return
    path.write_text(text, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--hardware-cost", type=float, default=150000,
                        help="разовая покупка железа, ₽ (или --rent-monthly)")
    parser.add_argument("--rent-monthly", type=float, default=0,
                        help="аренда GPU-сервера в месяц, ₽")
    parser.add_argument("--power-w", type=float, default=450, help="потребление стенда, Вт")
    parser.add_argument("--kwh-price", type=float, default=6.0, help="₽ за кВт·ч")
    parser.add_argument("--amort-years", type=float, default=3, help="амортизация железа, лет")
    parser.add_argument("--dialogs-per-month", type=float, default=50000)
    parser.add_argument("--tokens-per-call", type=float, default=0, help="in+out, шт; 0 — из llm_calls")
    parser.add_argument("--calls-per-dialog", type=float, default=0, help="0 — из llm_calls")
    parser.add_argument("--from-llm-calls", action="store_true",
                        help="средние токены/вызовы и local_share из llm_calls")
    parser.add_argument("--local-share", type=float, default=None,
                        help="доля вызовов гибрида на локали, 0..1 "
                             f"(иначе: из llm_calls при --from-llm-calls, иначе {DEFAULT_LOCAL_SHARE})")
    parser.add_argument("--cloud-price-in", type=float, default=None,
                        help="цена облака in, ₽ за 1M (иначе LLM_CLOUD_PRICE_IN_RUB_PER_1M из .env)")
    parser.add_argument("--cloud-price-out", type=float, default=None,
                        help="цена облака out, ₽ за 1M (иначе LLM_CLOUD_PRICE_OUT_RUB_PER_1M из .env)")
    parser.add_argument("--local-rub-per-1m", type=float, default=None,
                        help="переменная цена локали, ₽ за 1M (иначе LLM_LOCAL_RUB_PER_1M из .env)")
    parser.add_argument("--until", default="",
                        help="учитывать llm_calls только до этого момента (UTC, '2026-12-05 13:19'); "
                             "нужно, чтобы принудительные облачные baseline-прогоны не попали в долю маршрутов")
    parser.add_argument("--out", default="", help="путь для markdown (по умолчанию stdout)")
    args = parser.parse_args()

    need_avg = args.from_llm_calls or args.tokens_per_call <= 0 or args.calls_per_dialog <= 0
    if need_avg:
        try:
            avg_tok, avg_calls = _avg_from_llm_calls(args.until)
        except Exception:  # noqa: BLE001 — нет БД → дефолты
            avg_tok, avg_calls = DEFAULT_TOKENS_PER_TURN, DEFAULT_CALLS_PER_DIALOG
    else:
        avg_tok, avg_calls = DEFAULT_TOKENS_PER_TURN, DEFAULT_CALLS_PER_DIALOG
    tokens_per_call = args.tokens_per_call if args.tokens_per_call > 0 else avg_tok
    calls_per_dialog = args.calls_per_dialog if args.calls_per_dialog > 0 else avg_calls

    if args.local_share is not None:
        share = args.local_share
        share_src = "флаг"
    elif args.from_llm_calls:
        try:
            share = _local_share_from_llm_calls(args.until)
            share_src = f"llm_calls до {args.until} UTC" if args.until else "llm_calls"
        except Exception:  # noqa: BLE001
            share = DEFAULT_LOCAL_SHARE
            share_src = "default"
    else:
        share = DEFAULT_LOCAL_SHARE
        share_src = "default"
    share = max(0.0, min(1.0, share))

    tokens_per_dialog = tokens_per_call * calls_per_dialog
    dialogs = args.dialogs_per_month

    cloud_in = (args.cloud_price_in if args.cloud_price_in is not None
                else _price("LLM_CLOUD_PRICE_IN_RUB_PER_1M", 60.0))
    cloud_out = (args.cloud_price_out if args.cloud_price_out is not None
                 else _price("LLM_CLOUD_PRICE_OUT_RUB_PER_1M", 180.0))
    mixed_cloud = 0.8 * cloud_in + 0.2 * cloud_out
    local_per_1m = (args.local_rub_per_1m if args.local_rub_per_1m is not None
                    else _price("LLM_LOCAL_RUB_PER_1M", 2.0))
    cloud_model = os.environ.get("LLM_CLOUD_MODEL", "") or "?"
    local_model = os.environ.get("LLM_LOCAL_MODEL", "") or "?"

    if args.rent_monthly > 0:
        hardware_monthly = args.rent_monthly
    else:
        months = max(args.amort_years, 1e-9) * 12
        hardware_monthly = args.hardware_cost / months
    power_monthly = (args.power_w / 1000.0) * HOURS_PER_MONTH * args.kwh_price
    fixed_local = hardware_monthly + power_monthly

    mill_tokens = dialogs * tokens_per_dialog / 1e6
    cloud_var = mill_tokens * mixed_cloud
    local_var = mill_tokens * local_per_1m
    cloud_total = cloud_var
    local_total = fixed_local + local_var

    hybrid_var = mill_tokens * (share * local_per_1m + (1.0 - share) * mixed_cloud)
    hybrid_fixed = fixed_local * share
    hybrid_total = hybrid_fixed + hybrid_var

    delta = mixed_cloud - local_per_1m
    if delta > 0 and tokens_per_dialog > 0:
        break_even = fixed_local / (tokens_per_dialog / 1e6 * delta)
    else:
        break_even = float("inf")

    def per_dialog(total: float) -> float:
        return total / dialogs if dialogs else 0.0

    def scenario(dialogs_n: float, kwh_mult: float = 1.0, cloud_mult: float = 1.0):
        """(облако, локаль, гибрид ₽/мес, break-even) при изменённых условиях."""
        fixed = hardware_monthly + power_monthly * kwh_mult
        mt = dialogs_n * tokens_per_dialog / 1e6
        mixed = mixed_cloud * cloud_mult
        cloud = mt * mixed
        local = fixed + mt * local_per_1m
        hybrid = fixed * share + mt * (share * local_per_1m + (1.0 - share) * mixed)
        d = mixed - local_per_1m
        be = fixed / (tokens_per_dialog / 1e6 * d) if d > 0 and tokens_per_dialog > 0 else float("inf")
        return cloud, local, hybrid, be

    price_src = "флаги" if any(v is not None for v in (
        args.cloud_price_in, args.cloud_price_out, args.local_rub_per_1m)) else "`.env`"

    lines = [
        "# TCO: облако / локаль / гибрид",
        "",
        f"Стек: local=`{local_model}`, cloud=`{cloud_model}` (цены: {price_src}).",
        f"Параметры: {int(dialogs)} диалогов/мес × {tokens_per_call:g} ток/вызов × "
        f"{calls_per_dialog:g} вызовов = {tokens_per_dialog:g} ток/диалог; "
        f"local_share={share:.3f} ({share_src}).",
        f"Цены: облако смесь {mixed_cloud:g} ₽/1M (in={cloud_in:g}, out={cloud_out:g}), "
        f"локаль {local_per_1m:g} ₽/1M.",
        "",
        "| конфигурация | фиксированные, ₽/мес | переменные, ₽/мес | итого, ₽/мес | ₽ за диалог |",
        "|---|---|---|---|---|",
        f"| облако | 0 | {_rub(cloud_var)} | {_rub(cloud_total)} | {per_dialog(cloud_total):.2f} |",
        f"| локаль | {_rub(fixed_local)} | {_rub(local_var)} | {_rub(local_total)} | {per_dialog(local_total):.2f} |",
        f"| гибрид | {_rub(hybrid_fixed)} | {_rub(hybrid_var)} | {_rub(hybrid_total)} | {per_dialog(hybrid_total):.2f} |",
        "",
    ]
    if break_even == float("inf"):
        lines.append("break-even: локаль не окупается при текущих ценах (облако ≤ локаль за токен).")
    else:
        lines.append(
            f"break-even: после {_rub(break_even)} диалогов/мес локаль дешевле облака "
            f"(фиксированные {_rub(fixed_local)} ₽/мес)."
        )
    lines.append("")

    # чувствительность: электричество ×2, объём ×0.5, облако ×2 (пиковый тариф)
    lines += [
        "Чувствительность (₽/мес итого; break-even — диалогов/мес):",
        "",
        "| сценарий | облако | локаль | гибрид | break-even |",
        "|---|---|---|---|---|",
    ]
    for name, kw in (
        ("база", {}),
        ("электричество ×2", {"kwh_mult": 2.0}),
        ("объём ×0.5", {"dialogs_n": dialogs / 2}),
        ("облако ×2 (пик)", {"cloud_mult": 2.0}),
    ):
        c, l, h, be = scenario(kw.pop("dialogs_n", dialogs), **kw)
        be_txt = _rub(be) if be != float("inf") else "нет"
        lines.append(f"| {name} | {_rub(c)} | {_rub(l)} | {_rub(h)} | {be_txt} |")
    lines.append("")
    text = "\n".join(lines)
    if args.out:
        _write_report(Path(args.out), text)
    print(text, end="")


if __name__ == "__main__":
    main()
