"""Memory domain model."""
from __future__ import annotations

from dataclasses import dataclass

KINDS = ("fact", "event", "summary")
STATUSES = ("pending", "accepted", "rejected")
SOURCES = ("manual", "extraction", "summary", "simulation")


@dataclass(frozen=True)
class Memory:
    id: int
    campaign_id: int
    character_id: int | None
    kind: str
    content: str
    importance: int
    status: str
    pinned: bool
    source: str
    source_turn_id: str | None
    created_at: str = ""
    updated_at: str = ""

    @classmethod
    def from_row(cls, row: dict) -> "Memory":
        character_id = row["character_id"]
        return cls(
            id=int(row["id"]),
            campaign_id=int(row["campaign_id"]),
            character_id=int(character_id) if character_id is not None else None,
            kind=str(row["kind"]),
            content=str(row["content"]),
            importance=int(row["importance"]),
            status=str(row["status"]),
            pinned=bool(row["pinned"]),
            source=str(row["source"]),
            source_turn_id=(
                str(row["source_turn_id"]) if row.get("source_turn_id") else None
            ),
            created_at=str(row.get("created_at", "")),
            updated_at=str(row.get("updated_at", "")),
        )
