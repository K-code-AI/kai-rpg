"""Mechanics services: dice log, stats, inventory, state-change flow."""
import json
import random

import pytest

from kairpg.engines.character.service import CharacterService
from kairpg.engines.mechanics.changes import (
    Change,
    StateChangeError,
    StateChangeService,
    parse_changes,
)
from kairpg.engines.mechanics.service import (
    DiceService,
    DuplicateItem,
    InvalidItem,
    InvalidStatKey,
    InvalidStatValue,
    MechanicsError,
    MechanicsService,
    validate_stat_key,
)
from kairpg.storage.repositories import CharacterRepository, MechanicsRepository


@pytest.fixture()
def mrepo(db_conn) -> MechanicsRepository:
    return MechanicsRepository(db_conn)


@pytest.fixture()
def characters(db_conn) -> CharacterService:
    return CharacterService(CharacterRepository(db_conn))


@pytest.fixture()
def mechanics(mrepo) -> MechanicsService:
    return MechanicsService(mrepo)


@pytest.fixture()
def dice(mrepo) -> DiceService:
    return DiceService(mrepo)


@pytest.fixture()
def changes(mrepo, mechanics, characters, service) -> StateChangeService:
    def resolve(campaign_id, name):
        for character in characters.cast_for(campaign_id):
            if character.name.casefold() == name.strip().casefold():
                return character.id
        return None

    return StateChangeService(mrepo, mechanics, resolve)


# ---- dice service -------------------------------------------------------------


def test_dice_roll_is_logged(dice, service):
    cid = service.create("Nightfall").id
    result = dice.roll(cid, "4d6kh3", reason="stat roll", rng=random.Random(7))
    assert 3 <= result.total <= 18
    log = dice.history(cid)
    assert len(log) == 1
    assert log[0]["expression"] == "4d6kh3"
    assert json.loads(log[0]["rolls"]) == list(result.rolls)
    assert json.loads(log[0]["kept"]) == list(result.kept)
    assert log[0]["total"] == result.total
    assert log[0]["reason"] == "stat roll"


def test_dice_log_order_and_limit(dice, service):
    cid = service.create("Nightfall").id
    rng = random.Random(1)
    for _ in range(5):
        dice.roll(cid, "1d6", rng=rng)
    log = dice.history(cid, limit=3)
    assert len(log) == 3
    assert [row["id"] for row in log] == sorted((r["id"] for r in log), reverse=True)


# ---- stats ---------------------------------------------------------------------


def test_stat_key_validation():
    assert validate_stat_key(" Strength ") == "strength"
    for bad in ("", "x" * 25, "has space", "9lives", "str-key"):
        with pytest.raises(InvalidStatKey):
            validate_stat_key(bad)


def test_stat_set_get_remove(mechanics, characters):
    vex = characters.create("Vex")
    mechanics.set_stat(vex.id, "agility", 14)
    mechanics.set_stat(vex.id, "agility", 16)  # upsert
    assert mechanics.stats(vex.id) == {"agility": 16}
    assert mechanics.remove_stat(vex.id, "agility") is True
    assert mechanics.stats(vex.id) == {}


def test_stat_value_bounds(mechanics, characters):
    vex = characters.create("Vex")
    with pytest.raises(InvalidStatValue):
        mechanics.set_stat(vex.id, "agility", 0)
    with pytest.raises(InvalidStatValue):
        mechanics.set_stat(vex.id, "agility", 21)


def test_stat_adjust(mechanics, characters):
    vex = characters.create("Vex")
    mechanics.set_stat(vex.id, "health", 10)
    assert mechanics.adjust_stat(vex.id, "health", -3) == 7
    with pytest.raises(InvalidStatValue):
        mechanics.adjust_stat(vex.id, "health", 20)  # would exceed 20


def test_stat_cascade_on_character_delete(mechanics, characters):
    vex = characters.create("Vex")
    mechanics.set_stat(vex.id, "might", 18)
    characters.delete(vex.id)
    assert mechanics.stats(vex.id) == {}


# ---- inventory -------------------------------------------------------------------


def test_add_and_list_items(mechanics, service, characters):
    cid = service.create("Nightfall").id
    vex = characters.create("Vex")
    mechanics.add_item(cid, "Silver key", character_id=vex.id, quantity=2)
    mechanics.add_item(cid, "Lantern")  # campaign-shared
    owned = mechanics.items(cid, vex.id)
    assert [i["name"] for i in owned] == ["Silver key"]
    assert mechanics.items(cid)  # campaign list includes both
    assert len(mechanics.items(cid)) == 2


