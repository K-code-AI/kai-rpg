"""Repositories: the only code that writes SQL.

Repositories return plain dicts (persistence rows); mapping to domain models
happens in the service layer, keeping `storage` free of imports from `core`.
"""
from __future__ import annotations

import sqlite3
from typing import Any

from .db import transaction


class RepositoryError(RuntimeError):
    pass


class CampaignRepository:
    """Persistence for campaigns. Names are UNIQUE; collisions raise
    sqlite3.IntegrityError which the service layer converts to a domain error."""

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return dict(row)

    def create(self, name: str, description: str = "") -> dict[str, Any]:
        with transaction(self._conn):
            cur = self._conn.execute(
                "INSERT INTO campaign (name, description) VALUES (?, ?)",
                (name, description),
            )
        campaign = self.get(int(cur.lastrowid))
        assert campaign is not None  # just inserted
        return campaign

    def get(self, campaign_id: int) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM campaign WHERE id = ?", (campaign_id,)
        ).fetchone()
        return self._row_to_dict(row) if row else None

    def list(self) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM campaign ORDER BY updated_at DESC, id DESC"
        ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def rename(self, campaign_id: int, name: str) -> None:
        with transaction(self._conn):
            cur = self._conn.execute(
                "UPDATE campaign SET name = ?, "
                "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = ?",
                (name, campaign_id),
            )
        if cur.rowcount == 0:
            raise RepositoryError(f"campaign {campaign_id} does not exist")

    def set_description(self, campaign_id: int, description: str) -> None:
        with transaction(self._conn):
            cur = self._conn.execute(
                "UPDATE campaign SET description = ?, "
                "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = ?",
                (description, campaign_id),
            )
        if cur.rowcount == 0:
            raise RepositoryError(f"campaign {campaign_id} does not exist")

    def touch(self, campaign_id: int) -> None:
        with transaction(self._conn):
            self._conn.execute(
                "UPDATE campaign SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                "WHERE id = ?",
                (campaign_id,),
            )

    def delete(self, campaign_id: int) -> bool:
        with transaction(self._conn):
            cur = self._conn.execute("DELETE FROM campaign WHERE id = ?", (campaign_id,))
        return cur.rowcount > 0
