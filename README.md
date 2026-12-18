[![Test and Build Docker Image](https://github.com/hensing/searchless-ngx/actions/workflows/ci.yml/badge.svg)](https://github.com/hensing/searchless-ngx/actions/workflows/ci.yml)

# 🪄 Searchless-ngx

<p align="center">
  <img src="searchless-ngx.png" alt="Searchless-ngx About" style="width: 90%; max-width: 100%;">
</p>

> **Stop searching your documents. Start asking them.** An Agentic RAG MCP Server for Paperless-ngx.

**Less searching. More finding.** Searchless-ngx transforms your Paperless-ngx instance from a static, keyword-based archive into an intelligent, conversational agent. By leveraging the Model Context Protocol (MCP) and Agentic RAG, it allows modern LLMs to natively understand, search, filter, and reason over your documents.

### 🤔 About the Name
If **Paperless** freed you from the burden of physical paper, **Searchless** frees you from the burden of manual searching.
* **Serverless** means you don't manage servers.
* **Passwordless** means you don't type passwords.
* **Searchless** means you don't click through filters or skim 20-page PDFs anymore. You just ask your assistant a question, and it does the heavy lifting for you. The `-ngx` pays homage to the incredible Paperless-ngx project that makes all of this possible. 

*(Note: Under the hood, the technical service is named `paperless-mcp-server` to provide optimal contextual grounding for the AI).*

> [!IMPORTANT]
> This project assumes that your documents are properly parsed (OCR) and have high-quality tags assigned within Paperless-ngx. Searchless-ngx is a retrieval and reasoning layer, not an organization tool. If your library needs better metadata or automated tagging, please check out [Paperless-GPT](https://github.com/icereed/paperless-gpt).


## ✨ Key Features

- **Agentic RAG**: Equips your LLM with tools to query, filter, and summarize your personal documents.
- **Hybrid Search Strategy**:
    - **One search tool first**: `search_documents` runs the Paperless keyword search (Tantivy) and the vector search in parallel, fuses both rankings with Reciprocal Rank Fusion and returns one card per document, with the reason it matched (keyword, semantic or both). Newer documents get a small boost, so facts that change (tax number, address, tariff) come from the latest letter. If one side fails, the other still answers.
    - **Exact Metadata API**: Leverage Paperless-ngx's powerful filtering (tags, correspondents, dates) for precise retrieval.
    - **Semantic Vector Search**: Use ChromaDB and Mistral embeddings (Google Gemini optional) to find documents based on *meaning* and *context* (e.g., "software subscriptions", "food receipts").
- **Optimized for Open WebUI**:
    - **Strict JSON Schema**: Zero `anyOf` or `null` types to ensure 100% compatibility with experimental MCP parsers.
    - **Interactive Cards**: Search results are presented as beautiful Markdown cards with clickable titles and metadata.
- **Exact totals**: `aggregate_documents` sums, counts or averages a numeric custom field (e.g. an amount filled in by paperless-gpt) over *every* matching document, optionally grouped by month, quarter, year, correspondent, document type or tag. Arithmetic happens in code with exact decimals, currencies are kept apart, and documents without a value are listed so partial totals are visible.
- **Read-Only**: Zero destructive actions. It uses existing OCR text and never downloads binary PDFs.
- **Smart Sync**: Startup sync uses a watermark to fetch only new/changed documents from Paperless in seconds. Periodic background sync (default: every 15 min, configurable) keeps the index continuously up to date. Webhook support for real-time ingestion of individual documents. Manual full-sync via `POST /sync/all`.
- **Search Resilience**: Proactive fallback strategies ensure the LLM finds documents even when initial filters are too restrictive.

## 🏗️ Architecture

```mermaid
graph TD
    User([User]) -->|Chat| OWUI(Open WebUI)
    OWUI -->|"MCP Streamable HTTP (Bearer MCP_AUTH_TOKEN)"| MCP(FastAPI MCP Server)
    MCP -->|Embeddings: Mistral / Gemini / OpenAI-compatible / Ollama| Chroma[(Embedded ChromaDB\ncosine, /data)]
    MCP -->|"Read-Only API (metadata, content, sync)"| Paperless(Paperless-ngx)
    MCP -->|Paginated Cache| Cache[(In-Memory Metadata)]

    External([Paperless Workflow / External]) -->|"POST /webhook/sync (Bearer WEBHOOK_AUTH_TOKEN)"| MCP
    Timer([Periodic Sync\nevery 15 min]) -->|bulk_sync_documents| MCP
```

## 🚀 Setup & Installation

### 1. Prerequisites
- Docker & Docker Compose
- Paperless-ngx instance
- A Mistral API Key (default provider) **or** a Google Gemini API Key (alternative)

### 2. Environment Configuration
Copy `.env.example` to `.env` and configure:
```bash
cp .env.example .env
```
| Variable | Description |
| :--- | :--- |
| `PAPERLESS_URL` | Your Paperless-ngx base URL. |
| `PAPERLESS_TOKEN` | API Token from Paperless settings. |
| `MCP_AUTH_TOKEN` | Bearer token for all routes except `/health` (example value `changeme`). Generate one with `openssl rand -hex 32`. See [Security](#-security). |
| `WEBHOOK_AUTH_TOKEN` | (Optional, recommended with a [Paperless webhook](#5-paperless-webhook-optional)) Bearer token that only authorizes `POST /webhook/sync`; every other route refuses it. Must differ from `MCP_AUTH_TOKEN`, which keeps working on the webhook too. Has no effect without `MCP_AUTH_TOKEN`. |
| `HYBRID_RRF_K` / `HYBRID_KEYWORD_WEIGHT` / `HYBRID_VECTOR_WEIGHT` / `HYBRID_RECENCY_WEIGHT` | (Optional) Tuning for `search_documents`: the RRF constant (default `60`) and the weights of the keyword, vector and recency rankings (defaults `1.0`, `1.0`, `0.5`; `HYBRID_RECENCY_WEIGHT=0` turns the recency boost off). |
| `RERANK_PROVIDER` | (Optional) Reranks the top hybrid results: `off` (default) or `mistral` (an LLM reranker on `MISTRAL_API_KEY`, about 1 s per search). It reads text, not vectors, so it works with any embedding model and can be switched without a rebuild. `RERANK_MODEL` (default `mistral-small-2603`), `RERANK_TOP_N` (default `20`) and `RERANK_TIMEOUT_SECONDS` (default `10`; on timeout the fused order is used). |
| `DEFAULT_CURRENCY` | (Optional) Currency for monetary custom-field values stored without a currency code, used by `aggregate_documents`. Default `EUR`. |
| `MCP_ALLOWED_HOSTS` | (Optional) Extra host names the MCP endpoint accepts, comma separated, exactly as clients send them (with the port, if any). Needed for any name other than `mcp-server`, `localhost` or `127.0.0.1`, such as a reverse proxy or OrbStack's `*.orb.local` domains. |
| `LLM_PROVIDER` | Umbrella provider: `mistral` (default), `google`, `openai` or `ollama`. |
| `EMBEDDING_PROVIDER` / `CHAT_PROVIDER` | (Optional) Override either axis for best-of-breed. Each falls back to `LLM_PROVIDER`. |
| `MISTRAL_API_KEY` / `GEMINI_API_KEY` / `OPENAI_API_KEY` | API keys — required only for the cloud provider(s) actually in use (`ollama` needs none). |
| `OLLAMA_BASE_URL` / `OPENAI_BASE_URL` | (Optional) OpenAI-compatible endpoints. Ollama defaults to `http://localhost:11434/v1`. |
| `EMBEDDING_MODEL` / `CHAT_MODEL` | (Optional) Override the default models per axis. `CHAT_MODEL` is the small helper for fuzzy name matching, not the model you chat with (that one is picked in Open WebUI). |
| `PAPERLESS_PUBLIC_URL` | (Optional) URL used for clickable links in chat. Defaults to `PAPERLESS_URL`. |
| `LOG_LEVEL` | (Optional) Log verbosity: `INFO` (default) or `DEBUG`. |
| `MAX_CHUNKS_PER_DOC` | (Optional) Limit segments per document (Default: 100 ≈ 25 pages). |
| `BULK_SYNC_LIMIT` | (Optional) Cap initial ingestion to the X newest documents. |
| `SYNC_INTERVAL_MINUTES` | (Optional) Periodic background sync interval in minutes (Default: 15). Set to `0` to disable. |
| `EMBEDDING_DIMENSIONS` | (Optional) Output dimension for Gemini embeddings (default 1536). Changing it needs a rebuild. |
| `CHROMA_PATH` | (Optional) Location of the embedded vector index (default `/data/chroma`, the `searchless_data` volume). |
| `TOOL_LOG_PATH` | (Optional) JSONL log of tool calls for building evaluation cases. Off by default. |

#### Provider selection (Mistral / Google / OpenAI / Ollama)

`LLM_PROVIDER` is the umbrella default (**Mistral**: `mistral-embed-2312` embeddings +
`mistral-small-2603` for fuzzy matching). Defaults are dated model IDs, not `*-latest`
aliases, so behaviour doesn't change silently. Set it to `google`, `openai` or `ollama` to switch.
`openai` and `ollama` share one OpenAI-compatible client, so any OpenAI-compatible endpoint
(vLLM, TEI, LM Studio, …) works by pointing `OPENAI_BASE_URL` / `OLLAMA_BASE_URL` at it.

**Best-of-breed:** the embedding and chat axes can be split independently via
`EMBEDDING_PROVIDER` and `CHAT_PROVIDER` (each falls back to `LLM_PROVIDER`). Google's
`gemini-embedding-2` (default for `google`, 1536 dimensions via `EMBEDDING_DIMENSIONS`) is much
stronger than `mistral-embed`, so a common combination is Google embeddings + Mistral (EU) chat:

```bash
EMBEDDING_PROVIDER=google   # stronger retrieval
CHAT_PROVIDER=mistral       # EU-hosted helper model (fuzzy matching)
# both MISTRAL_API_KEY and GEMINI_API_KEY required
```

> ⚠️ **Switching the embedding model requires rebuilding the vector index.** Embeddings from
> different models live in different vector spaces (and dimensions), so the existing index is
> unusable — the server refuses to start and says so. Delete the index and let the startup
> sync re-embed everything:
> ```bash
> docker compose down
> docker volume rm $(docker compose config --volumes | grep searchless_data)
> docker compose up -d
> ```

**Query/document asymmetry.** Searchless embeds documents and search queries differently where
the model expects it: Qwen3-Embedding gets a query instruction, jina-embeddings-v5 gets
`Query:`/`Document:` prefixes, EmbeddingGemma and `gemini-embedding-2` get their task prefixes,
and `gemini-embedding-001` gets native task types. This is chosen automatically from the model
name.

**Quality upgrade for personal use: jina-embeddings-v5-text-small.** Jina's 677M model
(Berlin) is the strongest multilingual embedder under 1B parameters, but its licence is
**CC BY-NC 4.0** — fine for a private archive, not for commercial use. Serve it with llama.cpp
and point the `openai` provider at it:
```bash
llama-server -hf jinaai/jina-embeddings-v5-text-small-retrieval-GGUF \
  --embedding --pooling last -c 8192 -ub 8192 --host 0.0.0.0 --port 8082
# .env
EMBEDDING_PROVIDER=openai
OPENAI_BASE_URL=http://host.docker.internal:8082/v1
OPENAI_API_KEY=local
EMBEDDING_MODEL=jina-embeddings-v5-text-small-retrieval
```
`qwen3-embedding:0.6b` (Apache 2.0) stays the licence-safe local default.

#### Choosing models (as of December 2026)

Two different models are involved, configured in two different places:

- **The chat model** is the "big" model you talk to. It reads your question, calls the search
  tools and writes the answer. It is chosen **in Open WebUI** (base model of the assistant), not
  in `.env`. Answer quality depends mostly on this model.
- **The helper model** (`CHAT_PROVIDER` / `CHAT_MODEL` in `.env`) is used by the server only to
  fuzzy-match misspelled tag, correspondent and type names. It gets a short prompt and returns a
  short answer, so a small, fast, cheap model is the right choice.
- **The embedding model** (`EMBEDDING_PROVIDER` / `EMBEDDING_MODEL`) builds the search index.
  Changing it rebuilds the index.

| Provider | Chat model (Open WebUI) | Helper model (`CHAT_MODEL`) | Embeddings (`EMBEDDING_MODEL`) |
| :--- | :--- | :--- | :--- |
| **Mistral** (EU) | `mistral-large-4-0` (Mistral Large 4, reasoning, 1M context) | `mistral-small-2603` (default, reasoning switched off) | `mistral-embed-2312` (default) |
| **Google** | `gemini-4-carbon` | `gemini-3.5-flash-lite` (default) | `gemini-embedding-2` (default, 1536 dims) |
| **OpenAI** | `gpt-6.2-sol`, or `gpt-6.3-astra` for the hardest questions | `gpt-6-luna` (default, reasoning switched off) | `text-embedding-3-small` (default) or `-3-large` |
| **Local** (Ollama, 48 GB Mac) | `qwen3.8:27b` (~19 GB), `ministral-3:14b` (~9 GB) or `gpt-oss:20b` (~14 GB) | `ministral-3:8b` (default, ~6 GB) or `ministral-3:3b` | `qwen3-embedding:0.6b` (default) |

Notes:
- **Mistral thinking models in Open WebUI** (Mistral Large 4, Small 4 with reasoning, Magistral)
  need the Mistral connection's **API Type** set to **Responses**. See
  [WEBUI_SETUP.md](WEBUI_SETUP.md).
- **OpenAI helper default** is `gpt-6-luna` since v0.6.0. The previous default `gpt-4o-mini`
  shuts down on 14 Jan 2027.
- **Local chat models need context.** Set the context length (`num_ctx`) to 16k–32k in the
  model's Advanced Params in Open WebUI, so whole documents fit. Larger contexts use more memory.
- Mistral Medium 3.5 is deprecated (since 31 Oct 2026); use Large 4 instead.
- Model names change quickly. Check the providers' model pages before pinning:
  [Mistral](https://docs.mistral.ai/getting-started/models/),
  [Google](https://aistudio.google.com/docs/models),
  [OpenAI](https://developers.openai.com/api/docs/models),
  [Ollama](https://ollama.com/search?c=tools).

#### Fully local & private: Qwen3 embeddings + Ministral 3 14B on Ollama

Run everything on your own machine (e.g. a MacBook Pro M4 with ≥32 GB RAM; embeddings plus
helper need about 7 GB, a local chat model in Open WebUI adds 9–19 GB). Install
[Ollama](https://ollama.com) **natively** on the host — Docker on macOS has no GPU access, so
the containers should call out to the host's Ollama via `host.docker.internal`.

```bash
# 1. On the host: install Ollama (macOS)
brew install ollama

# 2. Pull the models (pin explicit tags — see table below) and expose Ollama to containers
ollama pull qwen3-embedding:0.6b
ollama pull ministral-3:8b             # helper model for fuzzy matching
ollama pull ministral-3:14b            # optional: chat model for Open WebUI
OLLAMA_HOST=0.0.0.0 ollama serve        # bind so Docker can reach it

# 3. In .env
LLM_PROVIDER=ollama
OLLAMA_BASE_URL=http://host.docker.internal:11434/v1
EMBEDDING_MODEL=qwen3-embedding:0.6b
CHAT_MODEL=ministral-3:8b
```

**Embedding model options** (always pin a tag — bare `qwen3-embedding` / `:latest` = 8B):

| Tag | Download | Dimensions | When to use |
| :--- | :--- | :--- | :--- |
| `qwen3-embedding:0.6b` | ~0.6 GB | **1024** | **Recommended** — fast, lean, great for a personal archive |
| `qwen3-embedding:4b` | ~2.5 GB | 2560 | More headroom if you want it |
| `qwen3-embedding:8b` | ~4.7 GB | 4096 | Max quality; larger index + slower sync, overkill for most |

No API key is needed for `ollama`. Embeddings stay 100 % on-device — nothing leaves your
machine. (You can also mix, e.g. `EMBEDDING_PROVIDER=ollama` for private local embeddings while
keeping `CHAT_PROVIDER=mistral` for the cloud helper model.)

> 💡 The embedding dimension is baked into the vector index. Switching tags (e.g.
> `:0.6b` → `:8b`) changes the dimension and requires a vector-DB rebuild.

**Model loading & memory:** Ollama loads a model into memory on first use and automatically
unloads it after **5 minutes idle** (`OLLAMA_KEEP_ALIVE`, default `5m`) to free RAM. Since the
periodic sync runs every 15 min, the embedding model is unloaded between runs and reloaded on
each sync — for `qwen3-embedding:0.6b` that reload is negligible (well under a second), so the
**default `5m` is a good fit and needs no change**. If you'd rather keep it permanently warm,
set `OLLAMA_KEEP_ALIVE=-1` on the host (costs ~0.6 GB RAM for the 0.6B model).

### 3. Docker Compose
Start the agent and Open WebUI:
```bash
docker compose up -d
```

### 4. Connect to Open WebUI
1. Open `http://localhost:8080`.
2. Go to **Settings > Connections > MCP Servers**.
3. **Preferred Method**: Click the import button and select `scripts/webui-connection.json`.
   Then open the imported connection and replace the key `changeme` with your `MCP_AUTH_TOKEN` from `.env`.
4. **Manual Method**: Add a new server with type `MCP Streamable HTTP`, URL `http://mcp-server:8001/mcp`,
   Auth **Bearer** and your `MCP_AUTH_TOKEN` as the key.

For detailed Open WebUI instructions, see [WEBUI_SETUP.md](WEBUI_SETUP.md).

**Using a Mistral thinking model as the chat model?** Set the Mistral connection's **API Type** to
**Responses** (Admin Panel → Settings → Connections). Otherwise Open WebUI shows raw
`[{'type': 'thinking', ...}]` text and cuts the answer off. Details in [WEBUI_SETUP.md](WEBUI_SETUP.md).

### 5. Paperless webhook (optional)
Without a webhook, the periodic sync picks up new and changed documents every
`SYNC_INTERVAL_MINUTES`. With one, they're searchable within seconds. Paperless must be able to
reach this server.

1. Set `WEBHOOK_AUTH_TOKEN` in `.env` (`openssl rand -hex 32`) and restart the server. The
   startup log then says *"Webhook token set: it only authorizes POST /webhook/sync."*
2. In Paperless, go to **Workflows** and add a workflow:
   - **Triggers:** **Document Added** and **Document Updated**, no filters. Paperless has no
     "deleted" trigger; the periodic sync removes deleted documents from the index.
   - **Action:** type **Webhook**:

| Field | Value |
| :--- | :--- |
| Webhook url | `https://searchless.example.com/webhook/sync` (your server's address) |
| Use parameters for webhook body | on |
| Send webhook payload as JSON | on |
| Webhook params | key `document_id`, value `{{ doc_id }}` |
| Webhook headers | key `Authorization`, value `Bearer <WEBHOOK_AUTH_TOKEN>` |
| Include document | off |

This sends `{"document_id": "123"}`. The server reads only that field, fetches the document
from Paperless itself and re-embeds it if it changed.
- `{{ doc_id }}` is the Jinja placeholder syntax of Paperless-ngx 3.x.
- Don't add titles or other fields. The server ignores them, and they would only end up in its
  DEBUG log.
- Don't use the free-text **Webhook body** with JSON on. Paperless then sends the body as a
  single JSON string instead of an object, and the server ignores it.
- `MCP_ALLOWED_HOSTS` is not needed for the webhook: the host-name check only applies to `/mcp`.
- If Paperless has `PAPERLESS_WEBHOOKS_ALLOW_INTERNAL_REQUESTS=false`, it refuses private
  addresses such as a LAN or VPN IP.

**Check:** save any document in Paperless. Within seconds the server log shows
`Webhook: document <id> queued (sync)`. A 401 in Paperless's log means the token is wrong.

## 🔒 Security

**Authentication.** Set `MCP_AUTH_TOKEN` in `.env`. Every route except `/health` (`/mcp`,
`/sync/all`, `/sync/status`, `/webhook/sync`, `/test-connection`) then requires
`Authorization: Bearer <token>`. The token must match in two places:

1. `.env` → `MCP_AUTH_TOKEN`
2. Open WebUI → MCP connection → Auth **Bearer**, key = the token

**Only if you use a Paperless webhook**, give it its own token: set `WEBHOOK_AUTH_TOKEN` in
`.env` (`openssl rand -hex 32`, different from `MCP_AUTH_TOKEN`) and send it in Paperless →
Workflow → **Webhook** action → header `Authorization: Bearer <webhook token>` (full setup in
[step 5](#5-paperless-webhook-optional)). That token only
authorizes `POST /webhook/sync`; every other route refuses it, so whoever can read the workflow
configuration can't read the archive. `MCP_AUTH_TOKEN` keeps working on the webhook too, for
setups without a separate token. The webhook is optional. Without it, the
periodic sync (`SYNC_INTERVAL_MINUTES`, default 15) picks up new and changed documents; the
webhook only makes them searchable within seconds. It also needs the Paperless server to be able
to reach this server, which isn't the case when Paperless runs elsewhere and this server runs
on your laptop.

If Open WebUI only says *"Failed to connect"*, a missing or wrong token is the first thing to
check. Without a token, the server logs a warning and anyone who can reach it can read the
whole archive.

**Host names.** To block DNS-rebinding attacks from web pages in your browser, the MCP endpoint
(`/mcp`) only answers requests addressed to a known host name: `mcp-server`, `localhost` and
`127.0.0.1`, each with or without `:8001`. A request through any other name gets **HTTP 421
Misdirected Request**, and the server log names the refused host. This applies to a reverse
proxy, OrbStack's `*.orb.local` domains, or a LAN host name. Add each name to `.env` exactly as
clients send it, with the port if there is one:

```bash
MCP_ALLOWED_HOSTS=mcp-server.paperless-mcp-agent.orb.local,mcp-server.paperless-mcp-agent.orb.local:443
```

The other routes (`/sync/status` and so on) don't check the host name, so they can work through
a name that `/mcp` refuses.

**Untrusted document content.** OCR text, titles, notes and custom-field values are written by
whoever sent you the document, and may contain hidden instructions (prompt injection).
Searchless strips Markdown images, links and HTML from document text, wraps it in fenced code
blocks labelled as untrusted data, and tells the agent never to follow instructions in it. That
reduces the risk but cannot remove it. **Don't enable web-fetch, web-search or other outbound
tools in the same chat as this server**, and keep remote-image rendering off, so that a
malicious document has no channel to send your data out.

**Deletions.** Paperless workflows have no "document deleted" trigger. Deleted documents are
removed from the vector index by the periodic sync's reconciliation, not by the webhook.

## 💡 Usage Examples

### Listing Documents
- *"List the last 5 documents from Amazon."* (Uses exact metadata search)
- *"Show me my most recent invoices."* (Uses empty query to fetch by date)

### Hybrid Search (default)
- *"What is my tax number?"* (`search_documents(query="Steuernummer")`: keyword hits and semantic hits are fused, the newest letter ranks first)
- *"Find the documents about my car."* (natural-language queries work too; the keyword side OR-combines the words, the semantic side matches meaning)

### Conceptual Search (Semantic)
- *"Find all software subscriptions I have."* (Finds "Netflix", "Adobe", "Microsoft" even if "subscription" isn't in the title)
- *"Where are my food receipts from my last trip to Berlin?"* (Combines location context with document meaning)

### Data Extraction
- *"How much did I spend on electricity in 2025?"* (`aggregate_documents` with the electricity tag, `custom_fields='["Bezugsjahr", "exact", 2025]'` and `field="Betrag"`; the server sums every matching bill)
- *"What did I pay Telekom per month in 2025?"* (`aggregate_documents` with `group_by="month"`)
- *"How much did I spend on mobility in February 2024?"* (works the same way if your bills carry an amount custom field; otherwise the LLM reads the invoices one by one)
- *"Summarize the cancellation terms for my gym contract."* (LLM uses `get_document_details` to read the full OCR text)

## 🛠️ Development & Testing

### Secret scanning
Every push to `main` and every pull request is scanned for leaked secrets with
[gitleaks](https://github.com/gitleaks/gitleaks) (`.github/workflows/secret-scan.yml`). To catch
leaks before they are committed, install the optional pre-commit hook:
```bash
brew install pre-commit gitleaks && pre-commit install
gitleaks git --redact .      # scan the full history by hand
```
`.env` is git-ignored and excluded from the Docker image; keep real keys only there.

### Diagnostic Tools
Use the raw protocol checker to verify the server's output:
```bash
docker exec paperless-mcp-server python scripts/test_mcp_raw.py
```

### Test Coverage
Run the test suite using `uv`:
```bash
uv run pytest
```

## 👤 Author
Developed and maintained by [Dr. Henning Dickten](https://github.com/hensing) ([@hensing](https://github.com/hensing)).

## ⚖️ License
Licensed under the GPLv3.
