"""Opt-in JSONL log of MCP tool calls (raw material for future evaluation cases).

Enable with TOOL_LOG_PATH=/data/tool_calls.jsonl. One line per call: timestamp,
tool, arguments, returned document IDs, latency, error. Contains user queries, so
it stays local and is off by default.
"""
import functools
import json
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from loguru import logger

from core.config import settings

_DOC_ID = re.compile(r"/documents/(\d+)/details")


def _clean_args(kwargs: dict) -> dict:
    # Unresolved pydantic Field defaults (direct calls) are not real arguments.
    return {k: v for k, v in kwargs.items() if not hasattr(v, "default")}


def _write(record: dict) -> None:
    path = settings.tool_log_path
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    except OSError as e:
        logger.warning(f"Could not write tool log to {path}: {e}")


def logged_tool(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Wrap an async tool; signature is preserved for MCP schema generation."""

    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        if not settings.tool_log_path:
            return await fn(*args, **kwargs)
        start = time.perf_counter()
        error = None
        result = None
        try:
            result = await fn(*args, **kwargs)
            return result
        except Exception as e:
            error = str(e)
            raise
        finally:
            text = result if isinstance(result, str) else ""
            _write({
                "ts": datetime.now(UTC).isoformat(timespec="seconds"),
                "tool": fn.__name__,
                "args": _clean_args(kwargs),
                "doc_ids": list(dict.fromkeys(int(i) for i in _DOC_ID.findall(text))),
                "latency_ms": round((time.perf_counter() - start) * 1000),
                "error": error,
            })

    return wrapper
