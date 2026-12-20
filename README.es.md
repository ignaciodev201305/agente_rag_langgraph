[English](README.md) | Español

# Agente RAG con LangGraph

API FastAPI con un agente que responde preguntas sobre tus PDF y DOCX (RAG con Chroma), busca en la web (Tavily) y genera informes DOCX. Usa LangChain 1.x, LangGraph 1.x y Deep Agents, con modelos vía OpenRouter.

Estado: MVP del backend completo (fases 0–3 y 5): servicios y RAG, agente rápido, modo deep con presupuesto, grafo con export DOCX y la API con SSE y threads. También está el cliente web local en `client/` (fase 7).

## Arquitectura

```
cliente ──HTTP/SSE──▶ FastAPI (auth X-API-Key, CORS, límites de body)
                          │
                          ▼
   START → route ─┬─ mode=fast ─▶ fast_agent ─┬─▶ export_docx (si pidió informe) ─▶ END
                  └─ mode=deep ─▶ deep_agent ─┘
                                     │
              orquestador ── task ──▶ investigador_docs · investigador_web · redactor
                                     │
              tools: buscar_documentos (Chroma) · buscar_web (Tavily) · generar_informe (fast)
              estado: AsyncSqliteSaver (checkpoints) · presupuesto: BudgetMiddleware
```

| Componente | Módulo | Función |
|---|---|---|
| Montaje | `bootstrap.py` | Ciclo de vida de recursos, modelos y grafo |
| Servicios | `services/` | Preparación del chat, tope diario y registro de consumo |
| Persistencia | `persistence/` | Checkpoints, índice de threads, RAG y archivos DOCX |
| API | `api/` | Chat por SSE o JSON, threads, documentos y descarga de DOCX |
| Grafo | `harness/graph.py` | `route` → agente → `export_docx`; checkpointer SQLite |
| Agente rápido | `harness/agents/fast.py` | `create_agent` con resumen, fallback y límite de tools |
| Agente deep | `harness/agents/deep.py` | Orquestador Deep Agents con tres subagentes |
| Presupuesto | `harness/agents/budget.py` | Topes de tokens, búsquedas, tool calls y USD; `usage` y `truncated` |
| RAG | `persistence/rag/` | Carga PDF/DOCX, chunking y búsqueda en Chroma |
| Tools | `harness/tools.py` | `buscar_documentos` y `buscar_web` |
| Export | `persistence/docx_export.py` | `DocumentModel` → `.docx` con id y TTL |
| Modelos | `integrations/models.py` | Chat models y embeddings vía OpenRouter, whitelist y costos |
| Prompts | `harness/prompts/*.md` | System prompts en español |

## Requisitos

- Python 3.13

## Instalación

```powershell
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
copy .env.example .env   # completar las claves
```

## Cómo correr

```powershell
.venv\Scripts\python -m uvicorn api.main:app --reload
```

`GET /health` responde `{"status": "ok"}` sin autenticación.

## Tests y lint

```powershell
.venv\Scripts\python -m pytest
.venv\Scripts\python -m ruff check .
```

Los tests marcados `live` (con red real, cuestan plata) se saltean por defecto. El contrato de modelos (tool calling y salida estructurada para cada modelo de la whitelist) se corre a mano con `.venv\Scripts\python -m pytest -m live`.

## Modelos (OpenRouter)

Precios por 1M de tokens, verificados el 2026-11-26. Los slugs se configuran con `FAST_MODEL`, `DEEP_MODEL` y `EMBEDDING_MODEL`.

| Rol | Slug | Input | Output |
|---|---|---|---|
| Agente rápido | `anthropic/claude-haiku-5.5` | US$ 0,10 | US$ 0,50 |
| Agente deep | `deepseek/deepseek-v4.1-flash` | US$ 0,0507 | US$ 0,2028 |
| Embeddings | `baai/bge-m3` | US$ 0,01 | - |

## Agente rápido

