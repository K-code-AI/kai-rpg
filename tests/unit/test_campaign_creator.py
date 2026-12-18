"""Phase 10: campaign creator, home screen, opening turn, suggestions,
cast journal lock, autonomous memory."""
import random
import threading

import pytest
from PySide6.QtWidgets import QPushButton

from kairpg.ai.provider import MockProvider
from kairpg.core.campaigns import CampaignError, CampaignService
from kairpg.core.creator import CampaignCreator
from kairpg.core.story import (
    ConversationService,
    StoryError,
    StoryService,
    TurnCommitted,
)
from kairpg.engines.character.service import CharacterService
from kairpg.engines.mechanics.service import DiceService
from kairpg.engines.memory.service import MemoryService
from kairpg.engines.narrative.suggest import parse_suggestions, suggest_actions
from kairpg.engines.narrative.styles import STYLES
from kairpg.engines.scenario import (
    BLANK,
    PRESETS,
    ScenarioCast,
    ScenarioError,
    generate_scenario,
)
from kairpg.engines.world.service import WorldService
from kairpg.interface.dialogs.new_campaign import NewCampaignWizard
from kairpg.interface.main_window import MainWindow
from kairpg.storage.repositories import (
    CampaignRepository,
    CharacterRepository,
    ConversationRepository,
    MechanicsRepository,
    MemoryRepository,
    WorldRepository,
)


# ---- styles ---------------------------------------------------------------------------

def test_every_style_has_a_description():
    assert len(STYLES) == 3
    for style in STYLES.values():
        assert style.description.strip(), style.id


# ---- schema + service ----------------------------------------------------------------

def test_campaign_style_default_and_lock(db_conn):
    service = CampaignService(CampaignRepository(db_conn))
    assert service.create("Plain").style == "novel"
    assert service.create("Gamers", style="rpg").style == "rpg"
    with pytest.raises(CampaignError):
        service.create("Nope", style="haiku")


def test_commit_opening_and_has_messages(db_conn):
    service = CampaignService(CampaignRepository(db_conn))
    cid = service.create("Nightfall").id
    convs = ConversationService(ConversationRepository(db_conn))
    assert not convs.has_messages(cid)
    conv = convs.ensure_for_campaign(cid)
    mid = convs.commit_opening(conv.id, "The bell tolls.", "novel")
    assert mid > 0
    assert convs.has_messages(cid)
    history = convs.history(conv.id)
    assert [m["role"] for m in history] == ["assistant"]


# ---- opening turn -----------------------------------------------------------------------

def test_run_opening_streams_and_commits_once(db_conn):
    cid = CampaignService(CampaignRepository(db_conn)).create("C").id
    convs = ConversationService(ConversationRepository(db_conn))
    provider = MockProvider(["Welcome, stranger, to the city of bells."])
    story = StoryService(provider, convs)
    events = list(story.run_opening(cid, "novel", hook="bells and doom"))
    assert any(isinstance(e, TurnCommitted) for e in events)
    assert "bells and doom" in provider.calls[0]["messages"][-1]["content"]
    with pytest.raises(StoryError):
        list(story.run_opening(cid, "novel"))  # only fresh campaigns open


def test_run_opening_cancel_commits_nothing(db_conn):
    cid = CampaignService(CampaignRepository(db_conn)).create("C").id
    convs = ConversationService(ConversationRepository(db_conn))
    story = StoryService(MockProvider(["Never stored."]), convs)
    cancel = threading.Event()
    cancel.set()
    events = list(story.run_opening(cid, "novel", cancel=cancel))
    assert not any(isinstance(e, TurnCommitted) for e in events)
    conv = convs.ensure_for_campaign(cid)
    assert convs.history(conv.id) == []


# ---- suggested actions ---------------------------------------------------------------------

def test_suggestions_parse_and_request_schema():
    provider = MockProvider(
        ['{"suggestions": ["Draw the lantern.", "Knock twice, then wait."]}'])
    actions = suggest_actions(provider, [{"role": "assistant", "content": "hi"}])
    assert actions == ["Draw the lantern.", "Knock twice, then wait."]
    assert provider.calls[0]["response_format"]["type"] == "json_schema"


