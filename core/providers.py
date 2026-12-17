"""Provider seam for embeddings and chat completions.

The embedding and chat axes are selected independently (EMBEDDING_PROVIDER /
CHAT_PROVIDER, each falling back to LLM_PROVIDER). Supported providers:

  mistral  — Mistral API (EU)
  google   — Google Gemini API
  openai   — OpenAI API
  ollama   — local models via Ollama's OpenAI-compatible endpoint

`openai` and `ollama` share one OpenAI-compatible implementation (so it also fits any
other OpenAI-compatible endpoint, e.g. vLLM/TEI/Jina). Keep this module thin — every
provider implements the same small contracts used by vector_store and mcp_tools.
"""
from typing import Any

from chromadb.api.types import Documents, EmbeddingFunction, Embeddings

from core.config import settings

# Per-provider defaults. embedding_dim is informational (used for the collection
# signature stamp); the authoritative mismatch check is provider + model name. For
# self-hosted models (ollama) the dimension depends on the pulled model, so it is 0.
PROVIDER_DEFAULTS: dict[str, dict[str, Any]] = {
    "mistral": {
        "embedding_model": "mistral-embed-2312",
        "embedding_dim": 1024,
        # Dated IDs, not *-latest aliases: an alias can silently switch to a model
        # with different behaviour (mistral-small-latest became a reasoning hybrid).
        "chat_model": "mistral-small-2603",
    },
    "google": {
        # gemini-embedding-2 (GA Apr 2026): 8k input, query/document via prompt
        # prefixes (it rejects task_type). 1536 dims keeps the index small.
        "embedding_model": "gemini-embedding-2",
        "embedding_dim": 3072,
        "output_dimensionality": 1536,
        "chat_model": "gemini-3.5-flash-lite",
    },
    "openai": {
        "embedding_model": "text-embedding-3-small",
        "embedding_dim": 1536,
        # gpt-4o-mini shuts down 14 Jan 2027; OpenAI names gpt-6-luna as replacement.
        "chat_model": "gpt-6-luna",
        "base_url": "https://api.openai.com/v1",
    },
    "ollama": {
        # Pin an explicit tag: bare "qwen3-embedding" / ":latest" resolves to the 8B
        # model (4096-dim). 0.6B (1024-dim) is the recommended default for a personal
        # archive — small, fast, plenty good.
        "embedding_model": "qwen3-embedding:0.6b",
        "embedding_dim": 1024,
        "chat_model": "ministral-3:8b",
        "base_url": "http://localhost:11434/v1",
    },
}

# Providers served through the shared OpenAI-compatible client.
_OPENAI_COMPATIBLE = ("openai", "ollama")

# Embedding APIs cap batch size; all providers are safe at 100.
_MAX_EMBED_BATCH = 100


def _import_mistral():
    """Return the Mistral client class, supporting both SDK layouts.

    mistralai >=2 namespaces the client under `mistralai.client`; 1.x exposed it at
    the package root.
    """
    try:
        from mistralai.client import Mistral
    except ImportError:
        from mistralai import Mistral
    return Mistral


def _embedding_provider() -> str:
    return settings.resolved_embedding_provider


def _chat_provider() -> str:
    return settings.resolved_chat_provider


def _embedding_model() -> str:
    return settings.embedding_model or PROVIDER_DEFAULTS[_embedding_provider()]["embedding_model"]


def _chat_model() -> str:
    return settings.chat_model or PROVIDER_DEFAULTS[_chat_provider()]["chat_model"]


def _openai_compatible_config(provider: str) -> tuple[str, str]:
    """Return (api_key, base_url) for an OpenAI-compatible provider."""
    if provider == "openai":
        base_url = settings.openai_base_url or PROVIDER_DEFAULTS["openai"]["base_url"]
        return settings.openai_api_key, base_url
    if provider == "ollama":
        base_url = settings.ollama_base_url or PROVIDER_DEFAULTS["ollama"]["base_url"]
        # Ollama ignores the key, but the OpenAI SDK requires a non-empty string.
        return (settings.ollama_api_key or "ollama"), base_url
    raise ValueError(f"Not an OpenAI-compatible provider: {provider}")


