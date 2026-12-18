"""Character domain model."""
from __future__ import annotations

from dataclasses import dataclass, field

ROLES = ("player", "npc", "companion")


@dataclass(frozen=True)
class Character:
    id: int
    name: str
    role: str = "npc"
    appearance: str = ""
    personality: str = ""
    background: str = ""
    motivations: str = ""
    fears: str = ""
    goals: str = ""
    speech: str = ""
    emotional_state: str = ""
    portrait: str = ""  # original PNG bytes, base64; "" = no portrait
    created_at: str = ""
    updated_at: str = ""

    @classmethod
    def from_row(cls, row: dict) -> "Character":
        return cls(
            id=int(row["id"]),
            name=str(row["name"]),
            role=str(row["role"]),
            appearance=str(row["appearance"]),
            personality=str(row["personality"]),
            background=str(row["background"]),
            motivations=str(row["motivations"]),
            fears=str(row["fears"]),
            goals=str(row["goals"]),
            speech=str(row["speech"]),
            emotional_state=str(row["emotional_state"]),
            portrait=str(row.get("portrait", "") or ""),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )


@dataclass(frozen=True)
class KnowledgeFact:
    id: int
    character_id: int
    fact: str
    source: str = "manual"
    learned_at: str = ""

    @classmethod
    def from_row(cls, row: dict) -> "KnowledgeFact":
        return cls(
            id=int(row["id"]),
            character_id=int(row["character_id"]),
            fact=str(row["fact"]),
            source=str(row["source"]),
            learned_at=str(row["learned_at"]),
        )
