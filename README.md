English | [Español](README.es.md)

# LangGraph RAG Agent

FastAPI backend with an AI agent that answers questions over your PDF and DOCX files (RAG with Chroma), searches the web (Tavily), and generates DOCX reports. Built with LangChain 1.x, LangGraph 1.x, and Deep Agents, using models via OpenRouter.

Status: Full backend MVP (phases 0–3 and 5): services and RAG, fast agent, budgeted deep mode, graph with DOCX export, and API with SSE and threads. Includes a local web client in `client/` (phase 7).

## Architecture

```
client ──HTTP/SSE──▶ FastAPI (X-API-Key auth, CORS, body limits)
                         │
                         ▼
   START → route ─┬─ mode=fast ─▶ fast_agent ─┬─▶ export_docx (if report requested) ─▶ END
                  └─ mode=deep ─▶ deep_agent ─┘
                                     │
              orchestrator ── task ─▶ investigador_docs · investigador_web · redactor
                                     │
              tools: buscar_documentos (Chroma) · buscar_web (Tavily) · generar_informe (fast)
              state: AsyncSqliteSaver (checkpoints) · budget: BudgetMiddleware
```

| Component | Module | Role |
|---|---|---|
| Bootstrap | `bootstrap.py` | Resource, model, and graph lifecycle |
| Services | `services/` | Chat preparation, daily spending cap, and usage tracking |
| Persistence | `persistence/` | Checkpoints, thread index, RAG store, and DOCX files |
| API | `api/` | SSE/JSON chat, threads, document uploads, and DOCX download |
| Graph | `harness/graph.py` | `route` → agent → `export_docx`; SQLite checkpointer |
| Fast agent | `harness/agents/fast.py` | `create_agent` with summarization, fallback, and tool limits |
| Deep agent | `harness/agents/deep.py` | Deep Agents orchestrator with three subagents |
| Budget | `harness/agents/budget.py` | Token, search, tool-call, and USD caps; `usage` and `truncated` |
| RAG | `persistence/rag/` | PDF/DOCX loading, chunking, and Chroma search |
| Tools | `harness/tools.py` | `buscar_documentos` and `buscar_web` |
| Export | `persistence/docx_export.py` | `DocumentModel` → `.docx` with id and TTL |
| Models | `integrations/models.py` | Chat models and embeddings via OpenRouter, whitelist, and pricing |
| Prompts | `harness/prompts/*.md` | System prompts |

## Requirements

- Python 3.13
- Node.js 22+ (for the local web client in `client/`)

## Installation

```bash
python3.13 -m venv .venv
.venv/bin/pip install -e ".[dev]"
cp .env.example .env   # fill in your API keys
```

On Windows PowerShell:

```powershell
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
copy .env.example .env   # fill in your API keys
```

## Running

```bash
.venv/bin/uvicorn api.main:app --reload
```

`GET /health` returns `{"status": "ok"}` without authentication.

## Tests & Lint

```bash
.venv/bin/pytest
.venv/bin/ruff check .
```

Tests marked `live` (using real network calls, which incur API costs) are skipped by default. Run the model contract suite (tool calling and structured output for every whitelisted model) manually with `.venv/bin/pytest -m live`.

## Models (OpenRouter)

Prices per 1M tokens, verified on 2026-11-26. Slugs are configured via `FAST_MODEL`, `DEEP_MODEL`, and `EMBEDDING_MODEL`.

| Role | Slug | Input | Output |
|---|---|---|---|
| Fast agent | `anthropic/claude-haiku-5.5` | $0.10 | $0.50 |
| Deep agent | `deepseek/deepseek-v4.1-flash` | $0.0507 | $0.2028 |
| Embeddings | `baai/bge-m3` | $0.01 | - |

## Fast Agent

