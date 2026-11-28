"""Suggested player actions after a turn (assist feature, config: [story]).

Strict json_schema request + Pydantic validation + one retry, same contract
as the other suggesters. These are only UI affordances — clicking one simply
sends that text as the player's next turn; nothing is stored.
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ValidationError

from ...ai.provider import AIError, Provider
from ...logging_setup import get_logger

_log = get_logger("engines.narrative.suggest")

_MAX_ACTION_CHARS = 140

_SYSTEM = (
    "You assist a player in an interactive story. Given the story so far, "
    "propose exactly two distinct short actions the player might take next. "
    "Phrase each as a first-person imperative the player could say verbatim "
    "(max 20 words). Offer different flavors (e.g. cautious vs. bold). Do "
    "not resolve the actions and do not narrate."
)

_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "suggestions": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 2,
            "maxItems": 2,
        }
    },
    "required": ["suggestions"],
    "additionalProperties": False,
}


class _SuggestionModel(BaseModel):
    suggestions: list[str]


def _transcript_tail(history: list[dict], *, turns: int = 6) -> str:
    tail = history[-turns:]
    return "\n".join(
        f"{'Player' if m['role'] == 'user' else 'Narrator'}: {str(m['content'])[:400]}"
        for m in tail
    )


def parse_suggestions(raw: str) -> list[str]:
    """Validate model output; returns exactly two cleaned actions."""
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{"):]
    model = _SuggestionModel.model_validate_json(text)
    actions = [s.strip()[:_MAX_ACTION_CHARS] for s in model.suggestions]
    actions = [a for a in actions if a]
    if len(actions) != 2:
        raise ValueError("expected exactly two non-empty suggestions")
    return actions


def suggest_actions(
    provider: Provider,
    history: list[dict],
    *,
    max_tokens: int = 220,
) -> list[str]:
    """Two suggested next actions, or [] on any failure (assist is optional)."""
    messages = [
        {"role": "system", "content": _SYSTEM},
        {"role": "user", "content": f"Story so far:\n{_transcript_tail(history)}"},
    ]
    last_raw = ""
    for _attempt in (1, 2):
        try:
            result = provider.chat(
                messages, max_tokens=max_tokens, temperature=0.7,
                response_format={"type": "json_schema", "json_schema": {
                    "name": "suggestions", "strict": True, "schema": _JSON_SCHEMA,
                }},
            )
            last_raw = result.text
            return parse_suggestions(last_raw)
        except (ValueError, ValidationError) as exc:
            _log.warning("suggestion output invalid: %s", str(exc)[:200])
            messages = [
                messages[0],
                {"role": "assistant", "content": last_raw[:300]},
                {"role": "user", "content": "Invalid. Reply with schema-valid JSON only."},
            ]
        except AIError as exc:
            _log.warning("suggestion call failed: %s", exc)
            return []
    return []
