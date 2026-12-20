"""Tool registry: built-in MCP tools + external MCP servers (federated).

The registry is the single source of truth for "which tools exist". Built-in
tools come from ``engine/tools.py``; external MCP servers are declared in
server-side config only (``config/harness.yaml`` → ``external_mcp_servers``),
discovered via MCP ``list_tools`` and exposed to the model under a namespaced
name ``mcp__<server>__<tool>`` (Claude Code / Codex MCP naming convention).

Profiles reference tools by registry name. A profile may declare a wildcard
``mcp__<server>__*`` to allow every tool from one server; request-time config
can never introduce a new server or tool (same allowlist principle as plugins).
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any

import yaml

from .config import Settings
from .engine.tools import EXPOSED_TOOL_NAMES, READ_ONLY_TOOLS, TOOL_DEFINITIONS
from .mcp_client import MCPClient, connect_mcp

logger = logging.getLogger(__name__)

BUILTIN_NAMES: frozenset[str] = frozenset(EXPOSED_TOOL_NAMES)
MCP_PREFIX = "mcp__"
DISCOVERY_TTL_SECONDS = 120.0


@dataclass
class ToolSpec:
    name: str
    description: str = ""
    parameters: dict[str, Any] = field(default_factory=dict)
    server: str | None = None  # None = built-in
    read_only: bool = False

    def openai_definition(self) -> dict[str, Any]:
        schema = self.parameters or {"type": "object", "properties": {}}
        # Converge external tool schemas: drop unsupported keywords and force
        # an object schema with additionalProperties=false (same contract as
        # the built-in tools).
        schema = _converge_schema(schema)
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": (self.description or f"External MCP tool {self.name}")[:1024],
                "parameters": schema,
            },
        }


def _converge_schema(schema: Any) -> dict[str, Any]:
    if not isinstance(schema, dict):
        return {"type": "object", "properties": {}, "additionalProperties": False}
    clean = dict(schema)
    clean.setdefault("type", "object")
    if clean.get("type") == "object":
        props = clean.get("properties")
        clean["properties"] = props if isinstance(props, dict) else {}
        clean["additionalProperties"] = False
    clean.pop("$schema", None)
    clean.pop("$defs", None)
    return clean


def builtin_specs() -> dict[str, ToolSpec]:
    specs: dict[str, ToolSpec] = {}
    for definition in TOOL_DEFINITIONS:
        fn = definition.get("function") or {}
        name = str(fn.get("name") or "")
        if not name:
            continue
        specs[name] = ToolSpec(
            name=name,
            description=str(fn.get("description") or ""),
            parameters=dict(fn.get("parameters") or {}),
            server=None,
            read_only=name in READ_ONLY_TOOLS,
        )
    return specs


def external_servers(settings: Settings) -> list[dict[str, str]]:
    """Server-side declared external MCP servers (never taken from run requests)."""
    path = settings.harness_path
    if not path.exists():
        return []
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception as exc:  # noqa: BLE001
        logger.warning("cannot read external_mcp_servers from %s: %s", path, exc)
        return []
    items = raw.get("external_mcp_servers") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        return []
    servers: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        url = str(item.get("url") or "").strip()
        if not name or not url or name in seen:
            continue
        seen.add(name)
        servers.append({"name": name, "url": url, "prefix": str(item.get("prefix") or name)})
    return servers


class ToolRegistry:
    """Discover and execute external MCP tools alongside the built-in ones."""

    def __init__(self, settings: Settings, *, ttl_seconds: float = DISCOVERY_TTL_SECONDS):
        self.settings = settings
        self.ttl_seconds = ttl_seconds
        self._specs: dict[str, ToolSpec] = builtin_specs()
        self._external: dict[str, ToolSpec] = {}
        self._clients: dict[str, MCPClient] = {}
        self._discovered_at: float = 0.0
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------ discovery

    async def ensure_discovered(self, *, force: bool = False) -> dict[str, ToolSpec]:
        async with self._lock:
            if (
                not force
                and self._discovered_at
                and time.monotonic() - self._discovered_at < self.ttl_seconds
            ):
                return dict(self._specs)
            servers = external_servers(self.settings)
            external: dict[str, ToolSpec] = {}
            for item in servers:
                prefix = item["prefix"]
                try:
                    client = await self._get_client(item["name"], item["url"])
                    tools = await self._list_tools(client)
                except Exception as exc:  # noqa: BLE001 - a dead server must not break runs
                    logger.warning("external MCP server '%s' unavailable: %s", item["name"], exc)
                    continue
                for tool in tools:
                    raw_name = str(getattr(tool, "name", "") or "")
                    if not raw_name:
                        continue
                    full_name = f"{MCP_PREFIX}{prefix}__{raw_name}"
                    if not _valid_tool_name(full_name):
                        continue
                    input_schema = getattr(tool, "inputSchema", None) or {}
                    external[full_name] = ToolSpec(
                        name=full_name,
                        description=str(getattr(tool, "description", "") or ""),
                        parameters=dict(input_schema) if isinstance(input_schema, dict) else {},
                        server=item["name"],
                        read_only=False,
                    )
            self._external = external
            self._specs = {**builtin_specs(), **external}
            self._discovered_at = time.monotonic()
            return dict(self._specs)

    async def _get_client(self, name: str, url: str) -> MCPClient:
        client = self._clients.get(name)
        if client is not None and client.session is not None:
            return client
        client = await connect_mcp(url, retries=2, delay=0.5)
        self._clients[name] = client
        return client

    async def _list_tools(self, client: MCPClient) -> list[Any]:
        if client.session is None:
            return []
        result = await client.session.list_tools()
        return list(getattr(result, "tools", []) or [])

    async def aclose(self) -> None:
        for name, client in list(self._clients.items()):
            try:
                await client.__aexit__(None, None, None)
            except Exception:  # noqa: BLE001
                logger.debug("error closing external MCP client %s", name, exc_info=True)
        self._clients.clear()
        self._discovered_at = 0.0

    # ------------------------------------------------------------ lookup

    async def specs(self) -> dict[str, ToolSpec]:
        return await self.ensure_discovered()

    async def get(self, name: str) -> ToolSpec | None:
        specs = await self.ensure_discovered()
        return specs.get(name)

    def cached_external_names(self) -> set[str]:
        return set(self._external)

    async def call(self, name: str, arguments: dict[str, Any], *, timeout_seconds: float = 60.0) -> str:
        spec = await self.get(name)
        if spec is None or spec.server is None:
            raise KeyError(f"external tool '{name}' is not registered")
        servers = {item["name"]: item for item in external_servers(self.settings)}
        item = servers.get(spec.server)
        if item is None:
            raise KeyError(f"external MCP server '{spec.server}' is no longer configured")
        client = await self._get_client(item["name"], item["url"])
        # Derive the original tool name from the namespaced registry name.
        raw_name = name.split("__", 2)[-1]
        content, _is_error = await asyncio.wait_for(
            client.call_tool(raw_name, arguments, timeout_seconds=timeout_seconds),
            timeout=timeout_seconds + 5.0,
        )
        return content


def _valid_tool_name(name: str) -> bool:
    if not name or len(name) > 64:
        return False
    return all(ch.isalnum() or ch in "_-." for ch in name)


def expand_profile_tools(declared: list[str], available: set[str]) -> list[str]:
    """Expand ``mcp__server__*`` wildcards in a profile against discovered tools."""
    out: list[str] = []
    for name in declared:
        token = str(name).strip()
        if not token:
            continue
        if token.endswith("*"):
            prefix = token[:-1]
            matched = sorted(n for n in available if n.startswith(prefix))
            out.extend(matched)
        else:
            out.append(token)
    # preserve order, drop dupes
    return list(dict.fromkeys(out))
