"""Campaign service: creation, listing, renaming, deletion — with validation.

A campaign in Phase 1 is a persistent, reopenable container. Story content,
characters, worlds and turns arrive in later phases; they will attach to a
campaign through foreign keys, so the id contract here is stable.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from ..engines.narrative.styles import DEFAULT_STYLE_ID, STYLES
from ..storage.repositories import CampaignRepository, RepositoryError

MAX_NAME_LENGTH = 120


class CampaignError(ValueError):
    pass


class InvalidCampaignName(CampaignError):
    pass


class DuplicateCampaignName(CampaignError):
    pass


class CampaignNotFound(CampaignError):
    pass


@dataclass(frozen=True)
class Campaign:
    id: int
    name: str
    description: str
    created_at: str
    updated_at: str
    world_id: int | None = None
    style: str = "novel"

    @classmethod
    def from_row(cls, row: dict) -> "Campaign":
        world_id = row.get("world_id")
        return cls(
            id=int(row["id"]),
            name=str(row["name"]),
            description=str(row["description"]),
            style=str(row.get("style") or "novel"),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            world_id=int(world_id) if world_id is not None else None,
        )


def validate_name(name: str) -> str:
    cleaned = name.strip()
    if not cleaned:
        raise InvalidCampaignName("campaign name must not be empty")
    if len(cleaned) > MAX_NAME_LENGTH:
        raise InvalidCampaignName(
            f"campaign name must be at most {MAX_NAME_LENGTH} characters"
        )
    if any(ord(ch) < 32 for ch in cleaned):
        raise InvalidCampaignName("campaign name must not contain control characters")
    return cleaned


class CampaignService:
    def __init__(self, repo: CampaignRepository):
        self._repo = repo

    @classmethod
    def from_connection(cls, conn: sqlite3.Connection) -> "CampaignService":
        return cls(CampaignRepository(conn))

    def create(self, name: str, description: str = "",
               style: str | None = None) -> Campaign:
        cleaned = validate_name(name)
        style_id = style or DEFAULT_STYLE_ID
        if style_id not in STYLES:
            raise CampaignError(f"unknown narrative style {style_id!r}")
        try:
            return Campaign.from_row(
                self._repo.create(cleaned, description.strip(), style_id))
        except sqlite3.IntegrityError as exc:
            raise DuplicateCampaignName(f"a campaign named {cleaned!r} already exists") from exc

    def list(self) -> list[Campaign]:
        return [Campaign.from_row(row) for row in self._repo.list()]

    def get(self, campaign_id: int) -> Campaign:
        row = self._repo.get(campaign_id)
        if row is None:
            raise CampaignNotFound(f"campaign {campaign_id} does not exist")
        return Campaign.from_row(row)

    def rename(self, campaign_id: int, name: str) -> Campaign:
        cleaned = validate_name(name)
        try:
            self._repo.rename(campaign_id, cleaned)
        except sqlite3.IntegrityError as exc:
            raise DuplicateCampaignName(f"a campaign named {cleaned!r} already exists") from exc
        except RepositoryError as exc:
            raise CampaignNotFound(str(exc)) from exc
        return self.get(campaign_id)

    def set_description(self, campaign_id: int, description: str) -> Campaign:
        try:
            self._repo.set_description(campaign_id, description.strip())
        except RepositoryError as exc:
            raise CampaignNotFound(str(exc)) from exc
        return self.get(campaign_id)

    def assign_world(self, campaign_id: int, world_id: int | None) -> Campaign:
        """Attach a world to the campaign (None clears it). The FK guarantees
        the world exists; deleting the world later nulls this back out."""
        try:
            self._repo.set_world(campaign_id, world_id)
        except sqlite3.IntegrityError as exc:
            raise CampaignError(f"world {world_id} does not exist") from exc
        except RepositoryError as exc:
            raise CampaignNotFound(str(exc)) from exc
        return self.get(campaign_id)

    def delete(self, campaign_id: int) -> None:
        if not self._repo.delete(campaign_id):
            raise CampaignNotFound(f"campaign {campaign_id} does not exist")
