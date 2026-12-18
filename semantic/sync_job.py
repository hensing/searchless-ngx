import hashlib
from datetime import datetime
from typing import Any

from loguru import logger

from api.paperless_client import PaperlessAPIClient
from core.config import settings
from semantic.chunking import build_context_header, chunk_text
from semantic.metadata_cache import metadata_cache
from semantic.vector_store import vector_store


class SyncJob:
    def __init__(self, client: PaperlessAPIClient):
        self.client = client

    def _chunk_text(self, text: str) -> list[str]:
        """Structure-aware chunking (see semantic/chunking.py)."""
        return chunk_text(text)

    async def _get_document_metadata_map(self) -> dict[int, Any]:
        """
        Helper to fetch and map correspondents, tags, etc.
        In a production system you'd cache this to prevent repetitive API calls.
        """
        # We assume the document details contain correspondent ID and tag IDs.
        return {}

    def _date_to_timestamp(self, date_str: str) -> int:
        """Converts an ISO date string to a Unix timestamp (integer)."""
        if not date_str:
            return 0
        try:
            # Paperless-ngx usually provides ISO format: 2024-02-15T12:00:00Z or 2024-02-15
            # We take only the date part for simplicity if it's long, or use fromisoformat
            dt = datetime.fromisoformat(date_str)
            return int(dt.timestamp())
        except (ValueError, TypeError):
            try:
                # Fallback for simple YYYY-MM-DD
                dt = datetime.strptime(date_str[:10], "%Y-%m-%d")
                return int(dt.timestamp())
            except (ValueError, TypeError):
                return 0

    def _format_custom_field_value(self, data_type: str, value: Any) -> Any:
        """Safely casts custom field values into ChromaDB compatible types (str, int, float, bool)."""
        if value is None:
            return ""

        if data_type == "boolean":
            return bool(value)
        elif data_type == "integer":
            try:
                return int(value)
            except (ValueError, TypeError):
                return 0
        elif data_type in ["float", "monetary"]:
            try:
                return float(value)
            except (ValueError, TypeError):
                return 0.0
        elif data_type == "date":
            # Store date custom fields as timestamps too for filtering
            return self._date_to_timestamp(str(value))
        else:
            # For string, url, documentlink, etc.
            return str(value)

    async def sync_document(self, document_id: int, force: bool = False):
        """
        Syncs a single document (content + notes) into the VectorStore.
        If `force` is False, it skips syncing if the `modified` timestamp matches existing chunks.
        """
        logger.debug(f"Starting sync for document ID: {document_id}")

        try:
            # Refresh metadata cache if needed
            await metadata_cache.refresh_if_needed(self.client)

            # 1. Fetch document metadata and content
            doc = await self.client.get_document(document_id)
            content = doc.get("content", "")
            modified_date = doc.get("modified", "")

            # --- Lifecycle Skip Check (embedding-free via collection.get) ---
            existing_meta = None
            if not force:
                existing_meta = vector_store.get_document_metadata(document_id)
                if existing_meta and existing_meta.get("modified") == modified_date:
                    logger.debug(f"Document {document_id} is unmodified. Skipping sync.")
                    return

            # Log the reason for syncing. Titles are document content: DEBUG only.
            logger.debug(f"Document {document_id} title: {doc.get('title', '')!r}")
            if force:
                logger.info(f"Document {document_id} — force re-sync.")
            elif not existing_meta:
                logger.info(f"Document {document_id} is NEW — adding to vector store.")
            else:
                old_modified = existing_meta.get("modified", "?")
                logger.info(
                    f"Document {document_id} was modified "
                    f"({old_modified} → {modified_date}) — updating vector store."
                )

            if not content:
                logger.warning(f"Document {document_id} has no parsed content. Skipping content chunking.")

            # 2. Fetch notes (embedded as their own chunk(s), not appended to the text)
            notes = await self.client.get_document_notes(document_id)
            notes_content = "\n".join(n.get("note", "") for n in notes if n.get("note"))

            if not (content or "").strip() and not notes_content.strip():
                logger.warning(f"Document {document_id} is completely empty (no content, no notes).")
                return

            # 3. Resolve metadata (human readable strings)
            resolved_tags = [metadata_cache.get_tag_path(tid) for tid in doc.get("tags", [])]
            tags_str = ", ".join(resolved_tags)
            doc_type_id = doc.get("document_type")
            doc_type_str = metadata_cache.get_document_type_name(doc_type_id) if doc_type_id else "Unknown"
            corr_id = doc.get("correspondent")
            corr_str = metadata_cache.get_correspondent_name(corr_id) if corr_id else "Unknown"
            created = doc.get("created", "")
            added_date = doc.get("added", "")

            cf_metadata = {}
            cf_display = {}
            for field in doc.get("custom_fields", []):
                cf_name, cf_type = metadata_cache.get_custom_field_info(field.get("field"))
                cf_val = field.get("value")
                # ChromaDB requires primitive types. Prefix with cf_ to avoid collisions
                cf_metadata[f"cf_{cf_name.replace(' ', '_').lower()}"] = self._format_custom_field_value(cf_type, cf_val)
                cf_display[cf_name] = cf_val

            header = build_context_header(
                title=doc.get("title", ""),
                correspondent=corr_str,
                document_type=doc_type_str,
                created=created,
                tags=resolved_tags,
                custom_fields=cf_display,
            )

            # 4. Chunking: content chunks first, then note chunks
            content_chunks = self._chunk_text(content or "")
            note_chunks = self._chunk_text(notes_content) if notes_content else []
            limit = settings.max_chunks_per_doc
            truncated = len(content_chunks) + len(note_chunks) > limit
            if truncated:
                keep = max(1, limit - len(note_chunks))
                logger.warning(
                    f"Document {document_id} exceeds limit of {limit} chunks "
                    f"(found {len(content_chunks) + len(note_chunks)}). Truncating content to {keep} chunks."
                )
                content_chunks = content_chunks[:keep]
                note_chunks = note_chunks[: max(0, limit - keep)]

            content_hash = hashlib.sha256(
                "\x1e".join([header, *content_chunks, "\x1d", *note_chunks]).encode("utf-8")
            ).hexdigest()

            base_meta = {
                "document_id": document_id,
                "title": doc.get("title", ""),
                "tags": tags_str,
                "document_type": doc_type_str,
                "correspondent": corr_str,
                "correspondent_id": corr_id if corr_id else 0,
                # Store both string for display and integer for filtering
                "created": self._date_to_timestamp(created),
                "created_str": created,
                "added": self._date_to_timestamp(added_date),
                "added_str": added_date,
                "modified": modified_date,
                "content_hash": content_hash,
                "truncated": truncated,
            }
            base_meta.update(cf_metadata)

            chunks = content_chunks + note_chunks
            kinds = ["content"] * len(content_chunks) + ["notes"] * len(note_chunks)
            chunk_ids = [f"doc_{document_id}_chunk_{i}" for i in range(len(chunks))]
            metadatas = [
                {**base_meta, "kind": kind, "chunk_index": i}
                for i, kind in enumerate(kinds)
            ]

            # 5a. Unchanged embedded text (e.g. only `modified` or non-embedded metadata
            # changed): update metadata in place, no re-embedding.
            if existing_meta and existing_meta.get("content_hash") == content_hash and not force:
                existing = vector_store.get_document_chunks(document_id)
                if sorted(existing.get("ids", [])) == sorted(chunk_ids):
                    vector_store.update_metadatas(chunk_ids, metadatas)
                    logger.info(f"Document {document_id}: text unchanged — metadata updated, no re-embedding.")
                    return

            # 5b. (Re-)embed: delete old chunks, upsert new ones
            vector_store.delete_document(document_id)
            vector_store.add_chunks(
                document_id=document_id,
                chunks=chunks,
                chunk_ids=chunk_ids,
                metadatas=metadatas,
                embed_texts=[f"{header}\n\n{c}" if header else c for c in chunks],
            )
            logger.debug(f"Successfully synced document ID: {document_id}")

        except Exception as e:
            logger.error(f"Failed to sync document ID {document_id}: {e}")

    async def delete_document(self, document_id: int):
        """Removes orphan vector chunks for a deleted document."""
        logger.info(f"Deleting vector chunks for orphaned document ID: {document_id}")
        vector_store.delete_document(document_id)
