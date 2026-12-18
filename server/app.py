import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from importlib.metadata import PackageNotFoundError, version

from fastapi import BackgroundTasks, FastAPI, Query, Request, Response, status
from loguru import logger

import core.logger  # noqa: F401  (side effect: applies LOG_LEVEL to loguru/httpx)
from api.paperless_client import PaperlessAPIClient
from core.config import settings
from semantic.bulk_sync import bulk_sync_documents
from semantic.metadata_cache import metadata_cache
from semantic.sync_job import SyncJob  # used by process_sync (webhook handler)
from server.auth import (
    BearerAuthMiddleware,
    HostHintMiddleware,
    log_allowed_hosts,
    log_auth_status,
)
from server.mcp_tools import TRANSPORT_SECURITY, mcp

try:
    __version__ = version("paperless-mcp-server")
except PackageNotFoundError:
    __version__ = "dev"

async def _periodic_sync_loop(interval_minutes: int):
    """Runs bulk_sync_documents() every interval_minutes minutes."""
    while True:
        await asyncio.sleep(interval_minutes * 60)
        next_run = datetime.now() + timedelta(minutes=interval_minutes)
        logger.info(f"Periodic sync starting (interval: {interval_minutes} min) ...")
        await bulk_sync_documents(force=False)
        logger.info(
            f"Periodic sync done. Next run at {next_run.strftime('%H:%M')} "
            f"(in {interval_minutes} min)."
        )


# Build the MCP Streamable HTTP app at import time (this also creates the session
# manager); its task group is started in the FastAPI lifespan below.
mcp_asgi_app = mcp.streamable_http_app(
    stateless_http=True,
    transport_security=TRANSPORT_SECURITY,
)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Refresh metadata cache on startup
    client = PaperlessAPIClient()
    try:
        await metadata_cache.refresh_if_needed(client)
    finally:
        await client.close()

    # Run the MCP session manager for the app's lifetime (mounted sub-apps don't
    # get their own lifespan; without this: "Task group is not initialized").
    async with mcp.session_manager.run():
        logger.info("━" * 60)
        logger.info(f"  Searchless-ngx  ·  Search less, find more.  (v{__version__})")
        logger.info("  Agentic RAG + MCP server for Paperless-ngx")
        logger.info("  github.com/hensing/paperless-mcp-agent")
        logger.info("━" * 60)
        log_auth_status(settings.mcp_auth_token, settings.webhook_auth_token)
        log_allowed_hosts(settings.allowed_hosts)
        asyncio.create_task(bulk_sync_documents(force=False))
        logger.info("Startup sync scheduled — watching for new and changed documents.")
        if settings.sync_interval_minutes > 0:
            asyncio.create_task(_periodic_sync_loop(settings.sync_interval_minutes))
            next_run = datetime.now() + timedelta(minutes=settings.sync_interval_minutes)
            logger.info(
                f"Periodic sync enabled — every {settings.sync_interval_minutes} min. "
                f"Next run at {next_run.strftime('%H:%M')}."
            )
        yield

# Initialize FastAPI App (wrapped by the auth middleware at the bottom)
api_app = FastAPI(
    title="paperless-mcp-server",
    description="Searchless-ngx: Agentic RAG and MCP server for Paperless-ngx",
    version=__version__,
    lifespan=lifespan
)

# Background processing logic
async def process_sync(payload: dict):
    # The payload can carry titles and other document content: only at DEBUG.
    logger.debug(f"Webhook payload: {payload}")
    if not isinstance(payload, dict):
        logger.warning("Webhook payload is not a JSON object; ignored.")
        return

    # Paperless Webhook structure typically contains a document ID
    # and possibly the event type.
    document_id = payload.get("document_id")
    event_type = payload.get("event", "updated")  # assumed structure, needs tuning based on exact paperless version

    if not document_id:
        logger.warning(
            f"No document_id found in webhook payload (keys: {sorted(str(k) for k in payload)})."
        )
        return

    try:
        document_id = int(document_id)
    except (TypeError, ValueError):
        logger.warning("Webhook payload has a non-numeric document_id; ignored.")
        return

    # Only fixed words at INFO: the event value comes from the payload.
    action = "delete" if event_type == "deleted" else "sync"
    logger.info(f"Webhook: document {document_id} queued ({action}).")

    # In a real background task, you want a fresh client context or a global one
    client = PaperlessAPIClient()
    try:
        job = SyncJob(client)

        if event_type == "deleted":
            await job.delete_document(document_id)
        else:
            # Handles both added and updated
            await job.sync_document(document_id)

    except Exception as e:
        logger.error(f"Error in background sync for document {document_id}: {e}")
    finally:
        await client.close()


