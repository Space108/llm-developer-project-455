"""Пул провайдеров модели: облако и локаль под одним контрактом.

    # .env: порядок пула и параметры каждого провайдера
    LLM_PROVIDER_ORDER=cloud,local
    LLM_CLOUD_BASE_URL=...   LLM_CLOUD_MODEL=...   LLM_CLOUD_API_KEY=...
    LLM_LOCAL_BASE_URL=...   LLM_LOCAL_MODEL=...   LLM_LOCAL_STACK=llama.cpp

Контракт, который ждёт контур (вызовы в app/llm.py, app/planner.py,
app/main.py, tests/smoke.py, evals/run_evals.py):

  Provider(name, model, client) — cooldown_until, live(), cool_down(),
    describe() → {"name", "model"} для манифеста прогона батареи
    ретраим только 429 / 5xx / таймаут / сетевую ошибку; 400/401/403 —
    ошибка вызова, провайдера не меняем; кулдаун LLM_FAILOVER_COOLDOWN_SEC.
  setup_pool() → список Provider по LLM_PROVIDER_ORDER из .env;
    провайдер без LLM_<ИМЯ>_* пропускается; пустой пул — SystemExit.
  resolve(trace_id, agent_id) → Provider: sticky по trace_id — ход
    живёт на одной модели; без решения — первый живой.
  run(agent, run_input, *, trace_id, agent_id) → (результат Runner, Provider):
    OpenAIChatCompletionsModel(model=…, openai_client=…) на копии агента
    (dataclasses.replace), 429/5xx → следующий провайдер.
  route_turn(trace_id, message) → track: классификатор трека (малые модели)
    приклеивает ход к провайдеру; при ROUTING_MODE=off не решает.
"""
from __future__ import annotations

import dataclasses
import json
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent

DEFAULT_ORDER = "cloud,local"
DEFAULT_COOLDOWN_SEC = 60.0
CLIENT_TIMEOUT_SEC = 180.0
CONNECT_TIMEOUT_SEC = 5.0
TRACE_MAP_LIMIT = 2000  # sticky-карта не растёт бесконечно
TRACE_TRACKS: dict[str, str] = {}  # sticky-трек router по trace_id
# трек → предпочитаемый провайдер (complex → облако, остальное → локаль)
TRACK_PROVIDER = {
    "simple_read": "local",
    "kb": "local",
    "action": "local",
    "complex": "cloud",
}


def _cooldown_sec() -> float:
    try:
        return max(0.0, float(os.environ.get("LLM_FAILOVER_COOLDOWN_SEC", DEFAULT_COOLDOWN_SEC)))
    except ValueError:
        return DEFAULT_COOLDOWN_SEC


@dataclass
class Provider:
    name: str
    model: str
    client: Any
    cooldown_until: float = 0.0

    def live(self) -> bool:
        """Провайдер не в кулдауне."""
        return time.monotonic() >= self.cooldown_until

    def cool_down(self) -> None:
        """Вывести из ротации на LLM_FAILOVER_COOLDOWN_SEC (после 429/5xx/таймаута)."""
        self.cooldown_until = time.monotonic() + _cooldown_sec()

    def describe(self) -> dict:
        return {"name": self.name, "model": self.model}


PROVIDERS: list[Provider] = []
TRACE_PROVIDERS: dict[str, str] = {}


def _order() -> list[str]:
    raw = os.environ.get("LLM_PROVIDER_ORDER", DEFAULT_ORDER)
    seen: list[str] = []
    for name in (p.strip().lower() for p in raw.split(",")):
        if name and name not in seen:
            seen.append(name)
    return seen


def _make_client(name: str, base_url: str, api_key: str):
    import httpx
    from openai import AsyncOpenAI

    client = AsyncOpenAI(
        base_url=base_url,
        api_key=api_key or "none",
        max_retries=0,  # ретрай - на уровне пула (следующий провайдер), не внутри клиента
        http_client=httpx.AsyncClient(
            trust_env=False,
            # connect короткий: в WSL2 mirrored мёртвый порт не отказывает сразу, а висит ~130с
            timeout=httpx.Timeout(CLIENT_TIMEOUT_SEC, connect=CONNECT_TIMEOUT_SEC)),
    )
    if name == "cloud" and os.environ.get("ANONYMIZE_CLOUD", "1") != "0":
        try:  # маскирование ПДн перед облаком (шаг «малые модели»)
            from inference.anonymizer import MaskedAsyncOpenAI  # type: ignore[attr-defined]

            client = MaskedAsyncOpenAI(client)
        except ImportError:
            print("[providers] ВНИМАНИЕ: ANONYMIZE_CLOUD=1, но MaskedAsyncOpenAI ещё не "
                  "написан (шаг «малые модели») — облако получает сырой контекст",
                  file=sys.stderr)
    return client


