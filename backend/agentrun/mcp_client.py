from __future__ import annotations

import asyncio
import json
import logging
import time
from contextlib import AsyncExitStack
from datetime import timedelta
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

logger = logging.getLogger(__name__)


class MCPConnectionError(Exception):
    pass


class MCPClient:
    """Thin async wrapper around the official MCP streamable-HTTP client."""

    def __init__(self, url: str, connect_timeout: float = 15.0, read_timeout: float = 300.0):
        self.url = url
        self.connect_timeout = connect_timeout
        self.read_timeout = read_timeout
        self._stack: AsyncExitStack | None = None
        self.session: ClientSession | None = None
        self.connected_at: float = 0.0
        self.last_used_at: float = 0.0

    async def __aenter__(self) -> "MCPClient":
        self._stack = AsyncExitStack()
        try:
            read_stream, write_stream, _ = await self._stack.enter_async_context(
                streamablehttp_client(
                    self.url,
                    timeout=self.connect_timeout,
                    sse_read_timeout=self.read_timeout,
                )
            )
            self.session = await self._stack.enter_async_context(ClientSession(read_stream, write_stream))
            await self.session.initialize()
            now = time.monotonic()
            self.connected_at = now
            self.last_used_at = now
        except Exception as exc:
            await self.__aexit__(None, None, None)
            raise MCPConnectionError(f"failed to connect to MCP server at {self.url}: {exc}") from exc
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if self._stack is not None:
            try:
                await self._stack.aclose()
            except Exception:  # pragma: no cover - best effort cleanup
                logger.debug("error while closing MCP client", exc_info=True)
        self._stack = None
        self.session = None

    @property
    def usable(self) -> bool:
        return self.session is not None and self._stack is not None

    async def call_tool(
        self, name: str, arguments: dict[str, Any], timeout_seconds: float | None = None
    ) -> tuple[str, bool]:
        if self.session is None:
            raise MCPConnectionError("MCP client is not connected")
        read_timeout = timedelta(seconds=timeout_seconds or self.read_timeout)
        self.last_used_at = time.monotonic()
        result = await self.session.call_tool(name, arguments=arguments, read_timeout_seconds=read_timeout)
        parts: list[str] = []
        for item in result.content or []:
            text = getattr(item, "text", None)
            if isinstance(text, str):
                parts.append(text)
        if parts:
            content = "\n".join(parts)
        elif result.structuredContent is not None:
            content = json.dumps(result.structuredContent, ensure_ascii=False, default=str)
        else:
            content = ""
        return content, bool(result.isError)


async def connect_mcp(url: str, retries: int = 5, delay: float = 1.0) -> MCPClient:
    last_error: Exception | None = None
    for attempt in range(retries):
        client = MCPClient(url)
        try:
            return await client.__aenter__()
        except Exception as exc:
            last_error = exc
            logger.warning("MCP connect attempt %s/%s failed: %s", attempt + 1, retries, exc)
            await asyncio.sleep(delay)
    raise MCPConnectionError(f"could not connect to MCP server after {retries} attempts: {last_error}")


class MCPClientPool:
    """Small idle pool so consecutive runs reuse an already-initialized MCP session.

    Every run used to pay the full connect + ``initialize`` handshake (with up
    to 6 retries) before its first tool call. The pool keeps a few warm clients
    keyed by URL; ``acquire`` reuses an idle one when it is still fresh and
    ``release`` returns it (or closes it when broken / expired / pool full).
    """

    def __init__(
        self,
        url: str,
        *,
        max_idle: int = 4,
        max_age_seconds: float = 300.0,
        connect_retries: int = 6,
        connect_delay: float = 1.0,
    ):
        self.url = url
        self.max_idle = max(0, max_idle)
        self.max_age_seconds = max_age_seconds
        self.connect_retries = connect_retries
        self.connect_delay = connect_delay
        self._idle: list[MCPClient] = []
        self._lock = asyncio.Lock()
        self.stats = {"created": 0, "reused": 0, "discarded": 0}

    def _fresh(self, client: MCPClient) -> bool:
        return (
            client.usable
            and client.url == self.url
            and (self.max_age_seconds <= 0 or (time.monotonic() - client.connected_at) < self.max_age_seconds)
        )

    async def acquire(self) -> MCPClient:
        async with self._lock:
            while self._idle:
                client = self._idle.pop()
                if self._fresh(client):
                    self.stats["reused"] += 1
                    return client
                self.stats["discarded"] += 1
                try:
                    await client.__aexit__(None, None, None)
                except Exception:  # noqa: BLE001
                    pass
        client = await connect_mcp(self.url, retries=self.connect_retries, delay=self.connect_delay)
        self.stats["created"] += 1
        return client

    async def release(self, client: MCPClient | None) -> None:
        if client is None:
            return
        if self.max_idle > 0 and self._fresh(client):
            async with self._lock:
                if len(self._idle) < self.max_idle:
                    self._idle.append(client)
                    return
        try:
            await client.__aexit__(None, None, None)
        except Exception:  # noqa: BLE001
            pass

    async def aclose(self) -> None:
        async with self._lock:
            clients = list(self._idle)
            self._idle.clear()
        for client in clients:
            try:
                await client.__aexit__(None, None, None)
            except Exception:  # noqa: BLE001
                pass
