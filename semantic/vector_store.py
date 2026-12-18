from typing import Any

import chromadb
from chromadb.api.models.Collection import Collection
from loguru import logger
from tenacity import retry, stop_after_attempt, wait_exponential

from core import providers
from core.config import settings


class VectorStore:
    def __init__(self):
        self.client = None
        self.collection_name = "paperless_documents"
        self.collection: Collection | None = None

    def _ensure_initialized(self):
        """Lazy initialization of ChromaDB client to allow safe import during tests."""
        if self.client is not None and self.collection is not None:
            return

        # Embedded ChromaDB: this process owns the store (sync, webhook and tools all
        # run here), so no separate Chroma server is needed.
        self.client = chromadb.PersistentClient(path=settings.chroma_path)

        # Embedder for the configured provider. Embeddings are computed here (not by
        # Chroma) so documents and queries can be embedded differently.
        self.embedder = providers.get_embedding_function()
        signature = providers.embedding_signature()

        # Get or create the main document collection. The signature is stamped on
        # creation; on an existing collection ChromaDB returns the stored metadata.
        self.collection = self.client.get_or_create_collection(
            name=self.collection_name,
            embedding_function=None,
            configuration={"hnsw": {"space": "cosine"}},
            metadata={"description": "Paperless-ngx parsed documents and notes", **signature}
        )
        self._verify_embedding_signature(signature)
        logger.info(f"Initialized VectorStore. Collection: {self.collection_name} loaded.")

    def _verify_embedding_signature(self, current: dict[str, Any]):
        """Refuse to operate on a collection built with a different embedding provider/model.

        Switching providers changes the vector space (and usually the dimension), so the
        existing vectors are unusable. We fail loudly with a clear remediation instead of
        letting ChromaDB throw an opaque dimension-mismatch error on the first upsert.
        """
        stored = self.collection.metadata or {}
        stored_provider = stored.get("embedding_provider")
        stored_model = stored.get("embedding_model")
        if stored_provider is None and stored_model is None:
            # Legacy collection created before signatures existed — can't verify.
            logger.warning(
                "Vector collection predates embedding-provider stamping. If you have "
                "switched providers, delete the vector store at CHROMA_PATH and restart."
            )
            return
        mismatched = {
            k: (stored.get(k), v) for k, v in current.items() if stored.get(k) != v
        }
        if mismatched:
            details = ", ".join(f"{k}: stored={a!r} configured={b!r}" for k, (a, b) in mismatched.items())
            raise RuntimeError(
                f"Vector index mismatch ({details}). Embeddings from a different model, "
                f"dimension, distance or index format are not comparable. Delete the vector "
                f"store at CHROMA_PATH ({settings.chroma_path}) — or the 'searchless_data' "
                f"volume — and restart; the startup sync rebuilds it."
            )

    @retry(
        stop=stop_after_attempt(7),
        wait=wait_exponential(multiplier=2, min=4, max=60),
        reraise=True,
        before_sleep=lambda retry_state: logger.warning(
            f"Rate limited by Embedding API. Retrying in {retry_state.next_action.sleep}s... (Attempt {retry_state.attempt_number})"
        )
    )
    def add_chunks(
        self,
        document_id: int,
        chunks: list[str],
        chunk_ids: list[str],
        metadatas: list[dict[str, Any]],
        embed_texts: list[str] | None = None,
    ):
        """
        Add text chunks for a specific document to ChromaDB.

        `chunks` are stored (and shown as snippets); `embed_texts` — chunk text plus
        context header — is what gets embedded. Defaults to the chunks themselves.
        Wrapped with Tenacity retry logic to handle embedding API rate limits.
        """
        self._ensure_initialized()
        try:
            embeddings = self.embedder.embed_documents(embed_texts or chunks)
            self.collection.upsert(
                documents=chunks,
                embeddings=embeddings,
                ids=chunk_ids,
                metadatas=metadatas
            )
            logger.debug(f"Successfully upserted {len(chunks)} chunks for document {document_id}.")
        except Exception as e:
            logger.error(f"Failed to upsert chunks for document {document_id}: {e}")
            raise

    def delete_document(self, document_id: int):
        """
        Delete all chunks associated with a specific document_id.
        """
        self._ensure_initialized()
        try:
            existing = self.collection.get(
                where={"document_id": document_id},
                limit=1
            )
            if existing and existing.get("ids"):
                self.collection.delete(
                    where={"document_id": document_id}
                )
                logger.debug(f"Deleted chunks for document {document_id}.")
            else:
                logger.debug(f"No chunks to delete for document {document_id}.")
        except Exception as e:
            logger.error(f"Failed to delete chunks for document {document_id}: {e}")

    def scan_chroma_state(self) -> dict[str, Any]:
        """
        Single ChromaDB pass (no embeddings) — returns everything sync needs.

        Returns:
          chroma_ids:       set of all doc_ids currently in ChromaDB
          latest_added_str: ISO added string of the newest doc, or None if empty
          incomplete_ids:   set of doc_ids missing chunk_0 (interrupted sync)
          doc_modified:     {doc_id: modified_str} for full-delta comparisons
        """
        self._ensure_initialized()
        try:
            result = self.collection.get(include=["metadatas"])
            chunk_ids: list[str] = result.get("ids", [])
            metas: list[dict] = result.get("metadatas", [])

            chroma_ids: set = set()
            doc_modified: dict[int, str] = {}
            chunk_zero_seen: set = set()
            best_ts: float = -1.0
            latest_added_str: str | None = None

            for chunk_id, meta in zip(chunk_ids, metas):
                doc_id = meta.get("document_id")
                if doc_id is None:
                    continue
                chroma_ids.add(doc_id)
                if doc_id not in doc_modified:
                    doc_modified[doc_id] = meta.get("modified", "")
                    ts = meta.get("added", 0)
                    if isinstance(ts, (int, float)) and ts > best_ts:
                        best_ts = ts
                        latest_added_str = meta.get("added_str") or None
                if chunk_id == f"doc_{doc_id}_chunk_0":
                    chunk_zero_seen.add(doc_id)

            incomplete_ids = chroma_ids - chunk_zero_seen

            logger.info(
                f"ChromaDB: {len(chroma_ids)} docs, "
                f"latest added: {latest_added_str or 'none'}, "
                f"{len(incomplete_ids)} incomplete."
            )
            return {
                "chroma_ids": chroma_ids,
                "latest_added_str": latest_added_str,
                "incomplete_ids": incomplete_ids,
                "doc_modified": doc_modified,
            }
        except Exception as e:
            logger.error(f"scan_chroma_state failed: {e}")
            return {"chroma_ids": set(), "latest_added_str": None, "incomplete_ids": set(), "doc_modified": {}}

    def get_document_metadata(self, document_id: int) -> dict[str, Any] | None:
        """
        Return stored metadata for the first chunk of a document, or None if not found.
        Uses collection.get() — no embeddings required, safe during Gemini outages.
        """
        self._ensure_initialized()
        try:
            result = self.collection.get(
                where={"document_id": document_id},
                limit=1,
                include=["metadatas"]
            )
            metas = result.get("metadatas", [])
            return metas[0] if metas else None
        except Exception as e:
            logger.error(f"get_document_metadata failed for document {document_id}: {e}")
            return None

    def get_document_chunks(self, document_id: int) -> dict[str, Any]:
        """All chunk ids and metadatas of a document (no embeddings)."""
        self._ensure_initialized()
        return self.collection.get(where={"document_id": document_id}, include=["metadatas"])

    def update_metadatas(self, ids: list[str], metadatas: list[dict[str, Any]]) -> None:
        """Replace chunk metadata without re-embedding (Chroma replaces the whole dict)."""
        self._ensure_initialized()
        self.collection.update(ids=ids, metadatas=metadatas)

    def search(
        self,
        query: str,
        n_results: int = 5,
        where_filter: dict[str, Any] | None = None,
        raise_errors: bool = False,
    ) -> dict[str, Any]:
        """
        Perform a semantic search, optionally using metadata filters.
        With raise_errors=False a failure is logged and an empty result returned.
        """
        self._ensure_initialized()
        try:
            query_embedding = self.embedder.embed_query(query)
            results = self.collection.query(
                query_embeddings=[query_embedding],
                n_results=n_results,
                where=where_filter,
                include=["documents", "metadatas", "distances"]
            )
            return results
        except Exception as e:
            logger.error(f"Semantic search failed: {e}")
            logger.debug(f"Failed semantic search query: {query!r}")
            if raise_errors:
                raise
            return {"documents": [], "metadatas": [], "distances": []}

vector_store = VectorStore()
