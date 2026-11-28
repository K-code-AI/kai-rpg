"""Memories dialog: queue decisions, manual add, extraction worker, offscreen."""
import json

import pytest

from PySide6.QtCore import QThreadPool
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from kairpg.ai.provider import MockProvider
from kairpg.config import Config
from kairpg.core.campaigns import CampaignService
from kairpg.core.story import ConversationService
from kairpg.engines.character.service import CharacterService
from kairpg.engines.memory.service import MemoryService
from kairpg.interface.dialogs.memories import MemoriesDialog
from kairpg.storage.repositories import (
    CampaignRepository,
    CharacterRepository,
    ConversationRepository,
    MemoryRepository,
)


@pytest.fixture()
def parts(db_conn):
    return (
        MemoryService(MemoryRepository(db_conn)),
        CharacterService(CharacterRepository(db_conn)),
        ConversationService(ConversationRepository(db_conn)),
        CampaignService(CampaignRepository(db_conn)),
    )


_created_dialogs: list = []


def _dialog(parts, campaign_id, provider):
    memories, characters, conversations, _ = parts
    dialog = MemoriesDialog(
        memories, characters, conversations, campaign_id, lambda: provider,
    )
    _created_dialogs.append(dialog)
    return dialog


@pytest.fixture(autouse=True)
def _cleanup_dialogs():
    yield
    # Parentless dialogs GC'd raw leave orphaned shiboken wrappers that crash
    # the interpreter at shutdown; deleteLater is the supported path.
    while _created_dialogs:
        _created_dialogs.pop().deleteLater()


def test_manual_add_lands_in_canon(qapp, parts, service):
    memories, _chars, _convs, campaigns = parts
    cid = campaigns.create("Nightfall").id
    dialog = _dialog(parts, cid, MockProvider(["{}"]))
    dialog.scope_combo.setCurrentIndex(0)
    dialog.content_input.setText("The gate closes at dusk.")
    dialog.add_manual()
    assert dialog.canon_list.count() == 1
    assert "gate closes at dusk" in dialog.canon_list.item(0).text().lower()
    assert memories.list(cid, status="accepted")


def test_accept_pending_flow(qapp, parts, service):
    memories, _chars, _convs, campaigns = parts
    cid = campaigns.create("Nightfall").id
    m = memories.add(cid, "suggested fact", status="pending", source="extraction")
    dialog = _dialog(parts, cid, MockProvider(["{}"]))
    assert dialog.pending_list.count() == 1
    dialog.pending_list.setCurrentRow(0)
    dialog._resolve(True)
    assert dialog.pending_list.count() == 0
    assert dialog.canon_list.count() == 1
    assert memories.get(m.id).status == "accepted"


def test_pin_and_delete(qapp, parts, service):
    memories, _chars, _convs, campaigns = parts
    cid = campaigns.create("Nightfall").id
    m = memories.add(cid, "important vow")
    dialog = _dialog(parts, cid, MockProvider(["{}"]))
    dialog.canon_list.setCurrentRow(0)
    dialog.toggle_pin()
    assert memories.get(m.id).pinned
    assert dialog.canon_list.item(0).text().startswith("★")
    dialog.canon_list.setCurrentRow(0)
    dialog.delete_canon()
    assert dialog.canon_list.count() == 0


def test_extract_worker_stores_pending(qapp, parts, service):
    memories, _chars, conversations, campaigns = parts
    cid = campaigns.create("Nightfall").id
    conv = conversations.ensure_for_campaign(cid)
    conversations.commit_turn(conv.id, "t1", "player takes the key", "mock reply", "novel")
    reply = json.dumps({"memories": [
        {"content": "The player took a silver key", "kind": "event",
         "character": "", "importance": 4},
    ]})
    dialog = _dialog(parts, cid, MockProvider([reply]))
    dialog.extract_now()
    deadline = 40
    while deadline and not dialog.extract_button.isEnabled():
        QTest.qWait(50)
        deadline -= 1
    QThreadPool.globalInstance().waitForDone(5000)
    pending = memories.pending(cid)
    assert len(pending) == 1
    assert pending[0].source == "extraction"
    assert dialog.pending_list.count() == 1
    assert "1 new suggestion" in dialog.status_label.text()


def test_extract_failure_shows_status(qapp, parts, service):
    memories, _chars, conversations, campaigns = parts
    cid = campaigns.create("Nightfall").id
    conv = conversations.ensure_for_campaign(cid)
    conversations.commit_turn(conv.id, "t1", "hello", "hi", "novel")
    dialog = _dialog(parts, cid, MockProvider(["junk", "more junk"]))
    dialog.extract_now()
    deadline = 40
    while deadline and not dialog.extract_button.isEnabled():
        QTest.qWait(50)
        deadline -= 1
    QThreadPool.globalInstance().waitForDone(5000)
    assert "failed" in dialog.status_label.text().lower()
    assert memories.list(cid) == []


def test_scope_combo_lists_cast(qapp, parts, service):
    memories, characters, _convs, campaigns = parts
    cid = campaigns.create("Nightfall").id
    vex = characters.create("Vex")
    characters.add_to_campaign(cid, vex.id)
    dialog = _dialog(parts, cid, MockProvider(["{}"]))
    names = [dialog.scope_combo.itemText(i) for i in range(dialog.scope_combo.count())]
    assert names == ["Campaign-wide", "Vex"]
    dialog.scope_combo.setCurrentIndex(1)
    dialog.content_input.setText("Vex fears deep water")
    dialog.add_manual()
    stored = memories.list(cid, character_id=vex.id)
    assert len(stored) == 1
