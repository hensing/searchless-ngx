"""Bearer-token authentication as plain ASGI middleware.

Plain ASGI (not Starlette's BaseHTTPMiddleware) so streamed MCP responses pass
through untouched, and so it wraps the mounted MCP app as well as the FastAPI
routes. Only /health stays open (Docker healthcheck).
"""
import hmac

from loguru import logger

OPEN_PATHS = frozenset({"/health"})
WEBHOOK_PATH = "/webhook/sync"
EXAMPLE_TOKEN = "changeme"


def _bearer(scope) -> bytes | None:
    """The credentials of the first Authorization header, if it is a Bearer one."""
    for name, value in scope.get("headers", []):
        if name == b"authorization":
            scheme, _, credentials = value.partition(b" ")
            if scheme.lower() != b"bearer":
                return None
            return credentials.strip()
    return None


class BearerAuthMiddleware:
    """Main token on every route; the optional webhook token only on POST /webhook/sync."""

    def __init__(self, app, token: str | None, webhook_token: str | None = None):
        self.app = app
        self.token = token or None
        self._token_bytes = self.token.encode() if self.token else b""
        self._webhook_bytes = webhook_token.encode() if webhook_token else b""

    def _authorized(self, scope) -> bool:
        credentials = _bearer(scope)
        if credentials is None:
            return False
        if hmac.compare_digest(credentials, self._token_bytes):
            return True
        return bool(
            self._webhook_bytes
            and scope["type"] == "http"
            and scope.get("method") == "POST"
            and scope.get("path", "") == WEBHOOK_PATH
            and hmac.compare_digest(credentials, self._webhook_bytes)
        )

    async def __call__(self, scope, receive, send):
        if (
            self.token is None
            or scope["type"] not in ("http", "websocket")
            or scope.get("path", "") in OPEN_PATHS
            or self._authorized(scope)
        ):
            await self.app(scope, receive, send)
            return

        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return

        body = b'{"detail":"Unauthorized: missing or invalid bearer token"}'
        await send({
            "type": "http.response.start",
            "status": 401,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                (b"www-authenticate", b'Bearer realm="searchless-ngx"'),
            ],
        })
        await send({"type": "http.response.body", "body": body})


class HostHintMiddleware:
    """Explain the MCP SDK's 421 response, which only logs "Invalid Host header".

    The SDK accepts only Host values listed in allowed_hosts (exact match,
    including the port). A request through any other name, such as an OrbStack
    *.orb.local domain or a reverse proxy, gets HTTP 421. This logs which Host was
    refused and how to allow it.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_hint(message):
            if message["type"] == "http.response.start" and message.get("status") == 421:
                host = next(
                    (v.decode("latin-1") for k, v in scope.get("headers", []) if k == b"host"),
                    "",
                )
                logger.warning(
                    f"Refused MCP request for Host '{host}' (HTTP 421). To allow this "
                    f"name, add it to MCP_ALLOWED_HOSTS in .env, exactly as sent, "
                    f"including the port if there is one, e.g. "
                    f"MCP_ALLOWED_HOSTS={host}"
                )
            await send(message)

        await self.app(scope, receive, send_with_hint)


def log_allowed_hosts(allowed_hosts: list[str]) -> None:
    logger.info(
        "MCP endpoint accepts Host: " + ", ".join(allowed_hosts)
        + ". Other names get HTTP 421; add them to MCP_ALLOWED_HOSTS."
    )


def log_auth_status(token: str | None, webhook_token: str | None = None) -> None:
    if not token:
        logger.warning(
            "MCP_AUTH_TOKEN is not set — authentication is DISABLED. Anyone who can "
            "reach this server can read the whole archive. Set MCP_AUTH_TOKEN in .env."
        )
        if webhook_token:
            logger.warning(
                "WEBHOOK_AUTH_TOKEN is set but has no effect without MCP_AUTH_TOKEN."
            )
        return
    if token == EXAMPLE_TOKEN:
        logger.warning("!" * 60)
        logger.warning(
            "MCP_AUTH_TOKEN is still the example value 'changeme'. It works, but is "
            "not a secret. Generate a real one: openssl rand -hex 32 — then update "
            ".env, the Open WebUI connection and the Paperless webhook header."
        )
        logger.warning("!" * 60)
    else:
        logger.info("Bearer authentication enabled for all routes except /health.")
    if webhook_token:
        if webhook_token == token:
            logger.warning(
                "WEBHOOK_AUTH_TOKEN equals MCP_AUTH_TOKEN, so the Paperless webhook "
                "header still grants full access. Generate a separate one."
            )
        else:
            logger.info(f"Webhook token set: it only authorizes POST {WEBHOOK_PATH}.")
