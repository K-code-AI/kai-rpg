import base64
import json
import struct
import zlib

import pytest

from kairpg.engines.character.pngcard import (
    KIND_CHARACTER,
    KIND_SCENARIO,
    PngCard,
    PngCardError,
    card_to_sheet,
    card_to_start,
    detect_kind,
    parse_png_card,
)

MAGIC = b"\x89PNG\r\n\x1a\n"


def chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + b"\x00\x00\x00\x00"


def text_chunk(keyword: str, text: str) -> bytes:
    return chunk(b"tEXt", keyword.encode("latin-1") + b"\0" + text.encode("utf-8"))


def ztxt_chunk(keyword: str, text: str) -> bytes:
    body = keyword.encode("latin-1") + b"\0" + b"\x00" + zlib.compress(text.encode())
    return chunk(b"zTXt", body)


def png(*chunks: bytes) -> bytes:
    return MAGIC + b"".join(chunks) + chunk(b"IEND", b"")


def chara_png(spec: dict) -> bytes:
    encoded = base64.b64encode(json.dumps(spec).encode()).decode("ascii")
    return png(text_chunk("chara", encoded))


def test_v2_card():
    data = chara_png({
        "name": "Kaida",
        "description": "A scarred engineer.",
        "personality": "Guarded, dry wit.",
        "scenario": "The last stop on the line.",
        "first_msg": "You're early.",
        "mes_example": "<Kaida>: Fine.\n<User>: Fine what?",
        "notes": "Owes everyone.",
    })
    card = parse_png_card(data)
    assert card.name == "Kaida"
    assert card.personality == "Guarded, dry wit."
    assert card.scenario == "The last stop on the line."
    assert card.mes_example.startswith("<Kaida>")
    assert card.png == data


def test_v3_card_nests_under_data():
    data = chara_png({"spec": "chara_card_v3", "data": {"name": "V3", "personality": "p"}})
    card = parse_png_card(data)
    assert card.name == "V3"
    assert card.personality == "p"


def test_character_book_folds_into_notes():
    data = chara_png({
        "name": "Loreful",
        "character_book": {"entries": [
            {"content": "The city fell in 1201."},
            {"content": "The guild remembers."},
        ]},
    })
    card = parse_png_card(data)
    assert "The city fell in 1201." in card.notes
    assert "The guild remembers." in card.notes


def test_plain_text_chunks_fallback():
    data = png(
        text_chunk("name", "Plain"),
        text_chunk("description", "Old-school card."),
        text_chunk("personality", "Blunt."),
        text_chunk("scene", "A tavern."),
    )
    card = parse_png_card(data)
    assert card.name == "Plain"
    assert card.description == "Old-school card."
    assert card.scenario == "A tavern."


def test_ztxt_chunk_decodes():
    data = png(ztxt_chunk("name", "Compressed"), text_chunk("personality", "x"))
    assert parse_png_card(data).name == "Compressed"


def test_not_a_png():
    with pytest.raises(PngCardError, match="not a PNG"):
        parse_png_card(b"nope")


def test_png_without_character_data():
    with pytest.raises(PngCardError, match="no character data"):
        parse_png_card(png(text_chunk("comment", "hello")))


def test_bad_chara_chunk():
    with pytest.raises(PngCardError, match="base64 JSON"):
        parse_png_card(png(text_chunk("chara", "not base64 !!")))


def test_card_to_sheet_mapping():
    card = parse_png_card(chara_png({
        "name": "K", "description": "desc", "personality": "pers",
        "scenario": "scen", "mes_example": "line1\nline2",
    }))
    sheet = card_to_sheet(card)
    assert sheet["name"] == "K"
    assert sheet["personality"] == "pers"
    assert "desc" in sheet["background"] and "scen" in sheet["background"]
    assert sheet["speech"] == "line1\nline2"


def test_card_to_start_character_chat():
    card = parse_png_card(chara_png({
        "name": "Kaida", "personality": "Guarded.", "description": "An engineer.",
        "scenario": "The last stop.", "first_msg": "You're early.",
        "mes_example": "K: Fine.",
    }))
    style, scenario, cast = card_to_start(card, "Kaida")
    assert style == "roleplay"
    assert scenario.hook == "You're early."
    assert len(cast) == 1 and cast[0].name == "Kaida"
    assert cast[0].persona == "Guarded."
    assert cast[0].extra_fields["speech"] == "K: Fine."
    assert cast[0].portrait  # base64 of the original PNG


def test_card_to_start_scenario_world_has_no_cast():
    card = parse_png_card(chara_png({
        "name": "Athesh RPG", "tags": ["Scenario", "Simulator"],
        "description": "You are ATHESH, a living RPG world. You control all NPCs.",
        "first_msg": "The world does not announce itself.",
    }))
    style, scenario, cast = card_to_start(card, "Athesh RPG")
    assert style == "rpg"
    assert cast == []  # a world is the game, not a character in it
    assert scenario.hook == "The world does not announce itself."


def test_detect_kind_from_tags_and_phrasing():
    tagged = PngCard(name="W", tags=["Scenario"])
    assert detect_kind(tagged) == KIND_SCENARIO
    phrased = PngCard(name="W", description="You control all NPCs in this RPG world.")
    assert detect_kind(phrased) == KIND_SCENARIO
    person = PngCard(name="Raya", description="{{char}}'s full name: Raya West.")
    assert detect_kind(person) == KIND_CHARACTER
    assert detect_kind(PngCard(name="Bare")) == KIND_CHARACTER


def test_detect_kind_on_real_examples():
    from pathlib import Path
    examples = Path(__file__).resolve().parents[2] / "example"
    world = parse_png_card((examples / "Medieval Fantasy RPG (Athesh)_5701417.png").read_bytes())
    person = parse_png_card((examples / "crypticxdreamer13 - The Online Bestie.png").read_bytes())
    assert detect_kind(world) == KIND_SCENARIO
    assert detect_kind(person) == KIND_CHARACTER