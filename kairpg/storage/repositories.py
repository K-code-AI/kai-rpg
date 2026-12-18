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

    def create(self, name: str, description: str = "",
               style: str = "novel") -> dict[str, Any]:
        with transaction(self._conn):
            cur = self._conn.execute(
                "INSERT INTO campaign (name, description, style) VALUES (?, ?, ?)",
                (name, description, style),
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

    def set_world(self, campaign_id: int, world_id: int | None) -> None:
        with transaction(self._conn):
            cur = self._conn.execute(
                "UPDATE campaign SET world_id = ?, "
                "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = ?",
                (world_id, campaign_id),
            )
        if cur.rowcount == 0:
            raise RepositoryError(f"campaign {campaign_id} does not exist")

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

    def commit_opening(self, conversation_id: int, assistant_text: str,
                       style: str | None) -> int:
        """Assistant-only first message (no player line); turn_id stays NULL,
        so the assistant-turn idempotency index does not apply."""
        with transaction(self._conn):
            cur = self._conn.execute(
                "INSERT INTO message (conversation_id, role, content, style) "
                "VALUES (?, 'assistant', ?, ?)",
                (conversation_id, assistant_text, style),
            )
        return int(cur.lastrowid)

    def has_messages(self, campaign_id: int) -> bool:
        row = self._conn.execute(
            "SELECT EXISTS (SELECT 1 FROM message m "
            "JOIN conversation c ON c.id = m.conversation_id "
            "WHERE c.campaign_id = ?) AS any",
            (campaign_id,),
        ).fetchone()
        return bool(row["any"])


_CHARACTER_FIELDS = (
    "name", "role", "appearance", "personality", "background", "motivations",
    "fears", "goals", "speech", "emotional_state", "portrait",
)

_CHARACTER_UPDATE = (
    "role", "appearance", "personality", "background", "motivations",
    "fears", "goals", "speech", "emotional_state", "portrait",
)

class CharacterRepository:
    """Characters, their per-character knowledge, and campaign cast links."""

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    # ---- characters -------------------------------------------------------

    def create(self, **fields: Any) -> dict[str, Any]:
        cols = ", ".join(_CHARACTER_FIELDS)
        marks = ", ".join("?" for _ in _CHARACTER_FIELDS)
        with transaction(self._conn):
            cur = self._conn.execute(
                f"INSERT INTO character ({cols}) VALUES ({marks})",
                tuple(fields[name] for name in _CHARACTER_FIELDS),
            )
        return self.get(int(cur.lastrowid))  # type: ignore[return-value]

    def get(self, character_id: int) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM character WHERE id = ?", (character_id,)
        ).fetchone()
        return dict(row) if row else None

    def list(self) -> list[dict[str, Any]]:
        rows = self._conn.execute("SELECT * FROM character ORDER BY name COLLATE NOCASE").fetchall()
        return [dict(r) for r in rows]

    def update(self, character_id: int, **fields: Any) -> None:
        sets = ", ".join(f"{k} = ?" for k in _CHARACTER_UPDATE)
        values = [fields[k] for k in _CHARACTER_UPDATE]
        values.append(character_id)
        with transaction(self._conn):
            cur = self._conn.execute(
                f"UPDATE character SET {sets}, "
                "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = ?",
                values,
            )
        if cur.rowcount == 0:
            raise RepositoryError(f"character {character_id} does not exist")

    def rename(self, character_id: int, name: str) -> None:
        with transaction(self._conn):
            cur = self._conn.execute(
                "UPDATE character SET name = ?, "
                "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = ?",
                (name, character_id),
            )
        if cur.rowcount == 0:
            raise RepositoryError(f"character {character_id} does not exist")

    def delete(self, character_id: int) -> bool:
        with transaction(self._conn):
            cur = self._conn.execute("DELETE FROM character WHERE id = ?", (character_id,))
        return cur.rowcount > 0

    # ---- knowledge --------------------------------------------------------

    def add_knowledge(self, character_id: int, fact: str, source: str) -> dict[str, Any]:
        with transaction(self._conn):
            cur = self._conn.execute(
                "INSERT INTO character_knowledge (character_id, fact, source) "
                "VALUES (?, ?, ?)",
                (character_id, fact, source),
            )
        row = self._conn.execute(
            "SELECT * FROM character_knowledge WHERE id = ?", (int(cur.lastrowid),)
        ).fetchone()
        return dict(row)

    def list_knowledge(self, character_id: int) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM character_knowledge WHERE character_id = ? "
            "ORDER BY learned_at, id",
            (character_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def remove_knowledge(self, knowledge_id: int) -> bool:
        with transaction(self._conn):
            cur = self._conn.execute(
                "DELETE FROM character_knowledge WHERE id = ?", (knowledge_id,)
            )
        return cur.rowcount > 0

    # ---- campaign cast ----------------------------------------------------

    def add_to_campaign(self, campaign_id: int, character_id: int) -> None:
        with transaction(self._conn):
            self._conn.execute(
                "INSERT OR IGNORE INTO campaign_character (campaign_id, character_id) "
                "VALUES (?, ?)",
                (campaign_id, character_id),
            )

    def remove_from_campaign(self, campaign_id: int, character_id: int) -> bool:
        with transaction(self._conn):
            cur = self._conn.execute(
                "DELETE FROM campaign_character WHERE campaign_id = ? AND character_id = ?",
                (campaign_id, character_id),
            )
        return cur.rowcount > 0

    def list_campaign_cast(self, campaign_id: int) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT c.* FROM character c JOIN campaign_character cc "
            "ON c.id = cc.character_id WHERE cc.campaign_id = ? "
            "ORDER BY c.name COLLATE NOCASE",
            (campaign_id,),
        ).fetchall()
        return [dict(r) for r in rows]


