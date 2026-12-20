"""Benchmark de calidad del retrieval documental: 30 preguntas sobre un corpus de > 20 pasajes.

Uso:
    python -m evals.rag.run_eval --mode offline
    python -m evals.rag.run_eval --mode real --report evals/rag/reports/real.json

El modo offline usa embeddings deterministas (sin red ni costo) y valida el arnés de medición
en CI; sus números no miden calidad semántica. El modo real usa el modelo de embeddings
configurado en OpenRouter y produce la línea base que decide el próximo cambio de búsqueda.

Métricas:
- Recall@6 estricto: todos los pasajes esperados aparecen entre los 6 que devuelve
  `DocumentStore.search` (lo mismo que recibe el agente en `buscar_documentos`).
- Recall@20: los pasajes esperados aparecen entre los 20 candidatos previos a MMR. Si falla,
  el problema es de recuperación; si pasa, el problema es de selección.
- Preguntas sin respuesta: proxy por distancia al candidato más cercano.
"""

import argparse
import asyncio
import json
import re
import statistics
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from langchain_core.documents import Document
from langchain_core.embeddings import DeterministicFakeEmbedding, Embeddings
from pydantic import ValidationError

from evals.rag.corpus import CORPUS, build_corpus
from integrations.models import build_embeddings
from persistence.rag.store import DocumentStore
from settings import Settings

ROOT = Path(__file__).resolve().parents[2]
DATASET_PATH = Path(__file__).with_name("dataset.json")
REPORTS_DIR = Path(__file__).with_name("reports")
THREAD = "eval-rag"
COLLECTION = "eval_rag"
RECALL_K = 6  # DOCS_TOP_K de harness/tools.py: lo que recibe el agente
CANDIDATES_K = 20  # FETCH_K de persistence/rag/store.py: candidatos previos a MMR
PASS_THRESHOLD = 0.9
MIN_PASSAGES = 20
QUESTIONS_PER_CATEGORY = 6
FAKE_EMBEDDING_SIZE = 32


def _normalize(text: str) -> str:
    """Minúsculas y espacios colapsados: tolera los saltos de línea de la extracción de PDF."""
    return re.sub(r"\s+", " ", text).strip().lower()


def _manifests() -> dict[str, str]:
    """Versión de cada documento del corpus, para validar las etiquetas del dataset."""
    return {document.source: document.version for document in CORPUS}


def _document_texts() -> dict[str, str]:
    """Texto normalizado de cada documento tal como lo genera el corpus."""
    return {document.source: _normalize(document.text()) for document in CORPUS}


def load_dataset(path: Path = DATASET_PATH) -> dict[str, Any]:
    """Lee el dataset de preguntas desde el JSON."""
    return json.loads(path.read_text(encoding="utf-8"))


def validate_dataset(dataset: dict[str, Any]) -> None:
    """Falla temprano si el dataset no respeta el diseño del piloto o no coincide con el corpus."""
    categories = list(dataset["categories"])
    questions = dataset["questions"]
    for category in categories:
        count = sum(1 for case in questions if case["category"] == category)
        if count != QUESTIONS_PER_CATEGORY:
            raise ValueError(
                f"La categoría '{category}' tiene {count} preguntas: se esperaban "
                f"{QUESTIONS_PER_CATEGORY}."
            )
    if len({case["id"] for case in questions}) != len(questions):
        raise ValueError("Hay ids de pregunta repetidos.")
    manifests = _manifests()
    texts = _document_texts()
    for case in questions:
        if case["category"] not in categories:
            raise ValueError(f"'{case['id']}' usa una categoría desconocida.")
        evidence = case["expected_evidence"]
        if case["answerable"] != bool(evidence):
            raise ValueError(f"'{case['id']}' mezcla 'answerable' con la evidencia esperada.")
        for item in evidence:
            source = item["source"]
            if source not in manifests:
                raise ValueError(f"'{case['id']}' espera el archivo desconocido '{source}'.")
            if item["version"] != manifests[source]:
                raise ValueError(
                    f"'{case['id']}' espera la versión '{item['version']}' de '{source}', "
                    f"pero el corpus genera '{manifests[source]}'."
                )
            if _normalize(item["contains"]) not in texts[source]:
                raise ValueError(
                    f"'{case['id']}': el texto esperado no está en '{source}': "
                    f"{item['contains']!r}"
                )