def setup_pool() -> list[Provider]:
    """Собрать пул из .env в порядке LLM_PROVIDER_ORDER (список PROVIDERS меняется на месте)."""
    try:  # трейсы Agents SDK по умолчанию уходят во внешний сервис - модельный слой их не шлёт
        from agents import set_tracing_disabled

        set_tracing_disabled(True)
    except ImportError:
        pass

    pool: list[Provider] = []
    for name in _order():
        key = f"LLM_{name.upper()}_"
        base_url = os.environ.get(key + "BASE_URL", "").strip()
        model = os.environ.get(key + "MODEL", "").strip()
        if not (base_url and model):
            continue  # провайдер без LLM_<ИМЯ>_* легально пропускается
        pool.append(Provider(name=name, model=model,
                             client=_make_client(name, base_url, os.environ.get(key + "API_KEY", ""))))
    if not pool:
        raise SystemExit(
            f"Пул провайдеров пуст: задайте LLM_<ИМЯ>_BASE_URL и LLM_<ИМЯ>_MODEL в .env "
            f"для провайдеров из LLM_PROVIDER_ORDER={_order()}")
    PROVIDERS[:] = pool
    TRACE_PROVIDERS.clear()
    return PROVIDERS


def enabled() -> bool:
    """Пул собран и в нём есть хотя бы один провайдер."""
    return bool(PROVIDERS)


def _pick(exclude: tuple[str, ...] = ()) -> Provider:
    """Первый живой провайдер вне exclude; все в кулдауне — тот, у кого он кончается раньше."""
    candidates = [p for p in PROVIDERS if p.name not in exclude]
    if not candidates:
        raise RuntimeError("пул провайдеров пуст или исчерпан")
    live = [p for p in candidates if p.live()]
    return live[0] if live else min(candidates, key=lambda p: p.cooldown_until)


def _bind(trace_id: str, provider: Provider) -> None:
    if not trace_id:
        return
    TRACE_PROVIDERS[trace_id] = provider.name
    while len(TRACE_PROVIDERS) > TRACE_MAP_LIMIT:
        TRACE_PROVIDERS.pop(next(iter(TRACE_PROVIDERS)))


def resolve(trace_id: str, agent_id: str = "") -> Provider:
    """Sticky по trace_id: ход живёт на одной модели, пока она жива."""
    if not PROVIDERS:
        raise RuntimeError("пул провайдеров не собран: вызовите setup_pool()")
    sticky = TRACE_PROVIDERS.get(trace_id) if trace_id else None
    if sticky:
        for p in PROVIDERS:
            if p.name == sticky and p.live():
                return p
    provider = _pick()
    _bind(trace_id, provider)
    return provider


def _classify_prompt_sync(message: str) -> str:
    """Синхронный мост к async classify_with_model (оркестратор зовёт route_turn sync)."""
    import asyncio
    from concurrent.futures import ThreadPoolExecutor

    from inference.router import classify_with_model

    async def _run() -> str:
        return await classify_with_model(message)

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(_run())
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, _run()).result(timeout=CLIENT_TIMEOUT_SEC)


def route_turn(trace_id: str, message: str) -> str:
    """Классифицирует трек и приклеивает ход к провайдеру; ROUTING_MODE=off — не решает."""
    mode = os.environ.get("ROUTING_MODE", "off").strip().lower()
    if mode not in ("rule", "prompt"):
        return ""

    from inference.router import classify

    if trace_id and trace_id in TRACE_TRACKS:
        track = TRACE_TRACKS[trace_id]
    elif mode == "prompt":
        try:
            track = _classify_prompt_sync(message)
        except Exception:  # noqa: BLE001 - routing не роняет ход
            track = classify(message)
    else:
        track = classify(message)

    if trace_id:
        TRACE_TRACKS[trace_id] = track
        while len(TRACE_TRACKS) > TRACE_MAP_LIMIT:
            TRACE_TRACKS.pop(next(iter(TRACE_TRACKS)))

    preferred = TRACK_PROVIDER.get(track, "local")
    if PROVIDERS:
        for p in PROVIDERS:
            if p.name == preferred and p.live():
                _bind(trace_id, p)
                break
    return track


