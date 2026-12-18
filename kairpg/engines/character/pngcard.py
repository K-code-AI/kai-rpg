"""Import characters from PNG character cards.

Many scenarios and characters are shared as a PNG with the character data
embedded in text chunks. This parses those with no dependencies:

- ``chara`` chunk (SillyTavern-style card spec): base64-encoded JSON, V2 and
  V3 (V3 nests the spec under ``data``).
- Plain-text chunks used by other tools: ``name``, ``description``,
  ``personality``, ``scenario``/``scene``, ``mes_example``, ``notes``, ...

The original PNG bytes are kept as the portrait; the extracted fields are
mapped onto the character sheet.
"""
from __future__ import annotations

import base64
import binascii
import json
import struct
import zlib
from dataclasses import dataclass, field

from ..scenario import Scenario, ScenarioCast

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

# A card is either a single character (1-on-1 chat) or a world/scenario
# (an RPG to play in). detect_kind() tells them apart.
KIND_CHARACTER = "character"
KIND_SCENARIO = "scenario"

# Tags that mark a world card on the card sites (Athesh-style).
_SCENARIO_TAGS = {"scenario", "simulator", "world", "sandbox"}
# Description phrasing world cards use: the card IS the world and runs it.
_SCENARIO_PHRASES = (
    "you control all npcs",
    "rpg world",
    "world simulator",
    "living fantasy rpg world",
)


@dataclass
class PngCard:
    """What we could pull out of a character PNG."""

    name: str = ""
    description: str = ""
    personality: str = ""
    scenario: str = ""
    first_msg: str = ""
    mes_example: str = ""
    notes: str = ""
    tags: list[str] = field(default_factory=list)
    raw: dict[str, str] = field(default_factory=dict)  # every text chunk
    png: bytes = b""  # the original image, for the portrait


class PngCardError(ValueError):
    pass


def _text_chunks(data: bytes) -> dict[str, str]:
    """Walk PNG chunks and collect tEXt/zTXt/iTXt payloads by keyword."""
    if not data.startswith(_PNG_MAGIC):
        raise PngCardError("not a PNG file")
    out: dict[str, str] = {}
    pos = len(_PNG_MAGIC)
    while pos + 8 <= len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        kind = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length  # length + kind + body + CRC
        if kind == b'tEXt' and b'\0' in body:
            keyword, _, text = body.partition(b'\0')
            out[keyword.decode('latin-1', 'replace')] = text.decode('utf-8', 'replace')
        elif kind == b'zTXt' and b'\0' in body:
            keyword, _, rest = body.partition(b'\0')
            # rest = compression method (1 byte) + zlib stream
            try:
                out[keyword.decode('latin-1', 'replace')] = \
                    zlib.decompress(rest[1:]).decode('utf-8', 'replace')
            except zlib.error:
                pass
        elif kind == b'iTXt' and b'\0' in body:
            keyword, _, rest = body.partition(b'\0')
            # rest = compression flag, method, (language, translated?) NULs, text
            try:
                text = rest[2:]
                if rest[1]:  # compressed
                    text = zlib.decompress(text)
                out[keyword.decode('latin-1', 'replace')] = \
                    text.decode('utf-8', 'replace')
            except (zlib.error, IndexError):
                pass
        if kind == b'IEND':
            break
    return out


def _card_from_json(spec: dict) -> dict[str, str]:
    """Map a chara-spec JSON onto card fields (V2 flat, V3 under 'data')."""
    data = spec.get("data") if isinstance(spec.get("data"), dict) else spec
    out: dict[str, str] = {}

    def put(key: str, value) -> None:
        if isinstance(value, str) and value.strip():
            out[key] = value.strip()

    put("name", data.get("name"))
    put("description", data.get("description"))
    put("personality", data.get("personality"))
    put("scenario", data.get("scenario"))
    put("first_msg", data.get("first_msg"))
    put("mes_example", data.get("mes_example"))
    put("notes", data.get("notes") or data.get("token_note"))
    # character_book entries are lore; fold summaries into notes
    book = data.get("character_book")
    if isinstance(book, dict):
        entries = book.get("entries")
        if isinstance(entries, list):
            lore = [str(e.get("content", "")) for e in entries
                    if isinstance(e, dict) and e.get("content")]
            if lore:
                out["notes"] = (out.get("notes", "") + "\n" + "\n".join(lore)).strip()
    return out