def test_suggestions_retry_then_give_up_cleanly():
    provider = MockProvider(["not json", '{"suggestions": ["a"]}'])
    assert suggest_actions(provider, [{"role": "assistant", "content": "x"}]) == []


def test_parse_suggestions_strips_code_fences():
    raw = '```json\n{"suggestions": ["One.", "Two."]}\n```'
    assert parse_suggestions(raw) == ["One.", "Two."]


# ---- scenario generation ---------------------------------------------------------------------

_GOOD = ('{"title":"Fog Port","genre":"nautical horror","tone":"damp",'
         '"description":"Fog, empty ships.","hook":"You step off the ferry.",'
         '"entries":[{"kind":"location","name":"Fog Port","summary":"Wet."},'
         '{"kind":"faction","name":"Tide Guild","summary":"Silent."},'
         '{"kind":"lore","name":"Empty Return","summary":"Full hold, no crew."}],'
         '"cast":[{"name":"Corwin","role":"companion","persona":"Owes a funeral."}]}')


def test_generate_scenario_from_brief():
    scenario = generate_scenario(MockProvider([_GOOD]), "nautical horror")
    assert scenario.title == "Fog Port"
    assert len(scenario.entries) == 3 and scenario.generated
    assert scenario.cast[0].name == "Corwin"


def test_generate_scenario_surprises_on_empty_brief():
    # an empty brief is now legitimate: "surprise me"
    scenario = generate_scenario(MockProvider([_GOOD]), "   ")
    assert scenario.title


def test_generate_scenario_retries_invalid_output():
    scenario = generate_scenario(MockProvider(["garbage", _GOOD]), "brief")
    assert scenario.title == "Fog Port"


# ---- creator --------------------------------------------------------------------------------

def test_creator_builds_world_and_cast(db_conn):
    campaigns = CampaignService(CampaignRepository(db_conn))
    worlds = WorldService(WorldRepository(db_conn))
    characters = CharacterService(CharacterRepository(db_conn))
    campaign = CampaignCreator(campaigns, worlds, characters).create(
        "Test Run", "rpg", PRESETS[0])
    assert campaign.style == "rpg"
    assert campaign.world_id is not None
    assert campaign.description == PRESETS[0].hook
    assert len(worlds.list_entries(campaign.world_id)) == len(PRESETS[0].entries)
    assert [c.name for c in characters.cast_for(campaign.id)] == \
        [m.name for m in PRESETS[0].cast]


def test_creator_blank_scenario_has_no_world(db_conn):
    campaigns = CampaignService(CampaignRepository(db_conn))
    creator = CampaignCreator(campaigns, WorldService(WorldRepository(db_conn)),
                              CharacterService(CharacterRepository(db_conn)))
    campaign = creator.create("Void", "novel", BLANK, [])
    assert campaign.world_id is None


def test_creator_carries_portrait_and_extra_fields(db_conn):
    campaigns = CampaignService(CampaignRepository(db_conn))
    characters = CharacterService(CharacterRepository(db_conn))
    cast = [ScenarioCast("Kaida", "npc", "Guarded.", portrait="Zm9v",
                         extra_fields={"background": "An engineer.",
                                       "speech": "K: Fine."})]
    campaign = CampaignCreator(campaigns, None, characters).create(
        "Kaida", "roleplay", BLANK, cast)
    member = characters.cast_for(campaign.id)[0]
    assert member.portrait == "Zm9v"
    assert member.background == "An engineer."
    assert member.speech == "K: Fine."
    assert member.personality == "Guarded."


def test_creator_cleans_up_on_failure(db_conn, monkeypatch):
    campaigns = CampaignService(CampaignRepository(db_conn))
    worlds = WorldService(WorldRepository(db_conn))

    def boom(*args, **kwargs):
        raise RuntimeError("world exploded")

    monkeypatch.setattr(worlds, "add_entry", boom)
    creator = CampaignCreator(campaigns, worlds,
                              CharacterService(CharacterRepository(db_conn)))
    with pytest.raises(RuntimeError):
        creator.create("Doomed", "novel", PRESETS[0])
    assert campaigns.list() == []  # no half-built campaign survives


