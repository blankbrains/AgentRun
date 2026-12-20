from __future__ import annotations

import copy
import json
from dataclasses import asdict, dataclass, field
from typing import Any

from ..providers.base import Message
from .tokens import estimate_json_tokens, estimate_messages_tokens, estimate_text_tokens, truncate_head_tail


@dataclass
class ContextStats:
    strategy: str = "optimized"
    budget_tokens: int = 0
    extra_tokens: int = 0
    before_tokens: int = 0
    after_tokens: int = 0
    messages_before: int = 0
    messages_after: int = 0
    truncated_tool_outputs: int = 0
    cleared_tool_results: int = 0
    reclaimed_rounds: int = 0
    compacted: bool = False
    state_recovered: bool = False
    memory_flush_reminder: bool = False
    overflow_after: bool = False
    memory_items: int = 0
    memory_tokens: int = 0
    actions: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ContextBuildResult:
    messages: list[Message]
    stats: ContextStats


_CLEARED_TOOLS: frozenset[str] = frozenset({"memory", "update_plan"})


def tool_result_placeholder(tool_name: str, args_preview: str = "", removed_tokens: int = 0) -> str:
    """Anthropic ``clear_tool_uses`` style marker for a cleared old tool result.

    Unlike silent truncation, the model is explicitly told the result was
    removed and can re-call the tool if it still needs the content.
    """
    label = f"{tool_name}({args_preview})" if args_preview else (tool_name or "tool")
    detail = f", ~{removed_tokens} tokens freed" if removed_tokens else ""
    return (
        f"[cleared earlier tool result: {label}{detail} — "
        "re-call the tool if you need this content again]"
    )


def render_runtime_state(state: dict[str, Any] | None, max_chars: int = 1800) -> str:
    if not state:
        return ""
    lines: list[str] = ["[Runtime state - authoritative, restored from checkpoint]"]
    steps = state.get("step_index")
    if steps is not None:
        lines.append(f"steps_completed: {steps}")
    tokens = state.get("tokens") or {}
    if tokens:
        lines.append(
            f"tokens_used: total={tokens.get('total_tokens', 0)} (prompt={tokens.get('prompt_tokens', 0)}, completion={tokens.get('completion_tokens', 0)})"
        )
    modified = state.get("modified_files") or []
    if modified:
        lines.append("modified_files: " + ", ".join(str(p) for p in modified[-12:]))
    changes = state.get("file_changes") or []
    if changes:
        lines.append("file_changes:")
        for change in changes[-8:]:
            summary = str(change.get("summary") or "")[:120]
            lines.append(
                f"  - {change.get('path')} [{change.get('operation', 'edit')}] {summary}".rstrip()
            )
    commands = state.get("commands") or []
    if commands:
        lines.append("recent_commands:")
        for cmd in commands[-5:]:
            line = f"  - `{str(cmd.get('command', ''))[:120]}` -> exit {cmd.get('exit_code')}"
            lines.append(line)
    last_ver = state.get("last_verification")
    if isinstance(last_ver, dict):
        status = "PASSED" if last_ver.get("passed") else "FAILED"
        lines.append(f"last_verification: {status} (exit {last_ver.get('exit_code')})")
        if not last_ver.get("passed"):
            tail = str(last_ver.get("output") or "")[-500:]
            if tail:
                lines.append("verification_output_tail:\n" + tail)
    failures = state.get("verification_failures")
    if failures:
        lines.append(f"verification_failures: {failures}")
    plan = state.get("plan") or []
    if plan:
        lines.append("current plan:")
        for idx, step in enumerate(plan, start=1):
            if isinstance(step, dict):
                lines.append(f"  {idx}. [{step.get('status', 'pending')}] {str(step.get('title', ''))[:120]}")
    text = "\n".join(lines)
    if len(text) > max_chars:
        text = text[: max_chars - 60] + "\n...[runtime state truncated]..."
    return text


