# Release Notes - v0.9.1 🔑

A webhook-only token and quieter logs.

## What's new
- **`WEBHOOK_AUTH_TOKEN`** (optional): a second bearer token that only authorizes `POST /webhook/sync`. Every other route answers 401 to it. The Paperless workflow then no longer stores a token that can read the whole archive. `MCP_AUTH_TOKEN` still works on the webhook, so existing setups keep running. The startup log says whether a webhook token is set, and warns when it equals `MCP_AUTH_TOKEN` or is set without it.
- **No document content in INFO logs.** The webhook no longer logs its payload at INFO, and the sync no longer logs document titles: INFO lines carry only the document ID and what happens to it (queued, new, modified, force re-sync). Payload and titles moved to DEBUG. A failed semantic search logs the error, not the query (the query is at DEBUG).
- A webhook payload that isn't a JSON object or has a non-numeric `document_id` is ignored with a warning instead of raising.

## Upgrade steps (optional)
1. Generate a token (`openssl rand -hex 32`) and set it as `WEBHOOK_AUTH_TOKEN` in `.env`.
2. In Paperless → Workflow → Webhook action, change the header to `Authorization: Bearer <webhook token>`.

No index rebuild is needed.

---

# Release Notes - v0.9.0 🎯

Optional reranking for `search_documents`.

## What's new
- **`RERANK_PROVIDER=mistral`** reranks the top 20 fused results of `search_documents` with one Mistral Small call (JSON mode, reasoning off). The model reads the query with each candidate's best passage and scores 0–10, so documents that only share a generic word ("Unterlagen", "Rechnung") drop out. Cards show the score (`Rerank: 9/10`), the header names the reranker.
  - Off by default. Mistral has no dedicated rerank endpoint, so this is an LLM reranker; it adds about 1 s per search and sends up to 700 characters of each candidate's text to Mistral.
  - The reranker reads text, not vectors: it works with any embedding model, and switching it needs no rebuild.
  - On an error or after `RERANK_TIMEOUT_SECONDS` (default 10) the fused order is used, and the result says so.
  - Passages are marked as untrusted in the prompt; a manipulated document can at worst change its own rank.
- New settings: `RERANK_PROVIDER`, `RERANK_MODEL`, `RERANK_TOP_N`, `RERANK_TIMEOUT_SECONDS`. The interface is kept small so a local cross-encoder (`/v1/rerank`) or Jina can follow as further providers.

---

# Release Notes - v0.8.0 🔀

One search tool to start with: hybrid keyword + semantic search.

## What's new
- **`search_documents` tool.** Runs the Paperless keyword search (Tantivy, including notes and custom-field values) and the vector search in parallel and fuses both rankings with Reciprocal Rank Fusion (k=60). It returns one card per document with the reason it matched (`keyword`, `semantic` or `keyword + semantic`) and the semantic relevance.
  - Takes the same filters as `search_paperless_metadata` (tags, correspondent, document type, dates and time ranges, `custom_fields`) and applies them to both sides.
  - Natural-language queries work on the keyword side too: bare words are OR-combined and ranked by relevance; quotes, `AND` and field syntax pass through unchanged.
  - **Newer documents get a small boost** (a third, lower-weighted ranking by created date). Two equally good hits, say two letters with your tax number, come out newest first, but a much better old match still wins. The agent is told to answer changing facts (tax number, address, IBAN, tariff) from the newest document.
  - If one side fails or the vector index is empty, the other side still answers, and the result says so.
  - New optional settings: `HYBRID_RRF_K`, `HYBRID_KEYWORD_WEIGHT`, `HYBRID_VECTOR_WEIGHT`, `HYBRID_RECENCY_WEIGHT` (`0` turns the recency boost off).
- The server instructions now steer the agent to `search_documents` first. `search_paperless_metadata` (listings, exact filters) and `semantic_search_with_filters` (within one document, added dates) stay for special cases.
- **Update your Open WebUI system prompt** from `WEBUI_SETUP.md` (tool list, search tip, rule 2). No index rebuild is needed.
- The retrieval regression eval now also measures the hybrid ranking (synthetic corpus: MRR 0.96 vector-only → 1.00 hybrid).

---

# Release Notes - v0.7.0 🧮

Exact totals for "how much did I spend…" questions.