def test_item_name_unique_per_owner(mechanics, service, characters):
    cid = service.create("Nightfall").id
    vex, mira = characters.create("Vex"), characters.create("Mira")
    mechanics.add_item(cid, "Rope", character_id=vex.id)
    with pytest.raises(DuplicateItem):
        mechanics.add_item(cid, "rope", character_id=vex.id)   # NOCASE dup
    mechanics.add_item(cid, "Rope", character_id=mira.id)      # other owner ok
    mechanics.add_item(cid, "Rope")                            # first shared ok
    with pytest.raises(DuplicateItem):
        mechanics.add_item(cid, "Rope")                        # shared dup


def test_item_validation(mechanics, service):
    cid = service.create("Nightfall").id
    with pytest.raises(InvalidItem):
        mechanics.add_item(cid, "   ")
    with pytest.raises(InvalidItem):
        mechanics.add_item(cid, "Rock", quantity=0)


def test_quantity_change_deletes_at_zero(mechanics, service):
    cid = service.create("Nightfall").id
    item = mechanics.add_item(cid, "Torch", quantity=2)
    updated = mechanics.change_quantity(item["id"], -1)
    assert updated["quantity"] == 1
    result = mechanics.change_quantity(item["id"], -5)
    assert result.get("deleted") is True
    assert mechanics.items(cid) == []


# ---- state changes ------------------------------------------------------------------


def test_parse_changes_valid():
    payload = json.dumps({"changes": [
        {"op": "stat_delta", "target": "Vex", "key": "health", "amount": -2},
        {"op": "item_add", "target": "Vex", "key": "silver key", "amount": 1},
    ]})
    parsed = parse_changes(payload)
    assert len(parsed) == 2 and parsed[0].op == "stat_delta"


def test_parse_changes_rejects_bad_op():
    payload = json.dumps({"changes": [
        {"op": "nuclear_strike", "target": "Vex", "key": "x", "amount": 1},
    ]})
    with pytest.raises(Exception):
        parse_changes(payload)


def test_apply_stat_delta(changes, mechanics, characters, service):
    cid = service.create("Nightfall").id
    vex = characters.create("Vex")
    characters.add_to_campaign(cid, vex.id)
    mechanics.set_stat(vex.id, "health", 10)
    row = changes.propose(cid, Change(op="stat_delta", target="Vex", key="health", amount=-3))
    assert row["status"] == "pending"
    applied = changes.apply_pending(row["id"])
    assert applied.describe() == "Vex.health -3"
    assert mechanics.stats(vex.id)["health"] == 7
    with pytest.raises(StateChangeError):
        changes.apply_pending(row["id"])  # already applied


def test_apply_rejects_unknown_target(changes, service, characters):
    cid = service.create("Nightfall").id
    row = changes.propose(cid, Change(op="stat_set", target="Nobody", key="might", amount=5))
    with pytest.raises(MechanicsError):
        changes.apply_pending(row["id"])
    # still pending — failed apply must not consume the suggestion
    assert changes.pending(cid)


def test_apply_stat_bounds_enforced(changes, mechanics, characters, service):
    cid = service.create("Nightfall").id
    vex = characters.create("Vex")
    characters.add_to_campaign(cid, vex.id)
    row = changes.propose(cid, Change(op="stat_set", target="Vex", key="might", amount=99))
    with pytest.raises(InvalidStatValue):
        changes.apply_pending(row["id"])


def test_item_add_and_remove_via_changes(changes, mechanics, characters, service):
    cid = service.create("Nightfall").id
    vex = characters.create("Vex")
    characters.add_to_campaign(cid, vex.id)
    add = changes.propose(cid, Change(op="item_add", target="Vex", key="brass key", amount=1))
    changes.apply_pending(add["id"])
    owned = mechanics.items(cid, vex.id)
    assert [i["name"] for i in owned] == ["brass key"]
    remove = changes.propose(cid, Change(op="item_remove", target="Vex", key="brass key"))
    changes.apply_pending(remove["id"])
    assert mechanics.items(cid, vex.id) == []


def test_reject_keeps_state(changes, mechanics, characters, service):
    cid = service.create("Nightfall").id
    vex = characters.create("Vex")
    characters.add_to_campaign(cid, vex.id)
    mechanics.set_stat(vex.id, "nerve", 5)
    row = changes.propose(cid, Change(op="stat_delta", target="Vex", key="nerve", amount=5))
    changes.reject(row["id"])
    assert mechanics.stats(vex.id)["nerve"] == 5
    assert changes.pending(cid) == []


def test_double_resolve_rejected(changes, service):
    cid = service.create("Nightfall").id
    row = changes.propose(cid, Change(op="item_add", target="X", key="rock", amount=1))
    changes.reject(row["id"])
    with pytest.raises(StateChangeError):
        changes.reject(row["id"])
