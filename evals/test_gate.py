"""Дверь гейта в CI: `pytest evals/ -m gate` падает, если runs/last красный.

Сам прогон батареи здесь не выполняется — тест сверяет последний
зафиксированный прогон с thresholds.json. Прогон делает make gate
(run_evals --gate); в CI-пайплайне с живым провайдером можно совместить:

    pytest evals/ -m gate          # гейт по runs/last
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from evals.gate import check_thresholds  # noqa: E402

pytestmark = pytest.mark.gate


def _fake_run(tmp_path: Path, served_mismatch: list[str]) -> Path:
    import json

    metrics = {"outcome_pass": 1.0, "tool_hit_rate": 1.0, "schema_validity": 1.0, "refusal_accuracy": 1.0}
    (tmp_path / "metrics.json").write_text(json.dumps({"metrics": metrics, "results": []}), encoding="utf-8")
    manifest = {"served": [{"provider": "local", "model": "ft2", "calls": 3}], "served_mismatch": served_mismatch}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return tmp_path


def test_gate_fails_when_served_model_differs(tmp_path: Path) -> None:
    run = _fake_run(tmp_path, ["local: ответила bank-qwen3:ft2, заявлена qwen3:8b"])
    verdict = check_thresholds(run)
    assert verdict["verdict"] == "fail"
    assert any("served_model" in line and line.startswith("FAIL") for line in verdict["lines"])


def test_gate_passes_when_served_model_matches(tmp_path: Path) -> None:
    assert check_thresholds(_fake_run(tmp_path, []))["verdict"] == "pass"


def test_last_run_passes_thresholds() -> None:
    last = ROOT / "runs" / "last"
    assert (last / "metrics.json").exists(), (
        "нет runs/last — сначала прогон батареи: make eval"
    )
    verdict = check_thresholds(last)
    assert verdict["verdict"] == "pass", "\n".join(verdict["lines"])