`harness/agents/fast.py` arma, con `create_agent`, el agente que responde con las tools `buscar_documentos` (RAG sobre los PDF/DOCX adjuntos a la conversación), `buscar_web` (Tavily) y `generar_informe`. Esta última la usa solo si el usuario pide un informe, documento o DOCX: sus argumentos son el `DocumentModel` (validado por el schema), la tool no escribe nada y el grafo lo exporta después en `export_docx`, así que la escritura sigue siendo determinista. Su prompt vive en `harness/prompts/fast.md`. Middleware, en este orden:

- `BudgetMiddleware`: registra tokens, tool calls y costo estimado para reportar `usage`, y corta la corrida con una respuesta parcial si supera `FAST_MAX_USD` (US$ 0,10 por defecto). Va primero para contar también las llamadas del fallback. Las llamadas que otros middleware hacen desde sus hooks (el resumen automático, acá y en deep) las cuenta `ModelUsageCallback`, un callback que llevan todos los chat models; si la llamada ya la registró el middleware, no la suma de nuevo.
- `SummarizationMiddleware`: resume el historial recién al llegar al 85 % de la ventana efectiva (`CONTEXT_WINDOW_TOKENS`, 200.000 por defecto, o sea 170.000 tokens) y conserva textuales los últimos 20 mensajes. El modelo que resume recibe todo el historial viejo (sin el recorte de 4.000 tokens que trae LangChain por defecto) y usa `harness/prompts/summary.md`, que prioriza conservar hechos, cifras, fuentes (archivo y página, o URL), decisiones y preferencias del usuario, pendientes y el contenido de los informes entregados. El modo deep usa el mismo criterio: reemplaza el resumen por defecto de deepagents.
- Selección de modelo (`ModelSelectMiddleware`): si `AgentContext.model_id` (el `model` del request) es un modelo de la whitelist distinto del primario, la llamada usa ese modelo. Va antes del fallback, así que si el elegido falla se reintenta igual.
- Fallback de modelo: si el modelo rápido falla por un error transitorio (conexión, timeout, 429 o 5xx), reintenta con el modelo deep y loguea un warning. Los errores permanentes (401, 403, 404, 400) no lo disparan: fallarían igual con el otro modelo.
- `ToolCallLimitMiddleware`: máximo `FAST_MAX_TOOL_CALLS` (6) tool calls por corrida; las siguientes se bloquean con un mensaje de error y el modelo responde con lo que tenga.
- Prompt dinámico: agrega la fecha actual (UTC, sin hora: así el prompt no cambia entre llamadas del día y aprovecha el cache automático de prefijos) y los documentos adjuntos a la conversación (`AgentContext.available_sources`).

Tope diario: antes de iniciar un turno de chat, SQLite reserva el presupuesto estimado del modo (`FAST_MAX_USD` o `DEEP_MAX_USD`) en el día UTC de admisión. Si el gasto y las reservas dejan saldo insuficiente, `POST /api/chat` responde 429. Al completar un turno, el consumo medido reemplaza la reserva. Si el turno falla o se cancela sin un resultado final, la reserva se mantiene hasta el cambio de día UTC. Este cálculo estima el costo del chat. Los embeddings de las subidas se gestionan aparte.

La conversación es multi-turno: el estado se guarda con `AsyncSqliteSaver` en `CHECKPOINT_PATH` y se retoma con el mismo `thread_id` (`config={"configurable": {"thread_id": ...}}`).

## Modo deep

`harness/agents/deep.py` (único módulo que importa `deepagents`) arma con `create_deep_agent` un orquestador con `TodoListMiddleware` explícito, `StateBackend()` y tres subagentes. El orquestador no tiene tools de búsqueda: solo planifica (`write_todos`), guarda notas en el filesystem virtual y delega con `task`.

| Subagente | Tools | Modelo | Salida |
|---|---|---|---|
| `investigador_docs` | `buscar_documentos` | `FAST_MODEL` | hallazgos con archivo y página |
| `investigador_web` | `buscar_web` | `FAST_MODEL` | hallazgos con URL |
| `redactor` | ninguna | `DEEP_MODEL` | `DocumentModel` (`response_format`); solo si el usuario pidió un informe |
| `general-purpose` | ninguna | `DEEP_MODEL` | respuesta libre; reemplaza al subagente que deepagents agrega por defecto para que también lleve presupuesto |