_MEMORY_INSERT = (
    "campaign_id", "character_id", "kind", "content", "importance",
    "status", "pinned", "source", "source_turn_id",
)


def fts_query(text: str, *, max_terms: int = 12) -> str:
    """Turn free text into a safe FTS5 MATCH expression (OR of quoted words).

    Quoting each word isolates FTS operators so user text can never break the
    query syntax; OR keeps recall high for short prompts.
    """
    words: list[str] = []
    for raw in text.split():
        word = raw.strip("\"'`*():^+-~.").strip()
        if len(word) >= 3 and word.lower() not in _FTS_STOPWORDS:
            words.append(word.replace('"', '""'))
        if len(words) >= max_terms:
            break
    if not words:
        return ""
    return " OR ".join(f'"{w}"' for w in words)


_FTS_STOPWORDS = frozenset(
    "the a an and or but if then that this with without from into onto over "
    "under his her its their you your they them she he we our is are was were "
    "be been being do does did have has had will would can could should may "
    "not no yes as at by of to in on it's i'm don't".split()
)


class MemoryRepository:
    """Memories + FTS5 search. Rows are returned as plain dicts."""

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def add(self, **fields: Any) -> dict[str, Any]:
        cols = ", ".join(_MEMORY_INSERT)
        marks = ", ".join("?" for _ in _MEMORY_INSERT)
        with transaction(self._conn):
            cur = self._conn.execute(
                f"INSERT INTO memory ({cols}) VALUES ({marks})",
                tuple(fields.get(name) for name in _MEMORY_INSERT),
            )
        return self.get(int(cur.lastrowid))  # type: ignore[return-value]

    def get(self, memory_id: int) -> dict[str, Any] | None:
        row = self._conn.execute("SELECT * FROM memory WHERE id = ?", (memory_id,)).fetchone()
        return dict(row) if row else None

    def list(self, campaign_id: int, *, status: str | None = None,
             character_id: int | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM memory WHERE campaign_id = ?"
        params: list[Any] = [campaign_id]
        if status is not None:
            sql += " AND status = ?"
            params.append(status)
        if character_id is not None:
            sql += " AND character_id = ?"
            params.append(character_id)
        sql += " ORDER BY pinned DESC, importance DESC, id DESC"
        return [dict(r) for r in self._conn.execute(sql, params).fetchall()]

    def set_status(self, memory_id: int, status: str) -> bool:
        with transaction(self._conn):
            cur = self._conn.execute(
                "UPDATE memory SET status = ?, "
                "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = ?",
                (status, memory_id),
            )
        return cur.rowcount > 0

    def set_pinned(self, memory_id: int, pinned: bool) -> bool:
        with transaction(self._conn):
            cur = self._conn.execute(
                "UPDATE memory SET pinned = ?, "
                "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = ?",
                (1 if pinned else 0, memory_id),
            )
        return cur.rowcount > 0

    def delete(self, memory_id: int) -> bool:
        with transaction(self._conn):
            cur = self._conn.execute("DELETE FROM memory WHERE id = ?", (memory_id,))
        return cur.rowcount > 0

    def search(self, campaign_id: int, query: str, *, statuses: tuple[str, ...],
               limit: int) -> list[dict[str, Any]]:
        match = fts_query(query)
        if not match:
            return []
        marks = ", ".join("?" for _ in statuses)
        rows = self._conn.execute(
            f"SELECT m.*, bm25(memory_fts) AS fts_rank FROM memory_fts "
            f"JOIN memory m ON m.id = memory_fts.rowid "
            f"WHERE memory_fts MATCH ? AND m.campaign_id = ? "
            f"AND m.status IN ({marks}) "
            f"ORDER BY fts_rank, m.importance DESC LIMIT ?",
            (match, campaign_id, *statuses, limit),
        ).fetchall()
        return [dict(r) for r in rows]


class WorldRepository:
    """Authored worlds and their lore entries; FTS over name+summary."""

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    # ---- worlds -------------------------------------------------------------

    def create_world(self, name: str, genre: str, tone: str, description: str) -> dict[str, Any]:
        with transaction(self._conn):
            cur = self._conn.execute(
                "INSERT INTO world (name, genre, tone, description) VALUES (?, ?, ?, ?)",
                (name, genre, tone, description),
            )
        return self.get_world(int(cur.lastrowid))  # type: ignore[return-value]

    def get_world(self, world_id: int) -> dict[str, Any] | None:
        row = self._conn.execute("SELECT * FROM world WHERE id = ?", (world_id,)).fetchone()
        return dict(row) if row else None

    def list_worlds(self) -> list[dict[str, Any]]:
        rows = self._conn.execute("SELECT * FROM world ORDER BY name COLLATE NOCASE").fetchall()
        return [dict(r) for r in rows]

    def update_world(self, world_id: int, *, name: str, genre: str, tone: str,
                     description: str) -> None:
        with transaction(self._conn):
            cur = self._conn.execute(
                "UPDATE world SET name = ?, genre = ?, tone = ?, description = ?, "
                "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = ?",
                (name, genre, tone, description, world_id),
            )
        if cur.rowcount == 0:
            raise RepositoryError(f"world {world_id} does not exist")

    def delete_world(self, world_id: int) -> bool:
        with transaction(self._conn):
            cur = self._conn.execute("DELETE FROM world WHERE id = ?", (world_id,))
        return cur.rowcount > 0

    # ---- entries --------------------------------------------------------------

    def add_entry(self, world_id: int, kind: str, name: str, summary: str,
                  details: str) -> dict[str, Any]:
        with transaction(self._conn):
            cur = self._conn.execute(
                "INSERT INTO world_entry (world_id, kind, name, summary, details) "
                "VALUES (?, ?, ?, ?, ?)",
                (world_id, kind, name, summary, details),
            )
        return self.get_entry(int(cur.lastrowid))  # type: ignore[return-value]

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM world_entry WHERE id = ?", (entry_id,)
        ).fetchone()
        return dict(row) if row else None

    def list_entries(self, world_id: int, kind: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM world_entry WHERE world_id = ?"
        params: list[Any] = [world_id]
        if kind is not None:
            sql += " AND kind = ?"
            params.append(kind)
        sql += " ORDER BY kind, name COLLATE NOCASE"
        return [dict(r) for r in self._conn.execute(sql, params).fetchall()]

    def update_entry(self, entry_id: int, *, kind: str, name: str, summary: str,
                     details: str) -> None:
        with transaction(self._conn):
            cur = self._conn.execute(
                "UPDATE world_entry SET kind = ?, name = ?, summary = ?, details = ?, "
                "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = ?",
                (kind, name, summary, details, entry_id),
            )
        if cur.rowcount == 0:
            raise RepositoryError(f"world entry {entry_id} does not exist")

    def delete_entry(self, entry_id: int) -> bool:
        with transaction(self._conn):
            cur = self._conn.execute("DELETE FROM world_entry WHERE id = ?", (entry_id,))
        return cur.rowcount > 0

    def search_entries(self, world_id: int, query: str, *, limit: int) -> list[dict[str, Any]]:
        match = fts_query(query)
        if not match:
            return []
        rows = self._conn.execute(
            "SELECT e.*, bm25(world_entry_fts) AS fts_rank FROM world_entry_fts "
            "JOIN world_entry e ON e.id = world_entry_fts.rowid "
            "WHERE world_entry_fts MATCH ? AND e.world_id = ? "
            "ORDER BY fts_rank LIMIT ?",
            (match, world_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]


class MechanicsRepository:
    """Stats, inventory, dice log, and pending state changes."""

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    # ---- stats ------------------------------------------------------------------

    def set_stat(self, character_id: int, stat_key: str, value: int) -> None:
        with transaction(self._conn):
            self._conn.execute(
                "INSERT INTO character_stat (character_id, stat_key, value) VALUES (?, ?, ?) "
                "ON CONFLICT (character_id, stat_key) DO UPDATE SET "
                "value = excluded.value, updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')",
                (character_id, stat_key, value),
            )

    def get_stats(self, character_id: int) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM character_stat WHERE character_id = ? ORDER BY stat_key",
            (character_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_stat(self, character_id: int, stat_key: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM character_stat WHERE character_id = ? AND stat_key = ?",
            (character_id, stat_key),
        ).fetchone()
        return dict(row) if row else None

    def remove_stat(self, character_id: int, stat_key: str) -> bool:
        with transaction(self._conn):
            cur = self._conn.execute(
                "DELETE FROM character_stat WHERE character_id = ? AND stat_key = ?",
                (character_id, stat_key),
            )
        return cur.rowcount > 0

    # ---- inventory ----------------------------------------------------------------

    def add_item(self, campaign_id: int, character_id: int | None, name: str,
                 description: str, quantity: int) -> dict[str, Any]:
        with transaction(self._conn):
            cur = self._conn.execute(
                "INSERT INTO inventory_item "
                "(campaign_id, character_id, name, description, quantity) "
                "VALUES (?, ?, ?, ?, ?)",
                (campaign_id, character_id, name, description, quantity),
            )
        row = self._conn.execute(
            "SELECT * FROM inventory_item WHERE id = ?", (int(cur.lastrowid),)
        ).fetchone()
        return dict(row)

    def get_item(self, item_id: int) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM inventory_item WHERE id = ?", (item_id,)
        ).fetchone()
        return dict(row) if row else None

    def find_item(self, campaign_id: int, character_id: int | None,
                  name: str) -> dict[str, Any] | None:
        sql = "SELECT * FROM inventory_item WHERE campaign_id = ? AND name = ? COLLATE NOCASE"
        params: list[Any] = [campaign_id, name]
        if character_id is None:
            sql += " AND character_id IS NULL"
        else:
            sql += " AND character_id = ?"
            params.append(character_id)
        row = self._conn.execute(sql, params).fetchone()
        return dict(row) if row else None

    def list_items(self, campaign_id: int, character_id: int | None = None) -> list[dict[str, Any]]:
        if character_id is None:
            rows = self._conn.execute(
                "SELECT * FROM inventory_item WHERE campaign_id = ? "
                "ORDER BY character_id IS NOT NULL, character_id, name COLLATE NOCASE",
                (campaign_id,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM inventory_item WHERE campaign_id = ? AND character_id = ? "
                "ORDER BY name COLLATE NOCASE",
                (campaign_id, character_id),
            ).fetchall()
        return [dict(r) for r in rows]

    def set_quantity(self, item_id: int, quantity: int) -> bool:
        with transaction(self._conn):
            cur = self._conn.execute(
                "UPDATE inventory_item SET quantity = ?, "
                "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = ?",
                (quantity, item_id),
            )
        return cur.rowcount > 0

    def delete_item(self, item_id: int) -> bool:
        with transaction(self._conn):
            cur = self._conn.execute("DELETE FROM inventory_item WHERE id = ?", (item_id,))
        return cur.rowcount > 0

    # ---- dice log -------------------------------------------------------------------

    def log_roll(self, campaign_id: int, turn_id: str | None, expression: str,
                 rolls: str, kept: str, modifier: int, total: int, reason: str) -> dict[str, Any]:
        with transaction(self._conn):
            cur = self._conn.execute(
                "INSERT INTO dice_log "
                "(campaign_id, turn_id, expression, rolls, kept, modifier, total, reason) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (campaign_id, turn_id, expression, rolls, kept, modifier, total, reason),
            )
        row = self._conn.execute("SELECT * FROM dice_log WHERE id = ?", (int(cur.lastrowid),)).fetchone()
        return dict(row)

    def roll_history(self, campaign_id: int, limit: int = 20) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM dice_log WHERE campaign_id = ? ORDER BY id DESC LIMIT ?",
            (campaign_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    # ---- state changes ----------------------------------------------------------------

    def add_state_change(self, campaign_id: int, payload: str, source: str) -> dict[str, Any]:
        with transaction(self._conn):
            cur = self._conn.execute(
                "INSERT INTO state_change (campaign_id, payload, source) VALUES (?, ?, ?)",
                (campaign_id, payload, source),
            )
        row = self._conn.execute(
            "SELECT * FROM state_change WHERE id = ?", (int(cur.lastrowid),)
        ).fetchone()
        return dict(row)

    def get_state_change(self, change_id: int) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM state_change WHERE id = ?", (change_id,)
        ).fetchone()
        return dict(row) if row else None

    def list_state_changes(self, campaign_id: int, status: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM state_change WHERE campaign_id = ?"
        params: list[Any] = [campaign_id]
        if status is not None:
            sql += " AND status = ?"
            params.append(status)
        sql += " ORDER BY id DESC"
        return [dict(r) for r in self._conn.execute(sql, params).fetchall()]

    def resolve_state_change(self, change_id: int, status: str) -> bool:
        with transaction(self._conn):
            applied = (
                ", applied_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')"
                if status == "applied" else ""
            )
            cur = self._conn.execute(
                f"UPDATE state_change SET status = ?{applied} WHERE id = ? AND status = 'pending'",
                (status, change_id),
            )
        return cur.rowcount > 0


class SimRepository:
    """Simulation clock and tick-event proposals. Rows are plain dicts."""

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    # ---- clock --------------------------------------------------------------

    def get_clock(self, campaign_id: int) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM sim_clock WHERE campaign_id = ?", (campaign_id,)
        ).fetchone()
        return dict(row) if row else None

    def upsert_clock(self, campaign_id: int, *, story_time: str, tick_minutes: int,
                     tick_interval_seconds: int, enabled: int) -> dict[str, Any]:
        with transaction(self._conn):
            self._conn.execute(
                "INSERT INTO sim_clock "
                "(campaign_id, story_time, tick_minutes, tick_interval_seconds, enabled) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT (campaign_id) DO UPDATE SET "
                "story_time = excluded.story_time, "
                "tick_minutes = excluded.tick_minutes, "
                "tick_interval_seconds = excluded.tick_interval_seconds, "
                "enabled = excluded.enabled",
                (campaign_id, story_time, tick_minutes, tick_interval_seconds, enabled),
            )
        return self.get_clock(campaign_id)  # type: ignore[return-value]

    def advance_clock(self, campaign_id: int, *, story_time: str,
                      last_tick_at: str) -> None:
        with transaction(self._conn):
            self._conn.execute(
                "UPDATE sim_clock SET story_time = ?, last_tick_at = ?, "
                "tick_count = tick_count + 1 WHERE campaign_id = ?",
                (story_time, last_tick_at, campaign_id),
            )

    def set_clock_field(self, campaign_id: int, field: str, value: Any) -> None:
        if field not in ("enabled", "tick_minutes", "tick_interval_seconds", "story_time"):
            raise ValueError(f"refusing to set sim_clock column {field!r}")
        with transaction(self._conn):
            self._conn.execute(
                f"UPDATE sim_clock SET {field} = ? WHERE campaign_id = ?",  # noqa: S608 — whitelist above
                (value, campaign_id),
            )

    # ---- events ---------------------------------------------------------------

    def add_event(self, campaign_id: int, tick: int, text: str, importance: int) -> dict[str, Any]:
        with transaction(self._conn):
            cur = self._conn.execute(
                "INSERT INTO sim_event (campaign_id, tick, text, importance) "
                "VALUES (?, ?, ?, ?)",
                (campaign_id, tick, text, importance),
            )
        row = self._conn.execute("SELECT * FROM sim_event WHERE id = ?", (int(cur.lastrowid),)).fetchone()
        return dict(row)

    def get_event(self, event_id: int) -> dict[str, Any] | None:
        row = self._conn.execute("SELECT * FROM sim_event WHERE id = ?", (event_id,)).fetchone()
        return dict(row) if row else None

    def list_events(self, campaign_id: int, status: str | None = None,
                    limit: int | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM sim_event WHERE campaign_id = ?"
        params: list[Any] = [campaign_id]
        if status is not None:
            sql += " AND status = ?"
            params.append(status)
        sql += " ORDER BY id DESC"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
        return [dict(r) for r in self._conn.execute(sql, params).fetchall()]

    def resolve_event(self, event_id: int, status: str, memory_id: int | None = None) -> bool:
        """Only pending rows can be resolved; returns False otherwise."""
        with transaction(self._conn):
            cur = self._conn.execute(
                "UPDATE sim_event SET status = ?, memory_id = ?, "
                "resolved_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                "WHERE id = ? AND status = 'pending'",
                (status, memory_id, event_id),
            )
        return cur.rowcount > 0


class ScenarioLibraryRepository:
    """Saved generator configs and generated scenarios (Extra > Scenario
    Generator). Plain dicts out, like every other repo."""

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def add(self, name: str, config: str, scenario: str = "") -> dict[str, Any]:
        with transaction(self._conn):
            cur = self._conn.execute(
                "INSERT INTO saved_scenario (name, config, scenario) "
                "VALUES (?, ?, ?)",
                (name, config, scenario),
            )
        row = self._conn.execute(
            "SELECT * FROM saved_scenario WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
        return dict(row)

    def list(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self._conn.execute(
            "SELECT * FROM saved_scenario ORDER BY id DESC").fetchall()]

    def get(self, scenario_id: int) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM saved_scenario WHERE id = ?", (scenario_id,)
        ).fetchone()
        return dict(row) if row else None

    def update(self, scenario_id: int, *, name: str | None = None,
               config: str | None = None,
               scenario: str | None = None) -> dict[str, Any] | None:
        sets, params = [], []
        if name is not None:
            sets.append("name = ?")
            params.append(name)
        if config is not None:
            sets.append("config = ?")
            params.append(config)
        if scenario is not None:
            sets.append("scenario = ?")
            params.append(scenario)
        if sets:
            params.append(scenario_id)
            with transaction(self._conn):
                self._conn.execute(
                    f"UPDATE saved_scenario SET {', '.join(sets)} WHERE id = ?",
                    tuple(params))
        return self.get(scenario_id)

    def delete(self, scenario_id: int) -> bool:
        with transaction(self._conn):
            cur = self._conn.execute(
                "DELETE FROM saved_scenario WHERE id = ?", (scenario_id,))
        return cur.rowcount > 0
