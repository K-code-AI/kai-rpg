"""State-change suggester: strict schema, validation, pending-only storage."""
import json

import pytest

from kairpg.ai.provider import MockProvider
from kairpg.engines.character.service import CharacterService
from kairpg.engines.mechanics.changes import (
    StateChangeError,
    StateChangeService,
)
from kairpg.engines.mechanics.service import MechanicsService
from kairpg.engines.mechanics.suggest import StateChangeSuggester
from kairpg.storage.repositories import CharacterRepository, MechanicsRepository


@pytest.fixture()
def ctx(db_conn, service):
    mrepo = MechanicsRepository(db_conn)
    characters = CharacterService(CharacterRepository(db_conn))
    mechanics = MechanicsService(mrepo)

    def resolve(campaign_id, name):
        for character in characters.cast_for(campaign_id):
            if character.name.casefold() == name.strip().casefold():
                return character.id
        return None

    changes = StateChangeService(mrepo, mechanics, resolve)
    cid = service.create("Nightfall").id
    vex = characters.create("Vex")
    characters.add_to_campaign(cid, vex.id)
    return cid, characters, mechanics, changes


def _reply(*items):
    return json.dumps({"changes": list(items)})


HISTORY = [
    {"role": "user", "content": "I take the brass key from the desk."},
    {"role": "assistant", "content": "The key is yours. Vex watches from the doorway."},
]


def test_suggestions_land_as_pending_not_applied(ctx):
    cid, _chars, mechanics, changes = ctx
    provider = MockProvider([_reply(
        {"op": "item_add", "target": "Vex", "key": "brass key", "amount": 1},
    )])
    suggested = StateChangeSuggester(provider, changes).suggest(cid, HISTORY, ["Vex"])
    assert len(suggested) == 1
    pending = changes.pending(cid)
    assert len(pending) == 1 and pending[0]["source"] == "suggestion"
    # nothing applied yet
    assert mechanics.items(cid) == []


def test_malformed_json_retried(ctx):
    cid, _chars, _m, changes = ctx
    provider = MockProvider(["not json", _reply(
        {"op": "stat_delta", "target": "Vex", "key": "nerve", "amount": 1},
    )])
    suggested = StateChangeSuggester(provider, changes).suggest(cid, HISTORY, ["Vex"])
    assert len(provider.calls) == 2
    assert len(suggested) == 1


def test_malformed_twice_raises_nothing_stored(ctx):
    cid, _chars, _m, changes = ctx
    provider = MockProvider(["junk", "still junk"])
    with pytest.raises(StateChangeError):
        StateChangeSuggester(provider, changes).suggest(cid, HISTORY, ["Vex"])
    assert changes.pending(cid) == []


def test_bad_op_fails_validation(ctx):
    cid, _chars, _m, changes = ctx
    provider = MockProvider([_reply(
        {"op": "teleport", "target": "Vex", "key": "x", "amount": 0},
    ), _reply()])
    suggested = StateChangeSuggester(provider, changes).suggest(cid, HISTORY, ["Vex"])
    assert suggested == []


def test_requests_strict_schema(ctx):
    cid, _chars, _m, changes = ctx
    provider = MockProvider([_reply()])
    StateChangeSuggester(provider, changes).suggest(cid, HISTORY, ["Vex"])
    fmt = provider.calls[0]["response_format"]
    assert fmt["type"] == "json_schema" and fmt["json_schema"]["strict"] is True


def test_fenced_json_accepted(ctx):
    cid, _chars, _m, changes = ctx
    inner = _reply({"op": "item_add", "target": "Vex", "key": "lantern", "amount": 1})
    provider = MockProvider([f"```json\n{inner}\n```"])
    suggested = StateChangeSuggester(provider, changes).suggest(cid, HISTORY, ["Vex"])
    assert len(suggested) == 1
