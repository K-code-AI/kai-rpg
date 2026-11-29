"""Reading style: persistence, HTML rendering, settings page round-trip."""
import json

import pytest
from PySide6.QtCore import QSettings

from kairpg.interface.story_style import SETTINGS_KEY, StoryStyle


@pytest.fixture(autouse=True)
def _isolate_settings(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(QSettings, "setPath", lambda *a, **k: str(tmp_path))
    QSettings().clear()
    yield
    QSettings().clear()


_MESSAGES = [
    {"role": "user", "content": "I open the door."},
    {"role": "assistant", "content": "Darkness. “Leave,” it says. You hold."},
    {"role": "system", "content": "Roll 1d20 → 3."},
]


def test_style_roundtrips_through_settings(qapp):
    style = StoryStyle()
    style.narration_size = 14
    style.background = "#101418"
    style.alignment = "justify"
    style.save()
    back = StoryStyle.load()
    assert back.narration_size == 14
    assert back.background == "#101418"
    assert back.alignment == "justify"


def test_render_separates_dialogue_from_narration(qapp):
    style = StoryStyle()
    html = style.render(_MESSAGES)
    assert "» I open the door." in html
    assert "“Leave,”" in html
    # dialogue in dialogue colour, narration apart
    assert "#e8c47a" in html and "#7fb4ff" in html
    assert html.index("Darkness.") < html.index("“Leave,”")
    assert "Roll 1d20" in html


def test_render_toggles(qapp):
    style = StoryStyle()
    style.style_dialogue = False
    html = style.render(_MESSAGES)
    assert "#e8c47a" not in html          # dialogue styled as narration
    style.style_dialogue = True
    style.separate_dialogue = False
    html2 = style.render(_MESSAGES)
    assert "margin-left:24px" not in html2
    style.separate_dialogue = True
    assert "margin-left:24px" in style.render(_MESSAGES)


def test_render_escaping_and_alignment(qapp):
    style = StoryStyle()
    style.alignment = "center"
    html = style.render([{"role": "user", "content": "<script>x</script>"}])
    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert "text-align:center" in html


def test_settings_page_collect_roundtrip(qapp):
    from kairpg.interface.settings_page import SettingsPage
    saved = []
    page = SettingsPage(on_save=saved.append)
    style = StoryStyle()
    style.dialogue_size = 15
    style.dialogue_bold = True
    style.ui_scale = 1.25
    style.auto_scroll = False
    page.load_from(style)
    got = page.collect()
    assert got.dialogue_size == 15
    assert got.dialogue_bold is True
    assert got.ui_scale == 1.25
    assert got.auto_scroll is False
    page._save()
    assert saved and saved[0].auto_scroll is False
    assert StoryStyle.load().auto_scroll is False
    page.deleteLater()


def test_pane_renders_html_and_respects_autoscroll(qapp, db_conn):
    from kairpg.core.story import ConversationService
    from kairpg.interface.story_pane import StoryPane
    from kairpg.storage.repositories import ConversationRepository
    conversations = ConversationService(ConversationRepository(db_conn))
    from kairpg.core.campaigns import CampaignService
    from kairpg.storage.repositories import CampaignRepository
    service = CampaignService(CampaignRepository(db_conn))
    campaign = service.create("Nightfall")
    conv = conversations.ensure_for_campaign(campaign.id)
    conversations.commit_turn(conv.id, "t1", "hello",
                              'He said "stay".', "novel")
    pane = StoryPane(lambda: None, conversations)
    pane.set_campaign(campaign.id)
    html = pane.view.toHtml()
    assert "#e8c47a" in html        # dialogue colour present
    assert "hello" in pane.view.toPlainText()
    style = StoryStyle()
    style.auto_scroll = False
    pane.set_reading_style(style)
    assert pane._follow_reading() is False
    pane.deleteLater()
