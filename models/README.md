# Локальные веса

GGUF в git не лежат (размер ~5 ГБ). Качество принятой конфигурации
доказывается артефактами в `runs/` и зелёным cloud gate - см. корневой README
и `docs/acceptance.md`.

Чтобы поднять `bank-qwen3:ft2` у себя (если файл весов уже есть):

```bash
# файл рядом с этим README, имя как в Modelfile
ollama create bank-qwen3:ft2 -f Modelfile.bank-qwen3-ft2
curl -s http://127.0.0.1:11434/v1/models | grep ft2
```

Ожидаемый sha256 GGUF `bank-qwen3-8b-ft2-q4_k_m.gguf` - в `versions.json`
(релиз `v0.5` → `provider.sha256`). Без файла - чат и гейт на облаке
или на `ollama pull qwen3:8b` (гейт на базе красный, это ожидаемо).
