import json

import pytest

from core.tool_log import logged_tool


@pytest.mark.asyncio
async def test_tool_log_writes_jsonl(tmp_path, monkeypatch):
    log = tmp_path / "calls.jsonl"
    monkeypatch.setattr("core.tool_log.settings.tool_log_path", str(log))

    @logged_tool
    async def fake_tool(query: str = ""):
        return "x http://p/documents/7/details y http://p/documents/9/details z /documents/7/details"

    await fake_tool(query="strom")
    rec = json.loads(log.read_text().strip())
    assert rec["tool"] == "fake_tool"
    assert rec["args"] == {"query": "strom"}
    assert rec["doc_ids"] == [7, 9]
    assert rec["error"] is None


@pytest.mark.asyncio
async def test_tool_log_off_by_default(tmp_path, monkeypatch):
    monkeypatch.setattr("core.tool_log.settings.tool_log_path", None)

    @logged_tool
    async def fake_tool():
        return "ok"

    assert await fake_tool() == "ok"
    assert list(tmp_path.iterdir()) == []