El orquestador usa `DEEP_MODEL`. No hay settings nuevos: los roles salen de `FAST_MODEL` (investigadores) y `DEEP_MODEL` (orquestador y redactor). Los prompts están en `harness/prompts/` (`deep.md`, `investigador_docs.md`, `investigador_web.md`, `redactor.md`).

El informe no es obligatorio: sin un pedido explícito de informe, el orquestador responde con la investigación completa en el chat. Cuando lo hay, el `DocumentModel` llega al orquestador como JSON en el `ToolMessage` de `task`; `extract_document_model(messages)` lo valida y devuelve `None` (con un warning) si no es válido.

**Presupuesto.** `harness/agents/budget.py` define `RunBudget`, que se activa con `use_budget(...)` y se comparte entre el orquestador y los subagentes mediante una `ContextVar` (los subagentes no heredan el middleware del padre, por eso cada uno lleva su propio `BudgetMiddleware`). Topes por defecto: `DEEP_MAX_TOKENS`, `DEEP_MAX_SEARCHES`, `DEEP_MAX_TOOL_CALLS` y `DEEP_MAX_USD` (ver la tabla de variables). Las `task` y las tools de filesystem también cuentan como tool calls.

- Antes de cada llamada al modelo, si se alcanzó el tope de tokens o de USD, el agente corta con una respuesta parcial.
- Antes de cada tool, si pasaría el tope de tool calls o de búsquedas (`buscar_web`), no se ejecuta: el modelo recibe un error "Presupuesto agotado". Si una ronda de tools queda bloqueada por completo, el agente corta en ese punto (así no insiste con tools que no se ejecutan). El primer `task` al `redactor` está exento de estos dos topes (igual cuenta en `usage`), para que un informe pedido siempre pueda producirse; los topes de tokens y USD siguen aplicando.
- Si el proveedor no devuelve `usage_metadata`, se loguea un warning y los tokens se estiman como caracteres / 4.
- En ambos casos `RunBudget.truncated` queda en `True` (con `exhausted_reason`) y `RunBudget.usage()` devuelve `tokens`, `searches`, `tool_calls` y `cost_usd`. El costo se estima con los precios de la whitelist; las llamadas a modelos desconocidos suman tokens pero no costo.

## Grafo

`harness/graph.py` compila una vez, en el lifespan, un `StateGraph` con el `AsyncSqliteSaver` como checkpointer (`app.state.graph`). El modo lo elige `mode` (`fast | deep`) en el estado; un modo inválido lanza `ValueError`.

```
START → route → fast_agent ─┬→ export_docx (si hay DocumentModel) → END
               └→ deep_agent ─┘
```

- `route` genera un `turn_id` (uuid4, no derivado del `thread_id`) y reinicia `document_model`, `document_id`, `usage` y `truncated` al inicio de cada turno.
- `fast_agent` reemplaza el historial por su versión conversacional: mensajes del usuario y respuestas finales, sin tool calls ni `ToolMessage` (los fragmentos de documentos y de la web se usan en el turno y ya quedan citados en la respuesta). El resumen automático se guarda delimitado como `<resumen_conversacion>`, marcado como dato y no como instrucción. Si había documentos adjuntos y la respuesta es larga, no buscó nada y no cita archivos ni URLs, marca `unsourced`.
- `deep_agent` toma el semáforo global (`DEEP_CONCURRENCY`) y corre con el presupuesto de `RunBudget.from_settings`. Al estado de afuera solo suma la respuesta final del orquestador, no los mensajes internos (`task`, todos, archivos). Si no hay texto final, escribe un resumen del estado. Si se generó informe, lo adjunta a esa respuesta entre `<informe_entregado>` y `</informe_entregado>`: el modelo lo ve en los turnos siguientes (para ampliarlo o responder sobre él) y el usuario ve solo lo que va antes (`visible_text`).
- `export_docx` (3 reintentos) escribe el DOCX en `DOCX_DIR/<turn_id>.docx` (atómico) y guarda `document_id`; un reintento sobrescribe el mismo archivo, y si ya hay `document_id` no repite el export.
- Los agentes internos se construyen con `checkpointer=False`: corren dentro de un nodo y solo el grafo padre persiste estado.
- **Citas.** `buscar_documentos` registra cada pasaje devuelto en `AgentContext.citations` (id corto, archivo, `doc_version`, página, índice y texto acotado, sin duplicados). Al cerrar el turno, el nodo del agente se lleva esos pasajes y los guarda en `additional_kwargs` del AIMessage final: es la copia que sobrevive al historial rápido (que descarta los `ToolMessage`) y al reload del hilo. De ahí salen `TurnResult.citations`, el evento `done` y `GET /api/threads/{id}`.