`harness/agents/fast.py` builds the agent with `create_agent` using `buscar_documentos` (RAG over PDF/DOCX files attached to the thread), `buscar_web` (Tavily), and `generar_informe`. The latter is only invoked when the user requests a report, document, or DOCX: its arguments are the schema-validated `DocumentModel`, the tool itself writes nothing, and the graph exports it deterministically in `export_docx`. Its prompt lives in `harness/prompts/fast.md`. Middleware order:

- `BudgetMiddleware`: tracks tokens, tool calls, and estimated cost for `usage`, and stops the run with a partial answer if `FAST_MAX_USD` ($0.10 default) is exceeded. Runs first so fallback calls are also counted. Calls made by other middleware hooks (automatic summarization, in both fast and deep) are tracked by `ModelUsageCallback`, attached to all chat models without double-counting.
- `SummarizationMiddleware`: summarizes history once it reaches 85% of the effective context window (`CONTEXT_WINDOW_TOKENS`, 200,000 default, i.e. 170,000 tokens) while keeping the last 20 messages verbatim. The summarizer receives the full older history (without LangChain's default 4,000-token trim) using `harness/prompts/summary.md`, preserving facts, figures, sources (file + page or URL), user decisions/preferences, open items, and delivered reports. Deep mode uses the same policy.
- Model selection (`ModelSelectMiddleware`): if `AgentContext.model_id` (the request `model`) is a whitelisted model different from the primary one, that model is used. Runs before fallback so transient failures still retry.
- Model fallback: if the fast model fails with a transient error (connection, timeout, 429, or 5xx), retries with the deep model and logs a warning. Permanent errors (401, 403, 404, 400) do not trigger fallback.
- `ToolCallLimitMiddleware`: caps tool calls at `FAST_MAX_TOOL_CALLS` (6) per run; subsequent calls return an error message so the model responds with what it has.
- Dynamic prompt: injects the current UTC date (date only, keeping prefix caching effective across the day) and the thread's attached documents (`AgentContext.available_sources`).

Daily cap: before starting a chat turn, SQLite reserves the mode's estimated budget (`FAST_MAX_USD` or `DEEP_MAX_USD`) on the UTC admission date. If spending plus reservations leaves insufficient balance, `POST /api/chat` returns 429. Upon completion, actual measured cost replaces the reservation. If a turn fails or is cancelled without a final result, the reservation remains until the UTC day rolls over. This covers chat costs; upload embeddings are managed separately.

Conversations are multi-turn: state is persisted with `AsyncSqliteSaver` at `CHECKPOINT_PATH` and resumed via `thread_id` (`config={"configurable": {"thread_id": ...}}`).

## Deep Mode

`harness/agents/deep.py` (the only module importing `deepagents`) builds an orchestrator with `create_deep_agent`, explicit `TodoListMiddleware`, `StateBackend()`, and three subagents. The orchestrator has no search tools: it plans (`write_todos`), stores notes in the virtual filesystem, and delegates via `task`.

| Subagent | Tools | Model | Output |
|---|---|---|---|
| `investigador_docs` | `buscar_documentos` | `FAST_MODEL` | findings with file and page |
| `investigador_web` | `buscar_web` | `FAST_MODEL` | findings with URL |
| `redactor` | none | `DEEP_MODEL` | `DocumentModel` (`response_format`); only if a report was requested |
| `general-purpose` | none | `DEEP_MODEL` | free-form answer; replaces deepagents' default subagent so it also enforces budget |

The orchestrator uses `DEEP_MODEL`. No extra settings are needed: roles come from `FAST_MODEL` (researchers) and `DEEP_MODEL` (orchestrator and writer). Prompts live in `harness/prompts/` (`deep.md`, `investigador_docs.md`, `investigador_web.md`, `redactor.md`).

Reports are optional: without an explicit report request, the orchestrator replies with the full research in chat. When requested, `DocumentModel` returns to the orchestrator as JSON in the `task` `ToolMessage`; `extract_document_model(messages)` validates it and returns `None` (with a warning) if invalid.

**Budget.** `harness/agents/budget.py` defines `RunBudget`, activated via `use_budget(...)` and shared across the orchestrator and subagents through a `ContextVar` (subagents do not inherit parent middleware, so each carries its own `BudgetMiddleware`). Default caps: `DEEP_MAX_TOKENS`, `DEEP_MAX_SEARCHES`, `DEEP_MAX_TOOL_CALLS`, and `DEEP_MAX_USD` (see environment variables). `task` and virtual filesystem calls also count as tool calls.

- Before each model call, if the token or USD cap is reached, the agent stops with a partial answer.
- Before each tool call, if it would exceed the tool-call or web-search (`buscar_web`) cap, it is blocked and the model receives a budget-exhausted error. If an entire tool round is blocked, the agent stops immediately. The first `task` call to `redactor` is exempt from these two caps (still counted in `usage`) so requested reports can finish; token and USD caps still apply.
- If the provider omits `usage_metadata`, a warning is logged and tokens are estimated as `characters / 4`.
- In all cases, `RunBudget.truncated` is set to `True` (with `exhausted_reason`) and `RunBudget.usage()` returns `tokens`, `searches`, `tool_calls`, and `cost_usd`.

## Graph

`harness/graph.py` compiles a `StateGraph` once during app lifespan with `AsyncSqliteSaver` as checkpointer (`app.state.graph`). The mode is selected via `mode` (`fast | deep`) in state; an invalid mode raises `ValueError`.

```
START → route → fast_agent ─┬→ export_docx (if DocumentModel present) → END
               └→ deep_agent ─┘
```

- `route` generates a `turn_id` (uuid4, independent of `thread_id`) and resets `document_model`, `document_id`, `usage`, and `truncated` at the start of each turn.
- `fast_agent` replaces history with its conversational view: user messages and final answers only, without tool calls or `ToolMessage`s (retrieved excerpts are already cited in the answer). Automatic summaries are delimited as `<resumen_conversacion>`, marked as data rather than instructions. If documents were attached and a long answer ran no search and cites no files or URLs, `unsourced` is flagged.
- `deep_agent` acquires the global semaphore (`DEEP_CONCURRENCY`) and runs under `RunBudget.from_settings`. Only the orchestrator's final answer is appended to outer state (no internal `task`, todo, or file messages). If a report was generated, it is appended inside `<informe_entregado>...</informe_entregado>` so the model can reference it in follow-up turns while the user only sees the text before it (`visible_text`).
- `export_docx` (3 retries) atomically writes the DOCX to `DOCX_DIR/<turn_id>.docx` and records `document_id`; retries overwrite the same file and skip if `document_id` is already set.
- Inner agents are built with `checkpointer=False`: only the parent graph persists state.
- **Citations.** `buscar_documentos` records every returned passage in `AgentContext.citations` (short id, source, `doc_version`, page, chunk index, and bounded excerpt, deduplicated). At turn end, the agent node stores them in `additional_kwargs` on the final `AIMessage`, surviving fast-mode history trimming and thread reloads. This feeds `TurnResult.citations`, the `done` SSE event, and `GET /api/threads/{id}`.

**`truncated`.** `true` if any budget cap (tokens, USD, searches, tool calls) or timeout was hit; the response is partial and `usage` reports actual consumption.

**Timeout.** `DEEP_TIMEOUT_S` bounds a deep run (excluding semaphore wait). On timeout, the graph returns a timeout message with `truncated=true`, and still exports the DOCX if `redactor` already produced a `DocumentModel`.

**DOCX.** Files (and orphaned `.docx.tmp` files) older than `DOCX_TTL_HOURS` (by mtime) are purged on API startup; `resolve_docx` also treats expired files as missing and rejects non-UUID ids.

## API

All `/api/*` endpoints require the `X-API-Key` header (`API_KEY`); missing/invalid keys return 401.

| Method & Route | Description |
|---|---|
| `POST /api/chat` | Chat over SSE (default) or JSON with `"stream": false` |
| `GET /api/threads?limit=20&offset=0` | Threads, most recent first (`limit` 1–100) |
| `GET /api/threads/{thread_id}` | `human` and `ai` text messages (no tools) with per-turn `citations`; 404 if missing, 422 if not a UUID |
| `GET /api/threads/{thread_id}/context` | Context usage from the last turn (`tokens`, `summary_at`, `window`, `model`) or `null`; 404 if missing |
| `POST /api/threads/{thread_id}/documents` | Attach PDF/DOCX files to a thread (multipart, `files` field) |
| `GET /api/threads/{thread_id}/documents` | List attached files and their active versions (`versions`) |
| `DELETE /api/threads/{thread_id}/documents/{source}` | Remove a file from a thread; 404 if missing |
| `GET /api/documents/generated/{document_id}` | Download generated DOCX report; 400 if not a UUID, 404 if missing or expired |

### Chat

Request (`POST /api/chat`):

| Field | Default | Description |
|---|---|---|
| `query` | (required) | 1–4000 characters, trimmed |
| `mode` | `fast` | `fast` or `deep` |
| `thread_id` | new | Existing thread UUID; created if omitted |
| `model` | `FAST_MODEL` | Whitelisted model id (422 otherwise). **Applies only to `fast`; ignored in `deep`** |
| `stream` | `true` | `false` returns a single JSON response |
| `sources` | all | List of thread files to search (up to 50, unique). Omit or `null` for all; returns **400** if any file is not indexed in the thread. Scopes `buscar_documentos` only, not `buscar_web` |

```bash
# SSE (-N disables curl buffering)
curl -N -X POST http://127.0.0.1:8000/api/chat \
  -H "X-API-Key: $API_KEY" -H "Content-Type: application/json" \
  -d '{"query": "What does the contract say about termination?", "mode": "fast"}'

# JSON, continuing a thread
curl -X POST http://127.0.0.1:8000/api/chat \
  -H "X-API-Key: $API_KEY" -H "Content-Type: application/json" \
  -d '{"query": "Summarize it in three bullet points", "thread_id": "<uuid>", "stream": false}'
```

Response with `stream=false`:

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
    {"id": "c1", "source": "report.pdf", "doc_version": "0192abcd12345678-9f3a1b2c", "page": 3, "chunk_index": 4, "excerpt": "Delivery lead time is 30 calendar days."}
  ]
}
```

`citations` lists only the passages returned by `buscar_documentos` **in that turn**: short `id` (`c1`, `c2`, …), file name, `doc_version`, page (PDF only), chunk index, and retrieved excerpt (up to 1500 chars). The client links only references matching one of these citations.

With `stream=false`, the run **is not cancelled** if the client disconnects (bounded by budget and `DEEP_TIMEOUT_S`). With SSE, disconnecting cancels the run.

The API is **single-user**: there is no per-thread ownership; anyone with the API key can access all threads and documents.

### SSE Contract

`POST /api/chat` with `stream=true` responds with `text/event-stream`. Each event uses `event: <name>` and `data: <single-line JSON>`.

| Event | Payload | When |
|---|---|---|
| `token` | `{"text": "..."}` | Output token from the responding agent (fast or deep orchestrator). **Never** from subagents or summarization |
| `progress` | `{"todos": [{"content": "...", "status": "pending\|in_progress\|completed"}], "active_subagent": "investigador_docs" \| "investigador_web" \| "redactor" \| null}` | `deep` only: on `write_todos` updates, `task` delegation start, and delegation end |
| `tool` | `{"name": "buscar_documentos" \| "buscar_web", "status": "start" \| "end"}` | Tool execution start or end (including subagent tools) |
| `done` | `{"thread_id": "...", "answer": "...", "document_id": "..."?, "usage": {...}, "truncated": false, "unsourced": false, "context": {...}?, "citations": [...]}` | Final event of a successful run. `answer` is the canonical saved response (matching `GET /api/threads/{id}`) |
| `error` | `{"message": "..."}` | Run failed. Generic error message, no stack trace (details are logged server-side) |

Ordering: any number of interleaved `token`, `progress`, and `tool` events, terminated by **exactly one** `done` or `error` event. No keep-alives are emitted (`deep` runs may pause up to `DEEP_TIMEOUT_S`).

### Threads

Thread history lives in the checkpointer; a thread is indexed in `threads.sqlite` (beside `CHECKPOINT_PATH`, avoiding SQLite write-lock contention) after its first successful turn.

```bash
curl -H "X-API-Key: $API_KEY" "http://127.0.0.1:8000/api/threads?limit=20&offset=0"
curl -H "X-API-Key: $API_KEY" http://127.0.0.1:8000/api/threads/<uuid>
```

### Documents

Each thread has isolated attachments: `buscar_documentos` searches only files belonging to the current `thread_id`. Files can be uploaded before the first message by generating a thread UUID client-side.

Questions can be scoped to specific files via `sources` (applies to both `fast` and `deep`, scopes `buscar_documentos` only).

```bash
THREAD=$(python -c "import uuid; print(uuid.uuid4())")
curl -X POST "http://127.0.0.1:8000/api/threads/$THREAD/documents" -H "X-API-Key: $API_KEY" \
  -F "files=@contract.pdf" -F "files=@annex.docx"
