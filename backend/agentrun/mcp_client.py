from __future__ import annotations

import asyncio
import json
import logging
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

    async def call_tool(
        self, name: str, arguments: dict[str, Any], timeout_seconds: float | None = None
    ) -> tuple[str, bool]:
        if self.session is None:
            raise MCPConnectionError("MCP client is not connected")
        read_timeout = timedelta(seconds=timeout_seconds or self.read_timeout)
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
