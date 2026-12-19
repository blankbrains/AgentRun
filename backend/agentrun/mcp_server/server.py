"""AgentRun MCP server: exposes sandbox file/search/command tools over MCP.

Tools exposed to the agent (via ToolProxy):
  - search_code, read_file, edit_file, run_command
Internal tools used by the engine (not advertised to the LLM):
  - verify_task, cleanup_sandbox
"""

import asyncio
import json
import logging
from contextlib import asynccontextmanager

from mcp.server.fastmcp import FastMCP

from ..config import get_settings
from .sandbox import SandboxError, SandboxManager

logger = logging.getLogger(__name__)

_manager: SandboxManager | None = None
_reaper_task: asyncio.Task | None = None


def get_manager() -> SandboxManager:
    """Lazily create the process-wide manager and reaper.

    Tool calls keep all state keyed by run_id and rediscover containers by
    Docker labels, so the manager must survive independently of any single
    MCP session lifecycle.
    """
    global _manager, _reaper_task
    if _manager is None:
        _manager = SandboxManager(get_settings())
    try:
        loop = asyncio.get_running_loop()
        if _reaper_task is None or _reaper_task.done():
            _reaper_task = loop.create_task(_manager.reaper_loop(interval_seconds=60.0))
    except RuntimeError:
        pass
    return _manager


@asynccontextmanager
async def lifespan(server: FastMCP):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = get_settings()
    get_manager()
    logger.info(
        "AgentRun MCP server started image=%s data_dir=%s benchmarks=%s",
        settings.sandbox_image,
        settings.data_path,
        settings.benchmarks_path,
    )
    yield {}


mcp = FastMCP(
    "agentrun-tools",
    instructions=(
        "Code troubleshooting tools for AgentRun. File tools operate on the run's isolated "
        "workspace; run_command executes inside a no-network Docker sandbox with resource limits."
    ),
    host=get_settings().mcp_host,
    port=get_settings().mcp_port,
    streamable_http_path="/mcp",
    stateless_http=False,
    lifespan=lifespan,
)


def _error_json(message: str) -> str:
    return json.dumps({"ok": False, "error": message}, ensure_ascii=False)


@mcp.tool()
async def search_code(run_id: str, pattern: str, path: str = ".", max_results: int = 30) -> str:
    """Search text or a regex pattern in files under the workspace. Returns file:line:content matches."""
    try:
        max_results = max(1, min(100, int(max_results)))
        return await get_manager().search_code(run_id, pattern, path or ".", max_results)
    except SandboxError as exc:
        return _error_json(str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.exception("search_code failed")
        return _error_json(f"search failed: {exc}")


@mcp.tool()
async def read_file(run_id: str, path: str, start_line: int | None = None, end_line: int | None = None) -> str:
    """Read a text file from the workspace with line numbers."""
    try:
        return await get_manager().read_file(run_id, path, start_line, end_line)
    except SandboxError as exc:
        return _error_json(str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.exception("read_file failed")
        return _error_json(f"read failed: {exc}")


@mcp.tool()
async def edit_file(
    run_id: str,
    path: str,
    new_str: str,
    mode: str = "replace",
    old_str: str | None = None,
    replace_all: bool = False,
) -> str:
    """Edit a workspace file: mode=replace (old_str -> new_str), mode=create or mode=append."""
    try:
        return await get_manager().edit_file(run_id, path, mode, old_str, new_str, replace_all)
    except SandboxError as exc:
        return _error_json(str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.exception("edit_file failed")
        return _error_json(f"edit failed: {exc}")


@mcp.tool()
async def run_command(run_id: str, command: str, cwd: str = ".", timeout_seconds: int = 30) -> str:
    """Run a shell command inside the isolated no-network sandbox and return exit code and output."""
    try:
        timeout_seconds = max(1, min(600, int(timeout_seconds)))
        result = await get_manager().run_command(run_id, command, cwd or ".", timeout_seconds)
        payload = {"ok": result.exit_code == 0, **result.to_dict()}
        return json.dumps(payload, ensure_ascii=False)
    except SandboxError as exc:
        return _error_json(str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.exception("run_command failed")
        return _error_json(f"command failed: {exc}")


@mcp.tool()
async def verify_task(run_id: str, task_id: str, test_command: str, timeout_seconds: int = 120) -> str:
    """Internal: copy the workspace, inject hidden tests and run verification in a fresh sandbox."""
    result = await get_manager().verify_task(run_id, task_id, test_command, int(timeout_seconds))
    return json.dumps(result, ensure_ascii=False)


@mcp.tool()
async def cleanup_sandbox(run_id: str) -> str:
    """Internal: stop and remove the sandbox container for a run."""
    try:
        await get_manager().cleanup(run_id)
        return json.dumps({"ok": True, "run_id": run_id}, ensure_ascii=False)
    except Exception as exc:  # noqa: BLE001
        return _error_json(str(exc))