# ---- wizard -------------------------------------------------------------------------------------

def test_wizard_offers_three_styles(qapp):
    wizard = NewCampaignWizard(provider_factory=None)
    assert list(wizard.style_buttons) == ["novel", "roleplay", "rpg"]
    wizard.deleteLater()


def test_wizard_collects_choices(qapp):
    wizard = NewCampaignWizard()
    wizard.name_input.setText("Ashfall Chronicles")
    wizard.style_buttons["rpg"].setChecked(True)
    wizard.scenario_list.setCurrentRow(0)
    wizard._next()
    wizard._next()  # cast page populates from scenario
    result = wizard.collect()
    wizard.deleteLater()
    assert result.name == "Ashfall Chronicles"
    assert result.style == "rpg"
    assert result.scenario is PRESETS[0]
    assert [c.name for c in result.cast] == [m.name for m in PRESETS[0].cast]


def test_wizard_requires_name_before_leaving_page_one(qapp):
    wizard = NewCampaignWizard()
    wizard._next()
    stayed = wizard._current_page() == 0
    wizard.deleteLater()
    assert stayed  # name empty: stay put


def test_wizard_lists_presets_and_blank_only(qapp):
    # AI generation moved to Extra > Scenario Generator; the wizard is
    # presets + blank (+ a saved scenario row once one is loaded).
    wizard = NewCampaignWizard(provider_factory=None)
    assert wizard.scenario_list.count() == len(PRESETS) + 1
    wizard.scenario_list.setCurrentRow(len(PRESETS))
    assert wizard.selected_scenario() is BLANK
    wizard.scenario_list.setCurrentRow(0)
    assert wizard.selected_scenario() is PRESETS[0]
    assert not hasattr(wizard, "generate_button")
    wizard.deleteLater()


# ---- home screen + play navigation ------------------------------------------------------------------

@pytest.fixture()
def creator_window(qapp, db_conn, config):
    service = CampaignService(CampaignRepository(db_conn))
    worlds = WorldService(WorldRepository(db_conn))
    characters = CharacterService(CharacterRepository(db_conn))
    conversations = ConversationService(ConversationRepository(db_conn))
    memories = MemoryService(MemoryRepository(db_conn))
    provider = MockProvider(["The bell tolls over Emberhold.",
                             "You step through the Ashgate."])
    window = MainWindow(
        service, config,
        story_factory=lambda: StoryService(provider, conversations),
        conversations=conversations,
        characters=characters,
        memories=memories,
        provider_factory=lambda: provider,
        worlds=worlds,
        dice_service=DiceService(MechanicsRepository(db_conn)),
        creator=CampaignCreator(service, worlds, characters),
        connection=db_conn,
    )
    yield window, service, conversations, characters, provider
    if window._sim_timer is not None:
        window._sim_timer.stop()
    # The opening/suggestion workers use the sqlite connection from a pool
    # thread; let them finish BEFORE the db_conn fixture closes it.
    from PySide6.QtCore import QThreadPool
    QThreadPool.globalInstance().waitForDone(8000)
    window.deleteLater()  # supported destruction path; raw GC can crash shiboken


def _wait_idle(story, timeout_ms=5000):
    from PySide6.QtTest import QTest
    elapsed = 0
    while story._generating and elapsed < timeout_ms:
        QTest.qWait(50)
        elapsed += 50


def test_app_starts_on_home_screen(creator_window):
    window, *_ = creator_window
    assert window._pages.currentIndex() == 0
    labels = [b.text() for b in window.findChildren(type(window.home_new_button))
              if b.text() in ("Load PNG…", "Generate a Start", "Load Story",
                              "Extra", "Settings", "Quit")]
    assert labels == ["Load PNG…", "Generate a Start", "Load Story",
                      "Extra", "Settings", "Quit"]
    # Extra is a page, not a dropdown
    window.show_extra()
    assert window._pages.currentIndex() == 1
    page_texts = [b.text() for b in window._pages.widget(1)
                  .findChildren(QPushButton)]
    assert page_texts == ["Scenario Management", "World Management",
                          "Edit Story", "Import Story", "Export Story",
                          "◀ Back"]
    window.home_extra_back_button.click()
    assert window._pages.currentIndex() == 0


