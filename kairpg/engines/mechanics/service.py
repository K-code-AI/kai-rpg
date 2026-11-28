"""Mechanics services.

Division of labour (the project's core rule):
- DiceService: rolls via the pure parser and logs them. Python owns the math.
- MechanicsService: stat + inventory reads/writes with validation.
- StateChangeService: AI suggestions land as `pending` and are applied ONLY
  through here (which delegates to MechanicsService) after a human accepts.
  Nothing here is ever called implicitly by a story turn.
"""
from __future__ import annotations

import json
import random

from ...logging_setup import get_logger
from ...storage.repositories import MechanicsRepository
from .dice import DiceRoll, roll as _roll

_log = get_logger("engines.mechanics")

STAT_KEY_MIN, STAT_KEY_MAX = 1, 24
STAT_MIN, STAT_MAX = 1, 20


class MechanicsError(ValueError):
    pass


class InvalidStatKey(MechanicsError):
    pass


class InvalidStatValue(MechanicsError):
    pass


class InvalidItem(MechanicsError):
    pass


class DuplicateItem(MechanicsError):
    pass


class StateChangeNotFound(MechanicsError):
    pass


def validate_stat_key(key: str) -> str:
    cleaned = key.strip().lower()
    if not (STAT_KEY_MIN <= len(cleaned) <= STAT_KEY_MAX):
        raise InvalidStatKey(f"stat key must be {STAT_KEY_MIN}..{STAT_KEY_MAX} characters")
    if not all(ch.isalnum() or ch == "_" for ch in cleaned):
        raise InvalidStatKey("stat key may contain only letters, digits and underscore")
    if cleaned[0].isdigit():
        raise InvalidStatKey("stat key must not start with a digit")
    return cleaned


class DiceService:
    def __init__(self, repo: MechanicsRepository):
        self._repo = repo

    def roll(self, campaign_id: int, expression: str, *, reason: str = "",
             turn_id: str | None = None,
             rng: random.Random | None = None) -> DiceRoll:
        result = _roll(expression, rng)
        self._repo.log_roll(
            campaign_id, turn_id, result.expression,
            json.dumps(list(result.rolls)), json.dumps(list(result.kept)),
            result.modifier, result.total, reason.strip(),
        )
        _log.info("rolled %s -> %d", result.expression, result.total)
        return result

    def history(self, campaign_id: int, limit: int = 20) -> list[dict]:
        return self._repo.roll_history(campaign_id, limit)


class MechanicsService:
    def __init__(self, repo: MechanicsRepository):
        self._repo = repo

    # ---- stats ------------------------------------------------------------------

    def set_stat(self, character_id: int, key: str, value: int) -> None:
        cleaned = validate_stat_key(key)
        if not isinstance(value, int) or not STAT_MIN <= value <= STAT_MAX:
            raise InvalidStatValue(f"{cleaned} must be between {STAT_MIN} and {STAT_MAX}")
        self._repo.set_stat(character_id, cleaned, int(value))

    def adjust_stat(self, character_id: int, key: str, delta: int) -> int:
        cleaned = validate_stat_key(key)
        current = self._repo.get_stat(character_id, cleaned)
        base = int(current["value"]) if current else 0
        target = base + int(delta)
        if not STAT_MIN <= target <= STAT_MAX:
            raise InvalidStatValue(
                f"{cleaned} would become {target}, outside {STAT_MIN}..{STAT_MAX}"
            )
        self._repo.set_stat(character_id, cleaned, target)
        return target

    def stats(self, character_id: int) -> dict[str, int]:
        return {r["stat_key"]: int(r["value"]) for r in self._repo.get_stats(character_id)}

    def remove_stat(self, character_id: int, key: str) -> bool:
        return self._repo.remove_stat(character_id, validate_stat_key(key))

    # ---- inventory ----------------------------------------------------------------

    def add_item(self, campaign_id: int, name: str, *, character_id: int | None = None,
                 description: str = "", quantity: int = 1) -> dict:
        cleaned = name.strip()
        if not cleaned:
            raise InvalidItem("item name must not be empty")
        if not isinstance(quantity, int) or quantity < 1:
            raise InvalidItem("quantity must be a positive integer")
        if self._repo.find_item(campaign_id, character_id, cleaned):
            raise DuplicateItem(
                f"{cleaned!r} already exists for "
                f"{'this character' if character_id else 'this campaign'}"
            )
        return self._repo.add_item(campaign_id, character_id, cleaned,
                                   description.strip(), int(quantity))

    def items(self, campaign_id: int, character_id: int | None = None) -> list[dict]:
        return self._repo.list_items(campaign_id, character_id)

    def find_item(self, campaign_id: int, name: str, *,
                  character_id: int | None = None) -> dict | None:
        return self._repo.find_item(campaign_id, character_id, name)

    def change_quantity(self, item_id: int, delta: int) -> dict:
        item = self._repo.get_item(item_id)
        if item is None:
            raise InvalidItem(f"item {item_id} does not exist")
        target = int(item["quantity"]) + int(delta)
        if target < 1:
            self._repo.delete_item(item_id)
            return {"id": item_id, "deleted": True}
        self._repo.set_quantity(item_id, target)
        return self._repo.get_item(item_id)  # type: ignore[return-value]

    def remove_item(self, item_id: int) -> bool:
        return self._repo.delete_item(item_id)