@api_app.post("/sync/all", status_code=status.HTTP_202_ACCEPTED)
async def sync_all(
    background_tasks: BackgroundTasks,
    force: bool = Query(default=False, description="Re-sync even unmodified documents"),
):
    """
    Trigger a full sync of all Paperless-ngx documents into ChromaDB.
    Runs in the background; returns immediately. Respects BULK_SYNC_LIMIT env var.
    Use ?force=true to re-embed already-synced documents.
    """
    background_tasks.add_task(bulk_sync_documents, force)
    limit_note = f", capped at BULK_SYNC_LIMIT={settings.bulk_sync_limit}" if settings.bulk_sync_limit else ""
    return {"message": f"Full sync started{limit_note}. Watch server logs for progress."}


@api_app.get("/sync/status")
async def sync_status():
    """Returns the number of documents in Paperless vs. chunks in ChromaDB."""
    from semantic.vector_store import vector_store
    vector_store._ensure_initialized()
    chroma_chunks = vector_store.collection.count() if vector_store.collection else 0

    client = PaperlessAPIClient()
    try:
        response = await client.get_documents(params={"page_size": 1})
        paperless_docs = response.get("count", 0)
    finally:
        await client.close()

    meta = (vector_store.collection.metadata or {}) if vector_store.collection else {}
    return {
        "paperless_documents": paperless_docs,
        "chroma_chunks": chroma_chunks,
        "bulk_sync_limit": settings.bulk_sync_limit,
        "index": {k: meta.get(k) for k in (
            "embedding_provider", "embedding_model", "embedding_dim",
            "prefix_scheme", "distance", "index_schema",
        )},
    }


@api_app.post("/webhook/sync", status_code=status.HTTP_202_ACCEPTED)
async def webhook_sync(request: Request, background_tasks: BackgroundTasks):
    """
    Receives Webhook events from Paperless-ngx.
    Returns 202 immediately to avoid blocking the Paperless instance.
    """
    try:
        # Depending on how Paperless sends the webhook (JSON or Form)
        payload = await request.json()
    except ValueError:  # includes json.JSONDecodeError
        # Fallback if empty or not JSON
        payload = {}

    # Offload the processing
    background_tasks.add_task(process_sync, payload)

    return {"message": "Sync job accepted"}

@api_app.get("/health")
async def health_check():
    """Simple health check endpoint."""
    return {"status": "ok", "service": "paperless-mcp-server"}

@api_app.get("/test-connection")
async def test_connection():
    """
    Actively test the connection to Paperless-ngx API and ChromaDB.
    Returns 200 if everything is configured correctly.
    """
    client = PaperlessAPIClient()
    try:
        # Test Paperless API
        # We fetch 1 document just to verify token and URL
        response = await client._get("documents/", params={"page_size": 1})
        paperless_ok = "results" in response

        # Test VectorStore (ChromaDB)
        from semantic.vector_store import vector_store
        vector_store._ensure_initialized()
        chroma_ok = vector_store.collection is not None

        return {
            "status": "success",
            "paperless_connected": paperless_ok,
            "vector_store_initialized": chroma_ok
        }
    except Exception as e:
        logger.error(f"Connection test failed: {e}")
        return Response(content=f"Connection test failed: {e}", status_code=status.HTTP_500_INTERNAL_SERVER_ERROR)
    finally:
        await client.close()

# Mount the FastMCP streamable HTTP app at the root.
# Explicit routes defined above take precedence.
api_app.mount("/", mcp_asgi_app)

# Bearer auth wraps everything — FastAPI routes and the mounted MCP app.
# This is the ASGI entry point (uvicorn server.app:app).
app = HostHintMiddleware(
    BearerAuthMiddleware(api_app, settings.mcp_auth_token, settings.webhook_auth_token)
)
