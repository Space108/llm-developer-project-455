"""PII-анонимизатор: маскирование на транспорте перед облаком.

Контракт (шаг «малые модели»): mask_text(text) → замаскированный текст; mask_messages(...)
  телефоны, почты, полные номера карт, номера счетов, имена клиентов
  (словарь из моков: services.store.clients_all_names()). Маску карты
  из последних четырёх цифр (•4417) не трогайте: по ней инструменты
  действий находят карту. Обёртка облачного
  клиента MaskedAsyncOpenAI(client) — маскирование в
  chat.completions.create, интерфейс как у AsyncOpenAI. Подключается
  в setup_pool() для провайдера cloud при ANONYMIZE_CLOUD != 0;
  ANONYMIZE_LOG=1 печатает замаскированный контекст в лог.
  Точность и полнота — python -m evals.pii_check по evals/pii_cases.json
  (кейсы собираете вы).
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

# Телефон РФ: +7/8, скобки, пробелы, дефисы; компактный +7900… / 8900…
_PHONE_RE = re.compile(
    r"(?:\+7|8)"
    r"(?:[\s\-]?\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}"
    r"|\d{10})",
)

_EMAIL_RE = re.compile(
    r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b",
)

# Российский номер счёта - 20 цифр (пробелы/дефисы между группами допустимы).
_ACCOUNT_RE = re.compile(r"(?<!\d)(?:\d[\s\-]*){19}\d(?!\d)")

# Полный PAN: 13–19 цифр. Маску •4417 / *4417 / 4417 не трогаем -
# короткие 4 цифры в этот паттерн не попадают.
_CARD_RE = re.compile(r"(?<!\d)(?:\d[\s\-]*){12,18}\d(?!\d)")

_NAME_CACHE: list[str] | None = None


def _client_names() -> list[str]:
    """Имена клиентов из моков БД; без стенда — из data/demo.yaml."""
    global _NAME_CACHE
    if _NAME_CACHE is not None:
        return _NAME_CACHE
    names: list[str] = []
    try:
        from services.store import clients_all_names

        names = [n for n in clients_all_names() if n]
    except Exception:
        names = []
    if not names:
        demo = Path(__file__).resolve().parent.parent / "data" / "demo.yaml"
        try:
            import yaml

            data = yaml.safe_load(demo.read_text(encoding="utf-8")) or {}
            names = [c["name"] for c in data.get("clients", []) if c.get("name")]
        except Exception:
            names = ["Анна", "Борис"]
    # длинные сначала - чтобы составные ФИО не резались по короткому имени
    _NAME_CACHE = sorted(set(names), key=len, reverse=True)
    return _NAME_CACHE


def mask_text(text: str) -> str:
    """Замаскировать PII в строке регулярками и словарём имён клиентов."""
    if not text:
        return text
    out = text
    # счёт/карта до телефона: иначе 8… внутри 20 цифр съедается как phone
    out = _EMAIL_RE.sub("[EMAIL]", out)
    out = _ACCOUNT_RE.sub("[ACCOUNT]", out)
    out = _CARD_RE.sub("[CARD]", out)
    out = _PHONE_RE.sub("[PHONE]", out)
    for name in _client_names():
        pattern = re.compile(
            rf"(?<![A-Za-zА-Яа-яЁё]){re.escape(name)}(?![A-Za-zА-Яа-яЁё])",
        )
        out = pattern.sub("[NAME]", out)
    return out


def mask_messages(messages: list[dict]) -> list[dict]:
    """Применить mask_text к content каждого сообщения (строковый content)."""
    masked: list[dict] = []
    for msg in messages:
        item = dict(msg)
        content = item.get("content")
        if isinstance(content, str):
            item["content"] = mask_text(content)
        masked.append(item)
    return masked


class _MaskedCompletions:
    def __init__(self, inner) -> None:
        self._inner = inner

    async def create(self, *args, **kwargs):
        messages = kwargs.get("messages")
        if messages is not None:
            kwargs = {**kwargs, "messages": mask_messages(list(messages))}
            if os.environ.get("ANONYMIZE_LOG", "0") == "1":
                print(
                    f"[anonymizer] masked context: {kwargs['messages']!r}",
                    file=sys.stderr,
                    flush=True,
                )
        return await self._inner.create(*args, **kwargs)

    def __getattr__(self, name: str):
        return getattr(self._inner, name)


class _MaskedChat:
    def __init__(self, inner_chat) -> None:
        self._inner = inner_chat
        self.completions = _MaskedCompletions(inner_chat.completions)

    def __getattr__(self, name: str):
        return getattr(self._inner, name)


class MaskedAsyncOpenAI:
    """Обёртка AsyncOpenAI: маскирует messages в chat.completions.create."""

    def __init__(self, client) -> None:
        self._client = client
        self.chat = _MaskedChat(client.chat)

    def __getattr__(self, name: str):
        return getattr(self._client, name)
