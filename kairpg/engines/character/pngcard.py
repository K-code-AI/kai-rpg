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

# The two ways a PNG card can become a game.
MODE_CHAT = "chat"
MODE_ADVENTURE = "adventure"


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
    else:
        card.name = chunks.get("name", "")
        card.description = chunks.get("description", "")
        card.personality = chunks.get("personality", "")
        card.scenario = chunks.get("scenario") or chunks.get("scene", "")
        card.first_msg = chunks.get("first_msg", "")
        card.mes_example = chunks.get("mes_example", "")
        card.notes = chunks.get("notes", "")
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


def card_to_start(card: PngCard, name: str, mode: str) -> tuple[str, Scenario, list[ScenarioCast]]:
    """Turn a parsed card into a game start: (style_id, scenario, cast).

    Chat keeps it a conversation — the character opens with their first
    message. Adventure treats the card's scenario/description as the
    premise and the character as an NPC to play against."""
    sheet = card_to_sheet(card)
    extra: dict[str, str] = {}
    if sheet["background"]:
        extra["background"] = sheet["background"]
    if sheet["speech"]:
        extra["speech"] = sheet["speech"]
    portrait = base64.b64encode(card.png).decode("ascii") if card.png else ""

    if mode == MODE_CHAT:
        style = "roleplay"
        hook = card.first_msg or f"A quiet moment with {name} — begin the talk."
        tagline = f"Chat with {name}."
    else:
        style = "rpg"
        hook = card.scenario or card.first_msg or f"The story of {name} begins."
        tagline = f"A small adventure with {name}."

    scenario = Scenario(
        key="png-card",
        title=name,
        tagline=tagline,
        description=card.description,
        hook=hook,
    )
    cast = [ScenarioCast(name=name, role="npc", persona=card.personality,
                         portrait=portrait, extra_fields=extra)]
    return style, scenario, cast