def version_of(provider: Provider) -> str:
    """Версия модельного слоя для провайдера (выпуск: из versions.json)."""
    try:
        data = json.loads((ROOT / "versions.json").read_text(encoding="utf-8"))
        release = data.get("releases", {}).get(data.get("current", ""), {})
        if release.get("provider", {}).get("name") == provider.name:
            return data.get("current", "")
    except (OSError, ValueError):
        pass
    return ""


def _retryable(exc: BaseException) -> bool:
    """429 / 5xx / таймаут / сетевая ошибка — да; 400/401/403 и прочее — нет."""
    import httpx
    import openai

    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, (openai.APITimeoutError, openai.APIConnectionError,
                            httpx.TimeoutException, httpx.TransportError,
                            TimeoutError, ConnectionError)):
            return True
        if isinstance(exc, openai.APIStatusError):
            return exc.status_code == 429 or exc.status_code >= 500
        exc = exc.__cause__ or exc.__context__
    return False


def _healable(exc: BaseException) -> bool:
    """Сбой, который лечит сброс раннера Ollama: 5xx / сеть / пустой-битый ответ модели."""
    try:
        from agents.exceptions import ModelBehaviorError
    except ImportError:  # pragma: no cover
        ModelBehaviorError = ()  # type: ignore[assignment]
    if _retryable(exc):
        return True
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if ModelBehaviorError and isinstance(cur, ModelBehaviorError):
            return True
        cur = cur.__cause__ or cur.__context__
    return False


async def run(agent, run_input, *, trace_id: str = "", agent_id: str = "") -> tuple[Any, Provider]:
    """Запуск агента на провайдере хода; отказ (429/5xx/таймаут) → следующий по пулу.

    Пул из одного: один повтор без кулдауна (иначе единственный timeout = сразу degrade).
    """
    from agents import OpenAIChatCompletionsModel, Runner

    if not PROVIDERS:
        raise RuntimeError("пул провайдеров не собран: вызовите setup_pool()")

    cooled: list[str] = []
    last_exc: BaseException | None = None
    sole_retry_used = False
    healed = False
    # по попытке на провайдера + один бонусный повтор, если провайдер один
    max_attempts = len(PROVIDERS) + (1 if len(PROVIDERS) == 1 else 0)
    attempts = 0
    while attempts < max_attempts:
        attempts += 1
        provider = resolve(trace_id, agent_id) if not cooled else _pick(tuple(cooled))
        model = OpenAIChatCompletionsModel(model=provider.model, openai_client=provider.client)
        try:
            result = await Runner.run(dataclasses.replace(agent, model=model), run_input)
        except Exception as exc:  # noqa: BLE001 - решаем ниже: ретрай или ошибка вызова
            # сброс выгружает LLM_LOCAL_MODEL, лечим только если ход шёл на неё
            if (provider.name == "local" and not healed and _healable(exc)
                    and provider.model == os.environ.get("LLM_LOCAL_MODEL", "").strip()):
                from inference.guided import reset_ollama_runner

                healed = True  # один сброс раннера на вызов; потом обычный путь
                if await reset_ollama_runner():
                    attempts -= 1
                    continue
            if not _retryable(exc):
                raise
            last_exc = exc
            if len(PROVIDERS) == 1 and not sole_retry_used:
                sole_retry_used = True
                print(f"[providers] {provider.name} отказал ({type(exc).__name__}) → "
                      f"повтор без кулдауна (пул из одного)", file=sys.stderr)
                continue
            provider.cool_down()
            if provider.name not in cooled:
                cooled.append(provider.name)
            print(f"[providers] {provider.name} отказал ({type(exc).__name__}) → кулдаун "
                  f"{_cooldown_sec():.0f}с, пробую следующий", file=sys.stderr)
            continue
        _bind(trace_id, provider)  # ход переехал на фактического - дальше живёт на нём
        return result, provider
    failed = cooled or [p.name for p in PROVIDERS]
    raise RuntimeError(f"все провайдеры пула отказали: {failed}") from last_exc
