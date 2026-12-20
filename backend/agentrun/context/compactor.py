"""Model-assisted compaction (Anthropic compaction pattern).

When the deterministic context pipeline still exceeds budget after clearing
old tool results, the engine can ask the LLM for a structured summary of the
older rounds and replace them with that summary. The recent tail stays
verbatim ("compress the resolved middle, keep the live tail").

Design constraints:

* Failure is never fatal: any error/timeout returns ``None`` and the caller
  falls back to the deterministic compaction path.
* The summary replaces only complete round groups, never splitting an
  assistant tool_call from its tool results.
* The summary is a plain user message placed where the dropped rounds were,
  so the stable system prefix (prompt cache) is untouched.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Awaitable

from ..providers.base import ChatRequest, Message
from .manager import ContextManager
from .tokens import estimate_text_tokens

logger = logging.getLogger(__name__)

COMPACTION_PROMPT = """You are summarizing an earlier part of a software-engineering agent session so it can be dropped from the context window without losing working state.

Write a compact, factual summary in plain text (<= {budget} tokens) with these sections:
- Goal / task
- What has been tried and learned (including failed approaches and why)
- Files inspected or modified (paths only)
- Current state and what remains to do
- Open questions / risks

Only include facts supported by the transcript. Do not invent code or results."""


async def model_compact(
    messages: list[Message],
    *,
    keep_recent_rounds: int,
    summary_token_budget: int,
    call_llm: Callable[[ChatRequest], Awaitable[Any]],
    max_input_tokens: int = 16000,
    max_output_tokens: int = 700,
) -> dict[str, Any] | None:
    """Summarize older rounds with the model; returns None if not applicable.

    Returns ``{"messages": [...], "summary": str, "dropped_rounds": int,
    "summary_tokens": int}`` where ``messages`` is the new canonical history.
    """
    prefix, groups = ContextManager.partition(messages)
    if len(groups) <= max(1, keep_recent_rounds) + 1:
        return None
    keep = max(1, keep_recent_rounds)
    older = groups[:-keep]
    recent = groups[-keep:]
    transcript_parts: list[str] = []
    for group in older:
        for msg in group:
            role = msg.role
            content = (msg.content or "").strip()
            if role == "assistant" and msg.tool_calls:
                calls = ", ".join(
                    f"{c.name}({str(c.arguments)[:200]})" for c in msg.tool_calls
                )
                transcript_parts.append(f"[assistant] {content[:500]} | tool_calls: {calls}"[:1200])
            elif role == "tool":
                transcript_parts.append(f"[tool {msg.name or ''}] {content[:600]}"[:800])
            else:
                transcript_parts.append(f"[{role}] {content[:700]}"[:900])
    transcript = "\n".join(transcript_parts)
    # Bound the summarizer input.
    while len(transcript) > max_input_tokens * 4 and len(transcript_parts) > 1:
        transcript_parts.pop(0)
        transcript = "\n".join(transcript_parts)
    prompt = (
        COMPACTION_PROMPT.format(budget=summary_token_budget)
        + "\n\nTranscript of earlier rounds:\n"
        + transcript
    )
    try:
        response = await call_llm(
            ChatRequest(
                messages=[Message(role="user", content=prompt)],
                tools=[],
                max_tokens=max_output_tokens,
            )
        )
    except Exception as exc:  # noqa: BLE001 - compaction must never fail a run
        logger.warning("model compaction failed: %s", exc)
        return None
    summary = (getattr(response, "content", None) or "").strip()
    if not summary:
        return None
    # Keep the summary within the configured budget.
    if estimate_text_tokens(summary) > summary_token_budget:
        summary = summary[: summary_token_budget * 3] + "\n...[summary truncated]..."
    summary_message = Message(
        role="user",
        content="[Compacted earlier history — model summary of previous rounds]\n" + summary,
    )
    new_messages: list[Message] = list(prefix)
    new_messages.append(summary_message)
    for group in recent:
        new_messages.extend(group)
    return {
        "messages": new_messages,
        "summary": summary,
        "dropped_rounds": len(older),
        "summary_tokens": estimate_text_tokens(summary),
    }
