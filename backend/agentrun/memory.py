"""Long-term memory store for AgentRun Harness.

Working memory (current run state) lives in checkpoints / RunState; long-term
memory lives in PostgreSQL and survives across runs. Memories are retrieved by
scope (category/task/global) + BM25 relevance over content/keywords + confidence,
injected into the system prompt under a strict token budget, and only
consolidated from verified or meaningfully failed runs to avoid memory pollution.

Governance additions:

* **BM25 retrieval** (``retrieval="bm25"``, default) ranks the candidate pool
  with Okapi BM25 over tokenized content+keywords; ``retrieval="lexical"``
  keeps the legacy keyword-overlap scorer for comparison / ablation.
* **TTL**: ``memory.ttl_days > 0`` stamps ``expires_at`` on consolidated rows;
  expired rows are filtered from retrieval and deactivated by retention.
* **Merge**: near-duplicate entries (Jaccard token similarity >=
  ``memory.merge_threshold``) in the same scope+kind are merged instead of
  duplicated: content refreshed, confidence raised, ``updated_at`` bumped.
* **Audit**: every lifecycle action (created / merged / reactivated /
  deactivated / expired) is appended to ``memory_audit`` with actor + detail.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import desc, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .config import Settings, get_settings
from .context.tokens import estimate_text_tokens, truncate_head_tail
from .models import Memory, MemoryAudit

logger = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]{2,}|[\u4e00-\u9fff]{2,}")
_SPLIT_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+|[\u4e00-\u9fff]+")
_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "when", "should",
    "must", "return", "returns", "have", "has", "not", "but", "are", "was", "were",
    "values", "value", "item", "items", "list", "file", "path", "function", "app",
    "service", "py", "def", "test", "tests", "issue", "bug", "fix", "fixed",
}

_BM25_K1 = 1.5
_BM25_B = 0.75
_CANDIDATE_LIMIT = 200


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def tokenize(text: str, max_tokens: int = 40) -> list[str]:
    tokens = []
    for raw in _TOKEN_RE.findall((text or "").lower()):
        if raw in _STOPWORDS or raw in tokens:
            continue
        tokens.append(raw)
        if len(tokens) >= max_tokens:
            break
    return tokens


def search_tokens(text: str, max_tokens: int = 160) -> list[str]:
    """Search-oriented tokenizer: splits snake_case/camelCase and emits CJK bigrams.

    ``tokenize`` keeps whole identifiers (used for stored ``keywords``);
    BM25 needs finer terms so ``sum_within_limit`` also matches ``limit`` or
    ``within``, and Chinese text matches on bigrams rather than whole runs.
    """
    out: list[str] = []
    seen: set[str] = set()
    for chunk in _TOKEN_RE.findall((text or "").lower()):
        parts = [chunk]
        if "_" in chunk:
            parts.extend(p for p in chunk.split("_") if p)
        if re.search(r"[a-z][A-Z]", chunk):
            parts.extend(m.group(0).lower() for m in _SPLIT_RE.finditer(chunk))
        if re.fullmatch(r"[\u4e00-\u9fff]{3,}", chunk):
            parts.extend(chunk[i : i + 2] for i in range(len(chunk) - 1))
        for part in parts:
            if len(part) < 2 or part in _STOPWORDS or part in seen:
                continue
            seen.add(part)
            out.append(part)
            if len(out) >= max_tokens:
                return out
    return out


def bm25_scores(query_terms: list[str], documents: list[list[str]]) -> list[float]:
    """Okapi BM25 scores for ``documents`` against ``query_terms`` (pure Python)."""
    n_docs = len(documents)
    if n_docs == 0 or not query_terms:
        return [0.0] * n_docs
    avgdl = sum(len(doc) for doc in documents) / n_docs or 1.0
    df: dict[str, int] = {}
    for doc in documents:
        for term in set(doc):
            df[term] = df.get(term, 0) + 1
    scores: list[float] = []
    for doc in documents:
        tf: dict[str, int] = {}
        for term in doc:
            tf[term] = tf.get(term, 0) + 1
        score = 0.0
        for term in query_terms:
            freq = tf.get(term, 0)
            if not freq:
                continue
            idf = math.log(1.0 + (n_docs - df.get(term, 0) + 0.5) / (df.get(term, 0) + 0.5))
            denom = freq + _BM25_K1 * (1.0 - _BM25_B + _BM25_B * (len(doc) / avgdl))
            score += idf * (freq * (_BM25_K1 + 1.0)) / denom
        scores.append(score)
    return scores


def jaccard_similarity(a: list[str], b: list[str]) -> float:
    set_a, set_b = set(a), set(b)
    if not set_a or not set_b:
        return 0.0
    return len(set_a & set_b) / len(set_a | set_b)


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
    score: float = 0.0


@dataclass
class MemoryRetrieval:
    scope: str
    items: list[MemoryHit] = field(default_factory=list)
    block: str = ""
    tokens: int = 0
    retrieval: str = "bm25"

    def to_trace(self) -> dict[str, Any]:
        return {
            "scope": self.scope,
            "tokens": self.tokens,
            "retrieval": self.retrieval,
            "items": [
                {
                    "id": it.id,
                    "kind": it.kind,
                    "confidence": it.confidence,
                    "content": it.content[:240],
                    "hit_count": it.hit_count,
                    "source_task_id": it.source_task_id,
                    "score": round(it.score, 4),
                }
                for it in self.items
            ],
        }


def _is_expired(row: Any, now: datetime) -> bool:
    expires_at = getattr(row, "expires_at", None)
    if expires_at is None:
        return False
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    return expires_at <= now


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
        mode = str(cfg.get("retrieval", "bm25") or "bm25").lower()
        retrieval = MemoryRetrieval(scope=scope, retrieval=mode)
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
        query_search_terms = search_tokens(query_text, max_tokens=80)

        now = _utcnow()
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
                    select(Memory).where(*conditions).order_by(desc(Memory.created_at)).limit(_CANDIDATE_LIMIT)
                )
            ).scalars().all()
            rows = [row for row in rows if not _is_expired(row, now)]

            if mode == "bm25":
                docs = [
                    search_tokens(" ".join([str(row.content or ""), " ".join(str(k) for k in (row.keywords or []))]))
                    for row in rows
                ]
                relevance = bm25_scores(query_search_terms, docs)
            else:
                relevance = []
                lowered_query = query_text.lower()
                for row in rows:
                    keywords = [str(k).lower() for k in (row.keywords or [])]
                    overlap = sum(
                        1 for kw in keywords if kw in query_terms or (len(kw) >= 3 and kw in lowered_query)
                    )
                    relevance.append(float(overlap))

            scored: list[tuple[float, float, Memory]] = []
            for row, rel in zip(rows, relevance):
                score = rel * 1.0 + float(row.confidence) * 0.6 + min(int(row.hit_count or 0), 5) * 0.05
                if row.scope == scope:
                    score += 0.4  # prefer exact scope over global
                elif project != "default" and row.scope == f"project:{project}:global":
                    score += 0.1
                if row.source_task_id == str(task_meta.get("id") or ""):
                    score += 0.25  # same task slightly preferred
                scored.append((score, rel, row))
            scored.sort(key=lambda triple: triple[0], reverse=True)
            selected = [row for _, _, row in scored[:max_items]]
            if selected:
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
        score_by_id = {str(row.id): score for score, _, row in scored} if selected else {}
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
                    score=float(score_by_id.get(str(row.id), 0.0)),
                )
            )
        if not items:
            return retrieval
        block = header + "\n" + "\n".join(lines)
        retrieval.items = items
        retrieval.block = block
        retrieval.tokens = estimate_text_tokens(block)
        return retrieval

    async def audit(
        self,
        *,
        memory_id: Any = None,
        project_id: str = "default",
        scope: str = "",
        action: str,
        actor: str = "",
        detail: dict[str, Any] | None = None,
        session: AsyncSession | None = None,
    ) -> None:
        """Append a memory lifecycle audit row (best effort, never raises)."""
        row = MemoryAudit(
            memory_id=memory_id,
            project_id=project_id or "default",
            scope=scope or "",
            action=action,
            actor=actor or "",
            detail=detail or {},
            created_at=_utcnow(),
        )
        try:
            if session is not None:
                session.add(row)
                return
            async with self.session_factory() as own:
                own.add(row)
                await own.commit()
        except Exception:  # noqa: BLE001 - audit must never break memory writes
            logger.debug("memory audit write failed", exc_info=True)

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

        Near-duplicates within the same scope+kind are merged (content refreshed,
        confidence raised) instead of inserted again; TTL and audit are applied.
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
        project = project_id or "default"
        issue = str(task_meta.get("issue") or "")
        keywords = list(dict.fromkeys(tokenize(issue + " " + content, max_tokens=18)))
        normalized = " ".join(content.lower().split())[:400]
        content_hash = hashlib.sha256(f"{scope}|{kind}|{normalized}".encode("utf-8")).hexdigest()
        ttl_days = int(cfg.get("ttl_days", 0) or 0)
        merge_threshold = float(cfg.get("merge_threshold", 0.8) or 0.0)
        now = _utcnow()
        expires_at = (now + timedelta(days=ttl_days)) if ttl_days > 0 else None
        new_tokens = search_tokens(content + " " + issue)

        async with self.session_factory() as session:
            existing = (
                await session.execute(select(Memory).where(Memory.content_hash == content_hash))
            ).scalar_one_or_none()
            if existing is not None:
                if not existing.active:
                    existing.active = True
                    existing.confidence = max(existing.confidence, confidence)
                    existing.expires_at = expires_at or existing.expires_at
                    await self.audit(
                        memory_id=existing.id,
                        project_id=existing.project_id,
                        scope=existing.scope,
                        action="reactivated",
                        actor="worker",
                        detail={"run_id": str(run.id), "kind": kind},
                        session=session,
                    )
                await session.commit()
                return None

            if merge_threshold > 0:
                candidates = (
                    await session.execute(
                        select(Memory).where(
                            Memory.active.is_(True),
                            Memory.scope == scope,
                            Memory.kind == kind,
                            Memory.project_id == project,
                        )
                    )
                ).scalars().all()
                best_row: Memory | None = None
                best_sim = 0.0
                for row in candidates:
                    sim = jaccard_similarity(new_tokens, search_tokens(str(row.content or "")))
                    if sim >= merge_threshold and sim > best_sim:
                        best_row, best_sim = row, sim
                if best_row is not None:
                    # Merge: keep the fresher/longer content, raise confidence,
                    # refresh keywords + TTL; record the merge for audit.
                    if len(content) >= len(str(best_row.content or "")) or confidence >= float(best_row.confidence):
                        best_row.content = content
                    best_row.keywords = list(dict.fromkeys([*(best_row.keywords or []), *keywords]))[:24]
                    best_row.confidence = max(float(best_row.confidence), confidence)
                    best_row.updated_at = now
                    if expires_at is not None:
                        best_row.expires_at = expires_at
                    best_row.hit_count = int(best_row.hit_count or 0)
                    await self.audit(
                        memory_id=best_row.id,
                        project_id=project,
                        scope=scope,
                        action="merged",
                        actor="worker",
                        detail={
                            "run_id": str(run.id),
                            "similarity": round(best_sim, 4),
                            "kind": kind,
                        },
                        session=session,
                    )
                    await session.commit()
                    await session.refresh(best_row)
                    return best_row

            memory = Memory(
                project_id=project,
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
                expires_at=expires_at,
                updated_at=now,
            )
            session.add(memory)
            await session.flush()
            await self.audit(
                memory_id=memory.id,
                project_id=project,
                scope=scope,
                action="created",
                actor="worker",
                detail={"run_id": str(run.id), "kind": kind, "ttl_days": ttl_days},
                session=session,
            )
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
        include_expired: bool = False,
        limit: int = 100,
    ) -> list[Memory]:
        now = _utcnow()
        async with self.session_factory() as session:
            stmt = select(Memory).order_by(desc(Memory.created_at)).limit(limit)
            if not include_inactive:
                stmt = stmt.where(Memory.active.is_(True))
            if not include_expired:
                stmt = stmt.where((Memory.expires_at.is_(None)) | (Memory.expires_at > now))
            if scope:
                stmt = stmt.where(Memory.scope == scope)
            if kind:
                stmt = stmt.where(Memory.kind == kind)
            if project_id:
                stmt = stmt.where(Memory.project_id == project_id)
            return list((await session.execute(stmt)).scalars().all())

    async def deactivate(self, memory_id: Any, *, actor: str = "anonymous") -> bool:
        async with self.session_factory() as session:
            row = (await session.execute(select(Memory).where(Memory.id == memory_id))).scalar_one_or_none()
            if row is None:
                return False
            row.active = False
            row.updated_at = _utcnow()
            await self.audit(
                memory_id=row.id,
                project_id=row.project_id,
                scope=row.scope,
                action="deactivated",
                actor=actor,
                detail={"kind": row.kind},
                session=session,
            )
            await session.commit()
            return True

    async def list_audit(
        self,
        *,
        memory_id: Any = None,
        action: str | None = None,
        project_id: str | None = None,
        limit: int = 100,
    ) -> list[MemoryAudit]:
        async with self.session_factory() as session:
            stmt = select(MemoryAudit).order_by(desc(MemoryAudit.id)).limit(limit)
            if memory_id is not None:
                stmt = stmt.where(MemoryAudit.memory_id == memory_id)
            if action:
                stmt = stmt.where(MemoryAudit.action == action)
            if project_id:
                stmt = stmt.where(MemoryAudit.project_id == project_id)
            return list((await session.execute(stmt)).scalars().all())

    async def expire_stale(self, *, batch_size: int = 500) -> int:
        """Deactivate memories whose TTL has passed; returns the number expired."""
        now = _utcnow()
        async with self.session_factory() as session:
            rows = (
                await session.execute(
                    select(Memory)
                    .where(Memory.active.is_(True), Memory.expires_at.is_not(None), Memory.expires_at <= now)
                    .limit(batch_size)
                )
            ).scalars().all()
            for row in rows:
                row.active = False
                row.updated_at = now
                await self.audit(
                    memory_id=row.id,
                    project_id=row.project_id,
                    scope=row.scope,
                    action="expired",
                    actor="retention",
                    detail={"expires_at": row.expires_at.isoformat() if row.expires_at else None},
                    session=session,
                )
            if rows:
                await session.commit()
            return len(rows)


async def expire_memories(session_factory: async_sessionmaker[AsyncSession]) -> int:
    """Standalone helper used by the retention sweep."""
    store = MemoryStore(session_factory)
    return await store.expire_stale()
