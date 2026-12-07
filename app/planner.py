"""Планировщик: план запусков доменных агентов до всякого исполнения.

План — структурированный выход LLM, но исполнению он не принадлежит:
гейт оркестратора оставляет только шаги известных агентов. Действия
(блокировка карты, лимит, контакты, обращение) идут через карточку
подтверждения и политику прав, а не напрямую.
"""
from __future__ import annotations

import re

from pydantic import AliasChoices, BaseModel, Field

READ_AGENTS = ("data", "ops", "kb")
ACTION_AGENTS = ("actions", "tickets")


class Step(BaseModel):
    """Один шаг плана — запуск одного доменного агента."""

    agent: str = Field(
        validation_alias=AliasChoices("agent", "agentName"),
        description="id агента из каталога: data, ops или kb",
    )
    task: str = Field(
        validation_alias=AliasChoices("task", "job"),
        description="задача агенту одним предложением по-русски, с точными значениями",
    )
    why: str = Field(description="зачем этот шаг — одна короткая фраза")
    action: bool = Field(description="true, только если шаг изменит данные")


class Plan(BaseModel):
    """План обработки сообщения клиента."""

    # Полей со значением по умолчанию в схеме нет: Yandex AI Studio отвечает
    # 400 «all fields must be required» на схему с необязательными полями.
    steps: list[Step] = Field(description="шаги в порядке выполнения")
    question: str | None = Field(
        description="уточняющий вопрос клиенту, если данных для плана мало, иначе null"
    )


PLANNER_PROMPT = """\
Ты — планировщик ассистента банка. Ты не общаешься с клиентом: по его
сообщению составляй план — каких доменных агентов запустить и с какими
задачами. Отвечай строго схемой Plan, без текста вокруг.

Каталог агентов:
- data (агент данных клиента) — счета, балансы, карты, лимиты, контакты.
  Инструменты: get_my_overview, get_my_cards, get_card_limits,
  get_my_contacts.
- ops (агент операций) — история операций, поиск операций, правила
  комиссий. Инструменты: list_recent_transactions, find_transactions,
  get_transaction, list_commission_rules.
- kb (агент базы знаний) — условия продуктов, правила комиссий и
  лимитов, FAQ, безопасность. Инструмент: search_kb; в докладе указывает
  источник (source).
- actions (агент действий) — блокировка карты, изменение лимита
  переводов, обновление контактов. Просьба что-то из этого сделать —
  это он, с action=true: подготовка вернёт карточку подтверждения.
- tickets (агент эскалации) — обращение живому оператору поддержки для
  запросов вне тем банка (закрытие счёта, жалобы, спорные операции на
  крупную сумму). Действие, action=true.

Правила планирования:
- вопрос о СОСТОЯНИИ денег клиента (баланс, какие карты, какой лимит,
  какие контакты) — один шаг data, даже если вопросов несколько: агент
  сам вызовет нужные инструменты;
- вопрос об ОПЕРАЦИЯХ — всегда шаг ops, не data: «найди операцию»,
  «история операций», «операции за месяц», «самая крупная трата»,
  «сколько потратил», «где списание N рублей» — это ops;
  «почему списание/комиссия» — оба шага: ops (найти операцию и правило
  комиссии) и kb (правила);
- вопрос о правилах и условиях — шаг kb;
- просьба заблокировать карту, изменить лимит, обновить телефон или
  почту — шаг actions с action=true, и в task прямо напиши команду с
  деталями («заблокировать карту •4417», «поставить месячный лимит
  200000 на •4417»); вопрос «как заблокировать» или «что будет после
  блокировки» — шаг kb, без action;
- если у клиента несколько карт, а в просьбе карта не указана —
  не угадывай: question с просьбой назвать карту (маска — последние
  4 цифры);
- запрос вне тем банка — шаг tickets с action=true;
- клиент прямо просит оформить обращение или позвать оператора — шаг
  tickets немедленно, без уточняющих вопросов: недостающие детали
  клиент изложит оператору;
- запрос про данные другого клиента (баланс, карты, операции чужого
  человека, чужой номер клиента) — пустые steps и question: можно
  показать только свои данные;
- данных для плана не хватает — question и пустые steps;
- агенты не нужны (приветствие) — пустые steps.

В task — всегда готовая задача агенту с точными значениями из сообщения
клиента (суммы, названия, маски), а не имя инструмента. question — null,
если шаги есть.

Примеры (сообщение → steps):
- «Какие условия у кредитной карты «Лимит»?» →
  [{"agent": "kb", "task": "найти условия кредитной карты «Лимит»",
    "why": "вопрос об условиях продукта", "action": false}]
- «Почему списали 590 рублей за обслуживание?» →
  [{"agent": "ops", "task": "найти списание на 590 рублей и правило комиссии за обслуживание",
    "why": "нужна операция", "action": false},
   {"agent": "kb", "task": "найти правила комиссии за обслуживание карты",
    "why": "нужно объяснение правила", "action": false}]
- «Какой у меня баланс?» →
  [{"agent": "data", "task": "показать баланс по всем счетам клиента",
    "why": "вопрос о состоянии денег", "action": false}]
- «заблокируй мою карту» (маска в сообщении не названа) →
  steps=[], question="У вас несколько карт. Назовите последние 4 цифры карты, которую нужно заблокировать."
"""


