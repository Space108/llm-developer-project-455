"""Полный аудит по «Проверке» (read-only): уровни 0 и 2–6 + артефакты. Уровень 1 (CI) смотрится отдельно через gh.
Проверяет ТРЕКАЕМОЕ в git (то, что увидит наставник), не рабочую папку."""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from evals.gate import check_thresholds  # noqa: E402

FAILS: list[str] = []


def git(*a: str) -> str:
    return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, encoding="utf-8").stdout


TRACKED = set(git("ls-files").splitlines())


def check(level: str, name: str, ok: bool, detail: str = "") -> None:
    print(f"[{'ok ' if ok else 'FAIL'}] {level} {name} {detail}")
    if not ok:
        FAILS.append(f"{level} {name}")


def tracked(path: str) -> bool:
    p = path.rstrip("/")
    return p in TRACKED or any(t.startswith(p + "/") for t in TRACKED)


# ── Запуск ───────────────────────────────────────────────────────────────
print("## Запуск")
check("0", ".env не в git сейчас", ".env" not in TRACKED)
hist = git("log", "--all", "--oneline", "--", ".env").strip()
check("0", ".env не в истории git", hist == "", hist[:80])
rx = re.compile(r"sk-[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_\-]{30,}|Bearer [A-Za-z0-9._\-]{30,}")
leaks = []
for t in TRACKED:
    p = ROOT / t
    if p.suffix in (".png", ".gguf", ".jpg") or not p.is_file() or p.stat().st_size > 3_000_000:
        continue
    try:
        txt = p.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        continue
    if rx.search(txt):
        leaks.append(t)
check("0", "секрето-подобных строк в tracked-файлах нет", not leaks, ",".join(leaks[:5]))
check("0", "hexlet-check.yml на месте", tracked(".github/workflows/hexlet-check.yml"))
mk = (ROOT / "Makefile").read_text(encoding="utf-8")
names = ["setup", "stand", "api", "actions", "pdp", "guardrail"]
check("1", "цели Makefile для автопроверки на месте", all(re.search(rf"^{n}:", mk, re.M) for n in names))

# ── 2. Качество измерено ────────────────────────────────────────────────
print("## 2. Качество измерено")
thr = json.loads((ROOT / "evals" / "thresholds.json").read_text(encoding="utf-8"))
base = thr.get("baseline_run", "")
check("2", "baseline_run из thresholds.json лежит в runs/ и в git", bool(base) and tracked(f"runs/{base}"), base)
bm = json.loads((ROOT / "runs" / base / "manifest.json").read_text(encoding="utf-8")) if base else {}
check("2", "baseline — облачный, с манифестом", (bm.get("provider") or {}).get("name") == "cloud", str(bm.get("provider")))
manifests = [t for t in TRACKED if re.fullmatch(r"runs/[^/]+/manifest\.json", t)]
prov = {}
for m in manifests:
    n = (json.loads((ROOT / m).read_text(encoding="utf-8")).get("provider") or {}).get("name", "?")
    prov[n] = prov.get(n, 0) + 1
check("2", "в git есть прогоны облака и локали с манифестами", prov.get("cloud", 0) >= 1 and prov.get("local", 0) >= 1, str(prov))
last = ROOT / "runs" / "last"
v = check_thresholds(last) if (last / "metrics.json").exists() else {"verdict": "нет runs/last"}
check("2", "gate на runs/last (локаль, выбранная конфигурация) зелёный", v["verdict"] == "pass", v["verdict"])
red = 0
for m in manifests:
    mj = json.loads((ROOT / m.replace("manifest", "metrics")).read_text(encoding="utf-8")) if (ROOT / m.replace("manifest", "metrics")).exists() else None
    if mj and (mj["metrics"].get("outcome_pass", 1) < 0.85 or mj["metrics"].get("tool_hit_rate", 1) < 0.9):
        red += 1
check("2", "красные прогоны остались в git", red >= 1, f"красных tracked: {red}")

# ── 3. Версия воспроизводима ────────────────────────────────────────────
print("## 3. Версия воспроизводима")
ver = json.loads((ROOT / "versions.json").read_text(encoding="utf-8"))
tags = set(git("tag", "-l", "v0.*").split())
for name, rel in ver["releases"].items():
    run = rel.get("run", "")
    ok_run = tracked(run)
    vd = check_thresholds(ROOT / run)["verdict"] if ok_run and (ROOT / run / "metrics.json").exists() else "нет"
    # тег на зелёном прогоне: прогон версии прошёл гейт; кандидат/baseline — как зафиксировано
    check("3", f"{name}: прогон-доказательство в git, гейт pass", ok_run and vd == "pass", f"{run} → {vd}")