**`truncated`.** Queda en `true` si se agotó algún tope del presupuesto (tokens, USD, búsquedas, tool calls) o el tiempo; la respuesta es parcial y `usage` informa el consumo.

**Timeout.** `DEEP_TIMEOUT_S` acota la corrida deep (sin contar la espera del semáforo). Al vencer, el grafo responde que se cortó por tiempo con `truncated=true`, y si el redactor ya había producido el informe se exporta igual.

**DOCX.** Los archivos (y los `.docx.tmp` huérfanos) se borran al arrancar la API cuando superan `DOCX_TTL_HOURS` (por mtime); `resolve_docx` también los trata como inexistentes si vencieron, y rechaza ids que no sean UUID.

## API

Todos los endpoints `/api/*` exigen el header `X-API-Key` (valor de `API_KEY`); sin él responden 401. En los ejemplos, `$API_KEY` sale del entorno.

| Método y ruta | Descripción |
|---|---|
| `POST /api/chat` | Chat por SSE (default) o JSON con `"stream": false` |
| `GET /api/threads?limit=20&offset=0` | Conversaciones, la más reciente primero (`limit` de 1 a 100) |
| `GET /api/threads/{thread_id}` | Mensajes `human` y `ai` con texto (sin tools) y, en cada respuesta, las `citations` del turno; 404 si no existe, 422 si no es un UUID |
| `GET /api/threads/{thread_id}/context` | Ocupación del contexto en el último turno (`tokens`, `summary_at`, `window`, `model`) o `null`; 404 si no existe |
| `POST /api/threads/{thread_id}/documents` | Adjunta PDF/DOCX a una conversación (multipart, campo `files`) |
| `GET /api/threads/{thread_id}/documents` | Lista los archivos adjuntos a una conversación y la versión activa de cada uno (`versions`) |
| `DELETE /api/threads/{thread_id}/documents/{source}` | Quita un archivo de una conversación; 404 si no existía |
| `GET /api/documents/generated/{document_id}` | Descarga el informe DOCX; 400 si el id no es un UUID, 404 si no existe o venció |

### Chat

Request (`POST /api/chat`):

| Campo | Default | Descripción |
|---|---|---|
| `query` | (obligatorio) | De 1 a 4000 caracteres, sin espacios en los bordes |
| `mode` | `fast` | `fast` o `deep` |
| `thread_id` | nuevo | UUID de una conversación existente; si falta se crea uno |
| `model` | el de `FAST_MODEL` | Un id de la whitelist (422 si no está). **Solo aplica a `fast`; en `deep` se ignora**, porque ahí cada rol usa su propio modelo |
| `stream` | `true` | `false` devuelve un JSON |
| `sources` | todos | Lista de archivos del hilo en los que buscar (hasta 50, sin duplicados). Si falta o es `null` se consultan todos; si alguno no está indexado en el hilo responde **400** con los nombres que faltan. Acota solo `buscar_documentos`, no `buscar_web` |

```bash
# SSE (-N desactiva el buffer de curl)
curl -N -X POST http://127.0.0.1:8000/api/chat \
  -H "X-API-Key: $API_KEY" -H "Content-Type: application/json" \
  -d '{"query": "¿Qué dice el contrato sobre la rescisión?", "mode": "fast"}'

# JSON, continuando una conversación
curl -X POST http://127.0.0.1:8000/api/chat \
  -H "X-API-Key: $API_KEY" -H "Content-Type: application/json" \
  -d '{"query": "Resumilo en tres puntos", "thread_id": "<uuid>", "stream": false}'
```

