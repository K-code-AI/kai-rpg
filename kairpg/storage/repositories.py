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


class ConversationRepository:
    """Conversations and their messages. `updated_at` is bumped explicitly on
    every content write so callers can order/reload deterministically."""

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def get_or_create(self, campaign_id: int, title: str = "Main story") -> dict[str, Any]:
        row = self._conn.execute(
            "SELECT * FROM conversation WHERE campaign_id = ? ORDER BY id LIMIT 1",
            (campaign_id,),
        ).fetchone()
        if row:
            return dict(row)
        with transaction(self._conn):
            cur = self._conn.execute(
                "INSERT INTO conversation (campaign_id, title) VALUES (?, ?)",
                (campaign_id, title),
            )
        created = self._conn.execute(
            "SELECT * FROM conversation WHERE id = ?", (int(cur.lastrowid),)
        ).fetchone()
        return dict(created)

    def get(self, conversation_id: int) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM conversation WHERE id = ?", (conversation_id,)
        ).fetchone()
        return dict(row) if row else None

    def has_turn(self, turn_id: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM message WHERE turn_id = ? AND role = 'assistant'", (turn_id,)
        ).fetchone()
        return row is not None

    def commit_turn(
        self,
        conversation_id: int,
        turn_id: str,
        user_text: str,
        assistant_text: str,
        style: str | None,
    ) -> tuple[int, int]:
        """Insert the player message and the assistant reply atomically.

        Raises sqlite3.IntegrityError if an assistant message for this turn
        already exists (the retry guard)."""
        with transaction(self._conn):
            cur = self._conn.execute(
                "INSERT INTO message (conversation_id, turn_id, role, content, style) "
                "VALUES (?, ?, 'user', ?, NULL)",
                (conversation_id, turn_id, user_text),
            )
            user_id = int(cur.lastrowid)
            cur = self._conn.execute(
                "INSERT INTO message (conversation_id, turn_id, role, content, style) "
                "VALUES (?, ?, 'assistant', ?, ?)",
                (conversation_id, turn_id, assistant_text, style),
            )
            assistant_id = int(cur.lastrowid)
            self._conn.execute(
                "UPDATE conversation SET updated_at = "
                "strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = ?",
                (conversation_id,),
            )
        return user_id, assistant_id

    def history(self, conversation_id: int) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT id, turn_id, role, content, style, created_at FROM message "
            "WHERE conversation_id = ? ORDER BY id",
            (conversation_id,),
        ).fetchall()
        return [dict(r) for r in rows]