def test_open_campaign_runs_ai_opening(creator_window):
    window, service, conversations, _characters, _provider = creator_window
    campaign = service.create("Nightfall", style="roleplay")
    window.refresh_campaigns(select_id=campaign.id)
    window.open_campaign(campaign.id)
    assert window._pages.currentIndex() == 2
    _wait_idle(window.story)
    assert "The bell tolls over Emberhold." in window.story.view.toPlainText()
    assert "Roleplay" in window.story.style_label.text()


def test_opened_campaign_not_re_opened(creator_window):
    window, service, conversations, _characters, _provider = creator_window
    campaign = service.create("Nightfall")
    window.refresh_campaigns(select_id=campaign.id)
    window.open_campaign(campaign.id)
    _wait_idle(window.story)

    def story_calls():  # assist calls (suggestions, extraction) use json_schema
        return [c for c in _provider.calls if c["response_format"] is None]

    calls = len(story_calls())
    window.open_campaign(campaign.id)  # second visit: history exists already
    _wait_idle(window.story)
    assert len(story_calls()) == calls


def test_play_cast_panel_has_only_open(creator_window):
    window, service, *_ = creator_window
    campaign = service.create("Nightfall")
    window.refresh_campaigns(select_id=campaign.id)
    texts = {b.text() for b in window._cast_panel.findChildren(QPushButton)}
    assert texts == {"Open"}
    assert not window.cast_open_button.isEnabled()  # nothing selected yet


def test_cast_locks_after_story_starts(creator_window):
    """Editing moved to Edit Story > Cast; add/remove lock once the story
    begins, reading and persona edits stay available."""
    from kairpg.interface.dialogs.edit_hub import CastManagerDialog
    window, service, conversations, characters, _provider = creator_window
    campaign = service.create("Nightfall")
    hero = characters.create("Vex", "player")
    characters.add_to_campaign(campaign.id, hero.id)

    fresh = CastManagerDialog(characters, campaign.id, started=False)
    assert fresh.new_button.isEnabled()
    assert not fresh.remove_button.isEnabled()  # nothing selected yet
    fresh.list.setCurrentRow(0)
    assert fresh.remove_button.isEnabled()
    assert fresh.edit_button.isEnabled()
    fresh.deleteLater()

    conv = conversations.ensure_for_campaign(campaign.id)
    conversations.commit_turn(conv.id, "t1", "hello", "hi there", "novel")
    started = CastManagerDialog(characters, campaign.id, started=True)
    started.list.setCurrentRow(0)
    assert not started.new_button.isEnabled()
    assert not started.add_button.isEnabled()
    assert not started.remove_button.isEnabled()
    assert started.edit_button.isEnabled()  # persona edits stay open
    started.deleteLater()


def test_home_button_returns_to_home(creator_window):
    window, service, *_ = creator_window
    campaign = service.create("Nightfall")
    window.refresh_campaigns(select_id=campaign.id)
    window.open_campaign(campaign.id)
    window.home_button.click()
    assert window._pages.currentIndex() == 0


def test_load_campaign_picker_opens(creator_window, monkeypatch):
    window, service, *_ = creator_window
    from PySide6.QtWidgets import QInputDialog
    campaign = service.create("Nightfall")
    window.refresh_campaigns()
    monkeypatch.setattr(QInputDialog, "getItem",
                        staticmethod(lambda *a, **k: ("Nightfall", True)))
    window.load_campaign()
    assert window._pages.currentIndex() == 2


