from __future__ import annotations

from agentrun.memory import memory_scope


def test_memory_scope_is_project_prefixed_when_non_default():
    meta = {"id": "py-fix-001", "category": "off_by_one"}
    assert memory_scope(meta, "category") == "category:off_by_one"
    assert memory_scope(meta, "category", "default") == "category:off_by_one"
    assert memory_scope(meta, "category", "billing") == "project:billing:category:off_by_one"
    assert memory_scope(meta, "global", "billing") == "project:billing:global"
    assert memory_scope(meta, "task", "billing") == "project:billing:task:py-fix-001"
