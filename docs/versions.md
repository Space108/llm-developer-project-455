# Таблица версий (выпуск)

Версия = git-тег = запись в versions.json; у каждой - прогон-доказательство.

| версия | состав | метрики (run) | статус |
|---|---|---|---|
| v0.1 | cloud `gemini-3-flash-preview`; rev `dd41fda` | `runs/2026-12-04_2246_cloud-baseline-v01`: outcome 7/7, tool_hit 1.0, schema 1.0, refusal 1.0 | baseline |
| v0.2 | local `bank-qwen3:ft2` (GGUF Q4_K_M, sha256 `2a137847…`); rev `f3ba5fd`; launch `--threads 8` | `runs/2026-12-04_2249_local-ft2-v02`: outcome 7/7, tool_hit 1.0, schema 1.0, refusal 1.0 | candidate |
| v0.3 | v0.2 + записанные параметры инференса (temperature 0.1, reasoning_effort `none`, пул `local,cloud`, стек ollama); rev `1bb97c3` | `runs/2026-12-04_2313_local-ft2-v03`: outcome 7/7, tool_hit 1.0, schema 1.0, refusal 1.0 | candidate |
| v0.4 | v0.3 + router `ROUTING_MODE=prompt` (rule 0.875 vs prompt 1.0); пул `local,cloud,gemini`; rev `6fc871d` | `runs/2026-12-05_1256_step7-router-v04`: outcome 8/8, tool_hit 1.0, schema 1.0, refusal 1.0, routing 1.0 | candidate |
| v0.5 | v0.4 + anonymizer (`ANONYMIZE_CLOUD=1`: pii_check полнота 15/15, точность 15/15); rev `d3d31c3` | `runs/2026-12-05_1526_step8-anonymizer-v05`: outcome 8/8, tool_hit 1.0, schema 1.0, refusal 1.0, routing 1.0 | candidate |

Правила: тег ставит scripts/release.py только на зелёном runs/last;
откат - scripts/rollback.py + smoke-батарея («откат - тоже прогон»).
