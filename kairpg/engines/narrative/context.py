"""Prompt/context assembly with a token budget.

Token counting is a character heuristic for now (no tokenizer dependency);
the estimate is deliberately conservative. The builder keeps the system
prompt plus the most recent messages that fit, oldest dropped first.
"""
from __future__ import annotations

from typing import Any

from .styles import NarrativeStyle

APPROX_CHARS_PER_TOKEN = 4  # heuristic until a tokenizer is added


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // APPROX_CHARS_PER_TOKEN)


def build_prompt(
    style: NarrativeStyle,
    history: list[dict[str, Any]],
    player_text: str,
    *,
    max_prompt_tokens: int,
    cast_block: str = "",
) -> list[dict[str, Any]]:
    """Assemble the chat messages for one story turn.

    `history` holds earlier committed messages as {"role","content"} dicts in
    chronological order. The newest messages are kept when the budget bites;
    the player's current input and the system prompt are never dropped.
    `cast_block` (optional) is appended to the system prompt to describe the
    characters present; it is accounted for in the budget.
    """
    system_content = style.instructions
    if cast_block:
        system_content = f"{system_content}\n\n{cast_block}"
    system = {"role": "system", "content": system_content}
    current = {"role": "user", "content": player_text}

    budget = max_prompt_tokens * APPROX_CHARS_PER_TOKEN
    used = len(system_content) + len(player_text)
    kept: list[dict[str, Any]] = []
    for message in reversed(history):
        content = str(message.get("content", ""))
        role = str(message.get("role", ""))
        if role not in ("user", "assistant") or not content:
            continue
        if used + len(content) > budget:
            break
        kept.append({"role": role, "content": content})
        used += len(content)
    kept.reverse()
    return [system, *kept, current]