def parse_png_card(data: bytes) -> PngCard:
    """Parse a character PNG: chara spec if present, else plain text chunks."""
    chunks = _text_chunks(data)
    card = PngCard(raw=chunks, png=data)
    if "chara" in chunks:
        try:
            spec = json.loads(base64.b64decode(chunks["chara"]).decode("utf-8"))
        except (binascii.Error, ValueError, UnicodeDecodeError) as exc:
            raise PngCardError(f"chara chunk is not valid base64 JSON: {exc}") from exc
        if not isinstance(spec, dict):
            raise PngCardError("chara chunk is not a JSON object")
        for key, value in _card_from_json(spec).items():
            setattr(card, key, value)
        data = spec.get("data") if isinstance(spec.get("data"), dict) else spec
        tags = data.get("tags")
        if isinstance(tags, list):
            card.tags = [str(t) for t in tags if isinstance(t, str) and t.strip()]
    else:
        card.name = chunks.get("name", "")
        card.description = chunks.get("description", "")
        card.personality = chunks.get("personality", "")
        card.scenario = chunks.get("scenario") or chunks.get("scene", "")
        card.first_msg = chunks.get("first_msg", "")
        card.mes_example = chunks.get("mes_example", "")
        card.notes = chunks.get("notes", "")
        card.tags = [t.strip() for t in chunks.get("tags", "").split(",") if t.strip()]
    if not any([card.name, card.description, card.personality, card.scenario]):
        raise PngCardError("no character data found in the PNG "
                          "(no 'chara' chunk and no name/description/personality)")
    return card


def card_to_sheet(card: PngCard) -> dict[str, str]:
    """Map a parsed card onto Character sheet fields (what the editor fills)."""
    speech = ""
    if card.mes_example:
        # keep it short: the first exchange or two
        speech = card.mes_example.strip()[:600]
    background_parts = [p for p in (card.description, card.scenario, card.notes) if p]
    return {
        "name": card.name,
        "appearance": "",
        "personality": card.personality,
        "background": "\n\n".join(background_parts),
        "motivations": "",
        "fears": "",
        "goals": "",
        "speech": speech,
        "emotional_state": "",
    }


def detect_kind(card: PngCard) -> str:
    """Character card (1-on-1 chat) or world/scenario card (RPG to play in).

    World cards say so: a 'Scenario'/'Simulator' tag, or description text
    where the card itself is the world ('You control all NPCs…')."""
    tags = {t.strip().casefold() for t in card.tags}
    if tags & _SCENARIO_TAGS:
        return KIND_SCENARIO
    blob = f"{card.description}\n{card.name}".casefold()
    if any(phrase in blob for phrase in _SCENARIO_PHRASES):
        return KIND_SCENARIO
    return KIND_CHARACTER


def card_to_start(card: PngCard, name: str) -> tuple[str, Scenario, list[ScenarioCast]]:
    """Turn a parsed card into a game start: (style_id, scenario, cast).

    The kind is detected, not chosen: a character card becomes a chat —
    the character opens with their first message. A world/scenario card
    becomes an RPG whose premise is the card itself, with no NPC cast."""
    sheet = card_to_sheet(card)
    portrait = base64.b64encode(card.png).decode("ascii") if card.png else ""

    if detect_kind(card) == KIND_CHARACTER:
        extra: dict[str, str] = {}
        if sheet["background"]:
            extra["background"] = sheet["background"]
        if sheet["speech"]:
            extra["speech"] = sheet["speech"]
        style = "roleplay"
        hook = card.first_msg or f"A quiet moment with {name} — begin the talk."
        tagline = f"Chat with {name}."
        cast = [ScenarioCast(name=name, role="npc", persona=card.personality,
                             portrait=portrait, extra_fields=extra)]
    else:
        style = "rpg"
        hook = card.scenario or card.first_msg or f"{name} awaits — step into it."
        tagline = f"{name} — a world to play in."
        cast = []

    scenario = Scenario(
        key="png-card",
        title=name,
        tagline=tagline,
        description=card.description,
        hook=hook,
    )
    return style, scenario, cast