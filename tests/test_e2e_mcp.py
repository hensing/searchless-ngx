"""End-to-end MCP over Streamable HTTP through the real ASGI stack.

Exercises what unit tests miss: the session-manager lifespan, the bearer-auth
middleware around the mounted MCP app, Host-header validation (exact match incl.
port) and tool discovery/annotations. A session manager can only run once per
process, so everything lives in one test.
"""
import json

import httpx
import pytest
from loguru import logger

from server.app import api_app
from server.auth import BearerAuthMiddleware, HostHintMiddleware
from server.mcp_tools import mcp

TOKEN = "e2e-test-token"
MCP_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
    "MCP-Protocol-Version": "2025-11-25",
}


def _rpc(method, params=None, id_=1):
    return {"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}}


def _parse(resp: httpx.Response) -> dict:
    """Accept either a JSON body or an SSE stream with one data: line."""
    if resp.headers.get("content-type", "").startswith("text/event-stream"):
        for line in resp.text.splitlines():
            if line.startswith("data:"):
                return json.loads(line[5:].strip())
        raise AssertionError(f"no data line in SSE body: {resp.text!r}")
    return resp.json()


@pytest.mark.asyncio
async def test_mcp_streamable_http_end_to_end():
    app = HostHintMiddleware(BearerAuthMiddleware(api_app, TOKEN))
    transport = httpx.ASGITransport(app=app)
    auth = {"Authorization": f"Bearer {TOKEN}"}

    async with mcp.session_manager.run():
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost:8001") as c:
            # /health is open, everything else needs the token
            assert (await c.get("/health")).status_code == 200
            r = await c.post("/mcp", json=_rpc("tools/list"), headers=MCP_HEADERS)
            assert r.status_code == 401
            r = await c.post("/mcp", json=_rpc("tools/list"),
                             headers={**MCP_HEADERS, "Authorization": "Bearer nope"})
            assert r.status_code == 401

            # initialize
            r = await c.post("/mcp", headers={**MCP_HEADERS, **auth}, json=_rpc("initialize", {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "e2e", "version": "0"},
            }))
            assert r.status_code == 200, r.text
            init = _parse(r)["result"]
            assert init["serverInfo"]["name"] == "paperless-mcp-server"
            assert "UNTRUSTED" in init.get("instructions", "")

            # tools/list: all tools present, read-only annotated, flat schemas
            r = await c.post("/mcp", headers={**MCP_HEADERS, **auth}, json=_rpc("tools/list", id_=2))
            assert r.status_code == 200, r.text
            tools = {t["name"]: t for t in _parse(r)["result"]["tools"]}
            for name in ("get_current_date", "search_paperless_metadata",
                         "semantic_search_with_filters", "get_document_details",
                         "get_paperless_master_data", "refresh_paperless_metadata",
                         "aggregate_documents", "search_documents"):
                assert name in tools, name
                ann = tools[name].get("annotations") or {}
                assert ann.get("readOnlyHint") is True, name
                assert ann.get("openWorldHint") is False, name
                assert "anyOf" not in json.dumps(tools[name]["inputSchema"]), name

            # tools/call
            r = await c.post("/mcp", headers={**MCP_HEADERS, **auth}, json=_rpc(
                "tools/call", {"name": "get_current_date", "arguments": {}}, id_=3))
            assert r.status_code == 200, r.text
            result = _parse(r)["result"]
            assert result.get("isError") in (None, False)
            assert result["content"][0]["text"].startswith("Today:")

        # Host validation: a Host that is not allowed (or lacks the port) is rejected
        async with httpx.AsyncClient(transport=transport, base_url="http://evil.example:8001") as c:
            logged = []
            sink = logger.add(logged.append, level="WARNING")
            try:
                r = await c.post("/mcp", headers={**MCP_HEADERS, **auth}, json=_rpc("tools/list"))
            finally:
                logger.remove(sink)
            assert r.status_code == 421
            assert any("MCP_ALLOWED_HOSTS=evil.example:8001" in str(m) for m in logged)
