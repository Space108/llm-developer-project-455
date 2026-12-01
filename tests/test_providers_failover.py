"""Офлайн-проверка пула провайдеров: ретрай, кулдаун, sticky. Без сети и без LLM.

    python tests/test_providers_failover.py

Фейковый Runner.run подменяет вызов модели: «local» отказывает нужной
ошибкой, «cloud» отвечает. Проверяем поведение пула, а не строки в конфиге.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx
import openai
from agents import Agent, Runner

from inference import providers as P

FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"[{'ok ' if ok else 'ERR'}] {name} {detail}")
    if not ok:
        FAILS.append(name)


def _status_error(code: int) -> openai.APIStatusError:
    req = httpx.Request("POST", "http://x/v1/chat/completions")
    return openai.APIStatusError(
        "boom", response=httpx.Response(code, request=req), body=None)


def _conn_error() -> openai.APIConnectionError:
    return openai.APIConnectionError(request=httpx.Request("POST", "http://x"))


def fresh_pool() -> None:
    P.PROVIDERS[:] = [P.Provider("local", "m-local", object()),
                      P.Provider("cloud", "m-cloud", object())]
    P.TRACE_PROVIDERS.clear()


def patch_runner(errors: dict[str, BaseException | None]):
    """Runner.run: падает ошибкой из errors[<модель>] или возвращает ответ."""
    calls: list[str] = []

    async def fake_run(agent, run_input, **kw):
        name = agent.model.model  # OpenAIChatCompletionsModel.model
        calls.append(name)
        if errors.get(name) is not None:
            raise errors[name]
        return SimpleNamespace(final_output=f"ok:{name}")

    Runner.run = staticmethod(fake_run)  # type: ignore[method-assign]
    return calls


async def main() -> None:
    agent = Agent(name="t", instructions="x", model="x")
    original = Runner.run

    # 1) 429 и 5xx и сетевая ошибка → следующий провайдер, у отказавшего кулдаун
    for label, err in [("429", _status_error(429)), ("503", _status_error(503)),
                       ("conn", _conn_error())]:
        fresh_pool()
        calls = patch_runner({"m-local": err})
        result, prov = await P.run(agent, "hi", trace_id=f"tr_{label}")
        check(f"{label}_goes_to_next", prov.name == "cloud" and calls == ["m-local", "m-cloud"],
              f"calls={calls}")
        check(f"{label}_cooldown_set", not P.PROVIDERS[0].live() and P.PROVIDERS[1].live())

    # 2) 400/401/403 — ошибка вызова: провайдера не меняем, кулдауна нет
    for code in (400, 401, 403):
        fresh_pool()
        calls = patch_runner({"m-local": _status_error(code)})
        try:
            await P.run(agent, "hi", trace_id=f"tr_{code}")
            raised = False
        except openai.APIStatusError:
            raised = True
        check(f"{code}_not_retried", raised and calls == ["m-local"] and P.PROVIDERS[0].live(),
              f"calls={calls}")

    # 3) sticky: после failover ход живёт на cloud, пока local в кулдауне
    fresh_pool()
    patch_runner({"m-local": _status_error(503)})
    await P.run(agent, "hi", trace_id="tr_sticky")
    check("sticky_after_failover", P.resolve("tr_sticky").name == "cloud")
    check("new_trace_skips_cooled", P.resolve("tr_other").name == "cloud")

    # 4) кулдаун истёк → новый ход снова на первом
    P.PROVIDERS[0].cooldown_until = 0.0
    check("recovers_after_cooldown", P.resolve("tr_new").name == "local")

    # 5) sticky без отказов: тот же trace на том же провайдере
    fresh_pool()
    first = P.resolve("tr_same")
    check("sticky_same_trace", P.resolve("tr_same") is first and first.name == "local")

    # 6) все провайдеры отказали → RuntimeError (оркестратор уйдёт в деградацию)
    fresh_pool()
    calls = patch_runner({"m-local": _status_error(503), "m-cloud": _status_error(429)})
    try:
        await P.run(agent, "hi", trace_id="tr_all")
        raised = False
    except RuntimeError:
        raised = True
    check("all_failed_raises", raised and calls == ["m-local", "m-cloud"], f"calls={calls}")

    # 6b) пул из одного: первый отказ → повтор без кулдауна, второй успех
    P.PROVIDERS[:] = [P.Provider("local", "m-local", object())]
    P.TRACE_PROVIDERS.clear()
    n = {"i": 0}

    async def flaky_then_ok(agent, run_input, **kw):
        n["i"] += 1
        if n["i"] == 1:
            raise _status_error(503)
        return SimpleNamespace(final_output="ok:retry")

    Runner.run = staticmethod(flaky_then_ok)  # type: ignore[method-assign]
    result, prov = await P.run(agent, "hi", trace_id="tr_sole")
    check("sole_retries_once", prov.name == "local" and result.final_output == "ok:retry" and n["i"] == 2,
          f"calls={n['i']}")
    check("sole_no_cooldown_after_success", P.PROVIDERS[0].live())

    # 7) describe() — формат манифеста батареи
    fresh_pool()
    check("describe", P.PROVIDERS[0].describe() == {"name": "local", "model": "m-local"})

    Runner.run = original  # type: ignore[method-assign]


if __name__ == "__main__":
    asyncio.run(main())
    print(f"\nитого: {'ЕСТЬ ОШИБКИ: ' + ', '.join(FAILS) if FAILS else 'всё зелёное'}")
    raise SystemExit(1 if FAILS else 0)