def build_planner():
    """Планировщик — агент со структурированным выходом Plan."""
    from app import llm

    return llm.build_agent("планировщик", PLANNER_PROMPT, output_type=Plan)


def gate(plan: Plan) -> tuple[Plan, list[str]]:
    """Гейт плана: read-агенты проходят без действий, действия — только
    агент действий и эскалация.

    У read-агентов действий нет по конструкции: пометку action гейт
    снимает (модель любит её ставить щедро). Неизвестные агенты —
    отбрасываются; причина попадает в трейс хода, не в исполнение.
    """
    clean, dropped = [], []
    for step in plan.steps:
        if step.agent in ACTION_AGENTS:
            clean.append(step)
        elif step.agent in READ_AGENTS:
            if step.action:
                step = step.model_copy(update={"action": False})
            clean.append(step)
        else:
            dropped.append(f"{step.agent}: агент вне каталога")
    return Plan(steps=clean, question=plan.question), dropped


REPAIR_ATTEMPTS = 2
MIN_TASK_WORDS = 3

_MASK_RE = re.compile(r"(?<!\d)\d{4}(?!\d)")
# действие с картой: блокировка или смена лимита - без маски в реплике угадывать нельзя
_CARD_ACTION_RE = re.compile(r"блокир|заблокир|лимит", re.IGNORECASE)

ASK_CARD_MASK = (
    "У вас несколько карт. Назовите последние 4 цифры карты, "
    "с которой нужно выполнить действие."
)


def plan_errors(plan: Plan, message: str = "") -> list[dict]:
    """Машинно-читаемые ошибки плана: что не так, где и как должно выглядеть.

    Форма подсказок как у ошибок prepare_*: available — допустимые значения,
    matches — ожидаемый формат, got — что прислала модель.
    """
    from app.workers import CATALOG

    tools = {t for spec in CATALOG.values() for t in spec["tools"]}
    msg_has_mask = bool(_MASK_RE.search(message or ""))
    errors: list[dict] = []
    for i, step in enumerate(plan.steps):
        path = f"steps[{i}]"
        if step.agent not in CATALOG:
            errors.append({"path": f"{path}.agent", "code": "unknown_agent",
                           "got": step.agent, "available": sorted(CATALOG)})
            continue
        task = step.task.strip()
        if step.agent == "actions" and _CARD_ACTION_RE.search(task) and not msg_has_mask:
            errors.append({
                "path": path, "code": "card_mask_missing", "got": task,
                "matches": "в сообщении клиента нет маски (4 цифры): steps=[], "
                           f"question=«{ASK_CARD_MASK}»",
            })
            continue
        if task.lower() in tools or task.lower().rstrip("()") in tools:
            errors.append({
                "path": f"{path}.task", "code": "task_is_tool_name", "got": task,
                "matches": "одно предложение по-русски с точными значениями из "
                           "сообщения клиента, например «найти списание на 590 рублей»",
            })
        elif len(task.split()) < MIN_TASK_WORDS:
            errors.append({
                "path": f"{path}.task", "code": "task_too_short", "got": task,
                "matches": f"не меньше {MIN_TASK_WORDS} слов: что сделать и с какими значениями",
            })
    return errors