curl -H "X-API-Key: $API_KEY" "http://127.0.0.1:8000/api/threads/$THREAD/documents"
curl -X DELETE -H "X-API-Key: $API_KEY" "http://127.0.0.1:8000/api/threads/$THREAD/documents/contract.pdf"
curl -H "X-API-Key: $API_KEY" -OJ http://127.0.0.1:8000/api/documents/generated/<document_id>
```

Upload limits & security:

- `.pdf` and `.docx` only, verified by extension and magic bytes (`%PDF-` or `PK\x03\x04`).
- `MAX_UPLOAD_MB` per file (default 20 MB), enforced while streaming in 1 MB chunks.
- Up to 10 files per request (400 if exceeded). Rejected files do not abort valid ones: the response returns both `files` and `rejected`.
- Filenames are sanitized to their basename; re-uploading an existing name atomically replaces the previous version.
- PDFs with unextractable pages (blank pages, scans, image annexes) are still indexed with their readable pages, returning `pages_total`, 1-based `empty_pages`, and a `warning` on partial extraction. PDFs with zero extractable text are rejected.
- Request body limits: 64 KB for JSON, `10 * MAX_UPLOAD_MB + 1 MB` for multipart (413 if exceeded), enforced on both `Content-Length` and streamed bytes.
- CSRF protection: cross-site `POST` and `DELETE` requests are rejected with 403 before reading the body (`Sec-Fetch-Site: same-origin|none` or `Origin` in `ALLOWED_ORIGINS`; requests without browser headers such as `curl` pass).
- Generated DOCX download filenames are derived from the report title.

## Web Client (`client/`)

React 19 + Vite + TypeScript + Tailwind. **Local use only**: talks to the API through Vite's dev proxy.

```bash
npm --prefix client install
npm --prefix client run dev      # http://127.0.0.1:5173, requires backend on 127.0.0.1:8000
```

- **API key**: never exposed to the browser (no `VITE_*` secrets). `client/vite.config.ts` reads `API_KEY` from the root `.env` (or `process.env`) and injects `X-API-Key` in the `/api` proxy.
- **Vite overrides**: `API_TARGET` (default `http://127.0.0.1:8000`) and `WEB_PORT` (default `5173`).
- **Features**:
  - streaming chat with `fast | deep` mode selector;
  - deep mode progress panel (todos and active subagent);
  - thread history sidebar;
  - per-response cost and `truncated` warning;
  - DOCX report download;
  - clickable citations opening an evidence drawer with file, page, version, and excerpt (and stale/removed file warnings);
  - per-thread PDF/DOCX attachments via button or drag-and-drop, per-question source filtering, and delete confirmation.
