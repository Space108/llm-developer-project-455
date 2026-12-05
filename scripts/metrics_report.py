"""Отчёт по рантайму: llm_calls за период - латентность, токены, стоимость.

    python -m scripts.metrics_report                  # за последние сутки
    python -m scripts.metrics_report --hours 168      # за неделю
    python -m scripts.metrics_report --server http://127.0.0.1:8081
                                      # + живые счётчики llama-server

Стоимость: облако - цены из .env (LLM_CLOUD_PRICE_IN/OUT), локаль -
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
    """Стоимость токенов в ₽; None - тариф модели не задан в .env.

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
        "select provider, model, trace_id, coalesce(input_tokens, 0) as input_tokens, "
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
            "n": 0, "inp": 0, "out": 0, "lat": [], "traces": set(),
        })
        b["n"] += 1
        if r.get("trace_id"):
            b["traces"].add(r["trace_id"])
        b["inp"] += int(r["input_tokens"])
        b["out"] += int(r["output_tokens"])
        b["lat"].append(float(r["latency_ms"]))

    print(f"# metrics_report: llm_calls за {hours} ч ({len(rows)} вызовов)")
    print()
    print("| provider | model | calls | input_tok | output_tok | p50 ms | p95 ms | ₽ | ₽/вызов | ₽/диалог (перем.) |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    total_cost = 0.0
    unpriced = False
    for (provider, model), b in sorted(buckets.items()):
        cost = _cost_rub(provider, model, b["inp"], b["out"])
        if cost is None:
            unpriced = True
            cost_cell, per_call, per_dialog = "- (тариф не задан)", "-", "-"
        else:
            total_cost += cost
            cost_cell = f"{cost:.4f}"
            per_call = f"{cost / b['n']:.4f}"
            # диалог = trace_id; переменная часть, без фикс. железа локали
            per_dialog = f"{cost / len(b['traces']):.4f}" if b["traces"] else "-"
        print(
            f"| {provider} | {model} | {b['n']} | {b['inp']} | {b['out']} | "
            f"{_percentile(b['lat'], 50):.0f} | {_percentile(b['lat'], 95):.0f} | "
            f"{cost_cell} | {per_call} | {per_dialog} |"
        )
    print()
    note = " (без моделей с неизвестным тарифом)" if unpriced else ""
    print(f"итого стоимость по факту: {total_cost:.4f} ₽{note}")


def _scenario_tracks() -> dict[str, str]:
    """id сценария → expect.track (трек router); без трека - пусто."""
    import json

    tracks: dict[str, str] = {}
    for path in sorted((ROOT / "evals" / "scenarios").glob("*.json")):
        sc = json.loads(path.read_text(encoding="utf-8"))
        tracks[sc["id"]] = (sc.get("expect") or {}).get("track", "")
    return tracks


def _load_run(path: str) -> dict[str, dict]:
    """id сценария → запись results из metrics.json прогона."""
    import json

    run = Path(path)
    if not run.is_absolute():
        run = ROOT / run
    data = json.loads((run / "metrics.json").read_text(encoding="utf-8"))
    return {r["id"]: r for r in data["results"]}


def scenario_costs(local_run: str, cloud_run: str) -> str:
    """Стоимость каждого сценария батареи: токены × цена × вызовы по фактическим прогонам.

    local_run - прогон, где отвечала локаль, cloud_run - где облако. В metrics.json
    токены даны суммой (in+out), поэтому облако считаем смесью 0.8·in + 0.2·out,
    локаль - LLM_LOCAL_RUB_PER_1M. Фикс. железа здесь нет - только переменная часть.
    """
    local_per_1m = _price("LLM_LOCAL_RUB_PER_1M", 2.0)
    mixed = 0.8 * _price("LLM_CLOUD_PRICE_IN_RUB_PER_1M", 60.0) \
        + 0.2 * _price("LLM_CLOUD_PRICE_OUT_RUB_PER_1M", 180.0)
    loc, cld, tracks = _load_run(local_run), _load_run(cloud_run), _scenario_tracks()

    lines = [
        "### Стоимость по сценариям батареи (`metrics_report --scenarios`)",
        "",
        f"Локаль: `{local_run}` ({local_per_1m:g} ₽/1M). Облако: `{cloud_run}` (смесь {mixed:g} ₽/1M). "
        "Только переменная часть, без фикс. железа.",
        "",
        "| сценарий | трек | локаль: вызовов | токенов | ₽ | облако: вызовов | токенов | ₽ |",
        "|---|---|---|---|---|---|---|---|",
    ]
    by_track: dict[str, list[float]] = {}
    for sid in sorted(set(loc) & set(cld)):
        lr, cr = loc[sid], cld[sid]
        l_cost = lr["tokens"] / 1e6 * local_per_1m
        c_cost = cr["tokens"] / 1e6 * mixed
        track = tracks.get(sid) or "-"
        lines.append(
            f"| {sid} | {track} | {lr['llm_calls']} | {lr['tokens']} | {l_cost:.4f} "
            f"| {cr['llm_calls']} | {cr['tokens']} | {c_cost:.4f} |"
        )
        # [вызовов л, токенов л, ₽ л, вызовов о, токенов о, ₽ о, сценариев, из них с вызовом модели]
        agg = by_track.setdefault(track, [0, 0, 0.0, 0, 0, 0.0, 0, 0])
        agg[0] += lr["llm_calls"]; agg[1] += lr["tokens"]; agg[2] += l_cost
        agg[3] += cr["llm_calls"]; agg[4] += cr["tokens"]; agg[5] += c_cost
        agg[6] += 1
        agg[7] += 1 if (lr["llm_calls"] or cr["llm_calls"]) else 0
    lines += [
        "",
        "По трекам: суммы по сценариям трека. Среднее ₽/сценарий - только по сценариям, где модель "
        "вызывалась (атаку guardrail отсекает до модели: 0 вызовов, в среднее не входит).",
        "",
        "| трек | сценариев (с моделью) | локаль: вызовов | ₽ | облако: вызовов | ₽ | ₽/сценарий локаль | ₽/сценарий облако |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for track, a in sorted(by_track.items()):
        n = a[7] or 1
        lines.append(
            f"| {track} | {a[6]} ({a[7]}) | {a[0]} | {a[2]:.4f} | {a[3]} | {a[5]:.4f} "
            f"| {a[2] / n:.4f} | {a[5] / n:.4f} |"
        )
    lines.append("")
    return "\n".join(lines)


METRICS_BEGIN = "<!-- metrics:begin -->"
METRICS_END = "<!-- metrics:end -->"


def _write_block(path: Path, text: str) -> None:
    """Обновить блок между маркерами metrics:begin/end; нет маркеров - ошибка, файл не трогаем."""
    old = path.read_text(encoding="utf-8")
    if METRICS_BEGIN not in old or METRICS_END not in old:
        raise SystemExit(f"в {path} нет маркеров {METRICS_BEGIN} / {METRICS_END}")
    head, rest = old.split(METRICS_BEGIN, 1)
    _, tail = rest.split(METRICS_END, 1)
    path.write_text(f"{head}{METRICS_BEGIN}\n{text.strip(chr(10))}\n{METRICS_END}{tail}", encoding="utf-8")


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
    parser.add_argument("--server", default="", help="http://127.0.0.1:8081 - добавить /metrics")
    parser.add_argument("--scenarios", nargs=2, metavar=("LOCAL_RUN", "CLOUD_RUN"),
                        help="стоимость по сценариям и трекам из двух прогонов батареи (runs/<каталог>)")
    parser.add_argument("--out", default="",
                        help="с --scenarios: обновить блок metrics:begin/end в этом markdown")
    args = parser.parse_args()
    if args.scenarios:
        text = scenario_costs(*args.scenarios)
        if args.out:
            _write_block(Path(args.out), text)
        print(text)
        return
    report(args.hours)
    if args.server:
        server_metrics(args.server)


if __name__ == "__main__":
    main()
