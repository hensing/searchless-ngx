from unittest.mock import MagicMock

import pytest

from core import providers
from core.config import Settings

# --- Mistral embedding function batching -----------------------------------

def test_mistral_embedding_function_batching():
    """MistralEmbeddingFunction batches inputs at 100 like the Gemini one."""
    embedding_fn = providers.MistralEmbeddingFunction(api_key="test", model_name="mistral-embed")
    mock_client = MagicMock()
    embedding_fn.client = mock_client

    def mock_create(model, inputs):
        result = MagicMock()
        # 1024-dim vectors, one per input
        result.data = [MagicMock(embedding=[0.0] * 1024) for _ in inputs]
        return result

    mock_client.embeddings.create.side_effect = mock_create

    # 250 inputs -> 3 calls (100, 100, 50)
    results = embedding_fn(["text"] * 250)
    assert len(results) == 250
    assert mock_client.embeddings.create.call_count == 3
    calls = mock_client.embeddings.create.call_args_list
    assert len(calls[0].kwargs["inputs"]) == 100
    assert len(calls[2].kwargs["inputs"]) == 50
    assert len(results[0]) == 1024


# --- chat_complete provider dispatch ---------------------------------------

def _reset_chat_cache():
    providers._chat_client = None
    providers._chat_client_provider = None


def test_chat_complete_mistral(monkeypatch):
    monkeypatch.setattr(providers.settings, "llm_provider", "mistral")
    _reset_chat_cache()

    mock_client = MagicMock()
    resp = MagicMock()
    resp.choices = [MagicMock(message=MagicMock(content="  Deutsche Bahn  "))]
    mock_client.chat.complete.return_value = resp
    # Pre-seed the cache so we don't construct a real SDK client.
    providers._chat_client = mock_client
    providers._chat_client_provider = "mistral"

    out = providers.chat_complete("match DB")
    assert out == "Deutsche Bahn"
    kwargs = mock_client.chat.complete.call_args.kwargs
    assert kwargs["model"] == "mistral-small-2603"
    assert kwargs["temperature"] == 0
    assert kwargs["reasoning_effort"] == "none"
    _reset_chat_cache()


def test_chat_complete_google(monkeypatch):
    monkeypatch.setattr(providers.settings, "llm_provider", "google")
    _reset_chat_cache()

    mock_client = MagicMock()
    mock_client.models.generate_content.return_value = MagicMock(text="Amazon\n")
    providers._chat_client = mock_client
    providers._chat_client_provider = "google"

    out = providers.chat_complete("match amazn")
    assert out == "Amazon"
    assert mock_client.models.generate_content.call_args.kwargs["model"] == "gemini-3.5-flash-lite"
    _reset_chat_cache()


# --- embedding signature ----------------------------------------------------

def test_embedding_signature(monkeypatch):
    monkeypatch.setattr(providers.settings, "llm_provider", "mistral")
    monkeypatch.setattr(providers.settings, "embedding_model", None)
    sig = providers.embedding_signature()
    assert sig == {
        "embedding_provider": "mistral",
        "embedding_model": "mistral-embed-2312",
        "embedding_dim": 1024,
        "prefix_scheme": "none",
        "distance": "cosine",
        "index_schema": providers.INDEX_SCHEMA,
    }


# --- config validation ------------------------------------------------------

def test_config_requires_mistral_key(monkeypatch):
    monkeypatch.delenv("MISTRAL_API_KEY", raising=False)
    with pytest.raises(ValueError, match="MISTRAL_API_KEY"):
        Settings(llm_provider="mistral", mistral_api_key=None)


def test_config_requires_gemini_key():
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        Settings(llm_provider="google", gemini_api_key=None)


def test_config_rejects_unknown_provider():
    with pytest.raises(ValueError, match="must resolve to one of"):
        Settings(llm_provider="bogus", mistral_api_key="x")


# --- split embedding/chat providers ----------------------------------------

def test_split_provider_resolution():
    s = Settings(
        embedding_provider="google",
        chat_provider="mistral",
        gemini_api_key="g",
        mistral_api_key="m",
    )
    assert s.resolved_embedding_provider == "google"
    assert s.resolved_chat_provider == "mistral"


