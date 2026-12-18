import httpx
import pytest
from fastapi import FastAPI
from fastapi.responses import StreamingResponse

from server.auth import BearerAuthMiddleware


def _make_app(token):
    inner = FastAPI()

    @inner.get("/health")
    async def health():
        return {"status": "ok"}

    @inner.post("/sync/all")
    async def sync_all():
        return {"ok": True}

    @inner.get("/stream")
    async def stream():
        async def gen():
            for i in range(3):
                yield f"chunk{i}\n"
        return StreamingResponse(gen(), media_type="text/plain")

    return BearerAuthMiddleware(inner, token)


async def _client(token):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=_make_app(token)), base_url="http://t")


@pytest.mark.asyncio
async def test_no_token_everything_open():
    async with await _client(None) as c:
        assert (await c.post("/sync/all")).status_code == 200


@pytest.mark.asyncio
async def test_missing_or_wrong_token_is_401():
    async with await _client("s3cret") as c:
        r = await c.post("/sync/all")
        assert r.status_code == 401
        assert r.headers["www-authenticate"].startswith("Bearer")
        r = await c.post("/sync/all", headers={"Authorization": "Bearer wrong"})
        assert r.status_code == 401
        r = await c.post("/sync/all", headers={"Authorization": "Basic s3cret"})
        assert r.status_code == 401


@pytest.mark.asyncio
async def test_correct_token_passes():
    async with await _client("s3cret") as c:
        r = await c.post("/sync/all", headers={"Authorization": "Bearer s3cret"})
        assert r.status_code == 200


@pytest.mark.asyncio
async def test_health_always_open():
    async with await _client("s3cret") as c:
        assert (await c.get("/health")).status_code == 200


@pytest.mark.asyncio
async def test_streaming_passes_through():
    async with await _client("s3cret") as c:
        r = await c.get("/stream", headers={"Authorization": "Bearer s3cret"})
        assert r.status_code == 200
        assert r.text == "chunk0\nchunk1\nchunk2\n"


def _make_webhook_app(token, webhook_token):
    inner = FastAPI()

    @inner.post("/sync/all")
    async def sync_all():
        return {"ok": True}

    @inner.api_route("/webhook/sync", methods=["GET", "POST"])
    async def webhook():
        return {"ok": True}

    return BearerAuthMiddleware(inner, token, webhook_token)


async def _webhook_client(token="s3cret", webhook_token="hook"):
    app = _make_webhook_app(token, webhook_token)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


HOOK = {"Authorization": "Bearer hook"}
MAIN = {"Authorization": "Bearer s3cret"}


@pytest.mark.asyncio
async def test_webhook_token_passes_on_webhook_post():
    async with await _webhook_client() as c:
        assert (await c.post("/webhook/sync", headers=HOOK)).status_code == 200


@pytest.mark.asyncio
async def test_webhook_token_refused_elsewhere():
    async with await _webhook_client() as c:
        assert (await c.post("/sync/all", headers=HOOK)).status_code == 401
        assert (await c.get("/webhook/sync", headers=HOOK)).status_code == 401
        assert (await c.post("/webhook/sync/", headers=HOOK)).status_code == 401
        assert (await c.post("/mcp", headers=HOOK)).status_code == 401


@pytest.mark.asyncio
async def test_main_token_still_passes_on_webhook():
    async with await _webhook_client() as c:
        assert (await c.post("/webhook/sync", headers=MAIN)).status_code == 200
        assert (await c.post("/sync/all", headers=MAIN)).status_code == 200


@pytest.mark.asyncio
async def test_wrong_token_refused_on_webhook():
    async with await _webhook_client() as c:
        r = await c.post("/webhook/sync", headers={"Authorization": "Bearer nope"})
        assert r.status_code == 401
        assert (await c.post("/webhook/sync")).status_code == 401


@pytest.mark.asyncio
async def test_webhook_token_without_main_token_leaves_everything_open():
    async with await _webhook_client(token=None) as c:
        assert (await c.post("/sync/all")).status_code == 200