# --- Query / document asymmetry --------------------------------------------
# Retrieval embedders work best when queries and documents are marked as such.
# Schemes are chosen by model name; models without a scheme embed both the same.
QUERY_INSTRUCTION = (
    "Given a question about personal documents (invoices, contracts, letters, receipts), "
    "retrieve the passages that answer it"
)
PREFIX_SCHEMES: dict[str, dict[str, str]] = {
    # Qwen3-Embedding: instruction on queries only (+1–5 % per the model card)
    "qwen3": {"query": f"Instruct: {QUERY_INSTRUCTION}\nQuery: ", "document": ""},
    # jina-embeddings-v5
    "jina-v5": {"query": "Query: ", "document": "Document: "},
    # EmbeddingGemma and gemini-embedding-2 (which rejects task_type)
    "gemma": {"query": "task: search result | query: ", "document": "title: none | text: "},
    # gemini-embedding-001: native task_type instead of prefixes
    "gemini-task-type": {"query": "", "document": ""},
    "none": {"query": "", "document": ""},
}


def prefix_scheme(model: str) -> str:
    m = (model or "").lower()
    if "qwen3-embedding" in m:
        return "qwen3"
    if "jina-embeddings-v5" in m:
        return "jina-v5"
    if "embeddinggemma" in m or "gemini-embedding-2" in m:
        return "gemma"
    if "gemini-embedding-001" in m or "text-embedding-004" in m:
        return "gemini-task-type"
    return "none"


class BaseEmbedder(EmbeddingFunction):
    """Embedding function with separate document and query paths.

    Subclasses implement `_embed_batch(texts, kind)`; batching and prefixes live here.
    `__call__` embeds documents (Chroma EmbeddingFunction compatibility).
    """

    def __init__(self, model_name: str):
        self.model_name = model_name
        self.scheme = prefix_scheme(model_name)
        self._prefix = PREFIX_SCHEMES[self.scheme]

    def _embed_batch(self, texts: list[str], kind: str) -> list[list[float]]:  # pragma: no cover
        raise NotImplementedError

    def _embed(self, texts: list[str], kind: str) -> list[list[float]]:
        prefix = self._prefix[kind]
        prepared = [prefix + t for t in texts] if prefix else list(texts)
        out: list[list[float]] = []
        for i in range(0, len(prepared), _MAX_EMBED_BATCH):
            out.extend(self._embed_batch(prepared[i : i + _MAX_EMBED_BATCH], kind))
        return out

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed(texts, "document")

    def embed_query(self, text: str) -> list[float]:
        return self._embed([text], "query")[0]

    def __call__(self, input: Documents) -> Embeddings:
        return self.embed_documents(list(input))


class GeminiEmbeddingFunction(BaseEmbedder):
    def __init__(self, api_key: str, model_name: str, dimensions: int | None = None):
        super().__init__(model_name)
        from google import genai
        self.client = genai.Client(api_key=api_key)
        self.dimensions = dimensions

    def _embed_batch(self, texts: list[str], kind: str) -> list[list[float]]:
        # Google caps BatchEmbedContents at 100 inputs (batching done by the base class).
        config: dict[str, Any] = {}
        if self.dimensions:
            config["output_dimensionality"] = self.dimensions
        if self.scheme == "gemini-task-type":
            config["task_type"] = "RETRIEVAL_QUERY" if kind == "query" else "RETRIEVAL_DOCUMENT"
        kwargs: dict[str, Any] = {"model": self.model_name, "contents": texts}
        if config:
            kwargs["config"] = config
        result = self.client.models.embed_content(**kwargs)
        return [e.values for e in result.embeddings]


class MistralEmbeddingFunction(BaseEmbedder):
    def __init__(self, api_key: str, model_name: str):
        super().__init__(model_name)
        Mistral = _import_mistral()
        self.client = Mistral(api_key=api_key)

    def _embed_batch(self, texts: list[str], kind: str) -> list[list[float]]:
        result = self.client.embeddings.create(model=self.model_name, inputs=texts)
        return [d.embedding for d in result.data]


class OpenAICompatibleEmbeddingFunction(BaseEmbedder):
    """Embeddings via any OpenAI-compatible endpoint (OpenAI, Ollama, llama.cpp, vLLM, TEI, ...)."""

    def __init__(self, api_key: str, base_url: str, model_name: str):
        super().__init__(model_name)
        from openai import OpenAI
        self.client = OpenAI(api_key=api_key, base_url=base_url)

    def _embed_batch(self, texts: list[str], kind: str) -> list[list[float]]:
        result = self.client.embeddings.create(model=self.model_name, input=texts)
        return [d.embedding for d in result.data]


