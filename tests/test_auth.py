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
