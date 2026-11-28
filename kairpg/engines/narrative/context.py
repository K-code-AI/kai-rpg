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
    recall_block: str = "",
    world_block: str = "",
) -> list[dict[str, Any]]:
    """Assemble the chat messages for one story turn.

    `history` holds earlier committed messages as {"role","content"} dicts in
    chronological order. The newest messages are kept when the budget bites;
    the player's current input and the system prompt are never dropped.
    `cast_block`, `recall_block` and `world_block` (optional) are appended to
    the system prompt (characters present / accepted memories / authored
    world canon) and are budgeted with it.
    """
    system_content = style.instructions
    for block in (cast_block, world_block, recall_block):
        if block:
            system_content = f"{system_content}\n\n{block}"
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