def _embedding_dimensions() -> int | None:
    """Requested output dimension (only providers that support truncation use it)."""
    if settings.embedding_dimensions:
        return settings.embedding_dimensions
    return PROVIDER_DEFAULTS[_embedding_provider()].get("output_dimensionality")


def get_embedding_function() -> BaseEmbedder:
    """Return the embedder for the configured embedding provider."""
    provider = _embedding_provider()
    model = _embedding_model()
    if provider == "mistral":
        return MistralEmbeddingFunction(api_key=settings.mistral_api_key, model_name=model)
    if provider == "google":
        dims = _embedding_dimensions() if "gemini-embedding" in model else None
        return GeminiEmbeddingFunction(api_key=settings.gemini_api_key, model_name=model, dimensions=dims)
    if provider in _OPENAI_COMPATIBLE:
        api_key, base_url = _openai_compatible_config(provider)
        return OpenAICompatibleEmbeddingFunction(api_key=api_key, base_url=base_url, model_name=model)
    raise ValueError(f"Unknown embedding provider: {provider}")


# Bump when chunking, context headers, distance or prefixes change in a way that
# makes stored vectors incompatible with new ones.
INDEX_SCHEMA = 2


def embedding_signature() -> dict[str, Any]:
    """Flat metadata identifying which embeddings a collection holds.

    Stamped into the ChromaDB collection on creation and compared on every open so
    a provider/model/index-format switch is caught loudly instead of mixing
    incompatible vectors.
    """
    provider = _embedding_provider()
    model = _embedding_model()
    dims = _embedding_dimensions() if provider == "google" else None
    return {
        "embedding_provider": provider,
        "embedding_model": model,
        "embedding_dim": dims or PROVIDER_DEFAULTS[provider].get("embedding_dim", 0),
        "prefix_scheme": prefix_scheme(model),
        "distance": "cosine",
        "index_schema": INDEX_SCHEMA,
    }


# Cache the chat client across calls (the fuzzy matcher is called repeatedly).
_chat_client = None
_chat_client_provider = None


def chat_complete(prompt: str) -> str:
    """Single deterministic text completion for the fuzzy-match helper.

    Synchronous on purpose — callers wrap it in asyncio.to_thread.
    """
    global _chat_client, _chat_client_provider
    provider = _chat_provider()

    if _chat_client is None or _chat_client_provider != provider:
        if provider == "mistral":
            Mistral = _import_mistral()
            _chat_client = Mistral(api_key=settings.mistral_api_key)
        elif provider == "google":
            from google import genai
            _chat_client = genai.Client(api_key=settings.gemini_api_key)
        elif provider in _OPENAI_COMPATIBLE:
            from openai import OpenAI
            api_key, base_url = _openai_compatible_config(provider)
            _chat_client = OpenAI(api_key=api_key, base_url=base_url)
        else:
            raise ValueError(f"Unknown chat provider: {provider}")
        _chat_client_provider = provider

    if provider == "mistral":
        kwargs: dict[str, Any] = {}
        # Mistral Small 4 is a reasoning hybrid; the fuzzy matcher needs a fast,
        # plain answer, so switch reasoning off.
        if _chat_model().startswith("mistral-small-26"):
            kwargs["reasoning_effort"] = "none"
        resp = _chat_client.chat.complete(
            model=_chat_model(),
            messages=[{"role": "user", "content": prompt}],
            temperature=0,
            **kwargs,
        )
        return (resp.choices[0].message.content or "").strip()

    if provider in _OPENAI_COMPATIBLE:
        if provider == "openai" and _chat_model().startswith("gpt-6"):
            # GPT-6 models reason by default (effort "medium"). The fuzzy matcher
            # needs a fast plain answer, so switch reasoning off. OpenAI's docs don't
            # say whether these models accept temperature, so it is left out.
            sampling: dict[str, Any] = {"reasoning_effort": "none"}
        else:
            sampling = {"temperature": 0}
        resp = _chat_client.chat.completions.create(
            model=_chat_model(),
            messages=[{"role": "user", "content": prompt}],
            **sampling,
        )
        return (resp.choices[0].message.content or "").strip()

    # Gemini: no sampling parameters (newer models reject temperature/top_p/top_k).
    resp = _chat_client.models.generate_content(
        model=_chat_model(),
        contents=prompt,
    )
    return (resp.text or "").strip()
