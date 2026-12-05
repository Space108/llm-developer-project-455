# Прогон diag-local — 2026-12-01T19:31:59

провайдер: `qwen3:8b` (local) · rev fac13b5 · батарея cc45ffc964df

| сценарий | класс | исход | ok | отказ |
|---|---|---|---|---|
| kb_card_terms | kb | answer | НЕТ | инструмент search_kb не вызван |
| multi_explain_charge | multi | answer | НЕТ | инструмент search_kb не вызван; ни один из инструментов не вызван: ['find_transactions', 'list_recent_transactions', 'li |

| метрика | было | стало |
|---|---|---|
| outcome_pass | 0.7143 | 0.0 |
| outcome_count | 5/7 | 0/2 |
| tool_hit_rate | 0.75 | 0.0 |
| schema_validity | 1.0 | 1.0 |
| refusal_accuracy | 1.0 | 0.0 |
| tokens_total | 28667 | 6204 |
| latency_s_total | 108.9 | 38.2 |