"""Memory service: the human canon, plus the AI suggestion queue.

Core rule: AI extraction only ever writes `pending` rows. A memory becomes
`accepted` (and thus recallable) only through an explicit human decision here.
"""
from __future__ import annotations

import sqlite3

from ...logging_setup import get_logger
from ...storage.repositories import MemoryRepository
from .model import KINDS, SOURCES, STATUSES, Memory

_log = get_logger("engines.memory")

MAX_CONTENT = 600


class MemoryError(ValueError):
    pass


class MemoryNotFound(MemoryError):
    pass


class MemoryService:
    def __init__(self, repo: MemoryRepository):
        self._repo = repo

    def add(
        self,
        campaign_id: int,
        content: str,
        *,
        character_id: int | None = None,
        kind: str = "fact",
        importance: int = 3,
        status: str = "accepted",
        source: str = "manual",
        source_turn_id: str | None = None,
    ) -> Memory:
        cleaned = content.strip()
        if not cleaned:
            raise MemoryError("memory content must not be empty")
        if len(cleaned) > MAX_CONTENT:
            raise MemoryError(f"memory content must be at most {MAX_CONTENT} characters")
        if kind not in KINDS:
            raise MemoryError(f"kind must be one of: {', '.join(KINDS)}")
        if status not in STATUSES:
            raise MemoryError(f"status must be one of: {', '.join(STATUSES)}")
        if source not in SOURCES:
            raise MemoryError(f"source must be one of: {', '.join(SOURCES)}")
        if not 1 <= importance <= 5:
            raise MemoryError("importance must be between 1 and 5")
        try:
            row = self._repo.add(
                campaign_id=campaign_id,
                character_id=character_id,
                kind=kind,
                content=cleaned,
                importance=importance,
                status=status,
                pinned=0,
                source=source,
                source_turn_id=source_turn_id,
            )
        except sqlite3.IntegrityError as exc:
            raise MemoryError(
                "the referenced campaign or character does not exist"
            ) from exc
        return Memory.from_row(row)

    def get(self, memory_id: int) -> Memory:
        row = self._repo.get(memory_id)
        if row is None:
            raise MemoryNotFound(f"memory {memory_id} does not exist")
        return Memory.from_row(row)

    def list(self, campaign_id: int, *, status: str | None = None,
             character_id: int | None = None) -> list[Memory]:
        return [
            Memory.from_row(r)
            for r in self._repo.list(campaign_id, status=status, character_id=character_id)
        ]

    def pending(self, campaign_id: int) -> list[Memory]:
        return self.list(campaign_id, status="pending")

    def resolve(self, memory_id: int, *, accept: bool) -> Memory:
        """The only path out of 'pending'. Human decision."""
        current = self.get(memory_id)
        if current.status != "pending":
            raise MemoryError("only pending suggestions can be accepted or rejected")
        self._repo.set_status(memory_id, "accepted" if accept else "rejected")
        return self.get(memory_id)

    def pin(self, memory_id: int, pinned: bool = True) -> Memory:
        if not self._repo.set_pinned(memory_id, pinned):
            raise MemoryNotFound(f"memory {memory_id} does not exist")
        return self.get(memory_id)

    def remove(self, memory_id: int) -> None:
        if not self._repo.delete(memory_id):
            raise MemoryNotFound(f"memory {memory_id} does not exist")

    def search(self, campaign_id: int, query: str, *, limit: int = 8,
               statuses: tuple[str, ...] = ("accepted",)) -> list[Memory]:
        return [
            Memory.from_row(r)
            for r in self._repo.search(campaign_id, query, statuses=statuses, limit=limit)
        ]
