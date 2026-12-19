from __future__ import annotations

import json
import math
from typing import Any


def estimate_text_tokens(text: str | None) -> int:
    """Deterministic, dependency-free token estimate.

    ASCII text is estimated at ~4 chars/token; CJK and other non-ASCII
    characters are estimated at ~1 token/char. This is intentionally
    conservative and works without downloading tokenizer vocabularies.
    """
    if not text:
        return 0
    ascii_chars = sum(1 for ch in text if ord(ch) < 128)
    other_chars = len(text) - ascii_chars
    tokens = ascii_chars / 4.0 + other_chars * 1.0
    return max(1, math.ceil(tokens))


def estimate_json_tokens(value: Any) -> int:
    if value is None:
        return 0
    try:
        dumped = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    except TypeError:
        dumped = str(value)
    return estimate_text_tokens(dumped)


def estimate_message_tokens(message: Any) -> int:
    """Estimate prompt tokens for a Message object or OpenAI-style dict."""
    if isinstance(message, dict):
        role = message.get("role", "")
        content = message.get("content")
        tool_calls = message.get("tool_calls")
        tool_call_id = message.get("tool_call_id")
        name = message.get("name")
        reasoning = message.get("reasoning_content")
    else:
        role = getattr(message, "role", "")
        content = getattr(message, "content", None)
        tool_calls = getattr(message, "tool_calls", None)
        tool_call_id = getattr(message, "tool_call_id", None)
        name = getattr(message, "name", None)
        reasoning = getattr(message, "reasoning_content", None)

    tokens = 4  # per-message framing overhead
    if isinstance(content, str):
        tokens += estimate_text_tokens(content)
    elif isinstance(content, list):
        tokens += estimate_json_tokens(content)
    if isinstance(reasoning, str) and reasoning:
        tokens += estimate_text_tokens(reasoning)
    if tool_calls:
        for call in tool_calls:
            if isinstance(call, dict):
                tokens += estimate_json_tokens(call)
            else:
                tokens += estimate_text_tokens(json.dumps(call, ensure_ascii=False, default=str))
    if tool_call_id:
        tokens += estimate_text_tokens(str(tool_call_id))
    if name:
        tokens += estimate_text_tokens(str(name))
    return tokens


def estimate_messages_tokens(messages: list[Any]) -> int:
    return sum(estimate_message_tokens(msg) for msg in messages) + 3


def _fit_prefix(text: str, max_tokens: int, from_end: bool = False) -> str:
    if max_tokens <= 0 or not text:
        return ""
    low, high = 0, len(text)
    best = 0
    while low <= high:
        mid = (low + high) // 2
        candidate = text[-mid:] if from_end else text[:mid]
        if estimate_text_tokens(candidate) <= max_tokens:
            best = mid
            low = mid + 1
        else:
            high = mid - 1
    return text[-best:] if from_end else text[:best]


def truncate_head_tail(text: str, keep_tokens: int, label: str = "content") -> str:
    """Keep head and tail of text within keep_tokens, inserting a clear marker."""
    if not text or estimate_text_tokens(text) <= keep_tokens:
        return text or ""
    marker = f"\n...[truncated {label}: kept head/tail within ~{keep_tokens} tokens]...\n"
    marker_tokens = estimate_text_tokens(marker)
    budget = max(20, keep_tokens - marker_tokens)
    head_budget = max(10, int(budget * 0.62))
    tail_budget = max(5, budget - head_budget)
    head = _fit_prefix(text, head_budget, from_end=False)
    tail = _fit_prefix(text, tail_budget, from_end=True)
    omitted = max(0, len(text) - len(head) - len(tail))
    marker = f"\n...[truncated {label}: omitted {omitted} chars, kept head/tail within ~{keep_tokens} tokens]...\n"
    return f"{head}{marker}{tail}"
