"""Campaign export/import: one portable JSON document per campaign.

The document is a full snapshot: campaign, its assigned world (by value),
conversations and messages, cast characters with knowledge, memories,
mechanics (stats/inventory/dice log/state changes) and simulation
(clock/events). Cross-table links use names where names are stable
(characters) and `_ref`/`memory_ref` ids elsewhere.

Import rules (v1, deliberately conservative):
- the whole import is ONE transaction — any bad row rolls back everything;
- campaign names collide -> error (never overwrite; rename or delete first);
- a world whose name collides -> error (contents may differ; no merging);
- characters are REUSED by name when they already exist — the one merge we
  do, because characters are global actors, not campaign-owned data. Their
  existing persona is never overwritten; knowledge facts are added only
  when new (UNIQUE backstops).

This is a human-initiated file operation. AI content never touches it.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..logging_setup import get_logger
from ..storage.db import transaction
from .campaigns import validate_name

_log = get_logger("core.portable")

SCHEMA_VERSION = 1


class PortableError(ValueError):
    pass


class ImportCollision(PortableError):
    pass


# ---- document models (validation at the boundary) ----------------------------------

class _Row(BaseModel):
    model_config = ConfigDict(extra="ignore")


class WorldRow(_Row):
    name: str
    genre: str = ""
    tone: str = ""
    description: str = ""
    entries: list[dict[str, Any]] = []


class MessageRow(_Row):
    turn_id: str | None = None
    role: str
    content: str
    style: str | None = None
    created_at: str | None = None


class ConversationRow(_Row):
    title: str = "Main story"
    created_at: str | None = None
    messages: list[MessageRow] = []


class CharacterRow(_Row):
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
    created_at: str | None = None
    knowledge: list[dict[str, Any]] = []


class MemoryRow(_Row):
    ref: int = Field(alias="_ref")
    kind: str
    content: str
    importance: int = 3
    status: str = "accepted"
    pinned: int = 0
    source: str = "manual"
    source_turn_id: str | None = None
    created_at: str | None = None
    character_name: str | None = None


class StatRow(_Row):
    character_name: str
    stat_key: str
    value: int


class InventoryRow(_Row):
    character_name: str | None = None
    name: str
    description: str = ""
    quantity: int = 1
    created_at: str | None = None


class DiceLogRow(_Row):
    turn_id: str | None = None
    expression: str
    rolls: str
    kept: str
    modifier: int = 0
    total: int
    reason: str = ""
    created_at: str | None = None


class StateChangeRow(_Row):
    payload: str
    status: str = "pending"
    source: str = "manual"
    created_at: str | None = None
    applied_at: str | None = None


class MechanicsSection(_Row):
    stats: list[StatRow] = []
    inventory: list[InventoryRow] = []
    dice_log: list[DiceLogRow] = []
    state_changes: list[StateChangeRow] = []


class SimEventRow(_Row):
    tick: int
    text: str
    importance: int = 2
    status: str = "pending"
    memory_ref: int | None = None
    created_at: str | None = None


class SimulationSection(_Row):
    clock: dict[str, Any] | None = None
    events: list[SimEventRow] = []


class CampaignDocument(_Row):
    schema_version: int
    app: str = "kai-rpg"
    exported_at: str = ""
    campaign: dict[str, Any]
    world: WorldRow | None = None
    conversations: list[ConversationRow] = []
    characters: list[CharacterRow] = []
    memories: list[MemoryRow] = []
    mechanics: MechanicsSection = MechanicsSection()
    simulation: SimulationSection = SimulationSection()


# ---- export ---------------------------------------------------------------------------

def export_campaign(conn: sqlite3.Connection, campaign_id: int) -> dict:
    row = conn.execute(
        "SELECT * FROM campaign WHERE id = ?", (campaign_id,)
    ).fetchone()
    if row is None:
        raise PortableError(f"campaign {campaign_id} does not exist")
    campaign = dict(row)

    document: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "app": "kai-rpg",
        "exported_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "campaign": {
            "name": campaign["name"],
            "description": campaign["description"],
            "created_at": campaign["created_at"],
        },
        "world": _export_world(conn, campaign["world_id"]),
        "conversations": _export_conversations(conn, campaign_id),
        "characters": _export_characters(conn, campaign_id),
        "memories": _export_memories(conn, campaign_id),
        "mechanics": _export_mechanics(conn, campaign_id),
        "simulation": _export_simulation(conn, campaign_id),
    }
    _log.info("exported campaign %d (%s) to document", campaign_id, campaign["name"])
    return document


def _export_world(conn, world_id) -> dict | None:
    if world_id is None:
        return None
    world = conn.execute("SELECT * FROM world WHERE id = ?", (world_id,)).fetchone()
    if world is None:
        return None
    entries = conn.execute(
        "SELECT kind, name, summary, details, created_at FROM world_entry "
        "WHERE world_id = ? ORDER BY id",
        (world_id,),
    ).fetchall()
    data = dict(world)
    data.pop("id")
    data["entries"] = [dict(e) for e in entries]
    return data


def _export_conversations(conn, campaign_id) -> list[dict]:
    out = []
    for conv in conn.execute(
        "SELECT * FROM conversation WHERE campaign_id = ? ORDER BY id", (campaign_id,)
    ).fetchall():
        messages = conn.execute(
            "SELECT turn_id, role, content, style, created_at FROM message "
            "WHERE conversation_id = ? ORDER BY id",
            (conv["id"],),
        ).fetchall()
        out.append({
            "title": conv["title"],
            "created_at": conv["created_at"],
            "messages": [dict(m) for m in messages],
        })
    return out


def _export_characters(conn, campaign_id) -> list[dict]:
    out = []
    for character in conn.execute(
        "SELECT c.* FROM character c JOIN campaign_character cc ON cc.character_id = c.id "
        "WHERE cc.campaign_id = ? ORDER BY c.id",
        (campaign_id,),
    ).fetchall():
        knowledge = conn.execute(
            "SELECT fact, source, learned_at FROM character_knowledge "
            "WHERE character_id = ? ORDER BY id",
            (character["id"],),
        ).fetchall()
        data = dict(character)
        data.pop("id")
        data.pop("updated_at", None)
        data["knowledge"] = [dict(k) for k in knowledge]
        out.append(data)
    return out


def _character_name_by_id(conn) -> dict[int, str]:
    return {
        r["id"]: r["name"]
        for r in conn.execute("SELECT id, name FROM character").fetchall()
    }


def _export_memories(conn, campaign_id) -> list[dict]:
    names = _character_name_by_id(conn)
    out = []
    for memory in conn.execute(
        "SELECT * FROM memory WHERE campaign_id = ? ORDER BY id", (campaign_id,)
    ).fetchall():
        data = dict(memory)
        data["_ref"] = data.pop("id")
        character_id = data.pop("character_id")
        data["character_name"] = names.get(character_id) if character_id else None
        data.pop("updated_at", None)
        out.append(data)
    return out


def _export_mechanics(conn, campaign_id) -> dict:
    names = _character_name_by_id(conn)
    stats = conn.execute(
        "SELECT cs.character_id, cs.stat_key, cs.value FROM character_stat cs "
        "JOIN campaign_character cc ON cc.character_id = cs.character_id "
        "WHERE cc.campaign_id = ? ORDER BY cs.id",
        (campaign_id,),
    ).fetchall()
    inventory = conn.execute(
        "SELECT * FROM inventory_item WHERE campaign_id = ? ORDER BY id", (campaign_id,)
    ).fetchall()
    dice = conn.execute(
        "SELECT turn_id, expression, rolls, kept, modifier, total, reason, created_at "
        "FROM dice_log WHERE campaign_id = ? ORDER BY id",
        (campaign_id,),
    ).fetchall()
    changes = conn.execute(
        "SELECT payload, status, source, created_at, applied_at FROM state_change "
        "WHERE campaign_id = ? ORDER BY id",
        (campaign_id,),
    ).fetchall()
    return {
        "stats": [{"character_name": names.get(s["character_id"]),
                   "stat_key": s["stat_key"], "value": s["value"]} for s in stats],
        "inventory": [{
            "character_name": names.get(i["character_id"]) if i["character_id"] else None,
            "name": i["name"], "description": i["description"],
            "quantity": i["quantity"], "created_at": i["created_at"],
        } for i in inventory],
        "dice_log": [dict(d) for d in dice],
        "state_changes": [dict(c) for c in changes],
    }


def _export_simulation(conn, campaign_id) -> dict:
    clock = conn.execute(
        "SELECT story_time, tick_minutes, tick_interval_seconds, enabled, tick_count "
        "FROM sim_clock WHERE campaign_id = ?",
        (campaign_id,),
    ).fetchone()
    events = conn.execute(
        "SELECT tick, text, importance, status, memory_id, created_at "
        "FROM sim_event WHERE campaign_id = ? ORDER BY id",
        (campaign_id,),
    ).fetchall()
    return {
        "clock": dict(clock) if clock else None,
        "events": [{
            "tick": e["tick"], "text": e["text"], "importance": e["importance"],
            "status": e["status"], "memory_ref": e["memory_id"],
            "created_at": e["created_at"],
        } for e in events],
    }


# ---- import ---------------------------------------------------------------------------

def load_document(path: Path) -> CampaignDocument:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PortableError(f"cannot read campaign file: {exc}") from exc
    return validate_document(raw)


def validate_document(raw: Any) -> CampaignDocument:
    if not isinstance(raw, dict):
        raise PortableError("campaign document must be a JSON object")
    version = raw.get("schema_version")
    if version != SCHEMA_VERSION:
        raise PortableError(
            f"unsupported schema_version {version!r}; this build reads version {SCHEMA_VERSION}"
        )
    try:
        return CampaignDocument.model_validate(raw)
    except ValidationError as exc:
        raise PortableError(f"invalid campaign document: {exc.errors()[:4]}") from exc


def import_campaign(
    conn: sqlite3.Connection,
    document: CampaignDocument | dict,
    *,
    new_name: str | None = None,
) -> dict[str, Any]:
    """Import one campaign as a single transaction; returns a summary."""
    doc = document if isinstance(document, CampaignDocument) else validate_document(document)

    name = validate_name(new_name or str(doc.campaign.get("name", "")))
    if conn.execute(
        "SELECT 1 FROM campaign WHERE name = ?", (name,)
    ).fetchone():
        raise ImportCollision(
            f"a campaign named {name!r} already exists — pick another name "
            "or delete it first (import never overwrites)"
        )

    with transaction(conn):
        world_id = None
        if doc.world is not None:
            if conn.execute(
                "SELECT 1 FROM world WHERE name = ? COLLATE NOCASE", (doc.world.name,)
            ).fetchone():
                raise ImportCollision(
                    f"a world named {doc.world.name!r} already exists — "
                    "rename it or delete it before importing"
                )
            cur = conn.execute(
                "INSERT INTO world (name, genre, tone, description) VALUES (?, ?, ?, ?)",
                (doc.world.name, doc.world.genre, doc.world.tone, doc.world.description),
            )
            world_id = int(cur.lastrowid)
            for entry in doc.world.entries:
                conn.execute(
                    "INSERT INTO world_entry (world_id, kind, name, summary, details) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (world_id, entry.get("kind", "lore"), entry.get("name", ""),
                     entry.get("summary", ""), entry.get("details", "")),
                )

        cur = conn.execute(
            "INSERT INTO campaign (name, description, world_id) VALUES (?, ?, ?)",
            (name, str(doc.campaign.get("description", "")), world_id),
        )
        campaign_id = int(cur.lastrowid)

        conversations = 0
        messages = 0
        turn_map: dict[str, str] = {}
        for conv in doc.conversations:
            cur = conn.execute(
                "INSERT INTO conversation (campaign_id, title) VALUES (?, ?)",
                (campaign_id, conv.title),
            )
            conversations += 1
            for message in conv.messages:
                # Assistant turn ids are globally unique (idempotency index),
                # so an imported copy gets a prefixed one; memory
                # source_turn_id references are remapped the same way.
                new_turn = message.turn_id
                if message.role == "assistant" and message.turn_id:
                    new_turn = f"imp{campaign_id}-{message.turn_id}"
                if message.turn_id:
                    turn_map[message.turn_id] = new_turn
                conn.execute(
                    "INSERT INTO message (conversation_id, turn_id, role, content, style) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (int(cur.lastrowid), new_turn, message.role,
                     message.content, message.style),
                )
                messages += 1

        character_ids: dict[str, int] = {}
        knowledge_added = 0
        for character in doc.characters:
            existing = conn.execute(
                "SELECT id FROM character WHERE name = ? COLLATE NOCASE",
                (character.name,),
            ).fetchone()
            if existing:
                character_id = int(existing["id"])  # reuse; never overwrite persona
            else:
                cur = conn.execute(
                    "INSERT INTO character (name, role, appearance, personality, background,"
                    " motivations, fears, goals, speech, emotional_state) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (character.name, character.role, character.appearance,
                     character.personality, character.background, character.motivations,
                     character.fears, character.goals, character.speech,
                     character.emotional_state),
                )
                character_id = int(cur.lastrowid)
            character_ids[character.name.casefold()] = character_id
            conn.execute(
                "INSERT OR IGNORE INTO campaign_character (campaign_id, character_id) "
                "VALUES (?, ?)",
                (campaign_id, character_id),
            )
            for fact in character.knowledge:
                cur = conn.execute(
                    "INSERT OR IGNORE INTO character_knowledge "
                    "(character_id, fact, source) VALUES (?, ?, ?)",
                    (character_id, fact.get("fact", ""), fact.get("source", "manual")),
                )
                knowledge_added += cur.rowcount

        memories = 0
        memory_ref_map: dict[int, int] = {}
        for memory in doc.memories:
            character_id = None
            if memory.character_name is not None:
                character_id = character_ids.get(memory.character_name.casefold())
            cur = conn.execute(
                "INSERT INTO memory (campaign_id, character_id, kind, content, importance,"
                " status, pinned, source, source_turn_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (campaign_id, character_id, memory.kind, memory.content,
                 memory.importance, memory.status, memory.pinned, memory.source,
                 turn_map.get(memory.source_turn_id, memory.source_turn_id)),
            )
            memory_ref_map[memory.ref] = int(cur.lastrowid)
            memories += 1

        stats = 0
        for stat in doc.mechanics.stats:
            character_id = character_ids.get(stat.character_name.casefold())
            if character_id is None:
                raise PortableError(
                    f"stat row references unknown character {stat.character_name!r}"
                )
            conn.execute(
                "INSERT INTO character_stat (character_id, stat_key, value) VALUES (?, ?, ?) "
                "ON CONFLICT (character_id, stat_key) DO UPDATE SET value = excluded.value",
                (character_id, stat.stat_key, stat.value),
            )
            stats += 1

        inventory = 0
        for item in doc.mechanics.inventory:
            character_id = (character_ids.get(item.character_name.casefold())
                            if item.character_name else None)
            # Owned items are unique per character GLOBALLY (partial index
            # ignores campaign), shared items per campaign — mirror that.
            existing = None if character_id is None else conn.execute(
                "SELECT id FROM inventory_item WHERE character_id = ? "
                "AND name = ? COLLATE NOCASE",
                (character_id, item.name),
            ).fetchone()
            if existing is None and character_id is None:
                existing = conn.execute(
                    "SELECT id FROM inventory_item WHERE campaign_id = ? "
                    "AND character_id IS NULL AND name = ? COLLATE NOCASE",
                    (campaign_id, item.name),
                ).fetchone()
            if existing:
                conn.execute("UPDATE inventory_item SET quantity = ? WHERE id = ?",
                             (item.quantity, int(existing["id"])))
            else:
                conn.execute(
                    "INSERT INTO inventory_item (campaign_id, character_id, name,"
                    " description, quantity) VALUES (?, ?, ?, ?, ?)",
                    (campaign_id, character_id, item.name, item.description, item.quantity),
                )
            inventory += 1

        dice = 0
        for entry in doc.mechanics.dice_log:
            conn.execute(
                "INSERT INTO dice_log (campaign_id, turn_id, expression, rolls, kept,"
                " modifier, total, reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (campaign_id, entry.turn_id, entry.expression, entry.rolls, entry.kept,
                 entry.modifier, entry.total, entry.reason),
            )
            dice += 1

        changes = 0
        for change in doc.mechanics.state_changes:
            conn.execute(
                "INSERT INTO state_change (campaign_id, payload, status, source) "
                "VALUES (?, ?, ?, ?)",
                (campaign_id, change.payload, change.status, change.source),
            )
            changes += 1

        if doc.simulation.clock is not None:
            clock = doc.simulation.clock
            conn.execute(
                "INSERT INTO sim_clock (campaign_id, story_time, tick_minutes,"
                " tick_interval_seconds, enabled, tick_count) VALUES (?, ?, ?, ?, ?, ?)",
                (campaign_id, clock.get("story_time", "2026-01-01T08:00"),
                 int(clock.get("tick_minutes", 60)),
                 int(clock.get("tick_interval_seconds", 300)),
                 int(clock.get("enabled", 0)), int(clock.get("tick_count", 0))),
            )
        events = 0
        for event in doc.simulation.events:
            conn.execute(
                "INSERT INTO sim_event (campaign_id, tick, text, importance, status,"
                " memory_id) VALUES (?, ?, ?, ?, ?, ?)",
                (campaign_id, event.tick, event.text, event.importance, event.status,
                 memory_ref_map.get(event.memory_ref) if event.memory_ref else None),
            )
            events += 1

    summary = {
        "campaign_id": campaign_id,
        "name": name,
        "world_created": world_id is not None,
        "conversations": conversations,
        "messages": messages,
        "characters": len(doc.characters),
        "knowledge_added": knowledge_added,
        "memories": memories,
        "stats": stats,
        "inventory": inventory,
        "dice_log": dice,
        "state_changes": changes,
        "sim_events": events,
    }
    _log.info("imported campaign %r as id %d: %s", name, campaign_id, summary)
    return summary


def write_document(document: dict, path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8")
    return path
