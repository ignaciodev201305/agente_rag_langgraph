"""Tests del benchmark de retrieval: dataset válido, corpus determinista y corrida offline."""

import json
from copy import deepcopy

import pytest

from evals.rag.corpus import CORPUS, build_corpus
from evals.rag.run_eval import load_dataset, main, run_eval, validate_dataset

CATEGORIES = {"codigos", "parafrasis", "excepciones", "comparaciones", "sin_respuesta"}


def _recalls(report: dict) -> dict:
    """Recalls por categoría, sin latencias (que varían entre corridas)."""
    return {
        name: (block["questions"], block["recall_at_6"], block["recall_at_20"])
        for name, block in report["categories"].items()
    }


def test_dataset_respects_the_pilot_design():
    dataset = load_dataset()
    validate_dataset(dataset)
    assert len(dataset["questions"]) == 30
    for category in CATEGORIES:
        assert sum(1 for case in dataset["questions"] if case["category"] == category) == 6
    assert sum(1 for case in dataset["questions"] if not case["answerable"]) == 6


def test_validate_dataset_rejects_a_stale_label():
    dataset = deepcopy(load_dataset())
    dataset["questions"][0]["expected_evidence"][0]["contains"] = "SKU-9999 inexistente"
    with pytest.raises(ValueError, match="no está en"):
        validate_dataset(dataset)


def test_validate_dataset_rejects_a_wrong_version():
    dataset = deepcopy(load_dataset())
    dataset["questions"][0]["expected_evidence"][0]["version"] = "vigente_2025"
    with pytest.raises(ValueError, match="versión"):
        validate_dataset(dataset)


def test_corpus_is_byte_identical_between_builds(tmp_path):
    first = build_corpus(tmp_path / "uno")
    second = build_corpus(tmp_path / "dos")
    assert set(first) == set(second) == {document.source for document in CORPUS}
    for source, path in first.items():
        assert path.read_bytes() == second[source].read_bytes()


async def test_offline_run_reports_metrics_per_category_and_is_reproducible():
    report = await run_eval("offline")
    json.dumps(report)  # el runner lo escribe, así que debe ser serializable

    assert report["corpus"]["chunks"] > 20
    assert set(report["categories"]) == CATEGORIES
    assert report["answerable"]["questions"] == 24
    assert report["unanswerable"]["questions"] == 6
    for category in CATEGORIES - {"sin_respuesta"}:
        block = report["categories"][category]
        assert block["questions"] == 6
        assert block["recall_at_6"] is not None
        assert block["recall_at_20"] is not None
    assert report["categories"]["sin_respuesta"]["questions"] == 0
    assert report["decision"][0].startswith("modo offline")

    again = await run_eval("offline")
    assert _recalls(again) == _recalls(report)
    assert [
        (row["id"], row["recall_at_6"], row["recall_at_20"]) for row in again["questions"]
    ] == [(row["id"], row["recall_at_6"], row["recall_at_20"]) for row in report["questions"]]


def test_cli_writes_the_report(tmp_path, capsys):
    target = tmp_path / "reporte.json"
    assert main(["--mode", "offline", "--report", str(target), "--limit", "6"]) == 0

    report = json.loads(target.read_text(encoding="utf-8"))
    assert report["dataset"]["questions"] == 6
    assert report["corpus"]["chunks"] > 20
    assert report["categories"]["codigos"]["questions"] == 6
    printed = capsys.readouterr().out
    assert "Recall@20" in printed
    assert "Reporte guardado en" in printed