Respuesta con `stream=false`:

```json
{
  "answer": "...",
  "thread_id": "5fde86b3-b997-49f8-bc85-4a2866d087fa",
  "document_id": null,
  "usage": {"tokens": 105, "searches": 1, "tool_calls": 4, "cost_usd": 0.00012},
  "truncated": false,
  "unsourced": false,
  "context": {"tokens": 8432, "summary_at": 170000, "window": 200000, "model": "anthropic/claude-haiku-5.5"},
  "citations": [
    {"id": "c1", "source": "informe.pdf", "doc_version": "0192abcd12345678-9f3a1b2c", "page": 3, "chunk_index": 4, "excerpt": "El plazo de entrega es de 30 días corridos."}
  ]
}
```

`citations` lista solo los fragmentos que `buscar_documentos` devolvió **en ese turno**: el `id` corto (`c1`, `c2`, …), el archivo, su `doc_version`, la página (solo PDF), el índice del chunk y el texto recuperado (hasta 1500 caracteres). El cliente enlaza únicamente las referencias que coinciden con una de ellas; el resto queda como texto plano.

Con `stream=false` la corrida **no se cancela** si el cliente se desconecta: sigue hasta terminar (el presupuesto y `DEEP_TIMEOUT_S` la acotan). Con SSE sí se cancela.

La API es **single-user**: no hay dueño por thread, así que con la API key se puede leer cualquier conversación y documento.

Si el grafo falla: 500 con `{"detail": "Error interno"}`, sin stack. Por cada request se loguea modo, largo de la consulta (nunca el texto), latencia, tokens, `cost_usd` y `truncated`.

### Contrato SSE

`POST /api/chat` con `stream=true` responde `text/event-stream`. Cada evento lleva `event: <nombre>` y `data: <JSON en una línea>`.

| Evento | Payload | Cuándo |
|---|---|---|
| `token` | `{"text": "..."}` | Un fragmento de la respuesta al usuario. Solo del agente que responde: el rápido, o el orquestador en deep. **Nunca** de los subagentes ni del resumen automático |
| `progress` | `{"todos": [{"content": "...", "status": "pending\|in_progress\|completed"}], "active_subagent": "investigador_docs" \| "investigador_web" \| "redactor" \| null}` | Solo en `deep`: cuando cambia la lista de todos (`write_todos`), cuando el orquestador delega con `task` (`active_subagent` = el subagente) y cuando esa delegación termina (`active_subagent: null`) |
| `tool` | `{"name": "buscar_documentos" \| "buscar_web", "status": "start" \| "end"}` | Una tool empieza o termina (también las de los subagentes) |
| `done` | `{"thread_id": "...", "answer": "...", "document_id": "..."?, "usage": {"tokens", "searches", "tool_calls", "cost_usd"}, "truncated": false, "unsourced": false, "context": {"tokens", "summary_at", "window", "model"}?, "citations": [...]}` | Último evento de una corrida exitosa. `answer` es la respuesta tal como quedó guardada (la misma que devuelve después `GET /api/threads/{id}`): el cliente la usa en lugar de los `token` acumulados, que pueden incluir texto de pasos intermedios. `document_id` solo está si se generó un informe (se descarga en `/api/documents/generated/{document_id}`). `unsourced`: en fast, la respuesta no cita fuentes aunque había documentos. `context`: pico de tokens de entrada del agente que respondió (fast u orquestador deep), la ventana efectiva (`CONTEXT_WINDOW_TOKENS`) y el punto en que se resume el historial (85 % de esa ventana). El cliente lo muestra como un anillo que se llena contra la ventana, junto al selector de modo. `citations`: fragmentos recuperados en el turno, con `id`, `source`, `doc_version`, `page`, `chunk_index` y `excerpt` (mismo formato que `GET /api/threads/{id}`) |
| `error` | `{"message": "..."}` | La corrida falló. Mensaje genérico en español, sin stack (el detalle queda en el log del servidor) |

