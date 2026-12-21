from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shlex
import shutil
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import docker
from docker.errors import DockerException, ImageNotFound, NotFound

from ..config import Settings, get_settings

logger = logging.getLogger(__name__)

_RUN_ID_RE = re.compile(r"^[0-9a-fA-F-]{36}$")
_TASK_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")

# Root-level files that determine how tests are collected/executed. They must
# be restored from the trusted baseline before verification so an agent cannot
# "fix" the issue by weakening or monkey-patching the test harness itself.
PROTECTED_ROOT_FILES: tuple[str, ...] = (
    "conftest.py",
    "pytest.ini",
    "tox.ini",
    "setup.cfg",
    "pyproject.toml",
    "sitecustomize.py",
    "usercustomize.py",
)


class SandboxError(Exception):
    pass


def _truncate_output(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    head = int(max_chars * 0.55)
    tail = max_chars - head - 80
    omitted = len(text) - head - tail
    marker = f"\n...[output truncated: omitted {omitted} chars]...\n"
    return text[:head] + marker + text[-tail:]


@dataclass
class CommandResult:
    exit_code: int | None
    output: str
    timed_out: bool
    duration_ms: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "exit_code": self.exit_code,
            "output": self.output,
            "timed_out": self.timed_out,
            "duration_ms": self.duration_ms,
        }


