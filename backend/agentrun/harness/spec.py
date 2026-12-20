from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any


class HarnessConfigError(Exception):
    """Raised when a harness profile or plugin declaration is invalid."""


@dataclass
class HarnessSpec:
    """Declarative description of one harness profile (business configuration).

    A profile is pure data loaded from ``config/harness.yaml``. It decides which
    tools the model can see, which governance policies are active and which
    lifecycle plugins attach -- no engine code changes are required.
    """

    name: str
    display_name: str = ""
    description: str = ""
    kind: str = "generic"
    tools: list[str] = field(default_factory=list)
    read_only_tools: list[str] = field(default_factory=list)
    plan_tool: bool = True
    verification: bool = True
    memory: dict[str, Any] = field(default_factory=dict)
    approval: dict[str, Any] = field(default_factory=dict)
    permissions: list[dict[str, Any]] = field(default_factory=list)
    protected_paths: list[str] | None = None
    mcp_tools: list[str] = field(default_factory=list)  # external MCP names / wildcards (mcp__server__*)
    loop_guard: dict[str, Any] = field(default_factory=dict)
    parallelism: dict[str, Any] = field(default_factory=dict)
    subagent: dict[str, Any] = field(default_factory=dict)
    skills: dict[str, Any] = field(default_factory=dict)
    system_prompt: str | None = None
    prompt_preset: str = "coding"
    # Optional provider/model binding for this business scenario.
    provider: str = ""
    model: str = ""
    plugins: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def public_dict(self) -> dict[str, Any]:
        """Serializable view used by ``GET /harness/profiles``."""
        return {
            "name": self.name,
            "display_name": self.display_name or self.name,
            "description": self.description,
            "kind": self.kind,
            "tools": list(self.tools),
            "read_only_tools": list(self.read_only_tools),
            "plan_tool": self.plan_tool,
            "verification": self.verification,
            "memory": copy.deepcopy(self.memory),
            "approval": copy.deepcopy(self.approval),
            "permissions": copy.deepcopy(self.permissions),
            "protected_paths": list(self.protected_paths) if self.protected_paths is not None else None,
            "mcp_tools": list(self.mcp_tools),
            "loop_guard": copy.deepcopy(self.loop_guard),
            "parallelism": copy.deepcopy(self.parallelism),
            "subagent": copy.deepcopy(self.subagent),
            "skills": copy.deepcopy(self.skills),
            "prompt_preset": self.prompt_preset,
            "provider": self.provider,
            "model": self.model,
            "plugins": list(self.plugins),
            "metadata": copy.deepcopy(self.metadata),
        }
