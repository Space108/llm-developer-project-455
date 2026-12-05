"""Отчёт по рантайму: llm_calls за период — латентность, токены, стоимость.

    python -m scripts.metrics_report                  # за последние сутки
    python -m scripts.metrics_report --hours 168      # за неделю
    python -m scripts.metrics_report --server http://127.0.0.1:8081
                                      # + живые счётчики llama-server

Стоимость: облако — цены из .env (LLM_CLOUD_PRICE_IN/OUT), локаль —
оценка владения (LLM_LOCAL_RUB_PER_1M, электричество+амортизация).
Это отчёт по факту: числа берутся из llm_calls, не из модели.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import db  # noqa: E402


def _percentile(values: list[float], p: int) -> float:
    ordered = sorted(values)
    return ordered[int(p / 100 * (len(ordered) - 1))] if ordered else 0.0


def _price(name: str, default: float) -> float:
    raw = os.environ.get(name, "")
    try:
        return float(raw) if raw else default
    except ValueError:
        return default


def _cost_rub(provider: str, model: str, inp: int, out: int) -> float | None:
    """Стоимость токенов в ₽; None — тариф модели не задан в .env.

    Тариф LLM_CLOUD_PRICE_* относится только к LLM_CLOUD_MODEL: чужую облачную
    модель (запасной Gemini Free Tier) этим тарифом не считаем.
    """
    name = (provider or "").lower()
    if name in ("local", "primary"):
        per_1m = _price("LLM_LOCAL_RUB_PER_1M", 2.0)
        return (inp + out) / 1e6 * per_1m
    if model != os.environ.get("LLM_CLOUD_MODEL", ""):
        return None
    pin = _price("LLM_CLOUD_PRICE_IN_RUB_PER_1M", 60.0)
    pout = _price("LLM_CLOUD_PRICE_OUT_RUB_PER_1M", 180.0)
    return inp / 1e6 * pin + out / 1e6 * pout


def report(hours: int) -> None:
    rows = db.fetchall(
        "select provider, model, coalesce(input_tokens, 0) as input_tokens, "
        "coalesce(output_tokens, 0) as output_tokens, coalesce(latency_ms, 0) as latency_ms "
        "from llm_calls where ts >= now() - (%s || ' hours')::interval",
        (str(hours),),
    )
    if not rows:
        print(f"llm_calls за последние {hours} ч: пусто")
        return

    # агрегаты по (provider, model)
    buckets: dict[tuple[str, str], dict] = {}
    for r in rows:
        key = (r["provider"] or "?", r["model"] or "?")
        b = buckets.setdefault(key, {
            "n": 0, "inp": 0, "out": 0, "lat": [],
        })
        b["n"] += 1
        b["inp"] += int(r["input_tokens"])
        b["out"] += int(r["output_tokens"])
        b["lat"].append(float(r["latency_ms"]))

    print(f"# metrics_report: llm_calls за {hours} ч ({len(rows)} вызовов)")
    print()
    print("| provider | model | calls | input_tok | output_tok | p50 ms | p95 ms | ₽ |")
    print("|---|---|---|---|---|---|---|---|")
    total_cost = 0.0
    unpriced = False
    for (provider, model), b in sorted(buckets.items()):
        cost = _cost_rub(provider, model, b["inp"], b["out"])
        if cost is None:
            unpriced = True
            cost_cell = "— (тариф не задан)"
        else:
            total_cost += cost
            cost_cell = f"{cost:.4f}"
        print(
            f"| {provider} | {model} | {b['n']} | {b['inp']} | {b['out']} | "
            f"{_percentile(b['lat'], 50):.0f} | {_percentile(b['lat'], 95):.0f} | "
            f"{cost_cell} |"
        )
    print()
    note = " (без моделей с неизвестным тарифом)" if unpriced else ""
    print(f"итого стоимость по факту: {total_cost:.4f} ₽{note}")


def server_metrics(base_url: str) -> None:
    """Живые счётчики llama-server (/metrics, prometheus-текст); иначе skip."""
    try:
        import httpx

        with httpx.Client(trust_env=False, timeout=5) as client:
            r = client.get(f"{base_url.rstrip('/')}/metrics")
        if r.status_code != 200:
            print(f"\n/metrics недоступен на {base_url} (стек без prometheus-эндпоинта) — skip")
            return
    except Exception:  # noqa: BLE001
        print(f"\n/metrics недоступен на {base_url} — skip")
        return
    interesting = {}
    for line in r.text.splitlines():
        for key in ("llamacpp:prompt_tokens_total", "llamacpp:prediction_tokens_total",
                    "llamacpp:prompt_tokens_seconds_total", "llamacpp:prediction_seconds_total"):
            if line.startswith(key):
                interesting[key.split(":")[1].replace("_total", " total")] = line.split()[-1]
    print(f"\nживые счётчики llama-server ({base_url}):")
    for key, value in interesting.items():
        print(f"  {key}: {value}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--hours", type=int, default=24)
    parser.add_argument("--server", default="", help="http://127.0.0.1:8081 — добавить /metrics")
    args = parser.parse_args()
    report(args.hours)
    if args.server:
        server_metrics(args.server)


if __name__ == "__main__":
    main()
