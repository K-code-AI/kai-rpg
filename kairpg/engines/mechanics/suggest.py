"""Ask the model for state-change suggestions after a turn. Human still applies.

Same contract as memory extraction: strict json_schema request, Pydantic
validation, one retry with feedback, and NEVER auto-apply — every accepted
change becomes a `pending` row for the review dialog.
"""
from __future__ import annotations

from pydantic import ValidationError

from ...ai.provider import AIError, Provider
from ...logging_setup import get_logger
from .changes import (
    _JSON_SCHEMA as _SCHEMA,
)
from .changes import (
    _SYSTEM as _SYSTEM_HINT,
)
from .changes import Change, StateChangeError, StateChangeService, parse_changes
from .service import MechanicsError

_log = get_logger("engines.mechanics.suggest")


def _history_transcript(history: list[dict]) -> str:
    return "\n".join(
        f"{'Player' if m['role'] == 'user' else 'Narrator'}: {m['content'][:400]}"
        for m in history
    )


class StateChangeSuggester:
    def __init__(self, provider: Provider, changes: StateChangeService):
        self._provider = provider
        self._changes = changes

    def suggest(
        self,
        campaign_id: int,
        history: list[dict],
        cast_names: list[str],
        *,
        max_tokens: int = 600,
    ) -> list[Change]:
        messages = [
            {"role": "system", "content": _SYSTEM_HINT},
            {"role": "user", "content": (
                f"Cast: {', '.join(cast_names) or '(none)'}\n\n"
                f"Recent transcript:\n{_history_transcript(history)}"
            )},
        ]
        parsed: list[Change] | None = None
        last_error = "unknown"
        last_raw = ""
        for _attempt in (1, 2):
            try:
                result = self._provider.chat(
                    messages, max_tokens=max_tokens, temperature=0.0,
                    response_format={"type": "json_schema", "json_schema": {
                        "name": "state_changes", "strict": True, "schema": _SCHEMA,
                    }},
                )
                last_raw = result.text
                parsed = parse_changes(result.text)
                break
            except (ValueError, ValidationError) as exc:
                last_error = str(exc)[:250]
                _log.warning("state-change suggestion invalid: %s", last_error)
                messages = messages[:2] + [
                    {"role": "assistant", "content": last_raw[:400]},
                    {"role": "user", "content": "Invalid. Reply with schema-valid JSON only."},
                ]
            except AIError as exc:
                raise StateChangeError(f"model call failed: {exc}") from exc
        if parsed is None:
            raise StateChangeError(f"model returned invalid JSON twice: {last_error}")

        stored: list[Change] = []
        for change in parsed:
            self._changes.propose(campaign_id, change, source="suggestion")
            stored.append(change)
        return stored

    def suggest_and_apply(
        self,
        campaign_id: int,
        history: list[dict],
        cast_names: list[str],
        *,
        max_tokens: int = 600,
    ) -> list[Change]:
        """Autonomous mode ([mechanics] auto_apply): propose, then apply the
        rows just proposed — never ones queued earlier by hand. Every change
        still passes the same pure-Python validation as manual apply; the
        Undo button is the safety net."""
        before = max([row["id"] for row in self._changes.pending(campaign_id)]
                     or [0])
        suggested = self.suggest(campaign_id, history, cast_names,
                                 max_tokens=max_tokens)
        applied: list[Change] = []
        for row in self._changes.pending(campaign_id):
            if row["id"] <= before:
                continue
            try:
                applied.append(self._changes.apply_pending(row["id"]))
            except (StateChangeError, MechanicsError) as exc:
                _log.info("auto-apply skipped invalid change %s: %s",
                          row["id"], exc)
        return applied
