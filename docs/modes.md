# Контракт режимов деградации (гибрид)

Режим выбирает `inference.degrade.check()` по живости провайдеров
(`GET /v1/models`, кэш ~20 с). Оркестратор читает режим в начале хода:
`none` → тикет + `NONE_NOTICE`; `local_only` + трек `complex` → ограниченный
ответ без LLM; иначе штатный маршрут (router + пул).

Пул local-first: `LLM_PROVIDER_ORDER=local,cloud,…`, `ROUTING_MODE=prompt`
(выбор по замеру шага 7).

| режим | условие | поведение | обязательные сценарии |
|-------|---------|-----------|------------------------|
| `ok` | local и cloud живы | simple/kb/action → local; complex → cloud (+ anonymizer) | батарея `make gate`; диалоги `10_read_balance`, `20_kb_card_terms`, `40_block_card_ok`, `100_hybrid_route` |
| `local_only` | cloud down (`LLM_CLOUD_BASE_URL` на мёртвый хост / отказ) | всё на local; complex → текст `notice_for(local_only, complex)` | `10_read_balance`, `20_kb_card_terms`, `40_block_card_ok`; complex/`100_hybrid_route` не обязаны зеленеть |
| `cloud_only` | local down (остановить Ollama / port-forward) | всё на cloud, anonymizer обязателен | `10_read_balance`, `100_hybrid_route` (complex); полный gate может быть красным |
| `none` | оба down | тикет оператору, SSE `reply` с `NONE_NOTICE` + номер, **без** `error` | живой чат: любой ход → тикет в `mock/tickets`, в SSE нет `type=error` |

Как включить режим для прогона:

- `local_only` — временно `LLM_CLOUD_BASE_URL=http://127.0.0.1:1/v1` (и gemini выключить из порядка), перезапуск api.
- `cloud_only` — остановить локальный сервер моделей; api с живым cloud.
- `none` — оба канала недоступны (мёртвый cloud URL + остановленная локаль).

Гейт на урезанном наборе может быть красным — это ожидаемо; контракт
режима — строки таблицы выше, не полный зелёный `make gate`.

Проверено демо 2026-12-05 (`runs/logs/step9_demo2.log`, стенд local+DeepSeek):
ok complex→cloud / simple→local; local_only complex→limited notice;
cloud_only → cloud; none → `NONE_NOTICE` + тикет, без SSE `error`.
`python scripts/run_scenarios.py 100_hybrid_route` → 1/1.