## What's new
- **`aggregate_documents` tool.** Sums, counts, averages, minimums or maximums of a numeric custom field (monetary, float or integer, e.g. `Betrag`) over **every** document that matches the same filters as `search_paperless_metadata` (tags, correspondent, document type, dates and time ranges, keywords, `custom_fields`). Optional grouping by year, quarter, month, correspondent, document type or tag.
  - The arithmetic happens on the server with exact decimals, not in the LLM, and is no longer limited to one page of results (cap: 2,000 documents per call).
  - Different currencies are reported separately, never added together.
  - Every result says which level it used ("document totals from custom field …"), links the documents that went in, and lists matching documents without a value, so a partial total is visible.
  - Monetary values stored without a currency code (e.g. `747.83`) count as `DEFAULT_CURRENCY` (new setting, default `EUR`), matching how Paperless displays them; the result says how many values that affected.
  - Example: *"What did I spend on electricity in 2025?"* → `tags=<Strom>`, `custom_fields='["Bezugsjahr", "exact", 2025]'`, `field="Betrag"`.
- `get_paperless_master_data` now prints the IDs of the matched correspondents, tags and document types, so the agent can pass them to `search_paperless_metadata` and `aggregate_documents` instead of guessing.
- The server instructions and the recommended Open WebUI system prompt now tell the agent to use this tool instead of adding numbers up itself. **Update your system prompt** from `WEBUI_SETUP.md` (new rule 5).
- Line items inside bills (e.g. only the diesel on fuel receipts) are not covered yet; the agent says so and reads the documents instead.

## Housekeeping
- CI runs the tests on every pull request and on `main`; images are still only published for release tags.
- The docs no longer imply the Paperless webhook is required: without one, the periodic sync picks up changes.

---

# Release Notes - v0.6.0 🔒