class CountingEmbeddings(Embeddings):
    """Envuelve un modelo de embeddings y cuenta llamadas y caracteres enviados."""

    def __init__(self, inner: Embeddings) -> None:
        self._inner = inner
        self.calls = 0
        self.chars = 0

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        self.chars += sum(len(text) for text in texts)
        return self._inner.embed_documents(texts)

    def embed_query(self, text: str) -> list[float]:
        self.calls += 1
        self.chars += len(text)
        return self._inner.embed_query(text)


def build_eval_embeddings(mode: str) -> tuple[Embeddings, str]:
    """Devuelve los embeddings del modo pedido y la etiqueta del modelo para el reporte."""
    if mode == "offline":
        return DeterministicFakeEmbedding(size=FAKE_EMBEDDING_SIZE), "deterministic-fake-32"
    if mode == "real":
        try:
            settings = Settings(_env_file=ROOT / ".env")
        except ValidationError as exc:
            raise SystemExit(
                "El modo real necesita OPENROUTER_API_KEY, TAVILY_API_KEY y API_KEY "
                "en el entorno o en .env."
            ) from exc
        return build_embeddings(settings), settings.embedding_model
    raise ValueError(f"Modo desconocido: {mode}")


def evidence_hits(chunks: list[Document], expected: list[dict[str, Any]]) -> list[bool]:
    """Indica, para cada evidencia esperada, si algún chunk devuelto la contiene."""
    retrieved = [
        (chunk.metadata.get("source"), _normalize(chunk.page_content)) for chunk in chunks
    ]
    hits = []
    for item in expected:
        needle = _normalize(item["contains"])
        hits.append(
            any(source == item["source"] and needle in text for source, text in retrieved)
        )
    return hits


async def _evaluate(store: DocumentStore, case: dict[str, Any]) -> dict[str, Any]:
    """Mide una pregunta: top 6 del agente, 20 candidatos y latencia de ambas búsquedas."""
    started = time.perf_counter()
    top = await store.search(case["question"], k=RECALL_K, collection=COLLECTION, thread_id=THREAD)
    search_ms = (time.perf_counter() - started) * 1000
    started = time.perf_counter()
    candidates = await store.candidates(
        case["question"], k=CANDIDATES_K, collection=COLLECTION, thread_id=THREAD
    )
    candidates_ms = (time.perf_counter() - started) * 1000
    expected = case["expected_evidence"]
    hits = evidence_hits(top, expected)
    hits_wide = evidence_hits([chunk for chunk, _ in candidates], expected)
    missing_6 = [item["contains"] for item, hit in zip(expected, hits, strict=True) if not hit]
    missing_20 = [
        item["contains"] for item, hit in zip(expected, hits_wide, strict=True) if not hit
    ]
    return {
        "id": case["id"],
        "category": case["category"],
        "question": case["question"],
        "answerable": case["answerable"],
        "expected": [f"{item['source']} :: {item['contains']}" for item in expected],
        "recall_at_6": all(hits) if expected else None,
        "recall_at_20": all(hits_wide) if expected else None,
        "missing_at_6": missing_6,
        "missing_at_20": missing_20,
        "latency_ms": round(search_ms + candidates_ms, 1),
        "min_distance": min((distance for _, distance in candidates), default=None),
    }


def _rate(rows: list[dict[str, Any]], key: str) -> float | None:
    """Proporción de filas donde `key` es verdadero, o None si no hay filas."""
    return sum(1 for row in rows if row[key]) / len(rows) if rows else None


def _latency(rows: list[dict[str, Any]]) -> float | None:
    """Latencia media en milisegundos."""
    return round(statistics.fmean([row["latency_ms"] for row in rows]), 1) if rows else None


