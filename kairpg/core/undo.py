"""One-shot undo of the player's last action.

Before every player turn a snapshot captures: the conversation high-water
message id, memory/dice-log high-water ids, cast stats and campaign items.
`revert` deletes everything created since (messages, accepted memories,
dice rolls), restores stats and inventory, and CONSUMES the snapshot — so
undo can never be chained. It is the safety net that makes autonomous
memory/state changes safe to play with.
"""
from __future__ import annotations

import json
import sqlite3

from ..logging_setup import get_logger

_log = get_logger("core.undo")


class UndoError(RuntimeError):
    pass


class UndoService:
    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def capture(self, campaign_id: int) -> None:
        cast_ids = [row["id"] for row in self._conn.execute(
            "SELECT ch.id FROM character ch "
            "JOIN campaign_character cc ON cc.character_id = ch.id "
            "WHERE cc.campaign_id = ?", (campaign_id,))]
        stats = [
            [row["character_id"], row["stat_key"], row["value"]]
            for row in self._conn.execute(
                "SELECT character_id, stat_key, value FROM character_stat "
                + (f"WHERE character_id IN ({','.join('?' * len(cast_ids))})"
                   if cast_ids else "WHERE 0"),
                cast_ids)
        ]
        items = [
            [row["id"], row["character_id"], row["name"], row["description"],
             row["quantity"]]
            for row in self._conn.execute(
                "SELECT id, character_id, name, description, quantity "
                "FROM inventory_item WHERE campaign_id = ?", (campaign_id,))
        ]
        payload = {
            "last_message_id": self._scalar(
                "SELECT COALESCE(MAX(m.id), 0) FROM message m "
                "JOIN conversation c ON c.id = m.conversation_id "
                "WHERE c.campaign_id = ?", campaign_id),
            "last_memory_id": self._scalar(
                "SELECT COALESCE(MAX(id), 0) FROM memory WHERE campaign_id = ?",
                campaign_id),
            "last_dice_id": self._scalar(
                "SELECT COALESCE(MAX(id), 0) FROM dice_log WHERE campaign_id = ?",
                campaign_id),
            "stats": stats,
            "items": items,
        }
        with self._conn:
            self._conn.execute(
                "INSERT INTO undo_snapshot (campaign_id, payload) "
                "VALUES (?, ?) "
                "ON CONFLICT(campaign_id) DO UPDATE SET payload = excluded.payload, "
                "created_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')",
                (campaign_id, json.dumps(payload)),
            )

    def has_snapshot(self, campaign_id: int) -> bool:
        return self._scalar(
            "SELECT EXISTS (SELECT 1 FROM undo_snapshot WHERE campaign_id = ?)",
            campaign_id) == 1

    def revert(self, campaign_id: int) -> dict[str, int]:
        row = self._conn.execute(
            "SELECT payload FROM undo_snapshot WHERE campaign_id = ?",
            (campaign_id,)).fetchone()
        if row is None:
            raise UndoError("nothing to undo for this campaign")
        snap = json.loads(row["payload"])
        counts: dict[str, int] = {}
        with self._conn:
            counts["messages"] = self._conn.execute(
                "DELETE FROM message WHERE id > ? AND conversation_id IN "
                "(SELECT id FROM conversation WHERE campaign_id = ?)",
                (snap["last_message_id"], campaign_id)).rowcount
            counts["memories"] = self._conn.execute(
                "DELETE FROM memory WHERE campaign_id = ? AND id > ?",
                (campaign_id, snap["last_memory_id"])).rowcount
            counts["dice"] = self._conn.execute(
                "DELETE FROM dice_log WHERE campaign_id = ? AND id > ?",
                (campaign_id, snap["last_dice_id"])).rowcount

            # inventory: restore quantities, drop items created since
            kept = {item[0] for item in snap["items"]}
            current = self._conn.execute(
                "SELECT id, character_id, name, description, quantity "
                "FROM inventory_item WHERE campaign_id = ?",
                (campaign_id,)).fetchall()
            removed = 0
            for item in current:
                if item["id"] not in kept:
                    self._conn.execute(
                        "DELETE FROM inventory_item WHERE id = ?", (item["id"],))
                    removed += 1
            for item_id, character_id, name, description, quantity in snap["items"]:
                self._conn.execute(
                    "INSERT INTO inventory_item "
                    "(id, campaign_id, character_id, name, description, quantity) "
                    "VALUES (?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(id) DO UPDATE SET quantity = excluded.quantity, "
                    "description = excluded.description",
                    (item_id, campaign_id, character_id, name, description, quantity),
                )
            counts["items_removed"] = removed

            # stats: full restore for the (locked) cast of this campaign
            cast_ids = [r["id"] for r in self._conn.execute(
                "SELECT ch.id FROM character ch "
                "JOIN campaign_character cc ON cc.character_id = ch.id "
                "WHERE cc.campaign_id = ?", (campaign_id,))]
            restored = 0
            if cast_ids:
                marks = ",".join("?" * len(cast_ids))
                current_stats = self._conn.execute(
                    f"SELECT character_id, stat_key, value FROM character_stat "
                    f"WHERE character_id IN ({marks})", cast_ids).fetchall()
                wanted = {(c, k): v for c, k, v in snap["stats"]}
                for stat in current_stats:
                    key = (stat["character_id"], stat["stat_key"])
                    if key not in wanted:
                        self._conn.execute(
                            "DELETE FROM character_stat WHERE character_id = ? "
                            "AND stat_key = ?", key)
                        restored += 1
                    elif stat["value"] != wanted[key]:
                        self._conn.execute(
                            "UPDATE character_stat SET value = ? "
                            "WHERE character_id = ? AND stat_key = ?",
                            (wanted[key], *key))
                        restored += 1
                for character_id, stat_key, value in snap["stats"]:
                    self._conn.execute(
                        "INSERT INTO character_stat (character_id, stat_key, value) "
                        "VALUES (?, ?, ?) ON CONFLICT(character_id, stat_key) "
                        "DO UPDATE SET value = excluded.value",
                        (character_id, stat_key, value))
            counts["stats"] = restored

            # one-shot: the snapshot is consumed
            self._conn.execute(
                "DELETE FROM undo_snapshot WHERE campaign_id = ?", (campaign_id,))
        _log.info("reverted campaign %s: %s", campaign_id, counts)
        return counts

    def _scalar(self, sql: str, param: int) -> int:
        return int(self._conn.execute(sql, (param,)).fetchone()[0])