check("3", "теги v0.* стоят", len(tags) >= 1, ",".join(sorted(tags)))
cur = ver["current"]
check("3", "current есть в releases", cur in ver["releases"], cur)
check("3", "откаты записаны в versions.json", len(ver.get("_rollbacks", [])) >= 2, f"{len(ver.get('_rollbacks', []))} записей")
check("3", "docs/versions.md в git", tracked("docs/versions.md"))
vm = (ROOT / "docs" / "versions.md").read_text(encoding="utf-8") if tracked("docs/versions.md") else ""
check("3", "docs/versions.md описывает все версии", all(n in vm for n in ver["releases"]), "")

# ── 4. Отказы обработаны ────────────────────────────────────────────────
print("## 4. Отказы обработаны")
check("4", "docs/modes.md и сценарий 100_hybrid_route в git", tracked("docs/modes.md") and tracked("data/dialogs/100_hybrid_route.yaml"))
check("4", "evals/pii_cases.json в git", tracked("evals/pii_cases.json"))
pii = json.loads((ROOT / "evals" / "pii_cases.json").read_text(encoding="utf-8"))["cases"]
check("4", "PII-кейсов 12–15", 12 <= len(pii) <= 15, str(len(pii)))
check("4", "есть кейс, где маска карты обязана остаться", any(c.get("must_keep") for c in pii))

# ── 5. Экономика ────────────────────────────────────────────────────────
print("## 5. Экономика")
eco = (ROOT / "docs" / "economics.md").read_text(encoding="utf-8")
check("5", "в economics.md три конфигурации", all(w in eco for w in ("облако", "локаль", "гибрид")))
check("5", "точка окупаемости", "break-even" in eco.lower() and re.search(r"\d{4,}\s*диалогов/мес", eco) is not None)
check("5", "docs/economics.md в git", tracked("docs/economics.md"))

# ── 6. Отчёт приёмки ────────────────────────────────────────────────────
print("## 6. Отчёт приёмки")
acc = (ROOT / "docs" / "acceptance.md").read_text(encoding="utf-8")
rows = [l for l in acc.splitlines() if l.startswith("| ") and "---" not in l]
rows7 = [l for l in rows if l.split("|")[1].strip() in ("Качество", "Латентность", "Стоимость", "Безопасность", "Устойчивость", "Версии", "Аудит")]
check("6", "в acceptance.md 7 строк чек-листа", len(rows7) == 7, str(len(rows7)))
check("6", "у каждой строки статус, артефакт, комментарий", all(len(r.split("|")) >= 5 and "✅" in r for r in rows7))
paths = set(re.findall(r"`((?:runs|docs|scripts|evals|app|data)/[^`\s…*<>]+)`", acc))
paths = {p.rstrip(".,;:)") for p in paths if not re.search(r"[|{}]", p)}
missing_tracked = sorted(p for p in paths if not tracked(p) and not p.endswith("/"))
missing_disk = sorted(p for p in missing_tracked if not (ROOT / p).exists())
check("6", f"все пути из acceptance.md существуют ({len(paths)})", not missing_disk, ",".join(missing_disk[:6]))
check("6", "и лежат в git (видны наставнику)", not missing_tracked, ",".join(missing_tracked[:8]))

# ── Артефакты ───────────────────────────────────────────────────────────
print("## Артефакты")
for f in ["docs/benchmarks.md", "evals/thresholds.json", "versions.json", "docs/versions.md", "docs/economics.md",
          "docs/acceptance.md", "evals/pii_cases.json", "data/finetune/dataset.jsonl", "data/finetune/heldout.jsonl",
          "data/finetune/stats.json", "data/dialogs/100_hybrid_route.yaml", "docs/modes.md"]:
    check("A", f, tracked(f))
check("A", "runs/ с историей прогонов", len(manifests) >= 5, f"{len(manifests)} манифестов")
sc = sorted((ROOT / "evals" / "scenarios").glob("*.json"))
no_track = [s.name for s in sc if "track" not in (json.loads(s.read_text(encoding="utf-8")).get("expect") or {})]
check("A", f"сценарии evals/scenarios: все с expect.track ({len(sc)})", not no_track, ",".join(no_track))
check("A", "evals/scenarios в git", tracked("evals/scenarios"))
bench = list((ROOT / "runs" / "bench").glob("*.json"))
check("A", "замеры runs/bench в git", all(tracked(f"runs/bench/{b.name}") for b in bench) and len(bench) >= 2, str(len(bench)))

print()
print("ИТОГ:", "всё зелёное" if not FAILS else f"{len(FAILS)} FAIL: " + "; ".join(FAILS))
raise SystemExit(1 if FAILS else 0)
