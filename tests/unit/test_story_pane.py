"""Story pane drives real worker threads; we pump the event loop until done."""
import time

import pytest

from PySide6.QtTest import QTest

from kairpg.ai.provider import ChatChunk, MockProvider
from kairpg.config import Config
from kairpg.core.campaigns import CampaignService
from kairpg.core.story import ConversationService, StoryService
from kairpg.interface.story_pane import StoryPane, render_history
from kairpg.storage.db import open_database
from kairpg.storage.repositories import CampaignRepository, ConversationRepository


@pytest.fixture()
def pane_ctx(qapp, tmp_path):
    conn = open_database(tmp_path / "pane.db")
    campaign = CampaignService(CampaignRepository(conn)).create("Story")
    conversations = ConversationService(ConversationRepository(conn))
    yield conn, campaign, conversations
    conn.close()


def make_pane(conversations, provider, default_style="novel"):
    return StoryPane(lambda: StoryService(provider, conversations), conversations, default_style)


def wait_until(predicate, timeout_ms=5000):
    deadline = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < deadline:
        QTest.qWait(20)
        if predicate():
            return True
    return False


def test_send_streams_and_renders(pane_ctx):
    _, campaign, conversations = pane_ctx
    pane = make_pane(conversations, MockProvider(["The door creaks open."]))
    pane.set_campaign(campaign.id)
    pane.input.setPlainText("open the door")
    pane.send_message()

    # Buttons returning to idle means the committed slot ran to completion on
    # the main thread (it re-renders the view from committed state first).
    # The DB commit necessarily precedes the signal, so check the DB after.
    assert wait_until(lambda: pane.send_button.isEnabled() and not pane.stop_button.isEnabled())
    assert "The door creaks open." in pane.view.toPlainText()
    history = conversations.history(conversations.ensure_for_campaign(campaign.id).id)
    assert [m["role"] for m in history] == ["user", "assistant"]


def test_send_requires_campaign(pane_ctx):
    _, _, conversations = pane_ctx
    pane = make_pane(conversations, MockProvider(["x"]))
    pane.set_campaign(None)
    assert not pane.send_button.isEnabled()


def test_stop_cancels_and_restores_input(pane_ctx):
    _, campaign, conversations = pane_ctx

    class SlowProvider:
        def stream_chat(self, messages, *, max_tokens, **kwargs):
            for i in range(200):
                yield ChatChunk(content=f"tok{i} ")
                QTest.qWait(10)

        def health(self): return {}
        def models(self): return []
        def chat(self, *a, **k): raise NotImplementedError

    pane = make_pane(conversations, SlowProvider())
    pane.set_campaign(campaign.id)
    pane.input.setPlainText("keep going")
    pane.send_message()

    assert wait_until(lambda: pane.stop_button.isEnabled())
    QTest.qWait(60)
    pane.stop_generation()

    assert wait_until(lambda: pane.input.toPlainText() == "keep going")
    # nothing committed on cancel
    history = conversations.history(conversations.ensure_for_campaign(campaign.id).id)
    assert history == []
    assert pane.send_button.isEnabled() and not pane.stop_button.isEnabled()


def test_failure_shows_banner_and_restores_input(pane_ctx):
    _, campaign, conversations = pane_ctx

    class FailProvider:
        def stream_chat(self, messages, *, max_tokens, **kwargs):
            raise RuntimeError("boom: no such model")
            yield  # pragma: no cover

        def health(self): return {}
        def models(self): return []
        def chat(self, *a, **k): raise NotImplementedError

    pane = make_pane(conversations, FailProvider())
    pane.set_campaign(campaign.id)
    pane.input.setPlainText("attempt")
    pane.send_message()

    assert wait_until(lambda: not pane.error_banner.isHidden())
    assert "boom" in pane.error_banner.text()
    assert pane.input.toPlainText() == "attempt"
    history = conversations.history(conversations.ensure_for_campaign(campaign.id).id)
    assert history == []


def test_style_is_locked_label(pane_ctx):
    _, _, conversations = pane_ctx
    pane = make_pane(conversations, MockProvider(["x"]), default_style="cinematic")
    assert "Cinematic" in pane.style_label.text()
    pane.set_style("rpg")
    assert "RPG" in pane.style_label.text()
    assert pane._style_id == "rpg"


def test_render_history_marks_player_lines():
    out = render_history([
        {"role": "user", "content": "look around"},
        {"role": "assistant", "content": "You see a lamp."},
    ])
    assert "» look around" in out
    assert "You see a lamp." in out
