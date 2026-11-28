"""World service: authored worlds and lore entries, with validation."""
from __future__ import annotations

import sqlite3

from ...logging_setup import get_logger
from ...storage.repositories import RepositoryError, WorldRepository
from .model import ENTRY_KINDS, World, WorldEntry

_log = get_logger("engines.world")

MAX_NAME = 120
MAX_SUMMARY = 500
MAX_DETAILS = 4000


class WorldError(ValueError):
    pass


class InvalidWorldName(WorldError):
    pass


class InvalidEntryKind(WorldError):
    pass


class DuplicateWorldName(WorldError):
    pass


class DuplicateEntryName(WorldError):
    pass


class WorldNotFound(WorldError):
    pass


class EntryNotFound(WorldError):
    pass


def _clean(text: str, limit: int, label: str) -> str:
    cleaned = text.strip()
    if len(cleaned) > limit:
        raise WorldError(f"{label} must be at most {limit} characters")
    return cleaned


def validate_world_name(name: str) -> str:
    cleaned = name.strip()
    if not cleaned:
        raise InvalidWorldName("world name must not be empty")
    if len(cleaned) > MAX_NAME:
        raise InvalidWorldName(f"world name must be at most {MAX_NAME} characters")
    if any(ord(ch) < 32 for ch in cleaned):
        raise InvalidWorldName("world name must not contain control characters")
    return cleaned


def validate_entry_kind(kind: str) -> str:
    cleaned = kind.strip().lower()
    if cleaned not in ENTRY_KINDS:
        raise InvalidEntryKind(f"kind must be one of: {', '.join(ENTRY_KINDS)}")
    return cleaned


class WorldService:
    def __init__(self, repo: WorldRepository):
        self._repo = repo

    # ---- worlds -------------------------------------------------------------

    def create(self, name: str, genre: str = "", tone: str = "",
               description: str = "") -> World:
        cleaned = validate_world_name(name)
        try:
            row = self._repo.create_world(
                cleaned, _clean(genre, MAX_NAME, "genre"),
                _clean(tone, MAX_NAME, "tone"), _clean(description, MAX_DETAILS, "description"),
            )
        except sqlite3.IntegrityError as exc:
            raise DuplicateWorldName(f"a world named {cleaned!r} already exists") from exc
        return World.from_row(row)

    def get(self, world_id: int) -> World:
        row = self._repo.get_world(world_id)
        if row is None:
            raise WorldNotFound(f"world {world_id} does not exist")
        return World.from_row(row)

    def list(self) -> list[World]:
        return [World.from_row(r) for r in self._repo.list_worlds()]

    def update(self, world_id: int, *, name: str | None = None, genre: str | None = None,
               tone: str | None = None, description: str | None = None) -> World:
        existing = self.get(world_id)
        fields = {
            "name": validate_world_name(name) if name is not None else existing.name,
            "genre": _clean(genre, MAX_NAME, "genre") if genre is not None else existing.genre,
            "tone": _clean(tone, MAX_NAME, "tone") if tone is not None else existing.tone,
            "description": (
                _clean(description, MAX_DETAILS, "description")
                if description is not None else existing.description
            ),
        }
        try:
            self._repo.update_world(world_id, **fields)
        except sqlite3.IntegrityError as exc:
            raise DuplicateWorldName(f"a world named {fields['name']!r} already exists") from exc
        except RepositoryError as exc:
            raise WorldNotFound(str(exc)) from exc
        return self.get(world_id)

    def delete(self, world_id: int) -> None:
        if not self._repo.delete_world(world_id):
            raise WorldNotFound(f"world {world_id} does not exist")

    # ---- entries --------------------------------------------------------------

    def add_entry(self, world_id: int, kind: str, name: str, summary: str = "",
                  details: str = "") -> WorldEntry:
        self.get(world_id)
        kind_clean = validate_entry_kind(kind)
        name_clean = name.strip()
        if not name_clean:
            raise WorldError("entry name must not be empty")
        if len(name_clean) > MAX_NAME:
            raise WorldError(f"entry name must be at most {MAX_NAME} characters")
        try:
            row = self._repo.add_entry(
                world_id, kind_clean, name_clean,
                _clean(summary, MAX_SUMMARY, "summary"),
                _clean(details, MAX_DETAILS, "details"),
            )
        except sqlite3.IntegrityError as exc:
            raise DuplicateEntryName(
                f"an entry named {name_clean!r} already exists in this world"
            ) from exc
        return WorldEntry.from_row(row)

    def get_entry(self, entry_id: int) -> WorldEntry:
        row = self._repo.get_entry(entry_id)
        if row is None:
            raise EntryNotFound(f"world entry {entry_id} does not exist")
        return WorldEntry.from_row(row)

    def list_entries(self, world_id: int, kind: str | None = None) -> list[WorldEntry]:
        self.get(world_id)
        return [WorldEntry.from_row(r) for r in self._repo.list_entries(world_id, kind)]

    def update_entry(self, entry_id: int, *, kind: str | None = None, name: str | None = None,
                     summary: str | None = None, details: str | None = None) -> WorldEntry:
        existing = self.get_entry(entry_id)
        fields = {
            "kind": validate_entry_kind(kind) if kind is not None else existing.kind,
            "name": (name.strip() or existing.name) if name is not None else existing.name,
            "summary": (
                _clean(summary, MAX_SUMMARY, "summary") if summary is not None else existing.summary
            ),
            "details": (
                _clean(details, MAX_DETAILS, "details") if details is not None else existing.details
            ),
        }
        try:
            self._repo.update_entry(entry_id, **fields)
        except sqlite3.IntegrityError as exc:
            raise DuplicateEntryName("that name is already used in this world") from exc
        except RepositoryError as exc:
            raise EntryNotFound(str(exc)) from exc
        return self.get_entry(entry_id)

    def delete_entry(self, entry_id: int) -> None:
        if not self._repo.delete_entry(entry_id):
            raise EntryNotFound(f"world entry {entry_id} does not exist")

    def search_entries(self, world_id: int, query: str, *, limit: int = 8) -> list[WorldEntry]:
        return [
            WorldEntry.from_row(r)
            for r in self._repo.search_entries(world_id, query, limit=limit)
        ]
