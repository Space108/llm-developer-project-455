"""Guided decoding: структурированный выход для локальной модели.

guided_chat(messages, schema) → dict
  один вызов локального провайдера с response_format json_schema
  (llama-server, LM Studio, Ollama, vLLM поддерживают); 400 от сервера
  (стек не понял schema) → фолбэк «просто верни JSON» с parse-проверкой.
  Конфиг — LLM_LOCAL_BASE_URL / LLM_LOCAL_MODEL / LLM_LOCAL_API_KEY /
  LLM_LOCAL_STACK; стек: явное значение или авто-детект по порту
  (11434 → ollama, 1234 → lmstudio, 8000 → vllm, прочее → llama.cpp).

_client_config() → (base_url, api_key, stack) из LLM_LOCAL_*.
_loads(content) → dict: снимает забор ```json и <think>, бросает
  ValueError на ответе, который не разбирается как JSON-объект.

Сетевая ошибка (мёртвый порт, таймаут) НЕ ловится — поднимается
честно: фолбэк «просим JSON» нужен только когда стек не понял schema.

Проверка: python tests/smoke.py 8.
"""
from __future__ import annotations

import json
import os
import re
from urllib.parse import urlparse

CONNECT_TIMEOUT_SEC = 5.0
REQUEST_TIMEOUT_SEC = 180.0

_PORT_STACK = {11434: "ollama", 1234: "lmstudio", 8000: "vllm"}
_STACK_ALIASES = {
    "llama.cpp": "llama.cpp", "llamacpp": "llama.cpp", "llama-cpp": "llama.cpp",
    "llama-server": "llama.cpp", "llama_server": "llama.cpp",
    "ollama": "ollama", "lmstudio": "lmstudio", "lm-studio": "lmstudio", "vllm": "vllm",
}


def _detect_stack(base_url: str) -> str:
    port = urlparse(base_url).port
    return _PORT_STACK.get(port or 0, "llama.cpp")


def _client_config() -> tuple[str, str, str]:
    """(base_url, api_key, stack) из LLM_LOCAL_*; env читается на каждый вызов."""
    from core import config  # noqa: F401 - подгружает .env (load_dotenv не перетирает уже заданное)

    base_url = os.environ.get("LLM_LOCAL_BASE_URL", "").strip()
    if not base_url:
        raise RuntimeError("LLM_LOCAL_BASE_URL не задан — guided идёт только на локальный стек")
    api_key = os.environ.get("LLM_LOCAL_API_KEY", "").strip() or "none"
    explicit = os.environ.get("LLM_LOCAL_STACK", "").strip().lower()
    stack = _STACK_ALIASES.get(explicit) or (explicit if explicit else _detect_stack(base_url))
    return base_url, api_key, stack


_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S | re.I)
_THINK = re.compile(r"<think>.*?</think>", re.S | re.I)


def _first_object(text: str) -> str | None:
    """Первый сбалансированный {...} в тексте (строки с экранированием учтены)."""
    start = text.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return text[start:i + 1]
        start = text.find("{", start + 1)
    return None


def _loads(content: str) -> dict:
    """Ответ модели → dict. Забор ```json и <think> снимаются; не JSON-объект → ValueError."""
    text = _THINK.sub("", content or "").strip()
    fenced = _FENCE.search(text)
    candidates = [fenced.group(1).strip()] if fenced else []
    candidates.append(text)
    obj = _first_object(text)
    if obj:
        candidates.append(obj)
    for cand in candidates:
        try:
            value = json.loads(cand)
        except (TypeError, ValueError):
            continue
        if isinstance(value, dict):
            return value
    raise ValueError(f"ответ модели не JSON-объект: {text[:80]!r}")


def _inline_refs(schema: dict) -> dict:
    """Раскрыть $ref/$defs: часть стеков строит грамматику без поддержки ссылок."""
    defs = schema.get("$defs") or schema.get("definitions") or {}

    def walk(node, depth=0):
        if depth > 12:
            return node
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str) and ref.split("/")[-1] in defs:
                merged = {**walk(defs[ref.split("/")[-1]], depth + 1),
                          **{k: v for k, v in node.items() if k != "$ref"}}
                return merged
            return {k: walk(v, depth + 1) for k, v in node.items()
                    if k not in ("$defs", "definitions")}
        if isinstance(node, list):
            return [walk(v, depth + 1) for v in node]
        return node

    return walk(schema)


