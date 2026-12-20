"""Long-term memory store for AgentRun Harness.

Working memory (current run state) lives in checkpoints / RunState; long-term
memory lives in PostgreSQL and survives across runs. Memories are retrieved by
scope (category/task/global) + keyword overlap + confidence, injected into the
system prompt under a strict token budget, and only consolidated from verified
or meaningfully failed runs to avoid memory pollution.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import desc, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .config import Settings, get_settings
from .context.tokens import estimate_text_tokens, truncate_head_tail
from .models import Memory

logger = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]{2,}|[\u4e00-\u9fff]{2,}")
_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "when", "should",
    "must", "return", "returns", "have", "has", "not", "but", "are", "was", "were",
    "values", "value", "item", "items", "list", "file", "path", "function", "app",
    "service", "py", "def", "test", "tests", "issue", "bug", "fix", "fixed",
}


def tokenize(text: str, max_tokens: int = 40) -> list[str]:
    tokens = []
    for raw in _TOKEN_RE.findall((text or "").lower()):
        if raw in _STOPWORDS or raw in tokens:
            continue
        tokens.append(raw)
        if len(tokens) >= max_tokens:
            break
    return tokens


def memory_scope(task_meta: dict[str, Any], mode: str = "category", project_id: str = "") -> str:

    """Scope key for long-term memory: ``[project:<id>:]<category|task|global>``.

    ``project_id`` isolates memory between business projects; the default
    project keeps the legacy unprefixed scope so existing memories remain
    readable.
    """
    task_id = str(task_meta.get("id") or "")
    category = str(task_meta.get("category") or "general")
    if mode == "task" and task_id:
        base = f"task:{task_id}"
    elif mode == "global":
        base = "global"
    else:
        base = f"category:{category}"
    project = str(project_id or "").strip()
    if project and project != "default":
        return f"project:{project}:{base}"
    return base


@dataclass
class MemoryHit:
    id: str
    scope: str
    kind: str
    content: str
    confidence: float
    keywords: list[str] = field(default_factory=list)
    hit_count: int = 0
    source_task_id: str | None = None


@dataclass
class MemoryRetrieval:
    scope: str
    items: list[MemoryHit] = field(default_factory=list)
    block: str = ""
    tokens: int = 0

    def to_trace(self) -> dict[str, Any]:
        return {
            "scope": self.scope,
            "tokens": self.tokens,
            "items": [
                {
                    "id": it.id,
                    "kind": it.kind,
                    "confidence": it.confidence,
                    "content": it.content[:240],
                    "hit_count": it.hit_count,
                    "source_task_id": it.source_task_id,
                }
                for it in self.items
            ],
        }


class MemoryStore:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings | None = None,
    ):
        self.session_factory = session_factory
        self.settings = settings or get_settings()

    async def retrieve(
        self, task_meta: dict[str, Any], memory_cfg: dict[str, Any] | None = None, *, project_id: str = ""
    ) -> MemoryRetrieval:
        cfg = memory_cfg or {}
        scope = memory_scope(task_meta, str(cfg.get("scope_mode", "category")), project_id)
        retrieval = MemoryRetrieval(scope=scope)
        if not cfg.get("enabled", True):
            return retrieval
        max_items = int(cfg.get("max_items", 3))
        token_budget = int(cfg.get("token_budget", 350))
        min_conf = float(cfg.get("min_confidence", 0.5))
        if max_items <= 0 or token_budget <= 0:
            return retrieval

        query_text = " ".join(
            str(x or "")
            for x in (
                task_meta.get("issue"),
                task_meta.get("title"),
                task_meta.get("category"),
                " ".join(task_meta.get("tags") or []),
            )
        )
        query_terms = set(tokenize(query_text, max_tokens=60))

        async with self.session_factory() as session:
            conditions = [Memory.active.is_(True), Memory.confidence >= min_conf]
            # Rows from the same project only; the default project keeps the
            # legacy unprefixed scopes so existing memories remain visible.
            project = str(project_id or "default")
            conditions.append(Memory.project_id == project)
            if project == "default":
                allowed_scopes = [scope, "global"]
            else:
                prefix = f"project:{project}:"
                allowed_scopes = [scope, f"{prefix}global"]
                if not scope.startswith("project:"):
                    allowed_scopes.append(scope)
            conditions.append(Memory.scope.in_(allowed_scopes))
            rows = (
                await session.execute(
                    select(Memory).where(*conditions).order_by(desc(Memory.created_at)).limit(80)
                )
            ).scalars().all()

            scored: list[tuple[float, Memory]] = []
            for row in rows:
                keywords = [str(k).lower() for k in (row.keywords or [])]
                overlap = sum(1 for kw in keywords if kw in query_terms or (len(kw) >= 3 and kw in query_text.lower()))
                score = overlap * 1.0 + float(row.confidence) * 0.6 + min(int(row.hit_count or 0), 5) * 0.05
                if row.scope == scope:
                    score += 0.4  # prefer exact scope over global
                elif project != "default" and row.scope == f"project:{project}:global":
                    score += 0.1
                if row.source_task_id == str(task_meta.get("id") or ""):
                    score += 0.25  # same task slightly preferred
                scored.append((score, row))
            scored.sort(key=lambda pair: pair[0], reverse=True)
            selected = [row for _, row in scored[:max_items]]
            if selected:
                now = datetime.now(timezone.utc)
                for row in selected:
                    row.hit_count = int(row.hit_count or 0) + 1
                    row.last_hit_at = now
                await session.commit()

        if not selected:
            return retrieval

        header = (
            "[Long-term memory - lessons from earlier runs, may be stale; "
            "apply only if relevant to the current task, and always verify with tools]"
        )
        lines: list[str] = []
        items: list[MemoryHit] = []
        for row in selected:
            content = " ".join(str(row.content).split())
            line = f"- ({row.kind}, confidence={float(row.confidence):.2f}) {content}"
            # keep the assembled block within the configured token budget
            candidate = header + "\n" + "\n".join(lines + [line])
            if estimate_text_tokens(candidate) > token_budget:
                remaining = token_budget - estimate_text_tokens(header + "\n" + "\n".join(lines)) - 4
                if remaining < 30:
                    break
                line = truncate_head_tail(line, remaining, label="memory")
            lines.append(line)
            items.append(
                MemoryHit(
                    id=str(row.id),
                    scope=row.scope,
                    kind=row.kind,
                    content=row.content,
                    confidence=float(row.confidence),
                    keywords=list(row.keywords or []),
                    hit_count=int(row.hit_count or 0),
                    source_task_id=row.source_task_id,
                )
            )
        if not items:
            return retrieval
        block = header + "\n" + "\n".join(lines)
        retrieval.items = items
        retrieval.block = block
        retrieval.tokens = estimate_text_tokens(block)
        return retrieval

    async def write_from_run(
        self,
        run: Any,
        task_meta: dict[str, Any],
        memory_cfg: dict[str, Any] | None = None,
        *,
        settings: Settings | None = None,
        project_id: str = "",
    ) -> Memory | None:
        """Consolidate a finished run into a scoped memory entry.

        Only verified successes and meaningful task-level failures are stored;
        infrastructure errors (sandbox/provider/auth) are ignored to avoid
        polluting long-term memory with non-task-specific noise.
        """
        cfg = memory_cfg or {}
        if not cfg.get("enabled", True) or not cfg.get("write_enabled", True):
            return None
        result = run.result or {}
        kind: str
        content: str
        confidence: float
        if run.status == "succeeded" and run.verification_passed is True:
            kind = "success_pattern"
            final_answer = " ".join(str(result.get("final_answer") or "").split())[:260]
            files = ", ".join(result.get("modified_files") or []) or "no files"
            diff = str(result.get("diff") or "")
            changed_line = next(
                (line.strip() for line in diff.splitlines() if line.startswith("+") and not line.startswith("+++")),
                "",
            )
            content = f"Verified fix in {run.task_id}: {final_answer}"
            if changed_line:
                content += f" | key change: {changed_line[:160]}"
            content += f" | modified: {files}"
            confidence = 0.8
        elif run.status == "failed" and run.failure_reason in (
            "test_failed",
            "step_limit",
            "context_overflow",
            "tool_loop",
            "circuit_breaker",
        ):
            kind = "failure_lesson"
            last_ver = result.get("last_verification") or {}
            verification_tail = " ".join(str(last_ver.get("output") or "").split())[-220:]
            reason = run.failure_reason
            content = f"Failed run on {run.task_id} ({reason}): {run.error or ''}"
            if verification_tail:
                content += f" | last verification: {verification_tail}"
            confidence = 0.55
        else:
            return None

        scope_mode = str(cfg.get("scope_mode", "category"))
        scope = memory_scope(task_meta, scope_mode, project_id)
        issue = str(task_meta.get("issue") or "")
        keywords = list(dict.fromkeys(tokenize(issue + " " + content, max_tokens=18)))
        normalized = " ".join(content.lower().split())[:400]
        content_hash = hashlib.sha256(f"{scope}|{kind}|{normalized}".encode("utf-8")).hexdigest()

        async with self.session_factory() as session:
            existing = (
                await session.execute(select(Memory).where(Memory.content_hash == content_hash))
            ).scalar_one_or_none()
            if existing is not None:
                if not existing.active:
                    existing.active = True
                    existing.confidence = max(existing.confidence, confidence)
                    await session.commit()
                return None
            memory = Memory(
                project_id=(project_id or "default"),
                scope=scope,
                kind=kind,
                content=content,
                keywords=keywords,
                confidence=confidence,
                source_run_id=run.id,
                source_task_id=run.task_id,
                content_hash=content_hash,
                active=True,
                hit_count=0,
            )
            session.add(memory)
            await session.commit()
            await session.refresh(memory)
            return memory

    async def list(
        self,
        *,
        scope: str | None = None,
        kind: str | None = None,
        project_id: str | None = None,
        include_inactive: bool = False,
        limit: int = 100,
    ) -> list[Memory]:
        async with self.session_factory() as session:
            stmt = select(Memory).order_by(desc(Memory.created_at)).limit(limit)
            if not include_inactive:
                stmt = stmt.where(Memory.active.is_(True))
            if scope:
                stmt = stmt.where(Memory.scope == scope)
            if kind:
                stmt = stmt.where(Memory.kind == kind)
            if project_id:
                stmt = stmt.where(Memory.project_id == project_id)
            return list((await session.execute(stmt)).scalars().all())

    async def deactivate(self, memory_id: Any) -> bool:
        async with self.session_factory() as session:
            row = (await session.execute(select(Memory).where(Memory.id == memory_id))).scalar_one_or_none()
            if row is None:
                return False
            row.active = False
            await session.commit()
            return True
