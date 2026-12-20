# Retrieval Evaluation Benchmark

Quality pilot for document retrieval. Measures **what evidence reaches** the agent before deciding whether to invest in hybrid search, reranking, or window retrieval. It does not evaluate answer writing or chat model accuracy.

## Usage

From the repository root:

```bash
# Harness validation: deterministic embeddings, no network or cost (runs in CI)
python -m evals.rag.run_eval --mode offline

# Real baseline using the configured OpenRouter embedding model
python -m evals.rag.run_eval --mode real --report evals/rag/reports/real.json
```

The runner prints the per-category table and writes the JSON report (default `evals/rag/reports/<mode>.json`). Options: `--limit N` for a smoke run, `--embedding-usd-per-m` to estimate embedding cost.

Offline mode is deterministic: re-running yields identical recalls (only latency and `generated_at` change). This is the mode used by `tests/test_evals_rag.py`.

## Layout

| File | Role |
|---|---|
| `corpus.py` | Generates the synthetic corpus on the fly (PDF and DOCX), byte-for-byte deterministic. |
| `dataset.json` | 30 questions with expected evidence, 6 per category. |
| `run_eval.py` | CLI runner: indexes the corpus, measures metrics, and writes the report. |
| `reports/` | JSON reports for comparing retrieval variants. |

The corpus consists of 6 files and **29 passages** (chunks with the current chunker):

| File | Version | Passages | Role in pilot |
|---|---|---|---|
| `contrato_servicio.pdf` | `vigente_2026` | 9 | Rules, deadlines, and exceptions spread across pages. |
| `anexo_precios.docx` | `vigente_2026` | 1 | SKUs, amounts, and delivery lead times. |
| `propuesta_alternativa.pdf` | `propuesta_delta_2026` | 6 | Similar version with different figures (near distractor). |
| `politica_garantia.docx` | `vigente_2026` | 2 | Rule in the first chunk and exclusions in the second. |
| `ficha_tecnica.pdf` | `ficha_rev3` | 6 | Specifications and calibration exception on another page. |
| `acta_reunion.pdf` | `acta_2026_03` | 5 | Agreements only understood by cross-referencing another source. |

Dataset labels do not rely on chunk indices: each expected piece of evidence is `(source, version, contains)`. Labels survive changes to `chunker.py`; if the text is missing from the source or the version does not match the corpus manifest, `validate_dataset` fails before indexing.

All corpus text is intentionally ASCII: the PDF generator writes one line per page in Helvetica so extracted text matches labels verbatim.

## Metrics

| Metric | Definition |
|---|---|
| **Strict Recall@6** | Answerable question where **all** expected passages appear in `DocumentStore.search` top 6 (same as `buscar_documentos`). |
| **Recall@20** | Same over the 20 pre-MMR candidates (`DocumentStore.candidates`). Separates retrieval failures from selection failures. |
| Latency | Mean per-question latency of top-6 plus candidate search, in ms. |
| Cost | Embedding calls and characters sent, with estimated cost when price is provided. |
| Unanswerable | Out-of-corpus questions: compares minimum distance against the median of answerable questions (proxy until an agent is evaluated). |

## Measured Baseline (Offline Mode)

Without OpenRouter credentials in the environment, the available baseline is offline mode (`reports/baseline_offline.json`, 30 questions over 29 passages):

| Category | Questions | Recall@6 | Recall@20 | Mean Latency |
|---|---|---|---|---|
| `codigos` | 6 | 17% | 50% | 3.3 ms |
| `parafrasis` | 6 | 17% | 83% | 3.2 ms |
| `excepciones` | 6 | 0% | 17% | 3.3 ms |
| `comparaciones` | 6 | 0% | 67% | 3.4 ms |
| All answerable | 24 | 8% | 54% | 3.3 ms |
| Unanswerable | 6 | — | — | 3 of 6 above threshold (proxy) |

**How to read this baseline.** Offline embeddings are deterministic and non-semantic, so ranking is essentially random. The measured values match expected random chance for 29 passages and 24 answerable questions (~12% Recall@6 and ~57% Recall@20). This confirms the harness works as intended, but **cannot be used to decide** between hybrid search, reranking, or window retrieval.

The actionable baseline is real mode, which requires `OPENROUTER_API_KEY` (plus `TAVILY_API_KEY` and `API_KEY` required by `Settings`).

## Decision Rule

Applied to the real-mode report with `PASS_THRESHOLD = 0.9` per category:

| Measured Signal | Experiment to Try |
|---|---|
| `codigos` fails **Recall@20** | Hybrid search: parallel lexical index (FTS5/BM25) + RRF fusion. |
| `codigos` passes Recall@20 and fails **Recall@6** | Reranking over the same 20 candidates. |
| `excepciones` fails Recall@6 | Window retrieval: expand selected passages with neighboring text from the same version. |
| `comparaciones` fails Recall@6 | Source-balanced retrieval, reserving slots per file. |
| Nothing fails threshold | No evidence to change retrieval: review prompting and citations instead. |

## Comparing Variants

1. Index the same corpus with the same embedding model.
2. Save the report under a different name (`--report evals/rag/reports/<variant>.json`) and compare `categories`, `answerable`, and `questions[].missing_at_6` / `missing_at_20`.
3. Before accepting an improvement, add new held-out questions not used to pick the variant. Keep these 30 as a fixed baseline reference.
