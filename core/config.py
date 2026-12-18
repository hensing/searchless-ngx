
import os

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    paperless_url: str
    paperless_token: str

    # Umbrella default provider used for any axis that is not overridden below.
    # Supported: "mistral", "google", "openai", "ollama". Best-of-breed setups can
    # split the two axes:
    #   EMBEDDING_PROVIDER → vector-store embeddings (retrieval quality)
    #   CHAT_PROVIDER      → fuzzy-match chat call
    # Each falls back to LLM_PROVIDER when left unset.
    llm_provider: str = "mistral"
    embedding_provider: str | None = None
    chat_provider: str | None = None
    mistral_api_key: str | None = None
    gemini_api_key: str | None = None
    openai_api_key: str | None = None
    # Base URL override for the "openai" provider (e.g. another OpenAI-compatible host).
    openai_base_url: str | None = None
    # Ollama's OpenAI-compatible endpoint. In Docker use http://host.docker.internal:11434/v1
    ollama_base_url: str = "http://localhost:11434/v1"
    ollama_api_key: str | None = None
    # Optional model overrides. When None, the provider default is used
    # (see core/providers.py: PROVIDER_DEFAULTS).
    embedding_model: str | None = None
    chat_model: str | None = None
    # Output dimension for embedders that support truncation (Gemini). Default:
    # provider default (gemini-embedding-2 → 1536). Changing it needs a rebuild.
    embedding_dimensions: int | None = None

    # Optional parameters with defaults
    mcp_host: str = "0.0.0.0"
    mcp_port: int = 8001
    # Embedded ChromaDB storage directory (a Docker volume in compose).
    chroma_path: str = "/data/chroma"
    log_level: str = "INFO"
    bulk_sync_limit: int | None = None
    paperless_public_url: str | None = None
    # Maximum chunks per document (100 chunks ≈ 25 DIN-A4 pages)
    max_chunks_per_doc: int = 100
    # Periodic background sync interval in minutes (0 = disabled)
    sync_interval_minutes: int = 15

    # Bearer token required on every HTTP route except /health. Unset = no auth
    # (a warning is logged). Must match the Open WebUI connection and the
    # Paperless webhook header. Generate one with: openssl rand -hex 32
    mcp_auth_token: str | None = None
    # Optional second token for the Paperless webhook. It authorizes only
    # POST /webhook/sync, so the value stored in the Paperless workflow cannot
    # read the archive. MCP_AUTH_TOKEN stays valid on the webhook as well.
    webhook_auth_token: str | None = None
    # Extra Host header values accepted by the MCP transport (comma separated,
    # include the port, e.g. "searchless.example.com,10.0.0.5:8001").
    mcp_allowed_hosts: str = ""
    # Optional JSONL log of tool calls (query, filters, returned doc IDs, latency).
    # Off when unset. Contains your queries — keep it local.
    tool_log_path: str | None = None
    # Currency for monetary custom-field values stored without a code (e.g. "12.50"),
    # as Paperless shows them in its default currency. Used by aggregate_documents.
    default_currency: str = "EUR"
    # Hybrid search (search_documents): Reciprocal Rank Fusion constant and the
    # weights of the keyword (Paperless/Tantivy) and vector rankings. The recency
    # weight favours newer documents among the hits (facts like tax numbers,
    # addresses or tariffs change over time); 0 turns it off.
    hybrid_rrf_k: int = 60
    hybrid_keyword_weight: float = 1.0
    hybrid_vector_weight: float = 1.0
    hybrid_recency_weight: float = 0.5
    # Optional reranker over the top fused candidates of search_documents.
    # "off" (default) or "mistral" (LLM reranker, uses MISTRAL_API_KEY). The
    # reranker reads text, not vectors: it is independent of the embedding model.
    rerank_provider: str = "off"
    rerank_model: str | None = None
    rerank_top_n: int = 20
    rerank_timeout_seconds: float = 10.0

    @property
    def allowed_hosts(self) -> list[str]:
        base = [
            "mcp-server", "mcp-server:8001",
            "localhost", "localhost:8001",
            "127.0.0.1", "127.0.0.1:8001",
        ]
        extra = [h.strip() for h in self.mcp_allowed_hosts.split(",") if h.strip()]
        return list(dict.fromkeys(base + extra))

    @property
    def public_url(self) -> str:
        return self.paperless_public_url or self.paperless_url

    @property
    def resolved_embedding_provider(self) -> str:
        return (self.embedding_provider or self.llm_provider or "mistral").lower()

    @property
    def resolved_chat_provider(self) -> str:
        return (self.chat_provider or self.llm_provider or "mistral").lower()

    @model_validator(mode="after")
    def _check_provider_keys(self) -> "Settings":
        valid = ("mistral", "google", "openai", "ollama")
        for axis, provider in (
            ("EMBEDDING_PROVIDER", self.resolved_embedding_provider),
            ("CHAT_PROVIDER", self.resolved_chat_provider),
        ):
            if provider not in valid:
                raise ValueError(
                    f"{axis} must resolve to one of {valid}, got '{provider}'."
                )
        # API keys are required only for the cloud providers actually in use.
        # ollama is local and needs no key.
        required_keys = {
            "mistral": ("mistral_api_key", "MISTRAL_API_KEY"),
            "google": ("gemini_api_key", "GEMINI_API_KEY"),
            "openai": ("openai_api_key", "OPENAI_API_KEY"),
        }
        in_use = {self.resolved_embedding_provider, self.resolved_chat_provider}
        for provider in in_use:
            if provider in required_keys:
                attr, env_name = required_keys[provider]
                if not getattr(self, attr):
                    raise ValueError(
                        f"Provider '{provider}' is in use but {env_name} is not set."
                    )
        return self


    model_config = SettingsConfigDict(
        # SEARCHLESS_ENV_FILE lets tests point away from the developer's real .env.
        env_file=os.environ.get("SEARCHLESS_ENV_FILE", ".env"),
        env_file_encoding="utf-8",
        extra="ignore"
    )

settings = Settings()
