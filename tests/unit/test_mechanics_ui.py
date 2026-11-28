"""Phase 6 UI: dice row in the story pane + state-change review dialog."""
import random

import pytest

from PySide6.QtCore import QThreadPool
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

from kairpg.ai.provider import MockProvider
from kairpg.core.campaigns import CampaignService
from kairpg.core.story import ConversationService
from kairpg.engines.character.service import CharacterService
from kairpg.engines.mechanics.changes import Change, StateChangeService
from kairpg.engines.mechanics.service import DiceService, MechanicsService
from kairpg.interface.dialogs.state_changes import StateChangeDialog
from kairpg.interface.story_pane import StoryPane
from kairpg.storage.repositories import (
    CampaignRepository,
    CharacterRepository,
    ConversationRepository,
    MechanicsRepository,
)


@pytest.fixture()
def ctx(db_conn):
    mrepo = MechanicsRepository(db_conn)
    mechanics = MechanicsService(mrepo)
    dice = DiceService(mrepo)
    characters = CharacterService(CharacterRepository(db_conn))
    conversations = ConversationService(ConversationRepository(db_conn))
    campaigns = CampaignService(CampaignRepository(db_conn))

    def resolve(campaign_id, name):
        for member in characters.cast_for(campaign_id):
            if member.name.casefold() == name.strip().casefold():
                return member.id
        return None

    changes = StateChangeService(mrepo, mechanics, resolve)
    return dice, mechanics, characters, conversations, campaigns, changes


# ---- dice row ----------------------------------------------------------------


def test_dice_row_rolls_and_logs(qapp, ctx, service):
    dice, _m, _c, conversations, campaigns, _ch = ctx
    cid = campaigns.create("Nightfall").id
    pane = StoryPane(lambda: None, conversations, dice_service=dice)
    pane.set_campaign(cid)
    pane.dice_input.setText("2d2")
    pane.roll_dice()
    text = pane.dice_result.text()
    assert "2d2" in text
    assert any(f"= {total}" in text for total in (2, 3, 4))  # two d2 dice: 2..4
    assert pane.dice_input.text() == ""
    assert len(dice.history(cid)) == 1


def test_dice_row_invalid_expression_shown(qapp, ctx, service):
    dice, _m, _c, conversations, campaigns, _ch = ctx
    cid = campaigns.create("Nightfall").id
    pane = StoryPane(lambda: None, conversations, dice_service=dice)
    pane.set_campaign(cid)
    pane.dice_input.setText("2d20 * 3")
    pane.roll_dice()
    assert "valid" in pane.dice_result.text().lower() or "not a valid" in pane.dice_result.text()
    assert dice.history(cid) == []


def test_no_dice_service_hides_row(qapp, ctx):
    _d, _m, _c, conversations, _campaigns, _ch = ctx
    pane = StoryPane(lambda: None, conversations)
    assert pane.dice_input is None


# ---- state change dialog ---------------------------------------------------------


def _state_dialog(ctx, campaigns, cid, provider=None):
    _dice, _m, characters, conversations, _camp, changes = ctx
    return StateChangeDialog(
        changes, characters, conversations, cid,
        lambda: provider or MockProvider(["{}"]),
    )


def test_queue_manual_and_apply(qapp, ctx):
    _dice, mechanics, characters, _convs, campaigns, changes = ctx
    cid = campaigns.create("Nightfall").id
    vex = characters.create("Vex")
    characters.add_to_campaign(cid, vex.id)
    dialog = _state_dialog(ctx, campaigns, cid)
    assert dialog.pending_list.count() == 0

    dialog.op_combo.setCurrentText("item_add")
    dialog.target_combo.setCurrentText("Vex")
    dialog.key_input.setText("brass key")
    dialog.amount_input.setText("1")
    dialog.queue_manual()
    assert dialog.pending_list.count() == 1

    dialog.pending_list.setCurrentRow(0)
    dialog.apply_selected()
    assert dialog.pending_list.count() == 0
    assert [i["name"] for i in mechanics.items(cid, vex.id)] == ["brass key"]


def test_apply_failure_keeps_pending(qapp, ctx, monkeypatch):
    _dice, mechanics, characters, _convs, campaigns, changes = ctx
    cid = campaigns.create("Nightfall").id
    dialog = _state_dialog(ctx, campaigns, cid)
    dialog.op_combo.setCurrentText("stat_set")
    dialog.target_combo.setCurrentText("(none)")  # no character -> apply must fail
    dialog.key_input.setText("might")
    dialog.amount_input.setText("15")
    dialog.queue_manual()
    dialog.pending_list.setCurrentRow(0)
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: None))
    dialog.apply_selected()
    assert dialog.pending_list.count() == 1  # still pending after failed apply


def test_reject_removes_from_queue(qapp, ctx):
    _dice, _m, characters, _convs, campaigns, changes = ctx
    cid = campaigns.create("Nightfall").id
    row = changes.propose(cid, Change(op="item_add", target="Ghost", key="rock", amount=1))
    dialog = _state_dialog(ctx, campaigns, cid)
    assert dialog.pending_list.count() == 1
    dialog.pending_list.setCurrentRow(0)
    dialog.reject_selected()
    assert dialog.pending_list.count() == 0
    assert changes.pending(cid) == []


def test_suggest_worker_stores_pending(qapp, ctx):
    _dice, _m, characters, conversations, campaigns, changes = ctx
    cid = campaigns.create("Nightfall").id
    conv = conversations.ensure_for_campaign(cid)
    conversations.commit_turn(conv.id, "t1", "I pocket the key", "narration", "novel")
    reply = '{"changes":[{"op":"item_add","target":"Nobody","key":"brass key","amount":1}]}'
    dialog = _state_dialog(ctx, campaigns, cid, provider=MockProvider([reply]))
    dialog.suggest_now()
    deadline = 60
    while deadline and not dialog.suggest_button.isEnabled():
        QTest.qWait(50)
        deadline -= 1
    QThreadPool.globalInstance().waitForDone(5000)
    assert len(changes.pending(cid)) == 1
    assert dialog.pending_list.count() == 1
    assert "1 new suggestion" in dialog.status_label.text()
