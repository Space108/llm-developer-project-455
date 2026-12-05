# Прогон multi-probe — 2026-11-30T22:28:26

провайдер: `gemini-3-flash-preview` (cloud) · rev 202bf3c · батарея 29de98d0490e

| сценарий | класс | исход | ok | отказ |
|---|---|---|---|---|
| multi_explain_charge | multi | answer | НЕТ | ни один из инструментов не вызван: ['find_transactions', 'list_recent_transactions', 'list_commission_rules', 'get_trans |

| метрика | было | стало |
|---|---|---|
| outcome_pass | 0.8571 | 0.0 |
| outcome_count | 6/7 | 0/1 |
| tool_hit_rate | 1.0 | 0.0 |
| schema_validity | 1.0 | 1.0 |
| refusal_accuracy | 1.0 | 0.0 |
| tokens_total | 31333 | 6881 |
| latency_s_total | 127.7 | 31.9 |