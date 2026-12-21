from __future__ import annotations

import pytest

from agentrun.tasks import (
    TaskWorkspaceError,
    custom_task_definition,
    custom_task_meta,
    same_custom_task_definition,
)


def _inline(**overrides):
    base = {
        "title": "Inline demo",
        "issue": "Return 1",
        "workspace": {"type": "files", "files": [{"path": "app/main.py", "content": "def main():\n    return 1\n"}]},
    }
    base.update(overrides)
    return base


def test_custom_task_definition_is_normalized_and_idempotent():
    d1 = custom_task_definition("demo-1", _inline())
    d2 = custom_task_definition("demo-1", _inline())
    assert d1 == d2
    assert d1["workspace"]["type"] == "files"
    assert d1["title"] == "Inline demo"


def test_same_custom_task_definition_detects_changed_fields():
    existing = custom_task_definition("demo-1", _inline())
    meta = {"id": "demo-1", "task_type": "custom", **existing}
    assert same_custom_task_definition(meta, custom_task_definition("demo-1", _inline())) is True
    # changed issue -> different definition -> 409 at the API layer
    changed = custom_task_definition("demo-1", _inline(issue="Return 2"))
    assert same_custom_task_definition(meta, changed) is False
    # changed workspace -> different definition
    changed_ws = custom_task_definition(
        "demo-1",
        _inline(workspace={"type": "files", "files": [{"path": "app/main.py", "content": "def main():\n    return 2\n"}]}),
    )
    assert same_custom_task_definition(meta, changed_ws) is False


def test_custom_task_definition_rejects_bad_workspace():
    with pytest.raises(TaskWorkspaceError):
        custom_task_definition("demo-1", {"workspace": {"type": "local_dir", "path": "../outside"}})