def _check_required(data: dict, schema: dict) -> None:
    missing = [k for k in (schema.get("required") or []) if k not in data]
    if missing:
        raise ValueError(f"в ответе нет обязательных полей: {missing}")


def _make_client(base_url: str, api_key: str):
    import httpx
    from openai import AsyncOpenAI

    return AsyncOpenAI(
        base_url=base_url, api_key=api_key, max_retries=0,
        http_client=httpx.AsyncClient(
            trust_env=False,
            timeout=httpx.Timeout(REQUEST_TIMEOUT_SEC, connect=CONNECT_TIMEOUT_SEC)),
    )


def _temperature() -> float:
    try:
        return float(os.environ.get("LLM_TEMPERATURE", "0.1"))
    except ValueError:
        return 0.1


async def reset_ollama_runner() -> bool:
    """Самолечение: выгрузить модель из Ollama (keep_alive=0) — раннер стартует чистым.

    Нужно при залипшем раннере (Ollama 0.40.x: «empty grammar stack» на json_schema
    после нештатного завершения запроса — дальше 500 на всё, пока раннер не сброшен).
    Только стек ollama; выключается LLM_OLLAMA_SELFHEAL=0. True — сброс отправлен.
    """
    import sys

    import httpx

    if os.environ.get("LLM_OLLAMA_SELFHEAL", "1") == "0":
        return False
    try:
        base_url, _, stack = _client_config()
    except RuntimeError:
        return False
    model = os.environ.get("LLM_LOCAL_MODEL", "").strip()
    if stack != "ollama" or not model:
        return False
    root = base_url.rstrip("/")
    if root.endswith("/v1"):
        root = root[:-3]
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=30) as client:
            r = await client.post(f"{root}/api/generate", json={"model": model, "keep_alive": 0})
        ok = r.status_code == 200
    except Exception:  # noqa: BLE001 - самолечение не должно ронять ход
        ok = False
    print(f"[guided] сброс раннера Ollama ({model}): {'ok' if ok else 'не удался'}", file=sys.stderr)
    return ok


async def guided_chat(messages: list[dict], schema: dict) -> dict:
    """guided-вызов с самолечением: 5xx локального Ollama → сброс раннера и один повтор."""
    from openai import APIStatusError

    try:
        return await _guided_chat_once(messages, schema)
    except APIStatusError as exc:
        if exc.status_code < 500 or not await reset_ollama_runner():
            raise
    return await _guided_chat_once(messages, schema)


async def _guided_chat_once(messages: list[dict], schema: dict) -> dict:
    """Один вызов локального провайдера → dict по schema.

    Путь 1: response_format json_schema. 400 (стек не понял schema) или
    ответ, который не разбирается, → путь 2: «верни только JSON» в
    system + parse-проверка. Сетевые ошибки поднимаются как есть.
    """
    from openai import BadRequestError

    base_url, api_key, stack = _client_config()
    model = os.environ.get("LLM_LOCAL_MODEL", "").strip()
    if not model:
        raise RuntimeError("LLM_LOCAL_MODEL не задан")
    flat = _inline_refs(schema)
    client = _make_client(base_url, api_key)
    try:
        try:
            resp = await client.chat.completions.create(
                model=model, messages=messages, temperature=_temperature(),
                response_format={"type": "json_schema",
                                 "json_schema": {"name": "output", "schema": flat}},
            )
            data = _loads(resp.choices[0].message.content or "")
            _check_required(data, flat)
            return data
        except (BadRequestError, ValueError):
            pass  # стек не понял json_schema / вернул не-JSON → просим JSON текстом

        ask = {"role": "system", "content":
               "Ответь ТОЛЬКО одним JSON-объектом по схеме, без текста вокруг и без ```.\n"
               "Схема: " + json.dumps(flat, ensure_ascii=False)}
        resp = await client.chat.completions.create(
            model=model, messages=[ask, *messages], temperature=_temperature())
        data = _loads(resp.choices[0].message.content or "")
        _check_required(data, flat)
        return data
    finally:
        await client.close()