def test_wizard_creates_and_opens(creator_window, monkeypatch):
    window, service, conversations, characters, _provider = creator_window
    import kairpg.interface.dialogs.new_campaign as wmod

    class FakeWizard:
        class DialogCode:
            Accepted = 1
        def __init__(self, parent, provider_factory=None, library=None):
            pass
        def exec(self):
            return 1
        def deleteLater(self):
            pass
        def collect(self):
            from kairpg.interface.dialogs.new_campaign import WizardResult
            return WizardResult("Forged Tale", "rpg", PRESETS[0],
                                list(PRESETS[0].cast))

    monkeypatch.setattr(wmod, "NewCampaignWizard", FakeWizard)
    window.new_campaign()
    campaigns = service.list()
    assert [c.name for c in campaigns] == ["Forged Tale"]
    assert campaigns[0].style == "rpg"
    assert campaigns[0].world_id is not None
    assert window._pages.currentIndex() == 2


def test_load_png_start_creates_and_opens(creator_window, tmp_path, monkeypatch):
    """Home > Load PNG: card in, campaign + character out, story opens."""
    import base64
    import kairpg.interface.dialogs.png_import as pmod
    from PySide6.QtWidgets import QFileDialog

    png_path = tmp_path / "card.png"
    from tests.unit.test_pngcard import chara_png
    png_path.write_bytes(chara_png({"name": "Kaida", "personality": "Guarded.",
                                    "first_msg": "You're early."}))
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        staticmethod(lambda *a, **k: (str(png_path), "")))

    class FakeDialog:
        class DialogCode:
            Accepted = 1
        def __init__(self, card, parent=None):
            pass
        def exec(self):
            return 1
        def deleteLater(self):
            pass
        def result(self):
            return "Kaida"

    monkeypatch.setattr(pmod, "PngStartDialog", FakeDialog)
    window, service, _conversations, characters, _provider = creator_window
    window.load_png_start()
    campaigns = service.list()
    assert [c.name for c in campaigns] == ["Kaida"]
    assert campaigns[0].style == "roleplay"
    member = characters.cast_for(campaigns[0].id)[0]
    assert member.personality == "Guarded."
    assert member.portrait  # the PNG bytes ride along
    assert window._pages.currentIndex() == 2


# ---- autonomous memory ---------------------------------------------------------------------------

def test_auto_memory_stores_and_accepts(creator_window, monkeypatch):
    window, service, conversations, _characters, _provider = creator_window
    campaign = service.create("Nightfall")
    window.refresh_campaigns(select_id=campaign.id)
    conv = conversations.ensure_for_campaign(campaign.id)
    conversations.commit_turn(conv.id, "t1", "I take the sword", "Noted.", "novel")

    from kairpg.engines.memory import extraction as ext

    class FakeExtractor:
        def __init__(self, provider, memories):
            self.memories = memories
        def extract(self, campaign_id, history, cast, *, max_memories=6):
            return [self.memories.add(campaign_id, f"fact {i}", status="pending")
                    for i in range(2)]

    monkeypatch.setattr(ext, "MemoryExtractor", FakeExtractor)
    window._on_story_committed()
    from PySide6.QtTest import QTest
    stored = []
    for _ in range(100):  # extract (pending) then auto-accept: poll final state
        QTest.qWait(50)
        stored = window._memories.list(campaign.id)
        if len(stored) == 2 and all(m.status == "accepted" for m in stored):
            break
    assert len(stored) == 2
    assert all(m.status == "accepted" for m in stored)  # auto_accept default


def test_auto_memory_disabled_by_config(qapp, db_conn, config, monkeypatch):
    from dataclasses import replace
    config = replace(config, memory=replace(config.memory, auto_extract=False))
    service = CampaignService(CampaignRepository(db_conn))
    conversations = ConversationService(ConversationRepository(db_conn))
    memories = MemoryService(MemoryRepository(db_conn))
    window = MainWindow(service, config, story_factory=lambda: None,
                        conversations=conversations, memories=memories,
                        provider_factory=lambda: MockProvider(["x"]))
    campaign = service.create("Nightfall")
    window.refresh_campaigns(select_id=campaign.id)
    called = []
    monkeypatch.setattr(window, "_on_extraction_done",
                        lambda *_: called.append(1))
    window._on_story_committed()
    assert window._extract_running is False
    if window._sim_timer is not None:
        window._sim_timer.stop()
