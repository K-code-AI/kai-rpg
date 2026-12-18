"""Character service: creation, editing, knowledge, and campaign cast.

Knowledge is strictly per-character: `knowledge_for` returns only the facts of
the given character, so one character's secrets can never leak into another's
persona. The story prompt uses `persona_block` which embeds only that
character's own knowledge.
"""
from __future__ import annotations

import sqlite3

from ...logging_setup import get_logger
from ...storage.repositories import CharacterRepository, RepositoryError
from .model import ROLES, Character, KnowledgeFact

_log = get_logger("engines.character")

MAX_NAME = 80
MAX_PERSONA_FIELD = 4000


class CharacterError(ValueError):
    pass


class InvalidCharacterName(CharacterError):
    pass


class InvalidRole(CharacterError):
    pass


class DuplicateCharacterName(CharacterError):
    pass


class CharacterNotFound(CharacterError):
    pass


def validate_name(name: str) -> str:
    cleaned = name.strip()
    if not cleaned:
        raise InvalidCharacterName("character name must not be empty")
    if len(cleaned) > MAX_NAME:
        raise InvalidCharacterName(f"character name must be at most {MAX_NAME} characters")
    if any(ord(ch) < 32 for ch in cleaned):
        raise InvalidCharacterName("character name must not contain control characters")
    return cleaned


def validate_role(role: str) -> str:
    cleaned = role.strip().lower()
    if cleaned not in ROLES:
        raise InvalidRole(f"role must be one of: {', '.join(ROLES)}")
    return cleaned


class CharacterService:
    def __init__(self, repo: CharacterRepository):
        self._repo = repo

    # ---- characters -------------------------------------------------------

    def create(self, name: str, role: str = "npc", **fields: str) -> Character:
        cleaned = validate_name(name)
        role_clean = validate_role(role)
        payload = {key: str(fields.get(key, "")).strip() for key in (
            "appearance", "personality", "background", "motivations",
            "fears", "goals", "speech", "emotional_state", "portrait",
        )}
        try:
            row = self._repo.create(name=cleaned, role=role_clean, **payload)
        except sqlite3.IntegrityError as exc:
            raise DuplicateCharacterName(
                f"a character named {cleaned!r} already exists"
            ) from exc
        return Character.from_row(row)

    def get(self, character_id: int) -> Character:
        row = self._repo.get(character_id)
        if row is None:
            raise CharacterNotFound(f"character {character_id} does not exist")
        return Character.from_row(row)

    def list(self) -> list[Character]:
        return [Character.from_row(r) for r in self._repo.list()]

    def update(self, character_id: int, *, name: str | None = None, **fields: str) -> Character:
        existing = self.get(character_id)
        merged = {
            key: str(fields[key]).strip() if key in fields else getattr(existing, key)
            for key in ("appearance", "personality", "background", "motivations",
                        "fears", "goals", "speech", "emotional_state", "portrait")
        }
        role_clean = validate_role(fields["role"]) if "role" in fields else existing.role
        try:
            self._repo.update(character_id, role=role_clean, **merged)
            if name is not None and name.strip() != existing.name:
                self._repo.rename(character_id, validate_name(name))
        except sqlite3.IntegrityError as exc:
            raise DuplicateCharacterName(f"a character named {name!r} already exists") from exc
        except RepositoryError as exc:
            raise CharacterNotFound(str(exc)) from exc
        return self.get(character_id)

    def delete(self, character_id: int) -> None:
        if not self._repo.delete(character_id):
            raise CharacterNotFound(f"character {character_id} does not exist")

    # ---- knowledge --------------------------------------------------------

    def add_knowledge(self, character_id: int, fact: str, source: str = "manual") -> KnowledgeFact:
        self.get(character_id)  # existence check
        cleaned = fact.strip()
        if not cleaned:
            raise CharacterError("knowledge fact must not be empty")
        try:
            row = self._repo.add_knowledge(character_id, cleaned, source)
        except sqlite3.IntegrityError:
            # duplicate fact for this character is idempotent: return existing
            existing = [k for k in self.knowledge_for(character_id) if k.fact == cleaned]
            return existing[0]
        return KnowledgeFact.from_row(row)

    def knowledge_for(self, character_id: int) -> list[KnowledgeFact]:
        """ONLY this character's facts — the isolation guarantee."""
        return [KnowledgeFact.from_row(r) for r in self._repo.list_knowledge(character_id)]

    def remove_knowledge(self, knowledge_id: int) -> bool:
        return self._repo.remove_knowledge(knowledge_id)

    # ---- campaign cast ----------------------------------------------------

    def add_to_campaign(self, campaign_id: int, character_id: int) -> None:
        self.get(character_id)
        self._repo.add_to_campaign(campaign_id, character_id)

    def remove_from_campaign(self, campaign_id: int, character_id: int) -> None:
        if not self._repo.remove_from_campaign(campaign_id, character_id):
            raise CharacterError("that character is not in this campaign")

    def cast_for(self, campaign_id: int) -> list[Character]:
        return [Character.from_row(r) for r in self._repo.list_campaign_cast(campaign_id)]
