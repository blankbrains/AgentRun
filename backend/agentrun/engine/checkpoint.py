"""Incremental checkpoint encoding.

Writing the full ``RunState`` (including the whole message list) on every step
makes checkpoint storage O(steps²) in JSONB bytes: a 60-step run rewrites the
same transcript dozens of times. Instead, a checkpoint stores the state
**without** messages plus either:

* ``messages``: the full list (when the history was rewritten, e.g. by model
  compaction, or on the first checkpoint), or
* ``_messages_ref``: ``{"base_step": <step>, "count": <n>}`` + ``messages_delta``:
  only the messages appended since the previous checkpoint.

Decoding walks back to the checkpoint that holds the base messages and applies
the deltas in order. The on-disk shape remains a plain JSON object in
``checkpoints.state`` so the API keeps returning assembled states.
"""

from __future__ import annotations

from typing import Any

_MESSAGES_KEY = "_messages_ref"


def encode_checkpoint(
    state_dict: dict[str, Any],
    *,
    prev_step: int | None,
    prev_messages: list[dict[str, Any]] | None,
    message_dicts: list[dict[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Return ``(stored_state, message_snapshot)`` for one checkpoint.

    ``prev_messages`` is the message list stored at ``prev_step`` (or None when
    there is no previous checkpoint). The message list is written incrementally
    only when it is a strict prefix-extension of the previous one.
    """
    stored = dict(state_dict)
    stored.pop("messages", None)
    stored.pop("messages_delta", None)
    stored.pop(_MESSAGES_KEY, None)

    if (
        prev_step is not None
        and prev_messages is not None
        and len(message_dicts) >= len(prev_messages)
        and message_dicts[: len(prev_messages)] == prev_messages
        and len(message_dicts) > len(prev_messages)
    ):
        delta = message_dicts[len(prev_messages) :]
        stored[_MESSAGES_KEY] = {"base_step": prev_step, "count": len(prev_messages)}
        stored["messages_delta"] = delta
        stored["message_count"] = len(message_dicts)
        return stored, message_dicts

    stored["messages"] = message_dicts
    stored["message_count"] = len(message_dicts)
    return stored, message_dicts


def is_incremental(stored: dict[str, Any]) -> bool:
    return isinstance(stored.get(_MESSAGES_KEY), dict) and "messages" not in stored


def message_count(stored: dict[str, Any]) -> int:
    if "message_count" in stored:
        try:
            return int(stored["message_count"])
        except (TypeError, ValueError):
            pass
    if isinstance(stored.get("messages"), list):
        return len(stored["messages"])
    ref = stored.get(_MESSAGES_KEY)
    if isinstance(ref, dict):
        return int(ref.get("count") or 0) + len(stored.get("messages_delta") or [])
    return 0


def decode_checkpoint(states_by_step: dict[int, dict[str, Any]], step: int) -> dict[str, Any] | None:
    """Reassemble the full state dict for ``step`` from stored checkpoint rows.

    ``states_by_step`` maps step_index -> stored JSON. Returns a new dict with
    ``messages`` populated (deltas applied), or None if the base is missing.
    """
    current = states_by_step.get(step)
    if current is None:
        return None
    if not is_incremental(current):
        out = {k: v for k, v in current.items() if k != _MESSAGES_KEY}
        out.pop("messages_delta", None)
        out["messages"] = list(current.get("messages") or [])
        return out

    # collect deltas while walking back to the base checkpoint
    chain: list[dict[str, Any]] = []
    seen: set[int] = set()
    cursor = current
    while is_incremental(cursor):
        ref = cursor[_MESSAGES_KEY]
        chain.append(cursor)
        base_step = ref.get("base_step")
        if base_step is None or base_step in seen or base_step not in states_by_step:
            return None
        seen.add(base_step)
        cursor = states_by_step[base_step]
    base = {k: v for k, v in cursor.items() if k != _MESSAGES_KEY}
    base.pop("messages_delta", None)
    messages = list(cursor.get("messages") or [])
    for item in reversed(chain):
        messages.extend(item.get("messages_delta") or [])
    # Non-message state (tokens, plan, step_index, ...) always comes from the
    # requested checkpoint; only the message list is reconstructed from deltas.
    out = {k: v for k, v in current.items() if k != _MESSAGES_KEY}
    out.pop("messages_delta", None)
    out["messages"] = messages
    return out
