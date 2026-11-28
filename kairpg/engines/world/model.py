"""World domain model."""
from __future__ import annotations

from dataclasses import dataclass

ENTRY_KINDS = ("location", "item", "faction", "concept", "lore")


@dataclass(frozen=True)
class World:
    id: int
    name: str
    genre: str = ""
    tone: str = ""
    description: str = ""
    created_at: str = ""
    updated_at: str = ""

    @classmethod
    def from_row(cls, row: dict) -> "World":
        return cls(
            id=int(row["id"]),
            name=str(row["name"]),
            genre=str(row["genre"]),
            tone=str(row["tone"]),
            description=str(row["description"]),
            created_at=str(row.get("created_at", "")),
            updated_at=str(row.get("updated_at", "")),
        )


@dataclass(frozen=True)
class WorldEntry:
    id: int
    world_id: int
    kind: str
    name: str
    summary: str = ""
    details: str = ""
    created_at: str = ""
    updated_at: str = ""

    @classmethod
    def from_row(cls, row: dict) -> "WorldEntry":
        return cls(
            id=int(row["id"]),
            world_id=int(row["world_id"]),
            kind=str(row["kind"]),
            name=str(row["name"]),
            summary=str(row["summary"]),
            details=str(row["details"]),
            created_at=str(row.get("created_at", "")),
            updated_at=str(row.get("updated_at", "")),
        )