- **Security**: model markdown is sanitized using the native Sanitizer API (`setHTML` with allowlist), falling back to lazy-loaded DOMPurify. Links are restricted to `http(s)` with `rel="noopener noreferrer"`.
- **Verification**: `npm --prefix client run lint`, `typecheck`, `test` (Vitest), and `build`. E2E (`npm --prefix client run e2e`, Playwright) launches `uvicorn tests.e2e_app:app` on port 8754 (`E2E_API_PORT`) with fake models and Vite on 5174 (`E2E_WEB_PORT`). Requires `.venv` and `npx playwright install chromium`. Not run in CI.

## Observability

LangSmith tracing is enabled purely via configuration in `.env` or the environment:

```
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=<your key>
LANGSMITH_PROJECT=agente-rag-langgraph
```

`export_langsmith_env(settings)` in `settings.py` exports these via `os.environ.setdefault` during API lifespan only when `LANGSMITH_TRACING` is enabled and `LANGSMITH_API_KEY` is set. Every request also logs mode, query length (never query text), latency, tokens, `cost_usd`, and `truncated`.

## Live & RAG Evals

- **Live evals** (`tests/test_evals_live.py`): verify fast mode cites file and page using real API keys (`pytest -m live`).
- **Retrieval eval** (`evals/rag/`): 30-question deterministic retrieval benchmark; see [evals/rag/README.md](evals/rag/README.md).

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `OPENROUTER_API_KEY` | (required) | OpenRouter API key (`OPENAI_API_KEY` temporarily accepted as fallback) |
| `OPENROUTER_BASE_URL` | `https://openrouter.ai/api/v1` | OpenRouter base URL |
| `TAVILY_API_KEY` | (required) | Tavily API key |
| `API_KEY` | (required) | API key sent in the `X-API-Key` header |
| `ALLOWED_ORIGINS` | `http://127.0.0.1:5173` | Comma-separated CORS origins |
| `ENABLE_DOCS` | `false` | Expose `/docs`, `/redoc`, and `/openapi.json` (unauthenticated) |
| `DATA_DIR` | `data` | Data directory |
| `CHROMA_DIR` | `data/chroma` | Vector store directory |
| `CHECKPOINT_PATH` | `data/checkpoints.sqlite` | Conversation checkpoints |
| `DOCX_DIR` | `data/docx` | Generated DOCX reports |
| `DOCX_TTL_HOURS` | `72` | Generated DOCX retention TTL |
| `MAX_UPLOAD_MB` | `20` | Max upload size per file |
| `FAST_MODEL` | `anthropic/claude-haiku-5.5` | Fast agent model |
| `DEEP_MODEL` | `deepseek/deepseek-v4.1-flash` | Deep agent model |
| `EMBEDDING_MODEL` | `baai/bge-m3` | Embeddings model |
| `FAST_MAX_TOOL_CALLS` | `6` | Max tool calls per fast run |
| `CONTEXT_WINDOW_TOKENS` | `200000` | Effective context window (max 1,000,000); history summarizes at 85% |
| `FAST_MAX_USD` | `0.10` | Estimated USD cap per fast run |
| `DAILY_MAX_USD` | `5.0` | Daily estimated chat cap (UTC), including reservations |
| `DEEP_MAX_TOKENS` | `400000` | Deep mode token cap |
| `DEEP_MAX_SEARCHES` | `12` | Deep mode web search cap |
| `DEEP_MAX_TOOL_CALLS` | `40` | Deep mode tool-call cap |
| `DEEP_MAX_USD` | `0.50` | Deep mode estimated USD cap |
| `DEEP_TIMEOUT_S` | `240` | Deep mode timeout in seconds |
| `DEEP_CONCURRENCY` | `2` | Max concurrent deep runs |
| `LOG_LEVEL` | `INFO` | Logging level |
| `LANGSMITH_TRACING` | `false` | Enable LangSmith tracing (requires `LANGSMITH_API_KEY`) |
| `LANGSMITH_API_KEY` | (empty) | LangSmith API key |
| `LANGSMITH_PROJECT` | (empty) | LangSmith project name |

## License

MIT — see [LICENSE](LICENSE).
