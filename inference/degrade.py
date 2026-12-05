"""Контролируемая деградация: отказ провайдера — режим, а не ошибка.

Контракт (шаг «гибрид»): check(providers) → {"mode": ok|local_only|cloud_only|none}
  живость — дешёвая проба /v1/models с таймаутом ~3с, кэш на ~20с;
  notice_for(mode, track) → текст для клиента ('' — штатный маршрут);
  NONE_NOTICE — текст для режима none, его импортирует оркестратор.
  Крючок в app/orchestrator.py::_degrade_turn уже вызывает вас:
  режим none → тикет оператору через actions-MCP + аудит.
Проверка: python tests/smoke.py 11 (группа «гибрид») + демо отказов.
"""
from __future__ import annotations

import time

import httpx

# Текст для режима none: оркестратор импортирует его уже сейчас
# (app/orchestrator.py::_degrade_turn).
NONE_NOTICE = (
    "Сейчас не могу обработать запрос — каналы модели недоступны. "
    "Создаю обращение оператору."
)

_PROBE_TIMEOUT_SEC = 3.0
_CACHE_TTL_SEC = 20.0
# url → (alive, expires_at monotonic)
_ALIVE_CACHE: dict[str, tuple[bool, float]] = {}
# набор URL последнего check - смена пула сбрасывает кэш
_POOL_URLS: frozenset[str] = frozenset()

_LOCAL_ONLY_COMPLEX = (
    "Сложный разбор сейчас ограничен: облачный канал недоступен. "
    "Могу ответить на простые вопросы по счетам и картам "
    "или создать обращение оператору."
)


def _base_url(provider) -> str:
    client = getattr(provider, "client", None)
    if client is None:
        return ""
    return str(getattr(client, "base_url", "") or "").rstrip("/")


def _probe(url: str) -> bool:
    """GET {base}/models; кэш ~20с, таймаут ~3с.

    Живость канала = транспорт ответил (в т.ч. 401/404 без ключа).
    Мёртвый порт / таймаут / сеть → недоступен.
    """
    if not url:
        return False
    now = time.monotonic()
    cached = _ALIVE_CACHE.get(url)
    if cached is not None and cached[1] > now:
        return cached[0]
    alive = False
    try:
        with httpx.Client(trust_env=False, timeout=_PROBE_TIMEOUT_SEC) as client:
            client.get(f"{url}/models")
        alive = True  # любой HTTP-ответ: канал достигнут
    except Exception:  # noqa: BLE001 - мёртвый порт / таймаут = недоступен
        alive = False
    _ALIVE_CACHE[url] = (alive, now + _CACHE_TTL_SEC)
    return alive


def _sync_pool_cache(providers) -> None:
    """Сбросить кэш проб, если набор URL пула изменился."""
    global _POOL_URLS
    urls = frozenset(u for u in (_base_url(p) for p in providers or []) if u)
    if urls != _POOL_URLS:
        _ALIVE_CACHE.clear()
        _POOL_URLS = urls


def check(providers) -> dict:
    """Режим по живости local vs остальных (cloud/gemini/…)."""
    _sync_pool_cache(providers)
    local_alive = False
    cloud_alive = False
    for provider in providers or []:
        name = getattr(provider, "name", "") or ""
        alive = _probe(_base_url(provider))
        if name == "local":
            local_alive = local_alive or alive
        else:
            cloud_alive = cloud_alive or alive
    if local_alive and cloud_alive:
        mode = "ok"
    elif local_alive:
        mode = "local_only"
    elif cloud_alive:
        mode = "cloud_only"
    else:
        mode = "none"
    return {"mode": mode, "local": local_alive, "cloud": cloud_alive}


def notice_for(mode: str, track: str = "") -> str:
    """Текст клиенту; пустая строка — штатный маршрут в этом режиме."""
    if mode == "ok" or not mode:
        return ""
    if mode == "none":
        return NONE_NOTICE
    if mode == "local_only" and track == "complex":
        return _LOCAL_ONLY_COMPLEX
    return ""
