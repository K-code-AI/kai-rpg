"""Suggested state changes: the model proposes, Python validates, human applies.

A suggestion is one JSON object per change. It is stored `pending` and only
mutates stats/inventory through `apply_pending`, which re-validates and routes
every mutation through MechanicsService. The model can never write stats or
inventory directly.
"""
from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from ...ai.provider import AIError, Provider
from ...logging_setup import get_logger
from ...storage.repositories import MechanicsRepository
from .service import MechanicsError, MechanicsService

_log = get_logger("engines.mechanics.changes")

OP_KINDS = ("stat_set", "stat_delta", "item_add", "item_remove", "item_quantity")


class StateChangeError(RuntimeError):
    pass


class Change(BaseModel):
    """One validated proposed mutation."""

    op: Literal["stat_set", "stat_delta", "item_add", "item_remove", "item_quantity"]
    target: str = Field(min_length=1, max_length=120)  # character name or item name
    key: str = ""          # stat key (stat ops)
    amount: int = 0        # value / delta / quantity

    def describe(self) -> str:
        if self.op == "stat_set":
            return f"set {self.target}.{self.key} = {self.amount}"
        if self.op == "stat_delta":
            return f"{self.target}.{self.key} {self.amount:+d}"
        if self.op == "item_add":
            return f"give {self.target} {self.amount or 1}× {self.key}"
        if self.op == "item_remove":
            return f"take {self.key} from {self.target}"
        return f"set {self.target}'s {self.key} quantity to {self.amount}"


class ChangeList(BaseModel):
    changes: list[Change] = Field(default_factory=list)


_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "changes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "op": {"type": "string", "enum": list(OP_KINDS)},
                    "target": {"type": "string"},
                    "key": {"type": "string"},
                    "amount": {"type": "integer"},
                },
                "required": ["op", "target", "key", "amount"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["changes"],
    "additionalProperties": False,
}

_SYSTEM = (
    "You propose mechanical state changes implied by a roleplay turn: stat "
    "changes (stat_set to an absolute 1-20, stat_delta by a signed amount) and "
    "inventory (item_add, item_remove, item_quantity to an absolute count). "
    "'target' is an exact cast member name; 'key' is a lowercase stat key or "
    "item name; 'amount' is 0 when unused. Only propose changes clearly "
    "implied by the fiction; return an empty list if none. JSON only."
)


def parse_changes(text: str) -> list[Change]:
    raw = text.strip()
    if not raw.startswith("{"):
        start, end = raw.find("{"), raw.rfind("}")
        if start == -1 or end <= start:
            raise ValueError("no JSON object in reply")
        raw = raw[start : end + 1]
    return ChangeList.model_validate_json(raw).changes


class StateChangeService:
    def __init__(self, repo: MechanicsRepository, mechanics: MechanicsService,
                 resolve_character):
        self._repo = repo
        self._mechanics = mechanics
        # resolve_character(campaign_id, name) -> character_id | None
        self._resolve_character = resolve_character

    def propose(self, campaign_id: int, change: Change, *, source: str = "manual") -> dict:
        row = self._repo.add_state_change(campaign_id, change.model_dump_json(), source)
        _log.info("pending state change recorded: %s", change.describe())
        return row

    def pending(self, campaign_id: int) -> list[dict]:
        return self._repo.list_state_changes(campaign_id, "pending")

    def reject(self, change_id: int) -> None:
        if not self._repo.resolve_state_change(change_id, "rejected"):
            raise StateChangeError("that suggestion is not pending")

    def apply_pending(self, change_id: int) -> Change:
        """Re-validate then mutate through MechanicsService only."""
        row = self._repo.get_state_change(change_id)
        if row is None or row["status"] != "pending":
            raise StateChangeError("that suggestion is not pending")
        change = Change.model_validate_json(row["payload"])
        self._apply(int(row["campaign_id"]), change)
        self._repo.resolve_state_change(change_id, "applied")
        _log.info("applied state change #%d: %s", change_id, change.describe())
        return change

    def _apply(self, campaign_id: int, change: Change) -> None:
        character_id = self._resolve_character(campaign_id, change.target)
        if change.op in ("stat_set", "stat_delta") and character_id is None:
            raise MechanicsError(f"no cast member named {change.target!r}")
        if change.op == "stat_set":
            self._mechanics.set_stat(character_id, change.key, change.amount)
        elif change.op == "stat_delta":
            self._mechanics.adjust_stat(character_id, change.key, change.amount)
        elif change.op == "item_add":
            self._mechanics.add_item(campaign_id, change.key,
                                     character_id=character_id,
                                     quantity=change.amount or 1)
        elif change.op == "item_remove":
            item = self._find(campaign_id, character_id, change.key)
            if item is None:
                raise MechanicsError(f"{change.target} has no {change.key!r}")
            self._mechanics.remove_item(item["id"])
        elif change.op == "item_quantity":
            item = self._find(campaign_id, character_id, change.key)
            if item is None:
                raise MechanicsError(f"{change.target} has no {change.key!r}")
            self._mechanics.change_quantity(
                item["id"], change.amount - int(item["quantity"]))

    def _find(self, campaign_id: int, character_id: int | None, name: str) -> dict | None:
        return self._mechanics.find_item(campaign_id, name, character_id=character_id)