def test_split_falls_back_to_umbrella():
    s = Settings(llm_provider="google", gemini_api_key="g")
    # Neither axis overridden → both resolve to the umbrella provider.
    assert s.resolved_embedding_provider == "google"
    assert s.resolved_chat_provider == "google"


def test_split_requires_both_keys():
    # google embeddings + mistral chat needs both keys present.
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        Settings(
            embedding_provider="google",
            chat_provider="mistral",
            gemini_api_key=None,
            mistral_api_key="m",
        )


def test_openai_compatible_embedding_batching():
    """OpenAICompatibleEmbeddingFunction batches at 100 and reads .data[].embedding."""
    fn = providers.OpenAICompatibleEmbeddingFunction(
        api_key="x", base_url="http://localhost:11434/v1", model_name="qwen3-embedding"
    )
    mock_client = MagicMock()
    fn.client = mock_client

    def mock_create(model, input):
        result = MagicMock()
        result.data = [MagicMock(embedding=[0.0] * 1024) for _ in input]
        return result

    mock_client.embeddings.create.side_effect = mock_create

    results = fn(["text"] * 150)
    assert len(results) == 150
    assert mock_client.embeddings.create.call_count == 2
    assert len(mock_client.embeddings.create.call_args_list[0].kwargs["input"]) == 100


def test_chat_complete_ollama(monkeypatch):
    monkeypatch.setattr(providers.settings, "chat_provider", "ollama")
    monkeypatch.setattr(providers.settings, "chat_model", None)
    _reset_chat_cache()

    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = MagicMock(
        choices=[MagicMock(message=MagicMock(content=" Deutsche Bahn "))]
    )
    providers._chat_client = mock_client
    providers._chat_client_provider = "ollama"

    assert providers.chat_complete("match DB") == "Deutsche Bahn"
    kwargs = mock_client.chat.completions.create.call_args.kwargs
    assert kwargs["model"] == "ministral-3:8b"
    assert kwargs["temperature"] == 0
    _reset_chat_cache()


def _openai_chat_call(monkeypatch, model):
    monkeypatch.setattr(providers.settings, "chat_provider", "openai")
    monkeypatch.setattr(providers.settings, "chat_model", model)
    _reset_chat_cache()
    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = MagicMock(
        choices=[MagicMock(message=MagicMock(content="Telekom"))]
    )
    providers._chat_client = mock_client
    providers._chat_client_provider = "openai"
    assert providers.chat_complete("match telekom") == "Telekom"
    kwargs = mock_client.chat.completions.create.call_args.kwargs
    _reset_chat_cache()
    return kwargs


def test_chat_complete_openai_default_is_gpt6_luna_without_reasoning(monkeypatch):
    kwargs = _openai_chat_call(monkeypatch, None)
    assert kwargs["model"] == "gpt-6-luna"
    assert kwargs["reasoning_effort"] == "none"
    assert "temperature" not in kwargs


def test_chat_complete_openai_older_model_keeps_temperature(monkeypatch):
    kwargs = _openai_chat_call(monkeypatch, "gpt-4.1-nano")
    assert kwargs["temperature"] == 0
    assert "reasoning_effort" not in kwargs


def test_ollama_embedding_signature(monkeypatch):
    monkeypatch.setattr(providers.settings, "embedding_provider", "ollama")
    monkeypatch.setattr(providers.settings, "embedding_model", None)
    sig = providers.embedding_signature()
    assert sig["embedding_provider"] == "ollama"
    assert sig["embedding_model"] == "qwen3-embedding:0.6b"
    assert sig["embedding_dim"] == 1024


def test_config_ollama_needs_no_key():
    # ollama is local — no API key required even with all cloud keys absent.
    s = Settings(
        embedding_provider="ollama",
        chat_provider="ollama",
        mistral_api_key=None,
        gemini_api_key=None,
        openai_api_key=None,
    )
    assert s.resolved_embedding_provider == "ollama"


def test_config_openai_requires_key():
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        Settings(embedding_provider="openai", chat_provider="ollama", openai_api_key=None)


