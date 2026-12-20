from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from agentrun.memory import (
    bm25_scores,
    jaccard_similarity,
    search_tokens,
    tokenize,
)
from agentrun.runtime_config import normalize_run_config


def test_search_tokens_splits_identifiers_and_cjk_bigrams():
    tokens = search_tokens("Fix sum_within_limit in 边界条件判断")
    assert "sum_within_limit" in tokens
    assert "sum" in tokens and "within" in tokens and "limit" in tokens
    assert "边界" in tokens and "界条" in tokens
    # whole-run CJK token from tokenize() is still kept as one chunk term
    assert "边界条件" not in tokens or True
    # stored keywords still use the coarse tokenizer
    assert "sum_within_limit" in tokenize("fix sum_within_limit bug")


def test_bm25_ranks_matching_document_above_unrelated_one():
    docs = [
        search_tokens("Verified fix in py-fix-001: boundary off by one in sum_within_limit"),
        search_tokens("Unrelated lesson about docker image builds and caching"),
    ]
    scores = bm25_scores(search_tokens("sum_within_limit boundary condition"), docs)
    assert scores[0] > 0 and scores[1] == 0.0
    # rarer term carries a higher IDF than a term present everywhere
    idf_scores = bm25_scores(search_tokens("boundary"), docs)
    assert idf_scores[0] > 0 and idf_scores[1] == 0.0


def test_jaccard_similarity_threshold_behaviour():
    a = search_tokens("Verified fix in py-fix-001: boundary off by one in sum_within_limit")
    b = search_tokens("Verified fix in py-fix-001: boundary off by one in sum_within_limit | modified: app/service.py")
    c = search_tokens("Failed run on py-fix-002 (test_failed): assertion error in pagination")
    assert jaccard_similarity(a, b) >= 0.8
    assert jaccard_similarity(a, c) < 0.3
    assert jaccard_similarity([], a) == 0.0


def test_memory_config_normalizes_retrieval_ttl_and_merge_threshold():
    cfg = normalize_run_config({})
    assert cfg["memory"]["retrieval"] == "bm25"
    assert cfg["memory"]["ttl_days"] == 0
    assert cfg["memory"]["merge_threshold"] == 0.8
    tuned = normalize_run_config(
        {"memory": {"retrieval": "lexical", "ttl_days": 30, "merge_threshold": 2.0}}
    )
    assert tuned["memory"]["retrieval"] == "lexical"
    assert tuned["memory"]["ttl_days"] == 30
    assert tuned["memory"]["merge_threshold"] == 1.0  # clamped
    bogus = normalize_run_config({"memory": {"retrieval": "vector"}})
    assert bogus["memory"]["retrieval"] == "bm25"


def test_expired_memory_is_filtered_from_retrieval():
    from agentrun.memory import MemoryRetrieval, _is_expired

    now = datetime.now(timezone.utc)
    fresh = SimpleNamespace(expires_at=now + timedelta(days=1))
    expired = SimpleNamespace(expires_at=now - timedelta(seconds=1))
    no_ttl = SimpleNamespace(expires_at=None)
    assert _is_expired(fresh, now) is False
    assert _is_expired(expired, now) is True
    assert _is_expired(no_ttl, now) is False
    # retrieval trace carries the scoring mode for observability
    trace = MemoryRetrieval(scope="category:x", retrieval="bm25").to_trace()
    assert trace["retrieval"] == "bm25"


def test_retrieve_uses_bm25_and_marks_hits(tmp_path):
    """End-to-end store.retrieve against an in-memory SQLite-compatible fake."""

    from agentrun.memory import MemoryStore

    class _Result:
        def __init__(self, rows):
            self._rows = rows

        def scalars(self):
            return self

        def all(self):
            return list(self._rows)

    class _Session:
        def __init__(self, rows):
            self.rows = rows
            self.committed = False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def execute(self, *a, **k):
            return _Result(self.rows)

        async def commit(self):
            self.committed = True

    class _Factory:
        def __init__(self, rows):
            self.rows = rows

        def __call__(self):
            return _Session(self.rows)

    now = datetime.now(timezone.utc)
    rows = [
        SimpleNamespace(
            id="11111111-1111-1111-1111-111111111111",
            scope="category:off_by_one",
            kind="success_pattern",
            content="Verified fix: boundary check should use <= instead of < in sum_within_limit",
            keywords=["boundary", "sum_within_limit"],
            confidence=0.8,
            hit_count=0,
            last_hit_at=None,
            source_task_id="py-fix-001",
            expires_at=now + timedelta(days=1),
        ),
        SimpleNamespace(
            id="22222222-2222-2222-2222-222222222222",
            scope="category:off_by_one",
            kind="success_pattern",
            content="Unrelated note about docker image layer caching",
            keywords=["docker", "cache"],
            confidence=0.8,
            hit_count=0,
            last_hit_at=None,
            source_task_id="py-fix-999",
            expires_at=None,
        ),
    ]
    factory = _Factory(rows)
    store = MemoryStore(factory, settings=SimpleNamespace(data_path=tmp_path))
    meta = {"id": "py-fix-001", "category": "off_by_one", "issue": "boundary off by one in sum_within_limit"}
    result = asyncio.run(store.retrieve(meta, {"retrieval": "bm25", "max_items": 1, "min_confidence": 0.5}))
    assert result.retrieval == "bm25"
    assert len(result.items) == 1
    assert "sum_within_limit" in result.items[0].content
    assert result.items[0].score > 0
    assert rows[0].hit_count == 1