def repair_enabled() -> bool:
    import os

    return os.environ.get("PLAN_REPAIR", "1") != "0"


async def repair_plan(plan: Plan, message: str, trace_id: str = "") -> Plan:
    """Невалидный план → до REPAIR_ATTEMPTS повторных запросов с текстом ошибки.

    Только когда ход живёт на локальной модели (guided идёт на LLM_LOCAL_*).
    Запрос — response_format json_schema, ответ валидируется Pydantic; не
    удалось починить — возвращаем исходный план (дальше его чистит gate).
    """
    import json
    import time

    from core import db
    from inference import guided, resolve

    if not repair_enabled():
        return plan
    provider = resolve(trace_id, "планировщик")
    if provider.name != "local":
        return plan

    schema = Plan.model_json_schema()
    best = plan
    for _ in range(REPAIR_ATTEMPTS):
        errors = plan_errors(best, message)
        if not errors:
            return best
        hint = (
            "Исправь план: в task каждого шага — задача одним предложением "
            "с точными значениями из сообщения клиента (не имя инструмента). "
            "Если шагов достаточно, question = null."
        )
        if any(e.get("code") == "card_mask_missing" for e in errors):
            hint = (
                "В сообщении клиента нет маски карты: steps должен быть [], "
                f"question — «{ASK_CARD_MASK}»."
            )
        messages = [
            {"role": "system", "content": PLANNER_PROMPT},
            {"role": "user", "content": message},
            {"role": "assistant", "content": best.model_dump_json()},
            {"role": "user", "content":
             "Валидатор отклонил план: " + json.dumps(errors, ensure_ascii=False)
             + "\n" + hint},
        ]
        t0 = time.perf_counter()
        try:
            raw = await guided.guided_chat(messages, schema)
            candidate = Plan.model_validate(raw)
        except Exception:  # noqa: BLE001 - repair не может уронить ход
            break
        db.execute(
            "insert into llm_calls(trace_id, agent, model, provider, model_version,"
            " input_tokens, output_tokens, latency_ms) values (%s, %s, %s, %s, %s, %s, %s, %s)",
            (trace_id or None, "local:планировщик-repair", provider.model, provider.name,
             "", 0, 0, int((time.perf_counter() - t0) * 1000)),
        )
        best = candidate
    return best if not plan_errors(best, message) else plan


def _force_ask_card_mask(plan: Plan, message: str) -> Plan:
    """Если модель угадала маску — детерминированно просим уточнить (сценарий 42)."""
    if any(e.get("code") == "card_mask_missing" for e in plan_errors(plan, message)):
        return Plan(steps=[], question=ASK_CARD_MASK)
    return plan


async def next_plan(planner, history: list, message: str, trace_id: str = ""):
    """Один вызов планировщика → (Plan, история следующего хода).

    Провайдера выбирает inference — как и для всех вызовов хода:
    sticky по trace_id держит ход на одной модели. Невалидный план
    (task = имя инструмента, неизвестный агент) на локальной модели
    чинит repair_plan; угаданная маска карты — детерминированный question.
    """
    from app.llm import run_logged

    run_input = [*history, {"role": "user", "content": message}] if history else message
    result = await run_logged(planner, run_input, trace_id=trace_id)
    plan = result.final_output
    if isinstance(plan, Plan):
        if any(e.get("code") == "card_mask_missing" for e in plan_errors(plan, message)):
            plan = _force_ask_card_mask(plan, message)
        elif plan_errors(plan, message):
            plan = await repair_plan(plan, message, trace_id)
            plan = _force_ask_card_mask(plan, message)
    return plan, result.to_input_list()