def test_split_dispatch(monkeypatch):
    """Embeddings use one provider while chat uses the other."""
    monkeypatch.setattr(providers.settings, "embedding_provider", "google")
    monkeypatch.setattr(providers.settings, "chat_provider", "mistral")
    monkeypatch.setattr(providers.settings, "embedding_model", None)
    monkeypatch.setattr(providers.settings, "chat_model", None)

    sig = providers.embedding_signature()
    assert sig["embedding_provider"] == "google"
    assert sig["embedding_model"] == "gemini-embedding-2"
    assert sig["embedding_dim"] == 1536
    assert sig["prefix_scheme"] == "gemma"

    _reset_chat_cache()
    mock_client = MagicMock()
    mock_client.chat.complete.return_value = MagicMock(
        choices=[MagicMock(message=MagicMock(content="ok"))]
    )
    providers._chat_client = mock_client
    providers._chat_client_provider = "mistral"
    assert providers.chat_complete("q") == "ok"
    assert mock_client.chat.complete.call_args.kwargs["model"] == "mistral-small-2603"
    _reset_chat_cache()


# --- query / document asymmetry ---------------------------------------------

@pytest.mark.parametrize("model,scheme", [
    ("qwen3-embedding:0.6b", "qwen3"),
    ("jina-embeddings-v5-text-small-retrieval", "jina-v5"),
    ("embeddinggemma", "gemma"),
    ("gemini-embedding-2", "gemma"),
    ("models/gemini-embedding-001", "gemini-task-type"),
    ("mistral-embed-2312", "none"),
    ("text-embedding-3-small", "none"),
])
def test_prefix_scheme(model, scheme):
    assert providers.prefix_scheme(model) == scheme


def test_qwen_query_gets_instruction_documents_do_not():
    fn = providers.OpenAICompatibleEmbeddingFunction(api_key="x", base_url="http://x", model_name="qwen3-embedding:0.6b")
    fn.client = MagicMock()
    fn.client.embeddings.create.side_effect = lambda model, input: MagicMock(
        data=[MagicMock(embedding=[0.0]) for _ in input])
    fn.embed_query("Stromrechnung 2025")
    sent = fn.client.embeddings.create.call_args.kwargs["input"][0]
    assert sent.startswith("Instruct: ") and sent.endswith("\nQuery: Stromrechnung 2025")
    fn.embed_documents(["Rechnung"])
    assert fn.client.embeddings.create.call_args.kwargs["input"] == ["Rechnung"]


def test_jina_prefixes_both_sides():
    fn = providers.OpenAICompatibleEmbeddingFunction(api_key="x", base_url="http://x", model_name="jina-embeddings-v5-text-small")
    fn.client = MagicMock()
    fn.client.embeddings.create.side_effect = lambda model, input: MagicMock(
        data=[MagicMock(embedding=[0.0]) for _ in input])
    fn.embed_query("q")
    assert fn.client.embeddings.create.call_args.kwargs["input"] == ["Query: q"]
    fn.embed_documents(["d"])
    assert fn.client.embeddings.create.call_args.kwargs["input"] == ["Document: d"]


def test_gemini_embedding_2_uses_prefixes_and_dimensions():
    fn = providers.GeminiEmbeddingFunction(api_key="x", model_name="gemini-embedding-2", dimensions=1536)
    fn.client = MagicMock()
    fn.client.models.embed_content.side_effect = lambda **kw: MagicMock(
        embeddings=[MagicMock(values=[0.0]) for _ in kw["contents"]])
    fn.embed_query("q")
    kw = fn.client.models.embed_content.call_args.kwargs
    assert kw["contents"] == ["task: search result | query: q"]
    assert kw["config"] == {"output_dimensionality": 1536}  # no task_type for embedding-2
    fn.embed_documents(["d"])
    assert fn.client.models.embed_content.call_args.kwargs["contents"] == ["title: none | text: d"]


def test_gemini_001_uses_task_type():
    fn = providers.GeminiEmbeddingFunction(api_key="x", model_name="models/gemini-embedding-001")
    fn.client = MagicMock()
    fn.client.models.embed_content.side_effect = lambda **kw: MagicMock(
        embeddings=[MagicMock(values=[0.0]) for _ in kw["contents"]])
    fn.embed_query("q")
    assert fn.client.models.embed_content.call_args.kwargs["config"]["task_type"] == "RETRIEVAL_QUERY"
    fn.embed_documents(["d"])
    kw = fn.client.models.embed_content.call_args.kwargs
    assert kw["config"]["task_type"] == "RETRIEVAL_DOCUMENT" and kw["contents"] == ["d"]
