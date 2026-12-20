from __future__ import annotations

from pathlib import Path

from agentrun.engine.tools import SKILL_TOOL_NAME
from agentrun.harness.skills import SkillLibrary
from agentrun.providers.base import ToolCall


def _write_skill(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_skill_library_indexes_and_loads_on_demand(tmp_path):
    _write_skill(
        tmp_path,
        ".agentrun/skills/python-testing/SKILL.md",
        "---\nname: python-testing\ndescription: How to add pytest tests for this repo\n---\n\n# Python testing\nUse pytest -q and avoid network.\n",
    )
    _write_skill(tmp_path, ".agentrun/skills/python-testing/reference.md", "# Reference\nfixtures...\n")
    _write_skill(
        tmp_path,
        "skills/db-migration/SKILL.md",
        "# DB Migration\nAlways add an alembic revision.\n",
    )

    lib = SkillLibrary(tmp_path)
    assert sorted(lib.skills) == ["db-migration", "python-testing"]
    index = lib.prompt_index()
    assert "python-testing: How to add pytest tests for this repo" in index
    assert "db-migration: DB Migration" in index
    # the index only carries names + descriptions, not the body
    assert "Use pytest -q" not in index

    # load on demand: full body comes back only now
    result = lib.execute(ToolCall(id="c1", name=SKILL_TOOL_NAME, arguments={"name": "python-testing"}))
    assert result.is_error is False
    assert "Use pytest -q and avoid network." in result.content
    assert result.meta["skill"] == "python-testing"

    # extra resource file
    resource = lib.execute(
        ToolCall(id="c2", name=SKILL_TOOL_NAME, arguments={"name": "python-testing", "resource": "reference.md"})
    )
    assert resource.is_error is False and "fixtures" in resource.content


def test_skill_tool_rejects_unknown_unsafe_and_symlink(tmp_path):
    _write_skill(tmp_path, "skills/ok/SKILL.md", "# OK\nbody\n")
    outside = tmp_path.parent / "outside-skill-secret.md"
    outside.write_text("secret", encoding="utf-8")
    try:
        (tmp_path / "skills" / "ok" / "leak.md").symlink_to(outside)
    except OSError:
        pass

    lib = SkillLibrary(tmp_path)
    unknown = lib.execute(ToolCall(id="c1", name=SKILL_TOOL_NAME, arguments={"name": "nope"}))
    assert unknown.is_error and "unknown skill" in unknown.content

    traversal = lib.execute(
        ToolCall(id="c2", name=SKILL_TOOL_NAME, arguments={"name": "ok", "resource": "../ok/SKILL.md"})
    )
    assert traversal.is_error
    non_md = lib.execute(ToolCall(id="c3", name=SKILL_TOOL_NAME, arguments={"name": "ok", "resource": "x.py"}))
    assert non_md.is_error
    missing = lib.execute(ToolCall(id="c4", name=SKILL_TOOL_NAME, arguments={"name": ""}))
    assert missing.is_error


def test_empty_skill_library_is_falsy_and_no_prompt_block(tmp_path):
    lib = SkillLibrary(tmp_path)
    assert not lib
    assert lib.prompt_index() == ""