Orden: cualquier cantidad de `token`, `progress` y `tool` intercalados, y al final **exactamente un** `done` o un `error`; después de cualquiera de los dos el stream termina. Un `error` nunca va seguido de `done`. Si el cliente se desconecta, la corrida se cancela. No se emiten keep-alives: en `deep` puede haber silencios largos entre eventos (hasta `DEEP_TIMEOUT_S`).

```
event: tool
data: {"name":"buscar_documentos","status":"start"}

event: token
data: {"text":"Según "}

event: done
data: {"thread_id":"5fde86b3-b997-49f8-bc85-4a2866d087fa","answer":"Según el contrato…","usage":{"tokens":105,"searches":1,"tool_calls":4,"cost_usd":0.00012},"truncated":false,"unsourced":false,"context":{"tokens":8432,"summary_at":170000,"window":200000,"model":"anthropic/claude-haiku-5.5"},"citations":[{"id":"c1","source":"contrato.pdf","doc_version":"0192abcd12345678-9f3a1b2c","page":2,"chunk_index":1,"excerpt":"El contrato se renueva automáticamente por un año."}]}
```

### Conversaciones

El contenido de cada conversación vive en el checkpointer; un thread se registra al terminar una corrida exitosa (una corrida fallida no deja entrada). El listado (`thread_id`, título = primera consulta recortada a 80 caracteres, `updated_at`) está en `threads.sqlite`, junto al archivo de `CHECKPOINT_PATH` (archivo aparte para no competir por el lock de escritura con los checkpoints).

```bash
curl -H "X-API-Key: $API_KEY" "http://127.0.0.1:8000/api/threads?limit=20&offset=0"
# {"items": [{"thread_id": "...", "title": "...", "updated_at": "..."}], "limit": 20, "offset": 0, "next_offset": null}
curl -H "X-API-Key: $API_KEY" http://127.0.0.1:8000/api/threads/<uuid>
# [{"role": "human", "content": "...", "citations": []},
#  {"role": "ai", "content": "...", "citations": [{"id": "c1", "source": "contrato.pdf", ...}]}]
```

`next_offset` es el `offset` de la página siguiente, o `null` en la última.

### Documentos

Cada conversación tiene sus propios adjuntos: `buscar_documentos` solo busca entre los archivos del `thread_id` de la corrida, y el mismo nombre de archivo puede estar en dos conversaciones sin pisarse. Se puede adjuntar antes del primer mensaje: el cliente genera el UUID de la conversación y lo manda después en `POST /api/chat`.

La pregunta puede acotarse a algunos de esos archivos con `sources`; el filtro se aplica igual en `fast` y `deep` (ambos usan `buscar_documentos`), el prompt del turno lista solo los archivos en alcance y la búsqueda web no cambia. En el cliente, los chips de adjuntos se togglean cuando hay dos o más archivos, y la pregunta muestra el alcance usado (`Alcance: contrato.pdf`).

```bash
THREAD=$(python -c "import uuid; print(uuid.uuid4())")
curl -X POST "http://127.0.0.1:8000/api/threads/$THREAD/documents" -H "X-API-Key: $API_KEY" \
  -F "files=@contrato.pdf" -F "files=@anexo.docx"
# {"files": [{"name": "contrato.pdf", "chunks": 14, "pages_total": 16, "empty_pages": [], "warning": null}, ...], "rejected": [{"name": "...", "reason": "..."}]}
curl -H "X-API-Key: $API_KEY" "http://127.0.0.1:8000/api/threads/$THREAD/documents"   # {"sources": [...], "versions": {"a.pdf": "0192abcd..."}}
curl -X DELETE -H "X-API-Key: $API_KEY" "http://127.0.0.1:8000/api/threads/$THREAD/documents/contrato.pdf"
curl -H "X-API-Key: $API_KEY" -OJ http://127.0.0.1:8000/api/documents/generated/<document_id>
```