class SandboxManager:
    """Docker-backed execution sandbox manager.

    Each run gets a container with:
      - no network (network_mode=none)
      - read-only root filesystem, writable workspace bind + tmpfs /tmp
      - CPU / memory / pids limits, all capabilities dropped, no-new-privileges
      - hard wall-clock timeout on every command and automatic cleanup/reaping
    """

    def __init__(self, settings: Settings | None = None, docker_client: Any | None = None):
        self.settings = settings or get_settings()
        self.data_dir = self.settings.data_path
        self.runs_dir = self.data_dir / "runs"
        self.benchmarks_dir = self.settings.benchmarks_path
        self._client = docker_client
        self._containers: dict[str, Any] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self.max_output_chars = int(self.settings.sandbox_max_output_chars)
        # Resolved once: host-side ripgrep binary used by search_code (None -> Python walker)
        self._rg_path = shutil.which("rg")

    # ------------------------------------------------------- docker integration

    @property
    def client(self):
        if self._client is None:
            try:
                self._client = docker.from_env()
            except DockerException as exc:
                raise SandboxError(f"cannot connect to Docker daemon: {exc}") from exc
        return self._client

    def _lock_for(self, run_id: str) -> asyncio.Lock:
        lock = self._locks.get(run_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[run_id] = lock
        return lock

    @staticmethod
    def _validate_run_id(run_id: str) -> str:
        if not isinstance(run_id, str) or not _RUN_ID_RE.match(run_id):
            raise SandboxError("invalid run_id")
        return run_id

    @staticmethod
    def _validate_task_id(task_id: str) -> str:
        if not isinstance(task_id, str) or not _TASK_ID_RE.match(task_id) or ".." in task_id:
            raise SandboxError("invalid task_id")
        return task_id

    def workspace_path(self, run_id: str) -> Path:
        self._validate_run_id(run_id)
        return self.runs_dir / run_id / "workspace"

    def eval_workspace_path(self, run_id: str) -> Path:
        self._validate_run_id(run_id)
        return self.runs_dir / run_id / "eval_workspace"

    def _safe_workspace_file(self, workspace: Path, rel_path: str) -> Path:
        ws = workspace.resolve()
        raw = str(rel_path).replace("\\", "/")
        if not raw or raw.startswith("/") or "\x00" in raw:
            raise SandboxError("path must be relative to the workspace")
        candidate = (ws / raw).resolve()
        try:
            candidate.relative_to(ws)
        except ValueError as exc:
            raise SandboxError("path escapes the workspace") from exc
        return candidate

    def _safe_host_file(self, workspace: Path, candidate: Path) -> bool:
        """True only for regular files physically located inside ``workspace``.

        Host-side tools (search/diff) run outside the sandbox container, so a
        symlink planted by the agent inside the workspace would otherwise make
        the host read arbitrary files (e.g. /etc/passwd) and leak them back
        into model context. Never follow links here.
        """
        try:
            if candidate.is_symlink():
                return False
            if not candidate.is_file():
                return False
            ws = workspace.resolve()
            resolved = candidate.resolve()
            resolved.relative_to(ws)
            return True
        except (OSError, ValueError):
            return False

    def _container_kwargs(self, run_id: str, workspace: Path, *, command: Any) -> dict[str, Any]:
        mem = f"{int(self.settings.sandbox_memory_mb)}m"
        kwargs: dict[str, Any] = {
            "image": self.settings.sandbox_image,
            "command": command,
            "detach": True,
            "name": f"agentrun-sbx-{run_id[:8]}-{uuid.uuid4().hex[:6]}",
            "working_dir": "/workspace",
            "network_mode": "none",
            "mem_limit": mem,
            "memswap_limit": mem,
            "nano_cpus": int(float(self.settings.sandbox_cpu_limit) * 1_000_000_000),
            "pids_limit": int(self.settings.sandbox_pids_limit),
            "read_only": True,
            "tmpfs": {"/tmp": "rw,nosuid,nodev,size=64m"},
            "cap_drop": ["ALL"],
            "security_opt": ["no-new-privileges:true"],
            "volumes": {str(workspace): {"bind": "/workspace", "mode": "rw"}},
            "environment": {
                "HOME": "/tmp",
                "TMPDIR": "/tmp",
                "PYTHONPATH": "/workspace",
                "PYTHONDONTWRITEBYTECODE": "1",
                "PIP_DISABLE_PIP_VERSION_CHECK": "1",
            },
            "labels": {"agentrun.managed": "true", "agentrun.run_id": run_id},
        }
        # Run as a non-root user inside the sandbox when configured (defence in
        # depth on top of cap_drop / read_only / no-new-privileges).
        if self.settings.sandbox_user:
            kwargs["user"] = self.settings.sandbox_user
        return kwargs

    # -------------------------------------------------------------- lifecycle

    async def ensure_sandbox(self, run_id: str) -> tuple[Any, Path]:
        self._validate_run_id(run_id)
        workspace = self.workspace_path(run_id)
        if not workspace.is_dir():
            raise SandboxError(f"workspace for run {run_id} does not exist")
        async with self._lock_for(run_id):
            await self._enforce_container_cap(run_id)
            container = self._containers.get(run_id)
            if container is not None:
                try:
                    await asyncio.to_thread(container.reload)
                    if container.status == "running":
                        return container, workspace
                except NotFound:
                    pass
                except Exception:
                    pass
                self._containers.pop(run_id, None)

            def _find_or_create():
                client = self.client
                existing = client.containers.list(all=True, filters={"label": f"agentrun.run_id={run_id}"})
                for item in existing:
                    try:
                        item.reload()
                        if item.status == "running":
                            return item
                        item.remove(force=True)
                    except Exception:
                        continue
                return client.containers.run(
                    **self._container_kwargs(run_id, workspace.resolve(), command=["sleep", "infinity"])
                )

            try:
                container = await asyncio.to_thread(_find_or_create)
            except ImageNotFound as exc:
                raise SandboxError(
                    f"sandbox image '{self.settings.sandbox_image}' not found; build it first"
                ) from exc
            except DockerException as exc:
                raise SandboxError(f"failed to start sandbox container: {exc}") from exc
            self._containers[run_id] = container
            return container, workspace

    async def _enforce_container_cap(self, run_id: str) -> None:
        """Keep total managed sandbox containers under the configured cap.

        Oldest containers (other than the requesting run's) are reaped first so
        concurrent experiments cannot exhaust host resources unboundedly.
        """
        cap = int(self.settings.sandbox_max_containers or 0)
        if cap <= 0:
            return

        def _list() -> list[Any]:
            try:
                return list(self.client.containers.list(all=True, filters={"label": "agentrun.managed=true"}))
            except DockerException:
                return []

        containers = await asyncio.to_thread(_list)
        if len(containers) < cap:
            return
        survivors = [c for c in containers if str((c.labels or {}).get("agentrun.run_id") or "") != run_id]
        survivors.sort(key=lambda c: str(c.attrs.get("Created") or ""))
        excess = len(containers) - cap + 1
        for old in survivors[:excess]:
            try:
                await asyncio.to_thread(old.remove, force=True)
                rid = str((old.labels or {}).get("agentrun.run_id") or "")
                if rid in self._containers:
                    self._containers.pop(rid, None)
                logger.info("reaped sandbox %s to honor container cap %s", old.name, cap)
            except Exception:
                continue

    async def cleanup(self, run_id: str) -> None:
        self._validate_run_id(run_id)
        async with self._lock_for(run_id):
            container = self._containers.pop(run_id, None)
            try:
                if container is not None:
                    await asyncio.to_thread(container.remove, force=True)
                else:
                    existing = await asyncio.to_thread(
                        self.client.containers.list,
                        all=True,
                        filters={"label": f"agentrun.run_id={run_id}"},
                    )
                    for item in existing:
                        await asyncio.to_thread(item.remove, force=True)
            except NotFound:
                pass
            except DockerException as exc:
                logger.warning("sandbox cleanup failed for %s: %s", run_id, exc)
            finally:
                self._locks.pop(run_id, None)

    async def cleanup_all(self) -> None:
        for run_id in list(self._containers.keys()):
            await self.cleanup(run_id)

    async def reaper_loop(self, interval_seconds: float = 60.0) -> None:
        while True:
            try:
                await asyncio.sleep(interval_seconds)
                await self.reap_expired()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.warning("sandbox reaper error: %s", exc)

    async def reap_expired(self) -> None:
        ttl = int(self.settings.sandbox_ttl_seconds)

        def _reap():
            removed = 0
            try:
                containers = self.client.containers.list(all=True, filters={"label": "agentrun.managed=true"})
            except DockerException as exc:
                logger.warning("sandbox reaper cannot list containers: %s", exc)
                return 0
            now = time.time()
            for container in containers:
                try:
                    created = container.attrs.get("Created", "")
                    from datetime import datetime

                    created_dt = datetime.fromisoformat(created.replace("Z", "+00:00"))
                    age = now - created_dt.timestamp()
                    if age > ttl:
                        container.remove(force=True)
                        removed += 1
                        logger.info("reaped expired sandbox %s (age %.0fs)", container.name, age)
                except Exception:
                    continue
            return removed

        removed = await asyncio.to_thread(_reap)
        if removed:
            for run_id in list(self._containers.keys()):
                container = self._containers.get(run_id)
                try:
                    if container is not None:
                        await asyncio.to_thread(container.reload)
                        if container.status not in ("running",):
                            self._containers.pop(run_id, None)
                except Exception:
                    self._containers.pop(run_id, None)

    # ----------------------------------------------------------- file tools

    async def search_code(self, run_id: str, pattern: str, path: str = ".", max_results: int = 30) -> str:
        workspace = self.workspace_path(run_id)
        if not workspace.is_dir():
            raise SandboxError("workspace does not exist")

        def _search() -> str:
            raw_candidate = workspace.resolve() / str(path).replace("\\", "/")
            if raw_candidate.is_symlink():
                return f"Path not allowed: {path} (symlinks are not readable)"
            try:
                target = self._safe_workspace_file(workspace, path)
            except SandboxError:
                return f"Path not allowed: {path} (must stay inside the workspace)"
            try:
                regex = re.compile(pattern, re.IGNORECASE)
            except re.error as exc:
                return f"Invalid regular expression: {exc}"
            if target.is_symlink():
                return f"Path not allowed: {path} (symlinks are not readable)"
            if not target.is_file() and not target.is_dir():
                return f"Path not found: {path}"

            # Fast path: ripgrep when installed on the host (much faster than
            # reading every file in Python on large repositories).
            if self._rg_path is not None:
                rg_output = self._search_with_ripgrep(workspace, target, pattern, max_results)
                if rg_output is not None:
                    return rg_output

            files: list[Path] = []
            if target.is_file():
                files = [target] if self._safe_host_file(workspace, target) else []
            elif target.is_dir():
                for candidate in sorted(target.rglob("*")):
                    rel_parts = candidate.relative_to(workspace).parts
                    if any(part in (".git", "__pycache__", ".pytest_cache", ".venv", "node_modules") for part in rel_parts):
                        continue
                    if not self._safe_host_file(workspace, candidate):
                        continue
                    try:
                        if candidate.stat().st_size > 1_000_000:
                            continue
                    except OSError:
                        continue
                    files.append(candidate)

            matches: list[str] = []
            truncated = False
            for file_path in files:
                try:
                    raw = file_path.read_bytes()
                    if b"\x00" in raw[:1024]:
                        continue
                    text = raw.decode("utf-8", errors="replace")
                except OSError:
                    continue
                for lineno, line in enumerate(text.splitlines(), start=1):
                    if regex.search(line):
                        rel = file_path.relative_to(workspace).as_posix()
                        snippet = line.strip()
                        if len(snippet) > 240:
                            snippet = snippet[:237] + "..."
                        matches.append(f"{rel}:{lineno}: {snippet}")
                        if len(matches) >= max_results:
                            truncated = True
                            break
                if truncated:
                    break
            if not matches:
                return f"No matches found for pattern '{pattern}' under '{path}'."
            suffix = f"\n...[truncated at {max_results} matches]" if truncated else ""
            return "\n".join(matches) + suffix

        return await asyncio.to_thread(_search)

    def _search_with_ripgrep(
        self, workspace: Path, target: Path, pattern: str, max_results: int
    ) -> str | None:
        """Run ``rg --json``; returns None when rg fails so the caller falls back.

        Symlinks are never followed (``--no-follow``); hidden/VCS/build dirs are
        excluded like the Python walker; binary files are skipped (``-a`` off).
        Output is normalised to ``path:line: snippet`` lines.
        """
        import shutil
        import subprocess

        rg = shutil.which("rg")
        if rg is None:
            return None
        ws = workspace.resolve()
        rel_target = target.relative_to(ws).as_posix() if target != ws else "."
        cmd = [
            rg,
            "--json",
            "--no-follow",
            "--no-messages",
            "--smart-case",
            "--max-filesize",
            "1M",
            "--glob",
            "!.git/**",
            "--glob",
            "!__pycache__/**",
            "--glob",
            "!.pytest_cache/**",
            "--glob",
            "!.venv/**",
            "--glob",
            "!node_modules/**",
            "--",
            pattern,
            rel_target,
        ]
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(ws),
                capture_output=True,
                text=True,
                timeout=20,
                env={"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "HOME": str(ws)},
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        # rg exit codes: 0 matches, 1 no matches, 2 error (fall back on 2)
        if proc.returncode not in (0, 1):
            return None
        matches: list[str] = []
        truncated = False
        for line in proc.stdout.splitlines():
            try:
                event = json.loads(line)
            except Exception:
                continue
            if event.get("type") != "match":
                continue
            data = event.get("data") or {}
            path_text = str((data.get("path") or {}).get("text") or "")
            line_no = data.get("line_number")
            snippet = str((data.get("lines") or {}).get("text") or "").strip()
            if not path_text or line_no is None:
                continue
            if len(snippet) > 240:
                snippet = snippet[:237] + "..."
            matches.append(f"{path_text}:{line_no}: {snippet}")
            if len(matches) >= max_results:
                truncated = True
                break
        if not matches:
            return f"No matches found for pattern '{pattern}' under '{rel_target}'."
        suffix = f"\n...[truncated at {max_results} matches]" if truncated else ""
        return "\n".join(matches) + suffix

    async def read_file(
        self, run_id: str, path: str, start_line: int | None = None, end_line: int | None = None
    ) -> str:
        workspace = self.workspace_path(run_id)
        if not workspace.is_dir():
            raise SandboxError("workspace does not exist")

        def _read() -> str:
            file_path = self._safe_workspace_file(workspace, path)
            if not file_path.is_file():
                return f"Error: file not found: {path}"
            try:
                text = file_path.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                return f"Error reading file: {exc}"
            lines = text.splitlines()
            total = len(lines)
            start = max(1, int(start_line or 1))
            end = min(total, int(end_line or total))
            max_lines = 500
            clipped = False
            if end - start + 1 > max_lines:
                end = start + max_lines - 1
                clipped = True
            shown = lines[start - 1 : end] if total else []
            out = [f"{idx:4d} | {line}" for idx, line in enumerate(shown, start=start)]
            header = f"File: {path} (lines {start}-{end} of {total})"
            footer = ""
            if clipped:
                footer = f"\n...[output clipped to {max_lines} lines; use start_line/end_line for more]"
            return header + "\n" + "\n".join(out) + footer

        return await asyncio.to_thread(_read)

    async def edit_file(
        self,
        run_id: str,
        path: str,
        mode: str = "replace",
        old_str: str | None = None,
        new_str: str = "",
        replace_all: bool = False,
    ) -> str:
        import json

        workspace = self.workspace_path(run_id)
        if not workspace.is_dir():
            raise SandboxError("workspace does not exist")

        def _edit() -> str:
            file_path = self._safe_workspace_file(workspace, path)
            try:
                if mode == "create":
                    if file_path.exists():
                        return json.dumps({"ok": False, "error": f"file already exists: {path}"}, ensure_ascii=False)
                    file_path.parent.mkdir(parents=True, exist_ok=True)
                    file_path.write_text(new_str, encoding="utf-8")
                    return json.dumps(
                        {"ok": True, "path": path, "mode": mode, "changed": True, "message": "file created"},
                        ensure_ascii=False,
                    )
                if mode == "append":
                    file_path.parent.mkdir(parents=True, exist_ok=True)
                    with file_path.open("a", encoding="utf-8") as handle:
                        handle.write(new_str)
                    return json.dumps(
                        {"ok": True, "path": path, "mode": mode, "changed": True, "message": "content appended"},
                        ensure_ascii=False,
                    )
                if mode != "replace":
                    return json.dumps({"ok": False, "error": f"unsupported mode: {mode}"}, ensure_ascii=False)
                if not file_path.is_file():
                    return json.dumps({"ok": False, "error": f"file not found: {path}"}, ensure_ascii=False)
                if not old_str:
                    return json.dumps({"ok": False, "error": "old_str is required for replace"}, ensure_ascii=False)
                content = file_path.read_text(encoding="utf-8")
                occurrences = content.count(old_str)
                if occurrences == 0:
                    return json.dumps(
                        {"ok": False, "error": "old_str was not found in the file; read the file again and copy exact text"},
                        ensure_ascii=False,
                    )
                if occurrences > 1 and not replace_all:
                    return json.dumps(
                        {"ok": False, "error": f"old_str occurs {occurrences} times; provide more context or set replace_all=true"},
                        ensure_ascii=False,
                    )
                if replace_all:
                    updated = content.replace(old_str, new_str)
                    replaced = occurrences
                else:
                    updated = content.replace(old_str, new_str, 1)
                    replaced = 1
                tmp_path = file_path.with_suffix(file_path.suffix + f".tmp-{uuid.uuid4().hex[:6]}")
                tmp_path.write_text(updated, encoding="utf-8")
                tmp_path.replace(file_path)
                return json.dumps(
                    {
                        "ok": True,
                        "path": path,
                        "mode": mode,
                        "changed": True,
                        "replaced_count": replaced,
                        "message": f"replaced {replaced} occurrence(s)",
                    },
                    ensure_ascii=False,
                )
            except OSError as exc:
                return json.dumps({"ok": False, "error": f"edit failed: {exc}"}, ensure_ascii=False)

        return await asyncio.to_thread(_edit)

    # ------------------------------------------------------------- commands

    async def run_command(self, run_id: str, command: str, cwd: str = ".", timeout_seconds: int = 30) -> CommandResult:
        workspace = self.workspace_path(run_id)
        cwd_path = self._safe_workspace_file(workspace, cwd or ".")
        if not cwd_path.is_dir():
            raise SandboxError(f"working directory does not exist: {cwd}")
        rel_cwd = cwd_path.relative_to(workspace.resolve()).as_posix() or "."
        workdir = "/workspace" if rel_cwd == "." else f"/workspace/{rel_cwd}"
        container, _ = await self.ensure_sandbox(run_id)
        timeout_seconds = max(1, int(timeout_seconds))
        max_bytes = self.max_output_chars
        inner = (
            f"timeout -s KILL {timeout_seconds}s sh -lc {shlex.quote(command)} "
            f"> /tmp/.agentrun_cmd.out 2>&1; rc=$?; "
            f"tail -c {max_bytes} /tmp/.agentrun_cmd.out; exit $rc"
        )
        started = time.perf_counter()

        def _exec() -> CommandResult:
            try:
                result = container.exec_run(
                    cmd=["sh", "-c", inner],
                    workdir=workdir,
                    demux=False,
                )
                raw = result.output or b""
                if isinstance(raw, tuple):
                    raw = b"".join(part or b"" for part in raw)
                output = raw.decode("utf-8", errors="replace")
                code = int(result.exit_code) if result.exit_code is not None else None
                elapsed = time.perf_counter() - started
                timed_out = (code in (124, 137)) and (elapsed >= timeout_seconds - 0.5)
                if timed_out:
                    output = output + f"\n[command timed out after {timeout_seconds}s and was killed]"
                return CommandResult(
                    exit_code=code,
                    output=_truncate_output(output, self.max_output_chars + 200),
                    timed_out=timed_out,
                    duration_ms=int(elapsed * 1000),
                )
            except DockerException as exc:
                raise SandboxError(f"command execution failed: {exc}") from exc

        try:
            return await asyncio.to_thread(_exec)
        except SandboxError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise SandboxError(f"command execution failed: {exc}") from exc

    # --------------------------------------------------------- verification

    async def verify_task(
        self, run_id: str, task_id: str, test_command: str, timeout_seconds: int = 120
    ) -> dict[str, Any]:
        """Run the hidden tests in a fresh, network-less sandbox.

        The workspace is copied to a throwaway eval directory, symlinks are
        stripped, protected harness files and tests are restored from the
        trusted baseline, and tampering is reported in ``tampered_protected``.
        """
        self._validate_run_id(run_id)
        self._validate_task_id(task_id)
        workspace = self.workspace_path(run_id)
        if not workspace.is_dir():
            raise SandboxError("workspace does not exist for verification")
        task_dir = (self.benchmarks_dir / "tasks" / task_id).resolve()
        hidden_tests = task_dir / "tests"
        # Trusted baseline for restoring test-harness files. Benchmark tasks use
        # the original repo snapshot; custom/adhoc tasks get a copy created by
        # the worker at workspace preparation time.
        if (task_dir / "repo").is_dir():
            baseline_dir = task_dir / "repo"
        else:
            candidate_base = self.runs_dir / run_id / "base"
            baseline_dir = candidate_base if candidate_base.is_dir() else None
        eval_dir = self.eval_workspace_path(run_id)
        timeout_seconds = max(5, int(timeout_seconds))
        started = time.perf_counter()

        tampered_protected = await asyncio.to_thread(
            self._prepare_eval_workspace, workspace, eval_dir, baseline_dir, hidden_tests
        )
        try:
            exit_code, output, timed_out = await self._run_verification(
                run_id, eval_dir, test_command, timeout_seconds, started
            )
        finally:
            try:
                if eval_dir.exists():
                    shutil.rmtree(eval_dir, ignore_errors=True)
            except Exception:
                pass

        if timed_out:
            output = output + f"\n[verification timed out after {timeout_seconds}s and was killed]"
        duration_ms = int((time.perf_counter() - started) * 1000)
        return {
            "passed": bool(exit_code == 0 and not timed_out),
            "exit_code": exit_code,
            "output": _truncate_output(output, self.max_output_chars + 200),
            "timed_out": timed_out,
            "duration_ms": duration_ms,
            "command": test_command,
            "tampered_protected": sorted(set(tampered_protected))[:20],
        }

    @staticmethod
    def _restore_protected_tree(src: Path, dst: Path) -> None:
        if dst.is_symlink() or dst.is_file():
            dst.unlink()
        elif dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(src, dst, symlinks=False, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))

    @staticmethod
    def _collect_tampered(src: Path, dst: Path, sink: list[str]) -> None:
        """Record protected files the agent changed/added/deleted vs baseline."""
        if not dst.exists():
            return
        for src_file in sorted(src.rglob("*")):
            if src_file.is_dir() or src_file.is_symlink():
                continue
            rel = src_file.relative_to(src).as_posix()
            dst_file = dst / rel
            if not dst_file.is_file() or dst_file.is_symlink():
                sink.append(f"tests/{rel}")
                continue
            try:
                if dst_file.read_bytes() != src_file.read_bytes():
                    sink.append(f"tests/{rel}")
            except OSError:
                sink.append(f"tests/{rel}")

    def _prepare_eval_workspace(
        self, workspace: Path, eval_dir: Path, baseline_dir: Path | None, hidden_tests: Path
    ) -> list[str]:
        """Copy the workspace for evaluation and restore trusted harness files."""
        tampered: list[str] = []
        if eval_dir.exists():
            shutil.rmtree(eval_dir)
        # Never dereference workspace symlinks: copy the links themselves
        # and strip them immediately so they cannot point at host files.
        shutil.copytree(
            workspace,
            eval_dir,
            symlinks=True,
            ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"),
        )
        for root, dirs, files in os.walk(eval_dir, topdown=True, followlinks=False):
            root_path = Path(root)
            for name in list(dirs) + list(files):
                p = root_path / name
                if p.is_symlink():
                    p.unlink()
                    if name in dirs:
                        dirs.remove(name)
        if baseline_dir is not None:
            tampered.extend(self._restore_root_files(baseline_dir, eval_dir))
            src_tests = baseline_dir / "tests"
            if src_tests.is_dir() and not src_tests.is_symlink():
                self._collect_tampered(src_tests, eval_dir / "tests", tampered)
                self._restore_protected_tree(src_tests, eval_dir / "tests")
        if hidden_tests.is_dir() and not hidden_tests.is_symlink():
            self._restore_protected_tree(hidden_tests, eval_dir / "tests")
        return tampered

    @staticmethod
    def _restore_root_files(baseline_dir: Path, eval_dir: Path) -> list[str]:
        tampered: list[str] = []
        for name in PROTECTED_ROOT_FILES:
            src = baseline_dir / name
            dst = eval_dir / name
            if src.is_file() and not src.is_symlink():
                if dst.is_file() and not dst.is_symlink():
                    try:
                        if dst.read_bytes() != src.read_bytes():
                            tampered.append(name)
                    except OSError:
                        tampered.append(name)
                elif dst.exists() or dst.is_symlink():
                    tampered.append(name)
                shutil.copy2(src, dst)
            elif dst.is_symlink() or dst.exists():
                tampered.append(name)
                if dst.is_dir() and not dst.is_symlink():
                    shutil.rmtree(dst)
                else:
                    dst.unlink()
        return tampered

    async def _run_verification(
        self, run_id: str, eval_dir: Path, test_command: str, timeout_seconds: int, started: float
    ) -> tuple[int | None, str, bool]:
        def _run() -> tuple[int | None, str, bool]:
            client = self.client
            max_bytes = self.max_output_chars
            inner = (
                f"timeout -s KILL {timeout_seconds}s sh -lc {shlex.quote(test_command)} "
                f"> /tmp/.agentrun_verify.out 2>&1; rc=$?; "
                f"tail -c {max_bytes} /tmp/.agentrun_verify.out; exit $rc"
            )
            kwargs = self._container_kwargs(run_id, eval_dir.resolve(), command=["sh", "-c", inner])
            # User site-packages are disabled so planted .pth/user-site files
            # cannot inject code; project imports still resolve via
            # PYTHONPATH=/workspace (protected root files are restored from the
            # baseline before this runs).
            kwargs["environment"] = {
                **kwargs.get("environment", {}),
                "PYTHONNOUSERSITE": "1",
            }
            kwargs["name"] = f"agentrun-verify-{run_id[:8]}-{uuid.uuid4().hex[:6]}"
            kwargs["labels"] = {"agentrun.managed": "true", "agentrun.verification": "true", "agentrun.run_id": run_id}
            try:
                container = client.containers.run(**kwargs)
            except DockerException as exc:
                raise SandboxError(f"failed to start verification container: {exc}") from exc
            try:
                wait_result = container.wait(timeout=timeout_seconds + 15)
                code = wait_result.get("StatusCode")
                raw = container.logs(stdout=True, stderr=False)
                if isinstance(raw, tuple):
                    raw = b"".join(part or b"" for part in raw)
                output = raw.decode("utf-8", errors="replace")
                elapsed = time.perf_counter() - started
                timed_out = (code in (124, 137)) and (elapsed >= timeout_seconds - 0.5)
                return (int(code) if code is not None else None), output, timed_out
            finally:
                try:
                    container.remove(force=True)
                except Exception:
                    pass

        try:
            return await asyncio.to_thread(_run)
        except SandboxError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise SandboxError(f"verification execution failed: {exc}") from exc