class ContextManager:
    """Budgeted context construction with tiered truncation and round reclamation.

    Contract:
      - Canonical messages are never mutated; derived prompt messages are returned.
      - Tool messages are always removed together with the assistant message that
        requested them, so OpenAI-style tool_call pairing stays valid.
      - Key runtime state lives in structured checkpoints and is re-injected via
        the system message, so summarising old turns never loses working state.
    """

    def __init__(self, run_config: dict[str, Any], profile: Any | None = None):
        self.config = run_config
        self.ctx = run_config.get("context") or {}
        self.profile = profile

    def effective_budget(self) -> int:
        reserve = int(self.ctx.get("reserve_output_tokens", 2048))
        budget = int(self.ctx.get("max_context_tokens", 24000))
        window = int(getattr(self.profile, "context_window", 0) or 0)
        if window > 0:
            budget = min(budget, max(512, window - reserve))
        return max(512, budget)

    async def abuild(
        self,
        messages: list[Message],
        runtime_state: dict[str, Any] | None,
        *,
        extra_tokens: int = 0,
        budget_tokens: int | None = None,
        force: bool = False,
    ) -> ContextBuildResult:
        return self.build(messages, runtime_state, extra_tokens=extra_tokens, budget_tokens=budget_tokens, force=force)

    def build(
        self,
        messages: list[Message],
        runtime_state: dict[str, Any] | None = None,
        *,
        extra_tokens: int = 0,
        budget_tokens: int | None = None,
        force: bool = False,
        memory_block: str = "",
    ) -> ContextBuildResult:
        budget = int(budget_tokens or self.effective_budget())
        strategy = "naive" if str(self.ctx.get("strategy", "optimized")).lower() == "naive" else "optimized"
        before = estimate_messages_tokens(messages) + extra_tokens
        stats = ContextStats(
            strategy=strategy,
            budget_tokens=budget,
            extra_tokens=extra_tokens,
            before_tokens=before,
            messages_before=len(messages),
        )

        if strategy == "naive" or not messages:
            result = [self._clone_message(m) for m in messages]
            stats.after_tokens = before
            stats.messages_after = len(result)
            stats.overflow_after = before > budget
            stats.actions.append("naive strategy: raw message history forwarded without management")
            return ContextBuildResult(messages=result, stats=stats)

        tiers = self.ctx.get("tool_output") or {}
        t1_trigger = int(tiers.get("tier1_trigger_tokens", 1500))
        t1_keep = int(tiers.get("tier1_keep_tokens", 800))
        t2_trigger = int(tiers.get("tier2_trigger_tokens", 6000))
        t2_keep = int(tiers.get("tier2_keep_tokens", 400))
        hard_keep = int(tiers.get("hard_keep_tokens", 200))
        keep_recent = int(self.ctx.get("keep_recent_rounds", 3))
        if force:
            keep_recent = 1
        enable_trunc = bool(self.ctx.get("enable_truncation", True))
        enable_compact = bool(self.ctx.get("enable_compaction", True))
        enable_state = bool(self.ctx.get("enable_state_recovery", True))
        summary_budget = int(self.ctx.get("summary_token_budget", 600))
        enable_flush_prompt = bool(self.ctx.get("enable_memory_flush_prompt", True))
        enable_clear = bool(self.ctx.get("enable_tool_result_clearing", True))

        work = [self._clone_message(m) for m in messages]

        # Anthropic clear_thinking-style hygiene: old reasoning_content is pure
        # token waste (and some providers reject it on earlier turns). Keep it
        # only on the most recent assistant message when enabled.
        if bool(self.ctx.get("clear_reasoning_content", True)):
            last_assistant = -1
            for idx in range(len(work) - 1, -1, -1):
                if work[idx].role == "assistant":
                    last_assistant = idx
                    break
            cleared_reasoning = 0
            for idx, msg in enumerate(work):
                if idx != last_assistant and msg.role == "assistant" and msg.reasoning_content:
                    work[idx] = self._clone_message(msg, reasoning_content="")
                    cleared_reasoning += 1
            if cleared_reasoning:
                stats.actions.append(
                    f"cleared reasoning_content from {cleared_reasoning} older assistant message(s)"
                )

        prefix, groups = self.partition(work)

        state_text = render_runtime_state(runtime_state) if (enable_state and runtime_state) else ""
        stats.state_recovered = bool(state_text)
        dropped_lines: list[str] = []

        def render_digest() -> str:
            if not dropped_lines:
                return ""
            header = f"[Compacted history ({len(dropped_lines)} earlier items, newest kept)]"
            lines = list(dropped_lines)
            while lines and estimate_text_tokens(header + "\n" + "\n".join(lines)) > summary_budget:
                lines.pop(0)
            if not lines:
                return ""
            return header + "\n" + "\n".join(lines)

        compaction_happened = False

        def assemble() -> list[Message]:
            pref = [self._clone_message(m) for m in prefix]
            extra_blocks: list[str] = []
            if state_text:
                extra_blocks.append(state_text)
            if memory_block:
                extra_blocks.append(memory_block)
            digest = render_digest()
            if digest:
                extra_blocks.append(digest)
            if compaction_happened and enable_flush_prompt and memory_block:
                extra_blocks.append(
                    "[Memory flush reminder] Older context was just compacted/cleared. "
                    "Before continuing, use the memory tool to save any reusable findings, "
                    "decisions or progress into /memories so they survive the context reset."
                )
                stats.memory_flush_reminder = True
            body: list[Message] = []
            for group in groups:
                body.extend(group)
            if extra_blocks:
                # Keep the system prompt and early history byte-stable so
                # provider-side prompt caching (DeepSeek prefix cache, vLLM
                # prefix caching, Anthropic cache_control) can hit every step.
                # Volatile runtime state / memory / compacted digest therefore
                # go into a trailing harness message instead of mutating the
                # leading system message.
                block = "[Harness context - authoritative runtime state, refreshed each step]\n" + "\n\n".join(
                    extra_blocks
                )
                dynamic = Message(role="user", content=block)
                # Never place a plain message between an assistant tool_call
                # and its tool results (keeps OpenAI pairing valid).
                if body and body[-1].role == "assistant" and body[-1].tool_calls:
                    body.insert(len(body) - 1, dynamic)
                else:
                    body.append(dynamic)
            out: list[Message] = list(pref)
            out.extend(body)
            return out

        def total_tokens() -> int:
            return estimate_messages_tokens(assemble()) + extra_tokens

        def truncate_tool_messages(group_list: list[list[Message]], threshold: int, keep: int) -> int:
            changed = 0
            for group in group_list:
                for idx, msg in enumerate(group):
                    if msg.role != "tool" or not msg.content:
                        continue
                    if estimate_text_tokens(msg.content) > threshold:
                        new_content = truncate_head_tail(msg.content, keep, label="tool output")
                        if new_content != msg.content:
                            group[idx] = Message(
                                role=msg.role,
                                content=new_content,
                                tool_call_id=msg.tool_call_id,
                                name=msg.name,
                            )
                            changed += 1
            return changed

        if enable_trunc:
            n = truncate_tool_messages(groups, t1_trigger, t1_keep)
            if force:
                n += truncate_tool_messages(groups, t2_trigger, t2_keep)
            if n:
                stats.truncated_tool_outputs += n
                stats.actions.append(f"tier1 truncation applied to {n} tool output(s)")
        tokens_now = total_tokens()

        # Stage 1b (Anthropic clear_tool_uses style): drop whole old tool
        # results to an explicit placeholder before harder truncation, so the
        # model knows the content was removed and can re-call the tool.
        def clear_old_tool_results(group_list: list[list[Message]]) -> int:
            cleared = 0
            for group in group_list:
                head = group[0]
                call_args: dict[str, str] = {}
                if head.role == "assistant":
                    for call in head.tool_calls:
                        preview = json.dumps(call.arguments or {}, ensure_ascii=False)
                        call_args[call.id] = preview[:60]
                for idx, msg in enumerate(group):
                    if msg.role != "tool" or not msg.content:
                        continue
                    if msg.name in _CLEARED_TOOLS:
                        continue
                    if msg.content.startswith("[cleared earlier tool result:"):
                        continue
                    removed = estimate_text_tokens(msg.content)
                    placeholder = tool_result_placeholder(
                        msg.name or "tool", call_args.get(msg.tool_call_id or "", ""), removed
                    )
                    if estimate_text_tokens(placeholder) >= removed:
                        continue
                    group[idx] = Message(
                        role=msg.role,
                        content=placeholder,
                        tool_call_id=msg.tool_call_id,
                        name=msg.name,
                    )
                    cleared += 1
            return cleared

        if enable_clear and tokens_now > budget and len(groups) > max(1, keep_recent):
            n = clear_old_tool_results(groups[: -max(1, keep_recent)])
            if n:
                stats.cleared_tool_results += n
                stats.actions.append(f"cleared {n} old tool result(s) into placeholders")
            tokens_now = total_tokens()

        # Stage 2: older groups get a stronger truncation tier.
        if enable_trunc and tokens_now > budget and len(groups) > max(1, keep_recent):
            old_groups = groups[: -max(1, keep_recent)]
            n = truncate_tool_messages(old_groups, t2_trigger, t2_keep)
            if n:
                stats.truncated_tool_outputs += n
                stats.actions.append(f"tier2 truncation applied to {n} older tool output(s)")
            tokens_now = total_tokens()

        if enable_trunc and tokens_now > budget and len(groups) > max(1, keep_recent):
            old_groups = groups[: -max(1, keep_recent)]
            n = truncate_tool_messages(old_groups, t2_keep, t2_keep)
            if n:
                stats.truncated_tool_outputs += n
                stats.actions.append(f"aggressive truncation applied to {n} older tool output(s)")
            tokens_now = total_tokens()

        def describe_group(group: list[Message], ordinal: int) -> list[str]:
            lines: list[str] = []
            head = group[0]
            if head.role == "assistant":
                if head.tool_calls:
                    calls = []
                    for call in head.tool_calls:
                        args = json.dumps(call.arguments, ensure_ascii=False)
                        if len(args) > 80:
                            args = args[:77] + "..."
                        calls.append(f"{call.name}({args})")
                    lines.append(f"- Round {ordinal}: called " + "; ".join(calls))
                if head.content:
                    text = " ".join(head.content.split())[:140]
                    lines.append(f"- Round {ordinal}: assistant said: {text}")
                for msg in group[1:]:
                    if msg.role == "tool":
                        output = " ".join((msg.content or "").split())
                        lines.append(f"  -> {msg.name or 'tool'} result: {output[:140]}")
            elif head.role == "user":
                text = " ".join((head.content or "").split())[:160]
                lines.append(f"- Note: {text}")
            else:
                text = " ".join((head.content or "").split())[:140]
                lines.append(f"- {head.role}: {text}")
            return lines

        # Stage 3: reclaim complete old rounds (never split a tool_call round).
        ordinal = 0
        group_numbers = [i + 1 for i in range(len(groups))]
        if enable_compact:
            while tokens_now > budget and len(groups) > max(1, keep_recent):
                dropped = groups.pop(0)
                dropped_lines.extend(describe_group(dropped, group_numbers.pop(0)))
                stats.reclaimed_rounds += 1
                tokens_now = total_tokens()
            while tokens_now > budget and len(groups) > 1:
                dropped = groups.pop(0)
                dropped_lines.extend(describe_group(dropped, group_numbers.pop(0)))
                stats.reclaimed_rounds += 1
                tokens_now = total_tokens()
            if stats.reclaimed_rounds:
                stats.compacted = True
                compaction_happened = True
                stats.actions.append(f"reclaimed {stats.reclaimed_rounds} complete history round(s) into digest")

        # Stage 4: hard truncation on remaining content if still over budget.
        if enable_trunc and tokens_now > budget:
            n = truncate_tool_messages(groups, hard_keep, hard_keep)
            if n:
                stats.truncated_tool_outputs += n
                stats.actions.append(f"hard truncation applied to {n} tool output(s)")
            for group in groups:
                for idx, msg in enumerate(group):
                    if msg.role == "assistant" and msg.content and estimate_text_tokens(msg.content) > t1_trigger:
                        new_content = truncate_head_tail(msg.content, hard_keep, label="assistant message")
                        group[idx] = self._clone_message(msg, content=new_content)
                        stats.truncated_tool_outputs += 1
            tokens_now = total_tokens()

        # Stage 5: last resort - drop oldest tools of remaining rounds.
        if enable_compact and tokens_now > budget and len(groups) > 1:
            while tokens_now > budget and len(groups) > 1:
                dropped = groups.pop(0)
                dropped_lines.extend(describe_group(dropped, group_numbers.pop(0)))
                stats.reclaimed_rounds += 1
                tokens_now = total_tokens()
            if stats.reclaimed_rounds:
                stats.compacted = True
                compaction_happened = True

        final_messages = assemble()
        if memory_block:
            stats.memory_tokens = estimate_text_tokens(memory_block)
            stats.memory_items = sum(1 for line in memory_block.splitlines() if line.startswith("- ("))
            stats.actions.append(f"long-term memory injected ({stats.memory_items} item(s), {stats.memory_tokens} tokens)")
        stats.after_tokens = estimate_messages_tokens(final_messages) + extra_tokens
        stats.messages_after = len(final_messages)
        stats.overflow_after = stats.after_tokens > budget
        if stats.overflow_after:
            stats.actions.append("context still above budget after all reduction stages")
        if not stats.actions:
            stats.actions.append("context within budget; no reduction needed")
        return ContextBuildResult(messages=final_messages, stats=stats)

    @staticmethod
    def partition(messages: list[Message]) -> tuple[list[Message], list[list[Message]]]:
        """Split history into (stable prefix, round groups).

        The prefix is system messages plus the initial task message; each
        group is an assistant turn together with its tool results (or a lone
        user/system message). Groups are the unit of compaction so a
        tool_call is never separated from its results.
        """
        work = [ContextManager._clone_message(m) for m in messages]
        prefix_end = 0
        while prefix_end < len(work) and work[prefix_end].role == "system":
            prefix_end += 1
        if prefix_end < len(work) and work[prefix_end].role == "user":
            prefix_end += 1
        prefix = work[:prefix_end]
        groups: list[list[Message]] = []
        i = prefix_end
        while i < len(work):
            msg = work[i]
            if msg.role == "assistant":
                group = [msg]
                j = i + 1
                while j < len(work) and work[j].role == "tool":
                    group.append(work[j])
                    j += 1
                groups.append(group)
                i = j
            else:
                groups.append([msg])
                i += 1
        return prefix, groups

    @staticmethod
    def _clone_message(
        msg: Message, content: str | None = None, reasoning_content: str | None | object = None
    ) -> Message:
        reasoning = msg.reasoning_content if reasoning_content is None else reasoning_content
        return Message(
            role=msg.role,
            content=msg.content if content is None else content,
            tool_calls=list(msg.tool_calls),
            tool_call_id=msg.tool_call_id,
            name=msg.name,
            reasoning_content=reasoning if isinstance(reasoning, str) else None,
        )


def estimate_tools_tokens(tools: list[dict[str, Any]] | None) -> int:
    return estimate_json_tokens(tools or [])