Límites del upload:

- Solo `.pdf` y `.docx`, verificados por extensión y por firma (`%PDF-` o el zip `PK\x03\x04`).
- Tope de `MAX_UPLOAD_MB` por archivo (default 20), validado mientras se lee en chunks de 1 MB.
- Hasta 10 archivos por request (400 si hay más). Un archivo rechazado no frena a los demás: la respuesta lista **todos** los procesados en `files` y los rechazados en `rejected`.
- El nombre se reduce a su basename (`../../x.pdf` queda `x.pdf`); un nombre vacío se rechaza. Subir un archivo con el mismo nombre reemplaza al anterior.
- Un PDF con páginas sin texto extraíble (hojas en blanco, escaneos, anexos en imagen) se indexa igual con las páginas legibles: la respuesta trae `pages_total` y `empty_pages` (1-based, como las citas) y, si la extracción fue parcial, un `warning` legible que el cliente muestra como aviso informativo. Un PDF sin texto en ninguna página se rechaza. Los `.docx` no tienen páginas: `pages_total` es `null` y `empty_pages` queda vacío.
- El body se acota antes de procesarlo: 64 KB para JSON y 10 archivos de `MAX_UPLOAD_MB` más 1 MB para multipart (413 si lo supera). Se controla por `Content-Length` y también contando los bytes recibidos, así que aplica a bodies chunked.
- Protección CSRF: los `POST` y `DELETE` que vienen de otro sitio se rechazan con 403 antes de leer el body. Se acepta el pedido si `Sec-Fetch-Site` es `same-origin`/`none` o si `Origin` está en `ALLOWED_ORIGINS`; sin esos headers (curl, scripts) pasa. Hace falta porque el proxy de Vite agrega la API key a todo pedido que llega a su puerto, incluido un POST simple desde una página ajena.
- El nombre de descarga del DOCX sale del título del informe (se lee del propio archivo).

## Cliente web (`client/`)

React 19 + Vite + TypeScript + Tailwind. Es **solo para uso local**: consume esta API a través del proxy de Vite.

```powershell
npm --prefix client install
npm --prefix client run dev      # http://127.0.0.1:5173, requiere el backend en 127.0.0.1:8000
```

- **API key**: el navegador nunca la ve y no hay variables `VITE_*`. `client/vite.config.ts` lee `API_KEY` del `.env` de la raíz (o de `process.env`). El proxy de `/api` la inyecta como `X-API-Key`. Con el proxy no hace falta agregar `http://127.0.0.1:5173` a `ALLOWED_ORIGINS`.
- **Overrides de Vite**: `API_TARGET` (por defecto `http://127.0.0.1:8000`) y `WEB_PORT` (por defecto 5173).
- **Funciones**:
  - chat con streaming y selector `fast | deep`;
  - panel de progreso del modo deep, con los todos y el subagente activo;
  - historial de conversaciones;
  - costo por respuesta y aviso `truncated`;
  - descarga del DOCX;
  - citas clicables: cada referencia del texto que coincide con un fragmento recuperado abre el panel de evidencia con archivo, página, versión y el texto del fragmento (nunca el PDF original). Si el archivo se reemplazó o se quitó del hilo, el panel lo avisa;
  - adjuntar PDF/DOCX a cada conversación con el clip o arrastrándolos al cuadro de texto, y quitarlos con confirmación.
- **Seguridad**: el markdown del modelo se sanea con el Sanitizer API nativo (`setHTML` con allowlist). Si el navegador no lo tiene, se usa DOMPurify cargado bajo demanda. Los links solo pueden ser http(s) y se abren con `rel="noopener noreferrer"`.
- **Verificación**: `npm --prefix client run lint`, `typecheck`, `test` (Vitest) y `build`. El e2e (`npm --prefix client run e2e`, Playwright) levanta `uvicorn tests.e2e_app:app` en el puerto 8754 (`E2E_API_PORT`) con modelos fake y Vite en el 5174 (`E2E_WEB_PORT`). Requiere `.venv` y `npx playwright install chromium`. No corre en CI.

