"""Routing-классификатор трека запроса.

Контракт (шаг «малые модели»): classify(message) → simple_read | kb | action | complex
  rule-режим: таблица правил (приоритет action > kb > complex-маркеры;
  simple_read по умолчанию); ROUTING_MODE=off|rule|prompt.
async classify_with_model(message) → трек: промпт-режим на малой модели
  через inference.guided со схемой {track}; ошибка модели → classify().
  Точность — expect.track сценариев батареи (routing_accuracy в прогоне,
  раннер зовёт classify_with_model при ROUTING_MODE=prompt).

Трек → провайдер приклеивает inference.providers.route_turn, его вы
дописываете в том же шаге.
"""
from __future__ import annotations

import re

TRACKS = ("simple_read", "kb", "action", "complex")

# Приоритет: action > complex > kb > simple_read (default).
# complex выше kb: иначе «найди списание + по базе» уезжает в kb по «базе».
# «лимит» сам по себе трек не задаёт - только глагол изменения рядом.
_ACTION_RE = re.compile(
    r"(?:"
    r"заблокир|блокир|"
    r"(?:подним|опуст|измен|смен|постав|увелич|уменьш)\w*.{0,48}?лимит|"
    r"лимит\w*.{0,48}?(?:подним|опуст|измен|смен|постав|увелич|уменьш)|"
    r"(?:обнови|смени|измен)\w*.{0,24}?(?:телефон|почт|email|контакт)"
    r")",
    re.IGNORECASE | re.DOTALL,
)

_COMPLEX_RE = re.compile(
    r"(?:"
    r"найди.{0,60}(?:операц|списан|транзак)|"
    r"объясни.{0,40}(?:за\s+что|почему|комисс)|"
    r"и\s+по\s+базе|"
    r"почему\s+(?:списал|снял|удержали)|"
    r"оспарив|разбер(?:и|ём|ем).{0,30}списан"
    r")",
    re.IGNORECASE | re.DOTALL,
)

_KB_RE = re.compile(
    r"(?:"
    r"услови|тариф|комисси|процентн|ставк|"
    r"как\s+(?:мне\s+)?(?:заблок|блок|смен|измен|подн|опуст|обнов)|"
    r"что\s+будет|"
    r"правил[ао]|faq|стать[яюи]"
    r")",
    re.IGNORECASE,
)

_TRACK_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "track": {"type": "string", "enum": list(TRACKS)},
    },
    "required": ["track"],
    "additionalProperties": False,
}

_PROMPT = (
    "Классифицируй запрос клиента банка в один трек.\n"
    "- simple_read — чтение своих данных (баланс, лимит, карты, счета) без изменений\n"
    "- kb — вопрос про условия, тарифы, правила, порядок действий («как сделать»)\n"
    "- action — просьба изменить: заблокировать карту, сменить лимит, обновить контакты\n"
    "- complex — несколько шагов сразу: найти операцию и объяснить, спор по списанию\n"
    "Вопрос «как заблокировать» — kb (порядок), не action. "
    "Слово «лимит» без глагола изменения — не action.\n"
    'Ответ строго JSON: {"track":"<имя>"}.'
)


def classify(message: str) -> str:
    """Rule-режим: таблица ключевых слов → трек (детерминированный baseline)."""
    text = (message or "").strip()
    if not text:
        return "simple_read"
    if _ACTION_RE.search(text):
        return "action"
    if _COMPLEX_RE.search(text):
        return "complex"
    if _KB_RE.search(text):
        return "kb"
    return "simple_read"


async def classify_with_model(message: str) -> str:
    """Промпт-режим: малая локальная модель + guided schema {track}; сбой → classify()."""
    try:
        from inference.guided import guided_chat

        data = await guided_chat(
            [
                {"role": "system", "content": _PROMPT},
                {"role": "user", "content": (message or "").strip()},
            ],
            _TRACK_SCHEMA,
        )
        track = data.get("track") if isinstance(data, dict) else None
        if track in TRACKS:
            return track
    except Exception:  # noqa: BLE001 - классификация не роняет ход
        pass
    return classify(message)
