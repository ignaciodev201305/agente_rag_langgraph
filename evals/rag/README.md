# Banco de preguntas para medir el retrieval

Piloto de calidad de la búsqueda documental. Mide **qué evidencia llega** al agente antes de
decidir si conviene invertir en búsqueda híbrida, reranking o window retrieval. No evalúa la
redacción de la respuesta ni la precisión del modelo de chat.

## Comando

Desde la raíz del repo:

```bash
# Validación del arnés: embeddings deterministas, sin red ni costo (lo que corre en CI)
python -m evals.rag.run_eval --mode offline

# Línea base real con el modelo de embeddings configurado en OpenRouter
python -m evals.rag.run_eval --mode real --report evals/rag/reports/real.json
```

El runner imprime la tabla por categoría y guarda el reporte JSON (por defecto
`evals/rag/reports/<modo>.json`). Opciones: `--limit N` para una corrida de humo,
`--embedding-usd-per-m` para estimar el costo de embeddings de la corrida.

El modo offline es determinista: repetir el comando da exactamente los mismos recalls (solo
cambian latencias y `generated_at`). Es el modo que usa `tests/test_evals_rag.py`.

## Qué hay acá

| Archivo | Rol |
|---|---|
| `corpus.py` | Genera el corpus sintético en el momento (PDF y DOCX), determinista byte a byte. |
| `dataset.json` | 30 preguntas con su evidencia esperada, 6 por categoría. |
| `run_eval.py` | Runner CLI: indexa el corpus, mide y escribe el reporte. |
| `reports/` | Reportes JSON para comparar variantes del algoritmo. |

El corpus son 6 archivos y **29 pasajes** (chunks con el chunker actual):

| Archivo | Versión | Pasajes | Rol en el piloto |
|---|---|---|---|
| `contrato_servicio.pdf` | `vigente_2026` | 9 | Reglas, plazos y excepciones repartidas por página. |
| `anexo_precios.docx` | `vigente_2026` | 1 | SKUs, montos y plazos de entrega. |
| `propuesta_alternativa.pdf` | `propuesta_delta_2026` | 6 | Versión parecida con cifras distintas (distractor cercano). |
| `politica_garantia.docx` | `vigente_2026` | 2 | Regla en el primer chunk y exclusiones en el segundo. |
| `ficha_tecnica.pdf` | `ficha_rev3` | 6 | Especificaciones y excepción de calibración en otra página. |
| `acta_reunion.pdf` | `acta_2026_03` | 5 | Acuerdos que solo se entienden cruzando con otra fuente. |

Las etiquetas del dataset no usan índices de chunk: cada evidencia esperada es
`(source, version, contains)`. Así sobreviven a cambios en `chunker.py`; si el texto ya no
está en la fuente o la versión no coincide con el manifiesto del corpus, `validate_dataset`
falla antes de indexar.

Todo el texto del corpus es ASCII a propósito: el generador de PDF escribe una línea por
página con Helvetica, y así el texto extraído coincide exactamente con la etiqueta.

## Métricas

| Métrica | Definición |
|---|---|
| **Recall@6 estricto** | Pregunta respondible donde **todos** los pasajes esperados aparecen en el top 6 de `DocumentStore.search` (lo mismo que recibe `buscar_documentos`). |
| **Recall@20** | Lo mismo sobre los 20 candidatos previos a MMR (`DocumentStore.candidates`). Distingue fallo de recuperación de fallo de selección. |
| Latencia | Media por pregunta de la búsqueda top 6 más la de candidatos, en ms. |
| Costo | Llamadas y caracteres enviados a embeddings, con costo estimado si se pasa el precio. |
| Sin respuesta | Preguntas fuera del corpus: se compara su distancia mínima contra la mediana de las respondibles (proxy hasta poder correr un agente). |

## Línea base medida (modo offline)

Sin credenciales de OpenRouter en el entorno, la línea base disponible es la del modo
offline. Reporte: `reports/baseline_offline.json`, 30 preguntas sobre 29 pasajes:

| Categoría | Preguntas | Recall@6 | Recall@20 | Latencia media |
|---|---|---|---|---|
| `codigos` | 6 | 17 % | 50 % | 3,3 ms |
| `parafrasis` | 6 | 17 % | 83 % | 3,2 ms |
| `excepciones` | 6 | 0 % | 17 % | 3,3 ms |
| `comparaciones` | 6 | 0 % | 67 % | 3,4 ms |
| Todas las respondibles | 24 | 8 % | 54 % | 3,3 ms |
| Sin respuesta | 6 | — | — | 3 de 6 sobre el umbral (proxy) |

La latencia es local (dos búsquedas por pregunta, top 6 y candidatos) y se recalcula en cada
corrida; los recalls no cambian entre corridas offline.

**Cómo leer esta línea base.** Los embeddings offline son deterministas y no tienen semántica:
el orden de resultados es esencialmente azaroso. Los valores medidos coinciden con el nivel de
azar esperable para 29 pasajes y 24 preguntas respondibles (11 con una evidencia y 13 con dos):
~12 % de Recall@6 y ~57 % de Recall@20. Eso confirma que el arnés mide lo que dice medir, pero
**no sirve para decidir** entre búsqueda híbrida, reranking o window retrieval.

La línea base que decide es la del modo real; para obtenerla hace falta `OPENROUTER_API_KEY`
(y `TAVILY_API_KEY`, `API_KEY`, que `Settings` exige al construirse). Mientras no exista, el
reporte marca la decisión como no aplicable en lugar de recomendar un cambio sin evidencia.

## Regla de decisión

Se aplica sobre el reporte del modo real, con `PASS_THRESHOLD = 0.9` por categoría:

| Señal medida | Experimento a probar |
|---|---|
| `codigos` falla **Recall@20** | Búsqueda híbrida: índice léxico (FTS5/BM25) en paralelo y fusión por RRF. |
| `codigos` pasa Recall@20 y falla **Recall@6** | Reranking sobre los mismos 20 candidatos. |
| `excepciones` falla Recall@6 | Window retrieval: ampliar los pasajes elegidos con texto contiguo de la misma versión. |
| `comparaciones` falla Recall@6 | Recuperación balanceada por archivo, reservando lugares por fuente. |
| Nada falla sobre el umbral | No hay evidencia para cambiar el algoritmo: revisar redacción y citas. |

## Al comparar variantes

1. Indexar el mismo corpus con el mismo modelo de embeddings.
2. Guardar el reporte con otro nombre (`--report evals/rag/reports/<variante>.json`) y comparar
   `categories`, `answerable` y `questions[].missing_at_6` / `missing_at_20`.
3. Antes de dar una mejora por buena, agregar preguntas nuevas que no se usaron para elegir la
   variante. Estas 30 quedan como referencia fija de la línea base.