def summarize(rows: list[dict[str, Any]], categories: list[str]) -> dict[str, dict[str, Any]]:
    """Agrega Recall@6, Recall@20 y latencia por categoría (solo preguntas respondibles)."""
    summary: dict[str, dict[str, Any]] = {}
    for category in categories:
        subset = [row for row in rows if row["answerable"] and row["category"] == category]
        summary[category] = {
            "questions": len(subset),
            "recall_at_6": _rate(subset, "recall_at_6"),
            "recall_at_20": _rate(subset, "recall_at_20"),
            "latency_ms_mean": _latency(subset),
        }
    return summary


def summarize_unanswerable(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Proxy de abstención: compara la distancia mínima de las preguntas sin respaldo.

    El umbral es la mediana de la distancia mínima de las preguntas respondibles: con un
    retrieval sano las preguntas fuera del corpus quedan por encima de ese valor.
    """
    open_rows = [row for row in rows if not row["answerable"]]
    answered = [
        row["min_distance"]
        for row in rows
        if row["answerable"] and row["min_distance"] is not None
    ]
    if not open_rows or not answered:
        return {"questions": len(open_rows), "recognized": None, "threshold": None}
    threshold = statistics.median(answered)
    recognized = sum(
        1
        for row in open_rows
        if row["min_distance"] is not None and row["min_distance"] > threshold
    )
    return {
        "questions": len(open_rows),
        "recognized": recognized,
        "threshold": round(threshold, 4),
        "threshold_basis": "mediana de la distancia mínima de las preguntas respondibles",
        "distances": {row["id"]: row["min_distance"] for row in open_rows},
    }


def decide(categories: dict[str, dict[str, Any]], mode: str) -> list[str]:
    """Traduce los fallos medidos en el siguiente experimento a probar (regla del piloto)."""
    if mode != "real":
        return [
            "modo offline: los embeddings son deterministas, la regla de decisión no aplica",
            "correr --mode real para obtener la línea base que decide el próximo cambio",
        ]

    def failed(name: str, metric: str) -> bool:
        value = (categories.get(name) or {}).get(metric)
        return value is not None and value < PASS_THRESHOLD

    advice: list[str] = []
    if failed("codigos", "recall_at_20"):
        advice.append("codigos: falla Recall@20 -> probar busqueda hibrida (FTS5/BM25 + RRF)")
    elif failed("codigos", "recall_at_6"):
        advice.append("codigos: pasa Recall@20 y falla Recall@6 -> probar reranking")
    if failed("excepciones", "recall_at_6"):
        advice.append("excepciones: falla Recall@6 -> probar window retrieval (contexto vecino)")
    if failed("comparaciones", "recall_at_6"):
        advice.append(
            "comparaciones: falla Recall@6 -> probar recuperacion balanceada por archivo"
        )
    if not advice:
        advice.append(
            "sin fallos sobre el umbral: la evidencia medida no justifica cambiar el algoritmo"
        )
    return advice


async def run_eval(
    mode: str = "offline",
    *,
    price_per_m: float = 0.0,
    limit: int | None = None,
    dataset_path: Path = DATASET_PATH,
) -> dict[str, Any]:
    """Corre el benchmark y devuelve el reporte completo (no lo escribe)."""
    dataset = load_dataset(dataset_path)
    validate_dataset(dataset)
    questions = dataset["questions"][:limit]
    inner, model_label = build_eval_embeddings(mode)
    embeddings = CountingEmbeddings(inner)
    with tempfile.TemporaryDirectory(prefix="rag-eval-") as tmp:
        root = Path(tmp)
        paths = build_corpus(root / "files")
        store = DocumentStore(embeddings, str(root / "chroma"), collection_name=COLLECTION)
        started = time.perf_counter()
        chunks = {
            source: await store.add_file(str(path), source, THREAD)
            for source, path in paths.items()
        }
        index_seconds = time.perf_counter() - started
        total_chunks = sum(chunks.values())
        if total_chunks <= MIN_PASSAGES:
            raise ValueError(
                f"El corpus quedó en {total_chunks} pasajes: el piloto exige más de "
                f"{MIN_PASSAGES} para obligar a descartar distractores."
            )
        rows = [await _evaluate(store, case) for case in questions]

    categories = summarize(rows, dataset["categories"])
    answerable = [row for row in rows if row["answerable"]]
    tokens = embeddings.chars // 4
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "mode": mode,
        "embedding_model": model_label,
        "dataset": {"path": str(dataset_path), "questions": len(questions)},
        "corpus": {
            "documents": len(paths),
            "chunks": sum(chunks.values()),
            "chunks_by_source": chunks,
            "min_passages": MIN_PASSAGES,
        },
        "retrieval": {"recall_k": RECALL_K, "candidates_k": CANDIDATES_K, "thread_id": THREAD},
        "index_seconds": round(index_seconds, 2),
        "categories": categories,
        "answerable": {
            "questions": len(answerable),
            "recall_at_6": _rate(answerable, "recall_at_6"),
            "recall_at_20": _rate(answerable, "recall_at_20"),
            "latency_ms_mean": _latency(answerable),
        },
        "unanswerable": summarize_unanswerable(rows),
        "embeddings": {
            "calls": embeddings.calls,
            "chars": embeddings.chars,
            "estimated_tokens": tokens,
            "price_usd_per_m_tokens": price_per_m,
            "estimated_usd": round(tokens * price_per_m / 1_000_000, 6),
        },
        "decision": decide(categories, mode),
        "questions": rows,
    }


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.0%}"


def _ms(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.0f}"


def format_report(report: dict[str, Any]) -> str:
    """Arma la tabla por categoría y el resumen que se imprime en consola."""
    corpus = report["corpus"]
    lines = [
        f"Modo: {report['mode']} | embeddings: {report['embedding_model']}",
        f"Corpus: {corpus['documents']} archivos, {corpus['chunks']} pasajes "
        f"| indexado en {report['index_seconds']} s",
        "",
        f"{'categoria':<16}{'preg.':>6}{'Recall@6':>10}{'Recall@20':>11}{'latencia ms':>13}",
    ]
    for name, block in report["categories"].items():
        if not block["questions"]:  # sin_respuesta se informa aparte, no tiene recall
            continue
        lines.append(
            f"{name:<16}{block['questions']:>6}{_pct(block['recall_at_6']):>10}"
            f"{_pct(block['recall_at_20']):>11}{_ms(block['latency_ms_mean']):>13}"
        )
    answerable = report["answerable"]
    unanswerable = report["unanswerable"]
    volume = report["embeddings"]
    lines += [
        "",
        f"Respondibles: {answerable['questions']} | Recall@6 estricto "
        f"{_pct(answerable['recall_at_6'])} | Recall@20 {_pct(answerable['recall_at_20'])}",
        f"Sin respuesta: {unanswerable['recognized']}/{unanswerable['questions']} sobre el umbral "
        f"de distancia {unanswerable['threshold']} (proxy)",
        f"Embeddings: {volume['calls']} llamadas, {volume['chars']} caracteres, "
        f"costo estimado USD {volume['estimated_usd']}",
        "",
        "Decisión sugerida:",
    ]
    lines += [f"- {item}" for item in report["decision"]]
    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Argumentos del runner."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--mode",
        choices=("offline", "real"),
        default="offline",
        help="offline: embeddings falsos, sin red ni costo; real: modelo de OpenRouter",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=None,
        help="ruta del JSON de salida (por defecto evals/rag/reports/<modo>.json)",
    )
    parser.add_argument(
        "--limit", type=int, default=None, help="evalúa solo las primeras N preguntas (humo)"
    )
    parser.add_argument(
        "--embedding-usd-per-m",
        type=float,
        default=0.0,
        help="precio de embeddings por 1M de tokens, para estimar el costo de la corrida",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada del runner: corre, imprime la tabla y guarda el reporte."""
    args = parse_args(argv)
    report_path = args.report or REPORTS_DIR / f"{args.mode}.json"
    report = asyncio.run(
        run_eval(args.mode, price_per_m=args.embedding_usd_per_m, limit=args.limit)
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(format_report(report))
    print(f"\nReporte guardado en {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