Security fixes, custom-field filters (issue #1), the MCP SDK v2 migration and a rebuilt vector index.

## ⚠️ Upgrade steps

1. **Set an auth token.** Add `MCP_AUTH_TOKEN` to `.env` (`openssl rand -hex 32`). Use the same value in the Open WebUI MCP connection (Auth: **Bearer**). If you use a Paperless webhook (optional; the periodic sync works without one), also send it there as an `Authorization: Bearer <token>` header, otherwise the webhook gets HTTP 401. Without a token the server still runs but logs a warning; `changeme` works but logs a loud warning.
2. **The vector index is rebuilt automatically.** ChromaDB now runs embedded in the server (volume `searchless_data`, path `/data/chroma`), so the separate `chromadb` container is gone. On first start the server re-embeds all documents (this costs one full embedding run with cloud providers). Afterwards remove the old volume: `docker volume rm <project>_chroma_data`.
3. **New default models.** Google embeddings move to `gemini-embedding-2` (1536 dimensions); Mistral embeddings are pinned to `mistral-embed-2312`. Chat helpers are pinned to dated IDs (`mistral-small-2603` with reasoning off, `gemini-3.5-flash-lite`, `ministral-3:8b`). The OpenAI helper moves from `gpt-4o-mini` (shuts down 14 Jan 2027) to `gpt-6-luna` with reasoning off. To keep an old model, set `EMBEDDING_MODEL` / `CHAT_MODEL`.
4. **Other host names now get HTTP 421.** The MCP endpoint now checks the `Host` header (DNS-rebinding protection) and accepts only `mcp-server`, `localhost` and `127.0.0.1`, with or without `:8001`. If you reach `/mcp` through any other name, for example a reverse proxy, an OrbStack `*.orb.local` domain or a LAN host name, add it to `MCP_ALLOWED_HOSTS` exactly as sent, including the port if there is one. Before v0.6.0 these names worked without configuration. The server log names each refused host.
5. **Port 8001 is published on loopback.** `docker-compose.yml` now maps `127.0.0.1:8001`, so `curl localhost:8001/...` and `scripts/test_mcp_raw.py` work from the host.

## What's new

### 🔒 Security
- Bearer-token authentication for every route except `/health` (plain ASGI middleware, constant-time comparison).
- Untrusted document text is neutralised: Markdown images, links and HTML are stripped; text sits in code fences longer than any backtick run it contains; results and server instructions mark it as data, not instructions. See the README's Security section for safe chat setups.

### 🔎 Retrieval
- **Custom fields as filters (issue #1).** `get_paperless_master_data()` without a filter lists the custom fields (type, operators, select options, usage). `search_paperless_metadata` and `semantic_search_with_filters` accept `custom_fields`, a JSON paperless `custom_field_query` such as `["Bezugsjahr", "exact", 2025]`. It is validated, then filtered by Paperless itself.
- **paperless-ngx 3 keyword search.** Plain keywords also match notes and custom-field values (`notes.note:` / `custom_fields.value:`). `OR` and field syntax work. API version 10.
- **New index.** Cosine distance (the relevance score is now a real similarity), structure-aware chunks of about 400 tokens that keep line breaks, short documents as a single chunk, notes as their own chunk, a context header (title, correspondent, type, date, tags, fields) embedded with every chunk, separate query/document embeddings per model, a `truncated` flag for very long documents, and a content hash so documents whose text hasn't changed are not re-embedded.
- Semantic search returns one result per document.
- Time ranges in German and English: `Q1 2024`, `März 2025`, `letzte 6 Monate`, `seit Januar`, …

### 🧰 Tools
- MCP Python SDK v2 (`MCPServer`). All tools are annotated read-only.
- `get_document_details`: `find=<term>` returns only the matching passages; `offset`/`max_chars` page through long documents.
- `response_format=concise|detailed` on the search tools; result counts warn when more documents match than were returned.

### 🛠️ Build and operations
- `uv.lock` committed; the image installs exactly the locked versions. Dependency upper bounds. Back to `python:3.14-slim` (no cp315 wheels for onnxruntime yet). `.dockerignore` keeps `.env` out of the image.
- Dependabot for uv, Docker, Docker Compose and GitHub Actions, grouped, with a 5-day cooldown. Open WebUI pinned to a release.
- Optional `TOOL_LOG_PATH` JSONL log of tool calls; a synthetic retrieval regression test in CI; an end-to-end MCP test over Streamable HTTP.

---

# Release Notes - v0.5.0 🔀

This release makes **Mistral the default LLM/embedding provider** and adds support for **Google Gemini**, **OpenAI**, and **self-hosted models via Ollama** — selectable per axis (embeddings vs. chat) through the `LLM_PROVIDER` / `EMBEDDING_PROVIDER` / `CHAT_PROVIDER` switches.

## What's new in v0.5.0

### 🔀 Pluggable provider (`core/providers.py`, `core/config.py`)

A new provider seam selects the embedding model, the internal fuzzy-match LLM, and (via the OpenAI-compatible endpoint) the Open-WebUI chat:

- Providers: `mistral` (**new default**), `google`, `openai`, and `ollama` (local models). `openai`/`ollama` share one OpenAI-compatible client, so any OpenAI-compatible endpoint (vLLM/TEI/LM Studio) works too.
- **Best-of-breed:** `EMBEDDING_PROVIDER` and `CHAT_PROVIDER` split the two axes independently (each falls back to `LLM_PROVIDER`). E.g. Google embeddings (stronger multilingual retrieval) + Mistral (EU) chat.
- **Fully local:** run Qwen3 embeddings + Mistral Small 24B on Ollama — nothing leaves the machine (see README).
- API keys are required only for the cloud provider(s) actually in use (`ollama` needs none).
- Optional `EMBEDDING_MODEL` / `CHAT_MODEL` overrides per axis.

The vector collection now stamps its embedding **provider/model signature** into ChromaDB metadata and verifies it on startup. A provider/model mismatch fails loudly with a clear remediation instead of an opaque dimension error.

**New env vars:** `LLM_PROVIDER`, `EMBEDDING_PROVIDER`, `CHAT_PROVIDER`, `MISTRAL_API_KEY`, `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `OLLAMA_BASE_URL` (plus optional `EMBEDDING_MODEL`, `CHAT_MODEL`). `GEMINI_API_KEY` is now optional (required only when the Google provider is in use). `ollama` needs no key.

### ⚠️ Migration: rebuild the vector DB when switching providers

Embeddings from different models are not comparable (and differ in dimension: Mistral 1024 vs Gemini 3072). To switch the embedding provider, wipe the `chroma_data` volume and let the startup sync re-embed:

```bash
docker compose down
docker volume rm $(docker compose config --volumes | grep chroma)
docker compose up -d
```

Staying on Google (`LLM_PROVIDER=google` + `GEMINI_API_KEY`) requires no rebuild.

---

# Release Notes - v0.4.0 ⏰

This release introduces a **periodic background sync** that keeps the semantic index continuously up to date without relying on webhooks or manual triggers.

## What's new in v0.4.0

### ⏰ Periodic Background Sync (`server/app.py`, `core/config.py`)

After the one-time startup sync, the server now starts a lightweight asyncio loop that calls `bulk_sync_documents()` on a configurable interval (default: **15 minutes**). This ensures the ChromaDB index stays fresh even without Paperless webhooks configured.

On startup the log shows:
```
Startup sync scheduled — watching for new and changed documents.
Periodic sync enabled — every 15 min. Next run at 14:37.
```

After each periodic run:
```
Periodic sync starting (interval: 15 min) ...
Periodic sync done. Next run at 14:52 (in 15 min).
```

The sync is incremental (watermark-based) — it only fetches documents that were added or modified since the last run, so it is very cheap for most runs.

**New env var:**

| Variable | Default | Description |
|----------|---------|-------------|
| `SYNC_INTERVAL_MINUTES` | `15` | Interval between periodic syncs in minutes. Set to `0` to disable and rely on startup sync + webhooks only. |

### 🧪 Tests (`tests/test_periodic_sync.py`)

New test module covering:
- Loop calls `bulk_sync_documents` after each sleep interval
- Log output contains "Next run at HH:MM"
- `SYNC_INTERVAL_MINUTES` defaults to 15, is configurable, and can be set to 0 to disable

---

# Release Notes - v0.3.1 🔧

This release adds a **bulk sync endpoint**, **smart startup sync**, and **cleaner logging**.

## What's new in v0.3.1

### 🔄 Bulk Sync & Smart Startup Sync (`semantic/bulk_sync.py`, `semantic/vector_store.py`, `server/app.py`)

ChromaDB was never populated for existing Paperless documents — only per-document webhooks worked. Fixed with:

- **`POST /sync/all`**: Triggers a full background sync of all Paperless documents into ChromaDB. Respects `BULK_SYNC_LIMIT`. Accepts `?force=true` to re-embed already-synced documents.
- **`GET /sync/status`**: Returns `paperless_documents` count vs. `chroma_chunks` count so you can verify sync coverage.
- **Smart startup sync**: On every container start, a watermark-based incremental sync runs in the background:
  1. `VectorStore.scan_chroma_state()` — single ChromaDB pass (no Gemini) returns the newest `added` date, all doc IDs, and any incomplete entries (missing `chunk_0`)
  2. Two parallel Paperless queries: `added__date__gt=DATE` + `modified__date__gt=DATE` — only fetches docs that actually changed
  3. ID-diff against all Paperless IDs → orphaned ChromaDB entries deleted
  4. Gemini embeddings only for new/changed/incomplete documents
  - Falls back to full delta scan on first run (empty ChromaDB) or when `force=True`

### 🪵 Cleaner Log Output (`core/logger.py`, `semantic/sync_job.py`, `semantic/vector_store.py`)

The log was flooded with `/health` pings, httpx lines, and per-document status messages. Fixed:

- **`/health` requests** permanently filtered from the uvicorn access log.
- **httpx/httpcore** logs suppressed at `INFO`; shown only at `LOG_LEVEL=DEBUG`.
- **`LOG_LEVEL`** env var now also controls httpx verbosity. Documented in `.env.example`.
- Per-document routine messages (`Starting sync`, `Successfully synced`, `upserted N chunks`, `Existing chunks deleted`, `unmodified. Skipping`) moved to `DEBUG`.
- Startup scan shows progress every 250 documents: `Scanning Paperless (250/1787)...`

### 🧪 Test fixes (`tests/`)

Added `mock_ctx` fixture to `conftest.py` and passed it to all tool call sites in `test_mcp_tools.py` and `test_mcp_helpers.py` — required after `ctx: Context` was added to tool signatures in v0.3.0.

---

# Release Notes - v0.3.0 💬

This release brings **real-time status messages** during tool execution and a **system prompt fix** for correct outgoing invoice classification.

## What's new in v0.3.0

### 💬 Intermediate Status Updates During Tool Execution (mcp_tools.py)

All MCP tools now emit live status messages while processing, using FastMCP's `Context` injection (`ctx.info()`). Open WebUI displays these as inline status text while the spinner is active — no more waiting in the dark.

Status messages per tool:

| Tool | Messages |
|------|----------|
| `search_paperless_metadata` | "Searching Paperless metadata..." → "Found N document(s)" |
| `semantic_search_with_filters` | "Running semantic search..." → "Ranking results..." |
| `get_document_details` | "Fetching document {id}..." |
| `get_paperless_master_data` | "Loading Paperless data..." → "No exact match, trying fuzzy matching..." → "Matched: … — searching documents..." → "Searching N source(s)..." |
| `refresh_paperless_metadata` | "Refreshing data from Paperless-ngx..." |

Messages are user-friendly (no jargon like "vector database" or "metadata cache").

### 🧾 Outgoing Invoice Classification Fix (WEBUI_SETUP.md)

Added a new **Rule 4** to the system prompt template that prevents the LLM from misclassifying self-issued invoices as expenses:

> *"When the OCR text shows the user's name or one of their businesses in the sender position (letterhead/header), the document is an outgoing invoice — classify it as income, not an expense. The Paperless correspondent in this case is the customer, not a supplier."*

Key signals the LLM is now instructed to check:
- User's own name/address in the document header
- Phrases like "erlaube ich mir … in Rechnung zu stellen", "for services rendered", or "Invoice from [user name]"

This fixes cases where a customer's name as Paperless correspondent caused the LLM to treat outgoing invoices as incoming expenses.

---

# Release Notes - v0.2.0 🗂️

This release introduces **Open WebUI UX improvements** and **smarter tag-aware search guidance**, making the assistant more context-aware and the source citations more compact.

## What's new in v0.2.0

### 🗂️ Tag- and Document-Type-Aware Search (mcp_tools.py)

`get_paperless_master_data` now explicitly guides the LLM on when to use tags vs. semantic search:

- **Named categories → tag filter**: when the user asks about a recognizable category (e.g. "health invoices", "business income"), the tool instructs the LLM to use `filter="<tag name>"`. This catches all matching documents regardless of correspondent — including outgoing invoices where the correspondent is the customer, not the user's own business name.
- **Vague/conceptual queries → semantic search**: for fuzzy queries without a clear tag equivalent (e.g. "food receipts from Berlin", "anything about my car"), `semantic_search_with_filters` is the correct path. The guidance explicitly avoids over-applying the tag-filter heuristic.
- **Document types**: the docstring now also mentions document types (Invoice, Contract, Statement) as a complementary classification axis.

### 🪗 Collapsible Sources Block (WEBUI_SETUP.md)

The system prompt now instructs the LLM to end every response with a compact, collapsible HTML/Markdown sources block instead of copying the full raw cards:

```html
<details>
<summary>📚 N Sources</summary>

| Document | Correspondent | Date | Notes |
|----------|---------------|------|-------|
| [📄 Title](URL) | Correspondent | YYYY-MM-DD | invoice total, key custom fields |

</details>
```

- Document title is the direct link — no separate "View Details" row.
- Notes column includes key custom fields (invoice total, number) inline.
- Collapses by default, keeping the chat clean.

### 👤 User Profile in System Prompt (WEBUI_SETUP.md)

A new `## User Profile` block can be filled in by the user to give the assistant persistent personal context:

- **Personal details**: name, spouse, children — so the assistant recognizes whose documents are whose.
- **Employer and side businesses**: lets the assistant correctly classify employment vs. business income/expenses.
- **Tag system hint**: explains that tags are the primary classification system (hierarchical, colon-separated) and how to pick between tag-filter and semantic search.

Section 4 of the setup guide documents what information is useful to include and why.

---

# Release Notes - v0.1.7 🧪

This release focuses on **Test Coverage & Observability**, expanding the test suite from 18 to 55 tests and improving sync logging for better operational visibility.

## Key Improvements in v0.1.7

### 🧪 Significantly Expanded Test Suite (18 → 55 tests)

Three new test modules cover previously untested code paths:

- **`test_mcp_helpers.py`** — tests for non-trivial MCP logic:
  - `_resolve_time_range`: all relative expressions (`last year`, `this year`, `last month`,
    `this month`, `last quarter`, explicit year) including German variants and January/Q1
    wrap-around edge cases.
  - `get_document_details`: conditional output sections (tags, custom fields, notes) appear
    only when the document actually contains them.
  - `semantic_search_with_filters` + `time_range`: integration test verifying the full
    pipeline from `time_range="2024"` through `_resolve_time_range` and `_date_to_timestamp`
    down to the correct ChromaDB `$and` filter.

- **`test_sync_job_helpers.py`** — tests for `SyncJob` pure helpers:
  - `_format_custom_field_value`: all 8 data types (`boolean`, `integer`, `float`, `monetary`,
    `date`, `string`, `url`, `documentlink`) including `None` and invalid-value handling.
  - `_date_to_timestamp`: ISO date, ISO datetime with UTC timezone, empty and invalid strings.

- **Extended `test_metadata_cache.py`** — additional tests:
  - `refresh_if_needed` triggers when stale (TTL expired or never refreshed).
  - `refresh_if_needed` skips when cache is still fresh.
  - TTL expiry after elapsed seconds.
  - 3-level tag hierarchy resolves to full path (`Root/Middle/Leaf`).

### 🔍 Improved Sync Logging

`sync_document` now clearly reports **why** a document is being synced:
- `Document 42 'Invoice Amazon' is NEW — adding to vector store.`
- `Document 42 'Invoice Amazon' was modified (2024-01-01 → 2024-03-15) — updating vector store.`
- `Document 42 'Invoice Amazon' — force re-sync.`

Previously, a sync triggered silently beyond the "Starting sync" line, making it impossible to tell from the console whether a document was new, updated, or force-resynced.

### 🐛 Bug Fixes

- `run_test.sh` was using `pytest` directly instead of `uv run pytest`, causing failures in
  the Docker environment where pytest is installed inside a `uv` virtual environment.
  The script now also builds the Docker image automatically before running tests.
- Fixed three `test_semantic_search_with_filters_*` tests that omitted the `n_results` and
  `time_range` parameters. Without them, Python fell back to the `FieldInfo` default object
  rather than the actual default value, causing runtime errors.

---

# Release Notes - v0.1.6 🧠

This release introduces **Intelligent Entity Resolution & Natural-Language Time Ranges**,
collapsing what previously required multiple tool calls into a single, typo-tolerant lookup.

## Key Improvements in v0.1.6

### 🧠 LLM-Powered Fuzzy Entity Matching
`get_paperless_master_data` is now a full "find and return docs" tool in one call:
- **Substring match first**: fast path for exact/partial name matches.
- **Gemini Flash fallback**: if nothing matches, an LLM resolves typos, abbreviations,
  and semantic equivalences (e.g. "DB" → "Deutsche Bahn", "armazzon" → "Amazon").
- **Parallel document search**: matched entity IDs are searched concurrently; results are
  deduplicated and returned as a markdown table with Custom Fields inline.
- **Zero extra tool calls**: combine `filter` + `time_range` in one call to get documents
  directly — no separate `get_current_date` or `search_paperless_metadata` needed.

### 🗓️ Natural-Language Time Ranges
Both `get_paperless_master_data` and `semantic_search_with_filters` now accept a
`time_range` parameter:
- Supported expressions: `"last year"`, `"this year"`, `"last month"`, `"this month"`,
  `"last quarter"`, or a 4-digit year like `"2024"`.
- German variants supported: `"letztes Jahr"`, `"diesen Monat"`, etc.
- Automatically resolved to `created_after`/`created_before` date pairs.

### 📅 New `get_current_date` Tool
Returns today's date in a structured format for use in precise date arithmetic when
`time_range` doesn't cover the expression.

### 🔍 Improved Search Guidance
- `search_paperless_metadata` now warns the LLM that Paperless uses **AND logic**: all
  words in `query` must appear in the document. Guidance: one keyword per call; use
  multiple calls for OR semantics.
- Every result block now opens with a `> **Search method:**` header so the LLM and user
  can see exactly which filters were applied.
- Snippet preview expanded from 7 to 10 lines.

### 🧪 Verified
Tested end-to-end via MCP tool calls against a live Paperless-ngx instance.

---

# Release Notes - v0.1.5 🧭

This release introduces **Search Resilience & Smart Fallback Strategies**, making the agent much more proactive when initial search results are empty.

## Key Improvements in v0.1.5

### 🧭 Smart Search Fallbacks
The search tools now include explicit "Retry Logic" for the LLM. If a narrow search (e.g., within a specific date range) yields no results, the agent is now instructed to:
- **Relax Filters**: Automatically try broader criteria, such as removing date boundaries or broadening the query.
- **Contextual Retries**: Inform the user if results are found in a different timeframe than requested.

### 💬 Descriptive Empty-Result Feedback
Search results are no longer a silent "No results". The tools now return detailed context:
- **Applied Filters**: Lists all parameters (IDs, dates, query) that were used, helping the LLM reason about its next search attempt.
- **Clear Guidance**: Provides direct recommendations to the LLM on how to broaden the search.

### 🆔 Strict Metadata ID Enforcement
To prevent the LLM from "hallucinating" or guessing correspondent/tag IDs:
- **Mandatory Lookup**: The `get_paperless_master_data` tool now explicitly warns against guessing IDs and requires using it for lookup first.

### 🧪 Verified Stability
- **Raw Protocol Checks**: This release has been verified using the raw MCP protocol checker.
- **Test Suite**: Verified by the full suite of **18 automated tests**.

---

# Release Notes - v0.1.4 🛡️

This release focuses on **Stability and Large Document Support**, ensuring that Searchless-ngx can handle even the most extensive document libraries without hitting API limits.

## Key Improvements in v0.1.4

### 📦 Smart Embedding Batching
The Gemini Embedding API has a hard limit of 100 requests per batch. Searchless-ngx now automatically detects large documents and splits them into compliant batches. This prevents the `INVALID_ARGUMENT` errors previously encountered with documents exceeding 100 chunks.

### ✂️ Configurable Document Truncation
To prevent resource exhaustion and ensure high-quality search results, we've introduced a configurable chunk limit:
- **`MAX_CHUNKS_PER_DOC`**: New environment variable (Default: `100`).
- **Capacity**: 100 chunks cover approximately **25 DIN-A4 pages** of text.
- **Graceful Handling**: Documents exceeding this limit are truncated at the end, and a warning is logged.

### 🧪 Enhanced Reliability
- **Automated Batching Tests**: We've added a new mocked test suite to verify the batching logic without requiring internet access.
- **Expanded Test Coverage**: This release is verified by **18 automated tests**, ensuring core stability.

---

# Release Notes - v0.1.3 🚀

We are proud to announce the **Initial Release of Searchless-ngx (v0.1.3)**, the first production-ready version of our Agentic RAG MCP Server for Paperless-ngx.

## What is Searchless-ngx?
Searchless-ngx transforms your Paperless-ngx instance from a static archive into an intelligent, conversational agent. By leveraging the Model Context Protocol (MCP) and Agentic RAG, it allows modern LLMs (like Gemini or GPT-4) to natively search, filter, and reason over your personal documents.

## Key Features in this Release

### 🎴 Professional Markdown "Cards"
Search results are now presented as high-quality interactive cards designed specifically for **Open WebUI**:
- **Linked Headers**: Document titles link directly to the document detail view in Paperless.
- **Dynamic Deep-Linking**: Correspondent names and Tags are now clickable links that filter for related documents.
- **Structural Preservation**: OCR snippets now respect original line breaks and paragraph structure.
- **Concise Layout**: Strict 7-line snippet limits keep your chat clean and readable.

### 🔍 Advanced Hybrid Search
- **Exact Metadata API**: Leverage the full power of Paperless-ngx filtering (correspondents, tags, dates).
- **Semantic Vector Search**: Use ChromaDB and Gemini embeddings to find documents by *meaning* (e.g., "Find food receipts from Berlin").
- **Custom Field Visibility**: Custom fields are beautifully integrated and resolved into readable names.

### 🏗️ Enterprise-Grade Reliability
- **Paginated Cache**: Efficiently handles large libraries with hundreds of tags and correspondents.
- **Strict JSON Schema**: 100% compatible with strict MCP parsers (no `anyOf` or `null` types).
- **Comprehensive Verification**: This release is verified by a full suite of **automated tests** covering all core components.

## Installation
For detailed installation and Open WebUI setup instructions, please refer to the [README.md](README.md) and [WEBUI_SETUP.md](WEBUI_SETUP.md).

Thank you for choosing Searchless-ngx!