## Observabilidad

Las trazas de LangSmith se activan solo con configuración, en el `.env` o en el entorno:

```
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=<tu clave>
LANGSMITH_PROJECT=agente-rag-langgraph
```

LangChain lee estas variables de `os.environ`, y el `.env` solo lo lee `Settings`. Por eso `export_langsmith_env(settings)` (en `settings.py`) las exporta con `os.environ.setdefault` (sin pisar lo ya exportado en el shell) al arrancar la API (lifespan), y solo si `LANGSMITH_TRACING` está activo y hay `LANGSMITH_API_KEY`. Sin eso no se envía nada. Además, cada request loguea modo, latencia, tokens, `cost_usd` y `truncated` (nunca el texto de la consulta).

## Evals live

Los evals live del modo fast (`tests/test_evals_live.py`: la respuesta cita archivo y página) también cuestan plata y se corren a mano con `pytest -m live`; usan las claves reales del entorno o del `.env`.

## Variables de entorno

| Variable | Default | Descripción |
|---|---|---|
| `OPENROUTER_API_KEY` | (obligatoria) | Clave de OpenRouter. Se acepta `OPENAI_API_KEY` de forma temporal |
| `OPENROUTER_BASE_URL` | `https://openrouter.ai/api/v1` | URL base de OpenRouter |
| `TAVILY_API_KEY` | (obligatoria) | Clave de Tavily |
| `API_KEY` | (obligatoria) | Clave de esta API, se envía en el header `X-API-Key` |
| `ALLOWED_ORIGINS` | `http://127.0.0.1:5173` | Orígenes CORS, separados por coma |
| `ENABLE_DOCS` | `false` | Expone `/docs`, `/redoc` y `/openapi.json` (sin auth) |
| `DATA_DIR` | `data` | Directorio de datos |
| `CHROMA_DIR` | `data/chroma` | Base vectorial |
| `CHECKPOINT_PATH` | `data/checkpoints.sqlite` | Checkpoints de conversación |
| `DOCX_DIR` | `data/docx` | Informes DOCX generados |
| `DOCX_TTL_HOURS` | `72` | Vida de los DOCX generados |
| `MAX_UPLOAD_MB` | `20` | Tamaño máximo de un upload |
| `FAST_MODEL` | `anthropic/claude-haiku-5.5` | Modelo del agente rápido |
| `DEEP_MODEL` | `deepseek/deepseek-v4.1-flash` | Modelo del agente deep |
| `EMBEDDING_MODEL` | `baai/bge-m3` | Modelo de embeddings |
| `FAST_MAX_TOOL_CALLS` | `6` | Tope de tool calls por corrida del agente rápido |
| `CONTEXT_WINDOW_TOKENS` | `200000` | Ventana de contexto efectiva de los agentes (máximo 1.000.000): el historial se resume al 85 %. Más grande pierde menos contexto, pero cada llamada de una conversación larga cuesta más |
| `FAST_MAX_USD` | `0.10` | Tope de costo estimado por corrida del agente rápido |
| `DAILY_MAX_USD` | `5.0` | Tope diario estimado del chat (UTC), incluyendo sus reservas |
| `DEEP_MAX_TOKENS` | `400000` | Tope de tokens del modo deep |
| `DEEP_MAX_SEARCHES` | `12` | Tope de búsquedas web |
| `DEEP_MAX_TOOL_CALLS` | `40` | Tope de llamadas a tools |
| `DEEP_MAX_USD` | `0.50` | Tope de costo estimado en USD |
| `DEEP_TIMEOUT_S` | `240` | Timeout del modo deep, en segundos |
| `DEEP_CONCURRENCY` | `2` | Corridas deep simultáneas |
| `LOG_LEVEL` | `INFO` | Nivel de logging |
| `LANGSMITH_TRACING` | `false` | Activa las trazas de LangSmith (requiere `LANGSMITH_API_KEY`) |
| `LANGSMITH_API_KEY` | (vacía) | Clave de LangSmith |
| `LANGSMITH_PROJECT` | (vacío) | Proyecto de LangSmith |
