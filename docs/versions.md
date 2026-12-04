# Таблица версий (выпуск)

Версия = git-тег = запись в versions.json; у каждой — прогон-доказательство.

| версия | состав | метрики (run) | статус |
|---|---|---|---|
| v0.1 | cloud `gemini-3-flash-preview`; rev `dd41fda` | `runs/2026-12-04_2246_cloud-baseline-v01`: outcome 7/7, tool_hit 1.0, schema 1.0, refusal 1.0 | baseline |
| v0.2 | local `bank-qwen3:ft2` (GGUF Q4_K_M, sha256 `2a137847…`); rev `f3ba5fd`; launch `--threads 8` | `runs/2026-12-04_2249_local-ft2-v02`: outcome 7/7, tool_hit 1.0, schema 1.0, refusal 1.0 | candidate |

Правила: тег ставит scripts/release.py только на зелёном runs/last;
откат — scripts/rollback.py + smoke-батарея («откат — тоже прогон»).
